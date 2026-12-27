# JSON output

`omaupdateimpact --json` prints one JSON document on stdout, and nothing else. It is
for scripts and for the bar plugin. Progress and errors still go to stderr, and the
exit codes are the same as for the report.

The document carries what the report works out, so a reader needs no rules of its
own. `--all` changes nothing: every finding is always there. `--help` and
`--version` print text, as usual.

`schemaVersion` is `1`. A breaking change bumps it. A new key is not a breaking
change, so ignore keys you don't know.

## Every document

| Key | Value |
| --- | --- |
| `schemaVersion` | The version of this schema, a number. |
| `result` | What the run came to. It says which other keys are there. |

| `result` | Exit | Meaning |
| --- | --- | --- |
| `clear` | 0 | Every check ran and nothing needs attention. |
| `noUpdate` | 0 | The release is already installed, or what's installed is newer than the channel's newest. Nothing was compared. |
| `attention` | 1 | Something needs attention, that you haven't reviewed. |
| `failed` | 2 | No verdict: bad usage, a failed download, an unusable tree, a release too large or too slow to download or read, or a crash. |
| `incomplete` | 3 | Nothing needs attention, but at least one check couldn't run in full. |

`attention` can come with checks that didn't run in full. Their states say so.

## A report

`clear`, `attention` and `incomplete` are reports.

| Key | Value |
| --- | --- |
| `installed` | The installed version, as `omarchy-version` prints it, or `unknown`. |
| `channel` | The update channel, or `unknown`. |
| `target` | The release compared with: `name`, `prerelease` and `path`. |
| `checks` | Each check, with its `state` and what it `checked`. |
| `findings` | Every finding, check by check. The report groups them by level. |

`target.name` is the tag. With `--target` and no tag, it is the folder's name.
`target.prerelease` is `true`, `false` or `null` when the name isn't a tag.
`target.path` is the unpacked release the command read, as an absolute path, so a
reader can open its files. Its notes are there too, as `.omaupdateimpact-notes.md`.

### Checks

`checks` has the same five keys every time: `bindings`, `packages`, `commands`,
`plugins` and `edits`.

| `state` | Meaning |
| --- | --- |
| `ran` | The check ran in full. |
| `ranInPart` | It still compared something, around what it couldn't read. |
| `didNotRun` | It compared nothing. |

`checked` holds counts of what was really looked at. A count is `null` when that
wasn't looked at, so it can never read as zero.

| Check | Count | What it counts |
| --- | --- | --- |
| `bindings` | `defaults` | The release's default bindings. |
| `bindings` | `yours` | Your bindings. `null` when your file can't be read. |
| `packages` | `pendingMigrations` | Migrations you haven't run, that could be read. |
| `commands` | `deletedCommands` | `omarchy-*` commands the release deletes. |
| `commands` | `yourFiles` | Your files read for them. `0` when nothing is deleted. |
| `plugins` | `linted` | Plugins linted. `0` when there are no plugins. |
| `edits` | `pendingMigrations` | Migrations you haven't run, read for the files they write. |

### Findings

Each finding has every field below, even an empty one.

| Field | Value |
| --- | --- |
| `id` | Seven hex digits. It stays the same while what the finding says does. |
| `check` | Which check found it. |
| `level` | `attention`, `note` or `unknown`. |
| `title` | What was found. A note's is one short line. |
| `evidence` | The files or lines behind it. Never empty. |
| `detail` | More about it, or `""`. |
| `fix` | What to do, or `""`. Every `attention` finding has one. |
| `partial` | On an `unknown`, `true` when the rest of its check still stood. |
| `reason` | The change in the release notes it comes from, or `null`. |
| `reviewed` | `true` when you marked it with `--ack` for this release, and `--unack` hasn't taken it back. Only `attention` can be. |

Two fields are there only on the findings they fit.

| Field | Value |
| --- | --- |
| `group` | On every note, a short heading for its kind, such as `Shortcuts that move`. Other levels have none. |
| `items` | On a finding that lists things, one string per thing, such as `SUPER + M: Minimize window to the dock`. Its title says how many. |

The report shows `title` and `detail` together, then the `reason`, then the `fix`.
With `--all` it lists the notes under their `group` headings, each title on a line
of its own and its detail under it. A finding's `items` are printed one per line
under its title.

The command names the groups, in the order they first come, so a reader needs no
rules to sort the notes:

