"""Fine-tune a muzzle-print embedder (ResNet-50 ImageNet + 512-d projection, ArcFace) on TRAIN identities only.

Split (identities, never images): the existing protocol's 70/30 dev/test split (ml/muzzle_eval/results/split.json,
seed 42) is kept; dev identities are divided again, seed 42, into train (75%) for fine-tuning and calib (25%) for
model selection and thresholds. Test identities are used only for the final report.
Phone-style augmentation: random crop/scale, rotation, colour/brightness jitter, blur, JPEG-like downscale, grey.
Usage: train_embed.py <zip> <split.json> <out_dir> <epochs> <seed>
"""
import io, json, math, platform, random, sys, time, zipfile
from pathlib import Path
import numpy as np, torch, torch.nn as nn, torch.nn.functional as F, torchvision
from PIL import Image
import torchvision.transforms.v2 as T

zp, sp, out, EPOCHS, SEED = sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
out.mkdir(parents=True, exist_ok=True)
random.seed(SEED); np.random.seed(SEED); torch.manual_seed(SEED)
split = json.load(open(sp)); z = zipfile.ZipFile(zp)
dev = sorted(split["dev"]); rng = random.Random(SEED); rng.shuffle(dev)
n_cal = round(len(dev) * 0.25); calib, train = sorted(dev[:n_cal]), sorted(dev[n_cal:])
ids = {"train": train, "calib": calib, "test": sorted(split["test"])}
json.dump(ids, open(out / "identity_split.json", "w"), indent=1)

def load(a, part):
    return [Image.open(io.BytesIO(z.read(m))).convert("RGB").resize((256, 256), Image.BICUBIC) for m in split[part][a]]
train_imgs = [(img, k) for k, a in enumerate(train) for img in load(a, "dev")]
print("train identities", len(train), "images", len(train_imgs), "calib", len(calib), "test", len(ids["test"]), flush=True)

MEAN, STD = [0.485, 0.456, 0.406], [0.229, 0.224, 0.225]
aug = T.Compose([T.RandomResizedCrop(224, scale=(0.55, 1.0), ratio=(0.75, 1.33)), T.RandomRotation(15),
                 T.ColorJitter(0.4, 0.4, 0.3, 0.03), T.RandomGrayscale(0.15),
                 T.RandomApply([T.GaussianBlur(5, (0.1, 2.0))], p=0.3),
                 T.RandomApply([T.Lambda(lambda im: im.resize((96, 96)).resize((224, 224)))], p=0.2),
                 T.ToImage(), T.ToDtype(torch.float32, scale=True), T.Normalize(MEAN, STD)])

class Embedder(nn.Module):
    def __init__(self):
        super().__init__()
        bb = torchvision.models.resnet50(weights=torchvision.models.ResNet50_Weights.IMAGENET1K_V2)
        bb.fc = nn.Identity(); self.bb = bb
        self.proj = nn.Sequential(nn.Linear(2048, 512), nn.BatchNorm1d(512))
    def forward(self, x):
        f = self.bb(x)
        return F.normalize(self.proj(f), dim=1), f

class ArcFace(nn.Module):
    def __init__(self, n, s=30.0, m=0.3):
        super().__init__(); self.W = nn.Parameter(torch.randn(n, 512) * 0.01); self.s, self.m = s, m
    def forward(self, e, y):
        cos = e @ F.normalize(self.W, dim=1).T
        th = torch.acos(cos.clamp(-1 + 1e-6, 1 - 1e-6))
        tgt = torch.cos(th + self.m)
        oh = F.one_hot(y, cos.shape[1]).bool()
        return F.cross_entropy(self.s * torch.where(oh, tgt, cos), y)

dev_ = torch.device("cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu")
model, head = Embedder().to(dev_), ArcFace(len(train)).to(dev_)
opt = torch.optim.AdamW([{"params": model.bb.parameters(), "lr": 1e-4},
                         {"params": list(model.proj.parameters()) + list(head.parameters()), "lr": 1e-3}], weight_decay=1e-4)
steps = EPOCHS * math.ceil(len(train_imgs) / 48); sched = torch.optim.lr_scheduler.OneCycleLR(opt, [1e-4, 1e-3], total_steps=steps)
log = []; t0 = time.time()
for ep in range(EPOCHS):
    model.train(); random.shuffle(train_imgs); tot = 0.0
    for i in range(0, len(train_imgs), 48):
        b = train_imgs[i:i + 48]
        if len(b) < 2: continue
        x = torch.stack([aug(im) for im, _ in b]).to(dev_); y = torch.tensor([k for _, k in b], device=dev_)
        loss = head(model(x)[0], y); opt.zero_grad(); loss.backward(); opt.step(); sched.step(); tot += loss.item() * len(b)
    log.append({"epoch": ep + 1, "loss": tot / len(train_imgs), "elapsed_s": round(time.time() - t0)}); print(log[-1], flush=True)
model.eval().cpu()
torch.save(model.state_dict(), out / "embedder_v1.pt")
json.dump({"log": log, "seed": SEED, "epochs": EPOCHS, "device": str(dev_), "torch": torch.__version__,
           "torchvision": torchvision.__version__, "python": platform.python_version(),
           "n_train_identities": len(train), "n_train_images": len(train_imgs)}, open(out / "train_log.json", "w"), indent=1)
