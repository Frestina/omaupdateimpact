"""--after: the prediction a check keeps, and what the update turned out to do.

Each test runs main() on small fictional trees. PATH holds only stubs for
omarchy-version and pacman, as the end-to-end tests have, and pacman's log is a
fictional one. GitHub is never asked: every release is in the cache already.
"""

import contextlib
import copy
import datetime
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_omaupdateimpact import (
    LEAKED,
    SECRET,
    UNDESCRIBED,
    UNREADABLE,
    Terminal,
    impact,
    pseudo_terminal,
    split_to_copy,
    too_wide,
)

ROOT = Path(__file__).parent.parent
MADE = datetime.datetime(2026, 1, 10, 12, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))
BINDINGS = 'o.bind("SUPER + B", "Browser", "fictional-browser")\n'
INSTALLED = {
    "bin/omarchy-fictional": "#!/bin/bash\n",
    "default/hypr/bindings.lua": BINDINGS,
    "migrations/1700000000.sh": "true\n",
    "shell/Bar.qml": "Item {}\n",
}
RELEASE = {
    **INSTALLED,
    "migrations/1700000001.sh": "omarchy-pkg-drop fictional-editor\n",
    "migrations/1700000002.sh": "if true; then\n  omarchy-pkg-drop fictional-viewer\nfi\n",
    "migrations/1700000003.sh": (
        "sed -i 's/dark/light/' ~/.config/fictional-app/theme.conf\n"
        "sed -i 's/a/b/' ~/.config/fictional-app/keys.conf\n"
        "rm -f ~/.config/fictional-app/old.conf\n"
        "rm -rf ~/.config/fictional-cache\n"
        "rm -rf ~/.config/fictional-scratch\n"
    ),
    impact.NOTES: "",
}
# Its removals can't be read.
UNREAD = 'omarchy-pkg-drop "${targets[@]}"\n'
HOME = {
    ".config/fictional-app/theme.conf": "style = dark\n",
    ".config/fictional-app/keys.conf": "a\n",
    ".config/fictional-app/old.conf": "old\n",
    ".config/fictional-cache/kept": "",
    ".config/fictional-scratch/kept": "",
    ".local/state/omarchy/migrations/1700000000.sh": "",
}
BEFORE = ("fictional-editor", "fictional-lib", "fictional-player", "fictional-viewer")
PENDING = ("1700000001.sh", "1700000002.sh", "1700000003.sh")
STATE = ".local/state/omarchy/migrations"


