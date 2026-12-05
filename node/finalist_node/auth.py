"""Who is asking: a Finalist (Supabase) session, checked with Supabase itself.

The shared Syncratic project signs sessions with ES256, which the standard library can't verify, so
the node asks Supabase who a token belongs to (`GET /auth/v1/user`), the same check Binder's
middleware makes with `auth.getUser(token)`. Answers are cached until the token expires, so a
station's many requests cost one round trip.
"""
import base64
import hashlib
import json
import threading
import time
import urllib.error
import urllib.request

_CACHE, _LOCK = {}, threading.Lock()


class Who:
    def __init__(self, user, owner_id):
        self.id = user["id"]
        self.email = user.get("email") or ""
        meta = user.get("app_metadata") or {}
        self.owner = self.id == owner_id
        # the owner always sees their own material; anyone else only if flagged on their account
        self.privileged = self.owner or bool(meta.get("privileged"))

    def __repr__(self):
        return f"<{self.email or self.id}{' owner' if self.owner else ''}{' privileged' if self.privileged else ''}>"


def _expiry(token):
    """The token's own exp claim (read, not trusted: Supabase is what vouches for it)."""
    try:
        body = token.split(".")[1]
        return float(json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))).get("exp") or 0)
    except Exception:
        return time.time() + 60


def forget():
    """Drop cached answers (after pairing: who owns the node has changed)."""
    with _LOCK:
        _CACHE.clear()


class Unavailable(Exception):
    """Supabase couldn't be asked in time (5 Dec 2026: this PC's route to the sign-in service stalled for 20-40 s at
    a time; the check timed out, the request crashed, and the tunnel showed other devices a 502)."""


def who(token, cfg):
    """The account behind a session token, or None if Supabase doesn't recognise it. Raises Unavailable when
    Supabase can't be reached, unless this token was already vouched for and hasn't expired (a grace)."""
    if not token:
        return None
    key = hashlib.sha256(token.encode()).hexdigest()
    now = time.time()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] > now:
            return hit[1]
    req = urllib.request.Request(f"{cfg['supabase_url']}/auth/v1/user",
                                 headers={"apikey": cfg["supabase_anon_key"], "Authorization": f"Bearer {token}"})
    user, last = None, None
    for wait in (6, 8, 12):          # a stalled connection usually goes through at once on a fresh one
        try:
            user = json.load(urllib.request.urlopen(req, timeout=wait))
            break
        except urllib.error.HTTPError:
            return None
        except (urllib.error.URLError, OSError, ValueError) as e:
            last = e
    if user is None:
        with _LOCK:
            hit = _CACHE.get(key)
        if hit and len(hit) > 2 and hit[2] > now:   # vouched for before and not expired: let it through
            return hit[1]
        raise Unavailable(str(last))
    w = Who(user, cfg.get("owner_id"))
    with _LOCK:
        # 5 minutes, not the token's life: a privileged grant (or its removal) reaches the node within minutes (10 Nov 2026,
        # Yousif's grant didn't show for up to an hour). The token's own expiry is kept for the grace above.
        _CACHE[key] = (min(_expiry(token), now + 300), w, _expiry(token))
        if len(_CACHE) > 500:
            for k in [k for k, v in _CACHE.items() if (v[2] if len(v) > 2 else v[0]) <= now]:
                _CACHE.pop(k, None)
    return w
