"""Downloads one folder of a Hugging Face repo (a ComfyUI custom node that is not on GitHub) to a destination.

    python fetch_hf_node.py REPO REVISION FOLDER DEST

The revision is a commit, so the node does not change under a setup that has already run. Run it through
`uv run --no-project --with huggingface_hub python fetch_hf_node.py ...` (the setup scripts do).
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from huggingface_hub import snapshot_download

STAMP = ".hf-revision"


def main(repo: str, revision: str, folder: str, dest: str) -> None:
    target = Path(dest)
    stamp = target / STAMP
    if stamp.is_file() and stamp.read_text(encoding="utf8").strip() == revision:
        print(f"{target.name} already at {revision[:8]}")
        return
    with tempfile.TemporaryDirectory() as tmp:
        snapshot_download(repo, revision=revision, allow_patterns=[f"{folder}/*"], local_dir=tmp)
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(Path(tmp) / folder, target, ignore=shutil.ignore_patterns(".cache"))
    stamp.write_text(revision, encoding="utf8")
    print(f"{target.name} at {revision[:8]}")


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
