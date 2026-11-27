"""Manual end-to-end check: enhance a prompt with the LLM and render it through ComfyUI.

  uv run python tools/smoke.py image "a fox in the snow"
  uv run python tools/smoke.py video "a fox runs through snow" --duration 6
  uv run python tools/smoke.py video "she waves" --first-frame out.png --refmod mio_refMod
"""

from __future__ import annotations

import argparse
import asyncio
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app import workflows as w  # noqa: E402
from app.comfy import ComfyClient  # noqa: E402
from app.llm import LlmClient, system_prompt  # noqa: E402
from app.schemas import RefmodRef  # noqa: E402

BACKEND = Path(__file__).parent.parent
OUT = BACKEND / "data" / "smoke"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["image", "video"])
    ap.add_argument("prompt")
    ap.add_argument("--no-enhance", action="store_true")
    ap.add_argument("--duration", type=float, default=6.0)
    ap.add_argument("--megapixels", type=float)
    ap.add_argument("--first-frame", type=Path)
    ap.add_argument("--refmod")
    a = ap.parse_args()

    seed = random.randrange(2**32)
    prompt = a.prompt
    llm, comfy = LlmClient(), ComfyClient()
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        if not a.no_enhance:
            sys_text, _ = system_prompt(a.kind)
            user = a.prompt
            if a.kind == "video":
                mode = "I2VA" if a.first_frame else "T2VA"
                user = f"Mode: {mode}\nDuration: {a.duration:g} seconds\n\nUser request: {a.prompt}"
            t = time.time()
            prompt = await llm.complete(sys_text, user, seed)
            print(f"--- enhanced ({time.time() - t:.1f}s)\n{prompt}\n---")

        if a.kind == "image":
            graph = w.build_moss(
                w.load(BACKEND / "comfy_workflows" / "moss_image_api.json"),
                prompt=prompt, seed=seed, aspect_ratio="2:3 (Portrait Photo)",
                megapixels=a.megapixels or 1.0, prefix="smoke/image",
            )
        else:
            ff = await comfy.upload_image(a.first_frame.name, a.first_frame.read_bytes()) if a.first_frame else None
            graph = w.build_h3(
                w.load(BACKEND / "comfy_workflows" / "h3_refmod_api.json"),
                prompt=prompt, seed=seed, aspect_ratio="2:3 (Portrait Photo)",
                megapixels=a.megapixels or 0.32, duration=a.duration, prefix="smoke/video",
                first_frame=ff, refmods=[RefmodRef(name=a.refmod)] if a.refmod else None,
            )
        w.assert_valid(graph)

        t0, previews, last_pct = time.time(), 0, -1
        async for ev in comfy.run(graph):
            if ev["type"] == "progress":
                pct = int(100 * ev["value"] / ev["max"])
                if pct != last_pct and (pct % 10 == 0 or ev["value"] == ev["max"]):
                    print(f"[{time.time() - t0:6.1f}s] node {ev['node']}: {ev['value']}/{ev['max']}")
                    last_pct = pct
            elif ev["type"] == "preview":
                previews += 1
                (OUT / f"preview.{ev['mime'].split('/')[-1]}").write_bytes(ev["data"])
            elif ev["type"] == "node":
                print(f"[{time.time() - t0:6.1f}s] executing {ev['node']}")
            elif ev["type"] == "done":
                print(f"done in {time.time() - t0:.1f}s, {previews} preview frames")
                for nid, out in ev["outputs"].items():
                    for key in ("images", "videos", "gifs"):
                        for f in out.get(key, []):
                            dest = OUT / f"{a.kind}_{nid}_{f['filename']}"
                            dest.write_bytes(await comfy.fetch(f["filename"], f["subfolder"], f["type"]))
                            print("saved", dest)
    finally:
        await llm.aclose()
        await comfy.aclose()


asyncio.run(main())
