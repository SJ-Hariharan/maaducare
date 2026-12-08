"""Evaluate muzzle embedders on CALIB identities (selection + thresholds) and TEST identities (report only); export
the selected one to ONNX. Similarity = cosine similarity of L2-normalised embeddings: NOT a probability.

Test protocols (test identities never seen in training or threshold selection):
- verification on all pairs; stricter genuine subsets: cross-burst (DSCF frame gap > 20) and cross-camera (DSCF vs DJI)
- open-set identification: half the test identities enrolled with 3 photos each (first 3 by filename); queries are the
  remaining photos of enrolled animals (known) and all photos of the other half (new animals, must be rejected).
Usage: eval_export.py <zip> <split.json> <model_dir> <seed>
"""
import hashlib, io, json, platform, random, re, sys, time, zipfile
from pathlib import Path
import numpy as np, torch, torch.nn as nn, torch.nn.functional as F, torchvision, onnxruntime as ort
from PIL import Image
from sklearn.metrics import roc_auc_score, roc_curve

zp, sp, md, SEED = sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4])
split = json.load(open(sp)); ids = json.load(open(md / "identity_split.json")); z = zipfile.ZipFile(zp)
files = {**split["dev"], **split["test"]}
MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1); STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)

class Frozen(nn.Module):
    def __init__(self):
        super().__init__(); m = torchvision.models.resnet50(weights=torchvision.models.ResNet50_Weights.IMAGENET1K_V2); m.fc = nn.Identity(); self.bb = m
    def forward(self, x):
        x = (x.permute(0, 3, 1, 2).float() / 255.0 - MEAN) / STD
        return F.normalize(self.bb(x), dim=1)
class Tuned(nn.Module):
    def __init__(self):
        super().__init__(); m = torchvision.models.resnet50(); m.fc = nn.Identity(); self.bb = m
        self.proj = nn.Sequential(nn.Linear(2048, 512), nn.BatchNorm1d(512))
    def forward(self, x):
        x = (x.permute(0, 3, 1, 2).float() / 255.0 - MEAN) / STD
        return F.normalize(self.proj(self.bb(x)), dim=1)
tuned = Tuned(); tuned.load_state_dict(torch.load(md / "embedder_v1.pt")); tuned.eval()
models = {"frozen_resnet50": Frozen().eval(), "finetuned_resnet50_arcface": tuned}

def arr(m): return np.asarray(Image.open(io.BytesIO(z.read(m))).convert("RGB").resize((224, 224), Image.BILINEAR))
def items(part): return [(a, m) for a in ids[part] for m in files[a]]
dev = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
@torch.no_grad()
def embed(model, its):
    model.to(dev); out = []
    for i in range(0, len(its), 64):
        out.append(model(torch.from_numpy(np.stack([arr(m) for _, m in its[i:i + 64]])).to(dev)).cpu())
    model.cpu(); return torch.cat(out).numpy()

def cam(m): return "DJI" if "_DJI_" in m else "DSCF"
def frame(m):
    r = re.search(r"_(?:DSCF|DJI)_?(\d+)", m); return int(r.group(1)) if r else -1
def pairs(E, its):
    S = E @ E.T; a = np.array([x[0] for x in its]); iu = np.triu_indices(len(its), 1)
    same = (a[:, None] == a[None, :])[iu]; s = S[iu]
    c = np.array([cam(m) for _, m in its]); f = np.array([frame(m) for _, m in its])
    xcam = (c[:, None] != c[None, :])[iu]; far = (np.abs(f[:, None] - f[None, :]) > 20)[iu] & ~xcam
    return s, same, xcam, far
def eer(s, y):
    fpr, tpr, th = roc_curve(y, s); i = np.nanargmin(np.abs(fpr - (1 - tpr))); return float((fpr[i] + 1 - tpr[i]) / 2)
def thr_at_fpr(s_imp, fpr): return float(np.quantile(s_imp, 1 - fpr))

