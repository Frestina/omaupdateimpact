# qmllint 6.12.0 output

What `qmllint` 6.12.0 really printed for the fictional plugin in `plugin`, kept so
the tests read real output. The only edit is the folder, rewritten to
`/plugins/demo`.

`shell/Palette/qmldir` gives its singleton a version, `singleton Theme 1.0
Theme.qml`, as Omarchy's shell does. qmllint 6.12.1 doesn't import a module whose
entry has none. 6.12.0 prints the same output either way.

| File | Run | Exit |
| --- | --- | --- |
| `current.txt` | `Demo.qml`, with `shell` as `qs` | 0 |
| `release.txt` | `Demo.qml`, with `qs.Palette` gone from the shell | 0 |
| `syntax-error.txt` | `Broken.qml` | 255 |
| `unreadable-file.txt` | `Demo.qml` and `Gone.qml`, a broken link, with `qs.Palette` gone | 255 |
