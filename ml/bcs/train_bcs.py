"""Body-condition-score regression on the Ruchay et al. RGB frames (Zenodo 20290988, CC BY 4.0).

Input = centre stall crop (x 0.28-0.72 of the frame: the labelled cow stands in the centre stall of the elevated
rear-top parlour view). Label = vet BCS (5-point scale, observed 2.75-5.00). Split by ANIMAL (an animal's visits on
all dates stay in one part), seed 42: train 70% / calib 15% (selection, uncertainty) / test 15% (report only).
Models: B0 train-mean; B1 frozen ImageNet ResNet-50 features + ridge; M fine-tuned ResNet-50 regression (Huber).
Usage: train_bcs.py <frames.csv> <img_dir> <out_dir> <epochs> <seed>
"""
import csv, json, math, platform, random, sys, time
from collections import defaultdict
from pathlib import Path
import numpy as np, torch, torch.nn as nn, torchvision
from PIL import Image
import torchvision.transforms.v2 as T
from scipy.stats import spearmanr
from sklearn.linear_model import RidgeCV

fcsv, idir, out, EPOCHS, SEED = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
out.mkdir(parents=True, exist_ok=True); random.seed(SEED); np.random.seed(SEED); torch.manual_seed(SEED)
rows = [r for r in csv.DictReader(open(fcsv)) if r["file"]]
by_animal = defaultdict(list)
for r in rows: by_animal[r["animal_id"]].append(r)
animals = sorted(by_animal); rng = random.Random(SEED)
# stratify animals by their median BCS so every part spans the scale
strata = defaultdict(list)
for a in animals: strata[round(float(np.median([float(r["bcs"]) for r in by_animal[a]])) * 4) / 4].append(a)
part = {}
for s, al in sorted(strata.items()):
    rng.shuffle(al); n = len(al); nt, nc = round(n * 0.15), round(n * 0.15)
    for i, a in enumerate(al): part[a] = "test" if i < nt else "calib" if i < nt + nc else "train"
json.dump({k: sorted(a for a in animals if part[a] == k) for k in ("train", "calib", "test")}, open(out / "animal_split.json", "w"))
X0, X1 = 0.28, 0.72
def crop(path):
    im = Image.open(path).convert("RGB"); w, h = im.size
    return im.crop((int(w * X0), 0, int(w * X1), h)).resize((256, 320), Image.BICUBIC)
data = {k: [(crop(idir / r["file"]), float(r["bcs"]), r["animal_id"], r["date"]) for r in rows if part[r["animal_id"]] == k] for k in ("train", "calib", "test")}
print({k: (len(v), len({x[2] for x in v})) for k, v in data.items()}, flush=True)
MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
train_tf = T.Compose([T.RandomResizedCrop((288, 224), scale=(0.7, 1.0), ratio=(0.65, 0.9)), T.RandomHorizontalFlip(),
                      T.RandomRotation(8), T.ColorJitter(0.35, 0.35, 0.25, 0.03),
                      T.RandomApply([T.GaussianBlur(5, (0.1, 1.5))], p=0.2), T.ToImage(), T.ToDtype(torch.float32, scale=True), T.Normalize(MEAN, STD)])
eval_tf = T.Compose([T.Resize((288, 224)), T.ToImage(), T.ToDtype(torch.float32, scale=True), T.Normalize(MEAN, STD)])
dev = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")

def backbone():
    m = torchvision.models.resnet50(weights=torchvision.models.ResNet50_Weights.IMAGENET1K_V2); m.fc = nn.Identity(); return m

@torch.no_grad()
def embed(m, items, bs=32):
    m.eval().to(dev); outs = []
    for i in range(0, len(items), bs):
        outs.append(m(torch.stack([eval_tf(x[0]) for x in items[i:i + bs]]).to(dev)).float().cpu())
    return torch.cat(outs).numpy()

def visit_metrics(pred, items):
    """Average the frames of one animal visit, then score per visit (the unit a farmer would submit)."""
    g = defaultdict(list); y = {}
    for p, x in zip(pred, items): g[(x[2], x[3])].append(p); y[(x[2], x[3])] = x[1]
    P = np.array([np.mean(v) for v in g.values()]); Y = np.array([y[k] for k in g])
    per = {f"{s:.2f}": {"n": int((Y == s).sum()), "mae": float(np.abs(P[Y == s] - s).mean())} for s in sorted(set(Y))}
    return {"n_visits": len(Y), "mae": float(np.abs(P - Y).mean()), "rmse": float(np.sqrt(((P - Y) ** 2).mean())),
            "within_0_25": float((np.abs(P - Y) <= 0.25).mean()), "within_0_5": float((np.abs(P - Y) <= 0.5).mean()),
            "spearman": float(spearmanr(P, Y)[0]), "per_score": per}, P, Y

res = {}
ytr = np.array([x[1] for x in data["train"]])
for k in ("calib", "test"):
    res.setdefault("mean", {})[k] = visit_metrics(np.full(len(data[k]), ytr.mean()), data[k])[0]
fb = backbone(); F = {k: embed(fb, v) for k, v in data.items()}
rg = RidgeCV(alphas=np.logspace(-1, 4, 20)).fit(F["train"], ytr)
for k in ("calib", "test"):
    res.setdefault("frozen_ridge", {})[k] = visit_metrics(rg.predict(F[k]), data[k])[0]
print("baselines", {m: {k: round(v[k]["mae"], 3) for k in v} for m, v in res.items()}, flush=True)

