"""The CSE examiner (1 Dec 2026): marks a practice paper's neat page against that paper's own grid, the way the
school's examiners mark (important / desirable additional / icing on the cake, safety-critical vs minor errors for
prescribing), with the same "enough, not everything" rules as the OSCE marker. The page sends the paper (it is public in
Finalist's bundle) and the answer; nothing is stored here: the page tracks the result.
"""
import json

from . import stations as sim

SYSTEM = """You are an examiner for Southampton's final-year CSE (Clinical Summary Exam): a written task, handwritten in the real
exam, typed here. You mark one candidate's neat page against THIS paper's grid and model answer, fairly and specifically.

Rules (real UK finals marking):
- Mark each grid item from what the page actually says. Score 2 when the substance is there in any wording, 1 when it is
  partly there, 0 when absent. Never require the model answer's wording. A plan stated briefly is a plan.
- Credit what a safe, competent FY1 would write in the time: examiners judge whether the candidate did ENOUGH, not
  everything. Missing one important item is not an automatic fail; one clever detail without the important set is not
  excellence.
- Never mark spelling, handwriting or typing; mark structure (headings, order, succinctness) under written communication.
- A safety-critical error (from the paper's list, or anything equally dangerous on the page: a drug the patient is
  allergic to, a contraindicated drug, a dangerous dose, a missed emergency) fails the task whatever else is right.
- Nothing invented: a fact on the page that is not in the stimulus (an allergy, a result) is an error; say so.
- Grade A-F: A excellent (nearly all important + several desirable, well written), B good, C pass (most important items),
  D borderline pass (the just-acceptable FY1: the important set mostly there, safe), E borderline fail, F fail (unsafe or
  the task not done). Grade from the important items first, then the rest.
Address the candidate as "you". British English. Reply with JSON only."""

SCHEMA = sim._obj({
    "grade": {"type": "string", "enum": ["A", "B", "C", "D", "E", "F"]},
    "verdict": sim._str,
    "items": {"type": "array", "items": sim._obj({"item": sim._str, "band": {"type": "string", "enum": ["important", "desirable", "icing"]},
                                                  "score": {"type": "integer", "minimum": 0, "maximum": 2}, "note": sim._str})},
    "critical": {"type": "array", "items": sim._str},
    "errors": {"type": "array", "items": sim._str},
    "better": {"type": "array", "items": sim._str},
})


def mark(model, paper, answer):
    answer = (answer or "").strip()[:12000]
    if not answer:
        return {"grade": "F", "verdict": "Nothing was written on the neat page.", "items": [], "critical": [], "errors": [], "better": []}
    st = paper.get("stimulus") or {}
    stim = ("\n".join(f"{l.get('who')}: {('(' + l['act'] + ') ') if l.get('act') else ''}{l.get('say') or ''}" for l in st.get("lines") or [])
            if st.get("kind") == "video" else "\n".join(f"{s['heading']}\n{s['body']}" for s in st.get("sections") or []))
    grid = "\n".join(f"- [{band}] {x}" for band in ("important", "desirable", "icing") for x in (paper.get("grid") or {}).get(band) or [])
    prompt = (f"THE QUESTION ({paper.get('minutes')} minutes):\n" + "\n".join(paper.get("instructions") or []) +
              f"\n\nTHE STIMULUS ({'the clip, heard once' if st.get('kind') == 'video' else 'the notes'}):\n{stim}\n\n" +
              "".join(f"{m['title']}:\n{m['body']}\n\n" for m in paper.get("materials") or []) +
              f"THE DOCUMENT: {(paper.get('form') or {}).get('name')}\n\nTHE GRID:\n{grid}\n\n" +
              ("SAFETY-CRITICAL ERRORS ON THIS PAPER:\n" + "\n".join(f"- {x}" for x in paper.get("critical") or []) + "\n\n" if paper.get("critical") else "") +
              "THE MODEL ANSWER (for reference; any wording that carries the substance scores):\n" +
              "\n".join(f"{b['heading']}: " + " | ".join(b["lines"]) for b in paper.get("model") or []) +
              f"\n\nTHE CANDIDATE'S NEAT PAGE:\n{answer}\n\n"
              "Mark every grid item (same wording, its band, 0-2, a one-line note), list any safety-critical error committed "
              "(empty if none), other errors (invented facts, wrong values), the grade, a two- or three-sentence verdict, and "
              "the three changes that would most raise the mark next time.")
    return sim.ask(model, SYSTEM, prompt, effort="low", schema=SCHEMA)