def open_set(E, its, accept, review, seed):
    rng = random.Random(seed); animals = sorted({a for a, _ in its}); rng.shuffle(animals)
    enrolled = set(animals[: len(animals) // 2])
    gal, q = {}, []
    for i, (a, m) in enumerate(its):
        if a in enrolled and len(gal.setdefault(a, [])) < 3 and sorted(files[a]).index(m) < 3: gal[a].append(i)
        else: q.append(i)
    names = sorted(gal); G = [E[gal[n]] for n in names]
    known = {"n": 0, "rank1": 0, "rank5": 0, "true_above_review": 0, "true_above_accept": 0, "wrong_above_accept": 0}
    unknown = {"n": 0, "any_above_review": 0, "any_above_accept": 0}
    for i in q:
        sc = np.array([float((g @ E[i]).max()) for g in G]); order = np.argsort(-sc); a = its[i][0]
        if a in enrolled:
            k = names.index(a); rank = int(np.where(order == k)[0][0]) + 1
            known["n"] += 1; known["rank1"] += rank == 1; known["rank5"] += rank <= 5
            known["true_above_review"] += sc[k] >= review; known["true_above_accept"] += sc[k] >= accept
            known["wrong_above_accept"] += any(sc[j] >= accept for j in range(len(names)) if j != k)
        else:
            unknown["n"] += 1; unknown["any_above_review"] += sc.max() >= review; unknown["any_above_accept"] += sc.max() >= accept
    rate = lambda d: {k: (v / d["n"] if k != "n" else v) for k, v in d.items()}
    return {"enrolled_animals": len(names), "templates_per_animal": 3, "known_queries": rate(known), "new_animal_queries": rate(unknown)}

report = {"seed": SEED, "identities": {k: len(v) for k, v in ids.items()}, "models": {}}
calib_its, test_its = items("calib"), items("test")
for name, model in models.items():
    Ec, Et = embed(model, calib_its), embed(model, test_its)
    sc, yc, _, _ = pairs(Ec, calib_its)
    review, accept = thr_at_fpr(sc[~yc], 0.01), thr_at_fpr(sc[~yc], 0.001)
    st, yt, xcam, far = pairs(Et, test_its)
    r = {"calib": {"auc": float(roc_auc_score(yc, sc)), "eer": eer(sc, yc)}, "thresholds_from_calib": {"review_fpr_1pct": review, "accept_fpr_0_1pct": accept},
         "test": {"auc": float(roc_auc_score(yt, st)), "eer": eer(st, yt), "n_genuine": int(yt.sum()), "n_impostor": int((~yt).sum()),
                  "at_review": {"tpr": float((st[yt] >= review).mean()), "fpr": float((st[~yt] >= review).mean())},
                  "at_accept": {"tpr": float((st[yt] >= accept).mean()), "fpr": float((st[~yt] >= accept).mean())}}}
    for lab, sub in (("cross_burst", far), ("cross_camera", xcam)):
        g = yt & sub
        r["test"][lab] = {"n_genuine": int(g.sum()), "n_animals": len({test_its[i][0] for i in set(np.where(yt)[0])}) if False else None,
                          "auc_vs_all_impostors": float(roc_auc_score(np.r_[np.ones(g.sum()), np.zeros((~yt).sum())], np.r_[st[g], st[~yt]])) if g.sum() else None,
                          "tpr_at_review": float((st[g] >= review).mean()) if g.sum() else None, "tpr_at_accept": float((st[g] >= accept).mean()) if g.sum() else None}
    r["test"]["open_set"] = open_set(Et, test_its, accept, review, SEED)
    report["models"][name] = r; print(name, json.dumps(r)[:900], flush=True)
sel = min(report["models"], key=lambda k: report["models"][k]["calib"]["eer"]); report["selected_on_calib_eer"] = sel
model = models[sel].eval(); op = md / "muzzle_embedder_v1.onnx"
torch.onnx.export(model, torch.zeros(1, 224, 224, 3, dtype=torch.uint8), op, input_names=["rgb"], output_names=["embedding"],
                  opset_version=17, dynamo=False, dynamic_axes={"rgb": {0: "n"}, "embedding": {0: "n"}})
s = ort.InferenceSession(str(op), providers=["CPUExecutionProvider"]); x = np.stack([arr(m) for _, m in test_its[:8]])
with torch.no_grad(): ref = model(torch.from_numpy(x)).numpy()
out = s.run(None, {"rgb": x})[0]; t0 = time.time()
for i in range(20): s.run(None, {"rgb": x[:1]})
report["onnx"] = {"file": op.name, "sha256": hashlib.sha256(op.read_bytes()).hexdigest(), "dim": int(out.shape[1]),
                  "max_abs_diff_vs_torch": float(np.abs(out - ref).max()), "cpu_ms_per_image": round((time.time() - t0) / 20 * 1000, 1)}
report["env"] = {"python": platform.python_version(), "torch": torch.__version__, "torchvision": torchvision.__version__, "onnxruntime": ort.__version__}
json.dump(report, open(md / "eval_muzzle_v1.json", "w"), indent=1, default=float); print("selected", sel, report["onnx"])
