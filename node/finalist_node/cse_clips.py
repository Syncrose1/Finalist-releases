"""The CSE practice clips, voiced (1 Dec 2026, Raahat: Finalist is his only CSE preparation, and the real CSE is
audio-visual: you listen once and write). Each invented paper's script is rendered once by the node's own voice
engine, a fixed voice per speaker, and cached; the practice page plays it once at speaking pace. Lines that are only
SEEN (`act` with no `say`) are silent captions with a reading time, shown as what is on the screen.

    python3 -m finalist_node.cse_clips [paper id ...]   render (all clip papers by default) -> <data>/cse_clips/<id>/
"""
import asyncio, hashlib, json, re, struct, subprocess, sys, wave
from pathlib import Path

from . import server as srv

PAPERS = Path.home() / "Finalist" / "src" / "data" / "cse" / "papers"
FEMALE = re.compile(r"\b(mrs|ms|miss|mother|mum|sister|woman|lady|her|she|staff nurse)\b", re.I)
MALE = re.compile(r"\b(mr|father|dad|man|his|he)\b", re.I)


def clip_papers():
    out = {}
    for f in sorted(PAPERS.glob("*.json")):
        for p in json.loads(f.read_text()):
            if (p.get("stimulus") or {}).get("kind") == "video":
                out[p["id"]] = p
    return out


def _sex(who, paper):
    if FEMALE.search(who):
        return "female"
    if MALE.search(who):
        return "male"
    if who.lower().startswith("patient"):
        # the paper's patient: the first title used for them in the model answer or the question
        text = " ".join([*(b["heading"] + " " + " ".join(b["lines"]) for b in paper["model"][:2]), *paper["instructions"], paper["title"]])
        m = re.search(r"\b(Mrs|Ms|Miss|Mr)\b", text)
        return "male" if m and m.group(1) == "Mr" else "female" if m else "male"
    return None                      # a doctor: chosen to sound unlike the others


def cast(paper):
    vs = json.loads((Path(srv.CFG["data"]).expanduser() / "voice" / "voices" / "voices.json").read_text())
    pool = {"female": [v["id"] for v in vs if v["sex"] == "female"], "male": [v["id"] for v in vs if v["sex"] == "male"]}
    seed = sum(map(ord, paper["id"]))
    speakers = list(dict.fromkeys(l["who"] for l in paper["stimulus"]["lines"]))
    sexes = {w: _sex(w, paper) for w in speakers}
    known = [s for s in sexes.values() if s]
    out, used = {}, set()
    for w in speakers:
        sex = sexes[w] or ("male" if known.count("female") >= known.count("male") else "female")
        choices = [v for v in pool[sex] if v not in used] or pool[sex]
        out[w] = choices[seed % len(choices)]
        used.add(out[w])
    return out


async def _render(paper, out, log):
    import websockets
    voices = cast(paper)
    role = {w: f"s{i}" for i, w in enumerate(voices)}
    async with websockets.connect(f"ws://127.0.0.1:{srv.CFG['voice_port']}", max_size=None) as ws:
        await ws.send(json.dumps({"type": "hello", "voices": {role[w]: v for w, v in voices.items()}}))
        rate = None
        while rate is None:
            m = json.loads(await ws.recv())
            if m.get("type") == "error":
                raise RuntimeError(m.get("text"))
            rate = m.get("rate") if m.get("type") == "ready" else None
        lines = []
        for n, l in enumerate(paper["stimulus"]["lines"]):
            say = (l.get("say") or "").strip()
            if not say:                                   # seen, not heard: a caption with a reading time
                lines.append({"n": n, "who": l["who"], "act": l.get("act"), "file": None, "secs": max(2.0, len((l.get("act") or "").split()) / 3)})
                continue
            await ws.send(json.dumps({"type": "speak", "id": n + 1, "text": say, "role": role[l["who"]]}))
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
                        raise RuntimeError(f"{paper['id']} line {n}: {m['error']}")
                    break
            wav, ogg = out / f"{n:03d}.wav", out / f"{n:03d}.ogg"
            with wave.open(str(wav), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(pcm))
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), "-c:a", "libopus", "-b:a", "32k", str(ogg)], check=True)
            wav.unlink()
            lines.append({"n": n, "who": l["who"], "act": l.get("act"), "file": ogg.name, "secs": round(len(pcm) / 2 / rate, 2)})
        return voices, lines


def render(ids=None, log=print):
    papers = clip_papers()
    root = Path(srv.CFG["data"]).expanduser() / "cse_clips"
    srv.voice_up()
    for pid in ids or sorted(papers):
        p = papers[pid]
        out = root / pid
        out.mkdir(parents=True, exist_ok=True)
        for old in out.glob("*.ogg"):
            old.unlink()
        voices, lines = asyncio.run(_render(p, out, log))
        # the script it was rendered from, so a later edit to the paper shows the clip is stale
        stamp = json.dumps(p["stimulus"]["lines"], sort_keys=True)
        (out / "index.json").write_text(json.dumps({"paper": pid, "voices": voices, "lines": lines, "script": hashlib.sha1(stamp.encode()).hexdigest()[:12],
                                                    "total": round(sum(x["secs"] for x in lines), 1)}, indent=1))
        log(f"{pid}: {len(lines)} lines, {sum(x['secs'] for x in lines) / 60:.1f} min, {voices}")


def index(pid):
    try:
        return json.loads((Path(srv.CFG["data"]).expanduser() / "cse_clips" / pid / "index.json").read_text())
    except (OSError, ValueError):
        return None


if __name__ == "__main__":
    render(sys.argv[1:] or None)
