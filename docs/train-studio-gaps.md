# Train Studio — Simulation & Gap Audit

> **Update 2026-12-01 — five gaps closed** (branch `feat/close-gaps`), each verified by a
> loop simulation in `backend/tests/unit/test_orchestrator_loop.py` + the gateway test:
> - **G1 (P0) CLOSED** — the default eval suite is now spread across difficulty bands, so the
>   full-auto score climbs `0.40 → 0.60 → 0.80 → 1.00` across versions; a mid target converges
>   over several rounds instead of hitting at round 0. (`tools.py DEFAULT_PROMPTS`.)
> - **G3 (P1) CLOSED** — added `POST /sessions/{id}/approve` + `Orchestrator.approve`; a
>   propose-mode session now executes its plan on approval instead of parking forever.
> - **G5 (P1) CLOSED** — candidate models are named per session (`<base>-<session>-trained`),
>   so versions no longer leak across sessions. (`BrainContext.session_id`, `mock.candidate_name`.)
> - **G9 (P2) CLOSED** — the loop stops after 2 consecutive no-scoreable-candidate rounds
>   instead of burning the whole budget silently.
> - **G10 (P3) CLOSED** — budget exhaustion is now emitted as a `stop_budget` round verdict.
>
> **Second batch (branch `feat/close-gaps-2`):**
> - **G2 (P0) CLOSED** — the loop now scores against a session-level `eval_prompts`
>   suite when set, so a brain/operator defines what "better" means for the run
>   (`session.eval_prompts`, `loop._score`, `POST /sessions` `eval_prompts`).
> - **G11 (P3) CLOSED** — an unreachable target no longer dead-stops at round 1; with
>   the G1 climbing suite it runs until the score plateaus (a usable multi-round run).
>
> **Third batch (branch `feat/close-gaps-3`):**
> - **G4 (P1) CLOSED (practical)** — a steer message now re-opens a finished
>   (non-propose) session and runs more rounds with the note, instead of being
>   appended to a dead transcript (`Orchestrator.message`). True *mid-run* interrupt
>   (pausing an in-flight round) still needs an async loop and is tracked separately.
> - **G8 (P2) CLOSED** — the finetune tool reports ONE authoritative score (the harness
>   eval of the produced model, the metric the loop adopts on); the training-side
>   estimate stays in `data` but is no longer a second, conflicting `score`.
>
> **Fourth batch (branch `feat/close-gaps-4`) — the last three, closed under a
> higher-fidelity mock (no GPU needed):**
> - **G7 (P2) CLOSED** — the harness now derives a quality cost from a model's own
>   lineage params (`_op_penalty`): an aggressive `prune` (scaled by `sparsity`) or a
>   low-bit `quantize` raises the mistake-rate and genuinely *loses* accuracy, instead
>   of scoring like its source purely by version number. Fine-tune (no `op` key) and
>   `merge` carry no penalty, so the G1 climb is untouched. (`evaluation/harness.py`.)
> - **G6 (P2) CLOSED** — now that a destructive op can regress (G7), `auto_rollback`
>   is a distinct mode: on a candidate scoring below the pinned best it emits an
>   explicit `ROLLBACK` verdict and stops with the prior best kept (append-only — the
>   regression was never adopted); `full_auto` on the same regression just stops on
>   no-improvement. Verified by a finetune-then-aggressive-prune scenario run in both
>   modes. (`ActionKind.ROLLBACK`, `loop._run`.)
> - **G4 (P1) CLOSED (steering effect)** — the mock brain now *consumes* a steering
>   note: it shapes the resumed round's plan (more steps, the note recorded in the
>   fine-tune hyperparams/lineage and the rationale), so a steer has a visible,
>   provenance-tracked effect instead of being inert. Combined with the batch-3
>   resume, steering is now real end to end. (`mock.heuristic_plan`.)
>
> Deferred (not a gap in the loop logic): a **preemptive mid-round async interrupt**
> (pausing an in-flight round the instant a message arrives) is pure concurrency
> infra — the sync loop finishes a round in milliseconds, and real threads would add
> flaky-timing tests for no behavioural gain under the mock. Steering already lands on
> the next round. Separately, the **unsloth** backend (PR #11, merged) is the *real
> training* fidelity axis on a GPU host — G1's deep root and real metrics — orthogonal
> to these loop-logic closes.

**Date:** 2026-12-01 · **Build:** `main` (orchestrator merged via PR #7) · **Brain:** mock
**Method:** live HTTP battery against the running backend (`127.0.0.1:8080`,
`/api/orchestrator`) as `scientist`, plus static trace of `backend/gadziriro/orchestrator`.
**Scope:** find-only. No backend code changed. Fix directions are suggestions, not applied.

The orchestrator is structurally sound — role gating, append-only lineage, egress gating, and
tool-level error isolation all hold. The gaps below are about the **autonomous loop's behaviour
and the mock evaluation model**, which together make the headline "watch the score climb across
rounds" experience unreachable and leave two advertised modes inert.

## What works (verified)
- **Role gate:** `analyst` and `dpo` both get `403 {"detail":"requires one of role:
  data_scientist, admin"}` (sim c7).
- **Egress default-deny:** `FrontierBrain` raises `PolicyDenied` and audits `egress.deny` with
  no `egress.allow` when `allow_egress` is off (`tests/unit/test_orchestrator_brains.py:97`);
  payload never logged (`:110`).
- **Tool isolation:** `ToolExecutor.run` never raises; failures return `ToolResult(ok=False)`
  (`tools.py:95-105`).
- **Full-auto happy path:** start → plan → finetune → evaluate → target hit → best pinned,
  synchronously in one request (sim c1).

---

## P0 — Core feature premise is unreachable

### G1. Multi-round convergence cannot be observed; the loop maxes out at round 0
**Evidence (live):** target `0.9` and `0.99` both stop at **round 0** with score **1.0**
(sim c1, c2). The only way to force a second round is an impossible target (`1.5`), which stops
at round 1 via `stop_no_improvement` (sim c3) — still not real convergence.
**Mechanism:** the 5 built-in `DEFAULT_PROMPTS` have difficulties **[74, 98, 61, 65, 64]**
(min 61); the maximum mock `mistake_rate` is 35 (version 1). Since `difficulty >= mistake_rate`
always holds, **every model version scores 1.0** (`evaluation/harness.py:80-114`). The product
copy ("the score climbs round over round", `loop.py` header, `mock.py:5-8`) is inert.
**Fix direction:** seed the default suite with several low-difficulty prompts (difficulty <35)
so early versions genuinely miss, making the climb observable.

### G2. The eval suite cannot be injected into the loop's scoring
**Evidence (static):** `_score` always calls `EVALUATE {"ref": ref}` with **no `prompts`**
(`loop.py:198-200`), so it always uses `DEFAULT_PROMPTS`. `MockBrain` only ever emits one
FINETUNE step (`mock.py:33-52`); an EVALUATE step in a plan is executed but its score is
**ignored** — only `_score(candidate)` drives best/adoption (`loop.py:133,191-200`). The
"frontier plans custom evals" premise has no effect on outcomes.
**Fix direction:** let the brain's plan declare the scoring suite, and have `_score` honour the
session/plan's prompt set instead of hardcoding `DEFAULT_PROMPTS`.

---

## P1 — Advertised modes are inert

### G3. `PROPOSE` autonomy is a permanent dead-end
**Evidence (live):** start with `autonomy=propose` → one `await_approval` round, status stuck
`running`; POSTing a message leaves status `running` and the round unchanged (sim c4).
**Mechanism:** `_propose_only` writes the round and leaves status `RUNNING` (`loop.py:109-125`),
but `message()` explicitly skips PROPOSE (`loop.py:102-104`) and **there is no approve
endpoint** (`routes/orchestrator.py`). A proposed plan can never run; the session lives forever.
**Fix direction:** add `POST /sessions/{id}/approve` (and/or treat a message in PROPOSE as
approval) that resumes `_run` from the proposed plan.

### G4. Steering (`message`) is dead for the only working autonomy
**Evidence (live):** after a full-auto run, status is already `completed`; a steer message is
appended (`n_messages` 2→3) but `best_ref` is unchanged and no round is added (sim c5).
**Mechanism:** full-auto runs to completion synchronously inside `start()`/`message()`
(`loop.py:91-95`), so the `status is RUNNING` guard (`loop.py:102-105`) is never true by the
time a client can post. The "notes apply to the next round" branch (`loop.py:161`) is
unreachable.
**Fix direction:** run the loop as a background task that yields between rounds so steering
lands mid-run; or expose a "continue with new guidance" resume on a completed session.

### G5. Sessions are not isolated — the trained version leaks across sessions
**Evidence (live):** `best_ref` climbed `llama-trained@2 → @3 → @4 → @6 → @7 → @8` across
independent sessions in one battery (sim c1–c8).
**Mechanism:** the candidate output name is the stable `candidate_name(base)` =
`"{base}-trained"` (`mock.py:27-30`); every session's finetune registers a new version of the
**same** model name (append-only, `registry/store.py`). Combined with G7 (version-number
competence), a later session inherits a higher pseudo-competence purely from running after
others.
**Fix direction:** namespace the candidate by session id (e.g. `{base}-{session}-trained`), or
branch from `current_ref` rather than a global name.

---

## P2 — Mock-model fidelity defects (misleading, not crashing)

### G6. `auto_rollback` is a silent alias for `full_auto`
**Evidence (live):** identical behaviour to full-auto — round 0 `stop_target_hit` (sim c6).
**Mechanism:** the loop treats everything `!= PROPOSE` identically (`loop.py:91-94`); there is
no distinct rollback. The `best_ref` pin only ever moves forward on improvement
(`loop.py:137-142`), so a regression is "rolled back" only in the sense that the pin never
moved — there is no explicit revert step. **Fix direction:** either implement a real rollback
(re-pin the prior best and record it) or drop the enum value.

### G7. Op "quality" is really just the output version number
**Mechanism (static):** merge/quantize/prune/edit attach **no** accuracy metric; their harness
score depends only on the output name's version (`harness._version_of`,
`_mistake_rate`). So an aggressive prune "scores" as well as or better than its source purely
because it got a higher version. **Fix direction:** derive the mock score from op parameters
(sparsity, bits, merge weights) so destructive ops can plausibly *lose* accuracy.

### G8. Two unrelated accuracy signals in one transcript
**Mechanism (static):** finetune surfaces `_mock_metrics.eval_accuracy ∈ [0.70, 0.99]`
(`modelstudio/finetune.py:173`) in `results[].score`, but the loop decides on the harness score
(always 1.0 on the default suite, `loop.py:133`). A reader sees two different "accuracies" for
the same round. **Fix direction:** make the loop and the finetune op report one coherent metric.

### G9. A no-op plan burns the whole round budget silently
**Mechanism (static):** a plan with no producing step (or a failed one) yields `candidate=None`
→ `score=None` → `improved=False`; `heuristic_action` with `last_score=None` returns CONTINUE
(`mock.py:74`). The loop then spins to `max_rounds=8` recording rounds of `score: null` and
ends `STOPPED` with nothing done. Not reachable with the mock brain (always finetunes), but any
real/LLM brain emitting an inspect-only plan hits it. **Fix direction:** stop early when N
consecutive rounds produce no scoreable candidate.

---

## P3 — Rough edges

- **G10. `STOP_BUDGET` is never emitted.** The enum exists (`base.py:97`) but budget exhaustion
  is signalled only by `status=STOPPED` + a chat line (`loop.py:168-175`); a client keying on
  `action.kind` never sees a budget verdict.
- **G11. Unreachable targets stop at round 1, not budget** (sim c3) — so there is no easy way to
  drive a long run for stress testing. A debug "min rounds" or "ignore no-improvement" switch
  would help.
- **G12. The full-auto run blocks the request thread.** Fine for the mock (milliseconds), but a
  real GPU run inside the POST handler would hang the worker / hit client timeouts. Pair with
  G4's background-task fix.

---

## Suggested fix order (if/when addressed)
1. **G1 + G2** — make convergence real and observable (the feature's whole point).
2. **G3 + G4 (+ G12)** — background loop + approve/resume so PROPOSE and steering work.
3. **G5, G7, G8** — honest, isolated mock scoring.
4. **G6, G9, G10, G11** — mode/guardrail clarity.

All P0/P1 items are loop/eval-model design gaps, not security or data-integrity bugs — the
sealed/egress/role/lineage spine held under every case.
