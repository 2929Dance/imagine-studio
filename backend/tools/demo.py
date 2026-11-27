"""Fills an empty gallery with a small demo set (for screenshots) by driving the running backend's HTTP API.

  uv run python tools/demo.py            # runs every step, skipping any whose result already exists in demo_state.json
  uv run python tools/demo.py --only 3   # just step 3

Jobs run one at a time, as in the app. Progress is saved to data/demo_state.json so the script can be re-run after a failure.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

API = "http://127.0.0.1:8000/api"
STATE = Path(__file__).parent.parent / "data" / "demo_state.json"

# kind, key, prompt, options. "src" names an earlier step whose first image/video becomes the source.
STEPS: list[dict] = [
    dict(key="lighthouse", tags="seascape, storm", kind="image", variants=2, aspect="3:2 (Photo)", mp=1.0,
         prompt="a lighthouse on a cliff in a storm at dusk", rate=1),
    dict(key="ramen", tags="city, night, neon", kind="image", variants=2, aspect="2:3 (Portrait Photo)", mp=1.0,
         prompt="a ramen stall in a rainy neon alley at night", rate=1),
    dict(key="greenhouse", tags="sci-fi, space", kind="image", variants=2, aspect="3:2 (Photo)", mp=1.0,
         prompt="an astronaut tending a greenhouse on Mars"),
    dict(key="fox", tags="animals, winter", kind="image", variants=2, aspect="2:3 (Portrait Photo)", mp=1.0,
         prompt="a red fox in a snowy birch forest at golden hour", rate=1),
    dict(key="islands", tags="fantasy, landscape", kind="image", variants=2, aspect="16:9 (Widescreen)", mp=1.0,
         prompt="floating islands with waterfalls above the clouds"),
    dict(key="lighthouse_video", tags="seascape, storm", kind="video", src="lighthouse", aspect="3:2 (Photo)", mp=0.32, duration=6,
         prompt="waves crash against the rocks as the lighthouse beam sweeps the clouds", rate=1),
    dict(key="ramen_video", tags="city, night, neon", kind="video", src="ramen", aspect="2:3 (Portrait Photo)", mp=0.32, duration=6,
         prompt="steam rises from the bowls while rain falls and the neon flickers", rate=1),
    dict(key="fox_video", tags="animals, winter", kind="video", src="fox", aspect="2:3 (Portrait Photo)", mp=0.32, duration=6,
         prompt="the fox trots through the snow and looks back at the camera"),
    dict(key="ramen_edit", tags="city, winter", kind="edit", src="ramen", prompt="make it snow instead of rain", rate=1),
    dict(key="snow_video", tags="city, winter", kind="video", src="ramen_edit", aspect="2:3 (Portrait Photo)", mp=0.32, duration=6,
         prompt="snowflakes drift past the lanterns as the steam curls up", rate=1),
    dict(key="mio_video", tags="summer", kind="video", aspect="2:3 (Portrait Photo)", mp=0.32, duration=6, refmod="mio_refMod",
         prompt="@mio_refMod walks through a field of sunflowers in summer, smiling at the camera", rate=1),
    dict(key="islands_video", tags="fantasy, landscape", kind="video", aspect="16:9 (Widescreen)", mp=0.32, duration=6,
         prompt="a cinematic flight past floating islands and waterfalls above the clouds"),
]


def wait(c: httpx.Client, job_id: str) -> dict:
    t0, last = time.time(), ""
    while True:
        j = c.get(f"{API}/jobs/{job_id}").json()
        line = f"{j['status']}/{j.get('stage')} {j.get('progress', 0):.0%}"
        if line != last:
            print(f"  [{time.time() - t0:5.0f}s] {line}", flush=True)
            last = line
        if j["status"] in ("done", "failed", "cancelled"):
            return j
        time.sleep(3)


def request_for(step: dict, state: dict) -> dict:
    prompt = step["prompt"].replace("@mio_refMod ", "").replace("@runa_refMod ", "")
    req: dict = {"kind": step["kind"], "prompt": prompt, "variants": step.get("variants", 1)}
    if step["kind"] == "image":
        req["image"] = {"aspect_ratio": step["aspect"], "megapixels": step["mp"]}
    elif step["kind"] == "video":
        v = {"aspect_ratio": step["aspect"], "megapixels": step["mp"], "duration": step["duration"]}
        if step.get("refmod"):
            v["refmods"] = [{"name": step["refmod"], "strength": 1.0}]
        req["video"] = v
    if step.get("src"):
        req["source_asset_id"] = state[step["src"]][0]
    return req


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", type=int, help="1-based step number")
    args = ap.parse_args()
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    with httpx.Client(timeout=30) as c:
        for n, step in enumerate(STEPS, 1):
            if (args.only and args.only != n) or step["key"] in state:
                continue
            print(f"[{n}/{len(STEPS)}] {step['kind']}: {step['prompt']}", flush=True)
            job = c.post(f"{API}/jobs", json=request_for(step, state))
            job.raise_for_status()
            j = wait(c, job.json()["id"])
            if j["status"] != "done":
                print("  FAILED:", j.get("error"), file=sys.stderr)
                sys.exit(1)
            ids = [a for r in j["renders"] for a in r["asset_ids"]]
            state[step["key"]] = ids
            STATE.write_text(json.dumps(state, indent=1))
            tags = [x.strip() for x in step.get("tags", "").split(",") if x.strip()]
            for a in ids:
                if tags:
                    c.put(f"{API}/assets/{a}/tags", json={"tags": sorted({*tags, *c.get(f"{API}/assets/{a}").json()["tags"]})}).raise_for_status()
            if step.get("rate"):
                c.put(f"{API}/assets/{ids[0]}/rating", json={"rating": step["rate"]}).raise_for_status()
            print("  ->", ids, flush=True)


main()
