---
id: "048"
title: "Ask agent" becomes "Copy for agent"
milestone: M4 Plugin
depends_on: ["047"]
---

# 048 "Ask agent" becomes "Copy for agent"

## Goal

Answer the maintainer's seventh finding on
[14152](https://github.com/omacom/omarchy-plugin-marketplace/issues/14152), on
0.3.9 (`bf96326`), a Medium:

> Ask agent passes release-derived text and files to an action-capable agent
> without enforcing read-only analysis. Constrain the analysis to read-only access
> or preserve explicit approval for side effects.

It cites `plugin/Widget.qml:137–145` and `plugin/State.js:652–721`. Through
`omarchy-agent-prompt`, Omarchy starts every agent with its approvals off, and a
caller can't ask for read-only, so the prompt's words were all that held it back.
The owner chose to start no agent: the panel copies the prompt, and the user pastes
it into a session they open, with the approvals they gave it.

The marketplace's `qt612-unqualified-color` goes out in the same release, as any
fix moves `main` past the commit in review.

## Spec

- [What must never happen](../SPEC.md#what-must-never-happen)
- [The panel](../SPEC.md#the-panel)
- [What it runs and touches](../SPEC.md#what-it-runs-and-touches)
- [Tests](../SPEC.md#tests)
- [Rejected](../SPEC.md#rejected)

## Scope

- **"Copy for agent"** replaces "Ask agent", in every place it shows: under each
  finding in every section, and in the header for the whole report, on the user's
  own report and on a chosen one.
- A click runs `wl-copy -- <prompt>` as the widget's own process, the prompt one
  argument, with no shell. The panel stays open. Exit 0: the button reads
  "Copied" until the panel closes or shows another report. Can't start, or a
  non-zero exit: a line under the button says "Couldn't copy" and the last line of
  stderr, or that `wl-copy` isn't installed.
- The button always shows. The service's `command -v omarchy-agent-prompt` lookup
  and `agentReady` go. Nothing in the plugin names `omarchy-agent-prompt` or
  `omarchy-agent` any more, and nothing calls `Util.execArgv` for it.
- The prompt keeps its text and order, markers included. Comments that say
  `omarchy-agent` turns approvals off, as the reason for its first line, now say
  the prompt goes to whatever session the user pastes it into.
- **The colour line.** Find the line the marketplace's checker
  (plugins.omarchy.org) reports as `qt612-unqualified-color` on 0.3.9, and fix
  it. The guess so far is `Behavior on color` in `plugin/Widget.qml`, not
  confirmed. If the checker doesn't name a line, or the fix isn't clear, say so in
  the handoff rather than guess. Take its line out of the backlog.
- Update the README's panel section and its "Nothing about you leaves the
  machine" line, `demo/run`'s comment, and the comments in `Widget.qml`,
  `Service.qml` and `State.js`.
- **Tests:**
  - A stub `wl-copy` on `PATH` records its argv: one call, `--` then the prompt
    as one argument, for one finding and for the whole report, on the user's own
    report and a chosen one.
  - A stub that exits non-zero with a line on stderr, and no `wl-copy` at all,
    each give "Couldn't copy" with the reason.
  - The panel stays open after a click.
  - No file in `plugin/` names `omarchy-agent`.
  - The tests on the prompt's text stay as they are.
  - The colour fix: a test that fails without it, if one can be written without
    the marketplace's checker. Otherwise say why not.
- A new `preview.png` from `demo/run`, as the button's label changed. The rest as
  039 sets it.
- Release 0.3.10 as 047 did: version, changelog, README's clone, tag, GitHub
  release, CI watched. The tag is the commit at the top of `main` on GitHub, and
  stays there. Commits after the tag stay local until 14152 is verified. The hold
  note and 039's boxes name 0.3.10.
- The update request: edit 14152's "Target commit" to 0.3.10's full SHA, which
  reruns the marketplace's checks, and reply once. The reply names the finding,
  says the plugin no longer starts an agent and why, what the button runs, and
  that the colour line is fixed. It asks whether anything else blocks approval.
  The owner confirms the edit and the reply before either is sent.

## Not in this ticket

- Starting agents with read-only flags of our own. See
  [Rejected](../SPEC.md#rejected).
- A cap on the prompt's length. It stays in the backlog under "A very long
  prompt".
- Any other change to the command or the plugin.

## Done when

- [x] "Copy for agent" shows under each finding and in the header, on the user's
      own report and on a chosen one, and copies the prompt with `wl-copy -- <prompt>`.
- [x] "Copied" shows on success, and "Couldn't copy" with the reason when
      `wl-copy` fails or is missing. The panel stays open.
- [x] Nothing in `plugin/` names `omarchy-agent-prompt` or `omarchy-agent`, and
      the service looks nothing up for it.
- [x] The prompt's text is unchanged, and its tests pass as they were.
- [x] The line behind `qt612-unqualified-color` is fixed, or the handoff says why
      it couldn't be found.
- [x] The README, the comments and `demo/run` say "Copy for agent", and nothing in
      the repository tells users the plugin starts their agent.
- [x] `preview.png` shows "Copy for agent".
- [x] A copy in a real shell puts the prompt on the clipboard, checked with
      `wl-paste` against the prompt the tests build.
- [x] `v0.3.10` and its GitHub release exist on the commit at the top of `main`
      on GitHub, and CI passed on it.
- [x] The owner confirmed the edit and the reply, 14152 targets 0.3.10's SHA, and
      the marketplace's checks ran on it.
- [x] `tests/run` passes.