def write(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def removed(*packages, at="2026-01-10T12:30:00+0100"):
    return "".join(f"[{at}] [ALPM] removed {package} (1.0-1)\n" for package in packages)


class AfterCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.installed = write(self.base / "installed", INSTALLED)
        self.home = write(self.base / "home", HOME)
        self.cache = self.base / "cache/omaupdateimpact"
        self.release = write(self.cache / "v1.3.0", RELEASE)
        self.stubs = self.base / "stubs"
        self.stubs.mkdir()
        self.log = self.base / "pacman.log"
        self.log.write_text("")

    def stub(self, name, body):
        (self.stubs / name).write_text(f"#!/bin/sh\n{body}\n")
        (self.stubs / name).chmod(0o755)

    def pacman(self, packages, dependencies=("fictional-lib",), fails=False):
        if fails:
            self.stub("pacman", "echo 'error: fictional' >&2\nexit 1")
            return
        self.stub("pacman", f"""case "$1" in
-Qdq) printf '%s\\n' {' '.join(dependencies)} ;;
*) printf '%s\\n' {' '.join(packages)} ;;
esac""")

    def main(self, version, *args, tree=None):
        """main() with --json, as this machine on version. The document, the exit code and stderr."""
        self.stub("omarchy-version", f"echo {version}")
        self.stub("omarchy-version-channel", "echo stable")
        environment = {
            "PATH": str(self.stubs),
            "XDG_CACHE_HOME": str(self.base / "cache"),
            "XDG_CONFIG_HOME": str(self.base / "config"),
            "OMARCHY_PATH": str(tree or self.installed),
        }

        def no_network(request, timeout):
            raise AssertionError(f"asked the network for {request.full_url}")

        argv = ["omaupdateimpact", "--json", "--home", str(self.home), *args]
        with mock.patch.dict(os.environ, environment), mock.patch("sys.argv", argv), \
                mock.patch.object(impact.urllib.request, "urlopen", no_network), \
                mock.patch.object(impact, "now", return_value=MADE), \
                mock.patch.object(impact, "PACMAN_LOG", self.log), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = impact.main()
        return json.loads(out.getvalue()), code, err.getvalue()

    def predict(self, *args, packages=BEFORE, **pacman):
        """A check of this machine on 1.2.3-1 against v1.3.0, which keeps a prediction."""
        self.pacman(packages, **pacman)
        return self.main("1.2.3-1", "v1.3.0", *args)

    def prediction(self):
        return json.loads((self.release / impact.PREDICTION).read_text())

    def update(self, ran=PENDING, packages=("fictional-lib", "fictional-player"), log=None, **pacman):
        """Play the update: the release is installed, the migrations in ran have run, and pacman lists packages."""
        self.updated = self.base / "updated"
        if not self.updated.exists():
            shutil.copytree(self.release, self.updated, ignore=shutil.ignore_patterns(".omaupdateimpact-*"))
        for name in ran:
            write(self.home, {f"{STATE}/{name}": ""})
        self.log.write_text(removed(*sorted(set(BEFORE) - set(packages))) if log is None else log)
        self.pacman(packages, **pacman)

    def after(self, *args):
        return self.main("1.3.0-1", "--after", *args, tree=self.updated)

    def findings(self, document, level=None, check=None):
        return [
            finding for finding in document["findings"]
            if (level is None or finding["level"] == level) and (check is None or finding["check"] == check)
        ]

    def titles(self, document, level=None, check=None):
        return [finding["title"] for finding in self.findings(document, level, check)]


class Keeping(AfterCase):
    def test_a_check_with_an_update_keeps_what_it_predicted(self):
        self.assertEqual(self.predict()[1], 1)
        kept = self.prediction()
        self.assertEqual(kept["made"], "2026-01-10T12:00:00+01:00")
        self.assertEqual((kept["tool"], kept["installed"], kept["target"]), (impact.__version__, "1.2.3-1", "v1.3.0"))
        self.assertNotIn("report", kept)
        self.assertEqual(kept["unreadRemovals"], [])
        self.assertEqual(kept["pendingMigrations"], list(PENDING))
        self.assertEqual(kept["removals"], [
            {"package": "fictional-editor", "will": True, "migration": "migrations/1700000001.sh"},
            {"package": "fictional-viewer", "will": False, "migration": "migrations/1700000002.sh"},
        ])
        self.assertEqual(kept["packages"], sorted(BEFORE))
        self.assertEqual(kept["dependencies"], ["fictional-lib"])
        self.assertEqual({file["migrations"][0] for file in kept["files"].values()}, {"migrations/1700000003.sh"})
        self.assertEqual({shown: file["was"] for shown, file in kept["files"].items()}, {
            "~/.config/fictional-app/keys.conf": impact.hashlib.sha256(b"a\n").hexdigest(),
            "~/.config/fictional-app/old.conf": impact.hashlib.sha256(b"old\n").hexdigest(),
            "~/.config/fictional-app/theme.conf": impact.hashlib.sha256(b"style = dark\n").hexdigest(),
            "~/.config/fictional-cache": "folder",
            "~/.config/fictional-scratch": "folder",
        })

    def test_root_and_target_keep_nothing(self):
        self.pacman(BEFORE)
        self.main("1.2.3-1", "v1.3.0", "--root", str(self.installed))
        self.main("1.2.3-1", "--target", str(self.release))
        self.assertFalse((self.release / impact.PREDICTION).exists())

    def test_a_release_older_than_what_is_installed_keeps_nothing(self):
        # A tag argument is always compared, but it isn't this machine's update.
        older = write(self.cache / "v1.2.3", {**INSTALLED, impact.NOTES: ""})
        self.update()
        document, _, _ = self.main("1.3.0-1", "v1.2.3", tree=self.updated)
        self.assertEqual(document["target"]["name"], "v1.2.3")
        self.assertIn(document["result"], ("clear", "attention", "incomplete"))
        self.assertFalse((older / impact.PREDICTION).exists())

    def test_the_release_installed_is_no_update_and_keeps_its_prediction(self):
        self.predict()
        before = (self.release / impact.PREDICTION).read_text()
        self.update()
        with mock.patch.object(impact, "newer_releases", return_value=[]):
            document, _, _ = self.main("1.3.0-1", "v1.3.0", tree=self.updated)
        self.assertEqual(document["result"], "noUpdate")
        self.assertEqual((self.release / impact.PREDICTION).read_text(), before)

    def test_each_check_replaces_the_last_one(self):
        self.predict()
        self.predict(packages=("fictional-player",))
        self.assertEqual(self.prediction()["removals"], [])
        # Written whole and moved into place, so nothing else is left beside it.
        self.assertEqual(sorted(path.name for path in self.release.iterdir() if path.is_file()),
                         sorted([impact.NOTES, impact.PREDICTION]))

    def test_a_prediction_it_cant_write_changes_nothing_else(self):
        expected, code, _ = self.predict()
        (self.release / impact.PREDICTION).unlink()
        self.release.chmod(0o555)
        self.addCleanup(self.release.chmod, 0o755)
        document, again, err = self.predict()
        self.assertEqual((document, again), (expected, code))
        self.assertEqual(err.count("Couldn't keep the prediction for --after"), 1)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertFalse((self.release / impact.PREDICTION).exists())

    def test_pacman_failing_keeps_no_packages(self):
        self.predict(fails=True)
        self.assertEqual((self.prediction()["packages"], self.prediction()["dependencies"]), (None, None))

    def test_a_file_past_the_count_or_too_large_is_kept_as_unread(self):
        (self.home / ".config/fictional-app/theme.conf").write_bytes(b"x" * (impact.LARGEST_SCANNED + 1))
        with mock.patch.object(impact, "MOST_KEPT_FILES", 4):
            self.predict()
        files = {shown: file["was"] for shown, file in self.prediction()["files"].items()}
        self.assertEqual(files["~/.config/fictional-app/theme.conf"], "unread")
        self.assertEqual(files["~/.config/fictional-scratch"], "unread")
        self.assertEqual(files["~/.config/fictional-cache"], "folder")

    def test_no_update_names_the_prediction(self):
        self.predict()
        self.update()
        # The channel's tags would come from GitHub.
        with mock.patch.object(impact, "channel_tag", return_value=("v1.3.0", ["v1.3.0"])):
            document, code, _ = self.main("1.3.0-1", tree=self.updated)
            self.assertEqual((document["result"], code), ("noUpdate", 0))
            self.assertEqual(document["prediction"], "2026-01-10T12:00:00+01:00")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                impact.print_no_update(document)
        self.assertIn("A prediction for 1.3.0-1 was kept on 2026-01-10 at 12:00.", out.getvalue())
        self.assertIn("omaupdateimpact --after", out.getvalue())

    def test_no_update_without_a_prediction_has_none(self):
        with mock.patch.object(impact, "channel_tag", return_value=("v1.3.0", ["v1.3.0"])):
            document, _, _ = self.main("1.3.0-1")
        self.assertIsNone(document["prediction"])


class After(AfterCase):
    def setUp(self):
        super().setUp()
        self.predict()

    def test_every_prediction_held_exits_0(self):
        write(self.home, {".config/fictional-app/theme.conf": "style = light\n"})
        self.update()
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("clear", 0), document)
        self.assertEqual(document["mode"], "after")
        self.assertEqual(document["prediction"], {"made": "2026-01-10T12:00:00+01:00", "installed": "1.2.3-1",
                                                  "tool": impact.__version__})
        self.assertEqual({check: value["state"] for check, value in document["checks"].items()},
                         dict.fromkeys(impact.AFTER_CHECKS, impact.RAN))
        self.assertIn("fictional-editor was removed, as the report said it would be.", self.titles(document))
        self.assertIn("fictional-viewer was removed, as the report said it may be.", self.titles(document))

    def test_a_will_remove_still_installed_needs_attention(self):
        self.update(packages=("fictional-editor", "fictional-lib", "fictional-player"))
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("attention", 1))
        [wrong] = self.findings(document, "attention")
        self.assertEqual(wrong["title"], "The report said the update would remove fictional-editor, and it is still installed.")
        self.assertIn("migrations/1700000001.sh", wrong["evidence"])
        self.assertIn("bug in omaupdateimpact", wrong["fix"])

    def test_a_will_remove_waits_while_its_migration_is_pending(self):
        self.update(ran=PENDING[1:], packages=("fictional-editor", "fictional-lib", "fictional-player"))
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("clear", 0))
        [note] = [f for f in self.findings(document, "note") if f["group"] == "Removals still waiting"]
        self.assertIn("fictional-editor is still installed", note["title"])

    def test_a_may_remove_still_installed_held(self):
        self.update(packages=("fictional-lib", "fictional-player", "fictional-viewer"))
        document, code, _ = self.after()
        self.assertEqual(code, 0)
        self.assertIn("fictional-viewer is still installed. The report said it may be removed.", self.titles(document))

    def test_an_explicit_package_removed_without_a_prediction_needs_attention(self):
        self.update(packages=("fictional-lib",))
        self.log.write_text(removed("fictional-old", at="2026-01-10T11:59:59+0100") + removed(
            "fictional-editor", "fictional-viewer", "fictional-player"))
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("attention", 1))
        [wrong] = self.findings(document, "attention")
        # Not "the update removed it": it may have been removed by hand since the prediction was made.
        self.assertEqual(wrong["title"],
                         "fictional-player was removed after the prediction was made, and the report didn't predict it.")
        self.assertIn("If you removed it yourself, ignore this.", wrong["fix"])
        # The log's line after the prediction was made, not pacman -Qq.
        self.assertEqual(wrong["evidence"], [f"{self.log}:4"])
        self.assertIn("omarchy pkg add fictional-player", wrong["fix"])

    def test_without_its_log_line_the_evidence_is_pacman(self):
        self.update(packages=("fictional-lib",), log=removed("fictional-player", at="2026-01-10T11:00:00+0100"))
        document, _, _ = self.after()
        [wrong] = self.findings(document, "attention")
        self.assertEqual(wrong["evidence"], ["pacman -Qq"])

    def test_a_dependency_removed_without_a_prediction_is_a_note(self):
        self.update(packages=("fictional-player",))
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("clear", 0))
        [note] = [f for f in self.findings(document, "note") if f["group"] == "Removed as dependencies"]
        self.assertEqual(note["items"], ["fictional-lib"])
        # fictional-editor and fictional-lib went, in that order.
        self.assertEqual(note["evidence"], [f"{self.log}:2"])

    def test_a_migration_still_pending_is_a_note(self):
        self.update(ran=PENDING[:2])
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("clear", 0))
        self.assertIn("migrations/1700000003.sh hasn't run yet.", self.titles(document, "note", "migrations"))
        [ran] = [f for f in self.findings(document, "note") if f["group"] == "Migrations that ran"]
        self.assertEqual(ran["title"], "2 pending migrations ran.")
        # A count, not a list: a real update can run hundreds. The evidence still names each.
        self.assertNotIn("items", ran)
        self.assertEqual(len(ran["evidence"]), 2)

    def test_an_edited_file_changed_didnt_or_went(self):
        write(self.home, {".config/fictional-app/theme.conf": "style = light\n"})
        (self.home / ".config/fictional-app/old.conf").unlink()
        shutil.rmtree(self.home / ".config/fictional-scratch")
        self.update()
        document, code, _ = self.after()
        self.assertEqual(code, 0)
        groups = {f["title"]: f["group"] for f in self.findings(document, "note", "edits")}
        self.assertEqual(groups, {
            "~/.config/fictional-app/keys.conf didn't change.": "Files that didn't change",
            "~/.config/fictional-app/old.conf was removed.": "Files that went",
            "~/.config/fictional-app/theme.conf changed.": "Files that changed",
            "The folder ~/.config/fictional-cache is still there.": "Folders still there",
            "The folder ~/.config/fictional-scratch was removed.": "Files that went",
        })
        self.assertEqual(document["checks"]["edits"]["checked"], {"files": 5})

    def test_a_file_kept_as_unread_is_unknown(self):
        kept = self.prediction()
        kept["files"]["~/.config/fictional-app/theme.conf"]["was"] = "unread"
        (self.release / impact.PREDICTION).write_text(json.dumps(kept))
        self.update()
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("incomplete", 3))
        [limit] = self.findings(document, "unknown")
        self.assertTrue(limit["partial"])
        self.assertEqual(document["checks"]["edits"]["state"], impact.RAN_IN_PART)

    def test_a_release_file_that_differs_is_unknown(self):
        for name in ("default/hypr/bindings.lua", "migrations/1700000001.sh"):
            with self.subTest(name):
                self.update()
                (self.updated / name).write_text("# changed by the package\n")
                document, code, _ = self.after()
                self.assertEqual((document["result"], code), ("incomplete", 3))
                [limit] = self.findings(document, "unknown", "release")
                self.assertEqual(limit["evidence"], [name])
                shutil.rmtree(self.updated)

    def test_a_release_file_on_one_side_only_is_unknown(self):
        self.update()
        write(self.updated, {"migrations/1700000009.sh": "true\n"})
        (self.updated / "migrations/1700000002.sh").unlink()
        document, code, _ = self.after()
        self.assertEqual(code, 3)
        [limit] = self.findings(document, "unknown", "release")
        self.assertEqual(limit["evidence"], ["migrations/1700000002.sh", "migrations/1700000009.sh"])
        self.assertIn("differ from v1.3.0 in 2 files", limit["title"])

    def test_the_rest_of_the_tree_isnt_compared(self):
        self.update()
        write(self.updated, {"bin/omarchy-packaged": "#!/bin/bash\n", "themes/fictional/background.png": "png"})
        (self.updated / "bin/omarchy-fictional").unlink()
        self.assertEqual(self.after()[1], 0)

    def test_pacman_failing_now_is_unknown(self):
        self.update(fails=True)
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("incomplete", 3))
        self.assertEqual(self.titles(document, "unknown"), ["pacman -Qq failed now, so packages weren't checked."])
        self.assertEqual(document["checks"]["packages"],
                         {"state": impact.DIDNT_RUN, "checked": {"packages": None, "removed": None}})

    def test_pacman_failing_when_predicted_is_unknown(self):
        self.predict(fails=True)
        self.update()
        document, code, _ = self.after()
        self.assertEqual(code, 3)
        self.assertEqual(self.titles(document, "unknown"),
                         ["pacman -Qq failed when the prediction was made, so packages weren't checked."])

    def test_no_prediction_for_the_installed_version_exits_2_and_names_those_kept(self):
        self.update()
        document, code, err = self.main("1.4.0-1", "--after", tree=self.updated)
        self.assertEqual((document["result"], code), ("failed", 2))
        self.assertEqual(document["mode"], "after")
        self.assertIn("none is kept for Omarchy 1.4.0-1. These releases have one: v1.3.0.", document["reason"])
        self.assertEqual(err.strip(), document["reason"])

    def test_with_none_kept_it_says_so(self):
        (self.release / impact.PREDICTION).unlink()
        self.update()
        document, code, _ = self.after()
        self.assertEqual(code, 2)
        self.assertIn("No release in the cache has one.", document["reason"])

    def test_a_prediction_it_cant_read_exits_2(self):
        (self.release / impact.PREDICTION).write_text('{"made": "yesterday"}')
        self.update()
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("failed", 2))
        self.assertIn("can't be read", document["reason"])

    def test_other_options_are_bad_usage(self):
        self.update()
        for args in (("v1.3.0",), ("--root", "x"), ("--target", "x"), ("--ack", "1234567"), ("--unack", "1234567")):
            with self.subTest(args), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
                self.after(*args)
            self.assertEqual(stop.exception.code, 2)

    def test_it_writes_nothing_and_asks_the_network_nothing(self):
        self.update()

        def everything():
            # Only the stubs change, as each run says which version is installed.
            return {path: path.read_bytes() if path.is_file() else None
                    for path in self.base.rglob("*") if not path.is_relative_to(self.stubs)}

        before = everything()
        self.after()
        self.after("--all")
        self.assertEqual(everything(), before)


