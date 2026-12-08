"""Choose the muzzle min_sharpness on CALIB identities only: originals vs Gaussian-blurred copies (sigma 4 and 8 px at
the source resolution) and size-relative blur (sigma = 0.5 % and 1 % of the short side), measured exactly as the sandbox does (centre square crop 0.9, 224x224, Laplacian variance).
Rule: the largest threshold that rejects at most 2 % of original calib photos whose short side is >= 600 px
(phone-like resolution; half the database photos are < 230 px and inherently soft, so they cannot calibrate a blur
check for phone captures). The sandbox separately requires a short side >= MIN_SIDE_PX for muzzle photos. Reports how many blurred copies pass.
Usage: blur_threshold.py <zip> <split.json> <identity_split.json> <out.json>"""
import io, json, sys, zipfile
from pathlib import Path
import numpy as np, cv2
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.inference import imaging
zp, sp, ip, outp = sys.argv[1:5]
z = zipfile.ZipFile(zp); split = json.load(open(sp)); ids = json.load(open(ip)); files = {**split["dev"], **split["test"]}
def sharp(img):
    c, _ = imaging.centre_crop(img, 1.0, 0.9); return imaging.sharpness(imaging.resize(c, 224, 224))
orig, b4, b8, r05, r10, sizes = [], [], [], [], [], []
for a in ids["calib"]:
    for m in sorted(files[a]):
        img = cv2.cvtColor(cv2.imdecode(np.frombuffer(z.read(m), np.uint8), cv2.IMREAD_COLOR), cv2.COLOR_BGR2RGB)
        side = min(img.shape[:2]); sizes.append(side); orig.append(sharp(img))
        b4.append(sharp(cv2.GaussianBlur(img, (0, 0), 4))); b8.append(sharp(cv2.GaussianBlur(img, (0, 0), 8)))
        r05.append(sharp(cv2.GaussianBlur(img, (0, 0), 0.005 * side))); r10.append(sharp(cv2.GaussianBlur(img, (0, 0), 0.01 * side)))
orig, b4, b8, r05, r10, sizes = map(np.array, (orig, b4, b8, r05, r10, sizes))
big = sizes >= 600
thr = float(np.quantile(orig[big], 0.02))
res = {"n_calib_photos": int(orig.size), "min_side_px_percentiles_5_50_95": np.percentile(sizes, [5, 50, 95]).tolist(),
       "original_sharpness_percentiles_1_2_5_50": np.percentile(orig, [1, 2, 5, 50]).round(2).tolist(),
       "n_phone_like_ge600px": int(big.sum()), "min_sharpness": round(thr, 2),
       "rejected_originals_ge600px": float((orig[big] < thr).mean()), "rejected_originals_all": float((orig < thr).mean()),
       "ge600px_passing": {"blur_sigma4": float((b4[big] >= thr).mean()), "blur_sigma8": float((b8[big] >= thr).mean()),
                           "blur_0.5pct_side": float((r05[big] >= thr).mean()), "blur_1pct_side": float((r10[big] >= thr).mean())}}
json.dump(res, open(outp, "w"), indent=1); print(json.dumps(res, indent=1))
