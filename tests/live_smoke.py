"""Live smoke test: real Gemini calls (needs GEMINI_API_KEY). Run: python3 tests/live_smoke.py ["<topic>" [depth]]

For 3 topics x 2 depths, plus a pendulum on a synthetic picture with parts: propose a skeleton, compile it, then run the
compiled sim for 30 s with tests/simrun.py. A topic passes only when every state stays finite, no count quantity goes
below -1e-6 and, on the picture with parts, the sim binds at least one part. It prints process types, #quantities,
seconds and the number of Gemini calls the compile took (2 = a repair retry was needed: a warning, not a failure).
Not part of `unittest discover` (no test_ prefix).
"""
import os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import deepzoom  # noqa: E402
from tests.simrun import run  # noqa: E402

TOPICS = ["cellular respiration", "photosynthesis", "a mass on a spring"]
DEPTHS = ["basic", "deep"]
# A picture as the browser's part index describes it (indexParts.ts summary): the binding path meets the real model.
PENDULUM = "a simple pendulum"
PENDULUM_PARTS = [
    {"key": "pivot", "name": "pivot", "label": "Pivot", "note": "fixed point at the top", "bbox": [390, 90, 20, 20],
     "shapes": [{"t": "circle", "c": [400, 100], "r": 10}]},
    {"key": "string", "name": "string", "label": "String", "note": "hangs from the pivot", "bbox": [399, 100, 2, 300],
     "shapes": [{"t": "line", "from": [400, 100], "to": [400, 400]}]},
    {"key": "bob", "name": "bob", "label": "Bob", "note": "mass at the end of the string", "bbox": [370, 400, 60, 60],
     "shapes": [{"t": "circle", "c": [400, 430], "r": 30}]}]


def check_sim(ex, sim, parts):
    """Problems with a compiled explainer that the validators do not catch: it must run, and on a picture move."""
    counts = [q["id"] for q in ex["quantities"] if q.get("role") == "count" and q["id"] in {s["id"] for s in sim["state"]}]
    try:
        env = run(sim, 30, track_min=True)   # raises on a NaN or infinite state
    except AssertionError as e:
        return [str(e)]
    bad = [f"count {i} fell to {env['__min__'][i]:.3g}" for i in counts if env["__min__"][i] < -1e-6]
    if parts and not sim["bindings"]:
        bad.append("no binding on a picture with parts")
    return bad


def main():
    deepzoom.load_dotenv()
    if not os.environ.get("GEMINI_API_KEY"):
        raise SystemExit("GEMINI_API_KEY is missing (set it in the environment or in .env)")
    deepzoom.KEYS["gemini"] = os.environ["GEMINI_API_KEY"]
    deepzoom.CACHE.mkdir(exist_ok=True)

    calls = [0]
    real = deepzoom.gemini

    def counting(*a, **k):
        calls[0] += 1
        return real(*a, **k)
    deepzoom.gemini = counting

    topics = sys.argv[1:2] or TOPICS + [PENDULUM]   # optional filter: live_smoke.py "<topic>" [depth]
    depths = sys.argv[2:3] or DEPTHS
    runs = [(t, d, PENDULUM_PARTS if t == PENDULUM else []) for t in topics
            for d in (["moderate"] if t == PENDULUM and not sys.argv[2:3] else depths)]   # the picture: one depth is enough
    bad = 0
    for topic, depth, parts in runs:
        t0 = time.time()
        try:
            sk = deepzoom.api_explainer_propose({"topic": topic, "title": topic, "narration": "", "brief": "",
                                                 "parts": parts, "depth": depth})["skeleton"]
            calls[0] = 0
            res = deepzoom.api_explainer_compile({"topic": topic, "title": topic, "narration": "", "skeleton": sk,
                                                  "parts": parts, "viewBox": "0 0 800 600", "png": "",
                                                  "key": f"smoke-{topic}-{depth}", "fresh": True})
            ex = res["explainer"]
            types = sorted({p["type"] for p in ex["processes"]})
            n = calls[0]
            problems = check_sim(ex, res["sim"], parts)   # n can never exceed 2 (the compile tries twice): not a criterion
            ok = not problems
            print(f"{'ok  ' if ok else 'FAIL'} {topic:22} {depth:8} types={','.join(types)} "
                  f"quantities={len(ex['quantities'])} bindings={len(res['sim']['bindings'])} {time.time() - t0:.0f}s "
                  f"gemini_calls={n}{' (warning: repair retry)' if n >= 2 else ''}"
                  f"{'  ' + '; '.join(problems) if problems else ''}")
            bad += not ok
        except deepzoom.ApiError as e:
            bad += 1
            print(f"FAIL {topic:22} {depth:8} {time.time() - t0:.0f}s {e}")
        except Exception as e:
            bad += 1
            print(f"FAIL {topic:22} {depth:8} {time.time() - t0:.0f}s {type(e).__name__}: {e}")
    print(f"{len(runs) - bad}/{len(runs)} ok")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
