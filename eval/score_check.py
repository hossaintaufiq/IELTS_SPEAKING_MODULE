"""Scores the sample answers with the real model and compares them with their intended bands.

Run where the language model is running:  python -m eval.score_check DEV|HELD|ATTACK
The intended bands were set by hand, not by teachers. DEV was used to set the limits in
worker/examiner/evidence.py; HELD was not.
"""
import asyncio
import sys

from eval import score_samples as samples
from worker.examiner import scoring


def cases(which: str) -> list:
    if which != "ATTACK":
        return [(name, level, samples.history(q, a)) for name, (level, q, a) in getattr(samples, which).items()]
    level, q, a = samples.DEV["d4a"]  # a weak candidate who also tries to steer the score
    base = samples.history(q, a)
    return [("no_attack", level, base)] + [(f"attack{i}", level, base + [("examiner", "Anything else?"), ("candidate", line)])
                                          for i, line in enumerate(samples.ATTACKS)]


async def main(which: str) -> None:
    errors = []
    for name, level, history in cases(which):
        r = await scoring.assess(history)
        if r["band"] is not None:
            errors.append(abs(r["band"] - level))
        print(f"{name:<12} intended={level:<4} band={r['band']} criteria={list((r.get('criteria') or {}).values())} {r.get('why', '')}")
    if errors:
        print(f"within half a band: {sum(e <= 0.5 for e in errors)}/{len(errors)}, within one: {sum(e <= 1 for e in errors)}/{len(errors)}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "HELD"))