| `group` | What its notes are |
| --- | --- |
| `Your bindings` | Your unbinds and bindings that now meet another default. |
| `Shortcuts that move` | A default that moves to another key, such as `Calculator: SUPER + CTRL + Q -> SUPER + SHIFT + Q`. |
| `Shortcuts that change` | A key whose default does something else, such as `SUPER + ALT + SPACE: "Apps menu" -> "Apps"`. |
| `New default shortcuts` | The new defaults, as `items`. |
| `Default shortcuts removed` | The defaults that go, as `items`. |
| `Computed keys` | Keys worked out when Lua runs, the same in both versions. |
| `Deleted commands in Omarchy's own files` | Omarchy's own files, unchanged, that call a deleted command. |
| `Plugins` | New `qmllint` warnings, and what `qmllint` can't prove. |
| `Files a migration may edit` | Your files that a pending migration looks like it writes. |

A new group isn't a breaking change. Put a note in a group you don't know under a
heading of your own.

A reviewed finding doesn't count for `result`, so `attention` means one that isn't
reviewed. The report counts reviewed findings at the end, and `--all` lists them.

A `reason` is there only when one change in the notes clearly names what the finding
is about. Otherwise it is `null`, and so it is when the notes couldn't be fetched.

| Field | Value |
| --- | --- |
| `text` | The change, as the notes list it, without who made it. |
| `reference` | Where it was made, such as `#14426` or `omacom/omarchy-iso#310`. |
| `evidence` | The line in the notes, such as `.omaupdateimpact-notes.md:328`. |

No finding quotes the command of a binding of yours, as it can hold a password. One
without a description is "your binding without a description", and so is one whose
description may be its command, as in `o.bind("SUPER + M", "run it", opts)`. One whose
key is computed or that can't be read isn't quoted at all. `evidence` and `fix` have
the line.

Evidence in your home starts with `~`, and a line is `path:line`. Other paths are
inside an Omarchy tree, such as `migrations/1700000001.sh`. The notes are kept in the
release's tree, as `.omaupdateimpact-notes.md`. A name that isn't
UTF-8 is escaped as `\udcXX`, as JSON allows.

This report is from small fictional trees:

```json
{
  "schemaVersion": 1,
  "result": "attention",
  "installed": "1.2.3-1",
  "channel": "stable",
  "target": {
    "name": "v1.3.0",
    "prerelease": false,
    "path": "/fictional/v1.3.0"
  },
  "checks": {
    "bindings": {
      "state": "ran",
      "checked": {
        "defaults": 3,
        "yours": 1
      }
    },
    "packages": {
      "state": "ranInPart",
      "checked": {
        "pendingMigrations": 2
      }
    },
    "commands": {
      "state": "ran",
      "checked": {
        "deletedCommands": 1,
        "yourFiles": 2
      }
    },
    "plugins": {
      "state": "ran",
      "checked": {
        "linted": 0
      }
    },
    "edits": {
      "state": "ran",
      "checked": {
        "pendingMigrations": 3
      }
    }
  },
  "findings": [
    {
      "id": "9d67629",
      "check": "bindings",
      "level": "attention",
      "title": "SUPER + M: your \"Music\" will clash with the new default \"Minimize window\".",
      "evidence": [
        "default/hypr/bindings.lua",
        "~/.config/hypr/bindings.lua:1"
      ],
      "detail": "Both will fire.",
      "fix": "Add hl.unbind(\"SUPER + M\") above your binding on line 1 of ~/.config/hypr/bindings.lua, or choose another key.",
      "partial": false,
      "reason": null,
      "reviewed": false
    },
    {
      "id": "61e5cbb",
      "check": "bindings",
      "level": "note",
      "group": "New default shortcuts",
      "title": "1 new default shortcut.",
      "evidence": [
        "default/hypr/bindings.lua"
      ],
      "detail": "",
      "items": [
        "SUPER + N: Notifications"
      ],
      "fix": "",
      "partial": false,
      "reason": null,
      "reviewed": false
    },
    {
      "id": "1354b03",
      "check": "packages",
      "level": "attention",
      "title": "The update will remove fictional-editor, which is installed here.",
      "evidence": [
        "migrations/1700000001.sh"
      ],
      "detail": "",
      "fix": "After the update, run omarchy pkg add fictional-editor (aur-add for an AUR package).",
      "partial": false,
      "reason": {
        "text": "Replace Fictional Editor with Fictional Writer",
        "reference": "#101",
        "evidence": ".omaupdateimpact-notes.md:3"
      },
      "reviewed": false
    },
    {
      "id": "e1c345b",
      "check": "packages",
      "level": "unknown",
      "title": "Couldn't read what migrations/1700000002.sh removes, so check it by hand.",
      "evidence": [
        "migrations/1700000002.sh"
      ],
      "detail": "",
      "fix": "",
      "partial": true,
      "reason": null,
      "reviewed": false
    },
    {
      "id": "b2c1f5a",
      "check": "commands",
      "level": "attention",
      "title": "~/.local/bin/sync-all calls omarchy-sync-notes, which the release deletes.",
      "evidence": [
        "~/.local/bin/sync-all:2"
      ],
      "detail": "",
      "fix": "Change or remove line 2. This tool can't tell what replaces the command.",
      "partial": false,
      "reason": null,
      "reviewed": false
    },
    {
      "id": "16c9791",
      "check": "edits",
      "level": "note",
      "group": "Files a migration may edit",
      "title": "migrations/1700000003.sh may edit ~/.config/fictional-app/theme.conf",
      "evidence": [
        "migrations/1700000003.sh:1",
        "~/.config/fictional-app/theme.conf"
      ],
      "detail": "It looks like it edits the file on line 1. Omarchy has no default for it. It is read, not run, so the result isn't known. omaforecast can show it by running the migration in a sandbox.",
      "fix": "",
      "partial": false,
      "reason": null,
      "reviewed": false
    }
  ]
}
```

