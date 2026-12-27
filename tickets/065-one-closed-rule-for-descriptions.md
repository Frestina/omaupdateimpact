---
id: "065"
title: One closed rule for when a description is shown
milestone: M3 Better answers
depends_on: ["063"]
---

# 065 One closed rule for when a description is shown

## Goal

The marketplace's reviewer found two more ways on 0.3.16's commit, on
[issue 19856](https://github.com/omacom/omarchy-plugin-marketplace/issues/19856), on
2026-12-27. `hl.bind`'s description can come from a nested expression, and a table is
taken for a command by a key's name, whatever its value. "When the effective
description or positional signature is uncertain, keep only the file and line."

061 and 063 each closed the ways that were known. This one turns it into one rule: a
description is shown only when the file, the call and every part that decides it are of
the few plain forms below. Everything else is "your binding without a description".

## Spec

- [What must never happen](../SPEC.md#what-must-never-happen): rule 6
- [Reading release formats](../SPEC.md#reading-release-formats): your own bindings

## Scope

- **The file.** No description in it is shown when `o` or `hl` may not be Omarchy's and
  Hyprland's own:
  - `o` or `hl` is used in any way but `o.name(...)` or `hl.name(...)`, with more
    fields for `hl.dsp`: set, passed on, put in a table, indexed with `[`, or a
    parameter. Defining a new helper, such as `function o.mine()`, is fine, but not one
    of a name the reader relies on.
  - it has one of `_G`, `_ENV`, `load`, `loadstring`, `loadfile`, `dofile`, `require`,
    `rawset`, `setmetatable`, `getmetatable`, `setfenv`, `getfenv`, `debug` or `goto`
    as a name
- **The call.** It stands alone as a statement, and has no more arguments than the
  helper takes. The options are left out, `nil`, a table written there or a variable.
- **`hl.bind`.** The options are a table written there, as the whole argument. It has
  the key `description` once, directly in it, its whole value is one string, and no key
  is in brackets.
- **A command table.** Every entry is `name = value`, no name comes twice and no key is
  in brackets. The key Omarchy's `command_from` would use has a string that isn't empty,
  or a `..` join, as its whole value. This goes for a table in a variable too.
- **A command string** isn't empty.
- **Tests.** For each line above, the forms that show and the ones that don't, through
  the text report, `--json`, the reviewed file, the prediction and the agent's prompt.
  These all show the made-up secret in 0.3.16, with `R` for `"run fictional-secret"`:
  - `hl.bind(K, f, OPTIONS)` with OPTIONS as `{ x = { description = R } }`,
    `{ on = function() y({ description = R }) end }`, `make({ description = R })`,
    `x or { description = R }`, `{ description = R }.y`,
    `{ description = R, description = "Mine" }`,
    `{ description = R, ["description"] = "Mine" }`, `{ description = R .. x }`,
    `{ description = R and "Mine" }`, `{ description = R == x }` and
    `{ description = R:sub(1, 0) }`
  - `local hl = mine` or `function hl.bind() end` before `hl.bind(K, f, { description = R })`
  - `o.bind(K, R, COMMAND)` with COMMAND as `{ launch = x }`, `{ launch = f() }`,
    `{ launch = (nil) }`, `{ launch = true }`, `{ launch = "" }`, `{ menu = {} }`,
    `{ launch = "a" and nil }`, `{ launch = "a", launch = nil }`,
    `{ launch = "a", ["launch"] = nil }`, `""` and `hl.dsp.a("a") .. x`
  - `o.bind(K, R, "a", "b", "c")` and `o.bind(K, R, "a").x("b")`
  - `local x = o x.bind = f`, `rawset(o, "bind", f)`, `_G.o.bind = f`, `_G["o"] = f`,
    `f(o)`, `setmetatable(o, f)`, `local t = {o}`, `load("o.bind = f")()`,
    `local _ENV = f` and `local x = hl` before `o.bind(K, R, "a")`
- **Ordinary files keep their descriptions.** Read as yours, the installed Omarchy's
  `default/hypr/bindings` lose no more descriptions than with 0.3.16, but for those a
  line above names. Say which in the report to the reviewer.
- **Docs.** The README says it shorter: a description is shown only in a plain binding,
  with an example or two, and the rest are named by their line. The changelog.

## Not in this ticket

- Showing more descriptions, such as ones for `o.universal_paste`.
- The release. That is 066.

## Done when

- [ ] Each form listed under Tests is named by its line, in every output.
- [ ] A plain binding of each helper and of `hl.bind` keeps its description.
- [ ] The defaults of every release read as before.
- [ ] Each new test fails without its fix.
- [ ] The README and the changelog say what changed.
- [ ] `tests/run` passes.
