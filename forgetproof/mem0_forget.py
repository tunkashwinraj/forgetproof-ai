"""Mem0, but delete() also cleans the messages the memory came from.

    from forgetproof.mem0_forget import ForgetfulMemory
    m = ForgetfulMemory.from_config(config)   # then use it exactly like mem0.Memory

Why: Mem0 keeps the last ten raw messages and shows them to the model on every add().
delete() removes the memory but not those messages, so the next add() can save it again.
Written for mem0ai 2.2.1. It relies on two internals (`_delete_memory` and the SQLite
tables `messages` and `history`), so re-run tests/test_mem0_forget.py when you upgrade.
Not covered: AsyncMemory, an add() already running during the delete, and your own logs.
"""
import hashlib, re
from mem0 import Memory
from mem0.memory.main import _build_session_scope

SCOPE = ("user_id", "agent_id", "run_id")


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _words(text):
    return set(re.findall(r"\d{2,}|[^\W\d_]{5,}", text.lower().replace(",", "")))


class ForgetfulMemory(Memory):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        with self.db._lock:
            self.db.connection.execute("CREATE TABLE IF NOT EXISTS memory_sources (memory_id TEXT, message_hash TEXT)")
            self.db.connection.commit()

    def add(self, messages, **kwargs):
        """Remember which messages each new memory came from. Only hashes are stored."""
        result = super().add(messages, **kwargs)
        batch = messages if isinstance(messages, list) else [messages]
        texts = [m if isinstance(m, str) else m.get("content") for m in batch]
        hashes = [_hash(t) for t in texts if isinstance(t, str)]
        with self.db._lock:
            self.db.connection.executemany("INSERT INTO memory_sources VALUES (?, ?)", [
                (r["id"], h) for r in result.get("results", []) if r.get("id") for h in hashes])
            self.db.connection.commit()
        return result

    def _delete_memory(self, memory_id, existing_memory=None):   # delete() and delete_all() both end up here
        found = existing_memory or self.vector_store.get(vector_id=memory_id)
        payload = (found.payload if found else None) or {}
        out = super()._delete_memory(memory_id, existing_memory)
        scope = _build_session_scope({k: payload[k] for k in SCOPE if payload.get(k)})
        words, db = _words(payload.get("data", "")), self.db.connection
        with self.db._lock:
            sources = {h for (h,) in db.execute("SELECT message_hash FROM memory_sources WHERE memory_id = ?", (memory_id,))}
            for mid, content in db.execute("SELECT id, content FROM messages WHERE session_scope = ?", (scope,)).fetchall():
                # The messages it was made from, plus any recent message that repeats its telling words.
                # Dropping one too many only costs the model a little short-term context.
                if _hash(content or "") in sources or words & _words(content or ""):
                    db.execute("DELETE FROM messages WHERE id = ?", (mid,))
            db.execute("DELETE FROM memory_sources WHERE memory_id = ?", (memory_id,))
            db.execute("UPDATE history SET old_memory = NULL, new_memory = NULL WHERE memory_id = ?", (memory_id,))
            db.commit()
        return out
