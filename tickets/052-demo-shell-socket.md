---
id: "052"
title: The demo shell keeps its own socket
milestone: M4 Plugin
depends_on: ["051"]
---

# 052 The demo shell keeps its own socket

## Goal

`demo/run` and `demo/video` start a second Omarchy shell with the user's
`WAYLAND_DISPLAY`. Omarchy's shell names its IPC socket from its config path and
`WAYLAND_DISPLAY`, so the demo shell deletes the user's shell's socket file and
binds its own. When it stops, it leaves a dead one. The user's shell keeps
answering through `omarchy-shell`'s slower `qs ipc` fallback until it restarts.
This was found in 048. The 048 and 039 runs avoided it by hand, with an absolute
`WAYLAND_DISPLAY`.

## Spec

- [Tests](../SPEC.md#tests)

## Scope

- `session()` in `demo/run` gives the demo shell `WAYLAND_DISPLAY` as the
  absolute path of the user's Wayland socket, under `XDG_RUNTIME_DIR` when the
  value is a bare name. A value that is already absolute stays as it is.
- Before it starts the shell, it works out the socket name the shell will take,
  the way `omarchy-shell` does, from Omarchy's shell path and that
  `WAYLAND_DISPLAY`. Check the formula against the installed `omarchy-shell`, not
  memory. If that socket exists, it stops with one line saying so, as it does for
  a folder left by an earlier run.
- When the demo shell stops, its socket is removed if it is still there. The
  user's shell's socket is never touched.
- `demo/video` uses `session()`, so it gets the same fix. Check that it doesn't
  set `WAYLAND_DISPLAY` some other way.
- **Tests:** a unit test of the name, from a bare `wayland-1` and from an absolute
  path, matching `omarchy-shell`'s formula on a fixed input. The refusal when the
  socket exists. Each fails without its fix.
- **A real run:** `demo/run` once, with `WAYLAND_DISPLAY` as Claude Code's shell
  gives it, or set to the bare name if it gives none. Before and after, the
  user's shell's socket file exists with the same inode, and `omarchy-shell`
  answers through it. No `omaupdateimpact-demo*` folder or demo socket is left.
  Delete the images it writes, unless the preview is meant to change. It isn't
  here.
- Take the "`demo/run` takes the real shell's socket" line out of the backlog.

## Not in this ticket

- Changing what the demo shows.
- A release.

## Done when

- [x] The demo shell's `WAYLAND_DISPLAY` is absolute, and its socket name differs
      from the user's shell's.
- [x] `demo/run` refuses to start when that socket exists, and removes it when it
      stops.
- [x] A real run leaves the user's shell's socket as it was.
- [x] Each new test fails without its fix.
- [x] The backlog line is gone.
- [x] `tests/run` passes.
