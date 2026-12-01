"""Worker plumbing — importable and testable without torch/unsloth."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest
from gadziriro_worker import archive, jobio, modelmap


def test_quant_method_maps_and_rejects() -> None:
    assert modelmap.quant_method("gguf") == "q4_k_m"
    assert modelmap.quant_method("AWQ") == "q5_k_m"
    with pytest.raises(ValueError):
        modelmap.quant_method("bogus")


def test_resolve_base_model_prefers_versioned_then_bare(tmp_path: Path) -> None:
    (tmp_path / "llama").mkdir()
    assert modelmap.resolve_base_model(tmp_path, "llama@3").name == "llama"
    (tmp_path / "llama@3").mkdir()
    assert modelmap.resolve_base_model(tmp_path, "llama@3").name == "llama@3"


def test_resolve_missing_model_is_hard_error_not_download(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError) as exc:
        modelmap.resolve_base_model(tmp_path, "absent@1")
    assert "never downloads" in str(exc.value)


def test_archive_roundtrip(tmp_path: Path) -> None:
    src = tmp_path / "model"
    src.mkdir()
    (src / "w.safetensors").write_bytes(b"weights")
    (src / "config.json").write_text("{}")
    blob = archive.pack_dir(src)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        assert "./w.safetensors" in tar.getnames()
    dest = archive.unpack_to(blob, tmp_path / "out")
    assert (dest / "w.safetensors").read_bytes() == b"weights"


def test_jobio_reads_spec_and_writes_artifact(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "spec.json").write_text(json.dumps({"op": "x"}))
    monkeypatch.setenv("GADZ_JOB_DIR", str(tmp_path))
    root = jobio.job_dir()
    assert jobio.read_spec(root) == {"op": "x"}
    jobio.write_artifact(root, b"ART", {"steps": 5})
    assert (tmp_path / "out" / "artifact.bin").read_bytes() == b"ART"
    assert json.loads((tmp_path / "out" / "metrics.json").read_text()) == {"steps": 5}


def test_cli_rejects_unknown_op() -> None:
    from gadziriro_worker.cli import main

    with pytest.raises(SystemExit):
        main(["frobnicate", "--job-dir", "/tmp/x"])
