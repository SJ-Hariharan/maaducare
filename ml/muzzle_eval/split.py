"""Animal-level (open-set) dev/test split with a fixed seed."""
from __future__ import annotations

import random

from common import SEED, load_json, save_json

TEST_FRAC = 0.30


def main() -> None:
    inv = load_json("inventory.json")
    usable = inv["usable_files"]
    animals = sorted(usable)
    rng = random.Random(SEED)
    rng.shuffle(animals)
    n_test = round(len(animals) * TEST_FRAC)
    test = sorted(animals[:n_test])
    dev = sorted(animals[n_test:])
    assert not set(dev) & set(test)
    split = {
        "seed": SEED, "test_frac": TEST_FRAC,
        "dev": {a: usable[a] for a in dev},
        "test": {a: usable[a] for a in test},
    }
    for name in ("dev", "test"):
        files = split[name]
        split[f"{name}_summary"] = {
            "n_animals": len(files),
            "n_images": sum(len(v) for v in files.values()),
            "n_animals_lt2_images": sum(1 for v in files.values() if len(v) < 2),
        }
    save_json("split.json", split)
    print({k: v for k, v in split.items() if k.endswith("summary")})


if __name__ == "__main__":
    main()
