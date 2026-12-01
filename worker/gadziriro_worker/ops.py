"""Real weight ops (finetune / merge / quantize / export) via unsloth.

Every ML import is lazy (inside a function) so this module imports without torch,
keeping the plumbing unit-testable on any machine. These run only on a GPU node.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .archive import pack_dir, unpack_to
from .jobio import model_cache, read_input, read_spec, write_artifact
from .modelmap import quant_method, resolve_base_model

_DEFAULT_TARGET_MODULES = [
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
]


def _load_dataset(cache: Path, dataset_refs: list[str]):
    """Load a local JSONL dataset (air-gapped). Expects a ``text`` column."""
    from datasets import concatenate_datasets, load_dataset

    parts = []
    for ref in dataset_refs:
        path = cache / "datasets" / f"{ref.replace('@', '_')}.jsonl"
        if not path.exists():
            raise FileNotFoundError(f"dataset not staged: {ref} ({path})")
        parts.append(load_dataset("json", data_files=str(path), split="train"))
    if not parts:
        raise ValueError("no dataset_refs provided for fine-tune")
    return parts[0] if len(parts) == 1 else concatenate_datasets(parts)


def finetune(root: Path) -> None:
    """Real LoRA/QLoRA fine-tune; writes the adapter + train metrics."""
    import unsloth  # noqa: F401  (import first per unsloth guidance)
    from trl import SFTConfig, SFTTrainer
    from unsloth import FastLanguageModel

    spec = read_spec(root)
    hp: dict[str, Any] = spec.get("hyperparams", {})
    cache = model_cache()
    base = resolve_base_model(cache, spec["base_model"])
    method = spec["method"]
    max_seq = int(hp.get("max_seq_len", 2048))

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=str(base),
        max_seq_length=max_seq,
        dtype=None,
        load_in_4bit=(method == "qlora"),
    )
    model = FastLanguageModel.get_peft_model(
        model,
        r=int(hp.get("lora_r", 16)),
        target_modules=hp.get("target_modules") or _DEFAULT_TARGET_MODULES,
        lora_alpha=int(hp.get("lora_alpha", 32)),
        lora_dropout=float(hp.get("lora_dropout", 0.0)),
        bias="none",
        use_gradient_checkpointing="unsloth",
        random_state=int(hp.get("seed", 42)),
    )

    dataset = _load_dataset(cache, spec.get("dataset_refs", []))
    args = SFTConfig(
        output_dir=str(root / "out" / "trainer"),
        per_device_train_batch_size=int(hp.get("batch_size", 2)),
        num_train_epochs=int(hp.get("epochs", 1)),
        learning_rate=float(hp.get("learning_rate", 2e-4)),
        max_length=max_seq,
        seed=int(hp.get("seed", 42)),
        logging_steps=1,
        report_to=[],
    )
    trainer = SFTTrainer(
        model=model, tokenizer=tokenizer, train_dataset=dataset, args=args
    )
    stats = trainer.train()

    save_dir = root / "out" / "model"
    save_method = "lora" if method in ("lora", "qlora") else "merged_16bit"
    model.save_pretrained_merged(str(save_dir), tokenizer, save_method=save_method)

    metrics = {
        "train_loss": float(getattr(stats, "training_loss", 0.0)),
        "steps": int(getattr(stats, "global_step", 0)),
    }
    write_artifact(root, pack_dir(save_dir), metrics)


def merge(root: Path) -> None:
    """Merge a trained LoRA adapter into its base (``merged_16bit``).

    N-way weight averaging across unrelated models is out of unsloth's scope
    (that is a mergekit concern) — this merges the first staged source's adapter
    into its base, the common Train-Studio case.
    """
    import unsloth  # noqa: F401
    from unsloth import FastLanguageModel

    spec = read_spec(root)
    src_dir = unpack_to(read_input(root, "source_0.bin"), root / "work" / "src0")
    max_seq = int(spec.get("max_seq_len", 2048))

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=str(src_dir), max_seq_length=max_seq, dtype=None, load_in_4bit=False
    )
    save_dir = root / "out" / "model"
    model.save_pretrained_merged(str(save_dir), tokenizer, save_method="merged_16bit")
    write_artifact(root, pack_dir(save_dir), {})


def quantize(root: Path) -> None:
    """Quantize a model to GGUF via unsloth ``save_pretrained_gguf``."""
    import unsloth  # noqa: F401
    from unsloth import FastLanguageModel

    spec = read_spec(root)
    src_dir = unpack_to(read_input(root, "source.bin"), root / "work" / "src")
    method = quant_method(spec["method"])

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=str(src_dir), max_seq_length=2048, dtype=None, load_in_4bit=False
    )
    save_dir = root / "out" / "model"
    model.save_pretrained_gguf(str(save_dir), tokenizer, quantization_method=method)
    write_artifact(root, pack_dir(save_dir), {})


def export(root: Path) -> None:
    """Export a model to the requested format (GGUF / merged safetensors)."""
    import unsloth  # noqa: F401
    from unsloth import FastLanguageModel

    spec = read_spec(root)
    src_dir = unpack_to(read_input(root, "source.bin"), root / "work" / "src")
    fmt = spec.get("fmt", "safetensors").lower()

    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=str(src_dir), max_seq_length=2048, dtype=None, load_in_4bit=False
    )
    save_dir = root / "out" / "model"
    if fmt == "gguf":
        model.save_pretrained_gguf(
            str(save_dir), tokenizer, quantization_method="q4_k_m"
        )
    else:  # safetensors / onnx-fallback → merged 16-bit weights
        model.save_pretrained_merged(
            str(save_dir), tokenizer, save_method="merged_16bit"
        )
    write_artifact(root, pack_dir(save_dir), {})


HANDLERS = {
    "finetune": finetune,
    "merge": merge,
    "quantize": quantize,
    "export": export,
}
