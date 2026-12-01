# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary users are **ML practitioners inside an organization that cannot send data
out**: data scientists who build and train models, a data-protection officer (DPO)
who reviews governance and compliance, and platform admins who run the workspace.
They work at a desk, signed in to an internal workspace, often on regulated or
confidential corpora. Roles are enforced in-product: `admin`, `data_scientist`,
`compliance` (DPO), and a read-only `analyst`.

## Product Purpose

Gadziriro is a **self-hosted, sealed ML workspace**: notebooks, a model registry,
training/fine-tuning, weight tools (merge, quantize, prune, direct edit), evaluation,
exports, and governance — all runnable on infrastructure the organization controls.
Success is doing real model work on sensitive data without that data ever leaving the
perimeter, with every action auditable.

## Positioning

The defining mechanism is **zero egress by default**: compute sessions are "sealed"
(no network) unless explicitly opened, and a default-deny `EgressPolicy` gates the one
sanctioned outbound path (a frontier "brain" in Train Studio), auditing every allow/deny
without ever logging the payload. Append-only lineage means every weight change registers
a new immutable model version; nothing is mutated in place. A cloud ML platform cannot
truthfully claim the sealed-perimeter guarantee.

## Operating Context

Workflows: create a (sealed) notebook session and run cells; register datasets and models
with sensitivity labels; run a training/weight op that produces a new registered version;
evaluate and compare versions; **Train Studio** — state a goal in plain language and an
LLM brain plans/runs weight ops autonomously, keeping the best model; export a model with
a generated model card; review audit log, governance, and compliance. The audit trail and
sensitivity labels (public / internal / confidential / restricted) are part of daily use.

## Capabilities and Constraints

- FastAPI + SQLite control plane; React + TypeScript + Vite frontend; in-house i18n
  (English source of truth, chiShona `sn` and isiNdebele `nd` fall back to English).
- Auth: argon2 + JWT in an httponly cookie; role-gated routes and tabs.
- **Hard constraint — zero runtime egress:** the browser and server must never reach a
  remote host at run time (no CDNs, remote fonts, icon hosts, or trackers). Build-time
  vendoring of assets is fine; runtime fetches are not.
- Mock-backed where no GPU exists (dev boxes are CPU-only, RAM-constrained); real training
  is gated on a GPU host. Append-only registry; crash-safe JSON stores.

## Brand Commitments

Name **Gadziriro** (Shona: "preparation / setup / the making-ready"), paired with the
descriptor **AI Workspace**. Multilingual by design (en/sn/nd). No logo or color system is
contractually fixed — the visual world is open for this redesign. Voice: plain, precise,
operator-facing; names the action and the state, no hype.

## Evidence on Hand

Real, in-product data: seeded demo accounts and a seeded base model (`llama`), live audit
events, registry versions, and governance records. **No** customer names, usage metrics,
testimonials, benchmarks, pricing, or third-party logos exist — future work must not
fabricate any of these.

## Product Principles

1. The perimeter is the product — sealed by default, egress is explicit and audited.
2. Nothing is destroyed — append-only versions; rollback is re-pinning, never deletion.
3. Everything is accountable — every consequential action lands in the audit log.
4. Operator clarity over spectacle — the interface serves a task; state must read true.
5. Works offline and in-territory — multilingual, self-hosted, no runtime dependence on
   anyone else's servers.

## Accessibility & Inclusion

Target WCAG 2.1 AA: keyboard operability with a visible focus indicator on every control,
contrast floors, `prefers-reduced-motion` honored, and trilingual UI (en/sn/nd).

<!-- Note: this record was written from the existing codebase and prior build context by
the design agent (the user was not re-interviewed for product truth, which the code already
establishes). The visual world is intentionally left open for the new-work step. -->
