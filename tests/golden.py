"""The example documents in docs/json.md, and the golden files they match.

Run it from the repo with python3 -m tests.golden to write the golden files again,
then copy them into docs/json.md. The command runs on small fictional trees, with
stubs for this machine and for GitHub, so each example is what it prints.

The plugin's tests read every golden file, so there is one for each result. Only
the three in DOCUMENTED are shown in docs/json.md. Those of --after are in
tests/fixtures/json/after, as the plugin doesn't run it. AFTER_DOCUMENTED is shown.

For --after, a check of this machine keeps a prediction of v1.3.0 from 1.2.3-1, and
then the update is played: the release becomes the installed tree, its migrations
are in the state folder, and pacman lists what is left.

The trees are in a temporary folder, which a report's target.path names. It is
written as PLACE, so the files stay the same from run to run and name no one.
"""

import contextlib
import datetime
import io
import json
import os
import shutil
import socket
import tempfile
import urllib.error
from pathlib import Path
from unittest import mock

from tests.test_omaupdateimpact import impact, tag_refs

ROOT = Path(__file__).parent.parent
GOLDEN = ROOT / "tests/fixtures/json"
DOC = ROOT / "docs/json.md"

INSTALLED = {
    "bin/omarchy-launch-browser": "#!/bin/bash\n",
    "bin/omarchy-sync-notes": "#!/bin/bash\n",
    "default/hypr/bindings.lua": 'o.bind("SUPER + B", "Browser", "omarchy-launch-browser")\n',
    "migrations/1700000000.sh": "true\n",
    "shell/Bar.qml": "Item {}\n",
}
RELEASE = {
    "bin/omarchy-launch-browser": "#!/bin/bash\n",
    "default/hypr/bindings.lua": (
        'o.bind("SUPER + B", "Browser", "omarchy-launch-browser")\n'
        'o.bind("SUPER + M", "Minimize window", "omarchy-window-minimize")\n'
        'o.bind("SUPER + N", "Notifications", "omarchy-notifications")\n'
    ),
    "migrations/1700000000.sh": "true\n",
    "migrations/1700000001.sh": 'echo "Replace Fictional Editor with Fictional Writer"\nomarchy-pkg-drop fictional-editor\n',
    "migrations/1700000002.sh": 'omarchy-pkg-drop "${targets[@]}"\n',
    "migrations/1700000003.sh": "sed -i 's/dark/light/' ~/.config/fictional-app/theme.conf\n",
    "shell/Bar.qml": "Item {}\n",
    impact.NOTES: "## Deprecations\n\n- Replace Fictional Editor with Fictional Writer by @fictional-dev in #101\n",
}
# What the release adds that can't be read: nothing needs attention, and it is incomplete.
UNREADABLE = {**INSTALLED, "migrations/1700000002.sh": RELEASE["migrations/1700000002.sh"]}
HOME = {
    ".config/hypr/bindings.lua": 'o.bind("SUPER + M", "Music", "fictional-player")\n',
    ".config/fictional-app/theme.conf": "style = dark\n",
    ".local/bin/sync-all": "#!/bin/sh\nomarchy-sync-notes\n",
    ".local/state/omarchy/migrations/1700000000.sh": "",
}
DOCUMENTED = ("report", "no-update", "failed")
AFTER_DOCUMENTED = "after/attention"
PLACE = "/fictional"
TAGS = ["v1.2.3", "v1.3.0", "v1.4.0-rc1"]
# When the prediction is made, and the tool that made it, so the files stay the same from release to release.
MADE = datetime.datetime(2026, 1, 10, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))
TOOL = "0.1.0"
BEFORE = ("fictional-editor", "fictional-lib", "fictional-player")
DEPENDENCIES = ("fictional-lib",)
# The update ran every pending migration and edited the theme.
UPDATED = {
    **HOME,
    ".config/fictional-app/theme.conf": "style = light\n",
    **{f".local/state/omarchy/migrations/{n}.sh": "" for n in (1700000001, 1700000002, 1700000003)},
}
PACMAN_LOG = (
    "[2026-01-10T11:00:00+0100] [ALPM] removed fictional-old (1.0-1)\n"
    "[2026-01-10T12:30:01+0100] [ALPM] removed fictional-editor (1.0-1)\n"
    "[2026-01-10T12:30:02+0100] [ALPM] removed fictional-lib (1.0-1)\n"
)


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def stub(folder, name, body):
    (folder / name).write_text(f"#!/bin/sh\n{body}\n")
    (folder / name).chmod(0o755)


