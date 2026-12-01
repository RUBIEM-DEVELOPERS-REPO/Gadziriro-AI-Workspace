---
name: Gadziriro AI Workspace
description: A cartographic finding-aid for a sealed, auditable ML workspace.
world: "survey-sheet"
colors:
  paper: "oklch(0.978 0.006 110)"
  paper-sheet: "oklch(0.992 0.003 100)"
  paper-well: "oklch(0.955 0.008 112)"
  paper-sunken: "oklch(0.935 0.010 112)"
  ink: "oklch(0.265 0.022 165)"
  ink-2: "oklch(0.430 0.020 165)"
  ink-3: "oklch(0.560 0.016 165)"
  trace: "oklch(0.470 0.115 248)"
  sealed: "oklch(0.520 0.130 150)"
  egress: "oklch(0.560 0.120 62)"
  danger: "oklch(0.520 0.190 26)"
typography:
  display:
    fontFamily: "Archivo, ui-sans-serif, system-ui, sans-serif"
    fontSize: "clamp(1.5rem, 1.3rem + 0.9vw, 2.1rem)"
    fontWeight: 600
    lineHeight: 1.1
    letterSpacing: "-0.03em"
  body:
    fontFamily: "Archivo, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: "0em"
  mono:
    fontFamily: "ui-monospace, Cascadia Code, Consolas, monospace"
    fontSize: "0.85rem"
    fontWeight: 400
    lineHeight: 1.5
    letterSpacing: "0em"
rounded:
  none: "0px"
  sm: "2px"
  md: "4px"
spacing:
  xs: "4px"
  sm: "8px"
  md: "16px"
  lg: "24px"
components:
  button-primary:
    backgroundColor: "{colors.trace}"
    textColor: "{colors.paper-sheet}"
    rounded: "{rounded.sm}"
    padding: "8px 16px"
  button-primary-hover:
    backgroundColor: "oklch(0.42 0.12 248)"
    textColor: "{colors.paper-sheet}"
  button-secondary:
    backgroundColor: "{colors.paper-sheet}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "8px 16px"
  panel:
    backgroundColor: "{colors.paper-sheet}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "21px 22px"
---

## Overview

**World: Survey Sheet.** Gadziriro reads as a cartographic finding-aid — an
ordnance-survey sheet crossed with an archival register. Operators spend long
sessions reading dense, consequential data (registry lineage, audit trails,
governance records) on sealed infrastructure, so the surface is a calm, precise
working document, not a dashboard performance. Mode is **Operate**: ambition
shows as precision and restraint. The page is warm chart paper under a faint
graticule; everything is drawn with hairline contour rules and set in one
grotesque; a single cartographic **trace** blue marks the one thing that is
active. Colour is scarce on purpose — it is reserved almost entirely for the
sealed / egress / broken status hues, so state always reads true at a glance.

Supersedes the earlier "Architectural Obsidian" direction. Chosen by the user
from the impeccable operate-mode direction roll (the Survey Sheet alternate).

## Colors

~90% of the surface is paper and ink. The ink is a **survey green-black**, never
pure black; secondary and muted text are tints of that same hue, never flat gray.
The one accent — `trace`, a cartographic blue — is held deliberately clear of
every status hue and marks only the active element (selected tab, active session,
the operator's own chat turn, primary action). Status colour is meaning-bearing
and nothing else: `sealed` green for no-network, `egress` amber for an open path,
`danger`/broken red for failure. Status green sits at higher chroma than the ink
green so the two never blur.

## Typography

One voice: **Archivo**, self-hosted (variable, two subsets, ~41 KB total)
— no runtime font fetch, consistent with the zero-egress product rule. Hierarchy
comes from weight, size and tracking, not from a second family. Display is 600
weight at `-0.03em`. A **monospace** carries data only — table cells, coordinates,
IDs, metrics, cell editor — always with `tabular-nums lining-nums` so figures
align. Monospace is never used as a "technical" costume for prose or labels.

## Layout

A sticky title-block top bar (brand + tab rack) over a centered content column
(`max-width: 1320px`). Panels are boxed map legends with a titled header strip
divided by a hairline. The workspace is a 360px index column beside the working
pane, collapsing to a single column below 860px. Wide tables scroll inside a
bounded container rather than clipping.

## Elevation & Depth

A printed sheet is nearly flat. There are no decorative shadows and no glow
halos. The only authored depth is on the sticky top bar (a hairline plus a soft,
offset drop to lift it over scrolling content). Separation everywhere else is
carried by 1px contour hairlines and tonal paper steps (sheet → well → sunken).

## Shapes

Sharp survey geometry: radii are `0 / 2px / 4px`. Boxed legends, square
classification chips, square status tags. No balloon corners, no pills. The
active session row carries a 3px trace-blue left edge (a surveyed margin), the
one sanctioned one-sided mark in the system.

## Components

- **Tabs:** a rack; the active tab carries a 2px trace underline, never a
  filled pill. Full keyboard arrow/Home/End support, visible focus ring.
- **Buttons:** primary is solid trace blue; secondary is a hairline sheet button;
  danger is a quiet red outline. All press with `translateY(1px)`; disabled states
  are explicit (muted ink on sunken paper), never just lowered opacity on the
  happy path.
- **Inputs:** paper field, hairline border, trace caret; focus draws an inset
  trace rule rather than a glow. Every field has a persistent visible label.
- **Badges / chips:** square, the hue in the border and text, a tint of paper
  behind — legible in both the sealed and egress states.
- **Browser surfaces are themed** from the palette: text selection, caret,
  custom scrollbars, focus rings, underline offset, and tabular numerals.

## Do's and Don'ts

- **Do** reserve colour for meaning; spend the page on paper, ink and one trace.
- **Do** carry state in the status hues and in form (the trace margin, the tab
  underline), so a colour-blind operator still reads it.
- **Do** keep numerals tabular and data in mono.
- **Don't** add an eyebrow/kicker label above a heading — the heading carries its
  own weight.
- **Don't** use monospace as decoration for non-data text.
- **Don't** introduce a second accent, gradients, glass, glow orbs, or emoji/
  unicode as icons.
- **Don't** fetch anything at run time (fonts, icons, scripts) — vendor at build.
