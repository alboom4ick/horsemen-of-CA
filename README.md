# Deep Zoom

Explore any topic by zooming deeper, one picture at a time. Built at Big Berlin Hack (F13 track).

- **F13 Espresso** draws every level as labelled vector art (drawings, textbook diagrams, charts, maps).
- **Gemini** plans each level, writes the narration and an exact picture prompt, gives 3 fixed directions per level, and fact-checks every finished picture.
- **Gradium** narrates (falls back to the browser voice without a key); narration is shown as subtitles.

Click any label to zoom into it, type `zoom in` for the level's 3 directions, `zoom out` to go back, or ask a question — every answer is a new picture. The **Journey** tab shows the whole exploration as a tree; click any node to jump back.

## Run

Needs only Python 3 (no packages).

```bash
python3 deepzoom.py
```

Keys come from the environment, a `.env` file next to the script, or are asked in the terminal:

```
ESPRESSO_API_KEY=...
GEMINI_API_KEY=...
GRADIUM_API_KEY=...      # optional
```

Optional: `GEMINI_MODEL` (default `gemini-3.8-flash`), `GRADIUM_VOICE_ID`, `PORT` (default 8020).

## Other tools

- `espresso_studio.py` — playground for Espresso requests with saved history.
- `whale_bench.py` — measures Espresso latency and SVG label structure.