def github(request, timeout):
    """The fictional tags: v1.3.0 is the newest stable, and v1.4.0-rc1 the newest of all."""
    if not request.full_url.endswith("/git/matching-refs/tags/v"):
        raise AssertionError(f"the golden files ask GitHub for nothing else: {request.full_url}")
    return io.BytesIO(tag_refs(*TAGS))


def offline(request, timeout):
    """No network yet, as just after login: GitHub's name doesn't resolve. -3 is Linux's EAI_AGAIN."""
    raise urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution"))


def printed(base, version, *args, answer=github, installed=None, home="home",
            packages=("fictional-editor", "fictional-player"), dependencies=()):
    """What the command prints on stdout with --json. answer stands in for GitHub.

    installed is the tree OMARCHY_PATH names, and packages and dependencies what pacman -Qq and -Qdq list.
    """
    stubs = base / "stubs"
    stubs.mkdir(exist_ok=True)
    stub(stubs, "omarchy-version", f"echo {version}")
    stub(stubs, "omarchy-version-channel", "echo stable")
    stub(stubs, "pacman", f"""case "$1" in
-Qdq) printf '%s\\n' {' '.join(dependencies)} ;;
*) printf '%s\\n' {' '.join(packages)} ;;
esac""")
    environment = {
        "PATH": str(stubs),
        "XDG_CACHE_HOME": str(base / "cache"),
        "XDG_CONFIG_HOME": str(base / "config"),
        "OMARCHY_PATH": str(installed or base / "v1.3.0"),
    }
    argv = ["omaupdateimpact", "--json", "--home", str(base / home), *args]
    with mock.patch.dict(os.environ, environment), mock.patch("sys.argv", argv), \
            mock.patch.object(impact.urllib.request, "urlopen", answer), \
            mock.patch.object(impact, "now", return_value=MADE), mock.patch.object(impact, "__version__", TOOL), \
            mock.patch.object(impact, "PACMAN_LOG", base / "pacman.log"), \
            contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
        impact.main()
    return out.getvalue().replace(json.dumps(str(base))[1:-1], PLACE)


def predicted(base):
    """Keep a prediction as a check of this machine does: 1.2.3-1 is installed, and v1.3.0 is in the cache."""
    shutil.copytree(base / "v1.3.0", base / "cache/omaupdateimpact/v1.3.0")
    return printed(base, "1.2.3-1", installed=base / "v1.2.3", packages=BEFORE, dependencies=DEPENDENCIES)


def after(base, *, installed=None, packages=("fictional-player",), version="1.3.0-1"):
    """What --after prints once the update has run. By default every prediction held."""
    return printed(base, version, "--after", installed=installed, home="updated", packages=packages)


def documents():
    """Each example's name and the document the command prints for it."""
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        installed, release = write(base / "v1.2.3", INSTALLED), write(base / "v1.3.0", RELEASE)
        write(base / "home", HOME)
        compare = ("--root", str(installed), "--target")
        write(base / "updated", UPDATED)
        (base / "pacman.log").write_text(PACMAN_LOG)
        predicted(base)
        found = {
            "report": printed(base, "1.2.3-1", *compare, str(release)),
            "no-update": printed(base, "1.3.0-1"),
            "failed": printed(base, "1.2.3-1", "--root", str(installed), "--channel", "edge"),
            "unreachable": printed(base, "1.2.3-1", "--root", str(installed), answer=offline),
        }
        # Each is v1.3.0 to the command, so it is compared as the release.
        found["clear"] = printed(base, "1.2.3-1", *compare, str(write(base / "clear/v1.3.0", INSTALLED)))
        unreadable = write(base / "incomplete/v1.3.0", UNREADABLE)
        found["incomplete"] = printed(base, "1.2.3-1", *compare, str(unreadable))
        found["after/clear"] = after(base)
        found["after/attention"] = after(base, packages=("fictional-editor", "fictional-player"))
        changed = write(base / "changed", {**RELEASE, "default/hypr/bindings.lua": INSTALLED["default/hypr/bindings.lua"]})
        found["after/incomplete"] = after(base, installed=changed)
        found["after/failed"] = after(base, version="1.4.0-1")
        clash = next(f["id"] for f in json.loads(found["report"])["findings"] if f["check"] == "bindings")
        printed(base, "1.2.3-1", *compare, str(release), "--ack", clash)
        found["reviewed"] = printed(base, "1.2.3-1", *compare, str(release))
        return found


def main():
    (GOLDEN / "after").mkdir(parents=True, exist_ok=True)
    for name, text in documents().items():
        (GOLDEN / f"{name}.json").write_text(text)


if __name__ == "__main__":
    main()
