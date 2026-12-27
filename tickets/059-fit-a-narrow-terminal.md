---
id: "059"
title: Fit a narrow terminal
milestone: M3 Better answers
depends_on: ["058"]
---

# 059 Fit a narrow terminal

## Goal

Make the report read well in a tiled window. It always fills lines to 88
characters, whatever the terminal's width. On 2026-12-27, in a window a little
narrower than that, the terminal broke those lines a second time: "2026-1" ended
one line and "2-27" was alone on the next. In fullscreen the same report was fine.
Tiled windows are the normal case on Omarchy.

Some lines aren't filled at all: the first line, the headings with their hints, the
counts, the closing lines and everything printed when there is no update. They
break the same way.

## Spec

- [The report](../SPEC.md#the-report)
- [JSON](../SPEC.md#json): a note's title is never split

## Scope

- **The width.** On a terminal the report fills to the terminal's width, and to 88
  when it is wider. Off a terminal it fills to 88, as now. The width is that of the
  terminal stdout is on, not `COLUMNS`. A width that can't be read, or is 0 as on a
  new pseudo-terminal, counts as 88. Under 40 it fills to 40.
- **Every line.** All of the check's report, `--after`'s and the "no update" lines
  go through the same fill. Only a note's title doesn't, by the spec: the terminal
  breaks one that is too long.
- **Nothing to copy is split.** That holds for what the "no update" lines name too,
  such as `omaupdateimpact v4.6.3` and `omaupdateimpact --after`. One longer than
  the width stays whole on its own line.
- **Colour.** Colour codes don't count as width, so a line is filled before it is
  painted.
- **The test warnings.** Since 058, `tests/run` prints "ResourceWarning: Implicitly
  cleaning up <HTTPError ...>". The tests make HTTP errors that nothing raises or
  closes, such as the 503 in `RateLimits.api_failure`. Close them, or make them only
  when they are asked for. Don't silence the warning.
- **Tests:**
  - at 60 columns, no line of a report with findings of every level, of `--after`
    and of "no update" is wider than 60, but for a note's title and a line to copy
  - at 200 columns and off a terminal, lines fill to 88
  - a width of 0, one that can't be read, and one under 40
  - `COLUMNS` changes nothing
  - at 40 columns, no command or line to copy is split
- **Docs.** The changelog, under Unreleased. The README's report and `docs/demo.svg`
  are recorded at 88. If either changes, record it again.

## Not in this ticket

- Filling a wide terminal. Lines stop at 88 because longer ones are harder to read.
- `--json`, `--help` and what goes to stderr.
- The panel, which wraps its own text.

## Done when

- [x] In a terminal narrower than 88 columns, no word of the report is broken by the
      terminal, but in a note's title or something longer than the width.
- [x] At 88 columns or more, and off a terminal, lines fill to 88.
- [x] A command or a line to copy is never split.
- [x] "Open report" in the panel gives a report that fits its window. The owner
      opened one in Omarchy's floating terminal, which "Open report" uses, on
      2026-12-27. It holds 88 characters on that machine, with little to spare.
- [x] Each new test fails without its fix.
- [x] `tests/run` prints no `ResourceWarning`, and passes.
- [x] The changelog says what changed.
