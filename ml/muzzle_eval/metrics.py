"""Verification / identification / calibration metrics shared by both methods."""
from __future__ import annotations

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, roc_curve


def eer(scores: np.ndarray, labels: np.ndarray) -> tuple[float, float]:
    """Return (EER, threshold at EER). Labels: 1 genuine, 0 impostor; higher score = more similar."""
    fpr, tpr, thr = roc_curve(labels, scores)
    fnr = 1 - tpr
    i = int(np.nanargmin(np.abs(fnr - fpr)))
    return float((fpr[i] + fnr[i]) / 2), float(thr[i])


def threshold_at_fpr(scores: np.ndarray, labels: np.ndarray, target_fpr: float) -> float:
    """Smallest threshold whose FPR on these pairs is <= target (accept if score >= thr)."""
    imp = np.sort(scores[labels == 0])
    k = int(np.floor(target_fpr * len(imp)))  # impostors allowed at or above thr
    if k <= 0:
        return float(np.nextafter(imp[-1], np.inf))
    return float(np.nextafter(imp[-k - 1], np.inf)) if k < len(imp) else float(imp[0])


def rates_at(scores, labels, thr) -> dict:
    acc = scores >= thr
    g, i = labels == 1, labels == 0
    return {"threshold": float(thr), "TPR": float(acc[g].mean()), "FPR": float(acc[i].mean()),
            "n_genuine": int(g.sum()), "n_impostor": int(i.sum())}


def verification_report(dev_s, dev_l, test_s, test_l) -> dict:
    dev_eer, dev_eer_thr = eer(dev_s, dev_l)
    thr_fpr1 = threshold_at_fpr(dev_s, dev_l, 0.01)
    test_eer, _ = eer(test_s, test_l)
    return {
        "dev": {"roc_auc": float(roc_auc_score(dev_l, dev_s)), "eer": dev_eer,
                "n_genuine": int((dev_l == 1).sum()), "n_impostor": int((dev_l == 0).sum())},
        "test": {"roc_auc": float(roc_auc_score(test_l, test_s)), "eer": test_eer},
        "test_at_dev_eer_threshold": rates_at(test_s, test_l, dev_eer_thr),
        "test_at_dev_fpr1pct_threshold": rates_at(test_s, test_l, thr_fpr1),
    }


def identification_from_scores(S: np.ndarray, q_lab: np.ndarray, g_lab: np.ndarray) -> dict:
    """S[q, g] similarity of query q to gallery entry g (one entry per animal)."""
    order = np.argsort(-S, axis=1, kind="stable")
    ranked = g_lab[order]
    hit = ranked == q_lab[:, None]
    rank = hit.argmax(axis=1) + 1  # 1-based rank of the true animal (assumes it is in gallery)
    return {"n_queries": int(len(q_lab)), "n_gallery": int(len(g_lab)),
            "rank1": float((rank <= 1).mean()), "rank5": float((rank <= 5).mean()),
            "mAP": float((1.0 / rank).mean())}


def loo_map(S: np.ndarray, lab: np.ndarray) -> dict:
    """Leave-one-out retrieval mAP: each image queries all other images."""
    n = len(lab)
    aps, r1 = [], []
    for q in range(n):
        s = np.delete(S[q], q)
        l = np.delete(lab, q) == lab[q]
        if l.sum() == 0:
            continue
        o = np.argsort(-s, kind="stable")
        rel = l[o]
        cum = np.cumsum(rel)
        prec = cum / np.arange(1, len(rel) + 1)
        aps.append(float((prec * rel).sum() / rel.sum()))
        r1.append(bool(rel[0]))
    return {"n_queries": len(aps), "mAP": float(np.mean(aps)), "rank1": float(np.mean(r1))}


def platt_calibration(dev_s, dev_l, test_s, test_l, bins: int = 10) -> dict:
    lr = LogisticRegression(C=1e6, max_iter=1000, class_weight=None)
    lr.fit(dev_s.reshape(-1, 1), dev_l)
    p = lr.predict_proba(test_s.reshape(-1, 1))[:, 1]
    brier = float(np.mean((p - test_l) ** 2))
    edges = np.linspace(0, 1, bins + 1)
    table, ece = [], 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & (p < hi) if hi < 1 else (p >= lo) & (p <= hi)
        if m.sum() == 0:
            continue
        conf, freq = float(p[m].mean()), float(test_l[m].mean())
        ece += m.mean() * abs(conf - freq)
        table.append({"bin": f"[{lo:.1f},{hi:.1f})", "n": int(m.sum()),
                      "mean_predicted": conf, "observed_genuine_rate": freq})
    return {"method": "Platt (logistic regression on score), fit on dev pairs",
            "coef": float(lr.coef_[0, 0]), "intercept": float(lr.intercept_[0]),
            "test_brier": brier, "test_ece_10bin": float(ece),
            "test_base_rate_genuine": float(test_l.mean()), "reliability": table,
            "note": "Pair base rate is set by the pair-sampling protocol, so probabilities are "
                    "only meaningful at this prior."}
