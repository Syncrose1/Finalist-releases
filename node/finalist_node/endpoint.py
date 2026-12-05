"""The node keeps its own address on the owner's account record (node_endpoints), 5 Dec 2026.

Until now only the owner's Finalist page wrote it, once per page load, after asking the node for its tunnel
address: if the page loaded before the tunnel was up, or never reloaded after a restart, the record kept a dead
address and the owner's other devices couldn't find the node (5 Dec: c1 lost the node after an update). The node
knows the moment its address changes, and sees the owner's signed-in requests every minute, so it writes the record
itself with the owner's own session (the table's rules let an owner update their own row; no service key here).
Every write and every failure is logged on the node's screen. The page still writes too (guests for a share)."""
import json
import threading
import time
import urllib.error
import urllib.request

_STATE = {"token": None, "exp": 0.0, "id": None, "email": None, "written": None, "busy": False}
_LOCK = threading.Lock()
_CFG, _URL, _LOG = {}, None, print


def setup(cfg, url_holder, log):
    """cfg: the node config (supabase_url, anon key); url_holder: tunnel.URL; log: the node's log."""
    global _URL, _LOG
    _CFG.update(cfg)
    _URL, _LOG = url_holder, log


def owner_seen(w, token, exp):
    """Called on every request the owner signs: keep the newest session, then make sure the record is current."""
    if not (w and w.owner and token):
        return
    with _LOCK:
        if exp > _STATE["exp"]:
            _STATE.update(token=token, exp=exp, id=w.id, email=w.email)
    ensure()


def ensure():
    """Write the address if it changed since the last write and a session is still good for a minute."""
    url = (_URL or {}).get("url")
    with _LOCK:
        if not url or url == _STATE["written"] or _STATE["busy"] or _STATE["exp"] < time.time() + 60:
            return
        _STATE["busy"] = True
        token, oid, email = _STATE["token"], _STATE["id"], _STATE["email"]
    threading.Thread(target=_write, args=(url, token, oid, email), daemon=True, name="endpoint").start()


def _rest(method, path, token, body, prefer):
    req = urllib.request.Request(f"{_CFG['supabase_url']}/rest/v1/{path}", method=method, data=json.dumps(body).encode(),
                                 headers={"apikey": _CFG["supabase_anon_key"], "Authorization": f"Bearer {token}",
                                          "Content-Type": "application/json", "Prefer": prefer})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read() or b"[]")


def _write(url, token, oid, email):
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    try:
        rows = _rest("PATCH", f"node_endpoints?owner_id=eq.{oid}", token, {"url": url, "updated_at": now}, "return=representation")
        if not rows:                                   # no record yet: create it (guests come from the page's share)
            _rest("POST", "node_endpoints", token, {"owner_id": oid, "url": url, "guests": [], "owner_email": email,
                                                     "updated_at": now}, "return=representation")
        with _LOCK:
            _STATE["written"] = url
        _LOG(f"your other devices will find this node at {url}")
    except urllib.error.HTTPError as e:
        _LOG(f"couldn't save this node's address to your account ({e.code}: {e.read()[:200].decode(errors='replace')}); retrying on your next request")
    except Exception as e:
        _LOG(f"couldn't save this node's address to your account ({type(e).__name__}: {e}); retrying on your next request")
    finally:
        with _LOCK:
            _STATE["busy"] = False
