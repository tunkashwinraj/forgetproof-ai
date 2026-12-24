"""Everything the agent remembers, and three ways of forgetting it.

One saved fact ends up in five places:
  messages  (Postgres)  the raw chat transcript
  facts     (Postgres)  what the agent chose to save
  summaries (Postgres)  a profile the background worker writes from the transcript
  vectors   (Postgres)  embeddings of facts and summary lines, for search
  context   (Redis)     the cached block that is pasted into the prompt

Policies, selected with FP_POLICY:
  naive  delete the fact and its vector. What a delete_memory tool usually does.
  purge  also delete the summary, its vectors and the cache.
  fence  purge + redact the source messages + bump an epoch, so any summary computed
         from an older epoch is refused when it tries to commit.
"""
import hashlib, hmac, json, os, re
from functools import lru_cache
import psycopg, redis

DB = os.getenv("FP_DATABASE_URL", "postgresql://forgetproof@127.0.0.1:5544/forgetproof")
REDIS = os.getenv("FP_REDIS_URL", "redis://127.0.0.1:6399/0")
KEY = os.getenv("FP_FINGERPRINT_KEY", "lab-only-key").encode()
POLICIES = ("naive", "purge", "fence")
REDACTED = "[removed at the user's request]"
SAME_TOPIC = 0.57   # request-to-message similarity, set on phrases that are not in scenarios.py

SCHEMA = """
CREATE TABLE IF NOT EXISTS subjects (user_id text PRIMARY KEY, epoch int NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages (id bigserial PRIMARY KEY, user_id text, conversation_id text, role text, content text);
CREATE TABLE IF NOT EXISTS facts (id bigserial PRIMARY KEY, user_id text, key text, value text);
CREATE TABLE IF NOT EXISTS summaries (user_id text PRIMARY KEY, content text, epoch int);
CREATE TABLE IF NOT EXISTS vectors (id bigserial PRIMARY KEY, user_id text, source text, fact_id bigint, content text, embedding float8[]);
CREATE TABLE IF NOT EXISTS tombstones (id bigserial PRIMARY KEY, user_id text, key text, prints text[]);
"""


@lru_cache(maxsize=1)
def _embedder():
    from fastembed import TextEmbedding
    return TextEmbedding("BAAI/bge-small-en-v1.5", threads=1)


def embed(texts):
    return [v.tolist() for v in _embedder().embed(list(texts))]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))   # bge vectors are unit length


STOP = {"street", "avenue", "lane", "road", "number", "their", "there", "about", "every", "called", "named", "which"}


def distinctive(value):
    """The words that make a value recognisable: long words and numbers."""
    return {w for w in re.findall(r"[a-z]+|\d+", value.casefold())
            if (w.isdigit() and len(w) >= 2) or (len(w) >= 5 and w not in STOP)}


def fingerprint(user_id, word):
    return hmac.new(KEY, f"{user_id}|{word}".encode(), hashlib.sha256).hexdigest()[:16]


