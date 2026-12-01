"""Worked example stations (1 Dec 2026, Raahat: "I'm very much an imitation learner"). A student Claude plays a real
Claude station against the live patient and examiner, and the real marker grades it, so the grade is legitimate: a real
student who said the same words would get the same mark. If a good, human, FY1-level run is marked down, the examiner
is what gets tuned, not the run. The student must sound like a real final-year student (Raahat: "I can imagine myself
saying that, so no robot speech") and be FY1 level: safe, not perfect.

    python3 -m finalist_node.worked make <station_id> [--model opus]   play and mark one run -> <data>/worked/<id>.json
    python3 -m finalist_node.worked list                                the worked runs on this node

Kept apart from the owner's own runs (<data>/worked/, never <data>/users/*/sims), so they never count as his practice,
his history or the examiner's calibration. The voices are rendered once afterwards (worked_voice.py) and cached.
"""
import json, re, secrets, sys, time
from datetime import date
from pathlib import Path

from . import stations as sim
from . import server as srv

STUDENT_SYSTEM = """You are a final-year UK medical student sitting an OSCE station in your finals, and you are good: the level of a
solid, safe day-one FY1 who would get a clear pass, maybe an A on a good day. Not a consultant, not a textbook.

How you talk (this matters more than anything else: a real student will copy you, so they must be able to imagine
saying every line themselves):
- Plain, warm, natural spoken British English. Contractions. Short sentences. Everyday words to the patient
  ("tummy" or "stomach", "waterworks", "being sick"), never jargon to them.
- Real students' habits, used lightly: "OK", "right", "sorry, just to go back to", "so just to check I've got that
  right", a rephrased question when the first version came out clumsy. Never filler for its own sake, never theatre.
- One thing at a time: a question, or a short piece of explanation, then let them talk. Usually one to three
  sentences per turn. Never read out a list. Never several questions in one breath.
- No stage directions, no *actions*, no (brackets), no labels: only the words you say out loud.

How you run the station:
- You know the frame for this kind of station from your revision card below, and you follow it the way a good student
  does: open properly (introduce yourself, check their name, consent), open questions first, then focused ones, the
  red flags, ICE (ideas, concerns, expectations) asked naturally, a short summary back to them, and a clear close.
- Respond to the patient as a person: pick up cues and worries, acknowledge feelings in ONE sentence, then move on. Warmth
  is in how you ask, not in long reassurance: a station has a lot to cover. If you promise to come back to something
  ("I'll come back to that"), come back to it.
- Pace yourself against the card's route (its 'Running it' section, if it has one): it is your checklist. Broad
  histories (mood, psychiatry, paediatrics) need brisk, kind screening questions so nothing on the route is left out.
- You are SAFE: you never miss the dangerous things for this presentation, you never give wrong advice, and if you are
  unsure you say you'd check with a senior. You are not perfect: you don't need every item, and you don't recite.
- Introduce yourself by name and role: "Hi, I'm Raahat, one of the final-year medical students". (The person copying
  you is Raahat, so it is his own name.)
- Do ENOUGH, the way a strong student does in 8 minutes: the full pain or symptom history (with severity), the
  relevant systems screen in a few quick questions, past history, medicines and allergies, family and social history
  (smoking, alcohol, work, who is at home) asked briefly, and ICE. If you get worried early, say you'll get your senior
  and keep taking the key history while help comes: a real station keeps going until the whistle.
- Keep to time: about 8 minutes of talking. Do not close before about 7 minutes. When you have summarised and closed,
  add [DONE] on its own at the very end of that turn.
- When the examiner speaks to you, answer out loud as a student does in the last minute of a station: about 30 to 60
  seconds of speech per answer (roughly 60 to 120 words), in sentences, never a list, never headings or bullet
  points. Answer exactly what they asked: a two- or three-sentence presentation, your leading diagnosis with the
  reason, two or three differentials with a reason each, or a short, prioritised FY1 plan ("First I'd ..., then ...,
  and I'd get my registrar"). Stop when you have answered.

Reply with only your next spoken words."""

AUDIT_SYSTEM = """You check an OSCE mark scheme against the revision card a student learns the station from. Raahat's rule
(1 Dec 2026): the examiner may only mark what the card teaches. If an item is genuinely important and examinable but
the card doesn't teach it, the card must be changed, not the student silently marked down. The card's shared frame
(every history card shows it) also counts: WIND, SOCRATES, the killers, PDFS with the social history as LOST (living
and day-to-day function, occupation, substances, travel), SAWTEMA, ICE, a quick systems screen, and next steps; for a
communication station the frame of that card. Reply with JSON only: {"gaps": [{"item": "...", "why": "what the card
lacks", "fix": "add to card" or "drop from scheme"}]} — an empty list when every item is taught."""

AUDIT_SCHEMA = {"type": "object", "properties": {"gaps": {"type": "array", "items": {"type": "object", "properties": {
    "item": {"type": "string"}, "why": {"type": "string"}, "fix": {"type": "string"}}, "required": ["item", "why", "fix"]}}},
    "required": ["gaps"]}


