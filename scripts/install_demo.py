"""Initialize an empty data directory with the bundled demo gallery."""

import os
import shutil
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
ROOT = BACKEND.parent


def install_demo(source: Path, destination: Path) -> bool:
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.iterdir()):
        return False
    if not (source / "imagine.db").is_file() or not (source / "media").is_dir():
        raise FileNotFoundError(f"Incomplete demo data in {source}")

    def raise_walk_error(error: OSError) -> None:
        raise error

    for root, dirs, files in os.walk(source, onerror=raise_walk_error):
        relative = Path(root).relative_to(source)
        target = destination / relative
        for name in dirs:
            (target / name).mkdir()
        for name in files:
            with (Path(root) / name).open("rb") as src, (target / name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
    return True


def main() -> None:
    destination = Path(os.environ.get("IMAGINE_DATA_DIR", str(ROOT / "data")))
    if not destination.is_absolute():
        destination = BACKEND / destination
    try:
        installed = install_demo(BACKEND / "demo_data", destination)
    except OSError as exc:
        raise SystemExit(
            f"Demo initialization failed: {exc}. The data directory may contain a partial copy; "
            "inspect it before retrying."
        ) from exc
    print(f"    {'Installed demo gallery in' if installed else 'Keeping existing data in'} {destination}")


if __name__ == "__main__":
    main()
