---
id: "039"
title: Release 0.3.0 and update the listing
milestone: M4 Plugin
depends_on: ["023", "038", "040", "041", "042", "043", "044", "045", "046", "047", "048", "049"]
---

# 039 Release 0.3.0 and update the listing

## Goal

Ship the work held on `main` since the listing went into review, as one version,
and get the marketplace to verify it.

## Spec

- [Install](../SPEC.md#install)
- [Plugin](../SPEC.md#plugin)

## Scope

- The marketplace listed `d092046`, which is `v0.2.0` plus spec and ticket edits.
  `omarchy plugin add` clones `main` as it is, so whatever is pushed reaches users
  at once. The listing shows it as unverified until a full-SHA update request is
  approved. So the version, the tag and the push go out together, and the update
  request follows straight after.
- Prepare the version with the `omarchy-plugin-release` skill. It is 0.3.0, as the
  changelog's Unreleased holds new features: "Mark reviewed", `--unack`, "Ask
  agent", a newer release's report in the panel, and notes in groups. `__version__`
  and `manifest.json` both say it. The changelog gives 0.3.0 its date.
- A new `preview.png` from `demo/run`: the panel with "Mark reviewed" and "Ask
  agent", and its findings closed, as 033 left it. Since 033, "Mark reviewed" is
  inside each finding, so the owner chose to open the first one, with the rest
  closed. `demo/run` opens it in its own copy of the widget. The icon stays in the top bar,
  left of the fleetlog icon, as in 023, and the data stays fictional. This is the
  backlog's "A preview with the new buttons".
- Scan the committed tree (`git archive`, or a fresh clone) with the release and
  publish skills. It should find no more than 023's did: no `FINDING` but
  `remote-git-execution-unpinned`. Answer anything new in the update request,
  honestly, as 023 did.
- The README's clone names `v0.3.0`.
- Push `main` and tag `v0.3.0` together, with a GitHub release whose notes come
  from the changelog. Watch CI on that push until every job ends. It is also the
  first CI run for 030 to 038, and 037's lint against v4.5.0 runs there for the
  first time.
- Prepare the update request with the `omarchy-plugin-publish` skill, naming the
  full SHA of the tagged commit. The owner confirms its text and attestations before
  it is sent. Answer review comments until the new SHA is verified.
- When the update request is in review, `tickets/README.md`'s hold note goes back
  on, naming the SHA in review. When it's verified, the note says pushes are open.

- CI failed on `v0.3.0`'s push: a test from 034 ran the real `pacman -Qq`, and
  Ubuntu's runners have none. The command and plugin were fine. A published tag
  never moves, so the owner chose 0.3.1, with only that test fixed. Its tag, its
  green CI and the SHA the marketplace verifies are one commit, and the README's
  clone names `v0.3.1`. `v0.3.0` stays as published.

- The marketplace's review of 0.3.1 on 14152 found the migration reader's brace
  expansion unbounded. The owner chose to fix it in 040 and release 0.3.2, and 14152
  then names 0.3.2's SHA. 040 found 041, an older crash on `$(<file)`, and the
  owner put it in 0.3.2 too.

- The review of 040 found its memory unbounded in total, and the bindings reader
  unbounded, as the migration reader was in 14152. The owner chose to bound both and release
  0.3.3, in 040's follow-ups and 042, and 14152 then names 0.3.3's SHA.

- The review of 042 also found the command reader unbounded, one command of N such
  words costing N². The owner chose 043, and 0.3.4 is the release and the SHA in
  review; 14152 answers the finding there.

- Review follow-ups, from the 2026-11-07 handoff: the Done-when boxes that name
  0.3.3 say the shipped state instead (0.3.4; the changelog dates 0.3.0 through
  0.3.4; the README's clone names `v0.3.4`; `v0.3.4` is the release on the commit
  pushed to `main`), and the scan box spells what the scan found — no
  `FINDING`-level result, and no `remote-git-execution-unpinned` on this tree, which
  0.2.0's did. The verification and install boxes wait on the marketplace, and now
  behind 044: the maintainer's fourth finding came on 0.3.4 itself, so the request
  can't be verified until 044's release answers it.

- 044 bounded `NAMES_REMOVAL`, and 0.3.5 is the release and the SHA in review;
  14152 answers the finding there. The boxes below name 0.3.5.

- 0.3.5 was never checked by the marketplace: 14152's "Target commit" still named
  0.3.4, and only editing it reruns the checks. `main` had also moved past the tag.
  Each finding was one more slow reader, so the owner chose to cap them all: 045
  gives reading one budget, and 0.3.6 is the release 14152 targets. The boxes
  below then name 0.3.6.

- The maintainer's review of 0.3.6, on 2026-11-15, accepted the four earlier
  fixes and the budget, and found a fifth: the download and unpacking had no
  limit on the total, before the budget starts. The owner chose to bound them in
  046 and release 0.3.7, which 14152 then targets. The boxes below then name
  0.3.7.

- The maintainer's review of 0.3.7, on 2026-12-02, accepted the bounds and found
  a sixth: the download had a timeout on each read but no deadline on the whole,
  so a response that trickles holds the cache's lock without end. The owner chose
  deadlines on every request to GitHub in 047 and release 0.3.8, which 14152 then
  targets. The boxes below then name 0.3.8.

- CI on 0.3.8 failed on Arch, on a test fixture Qt 6.12.1 no longer imports.
  0.3.8 was already public, so the owner chose to release 0.3.9 with the fix,
  which 14152 then targets. The boxes below then name 0.3.9.

- The maintainer's review of 0.3.9, on 2026-12-03, accepted the deadlines and
  found a seventh, a Medium: "Ask agent" hands text from the release to an agent
  Omarchy starts with its approvals off, and nothing enforces read-only. The owner
  chose to start no agent, and have the panel copy the prompt instead, in 048, with
  the marketplace's `qt612-unqualified-color` in the same release. 0.3.10 is the
  release 14152 then targets, and the boxes below then name it.

- The marketplace verified 0.3.10 (`1f0fee8`) on 2026-12-04, and closed 14152.
  The next day the owner found that both channels missed `v4.6.0`, which was
  tagged and on stable with no GitHub Release yet
  ([issue 4](https://github.com/Frestina/omaupdateimpact/issues/4)). The owner
  chose to fix it in 049 and release 0.3.11, with a new update request, since
  14152 is closed. The boxes below then name 0.3.11, and the clean-machine install
  is done on it. `main` on GitHub stays on the verified commit between releases,
  as the hold note in `tickets/README.md` now says.

## Not in this ticket

- Any change to the command or the plugin. Something found here goes to the
  backlog or a new ticket, and waits for the version after.

## Done when

- [x] `--version` and `manifest.json` say 0.3.11, and the changelog dates 0.3.0
      through 0.3.11.
- [x] `preview.png` shows the new panel buttons, its first finding open and the
      rest closed, and no real data.
- [x] The scan of the committed tree has no `FINDING`-level result, and no
      `remote-git-execution-unpinned`, which 0.2.0's tree did produce.
- [x] The README's clone names `v0.3.11`.
- [x] `v0.3.0` to `v0.3.11` and their GitHub releases exist, `v0.3.11` on the commit
      pushed to `main`.
- [x] CI passed on that push.
- [x] The owner confirmed the update request, and the marketplace verified the new
      SHA.
- [x] `omarchy plugin add` on a clean machine installs `v0.3.11`'s `main`.
- [x] `tests/run` passes.