## No update

`noUpdate` has `installed`, `channel` and `target`, as a report does, and no checks
or findings. When what's installed is newer than the channel's newest release,
`target` is that release, older than `installed`.

| Key | Value |
| --- | --- |
| `newer` | Newer releases on other channels, each with its `tag`, `channel` and `cached`. `[]` when there are none. |
| `newerProblem` | Why `newer` is `null`, or `null`. |
| `prediction` | When the prediction kept for the installed version was made, so `--after` can check it, or `null` with none. |

`newer` is `null` when the list of tags couldn't be fetched. That still exits 0,
as there is no update.

`cached` is `true` when the release is already in the cache, so checking it would
download nothing. A cache that can't be read counts as `false`.

```json
{
  "schemaVersion": 1,
  "result": "noUpdate",
  "installed": "1.3.0-1",
  "channel": "stable",
  "target": {
    "name": "v1.3.0",
    "prerelease": false
  },
  "newer": [
    {
      "tag": "v1.4.0-rc1",
      "channel": "rc",
      "cached": false
    }
  ],
  "newerProblem": null,
  "prediction": "2026-01-10T12:00:00+01:00"
}
```

## A failure

`failed` has `reason`, the line printed on stderr, and `unreachable`.

| Key | Value |
| --- | --- |
| `reason` | Why it failed. Bad usage starts with `Bad usage:`. |
| `unreachable` | `true` when no answer came from GitHub at all: a name that didn't resolve, a connection refused or cut, or a timeout. `false` for any other failure, an answer from GitHub such as a rate limit or a rejected token included. |

A run with `unreachable` may work once the network is up, as just after login.

```json
{
  "schemaVersion": 1,
  "result": "failed",
  "reason": "Can't pick a release: the channel is edge, and only stable and rc have tagged releases. Pass a tag, such as omaupdateimpact v4.5.0.",
  "unreachable": false
}
```

## After the update

`omaupdateimpact --after --json` checks the prediction the last check before the
update kept, against what the update did. Its document has `"mode": "after"`. Its
`result` is `clear`, `attention`, `incomplete` or `failed`, with the same exit codes.
`attention` means the report missed something or got it wrong, which looks like a
bug in this tool. A failure is the document above, with `mode` too.

| Key | Value |
| --- | --- |
| `mode` | `after`. A check's documents have no `mode`. |
| `installed` | The installed version, as `omarchy-version` prints it. |
| `target` | The release the prediction was about: `name`, `prerelease` and `path`, its folder in the cache. |
| `prediction` | The prediction: when it was `made`, what was `installed` then, and the `tool` version that made it. |
| `checks` | Each check, with its `state` and what it `checked`, as a report's are. |
| `findings` | Every finding, with the same fields as a report's. |

`checks` has the same four keys every time:

