"""Whale benchmark: measures Espresso latency and SVG structure for the deep-zoom idea.

Run:  python3 whale_bench.py          (key from ESPRESSO_API_KEY or asked)
Saves every SVG to ./whale_bench/ and prints a table + label lists.
Answers: how slow is each picture type, and can we find clickable parts (labels / groups) in the SVG?
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://ls-espresso-openai-yezmxbhcwq-ew.a.run.app/v1/chat/completions"
OUT = Path(__file__).resolve().parent / "whale_bench"

# (level, kind, prompt, extra fields)
CASES = [
    ("L0 whale", "drawing", "a blue whale swimming, side view", {"labels": True}),
    ("L0 whale+photo", "drawing", "a humpback whale, side view", {"labels": True, "photo": True}),
    ("L1 anatomy", "diagram", "internal anatomy of a blue whale, labelled: heart, lungs, stomach, baleen plates, blowhole, spine", {}),
    ("L2 heart", "diagram", "the heart of a blue whale, labelled, with its four chambers and main blood vessels", {}),
    ("L2 baleen", "diagram", "cross-section of a baleen whale mouth showing baleen plates filtering krill, labelled", {}),
    ("L1 evolution", "chart", "timeline of whale evolution: Pakicetus 50 million years ago, Ambulocetus 49 million, Rodhocetus 47 million, Basilosaurus 40 million, modern whales today", {}),
    ("L1 migration", "map", "world map with the migration route of humpback whales from Antarctica to the coast of Brazil marked", {}),
    ("L1 population", "chart", "bar chart of the blue whale population before commercial whaling and today", {}),
]


def call(prompt, extra, key):
    body = {"model": "espresso", "messages": [{"role": "user", "content": prompt}], **extra}
    req = urllib.request.Request(API, data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return time.time() - t0, json.loads(r.read()), None
    except urllib.error.HTTPError as e:
        return time.time() - t0, None, f"{e.code} {e.read()[:200].decode(errors='replace')}"
    except Exception as e:  # timeout, network
        return time.time() - t0, None, str(e)


def analyse(svg):
    texts = [re.sub(r"<[^>]+>", "", t).strip() for t in re.findall(r"<text\b[^>]*>(.*?)</text>", svg, re.S)]
    return {
        "kb": len(svg.encode()) // 1024,
        "shapes": len(re.findall(r"<(path|rect|circle|ellipse|line|polyline|polygon)\b", svg)),
        "groups": len(re.findall(r"<g\b", svg)),
        "ids": len(re.findall(r'\sid="', svg)),
        "texts": [t for t in texts if t],
    }


def main():
    key = os.environ.get("ESPRESSO_API_KEY") or input("Paste your Espresso API key: ").strip()
    OUT.mkdir(exist_ok=True)
    results = [None] * len(CASES)

    def run(i):
        name, kind, prompt, extra = CASES[i]
        secs, data, err = call(prompt, extra, key)
        res = {"name": name, "kind": kind, "secs": secs, "err": err}
        if data:
            svg = data["choices"][0]["message"]["content"] or ""
            slug = re.sub(r"\W+", "_", name.lower()).strip("_")
            (OUT / f"{slug}.svg").write_text(svg, encoding="utf-8")
            res.update(analyse(svg), photo="generated_image" in data)
        results[i] = res
        print(f"  done: {name} ({secs:.1f}s){'  ERROR ' + err if err else ''}")

    print(f"Sending {len(CASES)} requests (staggered, max 2/s). Drawings can take minutes…")
    threads = []
    for i in range(len(CASES)):
        t = threading.Thread(target=run, args=(i,))
        t.start()
        threads.append(t)
        time.sleep(0.7)  # stay under 2 requests per second
    for t in threads:
        t.join()

    print(f"\n{'case':<16}{'kind':<9}{'sec':>6}{'KB':>6}{'shapes':>8}{'<g>':>6}{'ids':>6}{'labels':>8}  photo")
    for r in results:
        if r.get("err"):
            print(f"{r['name']:<16}{r['kind']:<9}{r['secs']:>6.1f}  ERROR: {r['err']}")
            continue
        print(f"{r['name']:<16}{r['kind']:<9}{r['secs']:>6.1f}{r['kb']:>6}{r['shapes']:>8}{r['groups']:>6}{r['ids']:>6}"
              f"{len(r['texts']):>8}  {'yes' if r.get('photo') else ''}")
    print("\nLabels found (these are the clickable 'zoom targets'):")
    for r in results:
        if not r.get("err"):
            print(f"  {r['name']}: {', '.join(r['texts'][:25]) or '(none)'}")
    (OUT / "report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSVGs + report.json saved in {OUT}. Send me report.json and 2-3 SVGs.")


if __name__ == "__main__":
    main()