class Unread(AfterCase):
    """A removal the report couldn't read is listed as what it turned out to be."""

    def setUp(self):
        super().setUp()
        write(self.release, {"migrations/1700000004.sh": UNREAD})
        self.predict()

    def test_a_removal_after_that_migration_ran_is_a_note(self):
        self.update(ran=(*PENDING, "1700000004.sh"), packages=("fictional-lib",))
        document, code, _ = self.after()
        self.assertEqual((document["result"], code), ("clear", 0))
        [note] = [f for f in self.findings(document, "note") if f["group"] == "Removed where it couldn't read"]
        self.assertEqual(note["title"], "fictional-player was removed, maybe by migrations/1700000004.sh.")

    def test_while_that_migration_is_pending_it_is_a_miss(self):
        self.update(packages=("fictional-lib",))
        document, code, _ = self.after()
        self.assertEqual(code, 1)
        self.assertEqual(self.titles(document, "attention"),
                         ["fictional-player was removed after the prediction was made, and the report didn't predict it."])


def older(prediction, document):
    """The prediction as 0.3.14 kept it: the report whole, and each file's state alone."""
    kept = copy.deepcopy(prediction)
    del kept["unreadRemovals"]
    return {**kept, "report": document, "files": {shown: file["was"] for shown, file in kept["files"].items()}}


