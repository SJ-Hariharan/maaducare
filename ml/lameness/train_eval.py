"""Leave-one-session-out evaluation + final fit of the lameness gait-score model.

Baselines are fixed in advance: B0 = training-fold mean; B1 = univariate linear on back_arch (arched back is the
classic visual lameness sign). Model: ridge on all gait.FEATURES (standardised), alpha by inner leave-one-out on the
training fold only. Binary metrics use the reference label GS >= 2.5 and the app's decision rule predicted >= 2.5.
Usage: train_eval.py <manifest.csv> <features.json> <out_dir> <seed>
"""
import csv, hashlib, json, math, platform, sys
from pathlib import Path
import numpy as np, sklearn
from scipy.stats import spearmanr, pearsonr
from sklearn.linear_model import RidgeCV, LinearRegression
from sklearn.metrics import roc_auc_score
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.inference import gait

man, feats, out = sys.argv[1], sys.argv[2], Path(sys.argv[3]); seed = int(sys.argv[4])
out.mkdir(parents=True, exist_ok=True)
rows = list(csv.DictReader(open(man))); F = json.load(open(feats))
rows = [r for r in rows if F[r["file"]]["quality"]["decision"] == "accepted"]
X = np.array([gait.vector(F[r["file"]]["features"]) for r in rows]); y = np.array([float(r["gait_score"]) for r in rows])
groups = np.array([r["session"] for r in rows]); POS = 2.5
ALPHAS = np.logspace(-2, 3, 30)

def fit_ridge(Xtr, ytr):
    mu, sd = Xtr.mean(0), Xtr.std(0); sd[sd == 0] = 1
    m = RidgeCV(alphas=ALPHAS).fit((Xtr - mu) / sd, ytr)
    return mu, sd, m

JA = gait.FEATURES.index("back_arch")

def fit_predict(kind, Xtr, ytr, Xte):
    if kind == "mean": return np.full(len(Xte), ytr.mean())
    if kind == "back_arch": return LinearRegression().fit(Xtr[:, [JA]], ytr).predict(Xte[:, [JA]])
    mu, sd, m = fit_ridge(Xtr, ytr); return m.predict((Xte - mu) / sd)

def loso(kind, Xa=None, ya=None, ga=None):
    Xa = X if Xa is None else Xa; ya = y if ya is None else ya; ga = groups if ga is None else ga
    pred = np.zeros_like(ya)
    for g in np.unique(ga):
        te = ga == g; tr = ~te
        pred[te] = fit_predict(kind, Xa[tr], ya[tr], Xa[te])
    return pred

def nested():
    """Outer LOSO; inside each training fold pick the candidate with lowest inner-LOSO MAE, then predict the outer fold."""
    pred = np.zeros_like(y); picks = []
    for g in np.unique(groups):
        te = groups == g; tr = ~te
        inner = {k: np.abs(loso(k, X[tr], y[tr], groups[tr]) - y[tr]).mean() for k in ("mean", "back_arch", "ridge")}
        k = min(inner, key=inner.get); picks.append(k)
        pred[te] = fit_predict(k, X[tr], y[tr], X[te])
    return pred, picks

def wilson(k, n, z=1.96):  # 95% Wilson score interval
    if n == 0: return [None, None]
    p = k / n; d = 1 + z * z / n; c = p + z * z / (2 * n); h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((c - h) / d, 3), round((c + h) / d, 3)]

def metrics(pred):
    yt = y >= POS; yp = pred >= POS
    tp, fn = int((yt & yp).sum()), int((yt & ~yp).sum()); tn, fp = int((~yt & ~yp).sum()), int((~yt & yp).sum())
    r = {"mae": float(np.abs(pred - y).mean()), "rmse": float(np.sqrt(((pred - y) ** 2).mean())),
         "spearman": float(spearmanr(pred, y)[0]) if pred.std() > 0 else None,
         "pearson": float(pearsonr(pred, y)[0]) if pred.std() > 0 else None,
         "auc_gs_ge_2_5": float(roc_auc_score(yt, pred)) if pred.std() > 0 else 0.5,
         "confusion_gs_ge_2_5": {"tp": tp, "fn": fn, "tn": tn, "fp": fp},
         "sensitivity": [tp / (tp + fn) if tp + fn else None, wilson(tp, tp + fn)],
         "specificity": [tn / (tn + fp) if tn + fp else None, wilson(tn, tn + fp)]}
    return r

