"""Input-view gate: frozen ImageNet MobileNetV3-Large features + multinomial logistic regression, 4 classes:
muzzle (close-up nose), rear_top (one cow's back/rump from behind-above), side (cow side view), other.

It is an INPUT CHECK for the muzzle and BCS models, not a general object detector. Classes are built only from the
permitted datasets; held-out groups are disjoint from training groups:
- muzzle: Xiong muzzle images; train = muzzle train+calib identities, test = muzzle test identities.
- rear_top: Ruchay centre-stall crops; split by animal (BCS animal_split.json: test animals held out).
- side: UBC frames with one whole cow; other: UBC frames with no cow, and parlour floor/equipment strips from
  Ruchay frames. UBC split by session (last 5 sessions in sorted order held out).
Usage: train_view_gate.py <muzzle.zip> <muzzle identity_split.json> <muzzle split.json> <bcs frames.csv> <bcs img dir>
       <bcs animal_split.json> <ubc manifest.csv> <ubc video dir> <segmenter.onnx> <out_dir> <seed>
"""
import csv, hashlib, io, json, random, sys, zipfile
from pathlib import Path
import numpy as np, torch, torch.nn as nn, torchvision, onnxruntime as ort
from PIL import Image
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.inference import gait

(mz, mids, msplit, bcsv, bimg, bsplit, uman, uvid, segp, out, SEED) = sys.argv[1:12]
out = Path(out); out.mkdir(parents=True, exist_ok=True); SEED = int(SEED); rng = random.Random(SEED)
CLASSES = ["muzzle", "rear_top", "side", "other"]
data = {"train": [], "test": []}

def add(part, img, cls): data[part].append((img.convert("RGB").resize((224, 224), Image.BILINEAR), CLASSES.index(cls)))

# muzzle
ids = json.load(open(mids)); sp = json.load(open(msplit)); z = zipfile.ZipFile(mz)
for part, keys in (("train", ids["train"] + ids["calib"]), ("test", ids["test"])):
    src = {**sp["dev"], **sp["test"]}
    for a in keys:
        for m in rng.sample(src[a], min(3, len(src[a]))): add(part, Image.open(io.BytesIO(z.read(m))), "muzzle")
# rear_top + other strips from parlour frames
bs = json.load(open(bsplit)); test_animals = set(bs["test"])
rows = [r for r in csv.DictReader(open(bcsv)) if r["file"]]; rng.shuffle(rows)
for r in rows[:1500]:
    part = "test" if r["animal_id"] in test_animals else "train"
    im = Image.open(Path(bimg) / r["file"]); w, h = im.size
    add(part, im.crop((int(w * .28), 0, int(w * .72), h)), "rear_top")
    if rng.random() < 0.3: add(part, im.crop((int(w * rng.uniform(0, .6)), int(h * .78), int(w * rng.uniform(.7, 1)), h)), "other")
# side / other from UBC
seg = ort.InferenceSession(segp, providers=["CPUExecutionProvider"])
man = list(csv.DictReader(open(uman))); sessions = sorted({r["session"] for r in man}); test_sess = set(sessions[-5:])
for r in man:
    part = "test" if r["session"] in test_sess else "train"
    frames, fps, *_ = gait.read_frames(str(Path(uvid) / r["file"]))
    pick = frames[::max(1, len(frames) // 24)]
    labs = gait.segment(seg, pick)
    side, other = [], []
    for f, l in zip(pick, labs):
        g = gait._frame_geometry(l, (0, 0, 640, 360))
        (side if g and g["inside"] and not g["multi"] else other if g is None else []).append(f)
    for f in side[:6]: add(part, Image.fromarray(f), "side")
    for f in other[:4]: add(part, Image.fromarray(f), "other")
print({p: np.bincount([c for _, c in v], minlength=4).tolist() for p, v in data.items()}, flush=True)

W = torchvision.models.MobileNet_V3_Large_Weights.IMAGENET1K_V2
bb = torchvision.models.mobilenet_v3_large(weights=W).eval()
class Feat(nn.Module):
    def __init__(self):
        super().__init__(); self.f, self.p = bb.features, bb.avgpool
        self.register_buffer("mean", torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1))
        self.register_buffer("std", torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1))
    def forward(self, x):
        x = (x.permute(0, 3, 1, 2).float() / 255.0 - self.mean) / self.std
        return torch.flatten(self.p(self.f(x)), 1)
feat = Feat().eval()
@torch.no_grad()
def F(items): return torch.cat([feat(torch.from_numpy(np.stack([np.asarray(i) for i, _ in items[k:k + 64]]))) for k in range(0, len(items), 64)]).numpy()
Xtr, ytr = F(data["train"]), np.array([c for _, c in data["train"]]); Xte, yte = F(data["test"]), np.array([c for _, c in data["test"]])
clf = LogisticRegression(max_iter=3000, C=1.0, class_weight="balanced").fit(Xtr, ytr)
P = clf.predict_proba(Xte); pred = P.argmax(1)
cm = confusion_matrix(yte, pred, labels=range(4)).tolist()
per = {c: {"recall": float((pred[yte == i] == i).mean()), "precision": float((yte[pred == i] == i).mean()) if (pred == i).any() else None, "n": int((yte == i).sum())} for i, c in enumerate(CLASSES)}
# acceptance at p >= 0.5 for the class a task needs
acc = {c: {"accept_true": float((P[yte == i, i] >= .5).mean()), "accept_false": float((P[yte != i, i] >= .5).mean())} for i, c in enumerate(CLASSES[:2])}
class Gate(nn.Module):
    def __init__(self):
        super().__init__(); self.feat = feat; self.lin = nn.Linear(960, 4)
        self.lin.weight.data = torch.tensor(clf.coef_, dtype=torch.float32); self.lin.bias.data = torch.tensor(clf.intercept_, dtype=torch.float32)
    def forward(self, x): return torch.softmax(self.lin(self.feat(x)), 1)
g = Gate().eval(); op = out / "view_gate_v1.onnx"
torch.onnx.export(g, torch.zeros(1, 224, 224, 3, dtype=torch.uint8), op, input_names=["rgb"], output_names=["probs"], opset_version=17, dynamo=False,
                  dynamic_axes={"rgb": {0: "n"}, "probs": {0: "n"}})
s = ort.InferenceSession(str(op), providers=["CPUExecutionProvider"])
parity = float(np.abs(s.run(None, {"rgb": np.stack([np.asarray(i) for i, _ in data["test"][:16]])})[0] - P[:16]).max())
rep = {"classes": CLASSES, "counts": {p: np.bincount([c for _, c in v], minlength=4).tolist() for p, v in data.items()},
       "test_confusion": cm, "per_class": per, "task_acceptance_at_0_5": acc, "onnx_vs_sklearn_max_abs_diff": parity,
       "sha256": hashlib.sha256(op.read_bytes()).hexdigest(), "torch": torch.__version__, "torchvision": torchvision.__version__, "seed": SEED,
       "weights": W.url}
json.dump(rep, open(out / "eval_view_gate_v1.json", "w"), indent=1); print(json.dumps(rep, indent=1))
