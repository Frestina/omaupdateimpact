---
id: "058"
title: Find the newest release when the rate limit is used up
milestone: M3 Better answers
depends_on: ["057"]
---

# 058 Find the newest release when the rate limit is used up

## Goal

Keep checking when GitHub's API turns the request down, and say what really failed
when it can't.

On 2026-12-25 at 00:12 the panel said "Couldn't check. Couldn't download the
release: GitHub's rate limit is used up." Without a token, GitHub allows 60 API
requests an hour for one internet address, shared by everything behind it. A check
makes one or two, so something else had used them, and it wasn't found. The laptop
was on 4.6.1-1 on stable, and `v4.6.3` was tagged.

Two things were wrong:

- The only step that needs the API to choose a release is the list of tags, and
  github.com gives that list without the API. The archive doesn't use the API, and
  a run without the notes only loses its reasons.
- The message says a download failed. Nothing had started downloading: the lookup of
  the newest release failed. It also doesn't say when to try again, though GitHub does.

## Spec

- [What must never happen](../SPEC.md#what-must-never-happen)
- [Choosing the release](../SPEC.md#choosing-the-release)
- [Downloads](../SPEC.md#downloads)
- [JSON](../SPEC.md#json): `unreachable` on a failed document

## Scope

- **A second way to the tags.** When the API turns the list of tags down because of
  the rate limit, `release_tags()` reads it from
  `https://github.com/omacom/omarchy.git/info/refs?service=git-upload-pack`, the list
  git itself asks for first. Every use of `release_tags()` gets it: choosing the
  release, the hint about other channels, and the drift watch.
  - Only after the rate limit. The API's answer was 30 KiB for 79 tags on
    2026-12-05, and this one was 1.3 MB on 2026-12-25, as it also lists every branch
    and pull request. Any other failure is a failure, as now.
  - A plain GET through `github()`, not `git ls-remote`. Git's current protocol
    lists refs with a POST, and the tool only makes GET requests.
  - No `GITHUB_TOKEN` on it: the token goes to `api.github.com` only.
  - The deadline and the 16 MiB cap for an API answer hold for it too.
- **A list cut short is a failure.** The answer is a run of lines, each starting with
  its length in four hex digits, and `0000` ends it. The tags come last, so an answer
  that is cut loses the newest ones, and the check could say there is no update when
  there is one. Read it by those lengths, and refuse it if a length is malformed, a
  line is short, or the last `0000` is missing. The `^{}` lines are what a tag points
  at, not tags. Names are held to `TAG` and sorted by version, as now.
- **When both fail,** the reason is the rate limit, as that is what the user can act
  on. `unreachable` is `false`, as GitHub did answer. `--debug` shows both errors.
- **The message names the step.** A failure to list the tags says "Couldn't look up
  the newest release: …". "Couldn't download the release: …" stays for the archive
  and the cache.
- **The message says when.** The rate limit's message gives the time it resets, in
  local time, from `x-ratelimit-reset`, or from `Retry-After` in seconds: "GitHub's
  rate limit is used up until 00:37. Try again then, or set GITHUB_TOKEN." It is
  rounded up to a whole minute: this one ended at 00:36:25, so a try at 00:36 would have
  failed. With a
  token set it leaves out the last part. If neither header can be read, it says
  "Try again later", as now. The line about missing notes gets the same words.
- **Docs.** The README's rate limit line and its list of what is requested from
  GitHub, `docs/json.md` and its golden files where the reason changes, and the
  changelog under Unreleased.
- **Tests,** with the fake GitHub serving the new address:
  - The API is rate limited and the second list works: the run picks the newest tag
    for stable and for rc, and the report is the usual one, without reasons.
  - The API works: the second address isn't asked. The same for a 500, a rejected
    token and no network, which fail as now.
  - A list cut in the middle of a line, cut between two lines before the tags, and
    one with a malformed length: each is a failure, never "no update".
  - Both fail: exit 2, the rate limit's reason, `unreachable: false`.
  - The token isn't sent to the second address.
  - The reset time from each header, and a header that can't be read.
  - Each step's failure has its own words.
- **A real run** that reads the real list from github.com, with the API's rate limit
  faked. Don't use up the real limit to test this: other programs share it.

## Not in this ticket

- The notes without the API. They come only from there, and a later run asks again.
- Trying again by itself when the limit resets. The next scheduled check does.
- Asking for a token in the panel, or reading one from `gh`.
- What used up the limit on 2026-12-25.
- A release. These commits wait on `main` for the next one.

## Done when

- [x] With the API rate limited, a check picks the newest release for its channel and
      gives its report.
- [x] The second list is asked for only after the rate limit, with a GET and without
      the token.
- [x] A list that is cut or malformed is a failure, and never reads as no update.
- [x] With both refused, it exits 2 with the rate limit as the reason.
- [x] A failed lookup no longer says a download failed.
- [x] The rate limit's message says when it resets, in local time.
- [x] Each new test fails without its fix.
- [x] A real run reads github.com's own list and picks the newest tag.
- [x] The spec, the README, `docs/json.md` and the changelog say what changed.
- [x] `tests/run` passes.

## The real run

On 2026-12-25, on the laptop with 4.6.1-1 on stable, with the API answered by a faked
403 and a throwaway cache. It read github.com's own list, picked v4.6.3, downloaded it
and gave its report, exit 0. The token went only to the API. Stderr had one line, that
the notes couldn't be fetched, with the time to try again.
