---
id: "050"
title: Read removals from a list the migration fills
milestone: M3 Better answers
depends_on: ["049"]
---

# 050 Read removals from a list the migration fills

## Goal

On 2026-12-05 the report for 4.5.0 to 4.6.0 said "check it by hand" for
migration 1795805414. That migration then removed `dell-xps13-sidecar-amps` from
the laptop. It collects the names first and drops them all at once:
`to_drop+=(dell-xps13-sidecar-amps)`, then `omarchy-pkg-drop "${to_drop[@]}"`.
v4.6.0's Kvantum migration, 1785351479, does the same with a `for` loop over
literal names. The reader can name these packages, so it should.

The same report sent 1794931275 and 1796064502 to be checked by hand because
`bin/omarchy-models-warmup` couldn't be read. That command removes nothing. The
reader loses its place in it, and the cause isn't known yet.

## Spec

- [Reading migrations](../SPEC.md#reading-migrations)
- [What must never happen](../SPEC.md#what-must-never-happen)

## Scope

- **Arrays filled with literal names.** A removal whose argument is
  `"${name[@]}"` reads the names the migration put in `name`, as the spec now
  says: `name=(a b)`, `name+=(a)`, and `name+=("$p")`, alone or behind `&&`, inside
  `for p in a b`. Each name is "may remove". One way of filling it
  that isn't one of those, such as `$(...)`, `mapfile`, or a loop over
  something other than literal words, keeps the migration `unknown`, as now. An
  add from an array cancels nothing, as an add it can't read does now.
- The packages check alone changes. The edits check also reads arrays as
  `unknown` (the backlog's "Arrays in migration writes"), and stays as it is.
  If the change needs the shared tokenizer, it must not change what the edits
  check reads: its tests show that.
- **`omarchy-models-warmup`.** Find why `package_commands` raises `ShellUnread` on
  v4.6.0's `bin/omarchy-models-warmup`. Its lines 310 to 331, the `while true`
  loop alone, fail by themselves, and they are valid bash. Fix the reader and add
  the smallest script that shows it as a test. If the fix is larger than the
  reader's own rules allow, say so in your message rather than working around it.
- **Docs:** the README's Limits gives `"${targets[@]}"` as an example of a removal
  it can't name. Change that example and say which arrays are read.
- **Tests:**
  - 1795805414's shape and 1785351479's shape each report their packages as "may
    remove", from small fictional scripts.
  - An array filled from `$(...)` or `mapfile` is still `unknown`. 1794330979's
    shape, a list from `pacman -Rc --print`, stays `unknown`.
  - The warmup shape reads, and a script with a removal after it is still found.
  - The edits check reads the same as before on the fixtures and on v4.5.0-rc2.
  - Each test fails without its fix.
- **A real run** of 4.5.0 to `v4.6.0`, stable, in a throwaway home with no
  migrations run. It names `dell-xps13-sidecar-amps`,
  `linux-firmware-cirrus-dx13260`, `kvantum` and `kvantum-qt5` when they're
  installed. Check that with a fake `pacman -Qq`, or say how you checked. The
  limits no longer list 1785351479, 1795805414, 1794931275 or 1796064502.
  1794330979 is still there. Compare the rest with the 049 run, and explain any
  other change.
- Take the "Removals it couldn't read" line out of the backlog's "What v4.6.0's
  report left open".

## Not in this ticket

- Arrays in the edits check.
- 1794330979, whose list comes from pacman's output.
- A release.

## Done when

- [ ] A removal from an array filled with literal names, directly or by a `for`
      loop over literal words, names those packages as "may remove".
- [ ] Any other array keeps the migration `unknown`.
- [ ] `bin/omarchy-models-warmup` reads, and the cause is tested.
- [ ] The edits check is unchanged.
- [ ] The README's Limits says which arrays are read.
- [ ] Each new test fails without its fix.
- [ ] The real run on `v4.6.0` reads as above.
- [ ] `tests/run` passes.
