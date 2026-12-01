# Gadziriro GPU worker

Runs the **real** weight ops (fine-tune / merge / quantize / export) for Train
Studio using [unsloth](https://github.com/unslothai/unsloth) (Apache-2.0). It lives
in its own environment on a GPU node and is **never** imported by, or installed
alongside, the sealed control plane (`backend/gadziriro`).

## The seal
- The worker loads base models **only** from the local cache (`GADZ_MODEL_CACHE`),
  with `HF_HUB_OFFLINE=1` / `TRANSFORMERS_OFFLINE=1`. It never downloads anything.
- Every job the control plane dispatches sets `allow_egress=False`.
- A base model that is not staged is a hard error — not a fetch.

## Install (GPU node only)
```
python -m venv .venv-worker && . .venv-worker/bin/activate
pip install -r worker/requirements.txt   # follow unsloth's CUDA-specific torch step
```

## Stage models & datasets (out-of-band, by an admin)
```
$GADZ_MODEL_CACHE/
  llama-3-8b/            # a base model dir (name or name@version)
  datasets/
    demo-corpus_1.jsonl  # <dataset_ref with @ -> _>.jsonl, a "text" column
```

## Protocol with the control plane
`UnslothWeightBackend` stages a job directory and launches:
```
python -m gadziriro_worker <finetune|merge|quantize|export> --job-dir /job
```
with `GADZ_JOB_DIR` (host path) and `GADZ_MODEL_CACHE` in the environment.

- **Input:** `in/spec.json` (op params) + staged `in/*.bin` source blobs.
- **Output:** `out/artifact.bin` (a gzipped tar of the saved model dir) and, for
  fine-tune, `out/metrics.json` (`train_loss`, `steps`).

The control plane reads those back and registers a new append-only `ModelVersion`.

## Large artifacts
LoRA adapters are small and inline fine. Merged/GGUF **full** models are multi-GB —
write them to shared storage and return a manifest pointer instead of inlining the
blob (a documented follow-up; adapters are the default Train-Studio output).

## Testing without a GPU
The plumbing (`jobio`, `modelmap`, `archive`, `cli` arg parsing) imports and tests
without torch — ML imports are lazy inside each op. The end-to-end GPU path is
covered by the control plane's `@pytest.mark.target_hardware` acceptance test, which
only runs on a Linux + NVIDIA box.