class Reg(nn.Module):
    def __init__(self):
        super().__init__(); self.bb = backbone(); self.head = nn.Linear(2048, 1)
        nn.init.zeros_(self.head.weight); nn.init.constant_(self.head.bias, float(ytr.mean()))
    def forward(self, x): return self.head(self.bb(x)).squeeze(1)
model = Reg().to(dev)
opt = torch.optim.AdamW([{"params": model.bb.parameters(), "lr": 1e-4}, {"params": model.head.parameters(), "lr": 1e-3}], weight_decay=1e-4)
B = 32; steps = EPOCHS * math.ceil(len(data["train"]) / B)
sched = torch.optim.lr_scheduler.OneCycleLR(opt, [1e-4, 1e-3], total_steps=steps); lossf = nn.HuberLoss(delta=0.5)
best, log, t0 = None, [], time.time()
for ep in range(EPOCHS):
    model.train(); tr = data["train"][:]; random.shuffle(tr); tot = 0
    for i in range(0, len(tr), B):
        b = tr[i:i + B]; x = torch.stack([train_tf(z[0]) for z in b]).to(dev); y = torch.tensor([z[1] for z in b], device=dev)
        loss = lossf(model(x), y); opt.zero_grad(); loss.backward(); opt.step(); sched.step(); tot += loss.item() * len(b)
    model.eval()
    with torch.no_grad():
        pc = torch.cat([model(torch.stack([eval_tf(z[0]) for z in data["calib"][i:i + B]]).to(dev)).cpu() for i in range(0, len(data["calib"]), B)]).numpy()
    m = visit_metrics(pc, data["calib"])[0]["mae"]
    log.append({"epoch": ep + 1, "train_loss": tot / len(tr), "calib_visit_mae": m, "elapsed_s": round(time.time() - t0)}); print(log[-1], flush=True)
    if best is None or m < best[0]:
        best = (m, ep + 1); torch.save(model.state_dict(), out / "bcs_resnet50_best.pt")
model.load_state_dict(torch.load(out / "bcs_resnet50_best.pt")); model.eval()
def predict(items):
    with torch.no_grad():
        return torch.cat([model(torch.stack([eval_tf(z[0]) for z in items[i:i + B]]).to(dev)).cpu() for i in range(0, len(items), B)]).numpy()
mc, Pc, Yc = visit_metrics(predict(data["calib"]), data["calib"]); mt, Pt, Yt = visit_metrics(predict(data["test"]), data["test"])
res["finetuned"] = {"calib": mc, "test": mt, "selected_epoch": best[1]}
q10, q90 = np.quantile(Yc - Pc, [0.1, 0.9])
cover = float(((Yt >= Pt + q10) & (Yt <= Pt + q90)).mean())
res["finetuned"]["test_interval80_coverage"] = cover
head = {"crop_x": [X0, X1], "input_hw": [288, 224], "mean": MEAN, "std": STD, "interval_80": {"low": float(q10), "high": float(q90),
        "method": "calibration-animal visit residual quantiles"}, "train_range": [float(ytr.min()), float(ytr.max())],
        "scale": "Ferguson 5-point BCS (training labels 2.75-5.00)", "bands": {"low": 2.75, "high": 4.0}}
json.dump(head, open(out / "bcs_head_v1.json", "w"), indent=1)
json.dump({"results": res, "log": log, "seed": SEED, "epochs": EPOCHS, "device": str(dev), "split_counts": {k: [len(v), len({x[2] for x in v})] for k, v in data.items()},
           "env": {"python": platform.python_version(), "torch": torch.__version__, "torchvision": torchvision.__version__}}, open(out / "eval_bcs_v1.json", "w"), indent=1, default=float)
print(json.dumps({m: {k: (round(v[k]["mae"], 3) if isinstance(v.get(k), dict) else v.get(k)) for k in ("calib", "test")} for m, v in res.items()}), "coverage", cover)

# ---- ONNX export (normalisation inside the graph; input uint8 RGB [n, 288, 224, 3]) ----
import hashlib, onnxruntime as ort
class Deploy(nn.Module):
    def __init__(self, m):
        super().__init__(); self.m = m.cpu().eval()
        self.register_buffer("mean", torch.tensor(MEAN).view(1, 3, 1, 1)); self.register_buffer("std", torch.tensor(STD).view(1, 3, 1, 1))
    def forward(self, x):
        return self.m((x.permute(0, 3, 1, 2).float() / 255.0 - self.mean) / self.std)
dep = Deploy(model).eval(); op = out / "bcs_resnet50_v1.onnx"
torch.onnx.export(dep, torch.zeros(1, 288, 224, 3, dtype=torch.uint8), op, input_names=["rgb"], output_names=["bcs"],
                  opset_version=17, dynamo=False, dynamic_axes={"rgb": {0: "n"}, "bcs": {0: "n"}})
xs = np.stack([np.asarray(z[0].resize((224, 288), Image.BILINEAR)) for z in data["test"][:8]])
with torch.no_grad(): ref = dep(torch.from_numpy(xs)).numpy()
got = ort.InferenceSession(str(op), providers=["CPUExecutionProvider"]).run(None, {"rgb": xs})[0]
ev = json.load(open(out / "eval_bcs_v1.json"))
ev["onnx"] = {"file": op.name, "sha256": hashlib.sha256(op.read_bytes()).hexdigest(), "max_abs_diff_vs_torch": float(np.abs(got - ref).max()),
              "head_sha256": hashlib.sha256((out / "bcs_head_v1.json").read_bytes()).hexdigest()}
json.dump(ev, open(out / "eval_bcs_v1.json", "w"), indent=1, default=float); print("onnx", ev["onnx"])
