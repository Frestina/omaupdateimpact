---
id: "063"
title: Show a description only when it is sure to be one
milestone: M3 Better answers
depends_on: ["061"]
---

# 063 Show a description only when it is sure to be one

## Goal

Close the last way 061 left for a command to be quoted. In
`o.bind("SUPER + M", "run fictional-secret", opts)` the description was left out, and
the command is shown as one. 061 recorded that as a limit. The marketplace's reviewer
turned it down on 0.3.15, on
[issue 19856](https://github.com/omacom/omarchy-plugin-marketplace/issues/19856), on
2026-12-27: "Show only the file and line when a description cannot be identified
confidently, including in the report copied for an agent."

## Spec

- [What must never happen](../SPEC.md#what-must-never-happen): rule 6
- [Reading release formats](../SPEC.md#reading-release-formats): your own bindings
- [Findings and exit codes](../SPEC.md#findings-and-exit-codes)

## Scope

- **A list of what is a command, not of what isn't.** In a call where the
  description goes by its place (`o.bind`, `o.rebind`, `o.bind_toggle`,
  `o.bind_hold`), your description is shown only when every command of the call is
  one of these:
  - a string, or strings and values joined with `..`
  - a table with a key Omarchy's `command_from` takes, as in 061
  - a function written there
  - a call to `hl.dsp.` something, or to an `o.` helper that gives a command, such as
    `o.launch`. Read which ones from the releases' `helpers.lua`.
  - a variable the same file sets once, before the call, to one of the above

  Anything else, such as a variable the file doesn't set, one set twice, or any other
  call, makes it "your binding without a description", with its line.
- **`hl.bind`** names its description in its options, so it is shown whatever the
  command is.
- **Everywhere.** The text report, `--json`, the panel, the reviewed file and the
  agent's prompt all come from the same finding. The tests check each.
- **Defaults** don't change.
- **Docs.** The README's line on what is quoted, and the changelog. In 0.3.15's section
  of the changelog, "If you marked such a clash reviewed" follows the wrong bullet:
  move it under the first one.
- **Tests:** each kind of command above with its description shown, and each of these
  with it left out, with a made-up secret in its place: options in a variable set in
  the file, in one that isn't, in one set twice, in a parameter of a function, and
  from a call such as `opts()`. All four helpers. The fuzz test takes these in too.

## Not in this ticket

- Following a variable into another file, or through another variable.
- The release. That is 064.

## Done when

- [x] A description is shown only in a call whose commands are all known to be
      commands, or by `hl.bind`'s options.
- [x] No made-up secret is in any output, for every case in Scope.
- [x] A described binding whose command is in a variable the file sets keeps its
      description.
- [x] The defaults of every release read as before.
- [x] Each new test fails without its fix.
- [x] The README and the changelog say what changed.
- [x] `tests/run` passes.