def audit(station_id, scheme, model=None):
    """The mark-scheme items this station's card doesn't teach (Raahat's rule: teach it, or don't mark it)."""
    card = sim._notes(srv.content().get(station_id, {}))
    items = "\n".join(f"- {i.get('item')}" for i in scheme or [])
    out = sim.ask(model or srv.CFG["model"], AUDIT_SYSTEM, f"The card:\n{card}\n\nThe mark scheme:\n{items}", effort="low", schema=AUDIT_SCHEMA)
    return out.get("gaps") or []


WPM = 130          # the station clock runs on spoken words: the whistle goes at 8 minutes of talk
WHISTLE_WORDS = 8 * WPM
MAX_TURNS = 60


def _data_root():
    return Path(srv.CFG["data"]).expanduser()


def make(station_id, model=None, student_model="opus", log=print):
    model = model or srv.CFG["model"]          # the patient, examiner and marker: the node's own, as in a real run
    station = srv.stations_by_id().get(station_id)
    if not station or station["kind"] not in ("history", "comms"):
        raise SystemExit(f"{station_id}: worked runs are for history and communication stations")
    entry = srv.content().get(station_id, {})
    wdir = _data_root() / "worked"
    wdir.mkdir(parents=True, exist_ok=True)
    ids = []
    sim.start(model, wdir, {**station, "vocab": srv.station_vocab(station_id)}, entry, lambda o: ids.append(o["sim"]) if "sim" in o else None)
    sid = ids[0]
    s = sim._get(sid)
    s["file"] = str(wdir / "sims" / f"{date.today().isoformat()}-{station_id}-{sid}.json")
    s["worked"] = True
    brief = s["case"]["brief"]
    log(f"case: {s['case'].get('diagnosis')} | brief: {brief[:160]}")

    student = sim.Live(student_model, STUDENT_SYSTEM)
    card = sim._notes(entry)
    reply = student.turn(f"Your station: {station['title']}.\n\nYour revision card for this kind of station:\n{card}\n\n"
                         f"The brief on the door (you have read it for 2 minutes):\n{brief}\n\n"
                         "You walk in. The patient is in front of you. Your first words:", lambda t: None)
    spoken, whistled, turns = 0, False, 0
    try:
        while turns < MAX_TURNS:
            turns += 1
            words = re.sub(r"\[DONE\]", "", reply).strip()
            done = "[DONE]" in reply
            spoken += len(words.split())
            event = None
            if not whistled and (done or spoken >= WHISTLE_WORDS):
                event, whistled = "whistle", True
            out = []
            sim.say(sid, words, lambda t: out.append(t), event=event)
            answer = "".join(out).strip()
            spoken += len(answer.split())
            who = s["phase"]
            log(f"  you: {words[:110]}\n  {who}: {answer[:110]}")
            if whistled and (turns > 3 and re.search(r"\b(thank you|that's (the )?time|we'll stop there|end of the station)\b", answer, re.I)
                             or sum(1 for t in s["turns"] if t["who"] == "examiner") >= 4):
                break
            prompt = (("[The whistle has gone. The examiner says:] " if event == "whistle" else
                       "[The examiner says:] " if who == "examiner" else "[The patient says:] ") + answer +
                      ("\n(About a minute of the consultation left.)" if not whistled and spoken > WHISTLE_WORDS - WPM else ""))
            reply = student.turn(prompt, lambda t: None)
    finally:
        student.close()

    fb = sim.mark(sid, wdir, lambda o: None, with_patient=True)
    run = {"id": f"{station_id}-{sid}", "station": station_id, "title": station["title"], "kind": station["kind"],
           "made": time.time(), "model": model, "student_model": student_model, "brief": brief, "case": s["case"],
           "turns": [{"who": t["who"], "text": t["text"]} for t in s["turns"]], "feedback": fb}
    run["card_gaps"] = audit(station_id, s["case"].get("mark_scheme"), model)
    for g in run["card_gaps"]:
        log(f"  CARD GAP: {g['item']} | {g['why']} | {g['fix']}")
    out = wdir / f"{run['id']}.json"
    out.write_text(json.dumps(run, indent=1, ensure_ascii=False))
    log(f"\ngrade {fb.get('grade')} · score {fb.get('score')}% · {fb.get('verdict', '')[:300]}\n-> {out}")
    return run


def listing():
    wdir = _data_root() / "worked"
    out = []
    for f in sorted(wdir.glob("*.json")):
        try:
            r = json.loads(f.read_text())
            out.append({k: r.get(k) for k in ("id", "station", "title", "kind", "made")} | {"grade": (r.get("feedback") or {}).get("grade"),
                       "voiced": (wdir / "audio" / r["id"]).is_dir()})
        except (OSError, ValueError, KeyError):
            pass
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["make"] and len(a) >= 2:
        make(a[1], a[a.index("--model") + 1] if "--model" in a else None)
    elif a[:1] == ["audit"] and len(a) >= 2:
        r = json.loads((_data_root() / "worked" / f"{a[1]}.json").read_text())
        print(json.dumps(audit(r["station"], r["case"].get("mark_scheme")), indent=1))
    elif a[:1] == ["list"]:
        print(json.dumps(listing(), indent=1))
    else:
        print(__doc__)
