"""Frozen ImageNet CNN embeddings + cosine similarity, evaluated on held-out animals.

Usage: python embed_eval.py --backbone resnet50|mobilenet_v3_large
"""
from __future__ import annotations

import argparse
import io
import platform
import time

import numpy as np
import torch
import torchvision
from PIL import Image
from torchvision import transforms as T

from common import CACHE_DIR, SEED, load_json, read_bytes, save_json
from metrics import identification_from_scores, loo_map, platt_calibration, verification_report

torch.manual_seed(SEED)
np.random.seed(SEED)

TF = T.Compose([T.Resize((224, 224), antialias=True), T.ToTensor(),
                T.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225])])


def build(name: str) -> torch.nn.Module:
    if name == "resnet50":
        m = torchvision.models.resnet50(weights=torchvision.models.ResNet50_Weights.IMAGENET1K_V2)
        m.fc = torch.nn.Identity()  # avgpool output, 2048-d
    elif name == "mobilenet_v3_large":
        m = torchvision.models.mobilenet_v3_large(
            weights=torchvision.models.MobileNet_V3_Large_Weights.IMAGENET1K_V2)
        m.classifier = torch.nn.Identity()  # avgpool output, 960-d
    else:
        raise SystemExit(f"unknown backbone {name}")
    return m.eval()


def load(path) -> torch.Tensor:
    with Image.open(io.BytesIO(read_bytes(path))) as im:
        return TF(im.convert("RGB"))


@torch.inference_mode()
def embed_all(model, files, device, bs=32) -> np.ndarray:
    out = []
    for i in range(0, len(files), bs):
        x = torch.stack([load(f) for f in files[i:i + bs]]).to(device)
        out.append(torch.nn.functional.normalize(model(x), dim=1).cpu().numpy())
        if (i // bs) % 20 == 0:
            print(f"  embedded {i + len(files[i:i + bs])}/{len(files)}", flush=True)
    return np.concatenate(out).astype(np.float32)


@torch.inference_mode()
def time_single(model, files, device, n=50) -> dict:
    for f in files[:5]:
        model(load(f).unsqueeze(0).to(device))  # warm-up
    pre, fwd = [], []
    for f in files[5:5 + n]:
        t0 = time.perf_counter()
        x = load(f).unsqueeze(0).to(device)
        t1 = time.perf_counter()
        torch.nn.functional.normalize(model(x), dim=1).cpu()
        t2 = time.perf_counter()
        pre.append(t1 - t0)
        fwd.append(t2 - t1)
    tot = np.array(pre) + np.array(fwd)
    return {"device": str(device), "torch_threads": torch.get_num_threads(), "n_images": len(tot),
            "batch_size": 1,
            "decode_preprocess_ms_mean": 1000 * float(np.mean(pre)),
            "forward_ms_mean": 1000 * float(np.mean(fwd)),
            "total_ms_mean": 1000 * float(np.mean(tot)),
            "total_ms_median": 1000 * float(np.median(tot)),
            "total_ms_p95": 1000 * float(np.percentile(tot, 95))}


def pairs(E: np.ndarray, lab: np.ndarray):
    S = E @ E.T
    iu = np.triu_indices(len(lab), k=1)
    return S, S[iu], (lab[iu[0]] == lab[iu[1]]).astype(int), iu


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backbone", default="resnet50")
    args = ap.parse_args()
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    split = load_json("split.json")
    model = build(args.backbone).to(device)

    res = {"backbone": args.backbone, "device": str(device), "seed": SEED,
           "input": "RGB resized to 224x224, ImageNet normalisation, GAP, L2-normalised",
           "score": "cosine similarity", "platform": platform.platform(),
           "torch": torch.__version__, "torchvision": torchvision.__version__}
    data = {}
    for part in ("dev", "test"):
        files = [f for a in split[part] for f in split[part][a]]
        lab = np.array([a for a in split[part] for _ in split[part][a]])
        cache = CACHE_DIR / f"{args.backbone}_{part}.npy"
        t0 = time.perf_counter()
        if cache.exists():
            E = np.load(cache)
            res[f"{part}_embed_wallclock_s"] = "cached"
        else:
            print(f"embedding {part}: {len(files)} images")
            E = embed_all(model, files, device)
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            np.save(cache, E)
            res[f"{part}_embed_wallclock_s"] = round(time.perf_counter() - t0, 1)
        data[part] = (E, lab, files)

    (Ed, ld, _), (Et, lt, ft) = data["dev"], data["test"]
    _, ds, dl, _ = pairs(Ed, ld)
    St, ts, tl, iu = pairs(Et, lt)
    res["pairs"] = "all unordered pairs within each split (no sampling)"
    res["verification"] = verification_report(ds, dl, ts, tl)
    res["calibration"] = platt_calibration(ds, dl, ts, tl)

    # Identification: gallery = first file (sorted name) of each test animal, rest are queries.
    animals = sorted(set(lt))
    g_idx = [int(np.where(lt == a)[0][0]) for a in animals]
    q_idx = [i for i in range(len(lt)) if i not in set(g_idx)]
    res["identification_gallery1"] = identification_from_scores(
        St[np.ix_(q_idx, g_idx)], lt[q_idx], lt[g_idx])
    res["identification_gallery1"]["protocol"] = (
        "gallery = first image (sorted filename) per test animal; all other test images are "
        "queries; mAP with 1 gallery item per animal = mean reciprocal rank")
    res["retrieval_leave_one_out"] = loo_map(St, lt)

    # Failure analysis: hardest test pairs.
    rel = lambda i: ft[i]  # noqa: E731
    imp = np.where(tl == 0)[0]
    gen = np.where(tl == 1)[0]
    top_imp = imp[np.argsort(-ts[imp])[:5]]
    low_gen = gen[np.argsort(ts[gen])[:5]]
    res["worst_impostors"] = [{"a": rel(iu[0][k]), "b": rel(iu[1][k]), "score": float(ts[k])}
                              for k in top_imp]
    res["worst_genuines"] = [{"a": rel(iu[0][k]), "b": rel(iu[1][k]), "score": float(ts[k])}
                             for k in low_gen]
    res["timing"] = time_single(model, ft, device)
    save_json(f"embed_{args.backbone}.json", res)
    v = res["verification"]
    print({"test_auc": v["test"]["roc_auc"], "test_eer": v["test"]["eer"],
           "rank1": res["identification_gallery1"]["rank1"],
           "ms/img": res["timing"]["total_ms_mean"]})


if __name__ == "__main__":
    main()
