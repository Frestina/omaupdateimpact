---
id: "055"
title: Lint and check against v4.6.1
milestone: M4 Plugin
depends_on: ["054"]
---

# 055 Lint and check against v4.6.1

## Goal

Check the plugin against the stable release people now run. v4.6.0 reached stable
on 2026-12-05 and v4.6.1 followed. CI still lints the plugin against v4.0.6 and
v4.5.0 only, and the spec says the plugin and the menu row were checked against
those two. So the shell most stable users have is linted only by hand, as 054 did.

The widget now has three paths, one per shell: before 4.5.0 the mark goes in
`text`; on 4.5.x it goes in `labelText` and the widget widens the slot; from 4.6.0
the button widens the slot itself (`labelExtent`). Each tag covers one path, so
all three stay.

A run on the owner's machine on 2026-12-12, from 4.6.0-1 to v4.6.1, was checked by
hand against the release files and was right: exit 0, 205 default bindings, 9
pending migrations with no removals and no writes in the home, and no deleted
commands.

## Spec

- [Install](../SPEC.md#install): the menu row's format
- [Plugin](../SPEC.md#plugin): what it was checked against, What it runs and
  touches, Tests
- [Checks](../SPEC.md#checks): switches aren't new default shortcuts

## Scope

- CI's "Lint the plugin's QML" step lints against v4.0.6, v4.5.0 and v4.6.1. The
  comment above the step says why each stays, and the example in
  `tests/lint-plugin` names v4.6.1.
- Read v4.6.1's own files, not memory or this ticket, against what the spec says
  Omarchy does:
  - The menu row: `default/omarchy/omarchy-menu.jsonc` and the menu code that reads
    `~/.config/omarchy/extensions/omarchy-menu.jsonc`.
  - The launcher `omarchy-launch-floating-terminal-with-presentation`, which joins
    its arguments and runs them in a second `bash -c`. The comment in
    `tests/test_plugin.py` names the versions.
  - `wl-copy`, as "Copy for agent" runs it, and that Omarchy still installs
    `wl-clipboard`.
  - The shell functions the plugin calls: `serviceFor`, `updateEntryInline` and
    `Util.execArgv`, `BarIconButton`'s `labelText` and `labelExtent`, and how the
    shell counts a plugin as enabled from `shell.json`.
- If they still hold, the spec's two "checked against … v4.0.6 and v4.5.0" lines
  and the comment in `tests/test_plugin.py` add v4.6.1. If one doesn't hold, stop
  and tell the reviewer. Don't change the plugin in this ticket.
- **A test for switches.** The bindings check has left new defaults on a switch out
  of "New default shortcuts" since 001, and no test holds it. The spec now says so.
  Add a test that a new default on `switch:on:...` isn't listed, and one that a
  new default on a switch you bound is still a clash.

## Not in this ticket

- The trimmed release fixtures, the golden files, the README's report and the
  recording stay on v4.0.6 and v4.5.0-rc2. See the backlog.
- A release. That is 056.

## Done when

- [x] CI's lint step names v4.0.6, v4.5.0 and v4.6.1, and `tests/lint-plugin` passes
      on all three trees locally. `main` isn't pushed until 056, so CI's own run is
      checked there.
- [x] `tests/lint-plugin` names v4.6.1 in its example.
- [x] Each item under "Read v4.6.1's own files" was checked in v4.6.1's files, and
      the message to the reviewer says what was read.
- [x] The spec and `tests/test_plugin.py` name v4.6.1 where they say what was
      checked.
- [x] The two switch tests pass, and the first fails without the rule.
- [x] `tests/run` passes.
