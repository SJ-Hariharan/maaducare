#!/usr/bin/env bash
# Rebuild the demo / full-stack journey media (docs/submission/SAMPLE_MEDIA.md) from the original CC BY 4.0 datasets.
# Nothing here is shipped: the output directory stays outside the repository.
# Usage: make_e2e_media.sh <ubc video dir> <muzzle zip> <bcs sample dir (frames.csv + img/)> <bcs animal_split.json> <out dir>
# Needs: ffmpeg, python3 with opencv-python and numpy.
set -euo pipefail
V="$1"; MZ="$2"; BCS="$3"; SPLIT="$4"; OUT="$5"
mkdir -p "$OUT"; cd "$OUT"
A="$V/280521_pm_MVI_0180_short_27_5087.MP4"   # lame cow (expert GS 3.87); in the lameness training set
B="$V/010421_MVI_0114_short_12_6025.MP4"

cp "$A" walk_ubc_5087.mp4   # the original file, unmodified
# Negative videos (each must make the lameness model abstain or the sandbox refuse the file)
ffmpeg -loglevel error -y -ss 2.5 -t 1.5 -i "$A" -c:v libx264 -an neg_too_short.mp4
ffmpeg -loglevel error -y -i "$A" -vf "transpose=1,scale=-2:1080" -c:v libx264 -an neg_rotated.mp4
ffmpeg -loglevel error -y -i "$A" -i "$B" -filter_complex "[0:v]scale=960:540[a];[1:v]scale=960:540[b];[a][b]hstack" -t 6 -c:v libx264 -an neg_two_cows.mp4
head -c 150000 "$A" > neg_truncated.mp4
ffmpeg -loglevel error -y -sseof -1.2 -i "$B" -c:v libx264 -an x1.mp4
ffmpeg -loglevel error -y -stream_loop 1 -i x1.mp4 -c:v libx264 -an x2.mp4
ffmpeg -loglevel error -y -stream_loop 1 -i x2.mp4 -c:v libx264 -an neg_cow_leaving.mp4
rm -f x1.mp4 x2.mp4

python3 -I - "$MZ" "$BCS" "$SPLIT" "$A" <<'PY'
import csv, json, shutil, sys, zipfile
import cv2, numpy as np
mz, bcs, split, a = sys.argv[1:5]
z = zipfile.ZipFile(mz)
def member(name):
    hits = [m for m in z.namelist() if m.endswith("/" + name) or m == name]
    assert len(hits) == 1, (name, hits); return z.read(hits[0])
# Test identities only (never used for training or thresholds): cattle_0600 enrol (DSCF) + query (DJI), cattle_0300 new
for src, dst in [("cattle_0600_DSCF3910.jpg", "muzzle_0600_enrol_1.jpg"), ("cattle_0600_DSCF3911.jpg", "muzzle_0600_enrol_2.jpg"),
                 ("cattle_0600_DSCF3913.jpg", "muzzle_0600_enrol_3.jpg"), ("cattle_0600_DJI_0141.jpg", "muzzle_0600_query_dji.jpg")]:
    open(dst, "wb").write(member(src))
first300 = sorted(m for m in z.namelist() if "/cattle_0300" in m or m.startswith("cattle_0300"))
first300 = [m for m in first300 if m.lower().endswith(".jpg")][0]
open("muzzle_newanimal_query.jpg", "wb").write(z.read(first300))
m = cv2.imread("muzzle_0600_enrol_1.jpg")
cv2.imwrite("neg_muzzle_dark.jpg", (m * 0.12).astype("uint8"))
cv2.imwrite("neg_muzzle_blur.jpg", cv2.GaussianBlur(m, (0, 0), 12))
cap = cv2.VideoCapture(a); cap.set(cv2.CAP_PROP_POS_FRAMES, 30); ok, f = cap.read(); assert ok
cv2.imwrite("neg_side_frame.jpg", f)
# BCS: first frame (by animal, file) of a TEST animal in each band
test = set(json.load(open(split))["test"])
rows = sorted((r for r in csv.DictReader(open(f"{bcs}/frames.csv")) if r["file"] and r["animal_id"] in test),
              key=lambda r: (r["animal_id"], r["file"]))
picked = {}
for r in rows:
    b = float(r["bcs"])
    for k, (lo, hi) in {"low": (0, 3.0), "mid": (3.25, 3.75), "high": (4.0, 9)}.items():
        if lo <= b <= hi and k not in picked: picked[k] = r
for k, r in picked.items():
    shutil.copy(f"{bcs}/img/{r['file']}", f"bcs_test_{k}_{r['animal_id']}_bcs{r['bcs']}.jpg")
PY
ls -la "$OUT"
