"""Gallery-level (open-set) thresholds for the deployed muzzle embedder, using the DEPLOYED preprocessing.

Why: thresholds set at a per-pair false-match rate (eval_export.py) are too permissive for a gallery. A query is
compared with every enrolled animal, so with 20-40 animals a new animal crosses a 1 %-per-pair threshold most of
the time. Here the review/accept thresholds are chosen on CALIB identities only (repeated random galleries) so
that a NEW animal gets any candidate at or above the threshold in at most 5 % (review) / 1 % (accept) of queries.
Test identities are used only to report the result, at several gallery sizes.

Preprocessing is exactly backend/app/inference/muzzle_embed.py (centre square crop 0.9, 224x224, ONNX), and images
the sandbox would reject (brightness, sharpness, view gate) are excluded the same way, so numbers describe what the
website does. Known-animal queries are reported for all photos and for "cross-burst" photos only (no enrolled photo
of that animal from the same camera within 20 frames), because burst neighbours are near-duplicates.
Similarity is cosine similarity: NOT a probability.
Usage: open_set_thresholds.py <zip> <split.json> <identity_split.json> <model_dir with muzzle_embedder_v1.onnx,
       view_gate_v1.onnx> <registry quality json> <out.json> <seed>
"""
import io, json, random, re, sys, tempfile, zipfile
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.inference import imaging, muzzle_embed

zp, sp, ip, mdir, qjson, outp, SEED = sys.argv[1:8]
SEED = int(SEED); z = zipfile.ZipFile(zp); split = json.load(open(sp)); ids = json.load(open(ip))
files = {**split["dev"], **split["test"]}; mdir = Path(mdir)
import hashlib
def _sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
entry = {"quality": json.loads(qjson), "extra_files": {"view_gate": {"file": "view_gate_v1.onnx", "sha256": _sha(mdir / "view_gate_v1.onnx")}}}
model = mdir / "muzzle_embedder_v1.onnx"

def cam(m): return "DJI" if "_DJI_" in m else "DSCF"
def frame(m):
    r = re.search(r"_(?:DSCF|DJI)_?(\d+)", m); return int(r.group(1)) if r else -1

def embed_part(part):
    out, rejected = [], {}
    with tempfile.TemporaryDirectory() as td:
        for a in ids[part]:
            for m in sorted(files[a]):
                p = Path(td) / "x.jpg"; p.write_bytes(z.read(m))
                r = muzzle_embed.run(input_path=p, kind="image", model_path=model, model_dir=mdir, entry=entry)
                if r["status"] != "ok":
                    rejected[r["quality"]["reason"]] = rejected.get(r["quality"]["reason"], 0) + 1; continue
                out.append((a, m, np.asarray(r["output"]["embedding"], dtype=np.float32)))
    print(part, "accepted", len(out), "rejected", rejected, flush=True)
    return out, rejected

def trial(its, n_enrol, rng):
    animals = sorted({a for a, _, _ in its}); rng.shuffle(animals); enrolled = set(animals[:n_enrol])
    gal = {}
    for i, (a, m, _) in enumerate(its):
        if a in enrolled and len(gal.setdefault(a, [])) < 3: gal[a].append(i)
    names = sorted(n for n in gal if gal[n]); G = [np.stack([its[i][2] for i in gal[n]]) for n in names]
    gi = {i for v in gal.values() for i in v}
    known, new = [], []
    for i, (a, m, e) in enumerate(its):
        if i in gi: continue
        sc = np.array([float((g @ e).max()) for g in G])
        if a in enrolled:
            k = names.index(a)
            near = any(cam(its[j][1]) == cam(m) and abs(frame(its[j][1]) - frame(m)) <= 20 for j in gal[a])
            wrong = float(np.delete(sc, k).max()) if len(sc) > 1 else -1.0
            known.append((sc[k], wrong, int((sc > sc[k]).sum()) + 1, near))
        else:
            new.append(float(sc.max()))
    return known, new

def collect(its, n_enrol, reps, seed):
    rng = random.Random(seed); K, N = [], []
    for _ in range(reps):
        k, n = trial(its, n_enrol, rng); K += k; N += n
    return K, np.array(N)

calib, rej_c = embed_part("calib"); test, rej_t = embed_part("test")
n_cal = len({a for a, _, _ in calib}) // 2
Kc, Nc = collect(calib, n_cal, 30, SEED)
review = float(np.quantile(Nc, 0.95)); accept = float(np.quantile(Nc, 0.99))

def report(K, N, review, accept):
    t = np.array([k[0] for k in K]); w = np.array([k[1] for k in K]); r = np.array([k[2] for k in K]); near = np.array([k[3] for k in K])
    def known(mask):
        if not mask.any(): return None
        return {"n": int(mask.sum()), "rank1": float((r[mask] == 1).mean()), "true_above_review": float((t[mask] >= review).mean()),
                "true_above_accept": float((t[mask] >= accept).mean()),
                "wrong_animal_above_review": float((w[mask] >= review).mean()), "wrong_animal_above_accept": float((w[mask] >= accept).mean())}
    return {"known_all": known(np.ones(len(K), bool)), "known_cross_burst": known(~near),
            "new_animal": {"n": int(len(N)), "any_above_review": float((N >= review).mean()), "any_above_accept": float((N >= accept).mean())}}

res = {"seed": SEED, "preprocessing": "backend/app/inference/muzzle_embed.py (centre square crop 0.9, 224, view gate + quality checks)",
       "rejected_by_quality": {"calib": rej_c, "test": rej_t},
       "calib": {"identities": len({a for a, _, _ in calib}), "gallery_animals": n_cal, "repeats": 30,
                 "rule": "review = 95th percentile, accept = 99th percentile of the best similarity of NEW-animal queries"},
       "thresholds": {"review": round(review, 4), "accept": round(accept, 4)},
       "calib_check": report(Kc, Nc, review, accept), "test": {}}
for g in (10, 20, 40):
    Kt, Nt = collect(test, g, 30, SEED + g)
    res["test"][f"gallery_{g}"] = report(Kt, Nt, review, accept)
json.dump(res, open(outp, "w"), indent=1); print(json.dumps(res, indent=1))
