---
id: "061"
title: Never quote your commands
milestone: M3 Better answers
depends_on: ["060"]
---

# 061 Never quote your commands

## Goal

Keep what your bindings run out of the report and everything made from it. A
marketplace reviewer found this in 0.3.14, on
[issue 19856](https://github.com/omacom/omarchy-plugin-marketplace/issues/19856), on
2026-12-27: a clash names a binding of yours that has no description by its whole
command, and the prediction keeps the whole report. So a check on a timer copies the
command, and any password or token in it, into the cache.

It was confirmed on fictional trees, and it goes further:

- `--ack` writes the same title to the reviewed file, and "Copy for agent" puts it in
  the prompt. Both are older than 0.3.14.
- A call of yours that never closes, or has a quote missing, is shown as a computed
  key, and its title quotes the call, command included.

These gave the command away, on a key a new default lands on:

```lua
hl.bind("SUPER + M", hl.dsp.exec_cmd("run fictional-secret"))
o.bind("SUPER + M", "", "run fictional-secret")
o.bind("SUPER + M", "Mine", "run fictional-secret"
o.bind("SUPER + M, "Mine", "run fictional-secret")
```

A binding with a description, and a computed key in a call that can be read, did not.

## Spec

- [What must never happen](../SPEC.md#what-must-never-happen)
- [Findings and exit codes](../SPEC.md#findings-and-exit-codes): your commands
- [What is kept](../SPEC.md#what-is-kept)
- [Reviewed findings](../SPEC.md#reviewed-findings): what an id is made from

## Scope

- **A clash.** A binding of yours with no description is called "your binding without
  a description". On a key with several, those with a description keep it. The fix
  names the line, such as "above your binding on line 12 of
  ~/.config/hypr/bindings.lua", and so does the evidence. The line stays out of the
  title and the detail, as an id is made from those. A default's command may still
  be shown: it is Omarchy's.
- **A call of yours that can't be read in full** is named by its line, in the
  evidence, and never quoted. It stays `unknown`.
- **The prediction** no longer holds the report. It keeps what `--after` needs from
  it, as data: the migrations whose removals couldn't be read, and for each file of
  yours the migrations that looked like they would edit it. `--after`'s own report
  doesn't change.
- **Predictions 0.3.14 kept.** Any run that isn't `--after`, `--root` or `--target`
  and finds a prediction in the cache that holds a report writes it again without
  it, whole and then moved into place. `--after` writes nothing, so it reads either
  shape. One that can't be read is left alone.
- **Docs.** The spec, the README on what the prediction holds, `docs/json.md` and its
  golden files where a title or the evidence changes, and the changelog. The changelog
  says that a clash with a binding without a description asks for review again, and
  that a line `--ack` wrote before for one can hold its command, in
  `~/.config/omaupdateimpact/reviewed`, for the user to delete.
- **Tests,** with a made-up secret in the command:
  - each of the four calls above, and a key with one described binding and one
    without: the secret is in none of the text report, `--json`, the prediction, the
    line `--ack` writes, and the prompt `State.js` builds
  - the same id after a line is added above the binding
  - the line in the fix and the evidence
  - `--after` gives the same report from a prediction of each shape
  - a kept prediction with a report is rewritten without it, by a run with an update
    and by one with none, and `--after` writes nothing
- **Review follow-ups.**
  - A description left out before options, as in
    `o.bind("SUPER + M", "run fictional-secret", { locked = true })`, puts the command
    in the title. Options aren't a command. A table there is one only when it has a
    key that Omarchy's `command_from` takes, such as `omarchy` or `launch`.
  - A computed key of yours is never quoted, only named by its line. Its expression can
    hold a command too, as in `hl.bind(key(hl.dsp.exec_cmd("run fictional-secret")),
    "x")`, and no rule about what reads as a key is sure to catch every one.
  - The text report gives the line of a computed key of yours and of a call that can't
    be read, on a `Fix:` line. Only `--json` had it.
  - A string or block comment that hides calls after it, in your file or the
    defaults, is `unknown`: `local x = "abc`, `local x = [[abc` and `--[[ abc`. All
    three gave exit 0 with a clash after them. This was in the backlog.

## Not in this ticket

- Editing the reviewed file. It is the user's, and only `--ack` and `--unack` write it.
- Finding secrets in text. The tool leaves the command out rather than guess what in
  it is secret. A description is the user's own words, and is shown.
- The release. That is 062.

## Done when

- [x] No command from a binding of yours is in the report, `--json`, the prediction,
      the reviewed file or the agent's prompt, for every call listed in Scope.
- [x] The fix and the evidence name the line of the binding.
- [x] The prediction holds no report, and one that 0.3.14 kept is rewritten without
      it.
- [x] `--after` works from both shapes, and writes nothing.
- [x] Each new test fails without its fix.
- [x] The spec, the README, `docs/json.md` and the changelog say what changed.
- [x] `tests/run` passes.
- [x] Options in the command's place don't make the command a description.
- [x] No expression of a computed key of yours is in any output.
- [x] The text report names the line of each call of yours it couldn't compare.
- [x] A quote, `[[` or `--[[` left open before a binding is `unknown`, never clear,
      also when a call before it was read.
