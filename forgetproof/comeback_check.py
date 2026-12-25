"""Copy this into your own agent. It raises a Sentry issue when a forgotten detail is saved again.

    forgot(user_id, "48 Larkspur Lane")     # when the user asks you to forget it
    check(user_id, text)                    # every time anything writes to memory

It keeps keyed hashes, never the detail itself. Call check() inside your write span and
the issue links straight to the trace that did it. A reworded detail can slip past.
"""
import hashlib, hmac, os, re
import sentry_sdk

KEY = os.getenv("FORGET_KEY", "change-me").encode()
# Words too common to identify anyone. Add your own.
COMMON = set("the and for with every street avenue lane road number".split())
forgotten = {}   # user -> list of sets. Keep this in your database.


def prints(user, text):
    words = re.findall(r"\w{3,}", text.lower().replace(",", ""))
    return {hmac.new(KEY, f"{user}|{w}".encode(), hashlib.sha256).hexdigest() for w in words if w not in COMMON}


def forgot(user, value):
    forgotten.setdefault(user, []).append(prints(user, value))


def check(user, text):
    seen = prints(user, text)
    back = any(p and 2 * len(p & seen) >= len(p) for p in forgotten.get(user, []))
    if back:
        sentry_sdk.capture_message("A forgotten detail came back", level="error")
    return back
