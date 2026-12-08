"""docs/ML_CONTRACT.md: a task without a verified model file must report not_run/model_unavailable — never a guess."""
import hashlib

from app import inference


def test_unregistered_task_is_not_run(tmp_path):
    out = inference.run_tasks(["lameness"], tmp_path / "input", "video", None, [], {"registry": {"models": {}},
                                                                                    "model_dir": str(tmp_path)})
    assert out["lameness"]["status"] == "not_run" and out["lameness"]["error"] == "model_unavailable"
    assert out["lameness"]["output"] is None


def test_hash_mismatch_and_missing_file_disable_the_model(tmp_path):
    (tmp_path / "m.onnx").write_bytes(b"not the registered bytes")
    entry = {"name": "x", "version": "1", "file": "m.onnx", "sha256": hashlib.sha256(b"other").hexdigest(),
             "enabled": True}
    for e in (entry, {**entry, "file": "absent.onnx"}, {**entry, "file": "../escape.onnx"}):
        out = inference.run_tasks(["bcs"], tmp_path / "input", "image", None, [],
                                  {"registry": {"models": {"bcs": e}}, "model_dir": str(tmp_path)})
        assert out["bcs"]["status"] == "not_run", out
        assert out["bcs"]["error"] == "model_unavailable" and out["bcs"]["output"] is None


def test_unknown_task_reports_an_error(tmp_path):
    out = inference.run_tasks(["fortune_telling"], tmp_path / "i", "image", None, [], {"registry": {"models": {}}})
    assert out["fortune_telling"]["status"] == "not_run" and out["fortune_telling"]["error"] == "unknown_task"


def test_verify_files_checks_main_and_extra_files(tmp_path, monkeypatch):
    import hashlib

    from app import ml_registry

    (tmp_path / "head.json").write_text("{}")
    (tmp_path / "seg.onnx").write_bytes(b"seg")
    h = lambda p: hashlib.sha256((tmp_path / p).read_bytes()).hexdigest()  # noqa: E731
    reg = {"models": {
        "lameness": {"enabled": True, "file": "head.json", "sha256": h("head.json"),
                     "extra_files": {"segmenter": {"file": "seg.onnx", "sha256": h("seg.onnx")}}},
        "bcs": {"enabled": False, "file": "x", "sha256": "0"},
        "muzzle_embed": {"enabled": True, "file": "head.json", "sha256": h("head.json"),
                         "extra_files": {"view_gate": {"file": "gate.onnx", "sha256": "0" * 64}}}}}
    monkeypatch.setattr(ml_registry, "_read", lambda: reg)
    assert ml_registry.verify_files(tmp_path) == {"lameness": "ok", "bcs": "disabled",
                                                  "muzzle_embed": "missing:gate.onnx"}
    (tmp_path / "seg.onnx").write_bytes(b"tampered")
    assert ml_registry.verify_files(tmp_path)["lameness"] == "hash_mismatch:seg.onnx"
