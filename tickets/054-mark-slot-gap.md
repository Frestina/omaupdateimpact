---
id: "054"
title: No gap beside the bar icon's mark
milestone: M4 Plugin
depends_on: ["053"]
---

# 054 No gap beside the bar icon's mark

## Goal

On Omarchy 4.6, the bar icon has a wide empty gap beside it whenever it shows a
mark (the count, `?` or `…`). From 4.6.0, `BarIconButton` widens its own slot by
its label (`fixedWidth: slotSize + labelExtent`). The widget still widens
`slotSize` by the mark's length as well, as 038 did for 4.5.0, so the width is
added twice. In 4.5.0 the button kept `fixedWidth: slotSize`, so the widget's
widening was needed there.

## Spec

- [What the bar shows](../SPEC.md#what-the-bar-shows)

## Scope

- Where the button has `labelExtent` (4.6.0 on), the slot stays one icon's, and
  the button adds the label's width itself.
- Where it has `labelText` but no `labelExtent` (4.5.x), and where it has neither
  (before 4.5.0), the slot widens with the mark's length, as it does now.
- The spec's "What the bar shows" says who widens the slot, and why.
- **Tests:** a test that fails without the fix.
- **A real run:** `demo/run` with `--out` into the scratchpad, before and after,
  on the installed 4.6 shell. The icon with a count has no gap to its neighbours
  wider than an icon's. Delete the images afterwards.

## Not in this ticket

- Seeing it on a 4.5.0 shell. That shell isn't installed; the lint covers the QML.
- A release.

## Done when

- [x] On a shell whose button has `labelExtent`, the slot doesn't widen for the mark.
- [x] Older shells widen it as before.
- [x] A test fails without the fix.
- [x] The spec says who widens the slot.
- [x] A real run on 4.6 shows no extra gap.
- [x] `tests/lint-plugin` passes against v4.5.0 and v4.6.1.
- [x] `tests/run` passes.
