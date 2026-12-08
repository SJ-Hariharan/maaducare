"""Versioned manifest for the UBC lameness-hierarchy videos (CC BY 4.0, doi:10.5683/SP3/QF1VTK).

One row per video = one cow (30 cows, 30 videos). Session = recording date + camera clip (MVI id); labels are the
5-expert mean gait score (1 = sound ... 5 = severely lame) from gs_response_combined_avg.csv. Nothing is relabelled.
Usage: build_manifest.py <ubc_dir> <out.csv>
"""
import csv, hashlib, io, sys, zipfile
from pathlib import Path

ubc, out = Path(sys.argv[1]), Path(sys.argv[2])
z = zipfile.ZipFile(ubc / "lameness_hierarchy.zip")
name = [n for n in z.namelist() if n.endswith("gs_response_combined_avg.csv")][0]
gs = {r["Cow"].strip(): float(r["GS"]) for r in csv.DictReader(io.TextIOWrapper(z.open(name), "utf-8-sig"))}
md5 = {r[1]: r[2] for r in csv.reader(open(ubc / "files.tsv"), delimiter="\t")}
rows = []
for f in sorted((ubc / "videos").glob("*.MP4")):
    parts = f.stem.split("_")
    cow = parts[-1]
    mvi = parts.index("MVI")
    session = "_".join(parts[: mvi + 2])
    data = f.read_bytes()
    assert hashlib.md5(data).hexdigest() == md5[f.name], f.name
    rows.append({"file": f.name, "cow": cow, "session": session, "gait_score": gs[cow],
                 "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "md5": md5[f.name]})
assert len({r["cow"] for r in rows}) == len(rows) == len(gs), "expect one video per labelled cow"
with open(out, "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0]))
    w.writeheader(); w.writerows(rows)
print(len(rows), "videos;", len({r['session'] for r in rows}), "sessions; label file", name)
