"""Renders a worked example run's voices once and caches them on the node (1 Dec 2026, Raahat: "render the voices once,
then save to Finalist Node cache for instant replaying"). Every line is spoken by the node's own voice engine, in a
fixed voice per role (the patient's by the case's sex, the examiner's usual one, and a young male voice for the
candidate that no patient uses), encoded small with ffmpeg, and listed with its duration.

    python3 -m finalist_node.worked_voice <run id>      -> <data>/worked/audio/<run id>/NNN.ogg + index.json
"""
import asyncio, json, struct, subprocess, sys, wave
from pathlib import Path

from . import server as srv

CANDIDATE, EXAMINER = "birmingham-man", "london-man"


def _voices(run):
    vs = json.loads((Path(srv.CFG["data"]).expanduser() / "voice" / "voices" / "voices.json").read_text())
    sex = ((run.get("case") or {}).get("person") or {}).get("sex") or ""
    pats = [v["id"] for v in vs if v["role"] == "patient" and v["id"] != CANDIDATE and v["sex"].startswith((sex or "x")[0].lower())]
    pats = pats or [v["id"] for v in vs if v["role"] == "patient" and v["id"] != CANDIDATE]
    # the same patient voice every time this run is rendered: chosen by the run's id, not at random
    return {"patient": pats[sum(map(ord, run["id"])) % len(pats)], "examiner": EXAMINER, "candidate": CANDIDATE}


async def _render(run, out, log):
    import websockets
    url = f"ws://127.0.0.1:{srv.CFG['voice_port']}"
    async with websockets.connect(url, max_size=None) as ws:
        await ws.send(json.dumps({"type": "hello", "voices": _voices(run), "patient": (run.get("case") or {}).get("person") or {}}))
        rate = None
        while rate is None:
            m = json.loads(await ws.recv())
            if m.get("type") == "error":
                raise RuntimeError(m.get("text"))
            if m.get("type") == "ready":
                rate = m["rate"]
        lines = []
        for n, t in enumerate(run["turns"]):
            role = {"you": "candidate"}.get(t["who"], t["who"])
            await ws.send(json.dumps({"type": "speak", "id": n + 1, "text": t["text"], "role": role}))
            pcm = bytearray()
            while True:
                m = await ws.recv()
                if isinstance(m, bytes):
                    if struct.unpack("<I", m[:4])[0] == n + 1:
                        pcm += m[4:]
                    continue
                m = json.loads(m)
                if m.get("type") == "spoken" and m.get("id") == n + 1:
                    if m.get("error"):
                        raise RuntimeError(f"line {n + 1}: {m['error']}")
                    break
            wav, ogg = out / f"{n:03d}.wav", out / f"{n:03d}.ogg"
            with wave.open(str(wav), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(pcm))
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), "-c:a", "libopus", "-b:a", "32k", str(ogg)], check=True)
            wav.unlink()
            secs = round(len(pcm) / 2 / rate, 2)
            lines.append({"n": n, "who": t["who"], "file": ogg.name, "secs": secs})
            log(f"  {n:03d} {t['who']:9s} {secs:5.1f}s")
        return lines


def render(run_id, log=print):
    wdir = Path(srv.CFG["data"]).expanduser() / "worked"
    run = json.loads((wdir / f"{run_id}.json").read_text())
    out = wdir / "audio" / run_id
    out.mkdir(parents=True, exist_ok=True)
    srv.voice_up()
    lines = asyncio.run(_render(run, out, log))
    (out / "index.json").write_text(json.dumps({"run": run_id, "voices": _voices(run), "lines": lines,
                                                "total": round(sum(x["secs"] for x in lines), 1)}, indent=1))
    log(f"-> {out} ({len(lines)} lines, {sum(x['secs'] for x in lines) / 60:.1f} min)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
    else:
        render(sys.argv[1])
