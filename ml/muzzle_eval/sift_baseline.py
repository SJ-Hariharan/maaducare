"""Classical baseline: SIFT keypoints + Lowe ratio test, score = number of good matches."""
from __future__ import annotations

import random
import time

import cv2
import numpy as np

from common import SEED, load_json, read_bytes, save_json
from metrics import identification_from_scores, verification_report

MAX_SIDE = 512
NFEATURES = 1500
RATIO = 0.75
N_PAIRS = {"dev": (1500, 1500), "test": (2000, 2000)}  # (genuine, impostor), sampled per split
N_ID_QUERIES = 300

cv2.setRNGSeed(SEED)
SIFT = cv2.SIFT_create(nfeatures=NFEATURES)
BF = cv2.BFMatcher(cv2.NORM_L2)


def features(path):
    img = cv2.imdecode(np.frombuffer(read_bytes(path), np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None
    s = MAX_SIDE / max(img.shape)
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    _, d = SIFT.detectAndCompute(img, None)
    return d


def score(d1, d2) -> int:
    if d1 is None or d2 is None or len(d1) < 2 or len(d2) < 2:
        return 0
    good = 0
    for m in BF.knnMatch(d1, d2, k=2):
        if len(m) == 2 and m[0].distance < RATIO * m[1].distance:
            good += 1
    return good


def sample_pairs(files_by_animal, n_gen, n_imp, rng):
    animals = sorted(files_by_animal)
    gen_all = [(a, i, j) for a in animals for i in range(len(files_by_animal[a]))
               for j in range(i + 1, len(files_by_animal[a]))]
    gen = rng.sample(gen_all, min(n_gen, len(gen_all)))
    gen = [((a, i), (a, j)) for a, i, j in gen]
    imp, seen = [], set()
    while len(imp) < n_imp:
        a, b = rng.sample(animals, 2)
        i, j = rng.randrange(len(files_by_animal[a])), rng.randrange(len(files_by_animal[b]))
        key = tuple(sorted([(a, i), (b, j)]))
        if key not in seen:
            seen.add(key)
            imp.append(((a, i), (b, j)))
    return gen, imp, len(gen_all)


def main() -> None:
    split = load_json("split.json")
    rng = random.Random(SEED)
    cache: dict = {}
    ext_times: list[float] = []
    match_times: list[float] = []

    def feat(part, a, i):
        k = (part, a, i)
        if k not in cache:
            t0 = time.perf_counter()
            cache[k] = features(split[part][a][i])
            ext_times.append(time.perf_counter() - t0)
        return cache[k]

    def sc(part, p, q):
        d1, d2 = feat(part, *p), feat(part, *q)
        t0 = time.perf_counter()
        s = score(d1, d2)
        match_times.append(time.perf_counter() - t0)
        return s

    res = {"method": f"OpenCV {cv2.__version__} SIFT(nfeatures={NFEATURES}) on grayscale, longest "
                     f"side resized to {MAX_SIDE}px; BFMatcher L2 knn k=2; Lowe ratio {RATIO}; "
                     "score = number of good matches", "seed": SEED}
    scores = {}
    t_start = time.perf_counter()
    for part in ("dev", "test"):
        gen, imp, n_gen_all = sample_pairs(split[part], *N_PAIRS[part], rng)
        s = np.array([sc(part, p, q) for p, q in gen + imp], dtype=float)
        l = np.array([1] * len(gen) + [0] * len(imp))
        scores[part] = (s, l, gen + imp)
        res[f"{part}_pair_sampling"] = {"n_genuine_sampled": len(gen),
                                        "n_genuine_available": n_gen_all,
                                        "n_impostor_sampled": len(imp),
                                        "impostor_sampling": "uniform random animal pair, random "
                                                             "image of each, no duplicates"}
        print(f"{part}: scored {len(s)} pairs", flush=True)
    (ds, dl, _), (ts, tl, tp) = scores["dev"], scores["test"]
    res["verification"] = verification_report(ds, dl, ts, tl)

    # Identification: gallery = first image per test animal; fixed-seed subset of queries.
    test = split["test"]
    animals = sorted(test)
    q_all = [(a, i) for a in animals for i in range(1, len(test[a]))]
    queries = rng.sample(q_all, min(N_ID_QUERIES, len(q_all)))
    S = np.array([[sc("test", q, (g, 0)) for g in animals] for q in queries], dtype=float)
    # Ties (equal match counts) are broken by gallery order (stable sort), which is
    # pessimistic or optimistic arbitrarily; report how often the top score was tied.
    top = S.max(axis=1, keepdims=True)
    res["identification_gallery1"] = identification_from_scores(
        S, np.array([q[0] for q in queries]), np.array(animals))
    res["identification_gallery1"]["protocol"] = (
        f"gallery = first image per test animal; {len(queries)} queries sampled (seed {SEED}) "
        f"from {len(q_all)} non-gallery test images; mAP = mean reciprocal rank")
    res["identification_gallery1"]["frac_queries_with_tied_top_score"] = float(
        ((S == top).sum(axis=1) > 1).mean())

    def name(part, p):
        return split[part][p[0]][p[1]]
    imp_i = np.where(tl == 0)[0]
    gen_i = np.where(tl == 1)[0]
    res["worst_impostors"] = [{"a": name("test", tp[k][0]), "b": name("test", tp[k][1]),
                               "score": float(ts[k])} for k in imp_i[np.argsort(-ts[imp_i])[:5]]]
    res["worst_genuines"] = [{"a": name("test", tp[k][0]), "b": name("test", tp[k][1]),
                              "score": float(ts[k])} for k in gen_i[np.argsort(ts[gen_i])[:5]]]
    res["n_images_no_descriptors"] = sum(1 for v in cache.values() if v is None or len(v) < 2)
    res["timing"] = {"device": "cpu", "opencv_threads": cv2.getNumThreads(),
                     "n_feature_extractions": len(ext_times),
                     "extract_ms_mean": 1000 * float(np.mean(ext_times)),
                     "n_matches": len(match_times),
                     "match_ms_mean": 1000 * float(np.mean(match_times)),
                     "total_wallclock_s": round(time.perf_counter() - t_start, 1)}
    save_json("sift_baseline.json", res)
    v = res["verification"]
    print({"test_auc": v["test"]["roc_auc"], "test_eer": v["test"]["eer"],
           "rank1": res["identification_gallery1"]["rank1"], "timing": res["timing"]})


if __name__ == "__main__":
    main()
