"""Sample frames from the Ruchay et al. dairy BCS dataset (Zenodo 20290988, CC BY 4.0) by HTTP range reads.

Per animal visit (animal_id + date) take up to K evenly spaced RGB frames, store a 640-px JPEG copy locally (never
committed, never redistributed) and record the source member, the sha256 of the original PNG bytes and the label.
Usage: sample_frames.py <Dataset.xlsx> <httpzip_dir> <out_dir> <K> <workers>
"""
import csv, hashlib, io, sys, threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import numpy as np, pandas as pd, cv2

xlsx, tools, out, K, WORKERS = sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
sys.path.insert(0, tools); from httpzip import open_remote_zip
BASE = "https://zenodo.org/records/20290988/files/"
ZIPS = {"06.12.2024": ["06.12.2024.zip"], "20.02.2025": ["20.02.2025.zip"], "20.03.2025": ["20.03.2025.zip"],
        "27.03.2025": ["27.03.2025.1.zip", "27.03.2025.2.zip"]}
(out / "img").mkdir(parents=True, exist_ok=True)
d = pd.read_excel(xlsx)
local = threading.local()

def zip_for(n):
    if not hasattr(local, "z"):
        local.z = {}
    if n not in local.z:  # opened lazily per thread and per archive (ZipFile is not thread-safe)
        z, _ = open_remote_zip(BASE + n + "?download=1")
        local.z[n] = (z, {m.replace("\\", "/"): m for m in z.namelist()})
    return local.z[n]

jobs = []
for (aid, date), g in d.sort_values("N").groupby(["animal_id", "data"]):
    g = g.reset_index(drop=True)
    picks = sorted(set(np.linspace(0, len(g) - 1, K + 2)[1:-1].round().astype(int))) if len(g) > K else range(len(g))
    for i in picks:
        r = g.iloc[i]
        jobs.append({"animal_id": int(aid), "date": date, "bcs": float(r["BCS"]), "frame": int(r["frame"]),
                     "member": r["RGB_path"].replace("\\", "/"), "n": int(r["N"])})
done = {row["n"] for row in csv.DictReader(open(out / "frames.csv")) if row["file"]} if (out / "frames.csv").exists() else set()
jobs = [j for j in jobs if str(j["n"]) not in done]
print(len(jobs), "to fetch", flush=True)

def fetch(j):
    for name in ZIPS[j["date"]]:
        z, idx = zip_for(name)
        # the 27.03.2025 archives store members without the leading date folder
        key = j["member"] if j["member"] in idx else j["member"].split("/", 1)[1]
        if key in idx:
            raw = z.read(idx[key])
            img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
            h, w = img.shape[:2]; s = 640 / max(h, w)
            small = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
            fn = f"{j['n']}.jpg"; cv2.imwrite(str(out / "img" / fn), small, [cv2.IMWRITE_JPEG_QUALITY, 92])
            return {**j, "zip": name, "src_sha256": hashlib.sha256(raw).hexdigest(), "src_w": w, "src_h": h, "file": fn}
    return {**j, "zip": None, "src_sha256": None, "src_w": 0, "src_h": 0, "file": None}

new = not (out / "frames.csv").exists()
with open(out / "frames.csv", "a", newline="") as fh, ThreadPoolExecutor(WORKERS) as ex:
    w = csv.DictWriter(fh, fieldnames=["n", "animal_id", "date", "bcs", "frame", "member", "zip", "src_sha256", "src_w", "src_h", "file"])
    if new: w.writeheader()
    for k, f in enumerate(as_completed([ex.submit(fetch, j) for j in jobs])):
        try: w.writerow(f.result()); fh.flush()
        except Exception as e: print("ERR", e, flush=True)
        if k % 100 == 0: print(k, flush=True)