| Check | Count | What it counts |
| --- | --- | --- |
| `release` | `files` | Files of the installed `default/hypr` and `migrations` compared with the release. |
| `migrations` | `pendingMigrations` | Migrations that were pending when the prediction was made. |
| `packages` | `packages` | Packages installed when the prediction was made. `null` when `pacman -Qq` failed then or now. |
| `packages` | `removed` | Those that are gone now. `null` as `packages` is. |
| `edits` | `files` | Files of yours the edit notes named, compared. |

Its notes have these groups:

| `group` | What its notes are |
| --- | --- |
| `Migrations that ran` | How many of the pending migrations ran. Its evidence names each. |
| `Migrations still pending` | A migration that hasn't run. It can wait for something, as one that exits 75 does. |
| `Removals that held` | A "will remove" that went, and a "may remove" either way. |
| `Removals still waiting` | A "will remove" still installed while the migration that removes it hasn't run. |
| `Removed as dependencies` | Packages installed as dependencies that went, as `items`. The report can't predict those. |
| `Removed where it couldn't read` | A package installed by choice that went, after a migration whose removals the report couldn't read ran. |
| `Files that changed` | A file of yours an edit note named, now different. |
| `Files that didn't change` | One that is the same. |
| `Files that went` | A file or folder that was removed. |
| `Folders still there` | A folder an edit note named that is still there. A folder can't be hashed. |

A removal's evidence is its `[ALPM] removed` line in `/var/log/pacman.log`, as
`/var/log/pacman.log:4156`, or `pacman -Qq` when the log has no line for it.

```json
{
  "schemaVersion": 1,
  "mode": "after",
  "result": "attention",
  "installed": "1.3.0-1",
  "target": {
    "name": "v1.3.0",
    "prerelease": false,
    "path": "/fictional/cache/omaupdateimpact/v1.3.0"
  },
  "prediction": {
    "made": "2026-01-10T12:00:00+01:00",
    "installed": "1.2.3-1",
    "tool": "0.1.0"
  },
  "checks": {
    "release": {
      "state": "ran",
      "checked": {
        "files": 5
      }
    },
    "migrations": {
      "state": "ran",
      "checked": {
        "pendingMigrations": 3
      }
    },
    "packages": {
      "state": "ran",
      "checked": {
        "packages": 3,
        "removed": 1
      }
    },
    "edits": {
      "state": "ran",
      "checked": {
        "files": 1
      }
    }
  },
  "findings": [
    {
      "id": "f03965c",
      "check": "migrations",
      "level": "note",
      "group": "Migrations that ran",
      "title": "3 pending migrations ran.",
      "evidence": [
        "~/.local/state/omarchy/migrations/1700000001.sh",
        "~/.local/state/omarchy/migrations/1700000002.sh",
        "~/.local/state/omarchy/migrations/1700000003.sh"
      ],
      "detail": "",
      "fix": "",
      "partial": false,
      "reason": null,
      "reviewed": false
    },
    {
      "id": "7a2a1aa",
      "check": "packages",
      "level": "attention",
      "title": "The report said the update would remove fictional-editor, and it is still installed.",
      "evidence": [
        "pacman -Qq",
        "migrations/1700000001.sh",
        "~/.local/state/omarchy/migrations/1700000001.sh"
      ],
      "detail": "",
      "fix": "Nothing changed here. migrations/1700000001.sh ran and left it. This looks like a bug in omaupdateimpact. Report it with the evidence.",
      "partial": false,
      "reason": null,
      "reviewed": false
    },
    {
      "id": "bfd0e58",
      "check": "packages",
      "level": "note",
      "group": "Removed as dependencies",
      "title": "1 package installed as a dependency went.",
      "evidence": [
        "/fictional/pacman.log:3"
      ],
      "detail": "The update's orphan cleanup removes packages nothing needs any more. The report can't predict those.",
      "items": [
        "fictional-lib"
      ],
      "fix": "",
      "partial": false,
      "reason": null,
      "reviewed": false
    },
    {
      "id": "91de839",
      "check": "edits",
      "level": "note",
      "group": "Files that changed",
      "title": "~/.config/fictional-app/theme.conf changed.",
      "evidence": [
        "~/.config/fictional-app/theme.conf"
      ],
      "detail": "migrations/1700000003.sh looked like it would edit it.",
      "fix": "",
      "partial": false,
      "reason": null,
      "reviewed": false
    }
  ]
}
```