preds = {k: loso(k) for k in ("mean", "back_arch", "ridge")}
npred, picks = nested(); preds["nested_selection"] = npred
res = {k: metrics(v) for k, v in preds.items()}
res["nested_selection"]["inner_picks"] = {k: picks.count(k) for k in set(picks)}
rng = np.random.default_rng(seed)
for kind in ("ridge", "back_arch"):
    obs = res[kind]["mae"]; perm = []
    for _ in range(200):
        yp = y[rng.permutation(len(y))]
        perm.append(float(np.abs(loso(kind, X, yp, groups) - yp).mean()))
    res[f"permutation_test_{kind}_mae"] = {"n": 200, "p_value": float((np.sum(np.array(perm) <= obs) + 1) / 201)}
# Deployed: the pre-specified back_arch baseline (best and simplest); selection bias is measured by nested_selection.
DEPLOY = "back_arch"
resid = y - preds[DEPLOY]; q10, q90 = np.quantile(resid, [0.1, 0.9])
fails = sorted(({"file": r["file"], "cow": r["cow"], "gs": float(y[i]), "pred": round(float(preds[DEPLOY][i]), 2)}
                for i, r in enumerate(rows)), key=lambda d: -abs(d["gs"] - d["pred"]))[:6]
lin = LinearRegression().fit(X[:, [JA]], y)
mu = np.zeros(len(gait.FEATURES)); sd = np.ones(len(gait.FEATURES)); coef = np.zeros(len(gait.FEATURES)); coef[JA] = lin.coef_[0]
m = type("M", (), {"alpha_": 0.0, "coef_": coef, "intercept_": lin.intercept_})()
head = {"kind": "linear_back_arch_v1", "features": list(gait.FEATURES), "mean": mu.tolist(), "std": sd.tolist(),
        "coef": m.coef_.tolist(), "intercept": float(m.intercept_), "alpha": float(m.alpha_),
        "interval_80": {"low": float(q10), "high": float(q90), "method": "leave-one-session-out residual quantiles (n=30)"},
        "train_range": [float(y.min()), float(y.max())], "categories": {"possible_concern": 2.5, "likely_lame": 3.0},
        "scale": "UBC expert gait score 1-5 (1 sound, 5 severely lame)"}
hp = out / "lameness_gait_v1.json"; hp.write_text(json.dumps(head, indent=1))
report = {"dataset": "UBC lameness hierarchy, doi:10.5683/SP3/QF1VTK (CC BY 4.0)", "n_videos": len(y), "n_cows": len(y),
          "n_sessions": int(len(np.unique(groups))), "positives_gs_ge_2_5": int((y >= POS).sum()),
          "split": "leave-one-session-out (date+camera clip); one video per cow", "seed": seed, "results": res,
          "deployed": DEPLOY, "largest_errors_deployed": fails, "final_alpha": float(m.alpha_), "manifest_sha256": hashlib.sha256(open(man, 'rb').read()).hexdigest(),
          "features_sha256": hashlib.sha256(open(feats, 'rb').read()).hexdigest(), "head_sha256": hashlib.sha256(hp.read_bytes()).hexdigest(),
          "env": {"python": platform.python_version(), "numpy": np.__version__, "sklearn": sklearn.__version__}}
(out / "eval_lameness_v1.json").write_text(json.dumps(report, indent=1, default=float))
print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk in ("mae","spearman","auc_gs_ge_2_5","confusion_gs_ge_2_5","sensitivity","specificity","inner_picks","p_value")} for k, v in res.items()}, default=float)); print("fails", fails); print("alpha", m.alpha_, "interval", q10, q90)
