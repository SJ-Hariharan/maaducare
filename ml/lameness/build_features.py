"""Run the deployed ONNX segmenter + app.inference.gait on every manifest video; cache features as JSON.
Usage: build_features.py <manifest.csv> <video_dir> <segmenter.onnx> <out.json>"""
import csv, json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import onnxruntime as ort
from app.inference import gait

man, vdir, onnx, out = sys.argv[1:5]
sess = ort.InferenceSession(onnx, providers=["CPUExecutionProvider"])
res = {}
for r in csv.DictReader(open(man)):
    t0 = time.time()
    frames, fps, secs, luma, box = gait.read_frames(str(Path(vdir) / r["file"]))
    labels = gait.segment(sess, frames)
    q, f = gait.extract(labels, fps, secs, luma, box)
    res[r["file"]] = {"quality": q, "features": f, "frames": len(frames), "fps": fps, "s": round(time.time() - t0, 1)}
    print(r["file"], q["decision"], q["reason"], res[r["file"]]["s"], "s", flush=True)
json.dump(res, open(out, "w"), indent=1)
