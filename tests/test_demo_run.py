"""demo/run's own logic, without a shell, Hyprland or grim."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
loader = importlib.machinery.SourceFileLoader("demo_run", str(ROOT / "demo/run"))
spec = importlib.util.spec_from_loader("demo_run", loader)
run = importlib.util.module_from_spec(spec)
loader.exec_module(run)

MONITOR = {"name": "DP-9", "x": 0, "y": 0, "width": 2560, "height": 1600, "scale": 2}
PID = 4242


def hyprland(layer_height, reserved_top):
    """hyprctl's answers with your bar 26 high and the demo bar's layer below it."""
    def answer(what):
        if what == "layers":
            return {"DP-9": {"levels": {"2": [
                {"namespace": "omarchy-bar", "pid": 1, "x": 0, "y": 0, "w": 1280, "h": layer_height},
                {"namespace": "omarchy-bar", "pid": PID, "x": 0, "y": 26, "w": 1280, "h": layer_height},
            ]}}}
        return [dict(MONITOR, reserved=[0, reserved_top, 0, 0])]
    return answer


class DemoBar(unittest.TestCase):
    def test_a_bar_whose_layer_reaches_the_bottom_is_as_high_as_it_reserves(self):
        # Omarchy 4.5.0: the layer is the whole screen, and reserves only the bar.
        with mock.patch.object(run, "hypr", hyprland(800, 52)):
            self.assertEqual(run.demo_bar(PID, MONITOR), (26, 26))

    def test_a_bar_whose_layer_is_the_bar_is_as_high_as_its_layer(self):
        with mock.patch.object(run, "hypr", hyprland(26, 52)):
            self.assertEqual(run.demo_bar(PID, MONITOR), (26, 26))


class OpenFirst(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        (self.base / "omarchy/shell/plugins").mkdir(parents=True)
        self.document = json.loads((run.GOLDEN / "report.json").read_text())
        self.original = (ROOT / "plugin/Widget.qml").read_text()

    def widget(self, **options):
        home = self.base / "home"
        with mock.patch.object(run, "neighbours", return_value=[]):
            run.fictional_home(home, self.base / "omarchy", self.document, **options)
        return (home / ".config/omarchy/plugins" / run.manifest()["id"] / "plugin/Widget.qml").read_text()

    def test_the_copy_opens_the_first_finding_when_the_panel_opens(self):
        copy = self.widget(open_first=True)
        self.assertIn(run.OPEN_FIRST, copy)
        self.assertEqual(copy.replace(run.OPEN_FIRST, run.OPENED), self.original)

    def test_without_it_the_copy_is_the_plugin(self):
        self.assertEqual(self.widget(), self.original)

    def test_the_plugin_itself_is_unchanged(self):
        self.widget(open_first=True)
        self.assertEqual((ROOT / "plugin/Widget.qml").read_text(), self.original)
        self.assertEqual(self.original.count(run.OPENED), 1)


if __name__ == "__main__":
    unittest.main()


class ShellSocket(unittest.TestCase):
    """052: the demo shell's IPC socket is never your shell's."""

    # Worked out with omarchy-shell's own formula, md5sum of the two values:
    # printf '%s\n%s' /usr/share/omarchy/shell wayland-1 | md5sum
    YOURS = Path("/run/user/4321/omarchy-shell-db8682d4cd3e5536.sock")
    # printf '%s\n%s' /usr/share/omarchy/shell /run/user/4321/wayland-1 | md5sum
    DEMOS = Path("/run/user/4321/omarchy-shell-3a8f8de08f7d4021.sock")

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runtime = Path(directory.name)
        environment = {"XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": "wayland-1", "OMARCHY_PATH": "/usr/share/omarchy"}
        patcher = mock.patch.dict(run.os.environ, environment)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.socket = run.shell_socket("/usr/share/omarchy", str(self.runtime / "wayland-1"), self.runtime)
        self.yours = run.shell_socket("/usr/share/omarchy", "wayland-1", self.runtime)

    def test_the_name_is_omarchy_shells(self):
        runtime = Path("/run/user/4321")
        self.assertEqual(run.shell_socket("/usr/share/omarchy", "wayland-1", runtime), self.YOURS)
        self.assertEqual(run.shell_socket("/usr/share/omarchy", "/run/user/4321/wayland-1", runtime), self.DEMOS)

    def test_a_bare_display_becomes_its_absolute_path(self):
        runtime = Path("/run/user/4321")
        self.assertEqual(run.absolute_display("wayland-1", runtime), "/run/user/4321/wayland-1")
        self.assertEqual(run.absolute_display("/elsewhere/wayland-2", runtime), "/elsewhere/wayland-2")

    def test_no_display_stops_before_anything_starts(self):
        with self.assertRaises(SystemExit) as stopped:
            run.absolute_display("", Path("/run/user/4321"))
        self.assertIn("WAYLAND_DISPLAY isn't set", str(stopped.exception))

    def test_it_wont_start_when_the_demo_shells_socket_exists(self):
        self.socket.touch()
        with self.assertRaises(SystemExit) as stopped, mock.patch.object(run, "hypr") as hypr, run.session({}, "tokyo-night"):
            pass
        self.assertEqual(str(stopped.exception), f"demo: {self.socket} exists, and the demo shell would take it. Stop the shell that has it, or delete it.")
        hypr.assert_not_called()
        self.assertEqual(sorted(path.name for path in self.runtime.iterdir()), [self.socket.name])

    def test_the_demo_shell_has_its_own_socket_and_it_goes_when_it_stops(self):
        self.yours.touch()
        shell = mock.Mock(pid=PID)
        shell.poll.return_value = 0
        with (
            mock.patch.object(run, "hypr", side_effect=lambda what: [{"id": 1}] if what == "workspaces" else {"id": 1}),
            mock.patch.object(run, "fictional_home"),
            mock.patch.object(run, "theme"),
            mock.patch.object(run, "go_to"),
            mock.patch.object(run, "wait_for"),
            mock.patch.object(run.os, "killpg"),
            mock.patch.object(run.subprocess, "Popen", return_value=shell) as started,
            contextlib.redirect_stdout(io.StringIO()),
            run.session({}, "tokyo-night") as demo,
        ):
            self.socket.touch()  # As the demo shell binds it.
            self.assertEqual(demo.environment["WAYLAND_DISPLAY"], str(self.runtime / "wayland-1"))
        self.assertEqual(started.call_args.kwargs["env"]["WAYLAND_DISPLAY"], str(self.runtime / "wayland-1"))
        # The shell's log is closed with it, so no file is left for the garbage collector to warn about.
        self.assertTrue(started.call_args.kwargs["stdout"].closed)
        self.assertNotEqual(self.socket, self.yours)
        self.assertEqual(sorted(path.name for path in self.runtime.iterdir()), [self.yours.name])