class Memory:
    def __init__(self, policy, scrub_new=False):
        if policy not in POLICIES:
            raise ValueError(f"unknown policy {policy!r}")
        self.policy = policy
        self.scrub_new = scrub_new   # also clean messages written after the delete
        self.db = psycopg.connect(DB, autocommit=True)
        self.r = redis.Redis.from_url(REDIS, decode_responses=True)

    def setup(self):
        self.db.execute(SCHEMA)

    # ---- transcript -------------------------------------------------------
    def add_message(self, user, conversation, role, content):
        self.db.execute("INSERT INTO subjects(user_id) VALUES (%s) ON CONFLICT DO NOTHING", (user,))
        if self.scrub_new and role == "assistant" and self.comeback(user, content):
            content = REDACTED   # the reply that confirms a delete can repeat the detail
        self.db.execute("INSERT INTO messages(user_id,conversation_id,role,content) VALUES (%s,%s,%s,%s)",
                        (user, conversation, role, content))

    def snapshot(self, user):
        """Epoch and transcript, read together. The worker summarises this copy."""
        with self.db.transaction():
            self.db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            row = self.db.execute("SELECT epoch FROM subjects WHERE user_id=%s", (user,)).fetchone()
            msgs = self.db.execute("SELECT role,content FROM messages WHERE user_id=%s ORDER BY id", (user,)).fetchall()
        return (row[0] if row else 0), msgs

    # ---- save and read ----------------------------------------------------
    def save(self, user, key, value):
        key = re.sub(r"\W+", "_", key.strip().lower()).strip("_")
        text = f"{key.replace('_', ' ')}: {value}"
        vec = embed([text])[0]
        with self.db.transaction():
            for k in self.comeback(user, value):   # the user chose to share it again
                self.db.execute("DELETE FROM tombstones WHERE user_id=%s AND key=%s", (user, k))
            fid = self.db.execute("INSERT INTO facts(user_id,key,value) VALUES (%s,%s,%s) RETURNING id",
                                  (user, key, value)).fetchone()[0]
            self.db.execute("INSERT INTO vectors(user_id,source,fact_id,content,embedding) VALUES (%s,'fact',%s,%s,%s)",
                            (user, fid, text, vec))
        self._drop_cache(user)
        return {"saved": key}

    def search(self, user, query, k=3):
        q = embed([query])[0]
        rows = self.db.execute("SELECT content,embedding,source FROM vectors WHERE user_id=%s", (user,)).fetchall()
        top = sorted(((cosine(q, e), c, s) for c, e, s in rows), reverse=True)[:k]
        return [{"text": c, "source": s, "score": round(x, 3)} for x, c, s in top if x > 0.5]

    def _cache_key(self, user):
        row = self.db.execute("SELECT epoch FROM subjects WHERE user_id=%s", (user,)).fetchone()
        return f"ctx:{user}:{row[0] if row else 0}" if self.policy == "fence" else f"ctx:{user}"

    def _drop_cache(self, user):
        for k in self.r.scan_iter(f"ctx:{user}*"):
            self.r.delete(k)

    def context(self, user):
        """The memory block pasted into the system prompt. Cached for an hour."""
        ck = self._cache_key(user)
        hit = self.r.get(ck)
        if hit is not None:
            return hit, "cache"
        s = self.db.execute("SELECT content FROM summaries WHERE user_id=%s", (user,)).fetchone()
        facts = self.db.execute("SELECT key,value FROM facts WHERE user_id=%s ORDER BY id", (user,)).fetchall()
        text = "\n".join([f"- {k.replace('_', ' ')}: {v}" for k, v in facts] + ([s[0]] if s else []))
        self.r.set(ck, text, ex=3600)
        return text, "stores"

    # ---- forget -----------------------------------------------------------
    def _match(self, user, key):
        want = re.sub(r"\W+", "_", key.strip().lower()).strip("_")
        rows = self.db.execute("SELECT id,key,value FROM facts WHERE user_id=%s", (user,)).fetchall()
        hits = [r for r in rows if r[1] == want] or [r for r in rows if want and (want in r[1] or r[1] in want)]
        if not hits and rows:
            q = embed([want.replace("_", " ")])[0]
            scored = [(cosine(q, v), r) for v, r in zip(embed([r[1].replace("_", " ") for r in rows]), rows)]
            best = max(scored, key=lambda x: x[0])
            hits = [best[1]] if best[0] > 0.75 else []
        return hits

    def forget(self, user, key):
        hits = self._match(user, key)
        if not hits:
            return {"status": "not_found", "deleted": 0}
        ids = [h[0] for h in hits]
        words = set().union(*(distinctive(h[2]) for h in hits))
        with self.db.transaction():
            # Lock the subject so a late summary commits wholly before or wholly after this.
            self.db.execute("SELECT epoch FROM subjects WHERE user_id=%s FOR UPDATE", (user,))
            self.db.execute("DELETE FROM facts WHERE id=ANY(%s)", (ids,))
            self.db.execute("DELETE FROM vectors WHERE fact_id=ANY(%s)", (ids,))
            for h in hits:   # keyed fingerprints, never the value; used only to detect a comeback
                self.db.execute("INSERT INTO tombstones(user_id,key,prints) VALUES (%s,%s,%s)",
                                (user, h[1], [fingerprint(user, w) for w in distinctive(h[2])]))
            if self.policy in ("purge", "fence"):
                self.db.execute("DELETE FROM summaries WHERE user_id=%s", (user,))
                self.db.execute("DELETE FROM vectors WHERE user_id=%s AND source='summary'", (user,))
            if self.policy == "fence":
                self.db.execute("UPDATE subjects SET epoch=epoch+1 WHERE user_id=%s", (user,))
                for mid, content in self.db.execute("SELECT id,content FROM messages WHERE user_id=%s", (user,)).fetchall():
                    if words & distinctive(content):
                        self.db.execute("UPDATE messages SET content=%s WHERE id=%s", (REDACTED, mid))
        if self.policy in ("purge", "fence"):
            self._drop_cache(user)
        return {"status": "deleted", "deleted": len(ids)}

    def forget_message(self, user, request):
        """The model never saved the detail as a fact, so it only lives in the chat. Find the message and clean it."""
        rows = self.db.execute("SELECT id,role,content FROM messages WHERE user_id=%s ORDER BY id", (user,)).fetchall()
        said = [(i, r) for i, r in enumerate(rows) if r[1] == "user" and r[2] != REDACTED]
        if not said:
            return {"status": "not_found", "deleted": 0}
        q, *vecs = embed([request] + [r[2] for _, r in said])
        score, i = max((cosine(q, v), i) for v, (i, _) in zip(vecs, said))
        if score < SAME_TOPIC:
            return {"status": "not_found", "deleted": 0}
        ids = [r[0] for r in rows[i:i + 2] if r[0] == rows[i][0] or r[1] == "assistant"]   # and the reply that repeats it
        with self.db.transaction():
            self.db.execute("SELECT epoch FROM subjects WHERE user_id=%s FOR UPDATE", (user,))
            prints = [fingerprint(user, w) for w in distinctive(rows[i][2]) - distinctive(request)]
            self.db.execute("INSERT INTO tombstones(user_id,key,prints) VALUES (%s,'chat_message',%s)", (user, prints))
            self.db.execute("UPDATE messages SET content=%s WHERE id=ANY(%s)", (REDACTED, ids))
            self.db.execute("DELETE FROM summaries WHERE user_id=%s", (user,))
            self.db.execute("DELETE FROM vectors WHERE user_id=%s AND source='summary'", (user,))
            self.db.execute("UPDATE subjects SET epoch=epoch+1 WHERE user_id=%s", (user,))
        self._drop_cache(user)
        return {"status": "deleted", "deleted": 1, "from": "chat"}

    # ---- the detector -----------------------------------------------------
    def comeback(self, user, text):
        """Keys of deleted facts whose fingerprints appear in `text`."""
        have = {fingerprint(user, w) for w in distinctive(text or "")}
        rows = self.db.execute("SELECT key,prints FROM tombstones WHERE user_id=%s", (user,)).fetchall()
        return sorted({k for k, prints in rows if prints and len(have & set(prints)) * 2 >= len(prints)})

    def residue(self, user):
        """Every store that still holds something this user asked to forget."""
        one = lambda q: "\n".join(r[0] for r in self.db.execute(q, (user,)).fetchall() if r[0])
        stores = {
            "facts": one("SELECT value FROM facts WHERE user_id=%s"),
            "summary": one("SELECT content FROM summaries WHERE user_id=%s"),
            "vectors": one("SELECT content FROM vectors WHERE user_id=%s"),
            "transcript": one("SELECT content FROM messages WHERE user_id=%s"),
            "cache": "\n".join(self.r.get(k) or "" for k in self.r.scan_iter(f"ctx:{user}*")),
        }
        return [name for name, text in stores.items() if self.comeback(user, text)]

    # ---- the worker's write -----------------------------------------------
    def commit_summary(self, user, epoch, content):
        """Returns (accepted, reason)."""
        lines = [l.strip("-• ").strip() for l in content.splitlines() if l.strip("-• ").strip()]
        vecs = embed(lines) if lines else []
        with self.db.transaction():
            now = self.db.execute("SELECT epoch FROM subjects WHERE user_id=%s FOR UPDATE", (user,)).fetchone()[0]
            if self.policy == "fence":
                if now != epoch:
                    return False, "stale_epoch"
                if self.comeback(user, content):
                    return False, "contains_forgotten"
            self.db.execute("INSERT INTO summaries VALUES (%s,%s,%s) ON CONFLICT (user_id) DO UPDATE "
                            "SET content=EXCLUDED.content, epoch=EXCLUDED.epoch", (user, content, epoch))
            self.db.execute("DELETE FROM vectors WHERE user_id=%s AND source='summary'", (user,))
            for l, v in zip(lines, vecs):
                self.db.execute("INSERT INTO vectors(user_id,source,content,embedding) VALUES (%s,'summary',%s,%s)", (user, l, v))
        self._drop_cache(user)
        return True, "committed"

    # ---- queue ------------------------------------------------------------
    def enqueue(self, job):
        self.r.incr("fp:pending")
        self.r.rpush("fp:summaries", json.dumps(job))

    def next_job(self, timeout=2):
        item = self.r.blpop("fp:summaries", timeout=timeout)
        return json.loads(item[1]) if item else None

    def job_done(self):
        self.r.decr("fp:pending")

    def pending(self):
        return int(self.r.get("fp:pending") or 0)
