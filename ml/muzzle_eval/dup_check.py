"""Check for byte-identical images, and for source-frame names shared across animals."""
from __future__ import annotations

import collections
import hashlib
import re

from common import list_images, load_json, read_bytes, save_json


def main() -> None:
    split = load_json("split.json")
    part_of = {a: p for p in ("dev", "test") for a in split[p]}
    by_hash, by_frame = collections.defaultdict(list), collections.defaultdict(set)
    for a, files in list_images().items():
        for f in files:
            by_hash[hashlib.md5(read_bytes(f)).hexdigest()].append((a, f))
            m = re.search(r"(DSCF|DJI_)(\d+)\.jpg$", f)
            if m:
                by_frame[m.group(0)].add(a)
    dup = [v for v in by_hash.values() if len(v) > 1]
    cross = [v for v in dup if len({a for a, _ in v}) > 1]
    shared = {k: sorted(v) for k, v in by_frame.items() if len(v) > 1}
    shared_cross_split = {k: v for k, v in shared.items() if len({part_of[a] for a in v}) > 1}
    res = {
        "n_identical_byte_groups": len(dup),
        "n_identical_groups_spanning_animals": len(cross),
        "identical_groups_spanning_animals": cross[:20],
        "n_source_frame_names_shared_by_>1_animal": len(shared),
        "n_animals_involved_in_shared_frame_names": len({a for v in shared.values() for a in v}),
        "n_shared_frame_names_crossing_dev_test": len(shared_cross_split),
        "examples": dict(list(shared.items())[:10]),
        "note": "Camera frame counters wrap and repeat across days, so a shared frame name does "
                "not prove the same photo; byte-identical groups are exact duplicates.",
    }
    save_json("dup_check.json", res)
    print({k: v for k, v in res.items() if not isinstance(v, (list, dict))})
    print(res["examples"])


if __name__ == "__main__":
    main()