class NeverYourCommands(AfterCase):
    """061: what a binding of yours runs is in nothing made from a check."""

    def setUp(self):
        super().setUp()
        write(self.release, {
            "default/hypr/bindings.lua": BINDINGS + 'o.bind("SUPER + M", "Minimize", "fictional-minimize")\n',
        })

    def bindings(self, text):
        write(self.home, {".config/hypr/bindings.lua": text})

    def text(self):
        """The whole report on v1.3.0, with its notes."""
        out = io.StringIO()
        self.pacman(BEFORE)
        environment = {"PATH": str(self.stubs), "XDG_CACHE_HOME": str(self.base / "cache"),
                       "XDG_CONFIG_HOME": str(self.base / "config"), "OMARCHY_PATH": str(self.installed)}
        argv = ["omaupdateimpact", "v1.3.0", "--all", "--home", str(self.home)]
        with mock.patch.dict(os.environ, environment), mock.patch("sys.argv", argv), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            impact.main()
        return out.getvalue()

    def prompt(self, document, code):
        """What "Copy for agent" copies for the whole report, or "" without node."""
        node = shutil.which("node")
        if not node:
            return ""

        def state(call, *args):
            done = subprocess.run([node, str(ROOT / "tests/plugin_state.js")], input=json.dumps([{"call": call, "args": args}]),
                                  capture_output=True, text=True, timeout=30, check=True)
            return json.loads(done.stdout)[0]

        view = state("fromRun", {"started": True, "exitCode": code, "stdout": json.dumps(document), "stderr": ""})
        prompt = state("agentPrompt", view, None, "/fictional/omaupdateimpact")
        self.assertIn("omaupdateimpact-data", prompt)
        return prompt

    def test_no_command_is_in_anything_a_check_makes(self):
        both = 'o.bind("SUPER + M", "Music", "play")\n' + UNDESCRIBED[0]
        options = f'o.bind("SUPER + M", "run {SECRET}", {{ locked = true }})'
        computed = f'hl.bind(key(hl.dsp.exec_cmd("run {SECRET}")), "x")'
        variables = [
            before + f'o.{helper}("{modifier} + M", "run {SECRET}", {command})'
            for before, command in (("local opts = { locked = true } ", "opts"), ("", "opts"), ("", "opts()"),
                                    ('local opts = "x" opts = {} ', "opts"), ("local function f(opts) end ", "opts"))
            for helper, modifier in (("bind", "SUPER"), ("rebind", "META"), ("bind_toggle", "SUPER"), ("bind_hold", "SUPER"))
        ]
        for call in (*UNDESCRIBED, *UNREADABLE, both, options, computed, *variables, *LEAKED):
            with self.subTest(call):
                self.bindings(call + "\n")
                document, code, err = self.predict()
                kept = (self.release / impact.PREDICTION).read_text()
                made = [json.dumps(document), err, kept, self.text(), self.prompt(document, code)]
                clashes = self.findings(document, "attention", "bindings")
                self.assertEqual(len(clashes), 0 if call in (*UNREADABLE, computed) else 1)
                if not clashes:
                    # The text report shows no evidence, so its fix has the line.
                    self.assertRegex(" ".join(self.text().split()), r"Limits of this check .*Fix: .* line 1 of ~/.config/hypr/")
                for finding in clashes:
                    made += [json.dumps(self.predict("--ack", finding["id"])[0]),
                             (self.base / "config/omaupdateimpact/reviewed").read_text()]
                    self.assertIn(finding["id"], made[-1])
                for text in made:
                    self.assertNotIn(SECRET, text)
                    self.assertNotIn("hl.dsp", text)

    def old_prediction(self, document):
        """Keep the prediction as 0.3.14 did, with a report that quotes the command. Its path."""
        path = self.release / impact.PREDICTION
        document = copy.deepcopy(document)
        document["findings"][0]["title"] = f"SUPER + M: your \"run {SECRET}\" will clash"
        path.write_text(json.dumps(older(self.prediction(), document), indent=1))
        self.assertIn(SECRET, path.read_text())
        return path

    def test_after_says_the_same_from_either_shape_and_writes_nothing(self):
        write(self.release, {"migrations/1700000004.sh": UNREAD})
        document, _, _ = self.predict()
        new = self.prediction()
        self.assertEqual(new["unreadRemovals"], ["migrations/1700000004.sh"])
        write(self.home, {".config/fictional-app/theme.conf": "style = light\n"})
        self.update(ran=(*PENDING, "1700000004.sh"), packages=("fictional-lib",))
        expected = self.after()
        self.assertIn("maybe by migrations/1700000004.sh", json.dumps(expected[0]))
        self.assertIn("migrations/1700000003.sh looked like it would edit it.", json.dumps(expected[0]))
        path = self.old_prediction(document)
        before = path.read_bytes(), path.stat().st_ino
        self.assertEqual(self.after(), expected)
        self.assertEqual((path.read_bytes(), path.stat().st_ino), before)

    def test_a_run_writes_a_prediction_with_a_report_again_without_it(self):
        document, _, _ = self.predict()
        new = self.prediction()
        # One for another release than the run's own, so the run's own prediction doesn't replace it.
        write(self.cache / "v1.2.3", {**INSTALLED, impact.NOTES: ""})
        other = self.cache / "v1.2.3" / impact.PREDICTION
        tags = mock.patch.object(impact, "channel_tag", return_value=("v1.3.0", ["v1.3.0"]))
        limited = mock.patch.object(impact, "channel_tag", side_effect=impact.RateLimited("fictional"))
        for name, run in (
            ("an update", self.predict),
            ("no update", lambda: self.main("1.3.0-1")),
            ("no answer from GitHub", lambda: self.main("1.3.0-1")),
        ):
            with self.subTest(name), limited if name.startswith("no answer") else tags:
                path = self.old_prediction(document)
                shutil.copy(path, other)
                run()
                for kept in (path, other):
                    self.assertEqual(json.loads(kept.read_text()), new)
                    self.assertEqual(sorted(file.name for file in kept.parent.iterdir() if file.is_file()),
                                     sorted([impact.NOTES, impact.PREDICTION]))
                path.write_text(json.dumps(new))

    def test_a_run_on_another_tree_or_one_it_cant_read_leaves_it_alone(self):
        document, _, _ = self.predict()
        path = self.old_prediction(document)
        before = path.read_bytes()
        self.main("1.2.3-1", "v1.3.0", "--root", str(self.installed))
        self.main("1.2.3-1", "--target", str(self.release))
        self.assertEqual(path.read_bytes(), before)
        with mock.patch.object(impact, "channel_tag", return_value=("v1.3.0", ["v1.3.0"])):
            for text in ('{"report": {}, "made": "yesterday"}', "not json", "[]"):
                with self.subTest(text):
                    path.write_text(text)
                    self.main("1.3.0-1")
                    self.assertEqual(path.read_text(), text)

    def test_one_it_cant_write_or_that_a_run_is_using_waits(self):
        document, _, _ = self.predict()
        path = self.old_prediction(document)
        before = path.read_bytes()
        with mock.patch.object(impact, "channel_tag", return_value=("v1.3.0", ["v1.3.0"])):
            with impact.locked(self.release, impact.fcntl.LOCK_SH):
                self.assertEqual(self.main("1.3.0-1")[1:], (0, ""))
            self.assertEqual(path.read_bytes(), before)
            self.release.chmod(0o555)
            self.addCleanup(self.release.chmod, 0o755)
            _, code, err = self.main("1.3.0-1")
            self.assertEqual(code, 0)
            self.assertIn("Couldn't take the report out of", err)
            self.assertEqual(path.read_bytes(), before)


