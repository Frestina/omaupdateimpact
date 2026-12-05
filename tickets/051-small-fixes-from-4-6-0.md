---
id: "051"
title: Small fixes from 4.6.0's report
milestone: M3 Better answers
depends_on: ["050"]
---

# 051 Small fixes from 4.6.0's report

## Goal

A few lines in the report and the README are wrong or missing, as of 4.6.0.
Each one is small. Together they make the report and the README honest about
the update people are running now.

## Spec

- [Reading release formats](../SPEC.md#reading-release-formats)
- [Exit codes](../SPEC.md#exit-codes)
- [Docs](../SPEC.md#docs)

## Scope

- **"The computed key key".** v4.6.0's `bindings/dictation.lua` binds a key held
  in a variable named `key`, and the limit reads "The computed key key isn't the
  same in both versions". As the spec now says, a bare name is called a variable:
  "The key in the variable key isn't the same in both versions, so it wasn't
  compared." Other expressions read as now.
- **The README's exit 3** says "couldn't run". The spec says "couldn't run in
  full", and a check that ran in part also gives 3. Use the spec's words.
- **The README's Limits:**
  - The update's own orphan cleanup isn't predicted. `omarchy-update` ends by
    removing every package installed only as a dependency that nothing needs any
    more. On 4.5.0 to 4.6.0 that took 32 packages on one machine, after Nautilus
    and evince went. None was installed by choice. Say in one or two lines that
    these aren't in the report.
  - `omarchy_preinstalled_bindings = false` isn't read either. Name it next to the
    `omarchy_default_bindings` line. A default it turns off can still be reported
    as a clash, which is a false alarm, not a miss.
- **Tests:** the bare-name title, and an expression that only starts with a name
  (`key .. "x"`) still reads as now. It fails without the fix.
- **Backlog:**
  - Take out "The README's exit 3 says 'couldn't run'".
  - In "The update's orphan cleanup isn't read", drop "Say in the README's limits
    that they aren't covered".
  - In "`omarchy_preinstalled_bindings = false`", drop the part about naming it in
    the README. Reading it stays there.
  - In "What v4.6.0's report left open", take out the "computed key key" line.

## Not in this ticket

- Reading `omarchy_preinstalled_bindings` or predicting the orphan cleanup.
- A release.

## Done when

- [ ] A computed key that is a bare name is titled as a variable.
- [ ] The README's exit 3 says "couldn't run in full".
- [ ] The README's Limits name the orphan cleanup and
      `omarchy_preinstalled_bindings = false`.
- [ ] The new test fails without its fix.
- [ ] The backlog lines are changed as above.
- [ ] `tests/run` passes.
