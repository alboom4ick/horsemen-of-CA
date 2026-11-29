"""Live smoke test: real Gemini calls (needs GEMINI_API_KEY). Run: python3 tests/live_smoke.py

For 3 topics x 2 depths: propose a skeleton, compile it, print process types, #quantities, seconds and the number
of Gemini calls the compile took (2 = a repair retry was needed). Not part of `unittest discover` (no test_ prefix).
"""
import os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import deepzoom

TOPICS = ["cellular respiration", "photosynthesis", "a mass on a spring"]
DEPTHS = ["basic", "deep"]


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

    topics = sys.argv[1:2] or TOPICS      # optional filter: live_smoke.py "<topic>" [depth]
    depths = sys.argv[2:3] or DEPTHS
    total = len(topics) * len(depths)
    bad = 0
    for topic in topics:
        for depth in depths:
            t0 = time.time()
            try:
                sk = deepzoom.api_explainer_propose({"topic": topic, "title": topic, "narration": "", "brief": "",
                                                     "parts": [], "depth": depth})["skeleton"]
                calls[0] = 0
                res = deepzoom.api_explainer_compile({"topic": topic, "title": topic, "narration": "", "skeleton": sk,
                                                      "parts": [], "viewBox": "0 0 800 600", "png": "",
                                                      "key": f"smoke-{topic}-{depth}", "fresh": True})
                ex = res["explainer"]
                types = sorted({p["type"] for p in ex["processes"]})
                n = calls[0]
                ok = n <= 2
                print(f"{'ok  ' if ok else 'FAIL'} {topic:22} {depth:6} types={','.join(types)} "
                      f"quantities={len(ex['quantities'])} {time.time() - t0:.0f}s gemini_calls={n}"
                      f"{' (repair retry)' if n == 2 else ''}")
                bad += not ok
            except deepzoom.ApiError as e:
                bad += 1
                print(f"FAIL {topic:22} {depth:6} {time.time() - t0:.0f}s {e}")
            except Exception as e:
                bad += 1
                print(f"FAIL {topic:22} {depth:6} {time.time() - t0:.0f}s {type(e).__name__}: {e}")
    print(f"{total - bad}/{total} ok")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
