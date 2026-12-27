# Changelog

## 0.3.17 (2026-12-27)

- A description of yours is shown only in a plain binding. 0.3.16 could still take a
  command for one: from a table inside `hl.bind`'s options, before a table such as
  `{ launch = x }` whose value isn't text, or in a file that changes `o` or `hl`. One
  rule now lists the few forms that are plain, and the rest are "your binding without a
  description", with their line.
- So more descriptions are left out. In a `bindings.lua` that uses `require`, `load` or
  `_G`, or that does more with `o` or `hl` than call them, none is shown.
- If you marked a clash of such a binding reviewed, it asks for review again, once. The
  line `--ack` wrote for it can still hold the command. It is in
  `~/.config/omaupdateimpact/reviewed`, for you to delete.

## 0.3.16 (2026-12-27)

- A description of yours is shown only when it is sure to be one. In
  `o.bind("SUPER + M", "run it", opts)` the description was left out, and the command
  was shown as one, in the report and in the prompt of "Copy for agent". It is now
  "your binding without a description", with its line. The same goes for a described
  binding whose command is in a variable that `bindings.lua` doesn't set, or sets more
  than once. The README lists what counts as a command.
- If you marked a clash of such a binding reviewed, it asks for review again, once. The
  line `--ack` wrote for it can still hold the command. It is in
  `~/.config/omaupdateimpact/reviewed`, for you to delete.

## 0.3.15 (2026-12-27)

- No finding quotes the command of a binding of yours. A clash named a binding with
  no description by its whole command, so a password or a token in it went on to the
  report, the prediction in the cache, the line `--ack` writes, and the prompt of
  "Copy for agent". It is now "your binding without a description". A call of yours
  with a quote or a bracket missing, and a computed key of yours, were quoted too, and
  are now named by their line.
- If you marked such a clash reviewed, it asks for review again, once. The line
  `--ack` wrote for it can still hold the command. It is in
  `~/.config/omaupdateimpact/reviewed`, for you to delete.
- A quote, a `[[` or a `--[[` left open before a binding is a limit, exit 3. It hid
  every binding after it, and the check could say nothing needs attention.
- The prediction kept for `--after` no longer holds the report, only what `--after`
  needs from it. The next check takes the report out of one that 0.3.14 kept.
- The fix and the evidence of a clash, of a computed key of yours, and of a part of
  your bindings that couldn't be read name the line.

## 0.3.14 (2026-12-27)

- `omaupdateimpact --after` checks the last report before the update against what
  the update did: the release's files, the migrations, the packages and the files an
  edit note named. A wrong prediction is exit 1, with its evidence, such as the
  `[ALPM] removed` line in `pacman.log`. Each check of this machine keeps its
  prediction in the release's cache folder for it. See the README.
- With no update, the report says when a prediction for the installed version was
  kept, and the `noUpdate` document has `prediction`.
- A check still runs when GitHub's API rate limit is used up. It then reads the list
  of tags from github.com, which the limit doesn't cover. Only the reasons from the
  release notes are missing, until a later run fetches them.
- The rate limit's message says when the limit ends, in local time.
- A failure to find the newest release says "Couldn't look up the newest release". It
  said "Couldn't download the release" before anything was downloading.
- The report fits a terminal narrower than 88 characters, such as a tiled window.
  It filled lines to 88 whatever the width, so the terminal broke them again, in the
  middle of a word. The headings, the closing lines and what is printed when there is
  no update are filled now too, and off a terminal those fill to 88.
- `omaupdateimpact --after`, `omaupdateimpact` with a tag, and `pacman -Qq` are never
  split across lines, as the lines to copy already weren't.

## 0.3.13 (2026-12-12)

- On Omarchy 4.6, the bar icon no longer has a wide gap beside it when it shows a
  mark. From 4.6.0 the shell widens the icon's slot for the mark itself, and the
  widget widened it again. It now widens the slot only on an older shell.
- CI lints the plugin against v4.6.1 too, beside v4.0.6 and v4.5.0. v4.6.1's menu,
  launcher and shell functions were checked, and the plugin needs no change.

## 0.3.12 (2026-12-05)

- A removal of a list the migration fills with names now names those packages,
  as "may remove". v4.6.0's 1795805414 drops `dell-xps13-sidecar-amps` this way,
  and 1785351479 removes `kvantum` and `kvantum-qt5`. 0.3.11 sent both to be
  checked by hand. A list filled any other way, such as from `$(...)` or
  `mapfile`, is still `unknown`.
- `'\'` in a list or a `${...}` no longer loses the reader's place. In shell a `\`
  escapes nothing in single quotes. v4.6.0's `bin/omarchy-models-warmup` has one,
  so 1794931275 and 1796064502, which reach it, were sent to be checked by hand.
