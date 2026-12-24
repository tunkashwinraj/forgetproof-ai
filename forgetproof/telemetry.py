"""Sentry wiring. One place decides what leaves the process.

Personal values are never sent. Each one is replaced by a stable fingerprint such as
<home_address:3fa91c>, so a trace still shows *that* a deleted value came back, and
where, without the observability tool becoming one more undeleted copy.
"""
import contextlib, hashlib, json, os, re, threading, time
import sentry_sdk
from . import __version__

_lock = threading.Lock()
_values: dict[str, str] = {}


def register_value(label: str, value: str):
    """Mask `value` (any case) in everything we send from now on."""
    value = (value or "").strip()
    if len(value) < 5 or (value.isalpha() and value.casefold() in {"false", "never", "always"}):
        return   # masking "yes" or "no" would only garble the trace
    token = f"<{label}:{hashlib.sha256(value.casefold().encode()).hexdigest()[:6]}>"
    # The model may reuse the value as a memory name, e.g. work_at_acme_robotics.
    snake = re.sub(r"\W+", "_", value.casefold()).strip("_")
    with _lock:
        _values[value.casefold()] = token
        _values.setdefault(snake, token)


def mask(text) -> str:
    text = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    with _lock:
        items = sorted(_values.items(), key=lambda kv: -len(kv[0]))
    for value, token in items:
        text = re.sub(re.escape(value), token, text, flags=re.IGNORECASE)
    return text


def safe(v):
    """Last line of defence: every string attribute is masked, whoever set it."""
    return mask(v) if isinstance(v, str) else v


def init(service: str, policy: str, release: str = "dev"):
    dsn = os.getenv("SENTRY_DSN")
    if not dsn:
        return False
    sentry_sdk.init(
        dsn=dsn, traces_sample_rate=1.0, environment=os.getenv("FP_ENV", "lab"),
        release=f"forgetproof@{release}", server_name=service,
        # We build gen_ai spans by hand from masked text, so no library may capture raw content.
        default_integrations=False, auto_enabling_integrations=False,
        _experiments={"agent_setup_complete": True},
    )
    sentry_sdk.set_attribute("app.service", service)
    sentry_sdk.set_attribute("memory.policy", policy)
    sentry_sdk.set_tag("memory.policy", policy)
    return True


@contextlib.contextmanager
def span(op: str, name: str, **attrs):
    """Start a Sentry span, and keep the same masked record in a local file for the demo replay."""
    clean = {k: safe(v) for k, v in attrs.items() if v is not None}
    parent = sentry_sdk.get_current_span()
    start = time.time()
    with sentry_sdk.start_span(name=name, attributes={"sentry.op": op, **clean}) as s:
        rec = _Recorded(s, clean)
        status = "ok"
        try:
            yield rec
            status = rec.status_value
        except Exception as e:
            status = "error"
            rec.fail(type(e).__name__)
            raise
        finally:
            path = os.getenv("FP_SPAN_LOG")
            if path:
                row = {"trace_id": s.trace_id, "span_id": s.span_id,
                       "parent_id": parent.span_id if parent else None,
                       "op": op, "name": name, "start": start, "end": time.time(),
                       "status": status, "attributes": rec.attrs}
                with _lock, open(path, "a") as f:
                    f.write(json.dumps(row) + "\n")


class _Recorded:
    def __init__(self, span, attrs):
        self._span, self.attrs, self.status_value = span, attrs, "ok"

    def set_attribute(self, k, v):
        v = safe(v)
        self.attrs[k] = v
        self._span.set_attribute(k, v)

    def fail(self, kind):
        self.status_value = "error"
        self._span.status = "error"
        self.set_attribute("error.type", kind)


def messages(role: str, text: str) -> str:
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": mask(text)}]}])
