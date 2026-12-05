---
id: "049"
title: Find releases by their tags
milestone: M4 Plugin
depends_on: ["048"]
---

# 049 Find releases by their tags

## Goal

Fix [issue 4](https://github.com/Frestina/omaupdateimpact/issues/4). Omarchy
tagged `v4.6.0` and shipped it on stable before it published the GitHub Release.
The command finds releases through GitHub's Releases, so on 2026-12-05 it said
"There is no update" with exit 0, on a machine on 4.5.0, on the stable channel.
That is a clear answer about an update it never looked at.

The rc channel is affected too, although the issue says it isn't. It takes the
newest entry in the release list, so it chose `v4.6.0-rc3` and missed `v4.6.0`.
The "Newer on the rc channel" hint and the drift watch read the same list.

## Spec

- [Choosing the release](../SPEC.md#choosing-the-release)
- [Downloads](../SPEC.md#downloads)
- [What must never happen](../SPEC.md#what-must-never-happen)
- [Rejected](../SPEC.md#rejected)

## Scope

- **Every lookup reads the git tags**, from `git/matching-refs/tags/v`, which
  returns them all in one answer: 79 tags and 30 KiB on 2026-12-05. The
  `tags?per_page=100` endpoint pages past 100 and sorts by name, so it isn't used.
  Check the endpoint's answer against GitHub's docs and a real request before
  relying on it having no pages.
  - Stable is the newest tag shaped `v1.2.3`. `stable_tag()` stops asking for
    `releases/latest`.
  - rc is the newest tag of either shape.
  - `newer_releases()`, which names a newer release when there is no update,
    reads the same list.
  - `tests/drift_watch.py` reads the newest tag, so the daily watch reads
    `v4.6.0`.
  - Tags not shaped like `TAG` are dropped, as now. Newest goes by
    `version_key`, never by name or by the API's order.
- The same deadline and 16 MiB cap hold for the new request as for every API
  request. A failure is what a failed release list is now in each place: exit 2
  when choosing the target, the "couldn't fetch" line and `newer: null` in the
  hint.
- **Installed newer than the target is no update.** On 2026-12-05, 0.3.10 on the
  laptop, by then on 4.6.0-1, said "Omarchy 4.6.0-1 -> v4.5.0" and compared the
  trees backwards: 147 deleted commands, exit 3. Every plugin user who had updated
  saw that. Tags fix this case, but the general one is the backlog's "Installed
  newer than the target": rc to stable, or a release out before its tag. The owner
  chose to fix it here. When there is no tag argument and the installed version is
  newer than the channel's target, it is no update, as when they're equal: exit 0,
  nothing downloaded, the hint for other channels as usual, and the line the spec
  gives. `--json` is the same `noUpdate` document. A tag argument is compared as
  now. A dev or unknown version still matches nothing, so the check runs. Take the
  backlog line out.
- **Notes for a tag with no release yet.** A 404 from `releases/tags/<tag>` keeps
  no notes file, and says so on one line of stderr: the release's notes aren't
  published yet, so no finding says why. A later run asks again. A release whose
  notes are empty still keeps an empty file, as now.
- **Docs:** the README says "list of releases" where it is now the list of tags
  (the no-update paragraph, and what it requests from GitHub). `docs/json.md`'s
  `newer: null` line says the same. Say in the README that a release counts as
  soon as Omarchy tags it. The README's no-update paragraph also covers an installed
  version newer than the target.
- **Tests:**
  - Stable takes a tag that has no release, newer than `releases/latest` would
    give. The same for rc, with an RC tag older than it.
  - Version order: `v4.10.0` after `v4.9.0`, a stable patch below the next
    version's RCs whatever the date, and tags of other shapes dropped.
  - The hint names a newer tag that has no release.
  - A 404 for notes keeps no file and prints the line, and the next run asks
    again. A release with null notes keeps an empty file.
  - Each test fails without its fix.
  - The fake GitHub in `tests/test_end_to_end.py`, `tests/golden.py` and
    `tests/test_omaupdateimpact.py` serves the tags endpoint, and the deadline and
    size tests move to it.
- **A real run on `v4.6.0`**, downloaded fresh, in a throwaway home. With 4.5.0
  installed and the stable channel, it picks `v4.6.0` without a tag argument.
  Note anything the drift watch or the report finds in 4.6.0's files in the
  backlog, not here.
- Found while working: the owner updated the laptop to 4.6.0 on 2026-12-05, so the
  real run goes to the desktop over SSH, which stays on 4.5.0 stable. Pipe a
  temporary copy of the script and use a temporary `XDG_CACHE_HOME`, so nothing is
  left there.
- **The plugin on 4.6.0.** The marketplace's publish page now checks plugins
  against "Omarchy 4.5 / 4.6+", and the plugin was only checked on the v4.0.6 and
  v4.5.0 shells. On the laptop, now on 4.6.0, run `omarchy plugin validate` on the
  committed tree, and `qmllint -I /usr/share/omarchy/shell` on its QML. Neither
  finds anything on 0.3.10: validate exits 0, and qmllint gives the same lines on
  the 4.5.0 and 4.6.0 shells. That command can't resolve the shell's own `qs.*`
  imports, so say so rather than calling it a pass. The widget running in the
  4.6.0 shell is 039's clean-machine install of 0.3.11, on this laptop. The update
  request says what was checked on 4.6.0, and how. A problem found here becomes its
  own ticket, not part of 049.
- Take "The stable target goes by GitHub's prerelease flag" out of the backlog:
  the tag decides now.
- **Release 0.3.11**, as 048 did: version, changelog, the README's clone, the tag
  and its GitHub release, with CI watched. The two ticket commits waiting on
  `main` since 0.3.10 go out in the same push. The tag is the commit at the top of
  `main` on GitHub.
- **The update request.** 14152 is closed and verified, so this is a new request
  for `io.github.frestina.omaupdateimpact`, made with the
  `omarchy-plugin-publish` skill, naming 0.3.11's full SHA. It says what changed
  in a few lines: releases come from tags, and notes for a tag with no release
  aren't kept empty. The owner confirms its text and attestations before it is
  sent. Then the hold note in `tickets/README.md` names it as in review.
- Close issue 4 with one comment naming 0.3.11, once it is out.

## Not in this ticket

- Reading the package repository or the local package database. See Rejected in
  the spec.
- `edge` and `dev`, which still need a tag.
- Anything the drift watch finds in 4.6.0's formats.

## Done when

- [x] On the stable channel, with no tag argument, the command picks the newest
      `v1.2.3` tag, also when it has no GitHub Release.
- [x] On the rc channel it picks the newest tag of either shape, the same way.
- [x] The no-update hint and the drift watch read the tags.
- [x] Tags go by version, and tags of other shapes are dropped.
- [x] A 404 for notes keeps no file, says so on one line, and the next run asks
      again.
- [x] With no tag argument, an installed version newer than the channel's target
      is no update: exit 0, nothing downloaded, the spec's line, and a `noUpdate`
      document. A tag argument older than what's installed is still compared.
- [x] Each new test fails without its fix.
- [x] A real run in a throwaway home picks `v4.6.0` on stable, and its report
      reads.
- [x] On 4.6.0, `omarchy plugin validate` passes on the committed plugin, and
      `qmllint -I` against its shell gives what it gave against 4.5.0's.
- [x] The README and `docs/json.md` say tags where they said releases.
- [x] The backlog no longer has the prerelease-flag line, or "Installed newer than
      the target".
- [x] `v0.3.11` and its GitHub release exist on the commit at the top of `main`
      on GitHub, and CI passed on it.
- [x] The owner confirmed the update request, and it names 0.3.11's full SHA.
- [x] Issue 4 is closed with a comment naming 0.3.11.
- [x] `tests/run` passes.