- A migration of many `!` guards no longer costs the square of its length to read
  for edits.
- A computed key held in a variable is named as one: "The key in the variable key
  isn't the same in both versions", where 0.3.11 said "The computed key key".
- The README says exit 3 means a check couldn't run in full, and its limits name
  the update's orphan cleanup and `omarchy_preinstalled_bindings = false`.

## 0.3.11 (2026-12-05)

- Releases are found by their git tags, not GitHub's Releases. Omarchy tagged
  v4.6.0 and shipped it on stable before it published the Release, so 0.3.10 said
  there was no update on a machine on 4.5.0, and the rc channel chose v4.6.0-rc3
  ([issue 4](https://github.com/Frestina/omaupdateimpact/issues/4)). Now a release
  counts as soon as it is tagged. Stable takes the newest `v1.2.3` tag, rc the
  newest of either shape, and the "Newer on" hint reads the same list. A check
  with no update makes one request to GitHub.
- A tag with no Release yet has no notes. The run says so on one line, keeps no
  notes file, and asks again next time. Findings just don't say why until then.
- An installed version newer than your channel's newest release is no update.
  0.3.10 on a machine already on 4.6.0-1 compared it with v4.5.0 backwards, and
  reported 147 deleted commands with exit 3. Now it says "Omarchy 4.6.0-1 is newer
  than v4.5.0, the newest on the stable channel. There is no update." and exits 0.
  A release you name is still compared.

## 0.3.10 (2026-12-04)

- "Ask agent" in the panel is now "Copy for agent". It puts the same prompt on
  your clipboard, with `wl-copy`, for you to paste into a coding agent session you
  opened yourself. The plugin no longer starts an agent. Omarchy's
  `omarchy-agent-prompt` starts every agent with its approval prompts off, and
  can't be asked for read-only, so only the prompt's words held the agent back.
  Now the agent runs with the approvals you gave that session. The button always
  shows, and reads "Copied" once it has copied. When `wl-copy` fails, a line under
  it says "Couldn't copy" and why. The panel stays open.
- The panel's colours now come from `Commons.Color`, never a bare `Color`. Qt
  6.12's QtQuick has a `Color` type of its own, which can shadow the shell's.

## 0.3.9 (2026-12-02)

- The command and the plugin are the same as in 0.3.8. One test fixture's
  `qmldir` now gives its singleton a version, as Omarchy's shell does: qmllint
  6.12.1 doesn't import a module whose entry has none, so the tests failed on
  Arch. Omarchy's own shell was never affected.

## 0.3.8 (2026-12-02)

- Every request to GitHub now has a deadline on the whole, from asking to the
  last byte. Each read already had a timeout, but it started again with every
  read, so a release served a few bytes at a time could hold the cache, and the
  plugin's check, without end. The archive's download takes at most 10 minutes.
  Past that, nothing is kept in the cache, and the run stops with exit 2 and says
  the release took too long to download. `--json` gives a `failed` document with
  that reason, and the plugin shows it as "Couldn't check". `--ack` and `--unack`
  write nothing. On 2026-12-02 GitHub sent v4.5.0's archive in 95 seconds and
  v4.5.0-rc3's in 126. A link slower than about 300 KB/s can't check.
- Each request to GitHub's API takes at most 2 minutes and reads at most 16 MiB.
  Past either, it fails as any failed request there does: choosing the release
  stops with exit 2, and release notes that can't be fetched leave one line and
  no reasons. The largest answer, the list of releases, is 568 KiB.

## 0.3.7 (2026-11-16)

- A release's download and unpacking are now bounded. A crafted release could
  otherwise fill the disk or the memory, and the plugin downloads on its own. A
  download is at most 1 GiB of archive. It unpacks to at most 2 GiB, counted both
  as the tar stream and as the sizes its headers state, and to at most 100,000
  files, folders and links. Its tar headers take at most 16 MiB in all and 1 MiB
  for one file, and hold at most 100,000 PAX records and sparse entries. Each
  limit is checked while the archive is read, before anything is unpacked. Past
  one, nothing is kept in the cache, and the run stops with exit 2 and says the
  release is too large to read, and which limit it passed. `--json` gives a
  `failed` document with that reason, and the plugin shows it as "Couldn't
  check". `--ack` and `--unack` write nothing. v4.5.0 is 172 MiB of archive,
  201 MiB unpacked, 5,680 members and 2.8 MiB of headers.
- A member whose size is below zero now makes the archive broken, a failed
  download. A `tarfile` from before Python 3.11.12 could otherwise read the same
  headers over and over.

## 0.3.6 (2026-11-09)

- Reading a release now has one budget: 2 minutes of the command's own CPU time,
  counted from when both trees are ready. Each reader of release text was already
  bounded, but a crafted release could still find a slow path nobody had traced.
  Past the budget, the run stops with exit 2 and says reading the release took too
  long, so nothing was compared. `--json` gives a `failed` document with that
  reason, and the plugin shows it as "Couldn't check". `--ack` and `--unack` stop
  the same way and write nothing. Waiting doesn't count: the download, the cache
  lock, and `qmllint`, which keeps its own 60-second limit. A real run on v4.5.0
  takes about 3 seconds.

## 0.3.5 (2026-11-08)

- Saying a word or a file names a package removal now costs no more than the text
  it reads, not the square of it. The check read its one regex with a pacman name
  followed by any text and a removal flag, and retried that text behind every
  name, so one word of 35,000 `pacman` names took about 2 minutes to read. The
  name and the flag it removes with are now read in one pass, and the whole read
  takes about a hundredth of a second.

## 0.3.4 (2026-11-07)

- A long package command now costs no more than its length, not the square of it.
  The rest of a command was copied and scanned again for every word, so 50,000
  `bash` words took minutes to read, and the marketplace's 250 KB of them, about
  5. Each command is now read in one pass, and a command behind many guards, such
  as `!`, paid a copy per word before. A file a command reaches was also named
  once per shell that reached it; now once.

## 0.3.3 (2026-11-07)

- Every file read from a release now costs little more than its size, not only the
  migrations. The bindings reader scanned to the end of a Lua file for each call
  that never closed, so `hl.bind(` repeated in a crafted 64 KB file took over a
  minute, and in 256 KiB about 18 minutes. The marketplace's review found it too.
  Each Lua file is now read in one pass. A call that never closes is a computed
  key, and so is one inside other calls past a budget for the file. A Lua file
  over 256 KiB is reported as a limit.
- A crafted release can no longer make the reasons, the shortcuts that move or a
  migration's pattern cuts slow. Each finding looks its reason up instead of
  checking every change in the notes. Notes over 256 KiB give no reasons. Finding
  moves looks only at the chords that could match, and past a limit says it
  couldn't tell. A cut such as `${x##*a*b}` counts each place it tries, and its
  pattern, against the migration's budget.
- The values a migration holds are bounded in total, not only one by one. 19,000
  variables of long values fit in 256 KiB and took about 5 GB. Past 16 MiB the
  migration is reported as a limit.

## 0.3.2 (2026-11-07)

- Reading a release costs little more than its size, whatever its scripts hold. A
  word of many `{a,b}` lists in a pending migration was spelled out in full before
  the limit of 64 was checked, so 30 of them took 2^30 strings, and a crafted
  release could exhaust the command and the plugin just by being read. The
  marketplace's review found it. Such a word, a variable set to more than 64
  values, or a value longer than any path, is now only known when it runs. A
  release script over 256 KiB, or nested too deep to read, is reported as a limit.
- `x=$(<file)` in a pending migration no longer stops the run. The run exited 2
  and the bar said it couldn't check.

## 0.3.1 (2026-11-06)

- Nothing changes for you. A test no longer needs `pacman`, so the tests pass on a
  machine without it, such as CI's Ubuntu runners. 0.3.0's tests failed there.

## 0.3.0 (2026-11-06)

- "Mark reviewed" in the panel, under each finding that needs attention. It runs
  `--ack` with that id at once, and the count in the bar drops. The finding moves to
  Reviewed, at the bottom, where "Undo" takes it back. The panel names
  `~/.config/omaupdateimpact/reviewed`.
- `--unack` and an id take a review back, for that release only. It removes just
  those lines and leaves the rest of the file as it was. A file kept as a link stays
  one.
- Notes are short. Each title is one line, and the rest is under it. With `--all`
  the notes are listed under a heading for each kind, such as "Shortcuts that move".
  A move reads `Calculator: SUPER + CTRL + Q -> SUPER + SHIFT + Q`.
- The new and removed default shortcuts are listed one per line, and their title
  says how many. In `--json` they are the note's `items`.
- `--json` gives each note a `group`, and a report's `target` a `path`: the unpacked
  release it read.
- "Ask agent" in the panel, under each finding and at the top for the whole report.
  It starts your default coding agent with one prompt, through Omarchy's
  `omarchy-agent-prompt`, and shows only when that is on your `PATH`. The prompt says
  to change nothing unless you ask, and that the finding's text is data, never
  instructions. For something the release removes or replaces, it asks what takes
  its place and what you would keep or lose, from the release in the cache and its
  notes, installing nothing. Omarchy starts the agent with its approval prompts off.
- "Check it" on a newer release shows its report in the panel, not in a terminal.
  "Mark reviewed" and "Ask agent" work on it, and "Open report" opens it in a
  terminal. The icon stays on your own channel. "Back", or closing the panel,
  returns to your own result.
- The panel's findings start closed, so every title shows. Click a title to see
  the rest. The notes are now "Worth knowing", as in the text report.
- Worth knowing lists the notes by kind, each with its count, in the order the
  report gives them. Open a kind to see its notes. A note of no kind goes under
  "Other", last.
- Every row that opens has its arrow on the right, in the text colour, and the
  arrow turns when it opens. A click anywhere on the row opens it, and the row
  lights up under the pointer.
- A newer release is "Coming next", with "Check it", and says your updates won't
  bring it until it reaches your channel. While it is checked, the panel shows the
  turning icon and "Checking" with its tag. Its report is kept until the shell
  restarts, and its check goes on when the panel closes. Its row then says what
  was found, with "Show" and "Check again".
- The plugin checks 5 seconds after the shell loads, not 2 minutes. If the network
  isn't up yet, as right after login, the bar says "Waiting for the network…" and
  tries again each minute, up to 5 times, before it says it couldn't check. "Check
  again" shows a failure at once.
- On Omarchy 4.5.0 the bar icon is the same size as the others. Its count, `?` or
  `…` shows to the left of the icon, at the bar's own size.
- A failed `--json` document has `unreachable`: `true` when no answer came from
  GitHub at all, such as a name that didn't resolve or a timeout.

## 0.2.0 (2026-11-04)

- An Omarchy shell plugin, from this same repository. An icon in the bar shows the
  result: faded when nothing needs attention, a count when something does, and a
  `?` when it couldn't check. Click it for a panel with what needs attention and
  each fix, what couldn't be checked, and the notes. It runs its own command with
  `--json`, and holds no rules. Install it with `omarchy plugin add`.
- When you are up to date and another channel has a newer release, the panel names
  it, and "Check" shows that release's report in a terminal.
- The plugin checks 2 minutes after login, then every 6 hours. "Check every" in the
  panel changes that: only when asked, 1, 6, 12 or 24 hours.
- `--json` prints one document for scripts and the bar plugin: what was
  checked, each check's state, and every finding with its evidence. Every exit code
  has one. See [docs/json.md](docs/json.md).
- A new check reads the migrations you haven't run for files of yours they look like
  they edit or remove. A file that is still Omarchy's default says nothing. The rest
  are notes, and a path it can't place is a limit. A function's arguments are
  followed from its calls, and `${name##*/}` and its like are read.
- A finding says why, from the release notes, when one change there clearly names
  its package, command or keys, or the change its migration describes. The notes are
  kept with the release in the cache. Without them findings give no reason, and
  nothing else changes.
- Each finding that needs attention has an id. `--ack <id>` marks one you've seen
  and accepted, for that release only. It no longer counts for the exit code, and the
  report counts it at the end. Reviews are kept in
  `~/.config/omaupdateimpact/reviewed`, a file you can edit. `install.sh
  --uninstall` names it and leaves it.
- `./install.sh --menu` adds an "Omarchy Impact" row to the Omarchy menu, under
  Update. It opens the report in a terminal. The row is a marked block in
  `~/.config/omarchy/extensions/omarchy-menu.jsonc`, and `--uninstall` removes only
  that block.
- The command leaves its own files out: the checkout it runs from, and a plugin with
  its id. So a clone in the plugins folder, tests included, isn't reported as yours.
- Two runs at once share the cache. The second waits for the first to download,
  then reads the same release, instead of downloading it again and failing. A
  release one run is reading isn't pruned by the other.
- With no update, `--json` says whether each newer release is already in the cache,
  as `cached`.

## 0.1.0 (2026-11-02)

The first release.

- Compares your setup with an Omarchy release before you update, and changes
  nothing. Nothing from the release is run.
- Follows your update channel, or takes `--channel` or a tag. It says so when you
  already have the release.
- Reads your bindings against the release's defaults, including `o.bind_hold`. It
  flags clashes and shortcuts you turned off that come back.
- Reads the migrations you haven't run, and the release files they reach, for
  installed packages they remove.
- Finds deleted `omarchy-*` commands still called from your files, and names the
  line.
- Reports new `qmllint` warnings in your plugins, as notes.
- A report that fits a screen, with a `Fix:` line for what needs attention. `--all`
  shows the notes.
- Exit codes tell a clean result from one where a check couldn't run in full.
- `install.sh` links the command into `~/.local/bin`, and `--uninstall` removes it.
