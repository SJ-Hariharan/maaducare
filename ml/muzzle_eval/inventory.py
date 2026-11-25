"""Count animals and images, read image sizes, record decode failures."""
from __future__ import annotations

import io
import statistics

from PIL import Image

from common import ZIP_PATH, list_images, read_bytes, save_json


def main() -> None:
    animals = list_images()
    per_animal = {a: len(fs) for a, fs in animals.items()}
    widths, heights, failures, formats = [], [], [], {}
    usable: dict[str, list[str]] = {}
    for a, files in animals.items():
        ok = []
        for f in files:
            try:
                with Image.open(io.BytesIO(read_bytes(f))) as im:
                    im.load()  # full decode, to catch truncated files
                    widths.append(im.width)
                    heights.append(im.height)
                    formats[im.format] = formats.get(im.format, 0) + 1
                ok.append(f)
            except Exception as e:  # noqa: BLE001
                failures.append({"file": f, "error": repr(e)})
        usable[a] = ok
    counts = sorted(per_animal.values())
    usable_counts = [len(v) for v in usable.values()]
    inv = {
        "source_zip": str(ZIP_PATH),
        "n_animals": len(animals),
        "n_image_files": sum(counts),
        "n_decoded": sum(usable_counts),
        "n_failed_to_load": len(failures),
        "failures": failures,
        "images_per_animal": {
            "min": min(counts), "median": statistics.median(counts),
            "mean": round(sum(counts) / len(counts), 2), "max": max(counts),
            "n_animals_with_lt2_usable": sum(1 for c in usable_counts if c < 2),
        },
        "width": {"min": min(widths), "median": statistics.median(widths), "max": max(widths)},
        "height": {"min": min(heights), "median": statistics.median(heights), "max": max(heights)},
        "formats": formats,
        "usable_files": usable,
    }
    save_json("inventory.json", inv)
    summary = {k: v for k, v in inv.items() if k not in ("usable_files", "failures")}
    print(summary)


if __name__ == "__main__":
    main()
