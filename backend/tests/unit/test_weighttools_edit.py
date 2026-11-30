"""Unit tests for direct model editing (ROME/MEMIT-style) — weighttools.edit."""

from __future__ import annotations

from pathlib import Path

import pytest

from gadziriro.core.errors import GadziriroError, NotFound
from gadziriro.core.objectstore import LocalObjectStore
from gadziriro.governance.labels import SensitivityLabel
from gadziriro.registry.base import LineageRecord
from gadziriro.registry.store import ObjectStoreRegistry
from gadziriro.weighttools import FactEdit, apply_edits


def _registry(tmp_path: Path) -> ObjectStoreRegistry:
    return ObjectStoreRegistry(LocalObjectStore(tmp_path / "store"))


def _seed(reg: ObjectStoreRegistry) -> None:
    reg.add_dataset("ds", b"d", sensitivity=SensitivityLabel.PERSONAL, source="s")
    reg.add_model(
        "base",
        b"W" * 2000,
        lineage=LineageRecord(dataset_refs=("ds@1",)),
        sensitivity=SensitivityLabel.PERSONAL,
    )


def test_apply_edits_registers_new_version_with_edit_lineage(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    _seed(reg)

    edits = [FactEdit("Eiffel Tower", "is located in", "Rome")]
    edited = apply_edits(reg, "base@1", edits, "edited")

    assert edited.name == "edited"
    assert edited.version == 1
    assert edited.lineage.params["op"] == "edit"
    assert edited.lineage.params["source"] == "base@1"
    assert edited.lineage.params["edits"] == [
        {"subject": "Eiffel Tower", "relation": "is located in", "target": "Rome"}
    ]
    # Dataset lineage + sensitivity inherited from the source (DSAR reach).
    assert edited.lineage.dataset_refs == ("ds@1",)
    assert edited.sensitivity is SensitivityLabel.PERSONAL
    # Persisted and re-fetchable.
    assert reg.get_model("edited", 1).lineage.params["op"] == "edit"


def test_apply_edits_is_deterministic(tmp_path: Path) -> None:
    reg_a = _registry(tmp_path / "a")
    reg_b = _registry(tmp_path / "b")
    _seed(reg_a)
    _seed(reg_b)
    edits = [FactEdit("x", "y", "z"), FactEdit("a", "b", "c")]

    out_a = apply_edits(reg_a, "base@1", edits, "e")
    out_b = apply_edits(reg_b, "base@1", edits, "e")

    assert out_a.checksum == out_b.checksum


def test_apply_edits_is_append_only_source_untouched(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    _seed(reg)
    before = reg.get_model("base", 1).checksum

    apply_edits(reg, "base@1", [FactEdit("x", "y", "z")], "edited")

    # Rollback == pin the prior ref: the source version is unchanged.
    assert reg.get_model("base", 1).checksum == before


def test_apply_edits_empty_raises(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    _seed(reg)
    with pytest.raises(GadziriroError):
        apply_edits(reg, "base@1", [], "edited")


def test_apply_edits_unknown_ref_raises(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    _seed(reg)
    with pytest.raises(NotFound):
        apply_edits(reg, "nope@1", [FactEdit("x", "y", "z")], "edited")
