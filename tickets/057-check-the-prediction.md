---
id: "057"
title: Check the prediction after the update
milestone: M3 Better answers
depends_on: ["056"]
---

# 057 Check the prediction after the update

## Goal

Find out whether a report was right. Today nobody knows unless they look by hand,
as the reviewer did for the update from 4.6.0-1 to 4.6.1-1 on 2026-12-12. The
report said 9 migrations were pending and nothing would be removed. Afterwards all
9 were in the state folder, and `pacman.log` showed no removals. That check took
reading four files and a log. `--after` does it in one command, and a wrong
prediction becomes a bug report with its evidence.

## Spec

- [Checking the prediction](../SPEC.md#checking-the-prediction): all of it
- [Choosing the release](../SPEC.md#choosing-the-release): the "no update" line
- [Files](../SPEC.md#files)
- [JSON](../SPEC.md#json): fields, groups and golden files
- [What must never happen](../SPEC.md#what-must-never-happen)

## Scope

- **Keep the prediction.** Every run on this machine whose document is `clear`,
  `attention` or `incomplete` writes `.omaupdateimpact-prediction.json` in the
  release's cache folder, whole and then moved into place, with what the spec
  lists. Nothing is kept with `--root` or `--target`, or on `failed` or
  `noUpdate`. Writing it never changes the run's output or exit code. If it can't
  be written, one line on stderr says so, as for the notes.
- **`--after`.** Reads the prediction for the installed version, holding a shared
  lock on its release, and checks the release, migrations, packages and edits as
  the spec says. No request to GitHub, and no download. Bad usage with a tag,
  `--root`, `--target`, `--ack` or `--unack`.
- **Its report and `--json`.** The text report is printed from the document, as
  the check's is. Exit codes as the spec's table. Each `--after` note has a group,
  and `docs/json.md` describes the document and lists the groups. Golden files
  for each result in `tests/fixtures/json`, on fictional trees.
- **"No update" names it.** The `noUpdate` document gains `prediction`, and the text
  says `--after` checks it, when a prediction for the installed version is kept.
  The golden file for `noUpdate` changes with it.
- **README.** A short section on `--after`: what it checks, that the prediction
  stays in the cache, and its limits. The orphan cleanup line in the limits says
  `--after` lists those removals as notes.
- **Tests,** on fictional trees, with `pacman` and `omarchy-version` stubbed as the
  end-to-end tests stub them, and a fictional `pacman.log`:
  - a run with an update keeps a prediction, and `--root` and `--target` don't
  - every prediction held: exit 0
  - a "will remove" package still installed, and an explicit package removed
    without a prediction: each exit 1, with the log line as evidence
  - a dependency removed without a prediction is a note
  - a migration still pending is a note
  - an edited file that changed, didn't, or went
  - a `default/hypr` or `migrations` file that differs: `unknown`, exit 3
  - `pacman -Qq` failing: packages `unknown`, exit 3
  - no prediction for the installed version: exit 2, naming the releases that have
    one
- **Review follow-ups.** An unpredicted removal says it was removed after the
  prediction, not that the update removed it, and says what to do if you removed it
  yourself. The README's exit 1 line says the same. "Migrations that ran" is a count,
  without one item per migration.
- **A real run.** Before updating, if an update is out while this ticket is
  worked, run the check on this machine and then `--after` once updated. If none
  is out, say so and leave it for the next update. Don't update the machine to
  test this.

## Not in this ticket

- The plugin. It doesn't run `--after` or show its result. See the backlog.
- Bindings at runtime, through `hyprctl`. See the backlog.
- Commands and plugins. The release check covers the files they come from.

## Done when

- [x] A run with an update keeps the prediction in the release's cache folder, with
      what the spec lists, and `--root` and `--target` runs keep none.
- [x] `--after` checks the release, migrations, packages and edits as the spec says,
      with the exit codes in its table.
- [x] `--after --json` and the `noUpdate` document's `prediction` match
      `docs/json.md`, with golden files.
- [x] Every test listed in Scope passes, and each one that tests a rule fails
      without it.
- [x] Nothing is written outside the cache, and nothing is requested over the
      network, by `--after`.
- [x] The README describes `--after` and its limits.
- [x] A real run, or the reason there wasn't one.
- [x] An unpredicted removal of a package installed by choice doesn't say the update
      removed it, and its fix covers a removal you made yourself. A test holds the
      title.
- [x] "Migrations that ran" has no `items`, and `--all` prints it in one line.
- [x] `tests/run` passes.

## The real run

No update was out on 2026-12-12: 4.6.1-1 is the newest on stable, and the check
says there is no update. So no prediction was kept, and the run before and after an
update waits for the next one. On the real files, the installed `default/hypr` and
`migrations` match the cached v4.6.1, all 504 files, so the release check would
pass. `pacman.log` has no removal after the 20:04 update, as the reviewer found.

The next one came on 2026-12-27: the same laptop, from 4.6.1-1 to 4.6.3-1, with the
prediction made just before. `--after` gave exit 0. The reviewer checked it by hand:
all 27 migrations are in the state folder, all 1188 packages are still installed,
`pacman.log` has no removals, and `default/hypr` and `migrations` match the tag. The
report predicted no removals and no edits, so a real one of those is still to come.
