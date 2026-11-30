# Gadziriro — Design Direction

**Archetype: Architectural Obsidian (instrument console).** Gadziriro is a
privacy-first, sealed ML control plane. The interface should read as a precision
instrument panel, not a generic SaaS dashboard. Subtraction over decoration;
every element earns its place.

Derived with the `unprompted` anti-slop rulebook
(https://github.com/mocasus/unprompted). Obey this file strictly; it overrides
median "AI default" instincts.

## Non-negotiables (zero-egress product)

- **No web fonts.** The browser must never fetch Google Fonts or any remote
  asset — that is egress, and egress is the one thing this product forbids.
  Character comes from tracking, hairlines and tabular numerals, not downloaded
  typefaces. Use the system stacks in `--font-display / --font-sans / --font-mono`.
- **No remote scripts, icon CDNs, or image hosts.** Everything renders offline.

## Palette (tokens live in `src/styles.css :root`)

- Surfaces: warm obsidian (`--bg-canvas`) → instrument panel (`--bg-surface`) →
  active well (`--bg-subtle`) → sunken (`--bg-sunken`). Never slate `#0f172a`.
- Ink: bone white `--fg-primary`, with `--fg-secondary` / `--fg-muted`.
- **One** signal accent: cobalt `--accent`. ~90% neutral / 10% accent budget.
- Status hues are **reserved for meaning** and kept visually distinct from the
  accent: `--sealed`/`--ok` green, `--egress` amber, `--broken`/`--danger` red.
  Never use a status hue as decoration; never use cobalt to signal state.

## Type

- Instrument labels (section labels, table headers, stat labels, eyebrows) are
  mono, uppercase, tracked `0.1em` — the `.eyebrow` treatment.
- Headings use `--font-display`, weight 600, negative tracking (`-0.02em`),
  `text-wrap: balance`. Body `text-wrap: pretty`, measure ≤ 68ch.
- All figures (tables, stats, badges, metrics) use `tabular-nums lining-nums`.

## Surface & motion rules

- Separate content with whitespace and **1px hairlines**, not stacked
  drop-shadow cards. No glassmorphism, no glow orbs, no gradients.
- Sharp radii only: `--radius-sm 4px` / `--radius 6px` / `--radius-lg 10px`.
  No balloon corners, no pill-shaped tabs.
- Tabs are a rail with an underline indicator, not filled pills.
- Transition explicit properties only (never `transition: all`); press feedback
  is `translateY(1px)`; honour `prefers-reduced-motion`.

## Copy

- No hype vocabulary ("supercharge", "seamless", "next-gen", "all-in-one…").
- No emoji crutches in labels/badges. No invented metrics or fake social proof.
- CTAs name a concrete outcome ("Start training", "Export CSV"), not "Get started".

## Verification

Run the anti-slop linter on changed frontend files before shipping UI:
`node slop-audit.mjs frontend/src` (from the `unprompted` skill). Target Grade A,
zero Tier-1/Tier-2 violations.