class Report(AfterCase):
    def text(self, *args, columns=None):
        """The report and the exit code, off a terminal or on one this wide."""
        out = io.StringIO() if columns is None else Terminal(pseudo_terminal(self, columns))
        self.stub("omarchy-version", "echo 1.3.0-1")
        argv = ["omaupdateimpact", "--after", "--home", str(self.home), *args]
        environment = {"PATH": str(self.stubs), "XDG_CACHE_HOME": str(self.base / "cache"),
                       "OMARCHY_PATH": str(self.updated)}
        with mock.patch.dict(os.environ, environment), mock.patch("sys.argv", argv), \
                mock.patch.object(impact, "PACMAN_LOG", self.log), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = impact.main()
        return out.getvalue(), code

    def test_it_reads_as_the_checks_report(self):
        self.predict()
        self.update(packages=("fictional-editor", "fictional-lib", "fictional-player"))
        out, code = self.text()
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("Omarchy 1.3.0-1, updated from 1.2.3-1. The prediction for v1.3.0"))
        self.assertIn("2026-01-10 at 12:00", " ".join(out.split()))
        self.assertIn("Checked 5 files of the release, 3 pending migrations, 4 packages (1 removed) and 5 files of",
                      " ".join(out.split()))
        self.assertIn("What the report got wrong", out)
        self.assertIn("Evidence: pacman -Qq, migrations/1700000001.sh", out)
        self.assertIn("What held: ", out)

    def test_all_lists_what_held_and_a_clear_run_says_so(self):
        self.predict()
        self.update()
        out, code = self.text("--all")
        self.assertEqual(code, 0)
        self.assertIn("Migrations that ran\n    - 3 pending migrations ran.\n\n", out)
        self.assertNotIn("migrations/1700000001.sh", out)
        self.assertTrue(out.rstrip().endswith("Every prediction held."))

    def test_it_fits_a_narrow_terminal(self):
        # Wrong about a package that stayed and one that went, and with a file it can't check.
        with mock.patch.object(impact, "MOST_KEPT_FILES", 4):
            self.predict()
        self.update(packages=("fictional-editor", "fictional-lib"))
        (self.updated / "default/hypr/bindings.lua").write_text("changed\n")
        for columns in (60, 40):
            for args in ((), ("--all",)):
                with self.subTest(columns=columns, args=args):
                    out, code = self.text(*args, columns=columns)
                    self.assertEqual(code, 1)
                    for title in ("What the report got wrong", "What held", "Limits of this check", "These were checked"):
                        self.assertIn(title, out)
                    self.assertEqual(too_wide(out, columns), [])
                    held, split = split_to_copy(out)
                    self.assertGreaterEqual(held, 2)
                    self.assertEqual(split, 0, out)
        self.assertEqual(self.text(columns=200)[0].count("\n"), self.text()[0].count("\n"))

    def test_no_update_with_a_prediction_fits_a_narrow_terminal(self):
        self.predict()
        self.update()
        with mock.patch.object(impact, "channel_tag", return_value=("v1.3.0", ["v1.3.0"])):
            document, _, _ = self.main("1.3.0-1", tree=self.updated)
        for columns in range(40, 89):
            with self.subTest(columns=columns):
                out = Terminal(pseudo_terminal(self, columns))
                with contextlib.redirect_stdout(out):
                    impact.print_no_update(document)
                self.assertEqual(too_wide(out.getvalue(), columns), [])
                self.assertEqual(split_to_copy(out.getvalue()), (1, 0))


if __name__ == "__main__":
    unittest.main()
