---
id: "047"
title: Every request to GitHub has a deadline
milestone: M4 Plugin
depends_on: ["046"]
---

# 047 Every request to GitHub has a deadline

## Goal

Answer the maintainer's sixth finding on
[14152](https://github.com/omacom/omarchy-plugin-marketplace/issues/14152), on
0.3.7 (`18e3080`): the download has a socket timeout and a byte cap, but no
deadline on the whole. The 120-second timeout starts again with every read, so
a response that sends a few bytes each time never trips it. All that time the
run holds the cache's lock, and the plugin starts no new check
(`plugin/Service.qml:143–156`). The bar stays on its last state, and other runs
wait for the lock, then fail after 15 minutes.

The API requests have the same hole, and no cap on what they read either:
`api()` hands the response to `json.load` whole. As in 045 and 046, close the
whole class, so the next review doesn't find the API half.

## Spec

- [Downloads](../SPEC.md#downloads)
- [Exit codes](../SPEC.md#exit-codes)
- [What must never happen](../SPEC.md#what-must-never-happen)

## Scope

- **The archive:** the whole download, from the request to the last byte, takes
  at most 10 minutes. At GitHub's usual speed, v4.5.0's 172 MiB takes seconds.
- Found while working: GitHub is not always that fast. On 2026-12-02 it sent
  v4.5.0's archive in 95 s and v4.5.0-rc3's in 126 s, at 1.4 MB/s for the
  slower, and v4.5.0's in 3 s once. 10 minutes needs about 300 KB/s, so a link
  under about 2.4 Mbit/s can't check. The owner chose to keep 10 minutes, under
  the cache's 15-minute wait. The spec gives the measured times instead.
- **Each API request** (the release list, the latest release, a release's notes)
  takes at most 2 minutes from the request to the last byte. Each reads at most
  16 MiB. The largest today, `releases?per_page=100`, is 568 KiB, measured on
  2026-12-02. Put that number in the spec.
- The deadline holds even when a read is blocked. A read that is waiting for
  more bytes stops at the deadline, not up to the socket's timeout past it. The
  per-read timeouts stay as they are: they catch a GitHub that has gone silent
  sooner.
- **The archive's deadline is shorter than the cache's 15-minute wait.** Another
  run waiting for the lock then sees it freed before it gives up, unless
  unpacking takes more than 5 minutes. Say this in the spec.
- **Past the archive's deadline**, it is a failed download, as the size limits
  are: exit 2, and one line saying the release took too long to download, such
  as "The release took too long to download: it passed 10 minutes, so nothing
  was unpacked." Nothing is unpacked, no folder for the tag is left, the scratch
  folder goes, and nothing is pruned. `--json` gives a `failed` document with
  that reason and `unreachable: false`, since GitHub did answer. `--ack` and
  `--unack` write nothing.
- **Past an API request's deadline or size**, it is what a failed API request
  already is in that place:
  - choosing the release fails with exit 2
  - the notes leave one line on stderr and no file, so the next run asks again
  The line says which limit it passed.
- The plugin needs no change: a `failed` document already shows as "Couldn't
  check" with its reason. Check that it does, with a document from a run past
  the archive's deadline.
- **Tests:**
  - A local server on 127.0.0.1 that trickles bytes, so the blocked read is
    real, not mocked. Lower the deadlines in the test, so it takes seconds.
  - One test each for the archive's deadline, an API request's deadline and an
    API request's size, each checked at the limit and past it.
  - Each test past a limit fails with that limit's check taken out.
  - `--json`, `--ack` and `--unack` past the archive's deadline.
  - The plugin test with that document.
- Release 0.3.8 as 046 did: version, changelog, README's clone, tag, GitHub
  release, CI watched. The tag is the commit at the top of `main` on GitHub, and
  stays there. Commits after the tag stay local until 14152 is verified. The
  hold note and 039's boxes name 0.3.8.
- Found while releasing: CI on `v0.3.8` failed on Arch, which had just moved to
  Qt 6.12.1. That qmllint doesn't import a module whose `qmldir` entry has no
  version, and the test fixture's `singleton Theme Theme.qml` had none. Omarchy's
  shell gives every entry a version, and imports fine under 6.12.1. With the
  version added, 6.12.0 prints the same as the kept output, and the suite passes
  on both. `v0.3.8` was already public, so the owner chose to release 0.3.9 with
  the fix and leave 0.3.8 as it is. 14152 then targets 0.3.9, and the boxes below
  name it.
- The update request: edit 14152's "Target commit" to 0.3.8's full SHA, which
  reruns the marketplace's checks, and reply once. The reply names the finding,
  the two deadlines, the API size cap, what happens past each, and the tests that
  show them. It asks whether anything else blocks approval. Numbers are no more
  than the tests and measurements show. The owner confirms the edit and the reply
  before either is sent.
- Take the waiting half of "A check that never ends" out of the backlog, and
  leave what is still open there.

## Not in this ticket

- A deadline in the plugin on the whole run. The command's deadlines cap the
  download, and the lock's wait is already capped at 15 minutes. It stays in the
  backlog under "A check that never ends".
- Looking up GitHub's address. The system's resolver times out on its own.
- Remembering a release that took too long, so the next check doesn't download
  it again. In the backlog with the one that was too large.

## Done when

- [x] A download that trickles past the archive's deadline stops at it, while a
      read is blocked, with exit 2 and a `failed` document that names the limit.
- [x] No folder for the tag is left after it, the scratch folder is gone, and
      nothing is pruned.
- [x] `--ack` and `--unack` past the deadline write nothing.
- [x] An API request past its deadline or its size stops at it. Choosing the
      release then fails with exit 2, and the notes leave one line and no file.
- [x] Each test past a limit fails without the fix, and the ones at a limit pass.
- [x] The plugin shows such a document as "Couldn't check" with the reason.
- [x] The spec gives both deadlines, the API cap with the size it was measured
      against, and why the archive's deadline is under the cache's wait.
- [x] Real runs on v4.5.0 and v4.5.0-rc3, downloaded fresh, give the same
      report as 0.3.7.
- [x] `v0.3.9` and its GitHub release exist on the commit at the top of `main`
      on GitHub, and CI passed on it.
- [ ] The owner confirmed the edit and the reply, 14152 targets 0.3.9's SHA, and
      the marketplace's checks ran on it.
- [x] `tests/run` passes.
