import argparse
import contextlib
import datetime
import errno
import gzip
import importlib.machinery
import importlib.util
import io
import json
import os
import pty
import random
import re
import shutil
import signal
import socket
import stat
import tarfile
import tempfile
import termios
import threading
import time
import tracemalloc
import unittest
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from functools import partial
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError, URLError

from tests import demo

path = Path(__file__).parent.parent / "bin/omaupdateimpact"
loader = importlib.machinery.SourceFileLoader("impact", str(path))
spec = importlib.util.spec_from_loader("impact", loader)
impact = importlib.util.module_from_spec(spec)
loader.exec_module(impact)


FIXTURES = Path(__file__).parent / "fixtures"
QMLLINT_OUTPUT = Path(__file__).parent / "fixtures/qmllint-6.12.0"
REAL_QMLLINT = impact.find_qmllint()[0]
# Answers --version as Qt 6 does, for a script in place of qmllint.
QT6_VERSION = '[ "$1" != --version ] || { echo "qmllint 6.12.0"; exit 0; }'


USER_BINDINGS = "~/.config/hypr/bindings.lua"


def parse(text, source=""):
    parsed = impact.Parsed()
    impact.parse_lua(text, parsed, source, yours=source == USER_BINDINGS)
    return parsed


def compare(current, target, user=""):
    return impact.compare_bindings(parse(current), parse(target), parse(user, USER_BINDINGS))


def titles(findings, level):
    return [finding.title for finding in findings if finding.level == level]


# Every edit note ends with this, so the tests leave it out.
SANDBOX = " It is read, not run, so the result isn't known. omaforecast can show it by running the migration in a sandbox."


def said(finding):
    return finding.text().removesuffix(SANDBOX)


class ParseLua(unittest.TestCase):
    def test_reads_a_bind(self):
        bind = parse('o.bind("SUPER + W", "Close", "close-it")').binds["SUPER + W"][0]
        self.assertEqual((bind.description, bind.command), ("Close", "close-it"))

    def test_key_order_and_case_do_not_matter(self):
        self.assertIn("SUPER + SHIFT + A", parse('o.bind("shift + super + a", "x", "y")').binds)

    def test_skips_comments_but_not_strings(self):
        parsed = parse('-- o.bind("SUPER + A", "x", "y")\no.bind("SUPER + B", "a -- b", "y")')
        self.assertEqual(list(parsed.binds), ["SUPER + B"])
        self.assertEqual(parsed.binds["SUPER + B"][0].description, "a -- b")

    def test_skips_block_comments(self):
        self.assertEqual(parse('--[[ o.bind("SUPER + A", "x", "y") ]]').binds, {})

    def test_reads_a_call_over_several_lines(self):
        self.assertIn("SUPER + A", parse('o.bind(\n  "SUPER + A",\n  "x",\n  fn(1, 2)\n)').binds)

    def test_expands_toggles(self):
        bind = parse('o.bind_toggle("SUPER + N", "Night", "nightlight")').binds["SUPER + N"][0]
        self.assertEqual(bind.command, "omarchy-toggle-nightlight")

    def test_rebind_counts_as_unbind_and_bind(self):
        parsed = parse('o.rebind("SUPER + A", "x", "y")')
        self.assertIn("SUPER + A", parsed.unbinds)
        self.assertIn("SUPER + A", parsed.binds)

    def test_reads_description_from_hl_bind(self):
        bind = parse('hl.bind("SUPER + A", act(), { description = "Do it" })').binds["SUPER + A"][0]
        self.assertEqual(bind.description, "Do it")

    def test_counts_computed_keys(self):
        parsed = parse('o.bind("SUPER + " .. n, "x", "y")')
        self.assertEqual((parsed.binds, len(parsed.unread)), ({}, 1))

    def test_keeps_the_expression_of_a_computed_key(self):
        self.assertEqual(parse('o.bind("SUPER + " .. n, "x", "y")').unread[0].expression, '"SUPER + "..n')

    def test_spacing_is_not_part_of_a_computed_key(self):
        one, other = parse('o.bind( "SUPER + "  ..\n n, "x", "y")'), parse('o.bind("SUPER + "..n, "x", "y")')
        self.assertEqual(one.unread[0].expression, other.unread[0].expression)

    def test_a_computed_unbind_is_not_the_same_as_a_computed_bind(self):
        one, other = parse('hl.unbind("SUPER + " .. n)'), parse('o.bind("SUPER + " .. n, "x", "y")')
        self.assertNotEqual(one.unread[0].expression, other.unread[0].expression)

    def test_reads_bind_hold(self):
        binds = parse('o.bind_hold("F9", "Start", "rec start", "Stop", "rec stop")').binds["F9"]
        self.assertEqual(
            [(bind.description, bind.command) for bind in binds], [("Start", "rec start"), ("Stop", "rec stop")]
        )

    def test_a_computed_key_in_bind_hold_counts_once(self):
        parsed = parse('o.bind_hold("F" .. n, "Start", "a", "Stop", "b")')
        self.assertEqual((parsed.binds, len(parsed.unread)), ({}, 1))

    def test_press_and_release_on_one_chord_survive(self):
        parsed = parse('o.bind("F9", "Start", "a")\no.bind("F9", "Stop", "b", { release = true })')
        self.assertEqual([bind.description for bind in parsed.binds["F9"]], ["Start", "Stop"])

    def test_an_unbind_removes_the_binds_before_it(self):
        parsed = parse('o.bind("SUPER + A", "x", "y")\nhl.unbind("SUPER + A")')
        self.assertEqual(parsed.binds, {})

    def test_an_unbind_leaves_the_binds_after_it(self):
        self.assertIn("SUPER + A", parse('hl.unbind("SUPER + A")\no.bind("SUPER + A", "x", "y")').binds)

    def test_an_unbind_removes_press_and_release_together(self):
        self.assertEqual(parse('o.bind_hold("F9", "a", "b", "c", "d")\nhl.unbind("F9")').binds, {})

    def test_a_rebind_replaces_what_was_there(self):
        parsed = parse('o.bind("SUPER + A", "x", "y")\no.rebind("SUPER + A", "New", "z")')
        self.assertEqual([bind.description for bind in parsed.binds["SUPER + A"]], ["New"])

    def test_an_unbind_ignores_spaces_and_case(self):
        self.assertEqual(parse('o.bind("ALT + Alt_R", "x", "y")\nhl.unbind("alt+ALT_R")').binds, {})

    def test_an_unbind_goes_by_the_text_and_not_the_chord(self):
        # Hyprland's removeKeybind compares the text the bind was written with.
        for keys in ("CONTROL + A", "SHIFT + SUPER + A"):
            with self.subTest(keys):
                chord = impact.normalize_keys(keys)
                bound = {"CONTROL + A": "CTRL + A", "SHIFT + SUPER + A": "SUPER + SHIFT + A"}[keys]
                self.assertIn(chord, parse(f'o.bind("{bound}", "x", "y")\nhl.unbind("{keys}")').binds)

    def test_unbinding_all_removes_every_bind_so_far(self):
        parsed = parse('o.bind("SUPER + A", "x", "y")\nhl.unbind("all")\no.bind("SUPER + B", "x", "y")')
        self.assertEqual(list(parsed.binds), ["SUPER + B"])

    def test_only_lowercase_all_removes_every_bind(self):
        self.assertIn("SUPER + A", parse('o.bind("SUPER + A", "x", "y")\nhl.unbind("ALL")').binds)

    def test_every_modifier_spelling_is_the_same_key(self):
        for spelled, chord in (
            ("CONTROL + A", "CTRL + A"),
            ("MOD1 + A", "ALT + A"),
            ("WIN + A", "SUPER + A"),
            ("LOGO + A", "SUPER + A"),
            ("MOD4 + A", "SUPER + A"),
            ("META + A", "SUPER + A"),
        ):
            with self.subTest(spelled):
                self.assertEqual(impact.normalize_keys(spelled), chord)

    def test_every_modifier_sorts_ahead_of_the_key(self):
        self.assertEqual(impact.normalize_keys("MOD5 + CAPS + MOD3 + MOD2 + A"), "CAPS + MOD2 + MOD3 + MOD5 + A")

    def test_a_key_named_like_a_modifier_is_still_a_key(self):
        self.assertEqual(impact.normalize_keys("ALT + Alt_R"), "ALT + ALT_R")

    def test_reads_a_table_command_as_one_value(self):
        bind = parse('o.bind("SUPER + A", "x", { webapp = "https://a.example/?b,c", focus = true })').binds[
            "SUPER + A"
        ][0]
        self.assertEqual(bind.command, '{webapp="https://a.example/?b,c",focus=true}')

    def test_the_layout_of_a_table_command_does_not_matter(self):
        one = parse('o.bind("SUPER + A", "x", { webapp = "https://a.example" })').binds["SUPER + A"][0]
        other = parse('o.bind("SUPER + A", "x", {\n  webapp="https://a.example",\n})').binds["SUPER + A"][0]
        self.assertEqual(one.command, other.command)

    def test_a_string_in_a_table_keeps_its_spaces(self):
        bind = parse('o.bind("SUPER + A", "x", { tui = "a  b" })').binds["SUPER + A"][0]
        self.assertIn('"a  b"', bind.command)

    def test_reads_long_strings_as_literals(self):
        for text, command in (
            ("[[run it]]", "run it"),
            ("[[\nrun it]]", "run it"),
            ("""[[say "it's, fine"]]""", """say "it's, fine\""""),
            ("[==[a ]] b]==]", "a ]] b"),
        ):
            with self.subTest(text):
                bind = parse(f'o.bind("SUPER + A", "x", {text})').binds["SUPER + A"][0]
                self.assertEqual(bind.command, command)

    def test_reads_a_long_string_key(self):
        self.assertIn("SUPER + A", parse('o.bind([[SUPER + A]], "x", "y")').binds)

    def test_an_unclosed_long_string_is_not_a_literal(self):
        self.assertIsNone(impact.literal("[[run it"))

    def test_skips_block_comments_over_several_lines(self):
        for opened, closed in (("--[[", "]]"), ("--[==[", "]==]")):
            with self.subTest(opened):
                text = f'{opened}\no.bind("SUPER + A", "x", "y")\n{closed}\no.bind("SUPER + B", "x", "y")'
                self.assertEqual(list(parse(text).binds), ["SUPER + B"])

    def test_skips_block_comments_with_levels(self):
        self.assertEqual(parse('--[==[ ]] o.bind("SUPER + A", "x", "y") ]==]').binds, {})

    def test_a_long_string_may_hold_a_comment_marker(self):
        bind = parse('o.bind("SUPER + A", "x", [==[a -- b]==])').binds["SUPER + A"][0]
        self.assertEqual(bind.command, "a -- b")


class BindingHelpers(unittest.TestCase):
    def helpers(self, text):
        parsed = impact.Parsed()
        impact.parse_helpers(text, parsed, "default/hypr/helpers.lua")
        return parsed.helpers

    def test_names_a_helper_with_no_rule(self):
        self.assertEqual(
            self.helpers("function o.bind_foo(keys)\nend"), {"o.bind_foo": "default/hypr/helpers.lua"}
        )

    def test_finds_other_ways_to_define_a_helper(self):
        for text in (
            "o.bind_foo = function(keys) end",
            "o.bind_foo = local_bind",
            "function o:bind_foo(keys) end",
            "function o.keys.bind_foo(keys) end",
            "function o.keyBind(keys) end",
        ):
            with self.subTest(text):
                self.assertEqual(len(self.helpers(text)), 1)

    def test_every_helper_in_a_release_has_a_rule(self):
        text = """
        function o.bind(keys) end
        function o.rebind(keys) end
        function o.bind_toggle(keys) end
        function o.bind_hold(keys) end
        function o.preinstalled_bindings_enabled() end
        function o.launch(command) end
        """
        self.assertEqual(self.helpers(text), {})

    def test_tables_of_binds_are_not_helpers(self):
        self.assertEqual(self.helpers("o.bind_commands = {}\no.bind_expressions = {}\no.bind_commands[f] = c"), {})

    def test_a_helper_in_a_comment_is_not_a_helper(self):
        self.assertEqual(self.helpers("-- function o.bind_foo(keys)"), {})

    def test_an_unknown_helper_is_unknown_and_named(self):
        parsed = impact.Parsed()
        impact.parse_helpers("function o.bind_foo(keys) end", parsed, "default/hypr/helpers.lua")
        findings = impact.compare_bindings(impact.Parsed(), parsed, impact.Parsed())
        self.assertIn("o.bind_foo", titles(findings, "unknown")[0])
        self.assertEqual(findings[0].evidence, ["default/hypr/helpers.lua"])

    def test_a_helper_only_in_the_installed_tree_is_unknown(self):
        current = impact.Parsed()
        impact.parse_helpers("function o.bind_foo(keys) end", current, "default/hypr/helpers.lua")
        findings = impact.compare_bindings(current, impact.Parsed(), impact.Parsed())
        self.assertIn("o.bind_foo", titles(findings, "unknown")[0])

    def test_a_helper_in_both_versions_is_one_finding(self):
        current, target = impact.Parsed(), impact.Parsed()
        impact.parse_helpers("function o.bind_foo(keys) end", current, "default/hypr/helpers.lua")
        impact.parse_helpers("function o.bind_foo(keys) end", target, "default/hypr/helpers.lua")
        self.assertEqual(len(impact.compare_bindings(current, target, impact.Parsed())), 1)


class CompareBindings(unittest.TestCase):
    def test_flags_a_clash_with_a_new_default(self):
        findings = compare("", 'o.bind("SUPER + M", "Minimize", "min")', 'o.bind("SUPER + M", "Mail", "mail")')
        self.assertEqual(len(titles(findings, "attention")), 1)
        self.assertIn("clash", titles(findings, "attention")[0])
        self.assertEqual(findings[0].fix, 'Add hl.unbind("SUPER + M") above your binding on line 1 of ~/.config/hypr/bindings.lua, or choose another key.')

    def test_a_clash_names_the_files_behind_it(self):
        target, user = impact.Parsed(), impact.Parsed()
        impact.parse_lua('o.bind("SUPER + M", "Minimize", "min")', target, "default/hypr/tiling.lua")
        impact.parse_lua('o.bind("SUPER + M", "Mail", "mail")', user, "~/.config/hypr/bindings.lua")
        findings = impact.compare_bindings(impact.Parsed(), target, user)
        self.assertEqual(findings[0].evidence, ["default/hypr/tiling.lua", "~/.config/hypr/bindings.lua:1"])

    def test_an_unchanged_computed_key_is_a_note(self):
        computed = 'o.bind("SUPER + " .. n, "x", "y")'
        findings = compare(computed, computed)
        self.assertEqual(titles(findings, "unknown"), [])
        self.assertIn("1 computed key not compared.", titles(findings, "note")[0])

    def test_a_computed_call_in_both_versions_counts_once(self):
        computed = 'o.bind("SUPER + " .. n, "x", "y")\nhl.bind(key:upper(), act(), {})'
        self.assertIn("2 computed keys not compared.", titles(compare(computed, computed), "note")[0])

    def test_a_computed_key_may_change_file_and_action(self):
        current, target = impact.Parsed(), impact.Parsed()
        impact.parse_lua('o.bind("SUPER + " .. n, "x", "y")', current, "default/hypr/old.lua")
        impact.parse_lua('o.bind("SUPER + " .. n, "z", "w")', target, "default/hypr/new.lua")
        findings = impact.compare_bindings(current, target, impact.Parsed())
        self.assertEqual(titles(findings, "unknown"), [])
        self.assertEqual(findings[0].evidence, ["default/hypr/new.lua", "default/hypr/old.lua"])

    def test_a_changed_computed_key_is_unknown(self):
        findings = compare('o.bind("SUPER + " .. n, "x", "y")', 'o.bind("SUPER + ALT + " .. n, "x", "y")')
        self.assertEqual(len(titles(findings, "unknown")), 2)
        self.assertEqual(titles(findings, "note"), [])
        self.assertIn('"SUPER + ALT + "..n', titles(findings, "unknown")[1])

    def test_a_computed_key_that_is_a_name_is_called_a_variable(self):
        # 051: v4.6.0's dictation.lua binds a variable named key, and the title read
        # "The computed key key isn't the same in both versions".
        self.assertEqual(titles(compare("", 'hl.bind(key, "x", {})'), "unknown"), [
            "The key in the variable key isn't the same in both versions, so it wasn't compared."
        ])

    def test_a_computed_key_that_only_starts_with_a_name_reads_as_before(self):
        self.assertEqual(titles(compare("", 'hl.bind(key .. "x", "x", {})'), "unknown"), [
            "The computed key key..\"x\" isn't the same in both versions, so it wasn't compared."
        ])

    def test_a_new_computed_key_is_unknown(self):
        self.assertEqual(len(titles(compare("", 'o.bind("SUPER + " .. n, "x", "y")'), "unknown")), 1)

    def test_a_second_call_with_the_same_key_is_unknown(self):
        computed = 'o.bind("SUPER + " .. n, "x", "y")\n'
        findings = compare(computed, computed * 2)
        self.assertEqual(len(titles(findings, "unknown")), 1)
        self.assertIn("1 computed key not compared.", titles(findings, "note")[0])

    def test_a_computed_key_of_the_users_is_unknown(self):
        findings = compare("", "", 'o.bind("SUPER + " .. n, "x", "y")')
        self.assertEqual(titles(findings, "unknown"), ["1 computed key of yours wasn't compared."])

    def test_a_computed_unbind_of_the_users_is_unknown(self):
        self.assertEqual(len(titles(compare("", "", 'hl.unbind("SUPER + " .. n)'), "unknown")), 1)

    def test_a_computed_key_of_the_users_names_its_file(self):
        user = impact.Parsed()
        impact.parse_lua('o.bind("SUPER + " .. n, "x", "y")', user, "~/.config/hypr/bindings.lua")
        finding = impact.compare_bindings(impact.Parsed(), impact.Parsed(), user)[0]
        self.assertEqual(finding.evidence, ["~/.config/hypr/bindings.lua:1"])

    def test_a_press_and_release_moved_to_bind_hold_has_not_gone(self):
        current = """
        o.bind("F9", "Start dictation (push-to-talk)", "voxtype record start")
        o.bind("F9", "Stop dictation (push-to-talk)", "voxtype record stop", { release = true })
        """
        target = """
        o.bind_hold("F9", "Start dictation (push-to-talk)", "omarchy-dictation start",
          "Stop dictation (push-to-talk)", "omarchy-dictation stop")
        """
        self.assertEqual(compare(current, target), [])

    def test_a_clash_with_a_modifier_key(self):
        target = 'o.bind_hold("ALT + Alt_R", "Start", "a", "Stop", "b", { ignore_mods = true })'
        findings = compare("", target, 'o.bind("ALT + Alt_R", "Mine", "m")')
        self.assertIn("ALT + ALT_R", titles(findings, "attention")[0])
        self.assertIn("Start / Stop", titles(findings, "attention")[0])
        self.assertEqual(findings[0].fix, 'Add hl.unbind("ALT + Alt_R") above your binding on line 1 of ~/.config/hypr/bindings.lua, or choose another key.')

    def test_a_clash_across_modifier_spellings(self):
        findings = compare("", 'o.bind("CONTROL + A", "New", "n")', 'o.bind("CTRL + A", "Mine", "m")')
        self.assertEqual(len(titles(findings, "attention")), 1)

    def test_a_fix_spells_the_keys_the_way_the_default_does(self):
        findings = compare("", 'o.bind("CONTROL + A", "New", "n")', 'o.bind("CTRL + A", "Mine", "m")')
        self.assertEqual(findings[0].fix, 'Add hl.unbind("CONTROL + A") above your binding on line 1 of ~/.config/hypr/bindings.lua, or choose another key.')

    def test_a_fix_names_each_way_a_default_is_spelled(self):
        target = 'o.bind("CONTROL + A", "New", "n")\no.bind("CTRL + A", "Other", "o")'
        findings = compare("", target, 'o.bind("CTRL + A", "Mine", "m")')
        self.assertIn('hl.unbind("CONTROL + A") and hl.unbind("CTRL + A")', findings[0].fix)

    def test_an_unbind_spelled_differently_does_not_hide_a_clash(self):
        user = 'hl.unbind("CTRL + A")\no.bind("CTRL + A", "Mine", "m")'
        findings = compare("", 'o.bind("CONTROL + A", "New", "n")', user)
        self.assertEqual(len(titles(findings, "attention")), 1)

    def test_an_unbind_of_one_spelling_leaves_the_other_clashing(self):
        target = 'o.bind("CONTROL + A", "New", "n")\no.bind("CTRL + A", "Other", "o")'
        user = 'hl.unbind("CTRL + A")\no.bind("CTRL + A", "Mine", "m")'
        self.assertEqual(len(titles(compare("", target, user), "attention")), 1)

    def test_a_shortcut_that_was_never_turned_off_does_not_come_back(self):
        findings = compare(
            'o.bind("CTRL + Q", "Calc", "c")', 'o.bind("CTRL + W", "Calc", "c")', 'hl.unbind("CONTROL + Q")'
        )
        self.assertEqual(titles(findings, "attention"), [])

    def test_a_press_alone_is_not_a_press_and_release_pair(self):
        current = 'o.bind_hold("F9", "Start", "a", "Stop", "b")'
        findings = compare(current, 'o.bind("F9", "Start", "a")')
        self.assertIn('F9: "Start / Stop" -> "Start"', titles(findings, "note"))

    def test_a_press_that_becomes_a_press_and_release_pair_is_a_change(self):
        findings = compare('o.bind("F9", "Start", "a")', 'o.bind_hold("F9", "Start", "a", "Stop", "b")')
        self.assertIn('F9: "Start" -> "Start / Stop"', titles(findings, "note"))

    def test_a_removed_default_you_turned_off_is_not_listed_as_removed(self):
        findings = compare('o.bind("SUPER + Q", "Calc", "c")', "", 'hl.unbind("SUPER + Q")')
        self.assertEqual(titles(findings, "note"), ["SUPER + Q: your unbind does nothing now"])
        self.assertEqual([f.detail for f in findings if f.level == "note"], ['The default it turned off, "Calc", is gone.'])

    def test_no_replaces_note_on_a_chord_you_did_not_turn_off(self):
        findings = compare(
            'o.bind("CTRL + A", "Old", "o")',
            'o.bind("CONTROL + A", "New", "n")',
            'hl.unbind("CTRL + A")\no.bind("CTRL + A", "Mine", "m")',
        )
        self.assertEqual(len(titles(findings, "attention")), 1)
        self.assertEqual(titles(findings, "note"), [])

    def test_a_default_that_unbinds_its_own_key_is_gone(self):
        findings = compare('o.bind("SUPER + Q", "Calc", "c")', 'o.bind("SUPER + Q", "Calc", "c")\nhl.unbind("SUPER + Q")')
        self.assertIn("1 default shortcut removed.", titles(findings, "note"))
        self.assertIn(["SUPER + Q: Calc"], [f.items for f in findings])

    def test_a_default_rebind_is_a_new_action(self):
        target = 'o.bind("SUPER + Q", "Calc", "c")\no.rebind("SUPER + Q", "Quit", "q")'
        findings = compare('o.bind("SUPER + Q", "Calc", "c")', target)
        self.assertIn('SUPER + Q: "Calc" -> "Quit"', titles(findings, "note"))

    def test_no_clash_when_the_user_unbinds_first(self):
        user = 'hl.unbind("SUPER + M")\no.bind("SUPER + M", "Mail", "mail")'
        findings = compare("", 'o.bind("SUPER + M", "Minimize", "min")', user)
        self.assertEqual(titles(findings, "attention"), [])

    # v4.6.1 binds both sides of a switch this way, in default/hypr/bindings/utilities.lua.
    SWITCH = 'o.bind("switch:on:gpio-keys", nil, "omarchy-system-lid-close", { locked = true })'

    def test_a_new_default_on_a_switch_is_not_a_new_shortcut(self):
        findings = compare("", self.SWITCH + '\no.bind("SUPER + N", "Notes", "notes")')
        [listed] = [finding for finding in findings if finding.group == "New default shortcuts"]
        self.assertEqual(listed.items, ["SUPER + N: Notes"])
        self.assertEqual(listed.title, "1 new default shortcut.")

    def test_a_new_default_on_a_switch_you_bound_is_a_clash(self):
        findings = compare("", self.SWITCH, 'o.bind("switch:on:gpio-keys", "Lock", "lock-it")')
        [clash] = titles(findings, "attention")
        self.assertIn("SWITCH:ON:GPIO-KEYS", clash)
        self.assertIn("clash", clash)

    def test_no_clash_when_the_default_is_unchanged(self):
        same = 'o.bind("SUPER + M", "Minimize", "min")'
        self.assertEqual(titles(compare(same, same, 'o.bind("SUPER + M", "Mail", "mail")'), "attention"), [])

    def test_reports_a_moved_shortcut(self):
        findings = compare('o.bind("SUPER + Q", "Calc", "c")', 'o.bind("SUPER + SHIFT + Q", "Calc", "c")')
        self.assertIn('Calc: SUPER + Q -> SUPER + SHIFT + Q', titles(findings, "note"))

    def test_a_move_names_the_default_it_replaces(self):
        findings = compare(
            'o.bind("SUPER + A", "Calc", "c")\no.bind("SUPER + B", "Night", "n")',
            'o.bind("SUPER + B", "Calc", "c")',
        )
        self.assertEqual(titles(findings, "note")[0], "Calc: SUPER + A -> SUPER + B")
        self.assertEqual(next(f.detail for f in findings if f.level == "note"), 'Replaces "Night".')
        # The move tells it, so nothing else does.
        self.assertEqual(len(titles(findings, "note")), 1)

    def test_a_move_names_what_takes_its_place(self):
        findings = compare('o.bind("SUPER + A", "Calc", "c")', 'o.bind("SUPER + B", "Calc", "c")\no.bind("SUPER + A", "Fresh", "f")')
        self.assertEqual(titles(findings, "note")[0], "Calc: SUPER + A -> SUPER + B")
        self.assertEqual(next(f.detail for f in findings if f.level == "note"), 'SUPER + A is now "Fresh".')
        self.assertEqual(len(titles(findings, "note")), 1)

    def test_a_merged_move_names_every_file_behind_it(self):
        current, target = impact.Parsed(), impact.Parsed()
        impact.parse_lua('o.bind("SUPER + A", "Calc", "c")', current, "old-a.lua")
        impact.parse_lua('o.bind("SUPER + B", "Night", "n")', current, "old-b.lua")
        impact.parse_lua('o.bind("SUPER + B", "Calc", "c")', target, "new-b.lua")
        impact.parse_lua('o.bind("SUPER + A", "Fresh", "f")', target, "new-a.lua")
        finding = impact.compare_bindings(current, target, impact.Parsed())[0]
        self.assertEqual(finding.evidence, ["new-a.lua", "new-b.lua", "old-a.lua", "old-b.lua"])

    def test_two_keys_that_swap_are_two_moves_and_nothing_else(self):
        findings = compare(
            'o.bind("SUPER + A", "Calc", "c")\no.bind("SUPER + B", "Night", "n")',
            'o.bind("SUPER + B", "Calc", "c")\no.bind("SUPER + A", "Night", "n")',
        )
        self.assertEqual(titles(findings, "note"), [
            'Calc: SUPER + A -> SUPER + B',
            'Night: SUPER + B -> SUPER + A',
        ])

    def test_a_default_that_moved_on_isnt_replaced(self):
        findings = compare(
            'o.bind("SUPER + A", "Calc", "c")\no.bind("SUPER + B", "Night", "n")',
            'o.bind("SUPER + B", "Calc", "c")\no.bind("SUPER + C", "Night", "n")',
        )
        self.assertEqual(titles(findings, "note"), [
            'Calc: SUPER + A -> SUPER + B',
            'Night: SUPER + B -> SUPER + C',
        ])

    def test_a_move_onto_your_key_says_nothing_about_the_old_default(self):
        findings = compare(
            'o.bind("SUPER + A", "Calc", "c")\no.bind("SUPER + B", "Night", "n")',
            'o.bind("SUPER + B", "Calc", "c")',
            'o.bind("SUPER + B", "Mine", "m")',
        )
        self.assertIn('Calc: SUPER + A -> SUPER + B', titles(findings, "note"))

    def test_a_turned_off_shortcut_that_moves_comes_back(self):
        findings = compare(
            'o.bind("SUPER + Q", "Calc", "c")',
            'o.bind("SUPER + SHIFT + Q", "Calc", "c")',
            'hl.unbind("SUPER + Q")',
        )
        self.assertIn("comes back", titles(findings, "attention")[0])

    def test_unbinding_both_ends_of_a_move_keeps_it_off(self):
        findings = compare(
            'o.bind("SUPER + Q", "Calc", "c")',
            'o.bind("SUPER + SHIFT + Q", "Calc", "c")',
            'hl.unbind("SUPER + Q")\nhl.unbind("SUPER + SHIFT + Q")',
        )
        self.assertEqual(titles(findings, "attention"), [])
        self.assertEqual(titles(findings, "note"), ['Calc: SUPER + Q -> SUPER + SHIFT + Q'])

    def test_a_shortcut_comes_back_when_its_new_keys_are_unbound_in_another_spelling(self):
        findings = compare(
            'o.bind("SUPER + Q", "Calc", "c")',
            'o.bind("SUPER + SHIFT + Q", "Calc", "c")',
            'hl.unbind("SUPER + Q")\nhl.unbind("SHIFT + SUPER + Q")',
        )
        self.assertIn("comes back", titles(findings, "attention")[0])

    def test_the_moved_fix_spells_the_keys_the_way_the_default_does(self):
        findings = compare(
            'o.bind("CTRL + Q", "Calc", "c")', 'o.bind("CONTROL + W", "Calc", "c")', 'hl.unbind("CTRL + Q")'
        )
        self.assertEqual(findings[0].fix, 'Add hl.unbind("CONTROL + W") too.')

    def test_a_shortcut_that_comes_back_names_the_files_behind_it(self):
        current, target, user = impact.Parsed(), impact.Parsed(), impact.Parsed()
        impact.parse_lua('o.bind("SUPER + Q", "Calc", "c")', current, "default/hypr/old.lua")
        impact.parse_lua('o.bind("SUPER + SHIFT + Q", "Calc", "c")', target, "default/hypr/new.lua")
        impact.parse_lua('hl.unbind("SUPER + Q")', user, "~/.config/hypr/bindings.lua")
        finding = impact.compare_bindings(current, target, user)[0]
        self.assertEqual(
            finding.evidence, ["~/.config/hypr/bindings.lua", "default/hypr/new.lua", "default/hypr/old.lua"]
        )

    def test_every_note_names_the_files_behind_it(self):
        current, target, user = impact.Parsed(), impact.Parsed(), impact.Parsed()
        old, new, mine = "default/hypr/old.lua", "default/hypr/new.lua", "~/.config/hypr/bindings.lua"
        impact.parse_lua(
            """
            o.bind("SUPER + A", "Calc", "c")
            o.bind("SUPER + N", "Night", "n")
            o.bind("SUPER + G", "Gone", "g")
            o.bind("SUPER + U", "Unbound", "u")
            o.bind("SUPER + R", "Old", "r")
            """,
            current,
            old,
        )
        impact.parse_lua(
            """
            o.bind("SUPER + B", "Calc", "c")
            o.bind("SUPER + N", "Network", "w")
            o.bind("SUPER + F", "Fresh", "f")
            o.bind("SUPER + R", "Newer", "q")
            """,
            target,
            new,
        )
        impact.parse_lua(
            'hl.unbind("SUPER + U")\nhl.unbind("SUPER + R")\no.bind("SUPER + R", "Mine", "m")', user, mine
        )
        findings = impact.compare_bindings(current, target, user)
        self.assertEqual(
            [finding.evidence for finding in findings],
            [[new, f"{mine}:3"], [mine, old], [new, old], [new, old], [new], [old]],
        )

    def test_computed_keys_name_their_files_once(self):
        current, target = impact.Parsed(), impact.Parsed()
        computed = 'o.bind("SUPER + " .. n, "x", "y")'
        impact.parse_lua(computed, current, "default/hypr/tiling.lua")
        impact.parse_lua(computed, target, "default/hypr/tiling.lua")
        finding = impact.compare_bindings(current, target, impact.Parsed())[0]
        self.assertEqual(finding.evidence, ["default/hypr/tiling.lua"])

    def test_reports_a_shortcut_taken_over_by_another_action(self):
        findings = compare('o.bind("SUPER + N", "Night", "n")', 'o.bind("SUPER + N", "Network", "w")')
        self.assertIn('SUPER + N: "Night" -> "Network"', titles(findings, "note"))

    def test_reworded_description_with_the_same_command_is_not_a_change(self):
        self.assertEqual(compare('o.bind("SUPER + N", "Old", "n")', 'o.bind("SUPER + N", "New", "n")'), [])


SECRET = "fictional-secret"
# Calls of yours on SUPER + M that gave their command away before 061: with no
# description, with an empty one, never closed, and with a quote missing.
UNDESCRIBED = (
    f'hl.bind("SUPER + M", hl.dsp.exec_cmd("run {SECRET}"))',
    f'o.bind("SUPER + M", "", "run {SECRET}")',
)
# What may change o or hl before a binding. 065 is where each comes from.
CHANGED = (
    "local x = o x.bind = f", 'rawset(o, "bind", f)', "_G.o.bind = f", '_G["o"] = f', "f(o)", "setmetatable(o, f)", "local t = {o}",
    'load("o.bind = f")()', "local _ENV = f", "local x = hl",
    "local o = mine", "o = mine", "local hl = mine", "a, o = 1, f", "local function f(o) end", "local function f(hl) end",
    "for o in f do end", "function o() end", "local function hl() end", 'o["bind"] = f', 'o["launch"]("x")', "o.bind = f", "o.launch = f",
    "o.mine = f", "hl.bind = f", "hl.dsp = f", "hl.dsp.exec_cmd = f", "function hl.mine() end", "function hl.dsp.exec_cmd() end",
    "function o.launch() end", "function o.x.y() end", "function o:mine() end", "o:go()", "o.x.y()", "local x = o.bind", "f(hl.dsp)",
    "hl.dsp()", "go(function() return o end)", "local x = { o = 1 }", 'require("mine")', 'dofile("x")', 'loadfile("x")()', "loadstring(x)()",
    "getmetatable(x).y = f", "setfenv(1, f)", "getfenv().x = f", "debug.setlocal(1, 1, f)", "goto on ::on::", 'package.loaded["_G"].o = f',
)
_R = f'"run {SECRET}"'
# Every form that showed a command in 0.3.16.
LEAKED = (
    *(f'hl.bind("SUPER + M", f, {options.replace("R", _R)})' for options in (
        "{ x = { description = R } }", "{ on = function() y({ description = R }) end }", "make({ description = R })",
        "x or { description = R }", "{ description = R }.y", '{ description = R, description = "Mine" }',
        '{ description = R, ["description"] = "Mine" }', "{ description = R .. x }", '{ description = R and "Mine" }',
        "{ description = R == x }", "{ description = R:sub(1, 0) }",
    )),
    *(f'{before}\nhl.bind("SUPER + M", f, {{ description = {_R} }})' for before in ("local hl = mine", "function hl.bind() end")),
    *(f'o.bind("SUPER + M", {_R}, {command})' for command in (
        "{ launch = x }", "{ launch = f() }", "{ launch = (nil) }", "{ launch = true }", '{ launch = "" }', "{ menu = {} }",
        '{ launch = "a" and nil }', '{ launch = "a", launch = nil }', '{ launch = "a", ["launch"] = nil }', '""', 'hl.dsp.a("a") .. x',
        '"a", "b", "c"',
    )),
    f'o.bind("SUPER + M", {_R}, "a").x("b")',
    *(f'{before}\no.bind("SUPER + M", {_R}, "a")' for before in CHANGED[:10]),
)
UNREADABLE = (
    f'o.bind("SUPER + M", "Mine", "run {SECRET}"',
    f'o.bind("SUPER + M, "Mine", "run {SECRET}")',
)


class YourCommands(unittest.TestCase):
    """061: no finding quotes the command of a binding of yours, as it can hold a password."""

    DEFAULTS = 'o.bind("SUPER + M", "Minimize", "min")\no.bind("SUPER + J", "Other", "other")\n'

    def found(self, user):
        findings = compare("", self.DEFAULTS, user)
        self.assertNotIn(SECRET, json.dumps([finding.data() for finding in findings]), user)
        return findings

    def clash(self, user):
        [finding] = [finding for finding in self.found(user) if finding.level == "attention"]
        return finding

    def test_a_clash_never_quotes_a_command(self):
        for call in UNDESCRIBED:
            with self.subTest(call):
                finding = self.clash("-- mine\n" + call)
                self.assertEqual(finding.title, 'SUPER + M: your binding without a description will clash with the '
                                                'new default "Minimize".')
                self.assertEqual(finding.fix, 'Add hl.unbind("SUPER + M") above your binding on line 2 of '
                                              '~/.config/hypr/bindings.lua, or choose another key.')
                self.assertEqual(finding.evidence, ["", "~/.config/hypr/bindings.lua:2"])

    def test_a_key_with_several_binds_keeps_the_descriptions_there_are(self):
        user = f'o.bind("SUPER + M", "Music", "play")\n\no.bind("SUPER + M", nil, "run {SECRET}")\n'
        finding = self.clash(user)
        self.assertIn('your "Music" and your binding without a description will clash', finding.title)
        self.assertIn("above your bindings on lines 1 and 3 of ~/.config/hypr/bindings.lua,", finding.fix)
        self.assertEqual(finding.evidence[1:], ["~/.config/hypr/bindings.lua:1", "~/.config/hypr/bindings.lua:3"])
        title = self.clash(f'hl.bind("SUPER + M", x("{SECRET}"))\n' * 2).title
        self.assertIn("SUPER + M: your 2 bindings without a description will clash", title)

    def test_the_id_doesnt_change_with_the_line_or_the_command(self):
        first = self.clash(UNDESCRIBED[0])
        moved = self.clash('o.bind("SUPER + F12", "Notes", "notes")\n' + UNDESCRIBED[0].replace("run", "start"))
        self.assertEqual(first.id, moved.id)
        self.assertNotEqual(first.fix, moved.fix)

    def test_the_line_is_the_files_own(self):
        # Comments are left out before the calls are read, over several lines too.
        user = '--[[ one\ntwo\n]]\n-- four\nlocal s = [[\nsix]]\no.bind(\n  "SUPER + M", "Mine", "x")'
        self.assertEqual(self.clash(user).evidence[1:], ["~/.config/hypr/bindings.lua:7"])

    def test_a_call_that_cant_be_read_is_named_by_its_line(self):
        for call in UNREADABLE:
            for after in ("", '\no.bind("SUPER + J", "Mine", "x")\n', '\no.bind("SUPER + J, "Mine", "x")\n'):
                with self.subTest(call, after=after):
                    found = self.found('hl.unbind("SUPER + M")\n' + call + after)
                    [finding] = [finding for finding in found if finding.level == "unknown"]
                    self.assertEqual(finding.title, "Part of ~/.config/hypr/bindings.lua couldn't be read, so any binding "
                                                    "there wasn't compared.")
                    self.assertEqual(finding.evidence, ["~/.config/hypr/bindings.lua:2"])
                    self.assertEqual(finding.fix, "Look for a missing quote or bracket from line 2 of "
                                                  "~/.config/hypr/bindings.lua on, and run this again.")

    def test_what_hides_the_calls_after_it_is_unknown_and_never_clear(self):
        before = 'o.bind("SUPER + N", "B", "c")\n'
        after = '\no.bind("SUPER + M", "Mine", "x")\n'
        for opened in ('local x = "abc', "local x = 'abc", "local x = [[abc", "local x = [==[abc ]]", "--[[ abc", "--[==[ abc ]]"):
            for first, line in (("", 1), (before, 2)):
                for rest in (after, after * 2, ""):
                    with self.subTest(opened, first=first, rest=rest):
                        user = first + opened + rest
                        [finding] = [finding for finding in self.found(user) if finding.level == "unknown"]
                        self.assertEqual(finding.evidence, [f"~/.config/hypr/bindings.lua:{line}"])
                        self.assertEqual(list(parse(user).binds), ["SUPER + N"] if first else [])
                        # The defaults alike, where what is the same in both versions is a note.
                        defaults = self.DEFAULTS + opened + rest
                        self.assertEqual(len(titles(compare(self.DEFAULTS, defaults), "unknown")), 1)
                        self.assertEqual(titles(compare(defaults, defaults), "unknown"), [])

    def test_a_string_or_comment_that_ends_hides_nothing(self):
        for text in ('local x = "a\\"b"', "local x = 'it\\'s'", 'local x = ""', "local x = [[]]", "local x = [[a\nb]]",
                     "local x = [==[a ]] b]==]", "--[[ a\nb ]]", "--[==[ a ]] b ]==]", "-- it's", "---[[ a"):
            with self.subTest(text):
                parsed = parse(f'{text}\no.bind("SUPER + M", "Mine", "x")')
                self.assertEqual((list(parsed.binds), parsed.unread), (["SUPER + M"], []))

    def test_a_computed_key_is_named_by_its_line_alone(self):
        calls = (
            f'o.bind("SUPER + " .. n, "", "run {SECRET}")',
            # An expression that holds the command.
            f'o.bind(table.unpack({{ "SUPER + M", "Mine", "run {SECRET}" }}))',
            f'hl.bind(key(hl.dsp.exec_cmd("run {SECRET}")), "x")',
            f'hl.unbind(key("run {SECRET}"))',
            # A quote missing, in a call that closes all the same.
            f'o.bind("SUPER + M, "Mine", "a; {SECRET}) b)", "c, d, e)',
        )
        for call in calls:
            with self.subTest(call):
                [finding] = [finding for finding in self.found("\n" + call) if finding.level == "unknown"]
                self.assertEqual(finding.title, "1 computed key of yours wasn't compared.")
                self.assertEqual(finding.evidence, ["~/.config/hypr/bindings.lua:2"])
                self.assertEqual(finding.fix, "Check what key line 2 of ~/.config/hypr/bindings.lua binds.")
        [finding] = [finding for finding in self.found("\n".join(calls[:3])) if finding.level == "unknown"]
        self.assertEqual(finding.title, "3 computed keys of yours weren't compared.")
        self.assertEqual(finding.fix, "Check what keys lines 1, 2 and 3 of ~/.config/hypr/bindings.lua bind.")

    def test_what_may_not_be_a_description_isnt_shown_as_one(self):
        for call in (
            # The description left out, so the command is where it goes.
            f'o.bind("SUPER + M", "run {SECRET}")',
            f'o.bind_hold("SUPER + M", "run {SECRET}", "Off", "end {SECRET}")',
            # Options where the command goes. A key this tool doesn't know counts as one too.
            f'o.bind("SUPER + M", "run {SECRET}", {{ locked = true }})',
            f'o.bind("SUPER + M", "run {SECRET}", {{ note = "launch = 1", nested = {{ launch = "x" }} }})',
            f'o.bind("SUPER + M", "run {SECRET}", {{}})',
            f'o.bind("SUPER + M", "run {SECRET}", locked = true)',
            f'o.rebind("META + M", "run {SECRET}", {{ release = true }})',
            f'o.bind_toggle("SUPER + M", "{SECRET}", {{ locked = true }})',
            f'o.bind_hold("SUPER + M", "run {SECRET}", "Off", "end {SECRET}", {{ ignore_mods = true }})',
            # hl.bind takes its description from its options, not from a command that says description.
            f'hl.bind("SUPER + M", "Mine", "notify description=\'{SECRET}\'")',
        ):
            with self.subTest(call):
                self.assertIn("without a description", self.clash(call).title)

    def test_every_table_omarchy_takes_as_a_command_keeps_its_description(self):
        for table in ('{ omarchy = "x" }', '{ menu = "x" }', '{ panel = "x" }', '{ panel_at = "right:1" }', '{ audio = "x" }',
                      '{ brightness = "raise" }', '{ ipc = "a.b" }', '{ focus = "x", launch = "x" }', '{ launch = "x" }',
                      '{\n  focus = true,\n  webapp="x",\n}', '{ tui = "x" }'):
            with self.subTest(table):
                self.assertIn('your "Mine" will clash', self.clash(f'o.bind("SUPER + M", "Mine", {table})').title)

    # What each command of a call can be for its description to be shown, with what the file has before the call.
    # First the ones that are text, which a toggle takes.
    TEXT = (
        ("", '"x"'), ("", "'x'"), ("", "[[x]]"), ("", '"x " .. y'), ("", 'y .. " x " .. 1'), ("", '"" .. "x"'),
        ("", 'os.getenv("HOME") .. "/x"'), ("", 'o.launch("x") .. " y"'),
        ('local cmd = "x"', "cmd"), ("cmd = 'x'", "cmd"), ("local cmd <const> = [[x]];", "cmd"),
        ('local cmd = "x " .. y\nlocal z = 1', "cmd"), ('local y = "x"\nlocal cmd = y .. " z"', "cmd"),
        ('local y = "x"', 'y .. " z"'),
        # Used elsewhere, but never set.
        ('local cmd = "x"\nprint(cmd, 1)\ngo(1, cmd)\nlocal z = cmd .. "z"\nt.cmd = 1', "cmd"),
        ('local cmd = "x" -- cmd = opts\nlocal s = "cmd = opts"', "cmd"),
        ("function o.mine() end", '"x"'), ("function o.mine(a, b) o.launch(a) end", '"x"'), ("t.o = 1 t.hl = f", '"x"'),
        ('-- load(o)\nlocal s = "load(o)"', '"x"'), ("a = b", '"x"'), ("f(1);", '"x"'), ("f { 1 }", '"x"'),
        ("local a = true", '"x"'), ("a = 1", '"x"'), ("if a then b() else c() end", '"x"'), ("os.remove(a)", 'os.getenv("A") .. "x"'),
    )
    OTHER = (
        ("", '{ launch = "x" }'), ("", '{ focus = "x", launch = "x " .. y }'), ("", '{ focus = f(), webapp = "x"; }'),
        ("", "function() go(1, 2) end"),
        ("", "function(a, b) local c, d = 1, 2 if a then for i, j in b do go() end end end"),
        ("", 'hl.dsp.exec_cmd("x")'), ("", 'hl.dsp.window.move({ x = 1, y = 2 })'), ("", 'o.launch("x")'),
        ("", 'o.launch_webapp_sole("X", "https://x.invalid")'), ("", "o.launch_terminal()"), ("", 'o.notify("x")'),
        ('local cmd = { launch = "x" }', "cmd"), ("local cmd = function() local a, b = 1, 2 end", "cmd"),
        ("local function cmd() go() end", "cmd"), ("function cmd(a) if a then go() end end", "cmd"),
        ('local cmd = hl.dsp.exec_cmd("x")', "cmd"), ('local cmd = o.launch("x")', "cmd"),
        ('local cmd = { launch = "x" }\no.bind("F1", "A", cmd)', "cmd"), ("function o.mine() end", 'o.launch("x")'),
    )
    # What may be options, so the description may be the command.
    UNSURE = (
        ("", "opts"), ("", "opts()"), ("", "opts.x"), ("", 'opts["x"]'), ("", "t:opts()"), ("", "(opts)"), ("", "..."), ("", "1"),
        ("", "true"), ("", "nil"), ("", "{}"), ("", "{ locked = true }"), ("", "{ launch = nil, locked = true }"),
        ("", "{ launch = false }"), ("", '{ "x", launch = "x" }'), ("", '{ [1] = "x", launch = "x" }'), ("", '{ launch = "x", menu = "x" }'),
        ("", '{ launch = "x" } .. "x"'), ("", '{ launch = "x" }.y'), ("", '{ x = { launch = "x" } }'), ("", "{ focus = 'x' }"),
        ("", '{ on = function() return 1, launch == 2 end }'), ("", '"x" and opts'), ("", 'opts or "x"'), ("", '"x" == y'),
        ("", 'not "x"'), ("", 'a .. b == c'), ("", 'hl.dsp.exec_cmd("x") and opts'), ("", 'o.launch("x").opts'),
        ("", "hl.dsp.exec_cmd"), ("", "o.launch"), ("", 'o.launch_on_start("x")'), ("", "o.region()"), ("", "hl.opts()"),
        ("", "my.hl.dsp.opts()"), ("", "function() go()"), ("", "function() go() end .. 'x'"),
        # Nothing to run, or a join that may be nothing or not text.
        ("", "''"), ("", "[[]]"), ("", '" "'), ("", '"\\z  "'), ("", '"\\n"'), ("", '"" .. ""'), ("", "a .. b"), ("", '"x" .. f()'), ("", '"x" .. (y or "z")'),
        ("", '"x" .. t.y'), ("", '"x" .. ...'), ("", '"x" .. 1 + 2'), ("", '"x" .. #y'), ("", '"x" ..'), ("", 'hl.dsp.a("a") .. "x"'),
        ('local y = hl.dsp.a("a")', '"x" .. y'), ("local y = f()", '"x" .. y'), ("local y", '"x" .. y'), ("os.getenv = f", 'os.getenv("A") .. "x"'),
        ("f(os)", 'os.getenv("A") .. "x"'), ("local os = f", 'os.getenv("A") .. "x"'), ("function os.getenv() end", 'os.getenv("A") .. "x"'),
        ("local opts = { locked = true }", "opts"), ("opts = { locked = true }", "opts"), ("local opts = make()", "opts"),
        ("local opts", "opts"), ('local cmd = "x"\nlocal opts = cmd', "opts"), ("local opts = nil", "opts"), ('local opts = ""', "opts"),
        # Set twice, or where it may not run.
        ('local opts = "x"\nopts = { locked = true }', "opts"), ('local opts = "x"\na, opts = 1, {}', "opts"),
        ('local opts = "x"\nopts, a = {}, 1', "opts"), ('local opts = "x"\nlocal opts <const> = {}', "opts"),
        ('local opts = "x"\ndo local <const> opts go() end', "opts"),
        ('local opts = "x"\nfunction reset() opts = {} end', "opts"), ('local opts = "x"\nf(function() a, opts = 1, {} end)', "opts"),
        ('if a then opts = "x" end', "opts"), ('function f() opts = "x" end', "opts"), ('do local opts = "x" end', "opts"),
        ('while a do opts = "x" end', "opts"), ('repeat local opts = "x" until a', "opts"), ('f({ opts = "x" })', "opts"),
        ('f(function() opts = "x" end)', "opts"),
        # Another variable of that name.
        ('local opts = "x"\nlocal function f(opts) go() end', "opts"), ('local opts = "x"\nlocal f = function(a, opts) end', "opts"),
        ('local opts = "x"\nfor opts = 1, 2 do go() end', "opts"), ('local opts = "x"\nfor a, opts in b do go() end', "opts"),
        ('local opts = "x"\nlocal function opts() end', "opts"), ('local opts = "x"\nfunction t.f(opts) end', "opts"),
        ('local opts = "x"\nfor--[[ ]]opts = 1, 2 do end', "opts"),
        # A field of that name, or the name where nothing is read.
        ('t.opts = "x"', "opts"), ('local opts = "x"', "opts.y"), ('local opts = "x"', "t.opts"), ('-- opts = "x"', "opts"),
        ("local s = 'opts = \"x\"'", "opts"), ('--[[\nlocal opts = "x"\n]]', "opts"),
        # A value that goes on, or that something else can change.
        ('local opts = "x"\nand { locked = true }', "opts"), ('local opts = o.launch("x")\n.opts', "opts"),
        ('local opts = "x", 1', "opts"), ('local a, opts = "x", {}', "opts"), ("local opts = { launch = f() }", "opts"),
        ('local opts = { launch = "x" }\nopts.launch = nil', "opts"), ('local opts = { launch = "x" }\nstrip(opts)', "opts"),
        ('local opts = { launch = "x" }\nlocal alias = opts', "opts"), ('local opts = "x"\nif a then opts:go() end', "opts"),
        # A file whose brackets or blocks don't match, so what is in what isn't known.
        ("f(]", '"x"'), ("if a then", '"x"'), ("end", '"x"'),
        # Lua skips the first line here.
        ('# a local opts = "x"', "opts"), ('\ufeff# a local opts = "x"', "opts"),
        # o or hl may not be Omarchy's or Hyprland's.
        *((before, '"x"') for before in CHANGED),
        ("function o.{call}(keys, command, name) end", '"x"'), ("o.{call} = f", '"x"'),
    )
    # A rebind turns off the key as it is written, so only another spelling of it clashes.
    CALLS = (("bind", "SUPER", ""), ("rebind", "META", ""), ("bind_toggle", "SUPER", ""), ("bind_hold", "SUPER", ', "Off", "off"'))

    def unnamed(self, user):
        """The titles for a binding of yours with a secret, checked to name no description, and to say something."""
        shown = [finding.title for finding in self.found(user)]
        self.assertFalse([title for title in shown if 'your "' in title])
        self.assertTrue([title for title in shown if "without a description" in title or "couldn't be read" in title])

    def test_a_plain_binding_shows_its_description(self):
        for before, command in (*self.TEXT, *self.OTHER):
            for call, modifier, rest in self.CALLS:
                if call == "bind_toggle" and (before, command) in self.OTHER:
                    # "omarchy-toggle-" can only join text.
                    self.unnamed(f'{before}\no.bind_toggle("SUPER + M", "run {SECRET}", {command})')
                    continue
                for options in ("", ", { locked = true, repeating = f() }", ", opts", ", nil"):
                    user = f'{before}\no.{call}("{modifier} + M", "Mine", {command}{rest}{options})\nlocal z = 1'
                    with self.subTest(user):
                        self.assertIn('your "Mine', titles(self.found(user), "attention")[0])
        for options in ('{ description = "Mine" }', '{ locked = true, description = "Mine" }', "{ description = 'Mine'; on = f(1, 2) }",
                        '{ description = "Mine", x = { description = "no" } }'):
            for command in ("opts", "{}", "opts()", '"x"', "function() return 1, 2 end", 'hl.dsp.exec_cmd("x")'):
                with self.subTest(options, command=command):
                    self.assertIn('your "Mine"', self.clash(f'hl.bind("SUPER + M", {command}, {options})').title)
        for call in ('if a then\n  {}\nend', "local function f()\n  {}\nend", "do {} end", "{};", "{} {}"):
            with self.subTest(call):
                user = call.replace("{}", 'o.bind("SUPER + M", "Mine", "x")')
                self.assertIn('your "Mine', self.clash(user).title)

    def test_a_command_never_shows_when_what_follows_it_may_not_be_one(self):
        for before, command in self.UNSURE:
            for call, modifier, rest in self.CALLS:
                user = f'{before.replace("{call}", call)}\no.{call}("{modifier} + M", "run {SECRET}", {command}{rest})'
                with self.subTest(user):
                    self.unnamed(user)
        for release in ("opts", "{ locked = true }", "opts()", ""):
            with self.subTest(release):
                self.found(f'o.bind_hold("SUPER + M", "run {SECRET}", "Off", "end {SECRET}", {release})')
                self.found(f'o.bind_hold("SUPER + M", "On", "x", "end {SECRET}", {release})')

    def test_every_form_that_showed_a_command_before_the_closed_rule_is_named_by_its_line(self):
        for user in LEAKED:
            with self.subTest(user):
                self.unnamed(user)
                self.assertRegex(self.clash("-- mine\n" + user).fix, r"on line \d of ~/.config/hypr/bindings.lua")

    def test_a_call_that_isnt_a_plain_statement_shows_nothing(self):
        call = f'o.bind("SUPER + M", "run {SECRET}", "a")'
        for user in (f"local x = {call}", f"return {call}", f"f({call})", f"local t = {{ {call} }}", f"x = y or {call}", f"{call} .. 'x'",
                     f"{call}:go()", f"{call}\n(f)(1)", f"{call} == 1", f"if {call} then end", f"repeat until {call}", f"{call}, 1",
                     f"{call} 'x'", f"not {call}", f"x[{call}] = 1", f"local x <const> {call}",
                     # The rest of the file can't be read, so what it sets isn't known.
                     f'{call}\nlocal x = "abc', f"{call}\n--[[ abc", f"{call}\nlocal x = [[abc",
                     # More or other arguments than it takes.
                     f'o.bind("SUPER + M", "run {SECRET}", "a", "b")', f'o.bind("SUPER + M", "run {SECRET}", "a", f())',
                     f'o.bind("SUPER + M", "run {SECRET}", "a", {{}}, 1)', f'o.bind("SUPER + M", "run {SECRET}", "a", {{}}.x)',
                     f'o.bind("SUPER + M", "run {SECRET}", "a", opts, opts)', f'o.bind("SUPER + M", "run {SECRET}", "a", {{}}, nil)',
                     f'o.bind("SUPER + M", "run {SECRET}", , "a")', f'o.bind("SUPER + M", "run {SECRET}", "a",)', f'o.bind("SUPER + M", "run {SECRET}", "a", true)',
                     f'o.bind_hold("SUPER + M", "run {SECRET}", "a", "b", "c", {{}}, 1)',
                     f'hl.bind("SUPER + M", f, {{ description = "run {SECRET}" }}, 1)', f'hl.bind("SUPER + M", {{ description = "run {SECRET}" }})',
                     f'hl.bind("SUPER + M", f, ({{ description = "run {SECRET}" }}))'):
            with self.subTest(user):
                self.unnamed(user)

    def test_a_variable_counts_only_from_where_it_is_set(self):
        for user in (
            f'o.bind("SUPER + M", "run {SECRET}", opts)\nlocal opts = "x"',
            f'local opts = "x" .. f(function() o.bind("SUPER + M", "run {SECRET}", opts) end)',
            f'local function f(opts) o.bind("SUPER + M", "run {SECRET}", opts) end',
            f'for _, opts in ipairs(all) do o.bind("SUPER + M", "run {SECRET}", opts) end',
            f'o.bind("SUPER + M", "run {SECRET}", opts, function() opts = "x" end)',
            f'o.bind("SUPER + M", "run {SECRET}", "x" .. y)\nlocal y = "x"',
        ):
            with self.subTest(user):
                self.unnamed(user)
        # Set outside, a call inside a block has it too.
        user = 'local cmd = "x"\nif a then\n  o.bind("SUPER + M", "Mine", cmd)\nend'
        self.assertIn('your "Mine"', self.clash(user).title)

    def test_a_comma_in_a_function_isnt_the_calls(self):
        body = f'function() return 1, "run {SECRET}", "x", 2 end'
        self.assertIn('your "On / Off"', self.clash(f'o.bind_hold("SUPER + M", "On", {body}, "Off", "x")').title)
        user = f'hl.bind("SUPER + M", function() return 1, {{ description = "run {SECRET}" }} end, {{ description = "Mine" }})'
        self.assertIn('your "Mine"', self.clash(user).title)

    def test_the_defaults_read_hl_binds_description_from_its_options_alone(self):
        for options, description in (('{ description = "Mail" }', "Mail"), ('{ x = { description = "Mail" } }', ""), ("opts", "")):
            with self.subTest(options):
                [bind] = parse(f'local o = 1\nhl.bind("SUPER + M", f, {options})').binds["SUPER + M"]
                self.assertEqual(bind.description, description)

    def test_a_quote_or_bracket_too_few_or_too_many_never_shows_a_command(self):
        calls = [
            *UNDESCRIBED,
            f'hl.bind("SUPER + M", hl.dsp.exec_cmd("run {SECRET}"), {{ description = "Mine" }})',
            f'o.bind("SUPER + M", "Mine", "/bin/{SECRET}", {{ release = true }})',
            f'o.bind("SUPER + M", "run {SECRET}", {{ locked = true }})',
            f'o.bind("SUPER + M", "Mine", {{ launch = "run {SECRET}" }})',
            f'o.bind("SUPER + M", "Mine", "run $(cat x) {SECRET}; y)")',
            f'o.bind("SUPER + " .. n, "Mine", "run {SECRET}")',
        ]
        afters = ("", '\no.bind("SUPER + J", "It\'s", "x")\n', '\nhl.bind("SUPER + J", x("a"))\nlocal s = "x)"\n',
                  "\n-- it's\no.bind('SUPER + J', 'J', 'k')\n)\n", '\no.bind("SUPER + J, "J", "k")\n')
        for call in calls:
            for at in (index for index, char in enumerate(call) if char in "\"(){},"):
                for broken in (call[:at] + call[at + 1:], call[:at] + '"' + call[at:], call[:at] + ")" + call[at:]):
                    for after in afters:
                        found = self.found(broken + after)
                        # And the binding after it is never lost without a word.
                        if "J" in after:
                            self.assertTrue(any(finding.level == "unknown" or finding.title.startswith("SUPER + J: your")
                                                for finding in found), broken + after)

    def test_a_string_may_go_on_to_the_next_line_the_ways_lua_lets_it(self):
        for text in ('"run \\\n it"', '"run \\z\n   it"', "[[run\nit]]"):
            with self.subTest(text):
                parsed = parse(f'o.bind("SUPER + M", "Mine", {text})\no.bind("SUPER + J", "J", "k")')
                self.assertEqual((sorted(parsed.binds), parsed.unread), (["SUPER + J", "SUPER + M"], []))


class Packages(unittest.TestCase):
    def read(self, migrations, already_run=()):
        with tempfile.TemporaryDirectory() as directory:
            for name, text in migrations.items():
                (Path(directory) / name).write_text(text)
            return impact.package_changes(Path(directory), set(already_run))

    def changes(self, migrations, already_run=()):
        return self.read(migrations, already_run)[0]

    def script(self, text):
        return self.changes({"1.sh": text})

    def unread(self, text):
        return self.read({"1.sh": text})[1]

    def test_reads_drops(self):
        self.assertEqual(self.script("omarchy-pkg-drop a b >/dev/null\n"), {"a": (False, "1.sh"), "b": (False, "1.sh")})

    def test_an_if_makes_a_drop_conditional(self):
        self.assertEqual(self.script("if x; then\n  omarchy-pkg-drop a\nfi\n"), {"a": (True, "1.sh")})

    def test_a_drop_on_one_line_inside_an_if_is_conditional(self):
        self.assertEqual(self.script("if x; then omarchy-pkg-drop f; fi\n"), {"f": (True, "1.sh")})

    def test_indentation_says_nothing(self):
        self.assertEqual(self.script("if x; then\nomarchy-pkg-drop a\nfi\n  omarchy-pkg-drop b\n"), {"a": (True, "1.sh"), "b": (False, "1.sh")})

    def test_after_an_if_a_drop_is_certain(self):
        self.assertEqual(self.script("if x; then y; fi\nomarchy-pkg-drop a\n"), {"a": (False, "1.sh")})

    def test_after_and_a_drop_is_conditional(self):
        self.assertEqual(self.script("x && omarchy-pkg-drop b\n"), {"b": (True, "1.sh")})

    def test_after_or_a_drop_is_conditional(self):
        self.assertEqual(self.script("x || omarchy-pkg-drop b\n"), {"b": (True, "1.sh")})

    def test_and_carries_over_a_line_break(self):
        self.assertEqual(self.script("x &&\n  omarchy-pkg-drop b\n"), {"b": (True, "1.sh")})

    def test_a_new_command_ends_an_and(self):
        self.assertEqual(self.script("x && y; omarchy-pkg-drop a\nx && y\nomarchy-pkg-drop b\n"), {"a": (False, "1.sh"), "b": (False, "1.sh")})

    def test_a_drop_before_and_or_or_is_certain(self):
        self.assertEqual(self.script("omarchy-pkg-drop a && echo ok\nomarchy-pkg-drop b || true\n"), {"a": (False, "1.sh"), "b": (False, "1.sh")})

    def test_a_group_after_and_is_conditional(self):
        self.assertEqual(self.script("x && { omarchy-pkg-drop a; omarchy-pkg-drop b; }\n"), {"a": (True, "1.sh"), "b": (True, "1.sh")})

    def test_a_plain_group_is_certain(self):
        self.assertEqual(self.script("{ omarchy-pkg-drop a; }\n(omarchy-pkg-drop b)\n"), {"a": (False, "1.sh"), "b": (False, "1.sh")})

    def test_a_loop_is_conditional(self):
        self.assertEqual(self.script("while x; do\n  omarchy-pkg-drop a\ndone\n"), {"a": (True, "1.sh")})

    def test_a_loop_list_is_not_a_command(self):
        self.assertEqual(self.read({"1.sh": "for x in fi done if; do y; done\nomarchy-pkg-drop a\n"}), ({"a": (False, "1.sh")}, set()))

    def test_arithmetic_is_not_a_block(self):
        text = "for ((i = 0; i < 3; i++)); do\n  y\ndone\nif ((x > 0)); then y; fi\nomarchy-pkg-drop a\n"
        self.assertEqual(self.read({"1.sh": text}), ({"a": (False, "1.sh")}, set()))

    def test_an_elif_is_conditional(self):
        self.assertEqual(self.script("if x; then y\nelif z; then\n  omarchy-pkg-drop a\nelse\n  omarchy-pkg-drop b\nfi\n"), {"a": (True, "1.sh"), "b": (True, "1.sh")})

    def test_a_case_is_conditional(self):
        text = 'case "$x" in\n  a|b) omarchy-pkg-drop c ;;\n  *)\n    omarchy-pkg-drop d\n    ;;\nesac\nomarchy-pkg-drop e\n'
        self.assertEqual(self.script(text), {"c": (True, "1.sh"), "d": (True, "1.sh"), "e": (False, "1.sh")})

    def test_a_case_on_one_line(self):
        self.assertEqual(self.read({"1.sh": "case x in a) omarchy-pkg-drop c;; esac\n"}), ({"c": (True, "1.sh")}, set()))

    def test_a_function_is_conditional(self):
        self.assertEqual(self.script("old() {\n  omarchy-pkg-drop a\n}\nfunction older {\n  omarchy-pkg-drop b\n}\nold\n"), {"a": (True, "1.sh"), "b": (True, "1.sh")})

    def test_a_substitution_runs(self):
        self.assertEqual(self.script('log=$(omarchy-pkg-drop a 2>&1)\necho "$(omarchy-pkg-drop b)"\necho `omarchy-pkg-drop c`\n'), {"a": (False, "1.sh"), "b": (False, "1.sh"), "c": (False, "1.sh")})

    def test_a_substitution_in_a_substitution_runs(self):
        self.assertEqual(self.script('echo "$(x "$(omarchy-pkg-drop a)")"\n'), {"a": (False, "1.sh")})

    def test_a_substitution_after_and_is_conditional(self):
        self.assertEqual(self.script("x && log=$(omarchy-pkg-drop a)\n"), {"a": (True, "1.sh")})

    def test_process_substitution_runs(self):
        self.assertEqual(self.script("while read -r x; do y; done < <(omarchy-pkg-drop a)\n"), {"a": (True, "1.sh")})

    def test_a_list_continued_with_a_backslash(self):
        self.assertEqual(self.script("omarchy-pkg-drop a \\\n  b \\\n  c\n"), {"a": (False, "1.sh"), "b": (False, "1.sh"), "c": (False, "1.sh")})

    def test_a_redirect_is_not_a_package(self):
        self.assertEqual(self.script("omarchy-pkg-drop a 2>/dev/null\n"), {"a": (False, "1.sh")})

    def test_a_long_command_says_what_it_said_before(self):
        # 043: the words after each word are found one walk backwards, so a command
        # says what it said when the rest was copied and scanned for every word.
        # Before, a word after every shell was named once per shell; a reached file
        # counts once, so one of each is the same answer.
        def once(action):
            return (action[0], same_reach(action[1])) if action and action[0] == "reach" else action

        rng = random.Random(43)
        singles = [
            "bash", "sh", "eval", "pacman", "yay", "paru", "command", "source", ".", "sudo",
            "-c", "-Q", "-R", "-Rp", "-pR", "--remove", "--remove-something", "--print", "--", "-", "x",
            "omarchy", "pkg", "list", "drop", "omarchy-pkg-drop", "omarchy-pkg-add", "omarchy-thing",
            "$OMARCHY_PATH/bin/omarchy-tool", "$OMARCHY_PATH/{a,b}/a.sh", "sudo/omarchy-pkg-drop", "bash/bash",
        ]
        for _ in range(30000):
            words = [rng.choice(singles) for _ in range(rng.randint(0, 20))]
            self.assertEqual(once(impact.package_action(words)), once(old_package_action(words)), words)

    def test_names_removal_says_what_one_search_said(self):
        # 044: names_removal() reads a pacman name with the removal flag that
        # follows it in the same line, where the old regex's greedy rest retried
        # the suffix behind every name. It says what one search over the whole
        # text said, for every word and every file's.
        parts = [
            "pacman", "yay", "paru", "xpacman", "pacmany", "xparu", "pacman-key",
            "omarchy-pkg-drop", "omarchy-pkg-remove", "omarchy pkg drop", "omarchy pkg remove",
            "-R", "-Rns", "--remove", "--print", "-a", "aRb", "-", "x",
            "\n", "\t", " ", "\"", "'", " R ", "--",
        ]
        rng = random.Random(44)
        for _ in range(50000):
            text = "".join(rng.choice(parts) for _ in range(rng.randint(0, 12)))
            self.assertEqual(impact.names_removal(text), bool(OLD_NAMES_REMOVAL.search(text)), text)
        for _ in range(5000):
            text = "".join(rng.choice(parts) for _ in range(rng.randint(0, 60)))
            self.assertEqual(impact.names_removal(text), bool(OLD_NAMES_REMOVAL.search(text)), text)

    def test_every_redirect_is_dropped(self):
        for redirect in (">/dev/null", "> /dev/null", ">>log", "2>&1", "&>/dev/null", "&>>log", "</dev/null", '<<<"$x"', "2> err"):
            self.assertEqual(self.read({"1.sh": f"omarchy-pkg-drop a {redirect}\n"}), ({"a": (False, "1.sh")}, set()), redirect)

    def test_a_heredoc_is_not_a_command(self):
        for opening, closing in (("<<EOF", "EOF"), ("<<'EOF'", "EOF"), ('<<"EOF"', "EOF"), ("<<-EOF", "\tEOF")):
            text = f"cat {opening}\nomarchy-pkg-drop a\n{closing}\nomarchy-pkg-drop b\n"
            self.assertEqual(self.script(text), {"b": (False, "1.sh")}, opening)

    def test_a_heredoc_in_a_substitution_is_not_a_command(self):
        text = "x=$(cat <<'PY'\nprint(')\nomarchy-pkg-drop a\nPY\n)\nomarchy-pkg-drop b\n"
        self.assertEqual(self.read({"1.sh": text}), ({"b": (False, "1.sh")}, set()))

    def test_a_shift_is_not_a_heredoc(self):
        self.assertEqual(self.script("((x = 1 << 3))\ny=$((1 << 3))\nomarchy-pkg-drop a\n"), {"a": (False, "1.sh")})

    def test_text_is_not_a_command(self):
        text = (
            "# omarchy-pkg-drop a\n"
            "echo omarchy-pkg-drop b\n"
            'echo "remove it with: omarchy-pkg-drop c"\n'
            "x='omarchy-pkg-drop d'\n"
            "grep omarchy-pkg-drop file\n"
            "command -v omarchy-pkg-drop\n"
            '[[ -x omarchy-pkg-drop ]] && [ -x omarchy-pkg-drop ]\n'
            "command -V omarchy-pkg-drop\n"
            "printf '%s\\n' omarchy-pkg-drop e\n"
            "pacman -Q omarchy-pkg-drop-f\n"
        )
        self.assertEqual(self.read({"1.sh": text}), ({}, set()))

    def test_an_array_is_not_a_command(self):
        self.assertEqual(self.read({"1.sh": "words=(if for\n  # it's a list\n  'a)' omarchy-pkg-drop\n)\nomarchy-pkg-drop a\n"}), ({"a": (False, "1.sh")}, set()))

    def test_a_comment_ends_the_list(self):
        self.assertEqual(self.script("omarchy-pkg-drop a # b\n"), {"a": (False, "1.sh")})

    def test_a_quoted_package_is_read(self):
        self.assertEqual(self.script("omarchy-pkg-drop \"a\" 'b'\n"), {"a": (False, "1.sh"), "b": (False, "1.sh")})

    def test_a_hash_inside_a_word_is_no_comment(self):
        self.assertEqual(self.script('x=${#y[@]} z=a#b omarchy-pkg-drop a\n'), {"a": (False, "1.sh")})

    def test_reads_pacman_removals(self):
        for command in ("pacman -R a", "pacman -Rns a", "sudo pacman -Rns --noconfirm a", "pacman --noconfirm -Rdd a", "pacman --remove a", "sudo -n pacman -Rs a", "yay -Rns a", "paru -R a", "as_root pacman -Rns a", "pacman -Rns -- a"):
            self.assertEqual(self.read({"1.sh": f"{command}\n"}), ({"a": (False, "1.sh")}, set()), command)

    def test_a_command_given_by_path_counts(self):
        for command in ("sudo /usr/bin/pacman -Rns a", "$OMARCHY_PATH/bin/omarchy-pkg-drop a", '"$OMARCHY_PATH/bin/omarchy-pkg-drop" a', '"${OMARCHY_PATH}/bin/omarchy-pkg-drop" a'):
            self.assertEqual(self.read({"1.sh": f"{command}\n"}), ({"a": (False, "1.sh")}, set()), command)

    def test_the_omarchy_command_reaches_the_helpers(self):
        self.assertEqual(self.script("omarchy pkg drop a\n"), {"a": (False, "1.sh")})
        self.assertEqual(self.changes({"1.sh": "omarchy-pkg-drop a\n", "2.sh": "omarchy pkg add a\n"}), {})
        self.assertEqual(self.read({"1.sh": "omarchy theme set a\n"}), ({}, set()))

    def test_plain_command_runs_what_it_names(self):
        for command in ("command omarchy-pkg-drop a", "command sudo pacman -Rns a"):
            self.assertEqual(self.read({"1.sh": f"{command}\n"}), ({"a": (False, "1.sh")}, set()), command)

    def test_a_removal_in_a_string_is_unknown(self):
        for command in ("bash -c 'omarchy-pkg-drop a'", "sudo sh -c 'pacman -Rns a'", 'eval "omarchy-pkg-drop a"', "bash -lc 'yay -R a'", "bash -c 'omarchy pkg drop a'"):
            self.assertEqual(self.read({"1.sh": f"{command}\n"}), ({}, {("1.sh",)}), command)

    def test_a_string_with_no_removal_is_no_limit(self):
        for command in ("bash -c 'pacman -Q a'", "eval \"$x\"", "echo bash -c 'omarchy-pkg-drop a'", 'echo "it holds: omarchy-pkg-drop a"'):
            self.assertEqual(self.read({"1.sh": f"{command}\n"}), ({}, set()), command)

    def test_an_apostrophe_in_quoted_expansions_is_a_letter(self):
        text = 'echo "${x:-it\'s}"\nomarchy-pkg-drop a\necho "${y:-that\'s}"\n'
        self.assertEqual(self.read({"1.sh": text}), ({"a": (False, "1.sh")}, set()))

    def test_an_unquoted_expansion_keeps_its_quotes(self):
        self.assertEqual(self.read({"1.sh": "value=${value#'boot():'}\nomarchy-pkg-drop a\n"}), ({"a": (False, "1.sh")}, set()))

    def test_other_pacman_commands_are_not_removals(self):
        for command in ("pacman -Qq a", "sudo pacman -S a", "pacman -Syu", "sudo pacman -D --asexplicit a", "pacman -Rs --print a", "pacman -Rsp a", "pacman -R --print-format %n a", "sudo pacman-key --list-keys a"):
            self.assertEqual(self.read({"1.sh": f"{command}\n"}), ({}, set()), command)

    def test_skips_migrations_already_run(self):
        self.assertEqual(self.changes({"1.sh": "omarchy-pkg-drop a\n"}, ["1.sh"]), {})

    def test_a_later_add_cancels_a_drop(self):
        self.assertEqual(self.changes({"1.sh": "omarchy-pkg-drop a\n", "2.sh": "omarchy-pkg-add a\n"}), {})

    def test_a_later_aur_add_cancels_a_drop(self):
        self.assertEqual(self.changes({"1.sh": "omarchy-pkg-drop a\n", "2.sh": "omarchy-pkg-aur-add a\n"}), {})

    def test_a_drop_after_an_add_stands(self):
        self.assertEqual(self.changes({"1.sh": "omarchy-pkg-add a\n", "2.sh": "omarchy-pkg-drop a\n"}), {"a": (False, "2.sh")})

    def test_a_conditional_add_leaves_a_possible_removal(self):
        self.assertEqual(self.changes({"1.sh": "omarchy-pkg-drop a\n", "2.sh": "x && omarchy-pkg-add a\n"}), {"a": (True, "1.sh")})

    def test_a_certain_drop_stays_certain_after_a_conditional_one(self):
        self.assertEqual(self.changes({"1.sh": "omarchy-pkg-drop a\n", "2.sh": "x && omarchy-pkg-drop a\n"}), {"a": (False, "1.sh")})

    def test_a_certain_add_still_cancels_after_both(self):
        self.assertEqual(self.changes({"1.sh": "omarchy-pkg-drop a\n", "2.sh": "x && omarchy-pkg-drop a\n", "3.sh": "omarchy-pkg-add a\n"}), {})

    def test_an_add_with_a_variable_is_no_limit(self):
        self.assertEqual(self.read({"1.sh": 'omarchy-pkg-add "$kernel"\n'}), ({}, set()))

    def test_an_argument_it_cant_read_is_unknown(self):
        for command in ('omarchy-pkg-drop "$pkg"', 'sudo pacman -Rns "${targets[@]}"', "omarchy-pkg-drop $(list)", "omarchy-pkg-drop a-*", "omarchy-pkg-drop a{b,c}"):
            self.assertEqual(self.unread(f"{command}\n"), {("1.sh",)}, command)

    def test_a_removal_with_nothing_named_is_unknown(self):
        for command in ("list | xargs omarchy-pkg-drop", "pacman -Qdtq | sudo pacman -Rns -", "list | xargs sudo pacman -Rns --noconfirm"):
            self.assertEqual(self.unread(f"{command}\n"), {("1.sh",)}, command)

    def test_a_readable_package_beside_an_unreadable_one_is_kept(self):
        self.assertEqual(self.read({"1.sh": 'omarchy-pkg-drop a "$b"\n'}), ({"a": (False, "1.sh")}, {("1.sh",)}))

    def test_a_list_filled_with_names_may_remove_them(self):
        # 050: v4.6.0's 1795805414 collects what it drops, then drops it all at once.
        text = (
            "to_drop=()\n"
            "if omarchy-pkg-present old-amps; then\n"
            "  to_drop+=(old-amps)\n"
            "fi\n"
            "if omarchy-pkg-present old-firmware; then\n"
            "  to_drop+=(old-firmware)\n"
            "fi\n"
            "if (( ${#to_drop[@]} > 0 )); then\n"
            '  omarchy-pkg-drop "${to_drop[@]}"\n'
            "fi\n"
        )
        self.assertEqual(self.read({"1.sh": text}), ({"old-amps": (True, "1.sh"), "old-firmware": (True, "1.sh")}, set()))

    def test_a_list_a_loop_fills_may_remove_its_words(self):
        # 050: v4.6.0's 1785351479 removes Kvantum this way. The pacman with --print only lists.
        text = (
            "targets=()\n"
            "for pkg in old-theme-qt5 old-theme; do\n"
            '  pacman -Q "$pkg" &>/dev/null && targets+=("$pkg")\n'
            "done\n"
            "if ((${#targets[@]})); then\n"
            '  if pacman -Rs --print "${targets[@]}" >/dev/null 2>&1; then\n'
            '    sudo pacman -Rns --noconfirm "${targets[@]}" ||\n'
            '      echo "Could not remove it." >&2\n'
            "  fi\n"
            "fi\n"
        )
        self.assertEqual(self.read({"1.sh": text}), ({"old-theme": (True, "1.sh"), "old-theme-qt5": (True, "1.sh")}, set()))

    def test_each_way_of_filling_a_list_with_names_is_read(self):
        for text in (
            'x=(a)\nomarchy-pkg-drop "${x[@]}"\n',
            'x+=(a)\nomarchy-pkg-drop "${x[@]}"\n',
            'x=(\n  a # the first\n)\nomarchy-pkg-drop "${x[@]}"\n',
            'for p in a; do x+=("$p"); done\nomarchy-pkg-drop "${x[@]}"\n',
            'for p in a; do x+=("${p}"); done\nomarchy-pkg-drop "${x[@]}"\n',
            'for p in a; do\n  y && x+=("$p")\ndone\nomarchy-pkg-drop "${x[@]}"\n',
            'x=(a)\nsudo pacman -Rns --noconfirm "${x[@]}"\n',
        ):
            self.assertEqual(self.read({"1.sh": text}), ({"a": (True, "1.sh")}, set()), text)

    def test_a_list_is_may_remove_even_where_a_drop_is_certain(self):
        # What goes in depends on what the migration finds, even when nothing guards it.
        self.assertEqual(self.read({"1.sh": 'old=(a b)\nomarchy-pkg-drop c "${old[@]}"\n'}), (
            {"a": (True, "1.sh"), "b": (True, "1.sh"), "c": (False, "1.sh")}, set()
        ))

    def test_a_list_filled_any_other_way_is_unknown(self):
        for text in (
            "",
            "x=($(list))\n",
            "x=(a)\nx+=($(list))\n",
            'x=(a "$y")\n',
            "x=(a-*)\n",
            "x=(a)\nmapfile -t x < <(list)\n",
            'x=(a)\nreadarray -t x <<<"$list"\n',
            'x=(a)\nread -ra x <<<"$list"\n',
            "x=(a)\nx[1]=b\n",
            'x=(a)\nx="$y"\n',
            'x+=("$p")\n',
            'for p in "${list[@]}"; do x+=("$p"); done\n',
            "for p in $(list); do x+=(\"$p\"); done\n",
            'for p; do x+=("$p"); done\n',
            'for p in a; do x+=("$p"); done\np=b\n',
            'for p in a; do x+=("$p"); done\nread -r p\n',
        ):
            self.assertEqual(self.unread(text + 'omarchy-pkg-drop "${x[@]}"\n'), {("1.sh",)}, text)

    def test_a_list_from_what_pacman_would_remove_is_unknown(self):
        # 050: v4.6.0's 1794330979 lets pacman -Rc --print name what goes.
        text = (
            "found=()\n"
            "for name in old-files old-files-python; do\n"
            '  installed=$(pacman -Qq "$name" 2>/dev/null) && found+=("$installed")\n'
            "done\n"
            "removing=()\n"
            "if (( ${#found[@]} )); then\n"
            '  removal=$(pacman -Rc --print --print-format %n "${found[@]}")\n'
            '  mapfile -t removing <<<"$removal"\n'
            "fi\n"
            "if (( ${#removing[@]} )); then\n"
            '  sudo pacman -Rn --noconfirm "${removing[@]}"\n'
            "fi\n"
            "omarchy-pkg-add new-files\n"
        )
        self.assertEqual(self.read({"1.sh": text}), ({}, {("1.sh",)}))

    def test_an_add_of_a_list_cancels_nothing(self):
        self.assertEqual(self.read({"1.sh": 'omarchy-pkg-drop a\nkeep=(a)\nomarchy-pkg-add "${keep[@]}"\n'}), ({"a": (False, "1.sh")}, set()))

    def test_a_backslash_in_single_quotes_escapes_nothing(self):
        # 050: v4.6.0's omarchy-models-warmup has SPINNER=('|' / - '\'). The reader took
        # the \ to escape the quote, ran past the list and lost its place.
        for text in (
            "SPINNER=('|' / - '\\')\nwhile true; do\n  case $? in\n  0) break ;;\n  esac\ndone\nomarchy-pkg-drop a\n",
            "x=${y:-'\\'}\nomarchy-pkg-drop a\n",
        ):
            self.assertEqual(self.read({"1.sh": text}), ({"a": (False, "1.sh")}, set()), text)

    def test_a_script_it_loses_its_place_in_is_unknown(self):
        for text in ("x='open\n", 'x="open\n', "cat <<EOF\nno end\n", "x=$(open\n", "if x; then\n", "fi\n", "y)\n", "x=${open\n", "[[ open\n", "case x in\n", "x=`open\nomarchy-pkg-drop a\n"):
            self.assertEqual(self.unread(text), {("1.sh",)}, text)

    def test_a_removal_comes_with_the_line_to_undo_it(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / "migrations").mkdir()
            (target / "migrations/1.sh").write_text("omarchy-pkg-drop a\nif x; then omarchy-pkg-drop b; fi\n")
            certain, possible = impact.compare_packages(target, target, {"a", "b"}, {})
        self.assertEqual(certain.fix, "After the update, run omarchy pkg add a (aur-add for an AUR package).")
        self.assertEqual(possible.fix, "If it goes, run omarchy pkg add b (aur-add for an AUR package).")

    def test_every_unreadable_argument_is_one_finding(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / "migrations").mkdir()
            (target / "migrations/1.sh").write_text('omarchy-pkg-drop "$a" "$b"\nsudo pacman -Rns "${c[@]}"\n')
            findings = impact.compare_packages(target, target, set(), {})
        self.assertEqual([(finding.level, finding.evidence) for finding in findings], [("unknown", ["migrations/1.sh"])])

    def test_an_unreadable_migration_already_run_is_no_limit(self):
        self.assertEqual(self.read({"1.sh": 'omarchy-pkg-drop "$a"\n'}, ["1.sh"]), ({}, set()))

    def test_the_removals_of_a_real_release_stay_the_same(self):
        migrations = Path(__file__).parent / "fixtures/releases/v4.5.0-rc2/migrations"
        expected = {
            "brave-origin-beta-bin": (True, "1784510887.sh"),
            "cups-browsed": (False, "1788009111.sh"),
            "cups-pdf": (False, "1787815267.sh"),
            "dua-cli": (False, "1791345484.sh"),
            "dust": (False, "1780739888.sh"),
            "elsewhen": (False, "1790528634.sh"),
            "gnome-calculator": (False, "1785637426.sh"),
            "linux-n1x": (True, "1791077437.sh"),
            "linux-n1x-headers": (True, "1791077437.sh"),
            "omarchy-herdr": (False, "1786273938.sh"),
            "python-terminaltexteffects": (False, "1786355450.sh"),
            "satty": (False, "1788129995.sh"),
            "t3code-bin": (True, "1792345511.sh", "bin/omarchy-install-ai-t3-code"),
            "t3code-nightly-bin": (True, "1792345511.sh", "bin/omarchy-install-ai-t3-code"),
            "tensaku": (False, "1788129995.sh"),
            "tiny-dfr": (True, "1786137597.sh", "migrations/1785944594.sh"),
            "usbguard": (True, "1791769486.sh"),
            "yt6801-dkms": (True, "1788279117.sh"),
            # 050: through a list a loop fills.
            "kvantum": (True, "1785351479.sh"),
            "kvantum-qt5": (True, "1785351479.sh"),
        }
        self.assertEqual(impact.package_changes(migrations, set()), (expected, set()))

    def test_a_missing_pacman_is_unknown(self):
        finding = impact.compare_packages(Path("target"), Path("home"), None, {})[0]
        self.assertEqual((finding.check, finding.level), ("packages", "unknown"))

    def test_a_failing_pacman_counts_as_missing(self):
        error = impact.subprocess.CalledProcessError(1, "pacman")
        with mock.patch.object(impact.subprocess, "run", side_effect=error):
            self.assertIsNone(impact.installed_packages())

    def test_a_removal_names_its_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / "migrations").mkdir()
            (target / "migrations/1.sh").write_text("omarchy-pkg-drop a\n")
            finding = impact.compare_packages(target, target, {"a"}, {})[0]
        self.assertEqual((finding.level, finding.evidence), ("attention", ["migrations/1.sh"]))


class ReachedFiles(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tree = Path(directory.name) / "tree"
        (self.tree / "bin").mkdir(parents=True)
        (self.tree / "migrations").mkdir()
        (self.tree / "install").mkdir()

    def command(self, name, text):
        (self.tree / "bin" / name).write_text(f"#!/bin/bash\n{text}")

    def read(self, text, already_run=()):
        (self.tree / "migrations/1.sh").write_text(text)
        return impact.package_changes(self.tree / "migrations", set(already_run))

    def test_a_removal_in_a_command_may_happen_and_names_both_files(self):
        self.command("omarchy-tool", "omarchy-pkg-drop a\n")
        self.assertEqual(self.read("omarchy-tool\n"), ({"a": (True, "1.sh", "bin/omarchy-tool")}, set()))

    def test_the_finding_names_both_files(self):
        self.command("omarchy-tool", "omarchy-pkg-drop a\n")
        (self.tree / "migrations/1.sh").write_text("omarchy-tool\n")
        finding = impact.compare_packages(self.tree, self.tree, {"a"}, {})[0]
        self.assertEqual(finding.evidence, ["migrations/1.sh", "bin/omarchy-tool"])
        self.assertIn("may remove a", finding.title)

    def test_a_command_given_by_path_is_followed(self):
        self.command("omarchy-tool", "omarchy-pkg-drop a\n")
        self.assertEqual(self.read('"$OMARCHY_PATH/bin/omarchy-tool" go\n')[0], {"a": (True, "1.sh", "bin/omarchy-tool")})

    def test_a_list_in_a_command_names_its_packages(self):
        self.command("omarchy-tool", 'old=(a)\nomarchy-pkg-drop "${old[@]}"\n')
        self.assertEqual(self.read("omarchy-tool\n"), ({"a": (True, "1.sh", "bin/omarchy-tool")}, set()))

    def test_a_command_reached_through_a_command_is_followed(self):
        self.command("omarchy-first", "omarchy-second\n")
        self.command("omarchy-second", "omarchy-pkg-drop a\n")
        self.assertEqual(self.read("omarchy-first\n"), ({"a": (True, "1.sh", "bin/omarchy-second")}, set()))

    def test_a_loop_of_commands_finishes(self):
        self.command("omarchy-first", "omarchy-second\nomarchy-first\n")
        self.command("omarchy-second", "omarchy-first\nomarchy-pkg-drop a\n")
        self.assertEqual(self.read("omarchy-first\n")[0], {"a": (True, "1.sh", "bin/omarchy-second")})

    def test_a_migration_that_sources_itself_finishes(self):
        self.assertEqual(self.read('source "$OMARCHY_PATH/migrations/1.sh"\nomarchy-pkg-drop a\n'), ({"a": (False, "1.sh")}, set()))

    def test_the_helpers_are_not_read(self):
        self.command("omarchy-pkg-drop", 'pacman -Rns "${installed[@]}"\n')
        self.assertEqual(self.read("omarchy-pkg-drop a\n"), ({"a": (False, "1.sh")}, set()))

    def test_a_command_only_looked_up_is_not_followed(self):
        self.command("omarchy-tool", "omarchy-pkg-drop a\n")
        self.assertEqual(self.read("command -v omarchy-tool\necho omarchy-tool\n"), ({}, set()))

    def test_a_sourced_script_is_read(self):
        (self.tree / "install/x.sh").write_text("omarchy-pkg-drop a\n")
        for command in ('source "$OMARCHY_PATH/install/x.sh"', '. "$OMARCHY_PATH/install/x.sh"', 'sudo bash "$OMARCHY_PATH/install/x.sh"', 'source "${OMARCHY_PATH}/install/x.sh"'):
            self.assertEqual(self.read(f"{command}\n"), ({"a": (True, "1.sh", "install/x.sh")}, set()), command)

    def test_a_script_run_directly_is_read(self):
        (self.tree / "install/x.sh").write_text("omarchy-pkg-drop a\n")
        for command in ('"$OMARCHY_PATH/install/x.sh"', 'sudo "$OMARCHY_PATH/install/x.sh" go'):
            self.assertEqual(self.read(f"{command}\n"), ({"a": (True, "1.sh", "install/x.sh")}, set()), command)

    def test_a_copied_file_is_not_read(self):
        (self.tree / "install/x.sh").write_text("omarchy-pkg-drop a\n")
        (self.tree / "install/x.conf").write_text("it's a config file\n")
        for command in ('cp "$OMARCHY_PATH/install/x.sh" /tmp', 'sudo cp "$OMARCHY_PATH/install/x.conf" /tmp'):
            self.assertEqual(self.read(f"{command}\n"), ({}, set()), command)

    def test_a_subcommand_of_omarchy_reads_its_own_file(self):
        self.command("omarchy", "omarchy-pkg-drop z\n")
        self.command("omarchy-pkg-present", "omarchy-pkg-drop y\n")
        self.assertEqual(self.read("omarchy pkg present x\n"), ({"y": (True, "1.sh", "bin/omarchy-pkg-present")}, set()))

    def test_a_sourced_migration_already_run_counts(self):
        (self.tree / "migrations/0.sh").write_text("omarchy-pkg-drop a\n")
        found = self.read('source "$OMARCHY_PATH/migrations/0.sh"\n', ["0.sh"])
        self.assertEqual(found, ({"a": (True, "1.sh", "migrations/0.sh")}, set()))

    def test_a_file_outside_the_tree_is_not_read(self):
        (self.tree.parent / "outside.sh").write_text("omarchy-pkg-drop a\n")
        self.assertEqual(self.read('source "$OMARCHY_PATH/../outside.sh"\n'), ({}, set()))

    def test_an_add_in_a_reached_file_cancels_nothing(self):
        self.command("omarchy-tool", "omarchy-pkg-add a\n")
        self.assertEqual(self.read("omarchy-pkg-drop a\nomarchy-tool\n")[0], {"a": (False, "1.sh")})

    def test_a_reached_drop_keeps_a_certain_drop_certain(self):
        self.command("omarchy-tool", "omarchy-pkg-drop a\n")
        self.assertEqual(self.read("omarchy-pkg-drop a\nomarchy-tool\n")[0], {"a": (False, "1.sh")})

    def test_a_certain_add_cancels_a_reached_drop(self):
        self.command("omarchy-tool", "omarchy-pkg-drop a\n")
        self.assertEqual(self.read("omarchy-tool\nomarchy-pkg-add a\n")[0], {})

    def test_a_hidden_argument_in_a_reached_file_is_unknown(self):
        self.command("omarchy-tool", 'omarchy-pkg-drop "$1"\n')
        self.assertEqual(self.read("omarchy-tool\n"), ({}, {("1.sh", "bin/omarchy-tool")}))

    def test_a_reached_file_that_loses_the_reader_is_unknown(self):
        self.command("omarchy-tool", "x='open\n")
        self.assertEqual(self.read("omarchy-tool\n"), ({}, {("1.sh", "bin/omarchy-tool")}))

    def test_an_unknown_in_a_reached_file_names_both_files(self):
        self.command("omarchy-tool", 'omarchy-pkg-drop "$1"\n')
        (self.tree / "migrations/1.sh").write_text("omarchy-tool\n")
        finding = impact.compare_packages(self.tree, self.tree, set(), {})[0]
        self.assertEqual((finding.level, finding.evidence), ("unknown", ["migrations/1.sh", "bin/omarchy-tool"]))
        self.assertEqual(finding.title, "Couldn't read what bin/omarchy-tool removes, called from migrations/1.sh, so check by hand.")

    def test_two_reached_files_are_one_finding(self):
        self.command("omarchy-one", 'omarchy-pkg-drop "$1"\n')
        self.command("omarchy-two", 'omarchy-pkg-drop "$1"\n')
        (self.tree / "migrations/1.sh").write_text('omarchy-two\nomarchy-one\nomarchy-pkg-drop "$x"\n')
        findings = impact.compare_packages(self.tree, self.tree, set(), {})
        self.assertEqual([finding.evidence for finding in findings], [["migrations/1.sh", "bin/omarchy-one", "bin/omarchy-two"]])
        self.assertIn("bin/omarchy-one and bin/omarchy-two remove,", findings[0].title)

    def test_a_python_file_that_names_a_removal_is_unknown(self):
        for line in ('run(["pacman", "-Rns", name])', 'run("omarchy-pkg-drop " + name)'):
            (self.tree / "bin/omarchy-tool").write_text(f"#!/usr/bin/python3\n{line}\n")
            self.assertEqual(self.read("omarchy-tool\n"), ({}, {("1.sh", "bin/omarchy-tool")}), line)

    def test_a_python_file_with_no_removal_gives_nothing(self):
        (self.tree / "bin/omarchy-tool").write_text("#!/usr/bin/python3\nprint('it isn\\'t $(shell')\n")
        self.assertEqual(self.read("omarchy-tool\n"), ({}, set()))

    def test_a_shebang_with_a_flag_is_shell(self):
        (self.tree / "bin/omarchy-tool").write_text("#!/bin/bash -p\nomarchy-pkg-drop a\n")
        self.assertEqual(self.read("omarchy-tool\n")[0], {"a": (True, "1.sh", "bin/omarchy-tool")})


class Edits(unittest.TestCase):
    """Pending migrations that look like they write your files."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        self.home.mkdir()
        (self.base / "target/migrations").mkdir(parents=True)
        self.ship("current", "config/app/app.conf", "colour = blue\n")
        self.ship("target", "config/app/app.conf", "colour = green\n")

    def ship(self, tree, name, text):
        path = self.base / tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def write(self, name, text="colour = red\n"):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def findings(self, migration, checked=None):
        (self.base / "target/migrations/1.sh").write_text(migration)
        return impact.compare_edits(self.base / "current", self.base / "target", self.home, {} if checked is None else checked)

    def notes(self, migration):
        """Each note's title and detail, without what every one of them says."""
        return [said(finding) for finding in self.findings(migration) if finding.level == "note"]

    def unknown(self, migration):
        return titles(self.findings(migration), "unknown")

    def test_a_list_in_a_write_is_still_unknown(self):
        # 050 reads lists for removals only. See the backlog's "Arrays in migration writes".
        self.write(".config/app/app.conf")
        for text in ('files=(~/.config/app/app.conf)\nrm "${files[@]}"\n', 'for p in ~/.config/app/app.conf; do files+=("$p"); done\nrm "${files[@]}"\n'):
            self.assertEqual(impact.script_writes(text, self.home), ({}, [2]), text)

    def test_a_backslash_in_single_quotes_escapes_nothing_for_writes_too(self):
        # 050: the reader lost its place at '\', so the whole migration was unread.
        self.write(".config/app/app.conf")
        findings = self.findings("x=('|' '\\')\nrm ~/.config/app/app.conf\n")
        self.assertEqual([(f.level, f.title) for f in findings], [("note", "migrations/1.sh may remove ~/.config/app/app.conf")])

    def test_sed_on_a_file_you_changed_is_a_note_with_the_line(self):
        self.write(".config/app/app.conf")
        findings = self.findings("echo Recolour\nsed -i 's/blue/green/' ~/.config/app/app.conf\n")
        self.assertEqual([(f.check, f.level) for f in findings], [("edits", "note")])
        self.assertEqual(findings[0].title, "migrations/1.sh may edit ~/.config/app/app.conf")
        self.assertEqual(findings[0].group, "Files a migration may edit")
        self.assertTrue(findings[0].detail.startswith(
            "It looks like it edits the file on line 2. It differs from Omarchy's default. It is read, not run,"
        ))
        self.assertEqual(findings[0].evidence, ["migrations/1.sh:2", "~/.config/app/app.conf", "config/app/app.conf"])
        self.assertIn("omaforecast", findings[0].detail)

    def test_the_same_migration_on_an_unchanged_file_says_nothing(self):
        self.write(".config/app/app.conf", "colour = blue\n")
        self.assertEqual(self.findings("sed -i 's/blue/green/' ~/.config/app/app.conf\n"), [])

    def test_a_file_like_the_releases_default_is_unchanged_too(self):
        self.write(".config/app/app.conf", "colour = green\n")
        self.assertEqual(self.findings("sed -i 's/blue/green/' ~/.config/app/app.conf\n"), [])

    def test_a_file_you_dont_have_says_nothing(self):
        self.assertEqual(self.findings("sed -i 's/blue/green/' ~/.config/app/app.conf\n"), [])

    def test_a_migration_already_run_says_nothing(self):
        self.write(".config/app/app.conf")
        self.write(".local/state/omarchy/migrations/1.sh", "")
        self.assertEqual(self.findings("sed -i 's/blue/green/' ~/.config/app/app.conf\n"), [])

    def test_a_file_with_no_default_says_so(self):
        self.write(".config/other.conf")
        self.assertEqual(self.notes("sed -i s/a/b/ ~/.config/other.conf\n"), [
            "migrations/1.sh may edit ~/.config/other.conf It looks like it edits the file on line 1. Omarchy has no default for it.",
        ])

    def test_a_launcher_is_compared_with_omarchys_applications(self):
        self.ship("current", "applications/Notes.desktop", "[Desktop Entry]\n")
        self.write(".local/share/applications/Notes.desktop", "[Desktop Entry]\n")
        self.assertEqual(self.findings("rm -f ~/.local/share/applications/Notes.desktop\n"), [])
        self.write(".local/share/applications/Notes.desktop", "[Desktop Entry]\nName=Mine\n")
        self.assertIn("It differs from Omarchy's default.", self.notes("rm -f ~/.local/share/applications/Notes.desktop\n")[0])

    def test_sed_without_in_place_writes_nothing(self):
        self.write(".config/app/app.conf")
        self.assertEqual(self.findings("sed -n p ~/.config/app/app.conf\nsed -E 's/a/b/' ~/.config/app/app.conf\n"), [])

    def test_every_way_of_asking_sed_to_edit_in_place(self):
        self.write(".config/app/app.conf")
        for command in (
            "sed -i.bak 's/a/b/' ~/.config/app/app.conf",
            "sed -Ei 's/a/b/' ~/.config/app/app.conf",
            "sed --in-place -E 's/a/b/' ~/.config/app/app.conf",
            "sed -i --follow-symlinks -e 's/a/b/' -e 's/c/d/' ~/.config/app/app.conf",
            "sed -i -f fix.sed ~/.config/app/app.conf",
            "sudo sed -i --expression=s/a/b/ \"$HOME/.config/app/app.conf\"",
        ):
            with self.subTest(command):
                self.assertEqual(len(self.notes(command + "\n")), 1)

    def test_the_script_given_to_sed_isnt_a_file(self):
        self.write(".config/app/app.conf")
        self.assertEqual(self.findings("sed -i ~/.config/app/app.conf /dev/null\n"), [])

    def test_every_writer_counts(self):
        self.write(".config/app/app.conf")
        for command in (
            "printf 'a\\n' >~/.config/app/app.conf",
            "echo a >> ~/.config/app/app.conf",
            "cat >>\"$HOME/.config/app/app.conf\" <<'EOF'\nmore\nEOF",
            "jq . x &>~/.config/app/app.conf",
            "cp -f /usr/share/x ~/.config/app/app.conf",
            "install -Dm644 /usr/share/x ~/.config/app/app.conf",
            "install -m 0644 /usr/share/x ~/.config/app/app.conf",
            "mv /tmp/x ~/.config/app/app.conf",
            "echo a | tee -a ~/.config/app/app.conf",
        ):
            with self.subTest(command):
                self.assertEqual(self.notes(command + "\n"), [
                    "migrations/1.sh may edit ~/.config/app/app.conf It looks like it edits the file on line 1. It differs from Omarchy's default.",
                ])

    def test_removing_and_moving_away_remove(self):
        self.write(".config/app/app.conf")
        for command in ("rm -f -- ~/.config/app/app.conf", "mv ~/.config/app/app.conf /tmp/old"):
            with self.subTest(command):
                self.assertIn("may remove ~/.config/app/app.conf It looks like it removes", self.notes(command + "\n")[0])

    def test_what_a_command_only_reads_isnt_written(self):
        self.write(".config/app/app.conf")
        text = (
            "cp ~/.config/app/app.conf /tmp/backup\ngrep -q x ~/.config/app/app.conf\n"
            "install -d ~/.config/app/app.conf\nwc <~/.config/app/app.conf\nx 2>&1 >&2\n"
        )
        self.assertEqual(self.findings(text), [])

    def test_comments_strings_and_heredocs_arent_writes(self):
        self.write(".config/app/app.conf")
        text = (
            "# rm ~/.config/app/app.conf\necho 'rm ~/.config/app/app.conf'\n"
            "cat <<EOF\nrm ~/.config/app/app.conf\nEOF\n"
        )
        self.assertEqual(self.findings(text), [])

    def test_a_variable_set_in_the_migration_is_followed(self):
        self.write(".config/app/app.conf")
        text = 'dir="$HOME/.config/app"\nconfig=$dir/app.conf\nif [[ -f $config ]]; then\n  sed -i s/a/b/ "$config"\nfi\n'
        self.assertEqual(self.findings(text)[0].evidence[0], "migrations/1.sh:4")

    def test_a_variable_set_in_a_function_is_followed(self):
        self.write(".config/app/app.conf")
        text = 'fix() {\n  local config="${XDG_CONFIG_HOME:-$HOME/.config}/app/app.conf"\n  sed -i s/a/b/ "$config"\n}\nfix\n'
        self.assertEqual(len(self.notes(text)), 1)

    def test_an_xdg_folder_takes_its_default(self):
        self.write(".config/app/app.conf")
        self.assertEqual(len(self.notes('sed -i s/a/b/ "${XDG_CONFIG_HOME:-$HOME/.config}/app/app.conf"\n')), 1)

    def test_a_loop_over_a_list_is_one_note_naming_each_file(self):
        self.write(".config/app/app.conf")
        self.write(".config/other.conf")
        text = 'for file in "$HOME"/.config/{app/app,other,missing}.conf; do\n  echo x >>"$file"\ndone\n'
        findings = self.findings(text)
        self.assertEqual(titles(findings, "note"), ["migrations/1.sh may edit 2 files of yours"])
        self.assertTrue(findings[0].detail.startswith(
            "They are ~/.config/app/app.conf and ~/.config/other.conf, and none is Omarchy's default. "
            "It looks like it edits them on line 2, and may edit only some."
        ))
        self.assertEqual(findings[0].evidence, [
            "migrations/1.sh:2", "~/.config/app/app.conf", "config/app/app.conf", "~/.config/other.conf",
        ])

    def test_a_path_built_from_variables_is_unknown_not_skipped(self):
        for text in (
            'sed -i s/a/b/ "$1"\n',
            'rm -f "$HOME/.config/app/$(name)"\n',
            'file=$(find ~/.config -name app.conf)\nsed -i s/a/b/ "$file"\n',
            'while read -r file; do rm -f "$file"; done <list\n',
            'rm -f "$XDG_CONFIG_HOME/app/app.conf"\n',
            'echo x >"${file%/*}/app.conf"\n',
            "rm -f relative.conf\n",
        ):
            with self.subTest(text):
                findings = self.findings(text)
                self.assertEqual([(f.check, f.level) for f in findings], [("edits", "unknown")])
                self.assertEqual(findings[0].evidence, [f"migrations/1.sh:{text.count(chr(10))}"])
                self.assertIn("so check it by hand", findings[0].title)

    def test_an_unknown_names_each_line_once(self):
        findings = self.findings('rm -f "$1" "$2"\ntrue\nsed -i s/a/b/ "$1"\n')
        self.assertEqual(titles(findings, "unknown"), [
            "Couldn't tell which files migrations/1.sh writes on lines 1 and 3, so check it by hand.",
        ])

    def test_a_path_outside_your_home_is_not_yours(self):
        text = (
            "sed -i s/a/b/ /etc/app.conf\npolkit=/etc/pam.d/polkit-1\ncp \"$polkit\" \"$polkit.bak.$(date +%s)\"\n"
            'rm -f "/usr/share/applications/$name.desktop"\necho x >/dev/null\n'
        )
        self.assertEqual(self.findings(text), [])

    def test_sudo_with_a_path_only_known_when_it_runs_is_for_system_files(self):
        self.assertEqual(self.findings('sudo rm -f "$grant"\n'), [])

    def test_omarchys_state_and_caches_arent_yours(self):
        self.write(".local/state/omarchy/toggles/x.lua")
        self.write(".cache/app/x")
        text = 'rm -f ~/.local/state/omarchy/toggles/x.lua "$HOME/.local/state/omarchy/$1" ~/.cache/app/x\n'
        self.assertEqual(self.findings(text), [])

    def test_a_temporary_file_isnt_yours(self):
        self.write(".config/app/app.conf")
        text = 'tmp=$(mktemp)\njq . ~/.config/app/app.conf >"$tmp"\nmv "$tmp" ~/.config/app/app.conf\n'
        self.assertEqual(self.notes(text), [
            "migrations/1.sh may edit ~/.config/app/app.conf It looks like it edits the file on line 3. It differs from Omarchy's default.",
        ])
        self.assertEqual(self.findings('staged=$(mktemp "$HOME/.config/app/app.conf.XXXXXX")\necho x >"$staged"\n'), [])

    def test_realpath_names_the_file_its_given(self):
        self.write(".config/app/app.conf")
        text = 'target=$(realpath ~/.config/app/app.conf)\nawk 1 "$target" >"$target.new" && cat "$target.new" >"$target"\n'
        self.assertEqual(len(self.notes(text)), 1)

    def test_a_wildcard_is_one_note_naming_the_files_you_changed(self):
        self.ship("current", "applications/Notes.desktop", "[Desktop Entry]\n")
        self.write(".local/share/applications/Notes.desktop", "[Desktop Entry]\n")
        self.write(".local/share/applications/Mine.desktop")
        self.write(".local/share/applications/Yours.desktop")
        text = 'for desktop in ~/.local/share/applications/*.desktop; do\n  echo x >>"$desktop"\ndone\n'
        findings = self.findings(text)
        self.assertEqual(titles(findings, "note"), ["migrations/1.sh may edit files that match ~/.local/share/applications/*.desktop"])
        self.assertTrue(findings[0].detail.startswith(
            "2 of them aren't Omarchy's default: Mine.desktop and Yours.desktop, in ~/.local/share/applications. "
            "It looks like it edits them on line 2, and may edit only some."
        ))
        self.assertEqual(findings[0].evidence, [
            "migrations/1.sh:2", "~/.local/share/applications/Mine.desktop", "~/.local/share/applications/Yours.desktop",
        ])

    def test_a_copy_into_a_folder_writes_the_file_of_that_name(self):
        self.write(".config/app/app.conf")
        for command in (
            'cp -f "$OMARCHY_PATH/config/app/app.conf" ~/.config/app/',
            'cp -f "$OMARCHY_PATH/config/app/app.conf" ~/.config/app',
            'source=/usr/share/x/app.conf\nmv "$source" "$HOME/.config/app"',
        ):
            with self.subTest(command):
                self.assertEqual(self.notes(command + "\n"), [(
                    "migrations/1.sh may edit ~/.config/app/app.conf It looks like it edits the file on "
                    f"line {command.count(chr(10)) + 1}. It differs from Omarchy's default."
                )])

    def test_a_copy_into_a_folder_of_a_file_only_known_when_it_runs_is_unknown(self):
        self.write(".config/app/app.conf")
        self.assertEqual(len(self.unknown('cp "$1" ~/.config/app/\n')), 1)

    def test_many_lines_it_cant_tell_about_are_counted(self):
        findings = self.findings('rm "$1"\nrm "$2"\nrm "$3"\nrm "$4"\n')
        self.assertEqual(titles(findings, "unknown"), [
            "Couldn't tell which files migrations/1.sh writes on 4 of its lines, so check it by hand.",
        ])
        self.assertEqual(len(findings[0].evidence), 4)

    def test_a_write_behind_a_wrapper_function_is_read(self):
        self.write(".config/app/app.conf")
        wrapper = 'as_root() {\n  if (( EUID == 0 )); then\n    "$@"\n  else\n    sudo "$@"\n  fi\n}\n'
        self.assertEqual(self.notes(wrapper + "as_root rm -f ~/.config/app/app.conf\n"), [
            "migrations/1.sh may remove ~/.config/app/app.conf It looks like it removes the file on line 8. It differs from Omarchy's default.",
        ])
        retry = 'retry() {\n  local times=$1\n  shift\n  "$@" || "$@"\n}\n'
        self.assertEqual(self.notes(retry + "retry 3 rm -f ~/.config/app/app.conf\n"), [
            "migrations/1.sh may remove ~/.config/app/app.conf It looks like it removes the file on line 6. It differs from Omarchy's default.",
        ])

    def test_a_writer_behind_a_command_that_runs_its_arguments_is_read(self):
        self.write(".config/app/app.conf")
        for command in (
            "sudo -u someone rm -f ~/.config/app/app.conf",
            "env -u X Y=1 rm -f ~/.config/app/app.conf",
            "timeout -s KILL 10 rm -f ~/.config/app/app.conf",
            "nice -n 5 ionice -c 3 rm -f ~/.config/app/app.conf",
            "Y=1 /usr/bin/rm -f ~/.config/app/app.conf",
        ):
            with self.subTest(command):
                self.assertEqual(len(self.notes(command + "\n")), 1)

    def test_a_writers_name_anywhere_else_in_a_command_isnt_a_write(self):
        self.write(".bashrc")
        text = 'mise install node\nnotify-send "cp" "$HOME/.bashrc"\ngit mv a ~/.bashrc\nretry 3 rm -f ~/.bashrc\n'
        self.assertEqual(self.findings(text), [])

    def test_a_function_that_runs_sudo_counts_as_sudo(self):
        wrapper = 'as_root() {\n  sudo "$@"\n}\nfunction quietly { as_root "$@" >/dev/null; }\n'
        self.assertEqual(self.findings(wrapper + 'as_root rm -f "$1"\nquietly cp x "$2"\n'), [])

    def test_a_function_that_runs_its_arguments_without_sudo_isnt_sudo(self):
        self.assertEqual(len(self.unknown('run() { "$@"; }\nrun rm -f "$1"\n')), 1)

    def test_an_argument_holds_what_the_call_passes(self):
        self.write(".config/app/app.conf")
        fix = 'fix() {\n  local config="$1"\n  [[ -f $config ]] || return 0\n  sed -i s/a/b/ "$config"\n}\n'
        for call in ('fix "$HOME/.config/app/app.conf"', "fix ~/.config/app/app.conf", 'file=~/.config/app/app.conf\nfix "$file"'):
            with self.subTest(call):
                self.assertEqual(self.notes(fix + call + "\n"), [
                    "migrations/1.sh may edit ~/.config/app/app.conf It looks like it edits the file on line 4. It differs from Omarchy's default.",
                ])
        self.write(".config/app/app.conf", "colour = blue\n")
        self.assertEqual(self.findings(fix + "fix ~/.config/app/app.conf\n"), [])

    def test_each_argument_and_each_call_are_followed(self):
        self.write(".config/app/app.conf")
        self.write(".config/other.conf")
        text = (
            'put() { echo "$2" >>"$1"; }\nput ~/.config/app/app.conf x\nput ~/.config/missing.conf y\n'
            'gone() { rm -f "$@"; }\ngone ~/.config/other.conf\n'
        )
        self.assertEqual(self.notes(text), [
            "migrations/1.sh may edit ~/.config/app/app.conf It looks like it edits the file on line 1. It differs from Omarchy's default.",
            "migrations/1.sh may remove ~/.config/other.conf It looks like it removes the file on line 4. Omarchy has no default for it.",
        ])

    def test_a_function_called_for_several_files_of_yours_is_one_note(self):
        for name in ("one", "two", "three"):
            self.write(f".local/bin/{name}")
        self.write(".config/app/app.conf", "colour = blue\n")
        text = (
            'drop() {\n  [[ $(head -1 "$1") == "#wrapper" ]] && rm -f "$1"\n}\n'
            "drop ~/.local/bin/one\ndrop ~/.local/bin/two\ndrop ~/.local/bin/three\n"
            "drop ~/.local/bin/missing\ndrop ~/.config/app/app.conf\n"
        )
        findings = self.findings(text)
        self.assertEqual(titles(findings, "note"), ["migrations/1.sh may remove 3 files of yours"])
        self.assertTrue(findings[0].detail.startswith(
            "They are ~/.local/bin/one, ~/.local/bin/three and ~/.local/bin/two, and none is Omarchy's default. "
            "It looks like it removes them on line 2, and may remove only some."
        ))

    def test_an_argument_passed_on_to_another_function_is_followed(self):
        self.write(".config/app/app.conf")
        text = (
            'replace() {\n  local target="$1"\n  cat "$tmp" >"$target"\n}\n'
            'fix() {\n  local file="$1"\n  [[ -f $file ]] || return 0\n  replace "$file" old new\n}\n'
            'for path in ~/.config/app/app.conf ~/.config/missing.conf; do\n  fix "$path"\ndone\n'
        )
        self.assertEqual(self.notes(text), [
            "migrations/1.sh may edit ~/.config/app/app.conf It looks like it edits the file on line 3. It differs from Omarchy's default.",
        ])

    def test_an_argument_only_known_when_it_runs_is_unknown(self):
        fix = 'fix() {\n  sed -i s/a/b/ "$1"\n}\n'
        for call in ('fix "$(pick)"', "read -r file\nfix \"$file\"", 'fix "$1"', "fix", ""):
            with self.subTest(call):
                self.assertEqual(self.unknown(fix + call + "\n"), [
                    "Couldn't tell which files migrations/1.sh writes on line 2, so check it by hand.",
                ])
        self.assertEqual(len(self.unknown(fix + "fix /etc/app.conf\nfix \"$(pick)\"\n")), 1)

    def test_an_argument_a_call_leaves_out_takes_its_default(self):
        self.write(".config/app/app.conf")
        text = 'fix() { sed -i s/a/b/ "${2:-$HOME/.config/app/app.conf}"; }\nfix x\n'
        self.assertEqual(len(self.notes(text)), 1)

    def test_a_definition_isnt_a_call(self):
        for text in ('fix() {\n  rm -f "$1"\n}\n', 'function fix {\n  rm -f "$1"\n}\n', 'function fix() {\n  rm -f "$1"\n}\n'):
            with self.subTest(text):
                self.assertEqual(len(self.unknown(text)), 1)

    def test_after_a_shift_arguments_are_unknown(self):
        self.write(".config/app/app.conf")
        before = 'fix() {\n  local file=$1\n  shift\n  rm -f "$file"\n}\nfix ~/.config/app/app.conf x\n'
        self.assertEqual(len(self.notes(before)), 1)
        after = 'fix() {\n  shift\n  rm -f "$1"\n}\nfix x ~/.config/app/app.conf\n'
        self.assertEqual(len(self.unknown(after)), 1)
        looped = 'fix() {\n  while (( $# )); do\n    rm -f "$1"\n    shift\n  done\n}\nfix ~/.config/app/app.conf x\n'
        self.assertEqual(len(self.unknown(looped)), 1)
        reset = 'fix() {\n  set -- "$HOME/.x"\n  rm -f "$1"\n}\nfix ~/.config/app/app.conf\n'
        self.assertEqual(len(self.unknown(reset)), 1)

    def test_a_function_that_never_settles_is_unknown(self):
        text = 'deeper() {\n  rm -f "$1"\n  deeper "$1/x"\n}\ndeeper ~/.config\n'
        self.assertEqual(len(self.unknown(text)), 1)

    def test_a_pattern_is_cut_from_a_known_value(self):
        self.write(".config/app/app.conf")
        for word in (
            "${name##*/}", "${long#/usr/share/}", "${backup%.bak}", "${backup%%.*}.conf",
            '${dir#"$prefix"/}.conf', "${missing%x}app.conf",
        ):
            text = (
                "name=/usr/share/x/app.conf\nlong=/usr/share/app.conf\nbackup=app.conf.bak\n"
                f'dir=/usr/share/app\nprefix=/usr/share\nmissing=\nrm -f "$HOME/.config/app/{word}"\n'
            )
            with self.subTest(word):
                self.assertEqual(self.notes(text), [
                    "migrations/1.sh may remove ~/.config/app/app.conf It looks like it removes the file on line 7. It differs from Omarchy's default.",
                ])

    def test_the_shortest_and_longest_matches_differ(self):
        self.assertEqual(impact.cut("a/b/c", "#", "*/"), "b/c")
        self.assertEqual(impact.cut("a/b/c", "##", "*/"), "c")
        self.assertEqual(impact.cut("a.b.c", "%", ".*"), "a.b")
        self.assertEqual(impact.cut("a.b.c", "%%", ".*"), "a")
        self.assertEqual(impact.cut("abc", "#", "x"), "abc")

    def test_a_pattern_it_cant_read_is_unknown(self):
        for word in ("${name##$(pick)}", "${name#$prefix}", '${name##"*"}', "${name/x/y}", "${name:1}"):
            with self.subTest(word):
                text = f'name=/usr/share/x/app.conf\nrm -f "$HOME/.config/app/{word}"\n'
                self.assertEqual(len(self.unknown(text)), 1)

    def test_a_command_that_only_prints_writes_nothing(self):
        self.write(".config/app/app.conf")
        self.assertEqual(self.findings("echo rm -f ~/.config/app/app.conf\ncommand -v rm\n"), [])

    def test_a_forced_link_onto_a_file_of_yours_is_a_note(self):
        self.write(".config/app/app.conf")
        for command in (
            'ln -sfn "$OMARCHY_PATH/config/app/app.conf" ~/.config/app/app.conf',
            'ln --force -s /usr/share/x/app.conf ~/.config/app/',
            'ln -sf /usr/share/x/app.conf ~/.config/app',
        ):
            with self.subTest(command):
                self.assertEqual(self.notes(command + "\n"), [
                    "migrations/1.sh may edit ~/.config/app/app.conf It looks like it edits the file on line 1. It differs from Omarchy's default.",
                ])

    def test_a_link_without_force_writes_nothing(self):
        self.write(".config/app/app.conf")
        self.assertEqual(self.findings("ln -s /usr/share/x/app.conf ~/.config/app/app.conf\n"), [])

    def test_a_link_that_already_points_there_says_nothing(self):
        (self.home / ".claude/skills").mkdir(parents=True)
        (self.home / ".claude/skills/omarchy").symlink_to("/usr/share/omarchy/default/agents/skills/omarchy")
        text = 'ln -sfn "$OMARCHY_PATH/default/agents/skills/omarchy" ~/.claude/skills/omarchy\n'
        self.assertEqual(self.findings(text), [])
        self.assertEqual(len(self.notes(text.replace("agents/skills", "other"))), 1)

    def test_a_link_with_n_replaces_a_link_to_a_folder(self):
        (self.home / "skills").mkdir()
        (self.home / "current").symlink_to(self.home / "skills")
        self.assertEqual(self.notes("ln -sfn /usr/share/x ~/current\n"), [
            "migrations/1.sh may edit the folder ~/current It looks like it edits the folder on line 1.",
        ])

    def test_find_that_changes_what_it_finds_in_your_files_is_unknown(self):
        self.write(".config/app/app.conf")
        for command in ("find ~/.config/app -name '*.conf' -delete", "find ~/.config/app -type f -exec sed -i s/a/b/ {} +"):
            with self.subTest(command):
                self.assertEqual(self.unknown(command + "\n"), [
                    "Couldn't tell which files migrations/1.sh writes on line 1, so check it by hand.",
                ])

    def test_find_that_runs_a_command_that_writes_nothing_says_nothing(self):
        self.write(".config/app/app.conf")
        self.assertEqual(self.findings("find ~/.config/app -name x -exec grep -l foo {} +\n"), [])
        for command in ("-exec rm {} \\;", "-execdir sudo rm {} +", "-exec sh -c 'rm \"$1\"' _ {} \\;"):
            with self.subTest(command):
                self.assertEqual(len(self.unknown(f"find ~/.config/app -name x {command}\n")), 1)

    def test_find_elsewhere_or_only_listing_says_nothing(self):
        self.write(".config/app/app.conf")
        self.write(".local/state/omarchy/x.json")
        text = (
            "find ~/.config/app -name '*.conf'\nfind /etc/app -delete\nfind ~/.local/state/omarchy -delete\n"
            "find ~/.config/missing -delete\nsudo find \"$dir\" -delete\n"
        )
        self.assertEqual(self.findings(text), [])

    def test_a_folder_says_so(self):
        self.write(".config/app/app.conf")
        self.assertEqual(self.notes("rm -rf ~/.config/app\n"), ["migrations/1.sh may remove the folder ~/.config/app It looks like it removes the folder on line 1."])

    def test_a_migration_it_cant_read_is_unknown(self):
        self.assertEqual(self.unknown("echo 'never closed\n"), ["Couldn't read which files migrations/1.sh writes, so check it by hand."])

    def test_it_counts_the_migrations_it_read(self):
        (self.base / "target/migrations/2.sh").write_text('rm -f "$1"\n')
        (self.base / "target/migrations/3.sh").write_text("echo 'never closed\n")
        checked = {}
        findings = self.findings("true\n", checked)
        self.assertEqual(checked, {"edits": {"pendingMigrations": 2}})
        self.assertEqual([finding.partial for finding in findings], [True, True])

    def test_with_every_migration_unreadable_nothing_is_counted(self):
        checked = {}
        findings = self.findings("echo 'never closed\n", checked)
        self.assertEqual(checked, {})
        self.assertFalse(findings[0].partial)

    def test_a_redirect_is_not_a_package(self):
        self.assertEqual(impact.package_commands("omarchy-pkg-drop a >~/log 2>&1\n"), [("drop", ["a"], False)])


def old_braces(word):
    """braces() as it was before 040: every list spelled out, with no limit. The reference for what it spells."""
    index = word.find("{")
    while index >= 0:
        end = impact.brace_end(word, index + 1)
        inner = word[index + 1 : end - 1]
        if word[index - 1 : index] != "$" and word[end - 1] == "}" and "," in inner and "{" not in inner:
            return [out for part in inner.split(",") for out in old_braces(word[:index] + part + word[end:])]
        index = word.find("{", end if word[index - 1 : index] == "$" else index + 1)
    return [word]


def old_same_actions(one, other):
    """same_actions() as it was before 042: every pair of binds looked at. The reference for what it says."""
    def same(a, b):
        return a.command == b.command or (bool(a.description) and a.description == b.description)
    return all(any(same(a, b) for b in other) for a in one) and all(any(same(b, a) for a in one) for b in other)


def old_moves(cur, tgt, changed, arrived):
    """How compare_bindings found moves before 042: each changed chord against every arrived one."""
    moved = {}
    for chord in sorted(changed):
        for other in sorted(arrived - {chord}):
            if old_same_actions(cur[chord], tgt[other]):
                moved[chord] = other
                break
    return moved


# What names a package removal, as the command read it before 044: one search whose
# pacman branch retried the greedy rest behind every name. The reference for what
# names_removal() says.
OLD_NAMES_REMOVAL = re.compile(
    r"\bomarchy-pkg-(?:drop|remove)\b|\bomarchy pkg (?:drop|remove)\b"
    r"|\b(?:pacman|yay|paru)\b.*[\s\"'](?:-[a-zA-Z]*R|--remove)"
)


def old_package_action(words):
    """package_action() as it was before 043: the rest of the command copied for every
    word, and the shell-string, pacman and reached-file scans run again for each. The
    reference for what a command says.
    """
    reached = []
    for index, word in enumerate(words):
        name, rest = word.rsplit("/", 1)[-1], words[index + 1 :]
        if name == "omarchy" and rest[:1] == ["pkg"]:
            name, rest = "-".join([name, *rest[:2]]), rest[2:]
        if name in impact.PACKAGE_DROPS or (name in impact.PACMANS and impact.pacman_removes(rest)):
            return "drop", rest
        if name in impact.PACKAGE_ADDS:
            return "add", rest
        shell_string = name == "eval" or (name in ("bash", "sh") and any(impact.SHELL_STRING_FLAG.fullmatch(part) for part in rest))
        if shell_string and any(OLD_NAMES_REMOVAL.search(part) for part in rest):
            return "unread", []
        if name in impact.SHELLS:
            reached += [part for part in rest if impact.RELEASE_FILE.fullmatch(part)]
        if impact.RELEASE_FILE.fullmatch(word) and words[:index] in ([], ["sudo"]):
            reached.append(word)
        if name.startswith("omarchy-"):
            reached.append(name)
    return ("reach", reached) if reached else None


def same_reach(one):
    """A reach answer with one of each file name, keeping the first of each.

    Before 043 a word after two shells was named once per shell. What a reader
    says for files is deduped by name on the way out, so one of each counts.
    """
    spelled, first = [], set()
    for value in one:
        if value not in first:
            first.add(value)
            spelled.append(value)
    return spelled


def at_limit(shape):
    """shape(n) for the largest n, by doubling, that is no longer than the size limit."""
    n = 1
    while len(shape(n * 2)) <= impact.LARGEST_SCRIPT:
        n *= 2
    return shape(n)


UNREAD_MIGRATION = ["Couldn't read which files migrations/1.sh writes, so check it by hand."]


class Deadline(Exception):
    pass


# 045: a shape whose old reader read it in under 60 seconds on a fast machine has a
# deadline of its own, under the old reader's time and well over the new one's, so
# the test fails without the fix. Seconds of CPU at the size limit, old -> new:
SHAPE_DEADLINES = {
    "package commands: a long word of pacman names": 5,  # 044: 42 -> 0.01
    "reached files: a file of pacman names": 5,  # 044: 45 -> 0.01
    "package commands: a long command of pacman": 5,  # 043: 34 -> 0.2
    "package commands: a guard before a drop": 5,  # 043: 19.5 -> 0.2
    "package commands: a long command of omarchy pkg": 1.5,  # 043: 3.4 -> 0.2
    "defaults: shortcuts that could move": 10,  # 042: 47 -> 1.5
    "defaults: shortcuts that never move": 5,  # 042: 12.4 -> 0.5
    "migrations: patterns of many brackets": 2,  # 042: 6.1 -> 0.2
    "migrations: a guard before a write": 5,  # 050: 12.6 -> 0.1
    "package commands: a list dropped many times": 5,  # 050: 16.5 and 500 MB -> 0.1
    "package commands: many lists of one long loop": 5,  # 050: 31.5 -> 0.1
}


class BoundedReading(unittest.TestCase):
    """What a release's text holds never makes reading it cost much more than its size. See 040 and 042."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        (self.home / ".config/app").mkdir(parents=True)
        (self.home / ".config/app/app.conf").write_text("colour = red\n")
        (self.base / "current").mkdir()
        (self.base / "target/migrations").mkdir(parents=True)
        (self.base / "target/bin").mkdir()

    def within(self, seconds):
        """Fails the test, instead of hanging it, when what follows takes longer than seconds."""
        def stop(*_):
            raise Deadline(f"took more than {seconds} seconds")
        previous = signal.signal(signal.SIGALRM, stop)
        signal.setitimer(signal.ITIMER_REAL, seconds)
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)

    def findings(self, migration):
        (self.base / "target/migrations/1.sh").write_text(migration)
        return impact.compare_edits(self.base / "current", self.base / "target", self.home, {})

    def unknown(self, migration):
        return titles(self.findings(migration), "unknown")

    def defaults(self, current, target):
        """The bindings findings for these default files, with none of yours."""
        for tree, text in (("current", current), ("target", target)):
            folder = self.base / tree / "default/hypr"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "bindings.lua").write_text(text)
        return impact.compare_bindings(
            impact.parse_defaults(self.base / "current", "installed"),
            impact.parse_defaults(self.base / "target", "release"),
            impact.Parsed(),
        )

    def reasons(self, notes, findings, migration=None):
        (self.base / "target" / impact.NOTES).write_text(notes)
        if migration is not None:
            (self.base / "target/migrations/1.sh").write_text(migration)
        impact.give_reasons(findings, self.base / "target")
        return [finding.reason and finding.reason.reference for finding in findings]

    def removes(self, migration):
        """What the packages check makes of a migration's one line."""
        (self.base / "target/migrations/1.sh").write_text(migration)
        return impact.package_changes(self.base / "target/migrations", set())

    def reaches(self, text):
        """What the packages check makes of a migration reaching a non-shell-script file."""
        (self.base / "target/bin/omarchy-thing").write_text(text)
        return self.removes("omarchy-thing\n")

    def test_unclosed_calls_read_at_once_as_one_computed_key(self):
        # 042, and the maintainer's second finding on 14152: each call scanned to the end of the file.
        self.within(10)
        parsed = parse('hl.bind("SUPER + A", "x")\n' + "hl.bind(" * (impact.LARGEST_SCRIPT // 8 - 4))
        self.assertEqual(list(parsed.binds), ["SUPER + A"])
        self.assertEqual(len(parsed.unread), 1)
        self.assertTrue(parsed.unread[0].expression.startswith("hl.bind(hl.bind("))

    def test_a_call_that_never_closes_is_a_computed_key_not_a_bind(self):
        # Before 042 it bound SUPER + A to an empty command.
        parsed = parse('o.bind("SUPER + B", "x", "y")\nhl.bind("SUPER + A", "x"\no.bind("SUPER + C", "x", "y")')
        self.assertEqual(list(parsed.binds), ["SUPER + B"])
        self.assertEqual([c.expression for c in parsed.unread], ['hl.bind("SUPER + A","x"o.bind("SUPER + C","x","y")'])

    def test_a_call_that_never_closes_is_a_note_when_both_versions_have_it_and_unknown_when_not(self):
        same = 'hl.bind("SUPER + B", "x")\nhl.bind("SUPER + A", "x"\n'
        self.assertEqual(titles(self.defaults(same, same), "note"), ["1 computed key not compared."])
        # The rest of the file is in the expression, so a change after it is a difference.
        found = titles(self.defaults(same, same + 'hl.bind("SUPER + C", "y")\n'), "unknown")
        self.assertEqual(len(found), 2)
        self.assertIn('hl.bind("SUPER + A","x"hl.bind("SUPER + C","y")', found[1])

    def test_calls_inside_calls_past_the_budget_are_one_computed_key(self):
        self.within(10)
        depth = impact.LARGEST_SCRIPT // 9
        parsed = parse('hl.bind("SUPER + A", "x")\n' + "hl.bind(" * depth + ")" * depth)
        self.assertEqual(list(parsed.binds), ["SUPER + A"])
        # The outer calls each spend most of the file, until one holds the rest.
        self.assertLess(len(parsed.unread), 5)
        self.assertEqual(len(parsed.unread[-1].expression), len(impact.tidy("hl.bind(" * (depth - len(parsed.unread) + 1))) + depth)
        # Inside the budget each one is read, as before.
        self.assertEqual(len(parse("hl.bind(" * 50 + ")" * 50).unread), 50)

    def test_a_computed_key_too_long_to_show_is_cut_short_in_its_title(self):
        found = self.defaults('hl.bind("SUPER + B", "x")\n', 'hl.bind("SUPER + B", "x")\nhl.bind(' + "k" * 500)
        title = titles(found, "unknown")[0]
        self.assertIn("hl.bind(" + "k" * (impact.LONGEST_SHOWN - 8) + "…", title)
        self.assertLess(len(title), 200)

    def test_a_call_named_in_a_string_is_not_a_call(self):
        parsed = parse('o.bind("SUPER + A", "Run", "echo hl.bind(\\"SUPER + B\\", \\"x\\")")')
        self.assertEqual(list(parsed.binds), ["SUPER + A"])
        self.assertEqual(parsed.unread, [])

    def test_a_lua_file_over_the_size_limit_is_unknown(self):
        small = 'hl.bind("SUPER + A", "x")\n'
        (self.base / "target/default/hypr").mkdir(parents=True)
        (self.base / "target/default/hypr/big.lua").write_text("--" + "x" * impact.LARGEST_SCRIPT + "\n" + small)
        found = self.defaults(small, small)
        self.assertEqual(titles(found, "unknown"), [(
            f"default/hypr/big.lua is over {impact.LARGEST_SCRIPT // 1024} KiB, so it wasn't read, "
            "and keys bound in it weren't compared."
        )])
        self.assertTrue(found[-1].partial)

    def test_defaults_only_in_files_over_the_size_limit_are_no_readable_bindings(self):
        (self.base / "target/default/hypr").mkdir(parents=True)
        (self.base / "target/default/hypr/bindings.lua").write_text('hl.bind("SUPER + A", "x")\n' + "-" * impact.LARGEST_SCRIPT)
        with self.assertRaises(impact.UnusableTree):
            impact.parse_defaults(self.base / "target", "release")

    def test_an_unbind_costs_no_more_than_what_it_removes(self):
        self.within(10)
        n = 20000
        parsed = parse('hl.bind("SHIFT + A", "x")\n' * n + 'hl.bind("A + SHIFT", "y")\nhl.unbind("A + SHIFT")\n' * n)
        self.assertEqual([bind.command for bind in parsed.binds["SHIFT + A"]], ["x"] * n)

    def test_binds_keep_their_order_through_unbinds(self):
        parsed = parse(
            'hl.bind("SHIFT + A", "a")\nhl.bind("A + SHIFT", "b")\nhl.bind("SHIFT + A", "c")\n'
            'hl.unbind("A + SHIFT")\nhl.bind("A + SHIFT", "d")\nhl.bind("SUPER + B", "e")\nhl.unbind("all")\n'
            'hl.bind("SUPER + C", "f")\nhl.bind("SUPER + B", "g")\n'
        )
        self.assertEqual({c: [b.command for b in bs] for c, bs in parsed.binds.items()}, {"SUPER + C": ["f"], "SUPER + B": ["g"]})
        parsed = parse('hl.bind("SHIFT + A", "a")\nhl.bind("A + SHIFT", "b")\nhl.bind("SHIFT + A", "c")\nhl.unbind("A + SHIFT")\n')
        self.assertEqual([b.command for b in parsed.binds["SHIFT + A"]], ["a", "c"])

    def test_many_computed_keys_cost_no_more_than_their_number(self):
        self.within(5)
        n = 14000
        target = 'hl.bind("SUPER + A", "x")\n' + "".join(f"hl.bind(k{i}, x)\n" for i in range(n))
        self.assertEqual(len(titles(self.defaults('hl.bind("SUPER + A", "x")\n', target), "unknown")), n)

    def test_same_actions_says_what_it_said_before(self):
        rng = random.Random(42)

        def binds():
            return [impact.Bind(rng.choice(["", "a", "b"]), rng.choice(["x", "y", "z"])) for _ in range(rng.randint(0, 4))]

        for _ in range(20000):
            one, other = binds(), binds()
            self.assertEqual(impact.same_actions(one, other), old_same_actions(one, other), (one, other))

    def test_moves_are_found_as_before(self):
        rng = random.Random(42)

        def chords(prefix):
            return {
                f"{prefix}{n}": [impact.Bind(rng.choice(["", "a", "b", "c"]), rng.choice("wxyz")) for _ in range(rng.randint(1, 3))]
                for n in range(rng.randint(0, 6))
            }

        for _ in range(3000):
            cur, tgt = chords(rng.choice("AB")), chords(rng.choice("AB"))
            changed = {c for c in cur if c not in tgt or not old_same_actions(cur[c], tgt[c])}
            arrived = {c for c in tgt if c not in cur or not old_same_actions(cur[c], tgt[c])}
            self.assertEqual(impact.moves(cur, tgt, changed, arrived), old_moves(cur, tgt, changed, arrived))

    def test_moves_past_the_budget_are_unknown(self):
        self.within(20)
        n = 4000
        current = "".join(f'hl.bind("SUPER + A{i}", "x")\nhl.bind("SUPER + A{i}", "y{i}")\n' for i in range(n))
        target = "".join(f'hl.bind("SUPER + B{i}", "x")\n' for i in range(n))
        self.assertIn(
            "Too many default shortcuts changed to tell which of them move.", titles(self.defaults(current, target), "unknown")
        )

    def test_notes_over_the_size_limit_give_no_reason(self):
        def finding():
            return impact.Finding("packages", impact.ATTENTION, "", [], about=(("package", "fictional-editor"),))

        notes = "- Remove fictional-editor by @someone in #1\n"
        self.assertEqual(self.reasons(notes, [finding()]), ["#1"])
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.reasons(notes + "#" * impact.LARGEST_SCRIPT, [finding()]), [None])
        self.assertIn("over 256 KiB", err.getvalue())

    def test_a_migration_over_the_size_limit_says_nothing_it_does(self):
        migration = self.base / "target/migrations/1.sh"
        migration.write_text("echo 'Remove the editor'\n" + "#" * impact.LARGEST_SCRIPT)
        self.assertIsNone(impact.description(migration))
        migration.write_text("echo 'Remove the editor'\r" + "#" * 100)
        self.assertEqual(impact.description(migration), "Remove the editor")

    def test_changes_are_found_by_name_as_before(self):
        # The index finds what change_names finds by looking at every change.
        rng = random.Random(42)
        words = ["Remove", "Replace", "Drop", "a", "b.c", "a.", "a-b", "@a", "a+", "A", "x,", "é", ".", "Super + A", "SHIFT+a", "go"]
        names = ["a", "b", "b.c", "a-b", "@a", "a+", "é", "go", "x", "SUPER + A", "SHIFT + A", "Remove a", "a b", ""]
        for _ in range(500):
            entries = [(n, " ".join(rng.choice(words) for _ in range(rng.randint(0, 6))), f"#{n}") for n in range(rng.randint(0, 8))]
            index = impact.note_index(entries)
            for kind in ("package", "command", "migration", "keys"):
                for name in names:
                    expected = [at for at, (_, text, _) in enumerate(entries) if name and impact.change_names(text, kind, name)]
                    self.assertEqual(impact.naming(entries, index, kind, name), expected, (kind, name, entries))

    def test_a_cut_pays_for_each_place_it_tries(self):
        # 042: 040's budget counted what a cut kept, not the fnmatch it ran for each place.
        # 4,000 cuts of 64 values of 4,000 characters, in 56 KB, took about 20 s.
        self.within(5)
        script = "x=~/" + "c" * 3960 + "{a,b}" * 6 + "\n" + "y=${x##*a*b}\n" * 4000 + "rm $y\n"
        self.assertEqual(self.unknown(script), UNREAD_MIGRATION)

    def test_a_long_pattern_is_paid_for_before_it_is_made(self):
        self.within(10)
        self.assertEqual(self.unknown("x=~/a\n" + "".join(f"y=${{x##{'[a' * 2000}{i}}}\n" for i in range(30)) + "rm $y\n"), UNREAD_MIGRATION)

    def test_cuts_still_read_as_before(self):
        self.assertEqual(impact.expansions("${x##*/}", {"x": [("~/.config/app/app.conf", True)]}, self.home), [("app.conf", True)])
        self.assertEqual(impact.expansions("${x%.*}", {"x": [("a.b.c", True)]}, self.home), [("a.b", True)])

    def test_thirty_lists_in_a_word_are_only_known_when_it_runs_at_once(self):
        # The marketplace's review of 0.3.1: 2^30 words were spelled out before the limit was checked.
        self.within(5)
        self.assertIsNone(impact.braces("~/.config/x" + "{a,b}" * 30))
        self.assertEqual(impact.expansions("~/.config/x" + "{a,b}" * 30, {}, self.home), [("", False)])
        self.assertEqual(self.unknown("rm ~/.config/x" + "{a,b}" * 30 + "\n"), [
            "Couldn't tell which files migrations/1.sh writes on line 1, so check it by hand."
        ])

    def test_a_list_of_too_many_is_not_built(self):
        self.within(5)
        self.assertIsNone(impact.braces("{" + ",".join(map(str, range(10**6))) + "}"))

    def test_lists_are_spelled_as_before_up_to_the_limit(self):
        rng = random.Random(40)
        for _ in range(20000):
            word = "".join(rng.choice("{},$ab") for _ in range(rng.randint(0, 12)))
            before = old_braces(word)
            self.assertEqual(impact.braces(word), before if len(before) <= impact.MOST_EXPANSIONS else None, word)

    def test_sixty_four_lists_are_still_spelled_out(self):
        self.assertEqual(len(impact.braces("{a,b}" * 6)), 64)
        self.assertIsNone(impact.braces("{a,b}" * 6 + "{c,d}"))

    def test_a_variable_holds_at_most_sixty_four_values_and_then_one_only_known_when_it_runs(self):
        held = []
        impact.held_too(held, [(str(n), True) for n in range(100)])
        self.assertEqual(held, [(str(n), True) for n in range(64)] + [("", False)])
        impact.held_too(held, [("more", True)])
        self.assertEqual(len(held), 65)

    def test_a_variable_set_too_many_times_is_only_known_when_it_runs(self):
        # Never clear: the file past the 64th value could be one of yours.
        script = "".join(f"x=~/.config/other{n}\n" for n in range(100)) + "x=~/.config/app/app.conf\nrm $x\n"
        findings = self.findings(script)
        self.assertEqual(titles(findings, "unknown"), [
            "Couldn't tell which files migrations/1.sh writes on line 102, so check it by hand."
        ])

    def test_a_value_longer_than_any_path_is_only_known_when_it_runs(self):
        variables = {"x": [("a" * impact.LONGEST_PATH, True)]}
        self.assertEqual(impact.expansions("$x", variables, self.home), [("a" * impact.LONGEST_PATH, True)])
        self.assertEqual(impact.expansions("$x/b", variables, self.home), [("", False)])

    def test_a_migration_over_the_size_limit_is_unknown(self):
        script = "sed -i s/a/b/ ~/.config/app/app.conf\n" + "#" * impact.LARGEST_SCRIPT
        self.assertEqual(self.unknown(script), UNREAD_MIGRATION)
        self.assertEqual(self.unknown(script[: impact.LARGEST_SCRIPT]), [])

    def test_a_migration_over_the_size_limit_is_unread_for_packages(self):
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n" + "#" * impact.LARGEST_SCRIPT)
        self.assertEqual(impact.package_changes(self.base / "target/migrations", set()), ({}, {("1.sh",)}))

    def test_a_command_it_reaches_over_the_size_limit_is_unread(self):
        (self.base / "target/bin/omarchy-tool").write_text("#!/bin/bash\nomarchy-pkg-drop a\n" + "#" * impact.LARGEST_SCRIPT)
        (self.base / "target/migrations/1.sh").write_text("omarchy-tool\n")
        self.assertEqual(
            impact.package_changes(self.base / "target/migrations", set()), ({}, {("1.sh", "bin/omarchy-tool")})
        )

    def test_a_script_nested_too_deep_to_read_is_unknown(self):
        self.assertEqual(self.unknown("rm " + "${x:-" * 2000 + "y" + "}" * 2000 + "\n"), UNREAD_MIGRATION)
        (self.base / "target/migrations/1.sh").write_text("echo " + "$(" * 2000 + ")" * 2000 + "\nomarchy-pkg-drop a\n")
        self.assertEqual(impact.package_changes(self.base / "target/migrations", set()), ({}, {("1.sh",)}))

    def test_functions_defined_too_deep_inside_each_other_are_unknown(self):
        deepest = impact.MOST_NESTED_FUNCTIONS
        nested = "".join(f"f{n}() {{\n" for n in range(deepest)) + "rm ~/.config/app/app.conf\n" + "}\n" * deepest
        self.assertEqual(self.unknown(nested), [])
        deeper = "".join(f"f{n}() {{\n" for n in range(deepest + 1)) + "rm ~/.config/app/app.conf\n" + "}\n" * (deepest + 1)
        self.assertEqual(self.unknown(deeper), UNREAD_MIGRATION)

    def test_an_argument_past_nine_that_the_function_names_is_still_read(self):
        script = 'f() { rm "${10}"; }\nf 1 2 3 4 5 6 7 8 9 ~/.config/app/app.conf\n'
        self.assertEqual([finding.title for finding in self.findings(script)], [
            "migrations/1.sh may remove ~/.config/app/app.conf"
        ])

    def test_a_substitution_with_no_command_names_no_path_and_the_run_goes_on(self):
        # 041: $(<file) has no command, and stopped the whole run with IndexError.
        for script in ("x=$(<~/.config/app/app.conf)\nrm ~/.config/app/app.conf\n", "x=$( )\nrm ~/.config/app/app.conf\n"):
            with self.subTest(script):
                self.assertEqual([finding.title for finding in self.findings(script)], [
                    "migrations/1.sh may remove ~/.config/app/app.conf"
                ])

    def test_values_over_the_budget_for_the_whole_script_are_unknown(self):
        # 040's review: 64 values of almost 4096 characters in each of 19,000 variables
        # fit in 256 KiB and took about 5 GB.
        self.within(30)
        script = "v0=~/" + "a" * 3800 + "{a,b}" * 6 + "\n" + "".join(f"v{i}=${{v0}}x\n" for i in range(1, 19000)) + "rm $v1\n"
        self.assertLessEqual(len(script), impact.LARGEST_SCRIPT)
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        self.assertEqual(self.unknown(script), UNREAD_MIGRATION)
        self.assertLess(tracemalloc.get_traced_memory()[1], 100 * 1024 * 1024)

    def test_the_budget_holds_for_one_script_at_a_time(self):
        self.assertIsNone(impact.budget_left.get())
        self.findings("rm ~/.config/app/app.conf\n")
        self.assertIsNone(impact.budget_left.get())

    def crafted_runs(self):
        """Each crafted shape at the size limit, by name, ready to read."""
        shapes = {
            "lists": lambda n: "rm ~/.config/x" + "{a,b}" * n + "\n",
            "a variable set and used many times": lambda n: "".join(f"x=~/.config/a{i}\n" for i in range(n)) + "rm $x\n" * n,
            "nested braces": lambda n: "rm " + "{" * n + "}" * n + "\n",
            "values that grow": lambda n: "v0=~/.config\n" + "".join(f"v{i}=$v{i - 1}/a{i}\n" for i in range(1, n)) + f"rm $v{n - 1}\n",
            "many calls": lambda n: 'f() { rm "$1"; }\n' + "".join(f"f ~/.config/a{i}\n" for i in range(n)),
            "a call of many arguments": lambda n: 'f() { rm "$1"; }\nf ' + " ".join(f"a{i}" for i in range(n)) + "\n" + "f x\n" * n,
            "a spread": lambda n: 'g() { rm "$1"; }\nf() { g "$@" ' + " ".join(f"a{i}" for i in range(n)) + "; }\nf ~/.config/x\n",
            "a chain of functions": lambda n: "".join(f'f{i}() {{ f{i + 1} "$1" "$1"; }}\n' for i in range(n)) + f'f{n}() {{ rm "$1"; }}\nf0 ~/.config/a\n',
            "a long loop": lambda n: "for x in " + " ".join(f"~/.config/a{i}" for i in range(n)) + "; do rm $x; done\n",
            "many variables of long values": lambda n: (
                "v0=~/" + "a" * 3800 + "{a,b}" * 6 + "\n" + "".join(f"v{i}=${{v0}}x\n" for i in range(1, n)) + "rm $v1\n"
            ),
            # 042: a cut tries every place it could cut, and fnmatch makes a regex of each pattern.
            "cuts of long values": lambda n: (
                "".join(f"x=~/{'c' * 2000}{i}\n" for i in range(64)) + "y=${x##*a*b}\n" * n + "rm $y\n"
            ),
            "patterns of many brackets": lambda n: (
                "x=~/a\n" + "".join(f"y=${{x##{'[a' * 1000}{i}}}\n" for i in range(n)) + "rm $y\n"
            ),
            "many short patterns": lambda n: "x=~/abc\n" + "".join(f"y=${{x##*{i}}}\n" for i in range(n)) + "rm $y\n",
            # 050: a command's block words were dropped one copy at a time.
            "a guard before a write": lambda n: "! " * n + "rm ~/.config/a\n",
        }
        # 043: the rest of a command was copied for every word, and for each bash, sh,
        # eval or pacman word that rest was scanned again, so one command of N such
        # words cost N². 50,000 bash words took minutes to read. Each now reads in
        # one pass, and so does a guard before the command's head, whose words the
        # reader used to drop one copy at a time.
        # The shape of one bash word is at least 50,000 of them at the size limit.
        # 044: the removal-naming scan retried the rest behind every pacman name, so
        # one word of N names cost N² as well, its 35,000 names about 2 minutes. The
        # word here is one bash -c argument of names, and the reached file one that
        # isn't a shell script, each at the size limit.
        commands = {
            "a long command of bash": lambda n: "bash " * n,
            "a long command of sh": lambda n: "sh -c x " * n,
            "a long command of eval": lambda n: "eval x " * n,
            "a long command of omarchy pkg": lambda n: "omarchy pkg list " * n,
            "a long command of pacman": lambda n: "pacman -Q " * n,
            "a guard before a drop": lambda n: "! " * n + "omarchy-pkg-drop a\n",
            # 050: each list's names, and each loop's words, would be read again for every
            # drop of it, or every list it fills: N² names. They are capped at the length.
            "a list dropped many times": lambda n: (
                "x=(" + " ".join(f"p{i}" for i in range(n)) + ")\n" + 'omarchy-pkg-drop "${x[@]}"\n' * (n // 4)
            ),
            "many lists of one long loop": lambda n: (
                "for p in " + " ".join(f"p{i}" for i in range(n)) + "; do :; done\n"
                + "".join(f'x{i}+=("$p")\n' for i in range(n // 2))
            ),
            "a long word of pacman names": lambda n: "bash -c '" + "pacman " * n + "'\n",
        }
        reached = {
            "a file of pacman names": lambda n: "#!/usr/bin/python3\n" + "pacman " * n,
        }
        lua = 'hl.bind("SUPER + Z", "z")\n'
        defaults = {
            "unclosed calls": lambda n: lua + "hl.bind(" * n,
            "calls inside calls": lambda n: lua + "hl.bind(" * n + ")" * n,
            "binds inside a command": lambda n: lua + 'hl.bind("SUPER + A", ' * n + ")" * n,
            "unbinds of another spelling": lambda n: (
                lua + 'hl.bind("SHIFT + A", "x")\n' * n + 'hl.bind("A + SHIFT", "y")\nhl.unbind("A + SHIFT")\n' * n
            ),
            "computed keys": lambda n: lua + "".join(f"hl.bind(k{i}, x)\n" for i in range(n)),
            "a string that never closes": lambda n: lua + '"' + '\\"' * n,
            "long brackets": lambda n: lua + "[" + "=" * n + "x" + "[" * n,
            "a comment that never closes": lambda n: lua + "--[" + "=" * n,
            "descriptions": lambda n: lua + 'hl.bind("SUPER + A", "x", {description="' + "description='" * n + "})",
            "helpers": lambda n: lua + "function o.bind_thing() end\n" * n,
            "shortcuts that never move": lambda n: lua + "".join(
                f'hl.bind("SUPER + B{i}", "x")\nhl.bind("SUPER + B{i}", "y")\nhl.bind("SUPER + B{i}", "z{i}")\n'
                for i in range(n)
            ),
            "shortcuts that could move": lambda n: lua + "".join(f'hl.bind("SUPER + B{i}", "x")\n' for i in range(n)),
        }

        # The installed defaults are crafted too, for the shapes that compare chords.
        def current(n):
            return lua + "".join(f'hl.bind("SUPER + A{i}", "x")\nhl.bind("SUPER + A{i}", "y{i}")\n' for i in range(n))

        notes = {
            "changes and packages": lambda n: "".join(f"- Remove p{i} by @a in #{i}\n" for i in range(n)),
            "changes and keys": lambda n: "".join(f"- Move Super + {i} by @a in #{i}\n" for i in range(n)),
            "changes and migrations": lambda n: "".join(f"- Do {i} by @a in #{i}\n" for i in range(n)),
            "a change of many names": lambda n: "- Remove " + "a.b." * n + " by @a in #1\n",
            "a change of many keys": lambda n: "- " + "SUPER + " * n + "A by @a in #1\n",
            "many by": lambda n: "- x" + " by @a, @b in" * n + " q\n",
        }

        def finding(kind, name):
            return impact.Finding("packages", impact.ATTENTION, "", [], about=((kind, name),))

        def findings(n):
            return [
                *(finding("package", f"q{i}") for i in range(n)),
                *(finding("keys", f"SUPER + {i}") for i in range(n)),
                *(finding("command", f"c{i}") for i in range(n)),
                *(finding("migration", "migrations/1.sh") for _ in range(n)),
            ]

        # Each text is made before the clock starts.
        installed, first_line = at_limit(current), at_limit(lambda n: "echo " + "'Do 1'" * n + "\n")
        texts = {kind: {name: at_limit(shape) for name, shape in group.items()} for kind, group in (
            ("migrations", shapes), ("defaults", defaults), ("notes", notes), ("commands", commands), ("reached", reached)
        )}
        runs = {f"migrations: {name}": partial(self.findings, text) for name, text in texts["migrations"].items()}
        for name, text in texts["commands"].items():
            runs[f"package commands: {name}"] = partial(self.removes, text)
        for name, text in texts["reached"].items():
            runs[f"reached files: {name}"] = partial(self.reaches, text)
        for name, text in texts["defaults"].items():
            runs[f"defaults: {name}"] = partial(self.defaults, installed, text)
        for name, text in texts["notes"].items():
            runs[f"notes: {name}"] = partial(self.reasons, text, findings(10000), "echo 'Do 1'\n")
        runs["notes: a long first line"] = partial(
            self.reasons, texts["notes"]["changes and migrations"], findings(10000), first_line
        )
        return runs

    def test_every_crafted_shape_at_the_size_limit_reads_in_seconds_and_bounded_memory(self):
        runs = self.crafted_runs()
        self.assertLessEqual(set(SHAPE_DEADLINES), set(runs))
        # Each shape is timed on its own, as tracemalloc makes it several times slower,
        # and then its memory is measured in a pass of its own, which the timed pass has
        # shown ends.
        for name, run in runs.items():
            with self.subTest(name):
                self.within(SHAPE_DEADLINES.get(name, 60))
                try:
                    run()
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)
                self.within(600)
                tracemalloc.start()
                try:
                    run()
                    peak = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                    signal.setitimer(signal.ITIMER_REAL, 0)
                self.assertLess(peak, 200 * 1024 * 1024)


class Commands(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        self.hooks = self.home / ".config/omarchy/hooks"
        self.hooks.mkdir(parents=True)
        (self.base / "current/bin").mkdir(parents=True)
        (self.base / "target/bin").mkdir(parents=True)
        (self.base / "current/bin/omarchy-gone").touch()
        (self.base / "current/bin/omarchy-gone-too").touch()
        (self.base / "target/bin/omarchy-gone-too").touch()

    def findings(self):
        return impact.compare_commands(self.base / "current", self.base / "target", self.home, {})

    def attention(self):
        return titles(self.findings(), "attention")

    def write(self, name, text="omarchy-gone\n"):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def ship(self, name, text):
        path = self.base / "current" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_finds_a_call_to_a_deleted_command(self):
        (self.hooks / "my.hook").write_text("omarchy-gone\nomarchy-gone again\n")
        self.assertEqual(len(self.attention()), 1)

    def test_a_call_names_the_file_behind_it(self):
        (self.hooks / "my.hook").write_text("omarchy-gone\n")
        findings = self.findings()
        self.assertEqual(findings[0].evidence, ["~/.config/omarchy/hooks/my.hook:1"])

    def test_a_call_names_every_line_behind_it(self):
        (self.hooks / "my.hook").write_text("start\nomarchy-gone\n# omarchy-gone\nomarchy-gone; omarchy-gone\n")
        findings = self.findings()
        self.assertEqual(findings[0].evidence, ["~/.config/omarchy/hooks/my.hook:2", "~/.config/omarchy/hooks/my.hook:4"])

    def test_line_numbers_count_what_an_editor_counts(self):
        (self.hooks / "my.hook").write_text("a\x0cb\u2028c\r\nomarchy-gone\n")
        self.assertEqual(self.findings()[0].evidence, ["~/.config/omarchy/hooks/my.hook:2"])

    def test_a_line_starting_with_a_flag_is_not_a_comment(self):
        (self.hooks / "my.hook").write_text("    --exec omarchy-gone\n")
        self.assertEqual(len(self.attention()), 1)

    def test_ignores_comments(self):
        (self.hooks / "my.hook").write_text("# omarchy-gone\n")
        (self.hooks / "my.lua").write_text("-- omarchy-gone\n")
        self.assertEqual(self.attention(), [])

    def test_ignores_commands_that_stay(self):
        (self.hooks / "my.hook").write_text("omarchy-gone-too\n")
        self.assertEqual(self.attention(), [])

    def test_ignores_backups(self):
        (self.hooks / "my.lua.bak.123").write_text("omarchy-gone\n")
        self.write(".local/bin/tool.bak")
        self.assertEqual(self.attention(), [])

    def test_ignores_git_folders(self):
        self.write(".local/bin/.git/hooks/pre-commit")
        self.assertEqual(self.findings(), [])

    def test_finds_a_call_in_the_menu_extension(self):
        self.write(".config/omarchy/extensions/omarchy-menu.jsonc", '{\n  "tools": {"action": "omarchy-gone"}\n}\n')
        self.assertEqual(self.findings()[0].evidence, ["~/.config/omarchy/extensions/omarchy-menu.jsonc:2"])

    def test_ignores_comments_in_the_menu_extension(self):
        self.write(".config/omarchy/extensions/omarchy-menu.jsonc", '{\n  // "a": {"action": "omarchy-gone"}\n}\n')
        self.assertEqual(self.attention(), [])

    def test_finds_a_call_in_each_place(self):
        places = [
            ".config/omarchy/shell.json",
            ".config/omarchy/shell.toml",
            ".config/hypr/autostart.lua",
            ".config/omarchy/plugins/demo/Widget.qml",
            ".local/bin/tool",
            ".local/bin/tool.rb",
            ".local/bin/nested/tool",
            ".config/systemd/user/tool.service",
            ".config/systemd/user/tool.timer",
            ".config/systemd/user/tool.service.d/override.conf",
            ".local/share/applications/tool.desktop",
            ".local/share/applications/nested/tool.desktop",
            *impact.STARTUP_FILES,
        ]
        for name in places:
            with self.subTest(name):
                path = self.write(name)
                self.assertEqual(self.findings()[0].evidence, [f"~/{name}:1"])
                path.unlink()

    def test_the_old_folders_still_go_by_suffix(self):
        self.write(".config/omarchy/plugins/demo/README.md")
        self.write(".config/omarchy/hooks/post-update.d/tool.sample")
        self.assertEqual(self.attention(), [])

    def test_units_turned_on_by_a_link_are_not_read_through_it(self):
        package = self.write("../packaged/omarchy-thing.service")
        wants = self.home / ".config/systemd/user/default.target.wants"
        wants.mkdir(parents=True)
        (wants / "omarchy-thing.service").symlink_to(package)
        (wants / "gone.service").symlink_to(self.base / "missing.service")
        self.assertEqual(self.findings(), [])

    def test_an_unchanged_shipped_file_is_a_note(self):
        text = "#!/bin/bash\nomarchy-gone\n"
        self.ship("install/user/first-run/tool.hook", text)
        (self.hooks / "post-update.d").mkdir()
        (self.hooks / "post-update.d/tool.hook").write_text(text)
        findings = self.findings()
        self.assertEqual(titles(findings, "attention"), [])
        self.assertEqual(len(titles(findings, "note")), 1)
        self.assertIn("Omarchy's own", findings[0].text())
        self.assertEqual(
            findings[0].evidence,
            ["~/.config/omarchy/hooks/post-update.d/tool.hook:2", "install/user/first-run/tool.hook"],
        )

    def test_an_edited_copy_needs_attention(self):
        self.ship("install/user/first-run/tool.hook", "#!/bin/bash\nomarchy-gone\n")
        (self.hooks / "tool.hook").write_text("#!/bin/bash\nomarchy-gone\n# mine\n")
        self.assertEqual(len(self.attention()), 1)

    def test_an_edit_of_the_same_size_needs_attention(self):
        self.ship("install/user/first-run/tool.hook", "#!/bin/bash\nomarchy-gone a\n")
        (self.hooks / "tool.hook").write_text("#!/bin/bash\nomarchy-gone b\n")
        self.assertEqual(len(self.attention()), 1)

    def test_a_shipped_copy_only_counts_from_the_installed_tree(self):
        (self.base / "target/install").mkdir()
        (self.base / "target/install/tool.hook").write_text("omarchy-gone\n")
        (self.hooks / "tool.hook").write_text("omarchy-gone\n")
        self.assertEqual(len(self.attention()), 1)

    def test_a_folder_linked_to_itself_finishes(self):
        (self.hooks / "my.hook").write_text("omarchy-gone\n")
        (self.hooks / "again").symlink_to(self.hooks)
        (self.hooks / "more").symlink_to(".")
        self.assertEqual(len(self.attention()), 1)

    def test_folders_linked_to_each_other_finish(self):
        one, two = self.hooks / "one", self.hooks / "two"
        one.mkdir()
        two.mkdir()
        (two / "my.hook").write_text("omarchy-gone\n")
        for link in "abcdef":
            (one / link).symlink_to(two)
            (two / link).symlink_to(one)
        self.assertEqual(len(self.attention()), 1)

    def test_a_link_to_a_folder_above_finishes(self):
        (self.hooks / "my.hook").write_text("omarchy-gone\n")
        (self.hooks / "up").symlink_to(self.home)
        self.assertEqual(len(self.attention()), 1)

    def test_a_link_to_itself_is_unknown(self):
        (self.hooks / "loop").symlink_to(self.hooks / "loop")
        self.assertEqual(self.findings()[0].level, "unknown")

    def test_a_folder_reached_twice_is_read_once(self):
        (self.home / ".config/hypr").mkdir()
        (self.home / ".config/hypr/hooks").symlink_to(self.hooks)
        (self.hooks / "my.hook").write_text("omarchy-gone\n")
        self.assertEqual(len(self.attention()), 1)

    def test_a_folder_linked_from_a_suffix_folder_is_still_read_in_full(self):
        self.write(".local/bin/tool.rb")
        (self.home / ".config/hypr").mkdir()
        (self.home / ".config/hypr/scripts").symlink_to(self.home / ".local/bin")
        self.assertEqual(self.findings()[0].evidence, ["~/.local/bin/tool.rb:1"])

    def test_a_binary_file_is_skipped(self):
        (self.hooks / "tool").write_bytes(b"\x7fELF\0\xff omarchy-gone\n")
        self.write(".local/bin/tool").write_bytes(b"\0\xff omarchy-gone\n")
        self.assertEqual(self.findings(), [])

    def test_text_that_is_not_utf8_is_read(self):
        (self.hooks / "tool").write_bytes("# caf\xe9\nomarchy-gone\n".encode("latin-1"))
        self.assertEqual(len(self.attention()), 1)

    def test_a_very_large_file_is_unknown_and_named(self):
        (self.hooks / "big").write_text("omarchy-gone\n" * 2)
        with mock.patch.object(impact, "LARGEST_SCANNED", 10):
            finding = self.findings()[0]
        self.assertEqual((finding.level, finding.evidence), ("unknown", ["~/.config/omarchy/hooks/big"]))

    def test_a_very_large_binary_is_skipped(self):
        (self.hooks / "big").write_bytes(b"\0" + b"omarchy-gone\n" * 2)
        with mock.patch.object(impact, "LARGEST_SCANNED", 10):
            self.assertEqual(self.findings(), [])

    def test_a_pipe_is_unknown_and_not_read(self):
        os.mkfifo(self.hooks / "tool.hook")
        self.assertEqual(self.findings()[0].level, "unknown")

    def test_nothing_deleted_means_nothing_to_read(self):
        (self.base / "current/bin/omarchy-gone").unlink()
        (self.base / "current/bin/omarchy-gone-too").unlink()
        (self.hooks / "tool.hook").symlink_to(self.base / "missing")
        self.assertEqual(self.findings(), [])


class OwnFiles(unittest.TestCase):
    """The plugin is the whole repository, and its tests name deleted commands on purpose."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        self.plugins = self.home / ".config/omarchy/plugins"
        self.plugins.mkdir(parents=True)
        (self.base / "current/bin").mkdir(parents=True)
        (self.base / "target/bin").mkdir(parents=True)
        (self.base / "current/bin/omarchy-gone").touch()
        # A checkout of the tool somewhere else, so the real one plays no part.
        self.running = self.base / "running-checkout"
        for name, value in [("CHECKOUT", self.running), ("COMMAND", self.running / "bin/omaupdateimpact")]:
            patcher = mock.patch.object(impact, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def plugin(self, folder, plugin_id=None):
        """A plugin that calls the deleted command, with a manifest when it has an id."""
        (folder / "tests").mkdir(parents=True)
        (folder / "tests/test_calls.sh").write_text("omarchy-gone\n")
        (folder / "Panel.qml").write_text("Item {}\n")
        if plugin_id:
            (folder / "manifest.json").write_text(json.dumps({"schemaVersion": 1, "id": plugin_id}))
        return folder

    def commands(self):
        checked = {}
        findings = impact.compare_commands(self.base / "current", self.base / "target", self.home, checked)
        return [finding.evidence[0] for finding in findings], checked["commands"]["yourFiles"]

    def linted(self):
        checked = {}
        with mock.patch.object(impact, "lint", return_value=impact.Counter()) as lint, \
                mock.patch.object(impact, "find_qmllint", return_value=("/bin/true", [])):
            findings = impact.compare_plugins(Path("current"), Path("target"), self.home, checked)
        plugins = sorted({call.args[0].name for call in lint.call_args_list})
        return plugins, checked["plugins"]["linted"], findings

    def test_a_plugin_with_this_tools_id_isnt_read_or_linted(self):
        self.plugin(self.plugins / "ours", impact.PLUGIN_ID)
        self.assertEqual(self.commands(), ([], 0))
        self.assertEqual(self.linted(), ([], 0, []))

    @unittest.skipIf(os.geteuid() == 0, "root reads a denied folder")
    def test_a_plugin_that_cant_be_read_doesnt_stop_the_run_on_python_3_11(self):
        # Python 3.11's Path.is_file and is_dir raise on a denied stat, and newer ones
        # return False. The minimum is 3.11, so this test gives them 3.11's behaviour.
        def as_on_3_11(kind):
            def check(path):
                try:
                    return kind(os.stat(path).st_mode)
                except OSError as error:
                    if error.errno not in (errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP):
                        raise
                    return False
            return check

        denied = self.plugin(self.plugins / "denied", impact.PLUGIN_ID)
        denied.chmod(0)
        self.addCleanup(denied.chmod, 0o755)
        with mock.patch.object(Path, "is_file", as_on_3_11(stat.S_ISREG)), \
                mock.patch.object(Path, "is_dir", as_on_3_11(stat.S_ISDIR)):
            own = impact.own_paths(self.home)
            findings = impact.compare_commands(self.base / "current", self.base / "target", self.home, {})
        # Its manifest can't be read, so it isn't left out, and the commands check says so.
        self.assertNotIn(impact.real_path(denied), own)
        self.assertEqual([(f.level, f.evidence) for f in findings], [("unknown", ["~/.config/omarchy/plugins/denied"])])

    def test_a_plugin_that_isnt_this_tool_beside_it_still_is(self):
        self.plugin(self.plugins / "ours", impact.PLUGIN_ID)
        self.plugin(self.plugins / "weather", "io.github.example.weather")
        self.assertEqual(self.commands(), (["~/.config/omarchy/plugins/weather/tests/test_calls.sh:1"], 3))
        plugins, linted, _ = self.linted()
        self.assertEqual((plugins, linted), (["weather"], 1))

    def test_this_tools_plugin_is_left_out_wherever_it_is_linked_from(self):
        (self.plugins / "ours").symlink_to(self.plugin(self.base / "elsewhere", impact.PLUGIN_ID))
        self.assertEqual(self.commands(), ([], 0))
        self.assertEqual(self.linted(), ([], 0, []))

    def test_the_running_checkout_with_this_tools_manifest_is_left_out_outside_the_plugins_folder(self):
        (self.home / ".config/hypr").mkdir()
        (self.home / ".config/hypr/dev").symlink_to(self.plugin(self.running, impact.PLUGIN_ID))
        self.assertEqual(self.commands(), ([], 0))

    def test_a_running_checkout_without_the_manifest_leaves_out_only_the_command(self):
        # As a copy in ~/.local/bin or a package in /usr/bin: the folder above bin/ is yours.
        self.plugin(self.running)
        (self.running / "bin").mkdir()
        (self.running / "bin/omaupdateimpact").write_text("omarchy-gone\n")
        (self.home / ".config/hypr").mkdir()
        (self.home / ".config/hypr/dev").symlink_to(self.running)
        self.assertEqual(self.commands(), (["~/.config/hypr/dev/tests/test_calls.sh:1"], 2))

    def test_a_manifest_that_is_a_pipe_isnt_opened(self):
        folder = self.plugins / "piped"
        folder.mkdir()
        os.mkfifo(folder / "manifest.json")
        answer = []
        reader = threading.Thread(target=lambda: answer.append(impact.is_own_plugin(folder)), daemon=True)
        reader.start()
        reader.join(5)
        waited = reader.is_alive()
        if waited:
            # Let the stuck read end, so the test can finish.
            os.close(os.open(folder / "manifest.json", os.O_WRONLY | os.O_NONBLOCK))
            reader.join(5)
        self.assertFalse(waited, "is_own_plugin waited on a pipe")
        self.assertEqual(answer, [False])

    def test_the_tools_own_files_are_left_out_wherever_they_are_linked_from(self):
        ours = self.plugin(self.plugins / "ours", impact.PLUGIN_ID)
        (self.running / "bin").mkdir(parents=True)
        (self.running / "bin/omaupdateimpact").write_text("omarchy-gone\n")
        (self.home / ".local/bin").mkdir(parents=True)
        # As install.sh links it, and a folder of the plugin's linked in from your config.
        (self.home / ".local/bin/omaupdateimpact").symlink_to(self.running / "bin/omaupdateimpact")
        (self.home / ".config/hypr").mkdir()
        (self.home / ".config/hypr/scripts").symlink_to(ours / "tests")
        (self.home / ".bashrc").symlink_to(ours / "tests/test_calls.sh")
        self.assertEqual(self.commands(), ([], 0))

    def test_a_manifest_it_cant_read_leaves_nothing_out(self):
        for name, manifest in [("broken", "{"), ("list", "[]"), ("deep", "[" * 100000), ("other", '{"id": 1}')]:
            self.plugin(self.plugins / name)
            (self.plugins / name / "manifest.json").write_text(manifest)
        evidence, read = self.commands()
        self.assertEqual((len(evidence), read), (4, 12))
        self.assertEqual(self.linted()[:2], (["broken", "deep", "list", "other"], 4))

    def test_a_checkout_that_holds_your_home_leaves_nothing_out(self):
        self.plugin(self.plugins / "weather")
        (self.base / "manifest.json").write_text(json.dumps({"id": impact.PLUGIN_ID}))
        with mock.patch.object(impact, "CHECKOUT", self.base):
            self.assertEqual(self.commands(), (["~/.config/omarchy/plugins/weather/tests/test_calls.sh:1"], 2))
            self.assertEqual(self.linted()[:2], (["weather"], 1))

    def test_a_plugin_with_this_tools_id_that_holds_your_home_leaves_nothing_out(self):
        (self.home / "manifest.json").write_text(json.dumps({"id": impact.PLUGIN_ID}))
        (self.plugins / "home").symlink_to(self.home)
        (self.home / ".config/hypr").mkdir()
        (self.home / ".config/hypr/autostart.lua").write_text('o.exec("omarchy-gone")\n')
        evidence, _ = self.commands()
        self.assertEqual(evidence, ["~/.config/hypr/autostart.lua:1"])


class Plugins(unittest.TestCase):
    def test_reports_only_new_warnings(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".config/omarchy/plugins/demo").mkdir(parents=True)
            warnings = {"current/shell": ["old"], "target/shell": ["old", "new"]}
            original = impact.lint
            impact.lint = lambda plugin, shell, qmllint: impact.Counter(
                ("a.qml", w) for w in warnings["/".join(shell.parts[-2:])]
            )
            self.addCleanup(setattr, impact, "lint", original)
            original_find = impact.find_qmllint
            impact.find_qmllint = lambda: ("/bin/true", [])
            self.addCleanup(setattr, impact, "find_qmllint", original_find)
            findings = impact.compare_plugins(Path("current"), Path("target"), home, {})
            notes = titles(findings, "note")
            self.assertEqual(len(notes), 2)
            self.assertEqual(notes[0], "demo: 1 new qmllint warning")
            self.assertEqual(findings[0].detail, "It is a.qml: new")
            self.assertEqual({finding.group for finding in findings}, {"Plugins"})
            self.assertEqual(
                [finding.evidence for finding in findings],
                [["~/.config/omarchy/plugins/demo/a.qml"], ["~/.config/omarchy/plugins"]],
            )

    def findings_without_qmllint(self, home):
        with mock.patch.object(impact.shutil, "which", return_value=None), \
                mock.patch.object(impact, "QMLLINT", "/nonexistent/qmllint"):
            return impact.compare_plugins(Path("current"), Path("target"), home, {})

    def test_a_missing_qmllint_is_unknown_when_there_are_plugins(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".config/omarchy/plugins/demo").mkdir(parents=True)
            finding = self.findings_without_qmllint(home)[0]
        self.assertEqual((finding.check, finding.level), ("plugins", "unknown"))
        self.assertEqual(finding.evidence, ["~/.config/omarchy/plugins"])

    def test_a_missing_qmllint_does_not_matter_without_plugins(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".config/omarchy/plugins").mkdir(parents=True)
            self.assertEqual(self.findings_without_qmllint(home), [])

    def test_two_new_warnings_are_plural(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".config/omarchy/plugins/demo").mkdir(parents=True)
            found = [impact.Counter(), impact.Counter({("a.qml", "new"): 2})]
            with mock.patch.object(impact, "lint", side_effect=found), \
                    mock.patch.object(impact, "find_qmllint", return_value=("/bin/true", [])):
                findings = impact.compare_plugins(Path("current"), Path("target"), home, {})
        self.assertIn("2 new qmllint warnings", findings[0].title)
        self.assertTrue(findings[0].detail.startswith("Such as "))


class Lint(unittest.TestCase):
    """lint() on a fictional plugin, with a script in place of qmllint."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        self.plugin = self.home / ".config/omarchy/plugins/demo"
        self.plugin.mkdir(parents=True)
        (self.plugin / "Demo.qml").write_text("import QtQuick\nItem {}\n")
        for tree in ["current", "target"]:
            (self.base / tree / "shell").mkdir(parents=True)

    def qmllint(self, script):
        path = self.base / "qmllint"
        path.write_text(f"#!/bin/sh\n{QT6_VERSION}\n{script}\n")
        path.chmod(0o755)
        return path

    def replay(self, name, code=0):
        """A qmllint that prints what the real one printed, on stderr like the real one."""
        return self.qmllint(f"cat '{QMLLINT_OUTPUT / name}' >&2\nexit {code}")

    def lint(self, qmllint, tree="current"):
        return impact.lint(self.plugin, self.base / tree / "shell", str(qmllint))

    def findings(self, qmllint):
        return self.checked(str(qmllint))[1]

    def checked(self, qmllint):
        checked = {}
        with mock.patch.object(impact.shutil, "which", return_value=qmllint), \
                mock.patch.object(impact, "QMLLINT", str(self.base / "missing")):
            findings = impact.compare_plugins(self.base / "current", self.base / "target", self.home, checked)
        return checked, findings

    def test_only_linted_plugins_are_counted(self):
        (self.plugin.parent / "gone").symlink_to(self.base / "missing")
        checked, findings = self.checked(str(self.qmllint("exit 0")))
        self.assertEqual(checked, {"plugins": {"linted": 1}})
        self.assertEqual([finding.partial for finding in findings if finding.level == "unknown"], [True])

    def test_nothing_linted_isnt_counted_and_didnt_run(self):
        checked, findings = self.checked(str(self.qmllint("kill -TERM $$")))
        self.assertEqual(checked, {})
        self.assertFalse(findings[0].partial)

    def test_no_qmllint_isnt_counted_and_didnt_run(self):
        checked, findings = self.checked(None)
        self.assertEqual(checked, {})
        self.assertFalse(findings[0].partial)

    def test_reads_real_warnings(self):
        self.assertEqual(self.lint(self.replay("current.txt")), {
            ("Demo.qml", "Unqualified access [unqualified]"): 1,
        })

    def test_a_warning_with_no_file_is_not_counted(self):
        self.assertEqual(self.lint(self.replay("release.txt")), {
            ("Demo.qml", 'Warnings occurred while importing module "qs.Palette": [import]'): 1,
            ("Demo.qml", "Unqualified access [unqualified]"): 2,
        })

    def test_info_lines_are_not_warnings(self):
        qmllint = self.qmllint("echo 'Info: /plugins/demo/Demo.qml:3:1: Unused import [unused-imports]' >&2")
        self.assertEqual(self.lint(qmllint), {})

    def test_warnings_from_a_failed_exit_still_count(self):
        warnings = self.lint(self.replay("syntax-error.txt", 255))
        self.assertEqual(warnings, {("Broken.qml", "Expected token `;' [syntax]"): 1})

    def test_new_warnings_between_real_runs(self):
        output = {"current": "current.txt", "target": "release.txt"}
        qmllint = self.qmllint(
            'case "$(readlink "$2/qs")" in\n'
            + "".join(f"  */{tree}/shell) cat '{QMLLINT_OUTPUT / name}' >&2 ;;\n" for tree, name in output.items())
            + "esac"
        )
        findings = self.findings(qmllint)
        self.assertEqual(len(titles(findings, "note")), 2)
        self.assertEqual("demo: 2 new qmllint warnings", findings[0].title)
        self.assertTrue(findings[0].detail.startswith("Such as Demo.qml"))

    def assert_unknown(self, qmllint, reason):
        findings = self.findings(qmllint)
        self.assertEqual([finding.level for finding in findings], ["unknown"])
        self.assertEqual(findings[0].check, "plugins")
        self.assertIn("demo couldn't be linted", findings[0].title)
        self.assertIn(reason, findings[0].detail)
        self.assertEqual(findings[0].evidence, ["~/.config/omarchy/plugins/demo"])

    def test_a_failing_qmllint_is_unknown(self):
        self.assert_unknown(self.qmllint("exit 1"), "exited 1")

    def test_a_signal_is_unknown(self):
        self.assert_unknown(self.qmllint("kill -TERM $$"), "signal 15")

    def test_a_signal_is_unknown_even_with_warnings(self):
        qmllint = self.qmllint(f"cat '{QMLLINT_OUTPUT / 'current.txt'}' >&2\nkill -KILL $$")
        self.assert_unknown(qmllint, "signal 9")

    def test_a_failure_on_the_release_alone_is_unknown(self):
        qmllint = self.qmllint('case "$(readlink "$2/qs")" in\n  */target/shell) exit 1 ;;\nesac')
        self.assert_unknown(qmllint, "exited 1")

    def test_a_file_it_could_not_open_is_unknown_even_with_warnings(self):
        self.assert_unknown(self.replay("unreadable-file.txt", 255), "couldn't open Gone.qml")

    def test_a_qmllint_that_cant_start_is_unknown(self):
        qmllint = self.qmllint("")
        qmllint.chmod(0o644)
        with self.assertRaisesRegex(impact.LintFailed, "couldn't start"):
            self.lint(qmllint)

    def test_output_that_isnt_text_is_still_read(self):
        qmllint = self.qmllint(r"printf 'caf\351\n' >&2; cat '%s' >&2" % (QMLLINT_OUTPUT / "current.txt"))
        self.assertEqual(sum(self.lint(qmllint).values()), 1)

    def test_a_hanging_qmllint_is_stopped(self):
        pid = self.base / "pid"
        qmllint = self.qmllint(f"echo $$ > '{pid}'\nexec sleep 30")
        with mock.patch.object(impact, "LINT_TIMEOUT", 0.2):
            self.assert_unknown(qmllint, "ran past 0.2 seconds")
        self.assertFalse(Path("/proc", pid.read_text().strip()).exists())

    def test_one_failure_does_not_hide_another_plugin(self):
        other = self.plugin.parent / "other"
        other.mkdir()
        (other / "Other.qml").write_text("import QtQuick\nItem {}\n")
        findings = self.findings(self.qmllint('case "$PWD" in\n  */demo) exit 1 ;;\nesac'))
        self.assertEqual([finding.level for finding in findings], ["unknown", "note"])

    def test_a_plugin_that_is_a_broken_link_is_unknown(self):
        (self.plugin.parent / "gone").symlink_to("nowhere")
        findings = self.findings(self.qmllint("exit 0"))
        self.assertEqual([finding.level for finding in findings], ["unknown", "note"])
        self.assertIn("gone is a broken link", findings[0].title)
        self.assertEqual(findings[0].evidence, ["~/.config/omarchy/plugins/gone"])

    def test_a_broken_plugin_alone_is_unknown_with_no_closing_note(self):
        shutil.rmtree(self.plugin)
        (self.plugin.parent / "gone").symlink_to("nowhere")
        self.assertEqual([finding.level for finding in self.findings(self.qmllint("exit 0"))], ["unknown"])

    def test_a_broken_plugin_does_not_hide_a_missing_qmllint(self):
        (self.plugin.parent / "gone").symlink_to("nowhere")
        with mock.patch.object(impact.shutil, "which", return_value=None), \
                mock.patch.object(impact, "QMLLINT", "/nonexistent/qmllint"):
            findings = impact.compare_plugins(self.base / "current", self.base / "target", self.home, {})
        self.assertEqual(len(titles(findings, "unknown")), 2)
        self.assertIn("qmllint wasn't found", findings[0].title)
        self.assertIn("gone is a broken link", findings[1].title)

    def test_a_plain_file_is_not_a_plugin(self):
        (self.plugin.parent / "notes.txt").write_text("not a plugin")
        self.assertEqual([finding.level for finding in self.findings(self.qmllint("exit 0"))], ["note"])

    def assert_plugins_folder_unknown(self, reason):
        findings = self.findings(self.qmllint("exit 0"))
        self.assertEqual([finding.level for finding in findings], ["unknown"])
        self.assertEqual(findings[0].evidence, ["~/.config/omarchy/plugins"])
        self.assertIn(reason, findings[0].detail)

    def test_a_plugins_folder_that_is_a_broken_link_is_unknown(self):
        plugins = self.plugin.parent
        shutil.rmtree(plugins)
        plugins.symlink_to("nowhere")
        self.assert_plugins_folder_unknown("broken link")

    def test_a_plugins_folder_that_is_a_file_is_unknown(self):
        plugins = self.plugin.parent
        shutil.rmtree(plugins)
        plugins.write_text("not a folder")
        self.assert_plugins_folder_unknown("isn't a folder")

    @unittest.skipIf(os.geteuid() == 0, "root reads a denied folder")
    def test_a_denied_plugins_folder_is_unknown(self):
        plugins = self.plugin.parent
        plugins.chmod(0)
        self.addCleanup(plugins.chmod, 0o755)
        self.assert_plugins_folder_unknown("Permission denied")

    def test_no_plugins_folder_is_nothing_to_check(self):
        shutil.rmtree(self.plugin.parent)
        self.assertEqual(self.findings(self.qmllint("exit 0")), [])

    @unittest.skipIf(os.geteuid() == 0, "root reads a denied folder")
    def test_a_denied_folder_in_a_plugin_is_unknown(self):
        closed = self.plugin / "panel/closed"
        closed.mkdir(parents=True)
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o755)
        self.assert_unknown(self.qmllint("exit 0"), "demo/panel/closed couldn't be read: Permission denied")

    @unittest.skipIf(os.geteuid() == 0, "root reads a denied folder")
    def test_a_denied_plugin_is_unknown(self):
        self.plugin.chmod(0)
        self.addCleanup(self.plugin.chmod, 0o755)
        self.assert_unknown(self.qmllint("exit 0"), "demo couldn't be read: Permission denied")

    def test_a_linked_folder_is_linted(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "Linked.qml").touch()
        (self.plugin / "linked").symlink_to(outside)
        qmllint = self.qmllint('printf "%s\\n" "$@" > "$0.args"')
        self.lint(qmllint)
        self.assertIn(str(self.plugin / "linked/Linked.qml"), Path(f"{qmllint}.args").read_text())

    def test_git_is_not_linted(self):
        (self.plugin / ".git").mkdir()
        (self.plugin / ".git/Hook.qml").touch()
        qmllint = self.qmllint('printf "%s\\n" "$@" > "$0.args"')
        self.lint(qmllint)
        self.assertNotIn("Hook.qml", Path(f"{qmllint}.args").read_text())

    def new_warning_in(self, *names):
        """A qmllint that warns about these files in the plugin, on the release's shell only."""
        lines = "".join(f"  echo \"Warning: $PWD/{name}:1:1: gone [import]\" >&2\n" for name in names)
        return self.qmllint(f'if [ ! -d "$2/qs/Palette" ]; then\n{lines}fi')

    def test_evidence_names_a_file_in_a_subfolder(self):
        (self.base / "current/shell/Palette").mkdir()
        findings = self.findings(self.new_warning_in("panel/Demo.qml"))
        self.assertIn("It is panel/Demo.qml: gone", findings[0].detail)
        self.assertEqual(findings[0].evidence, ["~/.config/omarchy/plugins/demo/panel/Demo.qml"])

    def test_two_files_with_one_name_stay_apart(self):
        warnings = self.lint(self.new_warning_in("a/Demo.qml", "b/Demo.qml"))
        self.assertEqual(warnings, {("a/Demo.qml", "gone [import]"): 1, ("b/Demo.qml", "gone [import]"): 1})

    def test_a_file_it_could_not_open_is_named_by_its_path_in_the_plugin(self):
        qmllint = self.qmllint('echo "Warning: $PWD/panel/Gone.qml:: Failed to open file" >&2\nexit 255')
        self.assert_unknown(qmllint, "couldn't open panel/Gone.qml")

    def test_no_qml_needs_no_lint(self):
        (self.plugin / "Demo.qml").unlink()
        self.assertEqual(self.lint("/bin/false"), {})

    def test_relative_trees_find_the_same_warnings_as_absolute_ones(self):
        (self.base / "current/shell/Palette").mkdir()
        qmllint = self.qmllint(
            'if [ ! -d "$2/qs/Palette" ]; then\n'
            "  echo 'Warning: /plugins/demo/Demo.qml:2:1: Palette is gone [import]' >&2\n"
            "fi"
        )
        with mock.patch.object(impact.shutil, "which", return_value=str(qmllint)):
            absolute = impact.compare_plugins(self.base / "current", self.base / "target", self.home, {})
            with contextlib.chdir(self.base):
                relative = impact.compare_plugins(Path("current"), Path("target"), self.home, {})
        self.assertIn("It is Demo.qml: Palette is gone", absolute[0].detail)
        self.assertEqual(relative, absolute)


class PickingQmllint(unittest.TestCase):
    """find_qmllint() on scripts that stand for qmllint on PATH and at impact.QMLLINT."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        plugin = self.home / ".config/omarchy/plugins/demo"
        plugin.mkdir(parents=True)
        (plugin / "Demo.qml").write_text("import QtQuick\nItem {}\n")
        (self.base / "shell").mkdir()

    def script(self, name, version, lint="exit 1"):
        """A qmllint that does this for --version, and fails to lint unless told otherwise."""
        path = self.base / name
        path.write_text(f'#!/bin/sh\n[ "$1" != --version ] || {{ {version}; }}\n{lint}\n')
        path.chmod(0o755)
        return str(path)

    def says(self, name, version, lint="exit 1"):
        return self.script(name, f"echo '{version}'; exit 0", lint)

    def found(self, on_path, installed=None):
        with mock.patch.object(impact.shutil, "which", return_value=on_path), \
                mock.patch.object(impact, "QMLLINT", installed or str(self.base / "missing")):
            return impact.find_qmllint()

    def checked(self, on_path, installed=None):
        checked = {}
        with mock.patch.object(impact.shutil, "which", return_value=on_path), \
                mock.patch.object(impact, "QMLLINT", installed or str(self.base / "missing")):
            findings = impact.compare_plugins(self.base, self.base, self.home, checked)
        return checked, findings

    def test_qt6_and_newer_count(self):
        # 6.4.2 is what Ubuntu 24.04 prints in CI, and 6.12.0 is what Arch prints.
        for version in ["qmllint 6.4.2", "qmllint 6.12.0", "qmllint 7.0.0"]:
            with self.subTest(version):
                qmllint = self.says("qmllint", version)
                self.assertEqual(self.found(qmllint), (qmllint, []))

    def test_qt5_first_on_path_isnt_used_when_qt6_exists(self):
        older, newer = self.says("qt5", "qmllint 1.0"), self.says("qt6", "qmllint 6.12.0", lint="exit 0")
        self.assertEqual(self.found(older, newer)[0], newer)
        # Linting with the Qt 5 script would fail.
        self.assertEqual(self.checked(older, newer)[0], {"plugins": {"linted": 1}})

    def test_qt6_on_path_comes_first(self):
        first, second = self.says("first", "qmllint 6.12.0"), self.says("second", "qmllint 6.4.2")
        self.assertEqual(self.found(first, second), (first, []))

    def test_only_qt5_is_unknown_and_names_what_was_found(self):
        older = self.says("qmllint", "qmllint 1.0")
        checked, findings = self.checked(older)
        self.assertEqual(checked, {})
        self.assertEqual([finding.level for finding in findings], ["unknown"])
        self.assertFalse(findings[0].partial)
        self.assertEqual(findings[0].evidence, ["~/.config/omarchy/plugins"])
        self.assertIn("isn't from Qt 6", findings[0].title)
        self.assertEqual(findings[0].detail, f"Found {older} (qmllint 1.0).")

    def test_only_qt5_does_not_hide_a_broken_plugin(self):
        (self.home / ".config/omarchy/plugins/gone").symlink_to("nowhere")
        _, findings = self.checked(self.says("qmllint", "qmllint 1.0"))
        self.assertEqual(len(titles(findings, "unknown")), 2)

    def test_only_qt5_does_not_matter_without_plugins(self):
        shutil.rmtree(self.home / ".config/omarchy/plugins")
        self.assertEqual(self.checked(self.says("qmllint", "qmllint 1.0")), ({"plugins": {"linted": 0}}, []))

    def test_one_path_is_named_once(self):
        older = self.says("qmllint", "qmllint 1.0")
        self.assertEqual(self.found(older, older), (None, [(older, "qmllint 1.0")]))

    def test_both_are_named_when_neither_counts(self):
        first, second = self.says("first", "qmllint 1.0"), self.script("second", "exit 1")
        _, findings = self.checked(first, second)
        self.assertEqual(findings[0].detail, f"Found {first} (qmllint 1.0), {second} (no version it could read).")

    def test_a_path_in_home_is_shown_short(self):
        (self.home / "bin").mkdir()
        older = self.says("home/bin/qmllint", "qmllint 1.0")
        self.assertEqual(self.checked(older)[1][0].detail, "Found ~/bin/qmllint (qmllint 1.0).")

    def test_nothing_found_stays_not_found(self):
        self.assertEqual(self.found(None), (None, []))
        self.assertIn("qmllint wasn't found", self.checked(None)[1][0].title)

    def assert_doesnt_count(self, script):
        qmllint = self.script("qmllint", script)
        self.assertEqual(self.found(qmllint), (None, [(qmllint, "no version it could read")]))

    def test_a_version_that_fails_doesnt_count(self):
        self.assert_doesnt_count("echo 'qmllint 6.12.0'; exit 1")

    def test_a_version_killed_by_a_signal_doesnt_count(self):
        self.assert_doesnt_count("echo 'qmllint 6.12.0'; kill -TERM $$")

    def test_a_version_that_hangs_doesnt_count(self):
        with mock.patch.object(impact, "LINT_TIMEOUT", 0.2):
            self.assert_doesnt_count("exec sleep 30")

    def test_a_qmllint_that_cant_start_doesnt_count(self):
        qmllint = self.says("qmllint", "qmllint 6.12.0")
        Path(qmllint).chmod(0o644)
        self.assertEqual(self.found(qmllint), (None, [(qmllint, "no version it could read")]))

    def test_a_version_it_cant_read_doesnt_count(self):
        for output in [
            "",
            "qmllint",
            "qmllint 6",
            "qmllint six.twelve",
            "true (GNU coreutils) 9.4",
            "qmllint 6.12.0 and more",
            "not qmllint 6.12.0",
            "qmllint 6.12.0-\033[31m",
            f"qmllint {'9' * 5000}.0",
        ]:
            with self.subTest(output[:30]):
                self.assert_doesnt_count(f"printf '%b\\n' '{output}'; exit 0")

    def test_a_version_that_isnt_text_doesnt_count(self):
        self.assert_doesnt_count(r"printf 'qmllint 6\351\n'; exit 0")

    def test_a_version_on_stderr_doesnt_count(self):
        self.assert_doesnt_count("echo 'qmllint 6.12.0' >&2; exit 0")


@unittest.skipUnless(REAL_QMLLINT, "no qmllint from Qt 6 or newer is installed")
class RealQmllint(unittest.TestCase):
    """The fictional plugin through the real qmllint, when there is one."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        plugin = self.home / ".config/omarchy/plugins/demo"
        plugin.mkdir(parents=True)
        shutil.copy(QMLLINT_OUTPUT / "plugin/Demo.qml", plugin)
        shutil.copytree(QMLLINT_OUTPUT / "shell", self.base / "current/shell")
        (self.base / "target/shell").mkdir(parents=True)

    def findings(self, current, target):
        with mock.patch.object(impact.shutil, "which", return_value=REAL_QMLLINT):
            return impact.compare_plugins(current, target, self.home, {})

    def test_a_module_the_release_removes_is_a_new_warning(self):
        findings = self.findings(self.base / "current", self.base / "target")
        self.assertIn("2 new qmllint warnings", findings[0].title)

    def test_evidence_names_a_file_in_a_subfolder(self):
        plugin = self.home / ".config/omarchy/plugins/demo"
        (plugin / "panel").mkdir()
        (plugin / "Demo.qml").rename(plugin / "panel/Demo.qml")
        findings = self.findings(self.base / "current", self.base / "target")
        self.assertEqual(findings[0].evidence, ["~/.config/omarchy/plugins/demo/panel/Demo.qml"])

    def test_two_files_with_one_name_stay_apart(self):
        plugin = self.home / ".config/omarchy/plugins/demo"
        for folder in ["a", "b"]:
            (plugin / folder).mkdir()
            shutil.copy(plugin / "Demo.qml", plugin / folder)
        (plugin / "Demo.qml").unlink()
        warnings = impact.lint(plugin, self.base / "target/shell", REAL_QMLLINT)
        self.assertEqual({file for file, _ in warnings}, {"a/Demo.qml", "b/Demo.qml"})

    def test_relative_trees_find_the_same_warnings_as_absolute_ones(self):
        absolute = self.findings(self.base / "current", self.base / "target")
        with contextlib.chdir(self.base):
            relative = self.findings(Path("current"), Path("target"))
        self.assertEqual(relative, absolute)


class Wrapping(unittest.TestCase):
    def test_a_command_isnt_split_at_a_hyphen(self):
        text = f"{'x' * 70} omarchy-voxtype-install calls"
        self.assertEqual(impact.wrapped(text), f"{'x' * 70}\nomarchy-voxtype-install calls")

    def test_a_name_past_the_width_isnt_split(self):
        name = "omarchy-" + "x" * 100
        self.assertEqual(impact.wrapped(f"a {name} b"), f"a\n{name}\nb")

    def test_a_line_to_copy_isnt_split_at_its_spaces(self):
        for line in ('hl.unbind("SUPER + CTRL + SHIFT + DOWN")', "omarchy pkg add fictional-editor"):
            text = f"{'x' * 70} {line} too"
            self.assertEqual(impact.wrapped(text), f"{'x' * 70}\n{line} too")

    def width(self, out):
        with contextlib.redirect_stdout(out):
            return impact.report_width()

    def test_it_fills_to_the_terminal_between_40_and_88(self):
        # 0 is what a new pseudo-terminal says until it is given a size.
        for columns, width in ((200, 88), (89, 88), (88, 88), (87, 87), (60, 60), (41, 41), (40, 40), (39, 40), (1, 40), (0, 88)):
            with self.subTest(columns=columns):
                self.assertEqual(self.width(Terminal(pseudo_terminal(self, columns))), width)

    def test_it_fills_to_88_when_the_width_cant_be_read(self):
        with tempfile.TemporaryFile("w") as file:
            self.assertEqual(self.width(file), 88)
        self.assertEqual(self.width(Terminal()), 88)

    def test_columns_changes_nothing(self):
        with mock.patch.dict(os.environ, COLUMNS="50"):
            self.assertEqual(self.width(Terminal(pseudo_terminal(self, 70))), 70)
            self.assertEqual(self.width(Terminal(pseudo_terminal(self, 0))), 88)
            self.assertEqual(self.width(io.StringIO()), 88)

    def test_nothing_to_copy_is_split_at_any_width(self):
        copied = (
            'hl.unbind("SUPER + CTRL + SHIFT + DOWN")', "omarchy pkg add fictional-editor", "omaupdateimpact v1.2.3-rc1",
            "omaupdateimpact --after", "pacman -Qq",
        )
        for columns in range(40, 89):
            with contextlib.redirect_stdout(Terminal(pseudo_terminal(self, columns))):
                for line in copied:
                    for before in (columns - len(line), columns - 3):
                        with self.subTest(columns=columns, line=line, before=before):
                            self.assertEqual(impact.wrapped(f"{'x' * before} {line} too").count(line), 1)


class Terminal(io.StringIO):
    """A terminal that keeps what is printed. It is as wide as descriptor's, and without one its width can't be read."""

    def __init__(self, descriptor=None):
        super().__init__()
        self.descriptor = descriptor

    def isatty(self):
        return True

    def fileno(self):
        return super().fileno() if self.descriptor is None else self.descriptor


def pseudo_terminal(case, columns):
    """The descriptor of a real pseudo-terminal this wide, closed when the test ends."""
    parent, child = pty.openpty()
    case.addCleanup(os.close, parent)
    case.addCleanup(os.close, child)
    termios.tcsetwinsize(child, (24, columns))
    return child


# What the report names to be typed or pasted, written here too so a test doesn't go by the command's own list.
TO_COPY = re.compile(r'hl\.unbind\("[^"]*"\)|omarchy pkg add \S+|omaupdateimpact --after|omaupdateimpact v\d\S*|pacman -Qq')


# What a line can open with, before its first word.
OPENING = re.compile(r"\s*(?:- |Fix: |Why: |Evidence: )?")


def too_wide(out, columns):
    """The lines of a report wider than columns, but for a note's title and one thing alone that is never split."""
    return [
        line for line in demo.plain(out).splitlines()
        if len(line) > columns and not line.startswith("    - ")
        and len(TO_COPY.sub("copied", OPENING.sub("", line, count=1)).split()) > 1
    ]


def split_to_copy(out):
    """How many things to copy a report holds, and how many of those are split across its lines."""
    lines = demo.plain(out).splitlines()
    held = len(TO_COPY.findall(" ".join(" ".join(lines).split())))
    return held, held - sum(len(TO_COPY.findall(line)) for line in lines)


class Breaks(io.BytesIO):
    """An answer that breaks off with error as it is read."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    def read(self, *args):
        raise self.error


def refused(code, **headers):
    """An HTTP error from GitHub, as urllib raises it."""
    message = Message()
    for name, value in headers.items():
        message[name.replace("_", "-")] = value
    return HTTPError("https://github.invalid/", code, "Refused", message, io.BytesIO())


def tag_refs(*tags):
    """GitHub's answer to git/matching-refs/tags/v: one ref for each tag, in the order given."""
    return json.dumps([{"ref": f"refs/tags/{tag}", "object": {"type": "commit"}} for tag in tags]).encode()


def packet(line):
    """A line as git sends it: its length in four hex digits, which count too, and then the line."""
    return f"{len(line) + 4:04x}{line}".encode()


def git_list(*tags):
    """GitHub's answer to info/refs, as git reads it: a branch, a pull request, then each tag and what it points at."""
    sha = "0123456789abcdef0123456789abcdef01234567"
    names = ["refs/heads/fictional", "refs/pull/7/head"]
    for tag in tags:
        names += [f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"]
    return b"".join([
        packet("# service=git-upload-pack\n"), b"0000",
        packet(f"{sha} HEAD\0multi_ack symref=HEAD:refs/heads/fictional agent=git/fictional\n"),
        *(packet(f"{sha} {name}\n") for name in names), b"0000",
    ])


class ProgramCase(unittest.TestCase):
    """Runs main() on small fictional trees."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.tree("current", 'o.bind("SUPER + W", "Close", "close-it")')
        self.tree("target", 'o.bind("SUPER + W", "Close", "close-it")')
        self.cache = self.base / "cache"
        patcher = mock.patch.dict(os.environ, XDG_CACHE_HOME=str(self.cache))
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("GITHUB_TOKEN", None)
        os.environ.pop("NO_COLOR", None)
        # Reviewed findings come from the made-up home, not the developer's own config.
        os.environ.pop("XDG_CONFIG_HOME", None)
        self.terminal = False
        self.descriptor = None

    def tree(self, name, bindings):
        root = self.base / name
        for part in impact.TREE_PARTS:
            (root / part).mkdir(parents=True)
            (root / part / "keep").touch()
        (root / "default/hypr/bindings.lua").write_text(bindings)
        return root

    def run_main(self, *args):
        return self.run_argv("--root", str(self.base / "current"), "--home", str(self.home), *args)

    def run_argv(self, *args):
        argv = ["omaupdateimpact", *args]
        out, err = (Terminal(self.descriptor), Terminal()) if self.terminal else (io.StringIO(), io.StringIO())
        with mock.patch("sys.argv", argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = impact.main()
        return code, out.getvalue(), err.getvalue()

    def check(self, *args, packages=frozenset()):
        with mock.patch.object(impact, "installed_packages", return_value=packages):
            return self.run_main("--target", str(self.base / "target"), *args)

    def archive(self):
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as tar:
            tar.add(self.base / "target", arcname="omarchy-1.2.3")
        return output.getvalue()

    def download(self, *responses, args=("v1.2.3",), notes=None, packages=frozenset()):
        """Run with each network request answered by the next response, and the notes by notes, null without."""
        answers = iter(responses)

        def answer(request, timeout):
            if "/releases/tags/" in request.full_url:
                return io.BytesIO(json.dumps({"body": notes}).encode())
            response = next(answers)
            if isinstance(response, BaseException):
                raise response
            return response

        with mock.patch.object(impact.urllib.request, "urlopen", side_effect=answer), \
                mock.patch.object(impact, "installed_packages", return_value=packages):
            return self.run_main(*args)

    def assert_download_failed(self, result, step="download the release"):
        code, out, err = result
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith(f"Couldn't {step}: "), err)
        self.assertEqual(list(self.cache.glob("*/*")), [])


class Program(ProgramCase):
    def test_a_clean_run_exits_0(self):
        code, out, _ = self.check()
        self.assertEqual(code, 0)
        self.assertIn("Nothing found", out)

    def test_something_that_needs_attention_exits_1(self):
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")
        code, out, _ = self.check(packages={"a"})
        self.assertEqual(code, 1)
        self.assertNotIn("Nothing found", out)

    def test_a_removal_it_cant_read_exits_3_and_names_the_migration(self):
        (self.base / "target/migrations/1.sh").write_text('sudo pacman -Rns "${targets[@]}"\n')
        code, out, _ = self.check(packages={"a"})
        self.assertEqual(code, 3)
        self.assertIn("migrations/1.sh", out)
        self.assertIn("These checks didn't run: packages.", out)
        self.assertNotIn("Nothing found", out)

    def test_an_edit_to_a_file_you_changed_is_a_note_and_exits_0(self):
        (self.home / ".config/app").mkdir(parents=True)
        (self.home / ".config/app/app.conf").write_text("mine\n")
        (self.base / "target/migrations/1.sh").write_text("sed -i s/a/b/ ~/.config/app/app.conf\n")
        code, out, _ = self.check("--all")
        self.assertEqual(code, 0)
        self.assertIn("migrations/1.sh may edit ~/.config/app/app.conf It looks like it edits the file on line 1.", " ".join(out.split()))
        self.assertIn("Nothing found", out)

    def test_a_write_it_cant_place_exits_3_and_names_the_line(self):
        (self.base / "target/migrations/1.sh").write_text('true\nrm -f "$1"\n')
        code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertIn("migrations/1.sh writes on line 2", out)
        self.assertIn("These checks ran in part: edits.", out)

    def test_a_missing_pacman_exits_3_and_never_says_nothing_found(self):
        empty = self.base / "empty"
        empty.mkdir()
        with mock.patch.dict(os.environ, PATH=str(empty)):
            code, out, _ = self.run_main("--target", str(self.base / "target"))
        self.assertEqual(code, 3)
        self.assertNotIn("nothing found", out.lower())
        self.assertEqual(out.splitlines()[-1], "These checks didn't run: packages.")

    def test_a_failing_qmllint_exits_3_and_names_the_plugin(self):
        plugin = self.home / ".config/omarchy/plugins/demo"
        plugin.mkdir(parents=True)
        (plugin / "Demo.qml").write_text("import QtQuick\nItem {}\n")
        qmllint = self.base / "qmllint"
        qmllint.write_text(f"#!/bin/sh\n{QT6_VERSION}\nexit 1\n")
        qmllint.chmod(0o755)
        with mock.patch.object(impact.shutil, "which", return_value=str(qmllint)):
            code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertIn("demo couldn't be linted", out)
        self.assertEqual(out.splitlines()[-1], "These checks didn't run: plugins.")
        self.assertNotIn("nothing found", out.lower())

    def test_only_a_qt5_qmllint_exits_3_and_never_says_nothing_found(self):
        plugin = self.home / ".config/omarchy/plugins/demo"
        plugin.mkdir(parents=True)
        (plugin / "Demo.qml").write_text("import QtQuick\nItem {}\n")
        qmllint = self.base / "qmllint"
        qmllint.write_text("#!/bin/sh\necho 'qmllint 1.0'\n")
        qmllint.chmod(0o755)
        with mock.patch.object(impact.shutil, "which", return_value=str(qmllint)), \
                mock.patch.object(impact, "QMLLINT", str(self.base / "missing")):
            code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertEqual(out.splitlines()[-1], "These checks didn't run: plugins.")
        self.assertNotIn("nothing found", out.lower())

    def test_attention_outranks_unknown(self):
        (self.home / ".config/hypr").mkdir(parents=True)
        (self.home / ".config/hypr/bindings.lua").write_text('o.bind("SUPER + M", "Mail", "mail")')
        (self.base / "target/default/hypr/bindings.lua").write_text('o.bind("SUPER + M", "Minimize", "min")')
        code, out, _ = self.check(packages=None)
        self.assertEqual(code, 1)
        self.assertIn("These checks didn't run: packages.", out)

    def test_an_exception_in_a_check_exits_2_on_one_line(self):
        with mock.patch.object(impact, "compare_commands", side_effect=RuntimeError("broke\nbadly")):
            code, out, err = self.check()
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "Unexpected RuntimeError: broke badly\n")

    def test_no_home_directory_exits_2_on_one_line(self):
        trees = ("--root", str(self.base / "current"), "--target", str(self.base / "target"))
        with mock.patch.object(impact.Path, "home", side_effect=RuntimeError("no home directory")):
            code, out, err = self.run_argv(*trees)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "Unexpected RuntimeError: no home directory\n")

    def test_what_was_checked_is_shown(self):
        (self.base / "target/migrations/1.sh").write_text("true\n")
        (self.base / "target/migrations/2.sh").write_text("true\n")
        self.assertIn(
            "Checked 1 default binding, 0 of yours, 2 pending migrations, no deleted commands, no plugins.",
            " ".join(self.check()[1].split()),
        )

    def test_migrations_already_run_arent_counted(self):
        (self.base / "target/migrations/1.sh").write_text("true\n")
        (self.base / "target/migrations/2.sh").write_text("true\n")
        state = self.home / ".local/state/omarchy/migrations"
        state.mkdir(parents=True)
        (state / "1.sh").touch()
        self.assertIn("1 pending migration,", self.check()[1])

    def test_a_check_that_didnt_run_isnt_listed_as_checked(self):
        out = " ".join(self.check(packages=None)[1].split())
        self.assertIn("0 pending migrations for file edits,", out)
        self.assertNotIn("for packages", out)

    def test_unreadable_migrations_arent_counted(self):
        (self.base / "target/migrations/1.sh").write_text('omarchy-pkg-drop "$a"\n')
        (self.base / "target/migrations/2.sh").write_text("true\n")
        out = " ".join(self.check(packages={"a"})[1].split())
        self.assertIn("1 pending migration for packages and 2 for file edits,", out)

    def test_a_removal_with_every_migration_unreadable_isnt_listed(self):
        (self.base / "target/migrations/1.sh").write_text('omarchy-pkg-drop "$a"\n')
        out = " ".join(self.check(packages={"a"})[1].split())
        self.assertIn("1 pending migration for file edits,", out)
        self.assertNotIn("for packages", out)

    def test_migrations_both_checks_read_are_counted_once(self):
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")
        out = " ".join(self.check()[1].split())
        self.assertIn(", 1 pending migration, ", out)

    def test_a_migration_it_cant_read_beside_one_it_can_ran_in_part(self):
        (self.base / "target/migrations/1.sh").write_text('omarchy-pkg-drop "$a"\n')
        (self.base / "target/migrations/2.sh").write_text("true\n")
        code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertEqual(out.splitlines()[-1], "These checks ran in part: packages.")

    def test_notes_collapse_unless_all_is_given(self):
        for tree in ("current", "target"):
            (self.base / tree / "default/hypr/keys.lua").write_text('o.bind("SUPER + " .. key, "x", "y")')
        code, out, _ = self.check()
        self.assertEqual(code, 0)
        self.assertIn("Worth knowing: 1 note. Add --all to see them.", out)
        self.assertNotIn("computed", out)
        self.assertIn("Nothing found", out)

    def test_no_notes_means_no_line_about_them(self):
        self.assertNotIn("Worth knowing", self.check()[1])
        self.assertNotIn("Worth knowing", self.check("--all")[1])

    def test_a_check_that_didnt_run_is_named_beside_one_that_ran_in_part(self):
        (self.base / "target/default/hypr/helpers.lua").write_text("function o.bind_foo(keys) end")
        code, out, _ = self.check(packages=None)
        self.assertEqual(code, 3)
        self.assertEqual(
            out.splitlines()[-1], "These checks didn't run: packages. These checks ran in part: bindings."
        )

    def test_debug_shows_the_traceback(self):
        with mock.patch.object(impact, "compare_commands", side_effect=RuntimeError("broke")):
            code, _, err = self.check("--debug")
        self.assertEqual(code, 2)
        self.assertIn("Traceback", err)


class Json(ProgramCase):
    def document(self, *args, **kwargs):
        code, out, err = self.check("--json", *args, **kwargs)
        return code, json.loads(out), err

    def test_a_clean_run_is_a_clear_document(self):
        code, document, err = self.document()
        self.assertEqual((code, document["result"], err), (0, "clear", ""))
        self.assertEqual(document["schemaVersion"], 1)
        self.assertEqual(document["target"], {"name": "target", "prerelease": None, "path": str(self.base / "target")})
        self.assertEqual({check["state"] for check in document["checks"].values()}, {"ran"})

    def test_the_target_has_the_path_of_the_release_it_read(self):
        # A relative --target is made absolute, so an agent can read it from anywhere.
        # Without its own packages, the run asks pacman, which a machine may not have.
        with contextlib.chdir(self.base), mock.patch.object(impact, "installed_packages", return_value=frozenset()):
            code, out, _ = self.run_main("--json", "--target", "target")
        self.assertEqual((code, json.loads(out)["target"]["path"]), (0, str(self.base / "target")))
        cached = self.cache / "omaupdateimpact/v1.2.3"
        shutil.copytree(self.base / "target", cached)
        (cached / impact.NOTES).touch()
        with mock.patch.object(impact, "installed_packages", return_value=frozenset()), \
                mock.patch.object(impact, "ask", return_value="1.2.2"):
            code, out, _ = self.run_main("--json", "v1.2.3", "--channel", "stable")
        self.assertEqual(json.loads(out)["target"], {"name": "v1.2.3", "prerelease": False, "path": str(cached)})
        # A document that compares nothing has no path.
        with mock.patch.object(impact, "ask", return_value="1.2.3"), \
                mock.patch.object(impact, "newer_releases", return_value=[]), \
                mock.patch.dict(os.environ, OMARCHY_PATH=str(self.base / "current")):
            code, out, _ = self.run_argv("--json", "v1.2.3", "--channel", "stable", "--home", str(self.home))
        self.assertEqual(json.loads(out)["result"], "noUpdate")
        self.assertEqual(json.loads(out)["target"], {"name": "v1.2.3", "prerelease": False})

    def test_stdout_holds_the_document_alone_even_when_something_else_prints(self):
        def stray(*args):
            print("stray")
            return []

        with mock.patch.object(impact, "compare_commands", side_effect=stray):
            code, out, err = self.check("--json")
        self.assertEqual(json.loads(out)["result"], "clear")
        self.assertEqual((code, err), (0, "stray\n"))

    def test_a_count_that_wasnt_looked_at_is_null_and_its_check_didnt_run(self):
        (self.home / ".config/hypr").mkdir(parents=True)
        (self.home / ".config/hypr/bindings.lua").symlink_to(self.base / "missing.lua")
        code, document, _ = self.document(packages=None)
        self.assertEqual((code, document["result"]), (3, "incomplete"))
        self.assertEqual(document["checks"]["bindings"], {"state": "didNotRun", "checked": {"defaults": 1, "yours": None}})
        self.assertEqual(document["checks"]["packages"], {"state": "didNotRun", "checked": {"pendingMigrations": None}})

    def test_no_deleted_commands_and_no_plugins_are_counted_as_zero(self):
        checks = self.document()[1]["checks"]
        self.assertEqual(checks["commands"]["checked"], {"deletedCommands": 0, "yourFiles": 0})
        self.assertEqual(checks["plugins"]["checked"], {"linted": 0})

    def test_a_check_that_ran_in_part_says_so(self):
        (self.base / "target/default/hypr/helpers.lua").write_text("function o.bind_foo(keys) end")
        code, document, _ = self.document()
        self.assertEqual((code, document["checks"]["bindings"]["state"]), (3, "ranInPart"))

    def test_a_finding_has_every_field(self):
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")
        code, document, _ = self.document(packages={"a"})
        self.assertEqual((code, document["result"]), (1, "attention"))
        self.assertEqual(document["findings"], [{
            "id": impact.Finding("packages", "attention", "The update will remove a, which is installed here.", []).id,
            "check": "packages",
            "level": "attention",
            "title": "The update will remove a, which is installed here.",
            "evidence": ["migrations/1.sh"],
            "detail": "",
            "fix": "After the update, run omarchy pkg add a (aur-add for an AUR package).",
            "partial": False,
            "reason": None,
            "reviewed": False,
        }])

    def test_a_package_named_as_the_migration_spells_it_still_prints(self):
        # With more installed than removed, the name is the one read from the migration.
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")
        code, document, _ = self.document(packages={"a", "b", "c"})
        self.assertEqual((code, [finding["title"] for finding in document["findings"]]), (
            1, ["The update will remove a, which is installed here."],
        ))

    def test_all_changes_nothing(self):
        for tree in ("current", "target"):
            (self.base / tree / "default/hypr/keys.lua").write_text('o.bind("SUPER + " .. key, "x", "y")')
        self.assertEqual(self.check("--json", "--all")[1], self.check("--json")[1])
        self.assertEqual(len(self.document()[1]["findings"]), 1)

    def test_a_crash_is_a_document_with_the_line_from_stderr(self):
        with mock.patch.object(impact, "compare_commands", side_effect=RuntimeError("broke\nbadly")):
            code, document, err = self.document()
        self.assertEqual(code, 2)
        self.assertEqual(document, {
            "schemaVersion": 1, "result": "failed", "reason": "Unexpected RuntimeError: broke badly", "unreachable": False,
        })
        self.assertEqual(err, "Unexpected RuntimeError: broke badly\n")

    def test_an_unusable_tree_is_a_document(self):
        shutil.rmtree(self.base / "target/shell")
        code, document, err = self.document()
        self.assertEqual((code, document["result"]), (2, "failed"))
        self.assertEqual(document["reason"] + "\n", err)

    def test_a_failed_download_is_a_document(self):
        with mock.patch.object(impact.urllib.request, "urlopen", side_effect=OSError("no network")):
            code, out, err = self.run_main("v1.2.3", "--json")
        self.assertEqual((code, json.loads(out)["reason"]), (2, "Couldn't download the release: no network"))
        self.assertEqual(err, "Couldn't download the release: no network\n")

    def test_no_answer_from_github_is_unreachable(self):
        # Whatever the request: the list of tags, then the archive.
        listed = tag_refs("v1.2.3")
        failures = {
            "a name that doesn't resolve": (URLError(socket.gaierror(-3, "Temporary failure in name resolution")),),
            "a connection refused": (URLError(ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")),),
            "no route": (URLError(OSError(errno.ENETUNREACH, "Network is unreachable")),),
            "a timeout": (URLError(TimeoutError("timed out")),),
            "a timeout while reading": (io.BytesIO(listed), Breaks(TimeoutError("The read operation timed out"))),
            "an archive cut off": (io.BytesIO(listed), Breaks(ConnectionResetError(errno.ECONNRESET, "Connection reset"))),
        }
        steps = {1: "look up the newest release", 2: "download the release"}
        for name, answers in failures.items():
            with self.subTest(name):
                shutil.rmtree(self.cache, ignore_errors=True)
                code, out, err = self.download(*answers, args=("--channel", "rc", "--json"))
                document = json.loads(out)
                self.assertEqual((code, document["result"], document["unreachable"]), (2, "failed", True))
                step = steps[len(answers)]
                self.assertTrue(document["reason"].startswith(f"Couldn't {step}: "), document["reason"])
                self.assertEqual(err, document["reason"] + "\n")

    def test_an_answer_from_github_isnt_unreachable(self):
        failures = {
            "a rate limit": (refused(403, x_ratelimit_remaining="0"), refused(500)),
            # GitHub answered the first request, so it was reached.
            "a rate limit, then no answer": (refused(403, x_ratelimit_remaining="0"), URLError(TimeoutError("timed out"))),
            "a server error": (refused(500),),
            "a bad answer": (io.BytesIO(b"not json"),),
        }
        for name, answers in failures.items():
            with self.subTest(name):
                code, out, _ = self.download(*answers, args=("--channel", "rc", "--json"))
                self.assertEqual((code, json.loads(out)["unreachable"]), (2, False))
        with mock.patch.dict(os.environ, GITHUB_TOKEN="fictional"):
            code, out, _ = self.download(refused(401), args=("--channel", "rc", "--json"))
        self.assertEqual((code, json.loads(out)["unreachable"]), (2, False))
        self.assertIn("rejected GITHUB_TOKEN", json.loads(out)["reason"])

    def test_a_failure_that_isnt_a_download_isnt_unreachable(self):
        # A timeout of its own, waiting for the cache, isn't one from GitHub.
        cache = self.cache / "omaupdateimpact"
        cache.mkdir(parents=True)
        with mock.patch.object(impact, "CACHE_WAIT", 0.1), impact.locked(cache, impact.fcntl.LOCK_EX), \
                mock.patch.object(impact.urllib.request, "urlopen") as urlopen:
            code, out, _ = self.run_main("v1.2.3", "--json")
        urlopen.assert_not_called()
        document = json.loads(out)
        self.assertIn("another omaupdateimpact run held the cache", document["reason"])
        self.assertEqual((code, document["unreachable"]), (2, False))
        shutil.rmtree(self.base / "target/shell")
        code, out, _ = self.check("--json")
        self.assertEqual((code, json.loads(out)["unreachable"]), (2, False))
        with mock.patch.object(impact, "compare_commands", side_effect=TimeoutError("fictional")):
            self.assertFalse(self.document()[1]["unreachable"])

    def test_progress_on_a_terminal_stays_on_stderr(self):
        self.terminal = True
        code, out, err = self.download(io.BytesIO(self.archive()), args=("v1.2.3", "--json"))
        self.assertEqual((code, json.loads(out)["target"]["name"]), (0, "v1.2.3"))
        self.assertIn("Downloading v1.2.3", err)

    def bad_usage(self, *args):
        """What argparse exits with, and prints, for bad usage."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.argv", ["omaupdateimpact", *args]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as exit:
            impact.main()
        return exit.exception.code, out.getvalue(), err.getvalue()

    def test_bad_usage_is_a_document_when_json_was_asked_for(self):
        for flag in ("--json", "--js"):
            with self.subTest(flag=flag):
                code, out, err = self.bad_usage(flag, "--no-such-option")
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(out), {
                    "schemaVersion": 1, "result": "failed", "reason": "Bad usage: unrecognized arguments: --no-such-option",
                    "unreachable": False,
                })
                self.assertIn("error: unrecognized arguments: --no-such-option", err)

    def test_bad_usage_without_json_is_text_only(self):
        code, out, err = self.bad_usage("--no-such-option")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("usage:", err)

    def test_json_is_asked_for_as_argparse_reads_it(self):
        for argv, wanted in (
            (["--json"], True), (["--j"], True), (["v1.2.3", "--jso"], True),
            ([], False), (["-j"], False), (["--"], False), (["--", "--json"], False), (["--jsonx"], False),
        ):
            with self.subTest(argv=argv):
                self.assertEqual(impact.wants_json(argv), wanted)


def change(text, number):
    """A line of release notes, as GitHub lists a change."""
    return f"- {text} by @fictional-dev in #{number}\r\n"


class Reasons(ProgramCase):
    """Fictional notes. The target drops fictional-editor, and you have it installed."""

    def setUp(self):
        super().setUp()
        self.migration("1.sh", 'echo "Replace Fictional Editor with Quill"\nomarchy-pkg-drop fictional-editor\n')

    def migration(self, name, text):
        (self.base / "target/migrations" / name).write_text(text)

    def notes(self, *lines):
        (self.base / "target" / impact.NOTES).write_text("".join(lines), newline="")

    def findings(self, *args, packages=frozenset({"fictional-editor"})):
        code, out, _ = self.check("--json", *args, packages=packages)
        return code, json.loads(out)["findings"]

    def reasons(self, **kwargs):
        return [finding["reason"] for finding in self.findings(**kwargs)[1]]

    def test_a_removal_takes_the_change_its_migration_describes(self):
        self.notes("## Deprecations\r\n\r\n", change("Replace Fictional Editor with Quill", 101))
        self.assertEqual(self.reasons(), [{
            "text": "Replace Fictional Editor with Quill",
            "reference": "#101",
            "evidence": f"{impact.NOTES}:3",
        }])
        out = " ".join(self.check(packages={"fictional-editor"})[1].split())
        self.assertIn(
            "The update will remove fictional-editor, which is installed here. [1354b03] "
            "Why: Replace Fictional Editor with Quill (#101). Fix: After the update", out
        )

    def test_the_description_matches_whatever_its_case_spacing_and_full_stop(self):
        self.notes(change("replace  fictional editor with quill.", 101))
        self.assertEqual(self.reasons()[0]["reference"], "#101")

    def test_a_change_listed_twice_is_one_change(self):
        line = change("Replace Fictional Editor with Quill", 101)
        self.notes("## Removals\r\n", line, "## Deprecations\r\n", line)
        self.assertEqual(self.reasons()[0]["evidence"], f"{impact.NOTES}:2")

    def test_a_change_that_names_the_package_is_its_reason(self):
        self.migration("1.sh", "omarchy-pkg-drop fictional-editor\n")
        for text in ("Retire fictional-editor", "Remove fictional-editor.", "Replace Fictional-editor with Quill"):
            with self.subTest(text=text):
                self.notes(change(text, 102))
                self.assertEqual(self.reasons()[0]["text"], text)

    def test_a_change_that_fixes_or_adds_the_package_isnt_why_it_goes(self):
        self.migration("1.sh", "omarchy-pkg-drop fictional-editor\n")
        for text in (
            "Fix fictional-editor crashing on start",
            "Add a theme to fictional-editor",
            "Speed up Fictional-editor",
            "Remove the old theme, which broke fictional-editor",
            "Make removing fictional-editor faster",
        ):
            with self.subTest(text=text):
                self.notes(change(text, 102))
                self.assertEqual(self.reasons(), [None])

    def test_a_longer_name_or_another_case_isnt_the_package(self):
        self.migration("1.sh", "omarchy-pkg-drop fictional-editor\n")
        for text in ("Retire fictional-editor-git", "Retire @fictional-editor", "Retire FICTIONAL-EDITOR", "Retire fictional-editor.app"):
            with self.subTest(text=text):
                self.notes(change(text, 102))
                self.assertEqual(self.reasons(), [None])

    def test_two_changes_that_name_it_give_no_reason(self):
        self.notes(change("Replace Fictional Editor with Quill", 101), change("Drop fictional-editor", 102))
        self.assertEqual(self.reasons(), [None])

    def test_a_finding_with_no_clear_match_gives_no_reason(self):
        self.notes(change("Replace Fictional Editor with Quill and Ink", 101), "- Replace Fictional Editor with Quill\r\n")
        self.assertEqual(self.reasons(), [None])
        self.assertNotIn("Why:", self.check(packages={"fictional-editor"})[1])

    def test_a_shortcut_takes_the_one_change_that_names_its_keys(self):
        (self.home / ".config/hypr").mkdir(parents=True)
        (self.home / ".config/hypr/bindings.lua").write_text('o.bind("SUPER + M", "Mail", "mail")')
        (self.base / "target/default/hypr/bindings.lua").write_text(
            'o.bind("SUPER + W", "Close", "close-it")\no.bind("SUPER + M", "Minimize", "min")'
        )
        for text, wanted in (
            ("Add `Super + M` to minimize a window", True),
            ("Add Win + m to minimize a window", True),
            ("Add Super + Shift + M to minimize a window", False),
            ("Add Super + MM to minimize a window", False),
        ):
            with self.subTest(text=text):
                self.notes(change(text, 104))
                self.assertEqual(self.reasons(packages=frozenset()), [{
                    "text": text, "reference": "#104", "evidence": f"{impact.NOTES}:1",
                } if wanted else None])

    def test_a_move_takes_the_one_change_that_names_either_key(self):
        (self.base / "current/default/hypr/bindings.lua").write_text('o.bind("SUPER + C", "Calc", "calc")')
        (self.base / "target/default/hypr/bindings.lua").write_text('o.bind("SUPER + SHIFT + C", "Calc", "calc")')
        self.notes(change("Move Calculator to Super + Shift + C", 105))
        _, findings = self.findings("--all", packages=frozenset())
        self.assertEqual(findings[0]["title"], 'Calc: SUPER + C -> SUPER + SHIFT + C')
        self.assertEqual(findings[0]["reason"]["reference"], "#105")

    def test_a_list_of_new_shortcuts_takes_no_reason(self):
        (self.base / "target/default/hypr/bindings.lua").write_text(
            'o.bind("SUPER + W", "Close", "close-it")\no.bind("SUPER + N", "Notes", "notes")'
        )
        self.notes(change("Add Super + N for notes", 106))
        self.assertEqual(self.reasons(packages=frozenset()), [None])

    def test_a_deleted_command_takes_the_one_change_that_names_it(self):
        (self.base / "current/bin/omarchy-sync-notes").write_text("#!/bin/bash\n")
        (self.home / ".local/bin").mkdir(parents=True)
        (self.home / ".local/bin/sync").write_text("#!/bin/sh\nomarchy-sync-notes\n")
        for text, wanted in (("Fold omarchy-sync-notes into omarchy-sync", True), ("Add omarchy-sync-notes-all", False)):
            with self.subTest(text=text):
                self.notes(change(text, 107))
                self.assertEqual(self.reasons(packages=frozenset())[0] is not None, wanted)

    def test_an_edit_takes_the_change_its_migration_describes(self):
        (self.home / ".config/app").mkdir(parents=True)
        (self.home / ".config/app/app.conf").write_text("mine\n")
        self.migration("1.sh", 'echo "Brighten the app theme"\nsed -i s/a/b/ ~/.config/app/app.conf\n')
        self.notes(change("Brighten the app theme", 108))
        self.assertEqual(self.reasons(packages=frozenset())[0]["reference"], "#108")

    def test_a_migration_that_doesnt_echo_first_says_nothing(self):
        for text in (
            '# Replace Fictional Editor with Quill\nomarchy-pkg-drop fictional-editor\n',
            'true\necho "Replace Fictional Editor with Quill"\nomarchy-pkg-drop fictional-editor\n',
            'echo "Replace Fictional Editor with $NAME"\nomarchy-pkg-drop fictional-editor\n',
            'echo "Replace Fictional Editor" "with Quill"\nomarchy-pkg-drop fictional-editor\n',
        ):
            with self.subTest(text=text):
                self.migration("1.sh", text)
                self.notes(change("Replace Fictional Editor with Quill", 101), change("Replace Fictional Editor with $NAME", 102))
                self.assertEqual(self.reasons(), [None])

    def test_a_line_that_isnt_a_listed_change_is_no_reason(self):
        self.notes(
            "Replace Fictional Editor with Quill by @fictional-dev in #101\r\n",
            "- Replace Fictional Editor with Quill (#101)\r\n",
            "- Replace Fictional Editor with Quill by fictional-dev in #101\r\n",
        )
        self.assertEqual(self.reasons(), [None])

    def test_an_unknown_takes_no_reason(self):
        self.migration("1.sh", 'echo "Replace Fictional Editor with Quill"\nomarchy-pkg-drop "${editors[@]}"\n')
        self.notes(change("Replace Fictional Editor with Quill", 101))
        self.assertEqual(self.reasons(), [None])

    def test_missing_notes_change_nothing_but_the_reasons(self):
        self.notes(change("Replace Fictional Editor with Quill", 101))
        with_notes = self.check("--json", packages={"fictional-editor"})
        (self.base / "target" / impact.NOTES).unlink()
        without = self.check("--json", packages={"fictional-editor"})
        self.assertEqual(with_notes[0], without[0])
        self.assertEqual(json.loads(without[1])["findings"][0]["reason"], None)
        self.assertEqual(
            json.loads(with_notes[1]) | {"findings": None}, json.loads(without[1]) | {"findings": None}
        )


class ReasonsFromRealNotes(unittest.TestCase):
    """v4.5.0-rc2's own notes, for packages a migration could remove."""

    def reason(self, package):
        finding = impact.Finding("packages", impact.ATTENTION, "", [], about=(("package", package),))
        impact.give_reasons([finding], FIXTURES / "releases/v4.5.0-rc2")
        return finding.reason and finding.reason.reference

    def test_a_package_a_change_only_mentions_takes_no_reason(self):
        for package in ("mpv", "docker", "file", "which", "neovim", "lua", "polkit", "tailscale", "clang", "gum"):
            with self.subTest(package=package):
                self.assertIsNone(self.reason(package))

    def test_a_package_a_change_removes_or_replaces_takes_it(self):
        self.assertEqual(self.reason("tensaku"), "#9446")
        self.assertEqual(self.reason("lazydocker"), "#14230")

    def test_dua_cli_still_takes_its_reason_through_its_migration(self):
        finding = impact.Finding(
            "packages", impact.ATTENTION, "", [],
            about=(("migration", "migrations/1791345484.sh"), ("package", "dua-cli")),
        )
        impact.give_reasons([finding], FIXTURES / "releases/v4.5.0-rc2")
        self.assertEqual(finding.reason.reference, "#14426")


class Notes(ProgramCase):
    """Fetching the notes along with a release, and keeping them in its folder."""

    INSTALLED = frozenset({"fictional-editor"})

    def setUp(self):
        super().setUp()
        (self.base / "target/migrations/1.sh").write_text('echo "Retire Fictional Editor"\nomarchy-pkg-drop fictional-editor\n')
        self.kept = self.cache / "omaupdateimpact/v1.2.3" / impact.NOTES

    def download(self, *args, notes=None):
        return super().download(io.BytesIO(self.archive()), args=("v1.2.3", *args), notes=notes, packages=self.INSTALLED)

    def answered(self, notes, *args):
        """Run with the archive, and the notes request answered by notes."""
        with mock.patch.object(impact.urllib.request, "urlopen", side_effect=[io.BytesIO(self.archive()), notes]), \
                mock.patch.object(impact, "installed_packages", return_value=self.INSTALLED):
            return self.run_main("v1.2.3", *args)

    def test_notes_are_kept_with_the_release_and_give_reasons(self):
        notes = "## Deprecations\r\n\r\n" + change("Retire Fictional Editor", 109)
        code, out, err = self.download(notes=notes)
        self.assertEqual((code, err), (1, ""))
        self.assertIn("Why: Retire Fictional Editor (#109).", out)
        self.assertEqual(self.kept.read_bytes(), notes.encode())

    def test_kept_notes_arent_fetched_again(self):
        self.download(notes=change("Retire Fictional Editor", 109))
        with mock.patch.object(impact.urllib.request, "urlopen") as urlopen, \
                mock.patch.object(impact, "installed_packages", return_value=self.INSTALLED):
            code, out, _ = self.run_main("v1.2.3")
        urlopen.assert_not_called()
        self.assertEqual(code, 1)
        self.assertIn("Why: Retire Fictional Editor (#109).", out)

    def test_a_cached_release_without_notes_fetches_only_the_notes(self):
        shutil.copytree(self.base / "target", self.cache / "omaupdateimpact/v1.2.3")
        with mock.patch.object(impact.urllib.request, "urlopen", return_value=io.BytesIO(b'{"body": "notes"}')) as urlopen, \
                mock.patch.object(impact, "installed_packages", return_value=self.INSTALLED):
            self.assertEqual(self.run_main("v1.2.3")[0], 1)
        self.assertEqual([call.args[0].full_url for call in urlopen.call_args_list], [
            "https://api.github.com/repos/omacom/omarchy/releases/tags/v1.2.3",
        ])
        self.assertEqual(self.kept.read_text(), "notes")

    def test_a_release_with_no_notes_keeps_empty_notes(self):
        for notes in (b'{"body": null}', b'{"body": ""}', b"{}"):
            with self.subTest(notes=notes):
                shutil.rmtree(self.cache, ignore_errors=True)
                code, _, err = self.answered(io.BytesIO(notes))
                self.assertEqual((code, err), (1, ""))
                self.assertEqual(self.kept.read_text(), "")

    def test_a_tag_with_no_release_yet_keeps_no_notes_and_says_so(self):
        # Omarchy tags and ships a release before it publishes the Release, so its notes come later.
        document = json.loads(self.download("--json")[1])
        shutil.rmtree(self.cache)
        code, out, err = self.answered(refused(404), "--json")
        self.assertEqual((code, json.loads(out)), (1, document))
        self.assertEqual(err, "The release notes for v1.2.3 aren't published yet, so no finding says why.\n")
        self.assertFalse(self.kept.exists())
        # The next run asks again, and keeps them once they are published.
        notes = change("Retire Fictional Editor", 109)
        with mock.patch.object(impact.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps({"body": notes}).encode())) as urlopen, \
                mock.patch.object(impact, "installed_packages", return_value=self.INSTALLED):
            code, out, err = self.run_main("v1.2.3")
        self.assertEqual([call.args[0].full_url for call in urlopen.call_args_list], [
            "https://api.github.com/repos/omacom/omarchy/releases/tags/v1.2.3",
        ])
        self.assertEqual((code, err), (1, ""))
        self.assertIn("Why: Retire Fictional Editor (#109).", out)
        self.assertEqual(self.kept.read_bytes(), notes.encode())

    def test_notes_that_cant_be_fetched_change_nothing_but_the_reasons(self):
        document = json.loads(self.download("--json", notes=change("Retire Fictional Editor", 109))[1])
        self.assertEqual(document["findings"][0]["reason"]["reference"], "#109")
        document["findings"][0]["reason"] = None
        failures = (
            lambda: OSError("no network"), lambda: refused(500), lambda: refused(403, x_ratelimit_remaining="0"),
            lambda: io.BytesIO(b"not json"), lambda: io.BytesIO(b"[]"), lambda: io.BytesIO(b'{"body": 1}'),
        )
        for failure in failures:
            with self.subTest(failure=failure):
                shutil.rmtree(self.cache)
                code, out, err = self.answered(failure(), "--json")
                self.assertEqual((code, json.loads(out)), (1, document))
                self.assertTrue(err.startswith("Couldn't fetch the release notes, so no finding says why: "), err)
                self.assertEqual(len(err.splitlines()), 1)
                # Nothing is kept, not even part of the notes, so the next run asks again.
                self.assertEqual({path.name for path in self.kept.parent.iterdir()}, {"bin", "default", "migrations", "shell"})

    def test_a_target_folder_is_never_fetched_for(self):
        with mock.patch.object(impact.urllib.request, "urlopen") as urlopen:
            self.assertEqual(self.check("v1.2.3")[0], 0)
        urlopen.assert_not_called()


class Bindings(ProgramCase):
    def setUp(self):
        super().setUp()
        (self.home / ".config/hypr").mkdir(parents=True)
        self.bindings = self.home / ".config/hypr/bindings.lua"

    def assert_unreadable(self, checks="bindings"):
        code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertIn("bindings.lua couldn't be read", " ".join(out.split()))
        self.assertIn(f"These checks didn't run: {checks}.", out)

    def test_no_bindings_file_is_fine(self):
        self.assertEqual(self.check()[0], 0)

    def test_a_broken_link_is_unknown(self):
        self.bindings.symlink_to(self.base / "missing.lua")
        self.assert_unreadable()

    def test_a_broken_link_above_the_file_is_unknown(self):
        self.bindings.parent.rmdir()
        self.bindings.parent.symlink_to(self.base / "unmounted")
        self.assert_unreadable()

    def test_a_broken_link_further_up_is_unknown(self):
        config = self.home / ".config"
        self.bindings.parent.rmdir()
        config.rmdir()
        config.symlink_to(self.base / "unmounted")
        self.assert_unreadable("bindings, plugins")

    def test_a_link_to_a_folder_with_no_bindings_is_fine(self):
        config = self.home / ".config"
        self.bindings.parent.rmdir()
        config.rmdir()
        (self.base / "dotfiles").mkdir()
        config.symlink_to(self.base / "dotfiles")
        self.assertEqual(self.check()[0], 0)

    def test_no_hypr_folder_is_fine(self):
        self.bindings.parent.rmdir()
        self.assertEqual(self.check()[0], 0)

    def test_unbinding_both_ends_of_a_move_exits_0(self):
        (self.base / "current/default/hypr/bindings.lua").write_text('o.bind("SUPER + Q", "Calc", "c")')
        (self.base / "target/default/hypr/bindings.lua").write_text('o.bind("SUPER + SHIFT + Q", "Calc", "c")')
        self.bindings.write_text('hl.unbind("SUPER + Q")\nhl.unbind("SUPER + SHIFT + Q")')
        self.assertEqual(self.check()[0], 0)

    def test_a_folder_is_unknown(self):
        self.bindings.mkdir()
        self.assert_unreadable()

    def test_a_pipe_is_unknown_and_not_read(self):
        os.mkfifo(self.bindings)
        self.assert_unreadable()

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_denied_file_is_unknown(self):
        self.bindings.touch(mode=0)
        self.assert_unreadable()

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_denied_folder_is_unknown(self):
        self.bindings.touch()
        self.bindings.parent.chmod(0)
        self.addCleanup(self.bindings.parent.chmod, 0o755)
        self.assert_unreadable()

    def test_a_link_to_a_file_is_read(self):
        real = self.base / "real.lua"
        real.write_text('o.bind("SUPER + M", "Mail", "mail")')
        self.bindings.symlink_to(real)
        (self.base / "target/default/hypr/bindings.lua").write_text('o.bind("SUPER + M", "Minimize", "min")')
        self.assertEqual(self.check()[0], 1)

    def test_a_changed_computed_key_exits_3(self):
        (self.base / "target/default/hypr/keys.lua").write_text('o.bind("SUPER + " .. key, "x", "y")')
        code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertIn("It could land on one of your keys.", " ".join(out.split()))

    def test_an_unchanged_computed_key_exits_0(self):
        for tree in ("current", "target"):
            (self.base / tree / "default/hypr/keys.lua").write_text('o.bind("SUPER + " .. key, "x", "y")')
        code, out, _ = self.check()
        self.assertEqual(code, 0)
        self.assertIn("1 computed key not compared.", self.check("--all")[1])
        self.assertIn("Nothing found", out)

    def test_a_computed_key_of_the_users_exits_3(self):
        self.bindings.write_text('o.bind("SUPER + " .. key, "x", "y")')
        self.assertEqual(self.check()[0], 3)

    def test_a_computed_key_that_changed_ran_in_part(self):
        (self.base / "target/default/hypr/keys.lua").write_text('o.bind("SUPER + " .. key, "x", "y")')
        code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertEqual(out.splitlines()[-1], "These checks ran in part: bindings.")
        self.assertNotIn("Nothing found", out)

    def test_your_own_computed_key_ran_in_part(self):
        self.bindings.write_text('o.bind("SUPER + " .. key, "x", "y")')
        self.assertEqual(self.check()[1].splitlines()[-1], "These checks ran in part: bindings.")

    def test_an_unreadable_bindings_file_outranks_a_computed_key(self):
        self.bindings.symlink_to(self.base / "missing.lua")
        (self.base / "target/default/hypr/keys.lua").write_text('o.bind("SUPER + " .. key, "x", "y")')
        out = self.check()[1]
        self.assertEqual(out.splitlines()[-1], "These checks didn't run: bindings.")
        self.assertNotIn("of yours", out.splitlines()[1])

    def test_an_unknown_helper_exits_3(self):
        (self.base / "target/default/hypr/helpers.lua").write_text("function o.bind_foo(keys) end")
        code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertIn("o.bind_foo", out)

    def test_a_helper_outside_helpers_lua_is_found(self):
        (self.base / "target/default/hypr/keys.lua").write_text("function o.bind_foo(keys) end")
        self.assertEqual(self.check()[0], 3)

    def test_a_clash_still_exits_1_beside_an_unknown(self):
        self.bindings.write_text('o.bind("SUPER + M", "Mail", "mail")\no.bind("SUPER + " .. key, "x", "y")')
        (self.base / "target/default/hypr/bindings.lua").write_text('o.bind("SUPER + M", "Minimize", "min")')
        self.assertEqual(self.check()[0], 1)

    def test_dictation_from_a_release_candidate_has_not_gone(self):
        (self.base / "current/default/hypr/voxtype.lua").write_text(
            """
            o.bind("SUPER + CTRL + X", "Toggle dictation", "voxtype record toggle")
            o.bind("F9", "Start dictation (push-to-talk)", "voxtype record start")
            o.bind("F9", "Stop dictation (push-to-talk)", "voxtype record stop", { release = true })
            """
        )
        (self.base / "target/default/hypr/dictation.lua").write_text(
            """
            if backend and not o.cmd_missing(backend) then
              o.bind("SUPER + CTRL + X", "Toggle dictation", "omarchy-dictation toggle")
              o.bind_hold("F9", "Start dictation (push-to-talk)", "omarchy-dictation start", "Stop dictation (push-to-talk)", "omarchy-dictation stop")
              -- A modifier's mask changes between its press and release.
              o.bind_hold("ALT + Alt_R", "Start dictation (push-to-talk)", "omarchy-dictation start", "Stop dictation (push-to-talk)", "omarchy-dictation stop", { ignore_mods = true })
            end
            """
        )
        self.bindings.write_text('o.bind("ALT + Alt_R", "Mine", "mine")')
        code, out, _ = self.check()
        out = " ".join(out.split())
        self.assertEqual(code, 1)
        self.assertNotIn("removed", out)
        self.assertIn("ALT + ALT_R: your", out)


class UnreadableFiles(ProgramCase):
    def setUp(self):
        super().setUp()
        (self.base / "current/bin/omarchy-gone").touch()
        self.hooks = self.home / ".config/omarchy/hooks"
        self.hooks.mkdir(parents=True)

    def assert_unknown(self, shown, reason):
        code, out, _ = self.check()
        self.assertEqual(code, 3)
        self.assertIn(f"{shown} couldn't be read", " ".join(out.split()))
        self.assertIn(reason, " ".join(out.split()))
        self.assertIn("These checks didn't run: commands.", out)

    def test_a_broken_link_in_a_folder_is_unknown(self):
        (self.hooks / "tool.hook").symlink_to(self.base / "missing")
        self.assert_unknown("~/.config/omarchy/hooks/tool.hook", "It's a broken link")

    def test_a_broken_bashrc_is_unknown(self):
        (self.home / ".bashrc").symlink_to(self.base / "unmounted/.bashrc")
        self.assert_unknown("~/.bashrc", "It's a broken link")

    def test_a_broken_scanned_folder_is_unknown(self):
        self.hooks.rmdir()
        self.hooks.symlink_to(self.base / "unmounted")
        self.assert_unknown("~/.config/omarchy/hooks", "It's a broken link")

    def test_a_broken_new_folder_is_unknown(self):
        (self.home / ".local").mkdir()
        (self.home / ".local/bin").symlink_to(self.base / "unmounted")
        self.assert_unknown("~/.local/bin", "It's a broken link")

    def test_a_broken_link_above_a_single_file_is_unknown(self):
        (self.home / ".config/fish").symlink_to(self.base / "unmounted")
        self.assert_unknown("~/.config/fish/config.fish", "It's a broken link")

    def test_a_file_in_place_of_a_folder_is_unknown(self):
        self.hooks.rmdir()
        self.hooks.write_text("omarchy-gone\n")
        self.assert_unknown("~/.config/omarchy/hooks", "It isn't a folder")

    def test_a_folder_in_place_of_a_file_is_unknown(self):
        (self.home / ".bashrc").mkdir()
        self.assert_unknown("~/.bashrc", "It isn't a file")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_denied_file_is_unknown(self):
        (self.hooks / "tool.hook").touch(mode=0)
        self.assert_unknown("~/.config/omarchy/hooks/tool.hook", "Permission denied")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_denied_single_file_is_unknown(self):
        (self.home / ".zshrc").touch(mode=0)
        self.assert_unknown("~/.zshrc", "Permission denied")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_denied_folder_inside_a_scanned_one_is_unknown(self):
        (self.hooks / "private").mkdir()
        (self.hooks / "private").chmod(0)
        self.addCleanup((self.hooks / "private").chmod, 0o755)
        self.assert_unknown("~/.config/omarchy/hooks/private", "Permission denied")

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_a_denied_scanned_folder_is_unknown(self):
        self.hooks.chmod(0)
        self.addCleanup(self.hooks.chmod, 0o755)
        self.assert_unknown("~/.config/omarchy/hooks", "Permission denied")

    def test_a_missing_file_or_folder_is_fine(self):
        self.hooks.rmdir()
        self.assertEqual(self.check()[0], 0)

    def test_a_call_outranks_an_unreadable_file(self):
        (self.hooks / "tool.hook").symlink_to(self.base / "missing")
        (self.hooks / "my.hook").write_text("omarchy-gone\n")
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("These checks ran in part: commands.", out)
        self.assertIn("1 of your files for 1 deleted command", " ".join(out.split()))

    def test_a_call_names_every_line_to_change(self):
        (self.hooks / "my.hook").write_text("omarchy-gone\n# omarchy-gone\nomarchy-gone again\n")
        self.assertIn("Fix: Change or remove lines 1, 3.", self.check()[1])

    def test_an_unchanged_shipped_file_exits_0(self):
        (self.base / "current/install").mkdir()
        (self.base / "current/install/tool.hook").write_text("omarchy-gone\n")
        (self.hooks / "tool.hook").write_text("omarchy-gone\n")
        code, out, _ = self.check("--all")
        self.assertEqual(code, 0)
        self.assertIn("Omarchy's own", " ".join(out.split()))
        self.assertIn("Nothing found", out)

    def test_an_edited_shipped_file_exits_1(self):
        (self.base / "current/install").mkdir()
        (self.base / "current/install/tool.hook").write_text("omarchy-gone\n")
        (self.hooks / "tool.hook").write_text("omarchy-gone --mine\n")
        self.assertEqual(self.check()[0], 1)


class Trees(ProgramCase):
    def setUp(self):
        super().setUp()
        self.root = self.base / "current"
        self.target = self.base / "target"
        self.empty = self.base / "empty"
        self.empty.mkdir()

    def compare(self, root, target):
        return self.run_argv("--root", str(root), "--target", str(target), "--home", str(self.home))

    def assert_refused(self, result, *names):
        code, out, err = result
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith("Can't compare: "), err)
        for name in names:
            self.assertIn(name, err)

    def test_a_good_pair_of_trees_is_accepted(self):
        self.assertEqual(self.check()[0], 0)

    def test_a_missing_or_empty_root_exits_2(self):
        for tree in (self.base / "nonexistent", self.empty):
            with self.subTest(tree=tree):
                self.assert_refused(self.compare(tree, self.target), str(tree), "installed", *impact.TREE_PARTS)

    def test_a_missing_or_empty_target_exits_2(self):
        for tree in (self.base / "nonexistent", self.empty):
            with self.subTest(tree=tree):
                self.assert_refused(self.compare(self.root, tree), str(tree), "release", *impact.TREE_PARTS)

    def test_both_trees_missing_exits_2(self):
        missing = self.base / "nonexistent"
        self.assert_refused(self.compare(missing, missing), str(missing))

    def test_a_file_is_not_a_tree(self):
        path = self.base / "file"
        path.touch()
        self.assert_refused(self.compare(path, self.target), str(path))

    def test_names_only_the_part_that_is_missing(self):
        for part in impact.TREE_PARTS:
            with self.subTest(part=part):
                tree = self.tree(f"without-{part.replace('/', '-')}", 'o.bind("SUPER + W", "Close", "close-it")')
                shutil.rmtree(tree / part)
                result = self.compare(self.root, tree)
                self.assert_refused(result, f"nothing in {part}.")

    def test_a_part_with_nothing_in_it_counts_as_missing(self):
        for part in ("bin", "migrations", "shell"):
            with self.subTest(part=part):
                tree = self.tree(f"hollow-{part}", 'o.bind("SUPER + W", "Close", "close-it")')
                (tree / part / "keep").unlink()
                self.assert_refused(self.compare(self.root, tree), f"nothing in {part}.")

    def test_a_bad_root_stops_before_the_download(self):
        with mock.patch.object(impact.urllib.request, "urlopen") as urlopen:
            result = self.run_argv("--root", str(self.base / "nonexistent"), "--home", str(self.home), "v1.2.3")
        self.assert_refused(result, "installed")
        urlopen.assert_not_called()

    def test_a_downloaded_release_must_be_usable_too(self):
        shutil.rmtree(self.target / "shell")
        self.assert_refused(self.download(io.BytesIO(self.archive())), "release", "nothing in shell.")

    def test_no_readable_bindings_exits_2(self):
        unreadable = {
            "no bindings": "",
            "only comments": '-- o.bind("SUPER + W", "Close", "close-it")',
            "only computed keys": 'o.bind("SUPER + " .. n, "x", "y")',
            "a format it doesn't know": 'o.key("SUPER + W", "Close", "close-it")',
        }
        for reason, text in unreadable.items():
            with self.subTest(reason=reason):
                tree = self.tree(f"unreadable-{len(reason)}", text)
                self.assert_refused(self.compare(tree, self.target), str(tree), "installed", "bindings")
                self.assert_refused(self.compare(self.root, tree), str(tree), "release", "bindings")

    def test_no_lua_files_exits_2(self):
        (self.target / "default/hypr/bindings.lua").unlink()
        self.assert_refused(self.compare(self.root, self.target), "release", "bindings")

    def test_bindings_in_the_helpers_file_do_not_count(self):
        (self.target / "default/hypr/bindings.lua").rename(self.target / "default/hypr/helpers.lua")
        self.assert_refused(self.compare(self.root, self.target), "release", "bindings")


class InstalledTree(ProgramCase):
    def run_with(self, *args, **environment):
        target = ("--target", str(self.base / "target"), "--home", str(self.home))
        with mock.patch.dict(os.environ, environment), \
                mock.patch.object(impact, "INSTALLED", str(self.base / "fallback")), \
                mock.patch.object(impact, "installed_packages", return_value=set()):
            if "OMARCHY_PATH" not in environment:
                os.environ.pop("OMARCHY_PATH", None)
            return self.run_argv(*target, *args)

    def test_omarchy_path_is_used_when_set(self):
        self.assertEqual(self.run_with(OMARCHY_PATH=str(self.base / "current"))[0], 0)

    def test_omarchy_path_is_what_gets_refused(self):
        code, _, err = self.run_with(OMARCHY_PATH=str(self.base / "nowhere"))
        self.assertEqual(code, 2)
        self.assertIn(str(self.base / "nowhere"), err)

    def test_without_omarchy_path_it_falls_back(self):
        code, _, err = self.run_with()
        self.assertEqual(code, 2)
        self.assertIn(str(self.base / "fallback"), err)

    def test_an_empty_omarchy_path_falls_back(self):
        code, _, err = self.run_with(OMARCHY_PATH="")
        self.assertEqual(code, 2)
        self.assertIn(str(self.base / "fallback"), err)

    def test_root_overrides_omarchy_path(self):
        root = str(self.base / "current")
        self.assertEqual(self.run_with("--root", root, OMARCHY_PATH=str(self.base / "nowhere"))[0], 0)


class InstalledVersion(ProgramCase):
    def stub(self, script):
        directory = self.base / "stub"
        directory.mkdir()
        command = directory / "omarchy-version"
        command.write_text(f"#!/bin/sh\n{script}\n")
        command.chmod(0o755)
        return str(directory)

    def first_line(self, path):
        with mock.patch.dict(os.environ, PATH=path):
            return self.check()[1].splitlines()[0]

    def test_shows_what_omarchy_version_says(self):
        self.assertIn("Omarchy 4.0.6-1 ->", self.first_line(self.stub("echo 4.0.6-1")))

    def test_keeps_a_dev_version_whole(self):
        self.assertIn("Omarchy dev (abc1234) ->", self.first_line(self.stub('echo "dev (abc1234)"')))

    def test_a_failing_command_is_unknown(self):
        self.assertIn("Omarchy unknown ->", self.first_line(self.stub("exit 1")))

    def test_no_output_is_unknown(self):
        self.assertIn("Omarchy unknown ->", self.first_line(self.stub("true")))

    def test_a_missing_command_is_unknown(self):
        self.assertIn("Omarchy unknown ->", self.first_line(str(self.base / "nowhere")))

    def test_the_copy_in_a_tree_is_never_run(self):
        marker = self.base / "ran"
        for name in ("current", "target"):
            command = self.base / name / "bin/omarchy-version"
            command.write_text(f"#!/bin/sh\ntouch {marker}\n")
            command.chmod(0o755)
        self.assertIn("Omarchy unknown ->", self.first_line(str(self.base / "nowhere")))
        self.assertFalse(marker.exists())


class Downloads(ProgramCase):
    def test_a_good_archive_is_used(self):
        code, _, err = self.download(io.BytesIO(self.archive()))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((self.cache / "omaupdateimpact/v1.2.3/bin").is_dir())

    def test_a_truncated_archive_exits_2(self):
        data = self.archive()
        self.assert_download_failed(self.download(io.BytesIO(data[: len(data) // 2])))

    def test_a_corrupt_archive_exits_2(self):
        data = b"\x1f\x8b\x08\x00" + bytes(6) + b"\xff" * 64
        self.assert_download_failed(self.download(io.BytesIO(data)))

    def test_a_bad_checksum_exits_2(self):
        data = self.archive()
        self.assert_download_failed(self.download(io.BytesIO(data[:-8] + bytes(8))))

    def test_a_page_instead_of_an_archive_exits_2(self):
        self.assert_download_failed(self.download(io.BytesIO(b"<html>Not here</html>")))

    def test_an_empty_download_exits_2(self):
        self.assert_download_failed(self.download(io.BytesIO(b"")))

    def test_a_tar_error_exits_2(self):
        data = gzip.compress(b"not a tar file " * 100)
        self.assert_download_failed(self.download(io.BytesIO(data)))

    def test_an_archive_without_a_release_exits_2(self):
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode="w:gz") as tar:
            tar.add(self.base / "target/default/hypr/bindings.lua", arcname="bindings.lua")
        self.assert_download_failed(self.download(io.BytesIO(output.getvalue())))

    def test_a_dropped_connection_exits_2(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.side_effect = IncompleteRead(b"")
        self.assert_download_failed(self.download(response))


    def test_a_download_is_quiet_when_stderr_is_not_a_terminal(self):
        self.assertEqual(self.download(io.BytesIO(self.archive()))[2], "")


class Terminals(ProgramCase):
    def setUp(self):
        super().setUp()
        self.terminal = True

    def test_a_download_says_what_it_is_fetching_and_how_much(self):
        code, out, err = self.download(io.BytesIO(self.archive()))
        self.assertEqual(code, 0)
        self.assertIn("Downloading v1.2.3", err)
        self.assertRegex(err, r"\d MB\n$")
        self.assertNotIn("Downloading", out)

    def attention(self):
        (self.home / ".config/hypr").mkdir(parents=True)
        (self.home / ".config/hypr/bindings.lua").write_text('o.bind("SUPER + M", "Mail", "mail")')
        (self.base / "target/default/hypr/bindings.lua").write_text('o.bind("SUPER + M", "Minimize", "min")')
        return self.check()

    def test_a_terminal_gets_colour(self):
        out = self.attention()[1]
        self.assertIn("\033[1;31mNeeds attention\033[0m", out)
        self.assertIn("\033[1;32mFix:\033[0m", out)

    def test_colour_doesnt_change_where_lines_break(self):
        colour = self.attention()[1]
        self.terminal = False
        self.assertEqual(re.sub(r"\033\[[\d;]*m", "", colour), self.check()[1])

    def test_no_color_turns_it_off(self):
        with mock.patch.dict(os.environ, NO_COLOR="1"):
            self.assertNotIn("\033", self.attention()[1])

    def test_an_empty_no_color_changes_nothing(self):
        with mock.patch.dict(os.environ, NO_COLOR=""):
            self.assertIn("\033", self.attention()[1])

    def test_a_clean_result_is_coloured_too(self):
        self.assertIn("\033[1;32mNothing found that needs attention.\033[0m", self.check()[1])

    def every_section(self, columns):
        """A report with findings of every level and one reviewed, on a terminal this wide."""
        self.descriptor = pseudo_terminal(self, columns)
        (self.home / ".config/hypr").mkdir(parents=True, exist_ok=True)
        (self.home / ".config/hypr/bindings.lua").write_text('o.bind("SUPER + M", "Mail", "mail")')
        (self.base / "target/default/hypr/bindings.lua").write_text(
            'o.bind("SUPER + M", "Minimize the window to the dock", "min")\no.bind("SUPER + N", "Notes", "notes")'
        )
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop fictional-editor\n")
        (self.base / "target/migrations/2.sh").write_text('omarchy-pkg-drop "${targets[@]}"\nrm -f "$1"\n')
        packages = {"fictional-editor"}
        found = json.loads(self.check("--json", packages=packages)[1])["findings"]
        clash = next(f["id"] for f in found if f["check"] == "bindings" and f["level"] == "attention")
        reviewed = self.check("--all", "--ack", clash, packages=packages)[1]
        self.check("--unack", clash, packages=packages)
        return self.check(packages=packages)[1], self.check("--all", packages=packages)[1], reviewed

    def test_every_line_fits_a_narrow_terminal(self):
        for columns in (60, 40):
            for out in self.every_section(columns):
                with self.subTest(columns=columns, out=out):
                    for title in ("Needs attention", "Worth knowing", "Limits of this check", "These checks ran in part"):
                        self.assertIn(title, out)
                    self.assertEqual(too_wide(out, columns), [])
            self.assertIn("Reviewed\033[0m.", out)

    def test_nothing_to_copy_is_split_on_a_narrow_terminal(self):
        for out in self.every_section(40):
            held, split = split_to_copy(out)
            self.assertGreaterEqual(held, 2)
            self.assertEqual(split, 0, out)

    def test_a_notes_title_is_left_to_the_terminal(self):
        self.descriptor = pseudo_terminal(self, 40)
        path = ".config/fictional-app/a-folder-of-its-own/fictional.conf"
        (self.home / path).parent.mkdir(parents=True)
        (self.home / path).write_text("mine\n")
        (self.base / "target/migrations/1.sh").write_text(f"sed -i s/a/b/ ~/{path}\n")
        self.assertIn(f"\n    - migrations/1.sh may edit ~/{path}\n", self.check("--all")[1])

    def test_a_wide_terminal_and_none_fill_to_88(self):
        wide = self.every_section(200)
        self.terminal = False
        self.assertEqual([demo.plain(out) for out in wide], list(self.every_section(200)))
        self.assertGreater(max(len(line) for line in wide[0].splitlines()), 80)
        self.assertEqual([line for out in wide for line in too_wide(out, 88)], [])

    def test_a_failed_download_ends_the_progress_line(self):
        response = mock.MagicMock()
        response.__enter__.return_value.read.side_effect = IncompleteRead(b"")
        code, _, err = self.download(response)
        self.assertEqual(code, 2)
        self.assertTrue(err.splitlines()[-1].startswith("Couldn't download the release"))


class Tags(ProgramCase):
    def test_good_tags_are_accepted(self):
        for tag in ("v1.2.3", "v4.5.0-rc2", "v10.20.30-rc11"):
            with self.subTest(tag=tag):
                self.assertTrue(impact.TAG.fullmatch(tag))

    def test_a_bad_tag_exits_2_before_the_network_or_the_cache(self):
        bad = (
            "../../x", "v1.2.3/../../x", "main", "1.2.3", "v1.2", "v1.2.3rc1", "v1.2.3-beta1",
            "v1.2.3-rc", "v1.2.3\n", "v\u0661.2.3", ".", "..",
        )
        for tag in bad:
            with self.subTest(tag=tag), mock.patch.object(impact.urllib.request, "urlopen") as urlopen:
                code, out, err = self.run_main(tag)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(len(err.splitlines()), 1)
                self.assertIn("isn't a release tag", err)
                urlopen.assert_not_called()
                self.assertFalse(self.cache.exists())

    def test_a_bad_tag_is_refused_with_target_too(self):
        code, _, err = self.check("../../x")
        self.assertEqual(code, 2)
        self.assertIn("isn't a release tag", err)

    def test_a_bad_tag_from_the_api_is_never_a_cache_path(self):
        for channel in ("stable", "rc"):
            for body in (tag_refs("../../x"), tag_refs("v1.2.3/../.."), b'[{"ref": "refs/tags/../../x"}]'):
                with self.subTest(channel=channel, body=body):
                    self.assert_download_failed(
                        self.download(io.BytesIO(body), args=("--channel", channel)), "look up the newest release",
                    )
        self.assertFalse((self.base / "x").exists())

    def test_the_listing_skips_tags_of_another_shape(self):
        # Omarchy has tagged v4.0.0-beta3, and nothing but refs/tags/ names a tag.
        others = [
            {"ref": "refs/tags/v9.9.9/x"}, {"ref": "refs/tags/9.9.9"}, {"ref": "refs/tags/v9.9.9-beta3"},
            {"ref": "refs/tags/v9.9"}, {"ref": "refs/tags/v9.9.9.9"}, {"ref": "refs/heads/v9.9.9"}, {"ref": "v9.9.9"},
            {"ref": "refs/tags/v1.2.3"},
        ]
        for channel in ("stable", "rc"):
            with self.subTest(channel=channel):
                shutil.rmtree(self.cache, ignore_errors=True)
                listing = io.BytesIO(json.dumps(others).encode())
                code, out, _ = self.download(listing, io.BytesIO(self.archive()), args=("--channel", channel))
                self.assertEqual(code, 0)
                self.assertIn("-> v1.2.3 ", out)


class Cache(ProgramCase):
    def fetch_all(self, *tags):
        for tag in tags:
            self.assertEqual(self.download(io.BytesIO(self.archive()), args=(tag,))[0], 0)

    def cached(self):
        return sorted(path.name for path in (self.cache / "omaupdateimpact").iterdir())

    def test_a_third_release_prunes_the_oldest(self):
        self.fetch_all("v1.0.0", "v1.1.0", "v1.2.0")
        self.assertEqual(self.cached(), ["v1.1.0", "v1.2.0"])

    def test_oldest_goes_by_version_not_by_order_of_download(self):
        self.fetch_all("v1.2.0", "v1.0.0", "v1.1.0")
        self.assertEqual(self.cached(), ["v1.1.0", "v1.2.0"])

    def test_a_final_release_outranks_its_candidates(self):
        self.fetch_all("v1.2.0-rc9", "v1.2.0", "v1.2.0-rc10")
        self.assertEqual(self.cached(), ["v1.2.0", "v1.2.0-rc10"])

    def test_an_older_release_being_checked_is_kept(self):
        self.fetch_all("v1.1.0", "v1.2.0", "v1.0.0")
        self.assertEqual(self.cached(), ["v1.0.0", "v1.2.0"])

    def test_a_failed_download_prunes_nothing(self):
        self.fetch_all("v1.0.0", "v1.1.0")
        self.download(io.BytesIO(b"broken"), args=("v1.2.0",))
        self.assertEqual(self.cached(), ["v1.0.0", "v1.1.0"])

    def test_a_cached_release_prunes_nothing(self):
        self.fetch_all("v1.0.0", "v1.1.0")
        shutil.copytree(self.base / "target", self.cache / "omaupdateimpact/v1.2.0")
        (self.cache / "omaupdateimpact/v1.2.0" / impact.NOTES).touch()
        with mock.patch.object(impact.urllib.request, "urlopen") as urlopen, \
                mock.patch.object(impact, "installed_packages", return_value=set()):
            self.assertEqual(self.run_main("v1.2.0")[0], 0)
        urlopen.assert_not_called()
        self.assertEqual(self.cached(), ["v1.0.0", "v1.1.0", "v1.2.0"])

    def test_only_releases_are_pruned(self):
        self.fetch_all("v1.0.0", "v1.1.0")
        (self.cache / "omaupdateimpact/notes").mkdir()
        self.fetch_all("v1.2.0")
        self.assertEqual(self.cached(), ["notes", "v1.1.0", "v1.2.0"])

    def test_a_link_in_the_cache_is_removed_but_not_followed(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "file").touch()
        cache = self.cache / "omaupdateimpact"
        cache.mkdir(parents=True)
        (cache / "v0.9.0").symlink_to(outside)
        self.fetch_all("v1.0.0", "v1.1.0")
        self.assertEqual(self.cached(), ["v1.0.0", "v1.1.0"])
        self.assertTrue((outside / "file").exists())

    def test_nothing_is_left_in_scratch(self):
        self.fetch_all("v1.0.0", "v1.1.0", "v1.2.0")
        self.assertFalse([name for name in self.cached() if not impact.TAG.fullmatch(name)])

    def test_an_empty_xdg_cache_home_uses_the_home_cache(self):
        with mock.patch.dict(os.environ, XDG_CACHE_HOME=""):
            self.assertEqual(self.download(io.BytesIO(self.archive()))[0], 0)
        self.assertTrue((self.home / ".cache/omaupdateimpact/v1.2.3/bin").is_dir())
        self.assertFalse(Path("omaupdateimpact").exists())

    def test_an_unset_xdg_cache_home_uses_the_home_cache(self):
        del os.environ["XDG_CACHE_HOME"]
        self.assertEqual(self.download(io.BytesIO(self.archive()))[0], 0)
        self.assertTrue((self.home / ".cache/omaupdateimpact/v1.2.3/bin").is_dir())



class Noticed(io.StringIO):
    """stderr that sets an event when a run says it is waiting."""

    def __init__(self, event):
        super().__init__()
        self.event = event

    def write(self, text):
        if "Waiting" in text:
            self.event.set()
        return super().write(text)


class Held(io.BytesIO):
    """An archive whose download doesn't start until the event is set."""

    def __init__(self, data, event):
        super().__init__(data)
        self.event = event

    def read(self, *args):
        self.event.wait(10)
        return super().read(*args)


class SharedCache(ProgramCase):
    """Two runs at once, as threads. A lock on a folder holds against another thread as against another process."""

    def setUp(self):
        super().setUp()
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")
        self.data = self.archive()
        self.archives = []
        self.downloading, self.second, self.go = threading.Event(), threading.Event(), threading.Event()
        # With hold set, the first run to ask for the packages stops there until reading is done.
        self.hold, self.reading, self.done_reading = False, threading.Event(), threading.Event()
        self.stderr = Noticed(self.second)
        self.enterContext(mock.patch.object(impact.urllib.request, "urlopen", self.answer))
        self.enterContext(mock.patch.object(impact, "installed_packages", self.packages))
        # A signal handler can only be set from the main thread, so these runs have no reading budget
        # and no deadlines.
        self.enterContext(mock.patch.object(impact, "reading_budget", lambda seconds: contextlib.nullcontext()))
        self.enterContext(mock.patch.object(impact, "deadline", lambda seconds: contextlib.nullcontext()))
        self.enterContext(contextlib.redirect_stderr(self.stderr))
        self.pool = self.enterContext(ThreadPoolExecutor(2))
        # Before the pool shuts down, so a failed test doesn't leave a run waiting.
        self.addCleanup(self.go.set)
        self.addCleanup(self.done_reading.set)

    def answer(self, request, timeout):
        if "/releases/tags/" in request.full_url:
            return io.BytesIO(b'{"body": null}')
        self.archives.append(request.full_url)
        if len(self.archives) > 1:
            self.second.set()
        self.downloading.set()
        return Held(self.data, self.go)

    def packages(self):
        if self.hold and not self.reading.is_set():
            self.reading.set()
            self.assertTrue(self.done_reading.wait(10))
        return {"a"}

    def start(self, tag):
        options = argparse.Namespace(
            tag=tag, channel=None, target=None, root=self.base / "current", home=self.home,
            ack=None, unack=None, debug=False, all=False, json=False, after=False,
        )
        return self.pool.submit(impact.run, options)

    def cache_release(self, tag):
        shutil.copytree(self.base / "target", self.cache / "omaupdateimpact" / tag)
        (self.cache / "omaupdateimpact" / tag / impact.NOTES).touch()

    def cached(self):
        return sorted(path.name for path in (self.cache / "omaupdateimpact").iterdir())

    def test_two_runs_at_once_download_once_and_agree(self):
        first = self.start("v1.2.3")
        self.assertTrue(self.downloading.wait(10))
        second = self.start("v1.2.3")
        # The second run either waits for the cache or, without the lock, downloads too.
        self.assertTrue(self.second.wait(10))
        self.go.set()
        first, second = first.result(10), second.result(10)
        self.assertEqual(first["result"], "attention")
        self.assertEqual(second, first)
        self.assertEqual(len(self.archives), 1)
        self.assertEqual(self.stderr.getvalue(), "Another omaupdateimpact run is using the cache. Waiting for it to finish.\n")
        self.assertEqual(self.cached(), ["v1.2.3"])

    def test_a_release_being_read_isnt_pruned_under_it(self):
        self.go.set()
        self.cache_release("v1.0.0")
        self.cache_release("v1.1.0")
        self.hold = True
        # The packages are asked for after the bindings are read and before the migrations are.
        older = self.start("v1.0.0")
        self.assertTrue(self.reading.wait(10))
        self.assertEqual(self.start("v1.2.0").result(10)["result"], "attention")
        self.assertEqual(self.cached(), ["v1.0.0", "v1.1.0", "v1.2.0"])
        self.done_reading.set()
        self.assertEqual(older.result(10)["result"], "attention")
        # Once no run reads it, the next download prunes it.
        self.assertEqual(self.start("v1.3.0").result(10)["result"], "attention")
        self.assertEqual(self.cached(), ["v1.2.0", "v1.3.0"])

    def test_a_run_gives_up_on_a_cache_held_too_long(self):
        cache = self.cache / "omaupdateimpact"
        cache.mkdir(parents=True)
        with mock.patch.object(impact, "CACHE_WAIT", 0.3), impact.locked(cache, impact.fcntl.LOCK_EX):
            document = self.start("v1.2.3").result(10)
        self.assertEqual(document["result"], "failed")
        self.assertIn("another omaupdateimpact run held the cache", document["reason"])
        self.assertEqual(self.archives, [])

def spin(seconds):
    """Use this much of the process's CPU time."""
    start = time.process_time()
    while time.process_time() - start < seconds:
        sum(range(1000))


def burn(*_):
    """Use CPU time until the reading budget stops it."""
    while True:
        sum(range(1000))


TOO_SLOW = "Reading the release took too long: it passed 0.3 seconds of CPU time, so nothing was compared."


class ReadingBudget(ProgramCase):
    """Reading a release has one budget of CPU time, and a run past it is never clear. See 045."""

    def setUp(self):
        super().setUp()
        self.budget = impact.READ_BUDGET
        self.enterContext(mock.patch.object(impact, "READ_BUDGET", 0.3))

        # Fails the test, instead of hanging it, if the budget never stops the run.
        def stop(*_):
            raise Deadline("the reading budget didn't stop the run")
        previous = signal.signal(signal.SIGALRM, stop)
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        signal.alarm(60)
        self.addCleanup(signal.alarm, 0)
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")

    def slow(self, *args, reader="compare_edits"):
        with mock.patch.object(impact, reader, burn):
            return self.check(*args, packages={"a"})

    def reviews(self):
        path = self.home / ".config/omaupdateimpact/reviewed"
        return path.read_bytes() if path.exists() else None

    def plugin(self, script):
        """A plugin to lint, and a qmllint that runs script."""
        plugin = self.home / ".config/omarchy/plugins/demo"
        plugin.mkdir(parents=True)
        (plugin / "Demo.qml").write_text("import QtQuick\nItem {}\n")
        qmllint = self.base / "qmllint"
        qmllint.write_text(f"#!/bin/sh\n{QT6_VERSION}\n{script}\n")
        qmllint.chmod(0o755)
        return mock.patch.object(impact.shutil, "which", return_value=str(qmllint))

    def test_a_run_past_the_budget_exits_2_and_says_why_on_one_line(self):
        self.assertEqual(self.slow(), (2, "", TOO_SLOW + "\n"))

    def test_its_document_is_failed_with_the_reason_and_not_unreachable(self):
        code, out, _ = self.slow("--json")
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out), impact.failure(TOO_SLOW))
        self.assertFalse(json.loads(out)["unreachable"])

    def test_it_stops_in_any_reader_of_the_release(self):
        readers = ["parse_lua", "package_changes", "compare_bindings", "compare_commands", "compare_plugins", "give_reasons"]
        for reader in readers:
            with self.subTest(reader):
                self.assertEqual(self.slow("--json", reader=reader)[0], 2)

    def test_the_budget_is_two_minutes(self):
        self.assertEqual(self.budget, 120)
        self.assertEqual(impact.amount(self.budget), "2 minutes")
        self.assertEqual(impact.amount(1), "1 second")

    def test_a_run_inside_the_budget_is_as_before_and_leaves_no_timer(self):
        code, out, _ = self.check(packages={"a"})
        self.assertEqual(code, 1)
        self.assertIn("Needs attention", out)
        self.assertEqual(signal.getitimer(signal.ITIMER_PROF), (0.0, 0.0))
        self.assertEqual(signal.getsignal(signal.SIGPROF), signal.SIG_DFL)

    def test_time_before_both_trees_are_ready_doesnt_count(self):
        # The download and the wait for the cache lock come before.
        fetch = impact.fetch_release

        def slow_fetch(*args):
            spin(1)
            return fetch(*args)

        with mock.patch.object(impact, "fetch_release", slow_fetch):
            code, _, err = self.download(io.BytesIO(self.archive()), packages={"a"})
        self.assertEqual(code, 1, err)

    def test_waiting_for_qmllint_doesnt_count(self):
        # Two lints of a second each, past a budget of 0.3 seconds.
        with self.plugin("sleep 1"):
            code, out, _ = self.check("--all", packages={"a"})
        self.assertEqual(code, 1)
        self.assertIn("1 plugin linted", " ".join(out.split()))

    def test_a_qmllint_still_running_is_stopped_with_it(self):
        # Waiting costs nothing, but reading what qmllint prints does, so the budget can
        # run out while it runs. It is killed, and nothing is left behind.
        pids = self.base / "pids"
        with self.plugin(f"echo $$ >> '{pids}'\nwhile :; do echo {'x' * 200}; done"):
            started = time.monotonic()
            code, _, err = self.check(packages={"a"})
        self.assertEqual((code, err), (2, TOO_SLOW + "\n"))
        self.assertLess(time.monotonic() - started, impact.LINT_TIMEOUT / 2)
        for pid in map(int, pids.read_text().split()):
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_ack_past_the_budget_writes_nothing(self):
        found = json.loads(self.check("--json", packages={"a"})[1])["findings"]
        self.assertEqual(self.slow("--ack", found[0]["id"])[0], 2)
        self.assertIsNone(self.reviews())
        self.assertFalse((self.home / ".config/omaupdateimpact").exists())

    def test_unack_past_the_budget_writes_nothing(self):
        found = json.loads(self.check("--json", packages={"a"})[1])["findings"]
        self.assertEqual(self.check("--ack", found[0]["id"], packages={"a"})[0], 0)
        before = self.reviews()
        self.assertIn(found[0]["id"].encode(), before)
        self.assertEqual(self.slow("--unack", found[0]["id"])[0], 2)
        self.assertEqual(self.reviews(), before)


def too_slow_run():
    """The --json document and exit code of a run past the reading budget, for the plugin's tests."""
    case = ReadingBudget()
    case.setUp()
    try:
        code, out, _ = case.slow("--json")
        return out, code
    finally:
        case.doCleanups()


class Endless(io.RawIOBase):
    """A download that goes on, up to a cap so a test without the limit still ends. It counts what is read."""

    def __init__(self, cap):
        self.cap, self.given = cap, 0

    def readable(self):
        return True

    def readinto(self, buffer):
        count = min(len(buffer), self.cap - self.given)
        buffer[:count] = bytes(count)
        self.given += count
        return count


def pax_record(key, value):
    """One PAX record, whose length counts its own digits."""
    body = f" {key}={value}\n"
    length = len(body) + 1
    while len(str(length)) + len(body) != length:
        length += 1
    return f"{length}{body}".encode()


def extended(kind, records, name="././@PaxHeader"):
    """An extended header block of this kind, holding records."""
    info = tarfile.TarInfo(name)
    info.type, info.size = kind, len(records)
    return info.tobuf(tarfile.USTAR_FORMAT) + records + bytes(-len(records) % tarfile.BLOCKSIZE)


def empty_folder(name):
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    return info.tobuf(tarfile.USTAR_FORMAT)


class DownloadLimits(ProgramCase):
    """A release's download and unpacking are bounded, each limit checked as the archive is read. See 046."""

    def setUp(self):
        super().setUp()
        self.real = impact.LARGEST_ARCHIVE, impact.LARGEST_UNPACKED, impact.MOST_MEMBERS
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")

    def limits(self, archive=None, unpacked=None, members=None, headers=None, member_headers=None, records=None):
        """Change the limits for the rest of the test."""
        lowered = (
            ("LARGEST_ARCHIVE", archive), ("LARGEST_UNPACKED", unpacked), ("MOST_MEMBERS", members),
            ("LARGEST_HEADERS", headers), ("LARGEST_MEMBER_HEADERS", member_headers), ("MOST_RECORDS", records),
        )
        for name, value in lowered:
            if value is not None:
                self.enterContext(mock.patch.object(impact, name, value))

    def crafted(self, *extra, trailing=b""):
        """The release, with more members added by extra(tar), and trailing bytes after the tar's end."""
        tarred = io.BytesIO()
        with tarfile.open(fileobj=tarred, mode="w", format=tarfile.PAX_FORMAT) as tar:
            tar.add(self.base / "target", arcname="omarchy-1.2.3")
            for add in extra:
                add(tar)
        return gzip.compress(tarred.getvalue() + trailing)

    def stream(self, data):
        return len(gzip.decompress(data))

    def count(self, data):
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            return len(tar.getmembers())

    def get(self, data, *args):
        return self.download(io.BytesIO(data), args=("v1.2.3", *args), packages={"a"})

    def assert_too_large(self, result, passed):
        code, out, err = result
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, f"The release is too large to read: {passed}, so nothing was unpacked.\n")
        # No folder for the tag, and no scratch.
        self.assertEqual(list(self.cache.glob("*/*")), [])

    def assert_fine(self, result):
        self.assertEqual(result[0], 1, result[2])
        self.assertIn("Needs attention", result[1])
        self.assertTrue((self.cache / "omaupdateimpact/v1.2.3/bin").is_dir())

    def test_the_limits(self):
        self.assertEqual(self.real, (1 << 30, 2 << 30, 100_000))
        self.assertEqual([impact.size(limit) for limit in self.real[:2]], ["1 GiB", "2 GiB"])
        self.assertEqual([impact.size(n) for n in (1, 1536, 3 << 20, 4 << 30)], ["1 byte", "1,536 bytes", "3 MiB", "4 GiB"])

    def test_an_archive_at_the_limit_is_read(self):
        data = self.archive()
        self.limits(archive=len(data))
        self.assert_fine(self.get(data))

    def test_an_archive_past_the_limit_isnt(self):
        data = self.archive()
        self.limits(archive=len(data) - 1)
        self.assert_too_large(self.get(data), f"its archive passed {len(data) - 1:,} bytes")

    def test_a_download_stops_once_it_passes_the_limit(self):
        for terminal in (False, True):
            with self.subTest(terminal=terminal):
                self.terminal = terminal
                self.limits(archive=1 << 20)
                response = Endless(64 << 20)
                code, out, err = self.download(io.BufferedReader(response, 1 << 16))
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.endswith("The release is too large to read: its archive passed 1 MiB, so nothing was unpacked.\n"))
                # It stops within one read of the limit.
                self.assertLessEqual(response.given, (2 << 20) + (1 << 16))
                self.assertEqual(list(self.cache.glob("*/*")), [])

    def test_a_stream_at_the_limit_is_read(self):
        data = self.crafted(trailing=bytes(1 << 20))
        self.limits(unpacked=self.stream(data))
        self.assert_fine(self.get(data))

    def test_a_gzip_bomb_isnt(self):
        # A small archive whose stream passes the limit, after the tar's own end, so no header states it.
        data = self.crafted(trailing=bytes(8 << 20))
        self.assertLess(len(data), 64 << 10)
        self.limits(unpacked=4 << 20)
        self.assert_too_large(self.get(data), "its archive unpacks to more than 4 MiB")

    def sparse(self, stated):
        """A sparse member that holds 4 bytes and states more."""

        def add(tar):
            info = tarfile.TarInfo("omarchy-1.2.3/sparse")
            info.size = 4
            info.pax_headers = {"GNU.sparse.map": "0,4", "GNU.sparse.size": str(stated)}
            tar.addfile(info, io.BytesIO(b"data"))
        return add

    def test_a_sparse_member_that_states_more_than_the_limit_isnt_read(self):
        data = self.crafted(self.sparse(64 << 20))
        self.assertLess(self.stream(data), 1 << 20)
        self.limits(unpacked=4 << 20)
        self.assert_too_large(self.get(data), "its files state more than 4 MiB")

    def test_the_stated_sizes_at_the_limit_are_read(self):
        data = self.crafted(self.sparse(4 << 20))
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            stated = sum(member.size for member in tar)
        self.limits(unpacked=stated)
        self.assert_fine(self.get(data))
        self.assertEqual((self.cache / "omaupdateimpact/v1.2.3/sparse").stat().st_size, 4 << 20)

    def test_a_sparse_map_past_its_stated_size_counts_too(self):
        def add(tar):
            info = tarfile.TarInfo("omarchy-1.2.3/sparse")
            info.size = 4
            info.pax_headers = {"GNU.sparse.map": f"{64 << 20},4", "GNU.sparse.size": "8"}
            tar.addfile(info, io.BytesIO(b"data"))
        self.limits(unpacked=4 << 20)
        self.assert_too_large(self.get(self.crafted(add)), "its files state more than 4 MiB")

    def test_a_hard_link_counts_as_its_target(self):
        # A link can be written as a copy, as when the file system has no more links to give.
        def add(tar):
            info = tarfile.TarInfo("omarchy-1.2.3/file")
            info.size = 1 << 20
            tar.addfile(info, io.BytesIO(bytes(info.size)))
            for number in range(8):
                link = tarfile.TarInfo(f"omarchy-1.2.3/link{number}")
                link.type, link.linkname = tarfile.LNKTYPE, "omarchy-1.2.3/file"
                tar.addfile(link)
        data = self.crafted(add)
        self.assertLess(self.stream(data), 2 << 20)
        self.limits(unpacked=4 << 20)
        self.assert_too_large(self.get(data), "its files state more than 4 MiB")

    def test_a_hard_link_to_no_member_counts_as_the_largest_file(self):
        def add(tar):
            info = tarfile.TarInfo("omarchy-1.2.3/file")
            info.size = 1 << 20
            tar.addfile(info, io.BytesIO(bytes(info.size)))
            for number in range(8):
                link = tarfile.TarInfo(f"omarchy-1.2.3/link{number}")
                link.type, link.linkname = tarfile.LNKTYPE, "omarchy-1.2.3/elsewhere"
                tar.addfile(link)
        self.limits(unpacked=4 << 20)
        self.assert_too_large(self.get(self.crafted(add)), "its files state more than 4 MiB")

    def test_a_size_below_zero_is_a_broken_archive(self):
        def add(tar):
            info = tarfile.TarInfo("omarchy-1.2.3/less")
            info.type, info.pax_headers = tarfile.DIRTYPE, {"size": str(-(64 << 20))}
            tar.addfile(info)
        self.assert_below_zero(self.get(self.crafted(add)))

    def assert_below_zero(self, result):
        self.assert_download_failed(result)
        self.assertEqual(result[2], "Couldn't download the release: a member of the archive states a size below zero\n")

    def backwards(self, first=False):
        """A release with a member x whose size, below zero, points back at an earlier header.

        A tarfile from before Python 3.11.12 then reads a, b and x again, and again. With
        first, x is the archive's first member, which tarfile.open reads, and points at itself.
        """
        tarred = io.BytesIO()
        with tarfile.open(fileobj=tarred, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            starts = {}

            def add(name, length=0):
                starts[name] = tar.offset
                info = tarfile.TarInfo(f"omarchy-1.2.3/{name}")
                info.size = length
                tar.addfile(info, io.BytesIO(bytes(length)))
            if first:
                add("x")
            tar.add(self.base / "target", arcname="omarchy-1.2.3")
            if not first:
                add("a")
                add("b", 4096)
                add("x")
        data = bytearray(tarred.getvalue())
        at = starts["x"]
        back = (at if first else starts["a"]) - (at + tarfile.BLOCKSIZE)
        data[at + 124:at + 136] = b"\xff" + (back % (1 << 88)).to_bytes(11, "big")
        data[at + 148:at + 156] = b" " * 8
        data[at + 148:at + 156] = b"%06o\0 " % sum(data[at:at + tarfile.BLOCKSIZE])
        # An older tarfile reads x, and would go on round. This stops at x.
        with self.older_block(), tarfile.open(fileobj=io.BytesIO(bytes(data))) as tar:
            x = next(member for member in tar if member.name == "omarchy-1.2.3/x")
            self.assertEqual(x.size, back)
        return gzip.compress(bytes(data))

    def older_block(self):
        """tarfile's _block from before gh-130577, which took a size below zero."""

        def block(info, count):
            blocks, remainder = divmod(count, tarfile.BLOCKSIZE)
            return (blocks + bool(remainder)) * tarfile.BLOCKSIZE
        return mock.patch.object(impact.tarfile.TarInfo, "_block", block)

    def deadline(self, seconds):
        """Fails the test, instead of hanging it, if the run never ends."""

        def stop(*_):
            raise Deadline("the run went round and round")
        previous = signal.signal(signal.SIGALRM, stop)
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        signal.alarm(seconds)
        self.addCleanup(signal.alarm, 0)

    def test_a_size_back_to_an_earlier_header_stops_at_once(self):
        self.deadline(30)
        self.limits(headers=256 << 10)
        data = self.backwards()
        with self.older_block():
            self.assert_below_zero(self.get(data))
            code, out, _ = self.get(data, "--json")
        self.assertEqual(code, 2)
        self.assertFalse(json.loads(out)["unreachable"])

    def test_a_first_member_below_zero_stops_too(self):
        # tarfile.open reads the first member, before check_members.
        self.deadline(30)
        self.limits(headers=256 << 10)
        with self.older_block():
            self.assert_below_zero(self.get(self.backwards(first=True)))

    def test_members_at_the_limit_are_read(self):
        data = self.archive()
        self.limits(members=self.count(data))
        self.assert_fine(self.get(data))

    def test_one_member_past_the_limit_isnt(self):
        data = self.archive()
        self.limits(members=self.count(data) - 1)
        many = f"{self.count(data) - 1:,} files, folders and links"
        self.assert_too_large(self.get(data), f"its archive holds more than {many}")

    def test_links_and_folders_count_as_members(self):
        def add(tar):
            for number in range(20):
                folder = tarfile.TarInfo(f"omarchy-1.2.3/folder{number}")
                folder.type = tarfile.DIRTYPE
                tar.addfile(folder)
                link = tarfile.TarInfo(f"omarchy-1.2.3/link{number}")
                link.type, link.linkname = tarfile.SYMTYPE, "bin"
                tar.addfile(link)
        self.limits(members=self.count(self.archive()) + 39)
        self.assert_too_large(self.get(self.crafted(add)), f"its archive holds more than {impact.MOST_MEMBERS:,} files, folders and links")

    def test_its_document_is_failed_with_the_reason_and_not_unreachable(self):
        data = self.archive()
        self.limits(members=1)
        code, out, err = self.get(data, "--json")
        self.assertEqual(code, 2)
        reason = "The release is too large to read: its archive holds more than 1 files, folders and links, so nothing was unpacked."
        self.assertEqual(json.loads(out), impact.failure(reason))
        self.assertFalse(json.loads(out)["unreachable"])
        self.assertEqual(err, reason + "\n")

    def test_a_release_too_large_prunes_nothing(self):
        for tag in ("v1.0.0", "v1.1.0"):
            self.assertEqual(self.download(io.BytesIO(self.archive()), args=(tag,))[0], 0)
        self.limits(members=1)
        self.assertEqual(self.get(self.archive())[0], 2)
        self.assertEqual(sorted(path.name for path in (self.cache / "omaupdateimpact").iterdir()), ["v1.0.0", "v1.1.0"])

    def headers(self, data):
        """How many bytes of headers tarfile reads in data, as the run counts them."""
        with mock.patch.object(impact, "LARGEST_HEADERS", 1 << 30), gzip.open(io.BytesIO(data)) as stream:
            counted = impact.Counted(stream)
            with tarfile.open(fileobj=counted, mode="r:") as tar:
                impact.check_members(tar, counted)
            return impact.LARGEST_HEADERS - counted.left

    def long_pax(self, length):
        def add(tar):
            info = tarfile.TarInfo("omarchy-1.2.3/commented")
            info.pax_headers = {"comment": "x" * length}
            tar.addfile(info, io.BytesIO())
        return add

    def long_gnu_name(self, length):
        """A GNU tar of the release, and a member whose name is length long."""
        tarred = io.BytesIO()
        with tarfile.open(fileobj=tarred, mode="w", format=tarfile.GNU_FORMAT) as tar:
            tar.add(self.base / "target", arcname="omarchy-1.2.3")
            tar.addfile(tarfile.TarInfo("omarchy-1.2.3/" + "x" * length), io.BytesIO())
        return gzip.compress(tarred.getvalue())

    def assert_bounded(self, data, passed="its archive's headers passed 256 KiB", **limits):
        """Past a limit, memory stays far under what the headers would take.

        A newer tarfile reads a long header in chunks, and an older one, from 3.11.4, in one read.
        """
        self.limits(**(limits or {"headers": 256 << 10}))
        whole = mock.patch.object(impact.tarfile, "_safe_read", lambda stream, count: stream.read(count), create=True)
        for older in (False, True):
            with self.subTest(older=older), whole if older else contextlib.nullcontext():
                shutil.rmtree(self.cache, ignore_errors=True)
                tracemalloc.start()
                try:
                    result = self.get(data)
                    peak = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                self.assert_too_large(result, passed)
                self.assertLess(peak, 8 << 20)

    def test_the_header_limit(self):
        self.assertEqual(impact.LARGEST_HEADERS, 16 << 20)
        self.assertEqual(impact.size(impact.LARGEST_HEADERS), "16 MiB")

    def test_one_long_pax_record_is_never_read(self):
        data = self.crafted(self.long_pax(32 << 20))
        self.assertLess(len(data), 1 << 20)
        self.assert_bounded(data)

    def test_one_long_gnu_name_is_never_read(self):
        data = self.long_gnu_name(32 << 20)
        self.assertLess(len(data), 1 << 20)
        self.assert_bounded(data)

    def test_many_headers_that_each_fit_add_up(self):
        data = self.crafted(*(self.long_pax(16 << 10) for _ in range(40)))
        self.limits(headers=256 << 10)
        self.assert_too_large(self.get(data), "its archive's headers passed 256 KiB")

    def test_headers_at_the_limit_are_read(self):
        data = self.crafted(self.long_pax(64 << 10))
        self.limits(headers=self.headers(data))
        self.assert_fine(self.get(data))

    def test_headers_one_byte_past_the_limit_arent(self):
        data = self.crafted(self.long_pax(64 << 10))
        limit = self.headers(data) - 1
        self.limits(headers=limit)
        self.assert_too_large(self.get(data), f"its archive's headers passed {limit:,} bytes")

    def raw(self, data):
        """Blocks written into the tar as they are. tarfile writes many PAX records slowly."""

        def add(tar):
            tar.fileobj.write(data)
            tar.offset += len(data)
        return add

    def keys(self, count, prefix="k"):
        """count PAX records of distinct keys."""
        return b"".join(pax_record(f"{prefix}{number}", "") for number in range(count))

    def window(self, data):
        """The most one member's headers take in data, as the run counts them."""
        with mock.patch.object(impact, "LARGEST_MEMBER_HEADERS", 1 << 30), gzip.open(io.BytesIO(data)) as stream:
            counted = impact.Counted(stream)
            with tarfile.open(fileobj=counted, mode="r:") as tar:
                most = impact.LARGEST_MEMBER_HEADERS - counted.window
                while True:
                    counted.window = impact.LARGEST_MEMBER_HEADERS
                    member = tar.next()
                    most = max(most, impact.LARGEST_MEMBER_HEADERS - counted.window)
                    if member is None:
                        return most

    def records(self, data):
        """The PAX records and sparse entries tarfile keeps for data."""
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            return sum(len(member.pax_headers) + len(member.sparse or ()) for member in tar) + len(tar.pax_headers)

    def global_keys(self, keys, folders):
        """A global PAX header of keys distinct keys, then folders folders."""
        def add(tar):
            for number in range(folders):
                folder = tarfile.TarInfo(f"omarchy-1.2.3/folder{number}")
                folder.type = tarfile.DIRTYPE
                tar.addfile(folder)
        return [self.raw(extended(tarfile.XGLTYPE, self.keys(keys), "pax_global_header")), add]

    def sparse_map(self, pairs):
        def add(tar):
            info = tarfile.TarInfo("omarchy-1.2.3/sparse")
            info.size = 4
            info.pax_headers = {"GNU.sparse.map": ",".join(["0,0"] * pairs) + ",0,4", "GNU.sparse.size": "4"}
            tar.addfile(info, io.BytesIO(b"data"))
        return add

    def test_the_limits_on_what_headers_hold(self):
        self.assertEqual((impact.LARGEST_MEMBER_HEADERS, impact.MOST_RECORDS), (1 << 20, 100_000))
        self.assertEqual(impact.size(impact.LARGEST_MEMBER_HEADERS), "1 MiB")

    def test_one_members_headers_past_the_window_arent_read(self):
        data = self.crafted(self.long_pax(128 << 10))
        self.limits(member_headers=64 << 10)
        self.assert_too_large(self.get(data), "one of its archive's headers passed 64 KiB")

    def test_one_members_headers_at_the_window_are_read(self):
        data = self.crafted(self.long_pax(128 << 10))
        self.assertGreater(self.window(data), 128 << 10)
        self.limits(member_headers=self.window(data))
        self.assert_fine(self.get(data))

    def test_one_byte_past_the_window_isnt(self):
        data = self.crafted(self.long_pax(128 << 10))
        limit = self.window(data) - 1
        self.limits(member_headers=limit)
        self.assert_too_large(self.get(data), f"one of its archive's headers passed {limit:,} bytes")

    def test_the_window_opens_again_for_each_member(self):
        # Ten members of 40 KiB each, under a window of 64 KiB.
        data = self.crafted(*(self.long_pax(40 << 10) for _ in range(10)))
        self.limits(member_headers=64 << 10)
        self.assert_fine(self.get(data))

    def test_a_global_header_counts_in_every_member_after_it(self):
        data = self.crafted(*self.global_keys(50, 30))
        self.assertLess(self.window(data), 64 << 10)
        self.limits(records=1000)
        self.assert_too_large(self.get(data), "its archive's headers hold more than 1,000 records")

    def test_records_in_one_header_count(self):
        data = self.crafted(self.raw(extended(tarfile.XHDTYPE, self.keys(1001)) + empty_folder("omarchy-1.2.3/keyed")))
        self.limits(records=1000)
        self.assert_too_large(self.get(data), "its archive's headers hold more than 1,000 records")

    def test_entries_in_a_sparse_map_count(self):
        data = self.crafted(self.sparse_map(1000))
        self.limits(records=1000)
        self.assert_too_large(self.get(data), "its archive's headers hold more than 1,000 records")

    def test_records_at_the_limit_are_read(self):
        data = self.crafted(*self.global_keys(20, 10), self.sparse_map(100))
        self.limits(records=self.records(data))
        self.assert_fine(self.get(data))

    def test_one_record_past_the_limit_isnt(self):
        data = self.crafted(*self.global_keys(20, 10), self.sparse_map(100))
        limit = self.records(data) - 1
        self.limits(records=limit)
        self.assert_too_large(self.get(data), f"its archive's headers hold more than {limit:,} records")

    def test_a_global_header_over_many_members_stays_small(self):
        # Unbounded, 1,000 keys copied into 1,000 members take tens of MiB.
        data = self.crafted(*self.global_keys(1000, 1000))
        self.assert_bounded(data, "its archive's headers hold more than 2,000 records", records=2000)

    def test_one_header_of_many_keys_stays_small(self):
        data = self.crafted(self.raw(extended(tarfile.XHDTYPE, self.keys(150_000)) + empty_folder("omarchy-1.2.3/keyed")))
        self.assertGreater(self.window(data), 1 << 20)
        self.assert_bounded(data, "one of its archive's headers passed 64 KiB", member_headers=64 << 10)

    def test_a_sparse_map_of_many_entries_stays_small(self):
        data = self.crafted(self.sparse_map(300_000))
        self.assertGreater(self.window(data), 1 << 20)
        self.assert_bounded(data, "one of its archive's headers passed 64 KiB", member_headers=64 << 10)

    def test_member_data_doesnt_count_as_headers(self):
        def add(tar):
            info = tarfile.TarInfo("omarchy-1.2.3/large")
            info.size = 4 << 20
            tar.addfile(info, io.BytesIO(bytes(info.size)))
        data = self.crafted(add)
        self.assertLess(self.headers(data), 64 << 10)
        self.limits(headers=64 << 10)
        self.assert_fine(self.get(data))
        self.assertEqual((self.cache / "omaupdateimpact/v1.2.3/large").stat().st_size, 4 << 20)

    def reviews(self):
        path = self.home / ".config/omaupdateimpact/reviewed"
        return path.read_bytes() if path.exists() else None

    def finding(self):
        """The id of the release's finding. The release is then taken out of the cache, so the next run downloads it."""
        code, out, _ = self.get(self.archive(), "--json")
        self.assertEqual(code, 1)
        shutil.rmtree(self.cache / "omaupdateimpact/v1.2.3")
        return json.loads(out)["findings"][0]["id"]

    def test_ack_past_a_limit_writes_nothing(self):
        found = self.finding()
        self.limits(members=1)
        self.assertEqual(self.get(self.archive(), "--ack", found)[0], 2)
        self.assertIsNone(self.reviews())
        self.assertFalse((self.home / ".config/omaupdateimpact").exists())

    def test_unack_past_a_limit_writes_nothing(self):
        found = self.finding()
        self.assertEqual(self.get(self.archive(), "--ack", found)[0], 0)
        shutil.rmtree(self.cache / "omaupdateimpact/v1.2.3")
        before = self.reviews()
        self.assertIn(found.encode(), before)
        self.limits(members=1)
        self.assertEqual(self.get(self.archive(), "--unack", found)[0], 2)
        self.assertEqual(self.reviews(), before)


class Slow(BaseHTTPRequestHandler):
    """Answers from server.routes: (body, pause, first). It sends first bytes, then the rest one byte per pause.

    A pause of None sends the rest at once. A pause longer than the test stops there, so the
    client's read is blocked, until the test ends.
    """

    def do_GET(self):
        body, pause, first = self.server.routes.get(self.path, (b"", None, 0))
        self.send_response(200 if self.path in self.server.routes else 404)
        self.end_headers()
        try:
            self.wfile.write(body[:first])
            self.wfile.flush()
            for at in range(first, len(body)):
                if pause is not None and self.server.over.wait(pause):
                    return
                self.wfile.write(body[at:at + 1] if pause is not None else body[at:])
                self.wfile.flush()
                if pause is None:
                    return
        except OSError:
            # The run stopped reading.
            pass

    def log_message(self, *args):
        pass


class Deadlines(ProgramCase):
    """Every request to GitHub has a deadline, on a real socket here, so a blocked read is real. See 047."""

    ARCHIVE = "/omacom/omarchy/archive/refs/tags/v1.2.3.tar.gz"
    TAGS = "/api/repos/omacom/omarchy/git/matching-refs/tags/v"
    NOTES = "/api/repos/omacom/omarchy/releases/tags/v1.2.3"

    def setUp(self):
        super().setUp()
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")
        server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        server.routes, server.over = {}, threading.Event()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        # First, so no handler is still waiting when the server shuts down.
        self.addCleanup(server.over.set)
        self.routes = server.routes
        self.serve(self.NOTES, b'{"body": null}')
        here = f"http://127.0.0.1:{server.server_port}"
        urlopen = impact.urllib.request.urlopen

        def local(request, timeout):
            request.full_url = (
                request.full_url.replace("https://api.github.com", f"{here}/api").replace("https://github.com", here)
            )
            return urlopen(request, timeout=timeout)

        self.enterContext(mock.patch.object(impact.urllib.request, "urlopen", local))
        self.enterContext(mock.patch.dict(os.environ, no_proxy="*"))
        self.enterContext(mock.patch.object(impact, "installed_packages", return_value={"a"}))
        self.enterContext(mock.patch.object(impact, "ARCHIVE_DEADLINE", 1))
        self.enterContext(mock.patch.object(impact, "ANSWER_DEADLINE", 1))
        # Fails the test, instead of hanging it, if a deadline never comes. A deadline sets it again after.
        previous = signal.signal(signal.SIGALRM, self.hung)
        self.addCleanup(signal.signal, signal.SIGALRM, previous)
        signal.setitimer(signal.ITIMER_REAL, 30)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)

    def hung(self, *_):
        raise Deadline("no deadline stopped the run")

    def serve(self, path, body, pause=None, first=0):
        self.routes[path] = (body, pause, first)

    def timed(self, *args):
        began = time.monotonic()
        result = self.run_main(*args)
        return result, time.monotonic() - began

    def assert_too_long(self, result):
        code, out, err = result
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "The release took too long to download: it passed 1 second, so nothing was unpacked.\n")
        # No folder for the tag, and no scratch.
        self.assertEqual(list(self.cache.glob("*/*")), [])

    def finding(self):
        """The id of the release's finding. The release is then taken out of the cache, so the next run downloads it."""
        self.serve(self.ARCHIVE, self.archive())
        code, out, _ = self.run_main("v1.2.3", "--json")
        self.assertEqual(code, 1)
        shutil.rmtree(self.cache / "omaupdateimpact/v1.2.3")
        return json.loads(out)["findings"][0]["id"]

    def reviews(self):
        path = self.home / ".config/omaupdateimpact/reviewed"
        return path.read_bytes() if path.exists() else None

    def test_an_archive_that_trickles_stops_at_the_deadline(self):
        # A byte every 0.05 s never trips the socket's 120 s, and would take minutes.
        self.serve(self.ARCHIVE, self.archive(), pause=0.05)
        result, took = self.timed("v1.2.3")
        self.assert_too_long(result)
        self.assertLess(took, 5)

    def test_an_archive_that_stops_sending_stops_at_the_deadline(self):
        # The read is blocked in the socket, which waits 120 s.
        self.serve(self.ARCHIVE, self.archive(), pause=600, first=100)
        result, took = self.timed("v1.2.3")
        self.assert_too_long(result)
        self.assertLess(took, 5)

    def test_an_archive_within_the_deadline_is_read(self):
        self.enterContext(mock.patch.object(impact, "ARCHIVE_DEADLINE", 10))
        data = self.archive()
        # Four pauses, the archive's last bytes one at a time.
        self.serve(self.ARCHIVE, data, pause=0.1, first=len(data) - 4)
        code, out, err = self.run_main("v1.2.3")
        self.assertEqual((code, err), (1, ""))
        self.assertIn("Needs attention", out)
        self.assertTrue((self.cache / "omaupdateimpact/v1.2.3/bin").is_dir())

    def test_its_document_is_failed_with_the_reason_and_not_unreachable(self):
        self.serve(self.ARCHIVE, self.archive(), pause=600, first=100)
        code, out, err = self.run_main("v1.2.3", "--json")
        self.assertEqual(code, 2)
        reason = "The release took too long to download: it passed 1 second, so nothing was unpacked."
        self.assertEqual(json.loads(out), impact.failure(reason))
        self.assertEqual(err, reason + "\n")

    def test_a_release_past_the_deadline_prunes_nothing(self):
        for tag in ("v1.0.0", "v1.1.0"):
            self.serve(f"/omacom/omarchy/archive/refs/tags/{tag}.tar.gz", self.archive())
            self.assertEqual(self.run_main(tag)[0], 1)
        self.serve(self.ARCHIVE, self.archive(), pause=600, first=100)
        code, _, err = self.run_main("v1.2.3")
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("The release took too long to download"), err)
        self.assertEqual(sorted(path.name for path in (self.cache / "omaupdateimpact").iterdir()), ["v1.0.0", "v1.1.0"])

    def test_ack_past_the_deadline_writes_nothing(self):
        found = self.finding()
        self.serve(self.ARCHIVE, self.archive(), pause=600, first=100)
        self.assert_too_long(self.run_main("v1.2.3", "--ack", found))
        self.assertIsNone(self.reviews())
        self.assertFalse((self.home / ".config/omaupdateimpact").exists())

    def test_unack_past_the_deadline_writes_nothing(self):
        found = self.finding()
        self.serve(self.ARCHIVE, self.archive())
        self.assertEqual(self.run_main("v1.2.3", "--ack", found)[0], 0)
        shutil.rmtree(self.cache / "omaupdateimpact/v1.2.3")
        before = self.reviews()
        self.assertIn(found.encode(), before)
        self.serve(self.ARCHIVE, self.archive(), pause=600, first=100)
        self.assert_too_long(self.run_main("v1.2.3", "--unack", found))
        self.assertEqual(self.reviews(), before)

    def listing(self):
        return tag_refs("v1.2.3")

    def test_an_answer_past_its_deadline_fails_choosing_the_release(self):
        self.serve(self.TAGS, self.listing(), pause=600, first=2)
        (code, out, err), took = self.timed("--channel", "stable")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "Couldn't look up the newest release: GitHub's answer to git/matching-refs/tags/v took more than 1 second\n")
        self.assertLess(took, 5)

    def test_an_answer_that_trickles_stops_at_its_deadline(self):
        self.serve(self.TAGS, self.listing(), pause=0.2)
        (code, _, err), took = self.timed("--channel", "stable")
        self.assertEqual(code, 2)
        self.assertIn("took more than 1 second", err)
        self.assertLess(took, 5)

    def test_an_answer_within_its_deadline_is_read(self):
        self.serve(self.TAGS, self.listing(), pause=0.1, first=len(self.listing()) - 4)
        self.serve(self.ARCHIVE, self.archive())
        code, _, err = self.run_main("--channel", "stable")
        self.assertEqual((code, err), (1, ""))

    def test_notes_past_their_deadline_leave_one_line_and_no_file(self):
        self.serve(self.ARCHIVE, self.archive())
        self.serve(self.NOTES, json.dumps({"body": "notes"}).encode(), pause=600, first=2)
        (code, out, err), took = self.timed("v1.2.3")
        self.assertEqual(code, 1)
        self.assertIn("Needs attention", out)
        self.assertEqual(
            err, "Couldn't fetch the release notes, so no finding says why: GitHub's answer to releases/tags/v1.2.3 took more than 1 second\n",
        )
        self.assertFalse((self.cache / "omaupdateimpact/v1.2.3" / impact.NOTES).exists())
        self.assertLess(took, 5)

    def test_an_answer_at_its_size_is_read(self):
        self.enterContext(mock.patch.object(impact, "LARGEST_ANSWER", len(self.listing())))
        self.serve(self.TAGS, self.listing())
        self.serve(self.ARCHIVE, self.archive())
        self.assertEqual(self.run_main("--channel", "stable")[:1], (1,))

    def test_an_answer_past_its_size_fails_choosing_the_release(self):
        self.enterContext(mock.patch.object(impact, "LARGEST_ANSWER", len(self.listing()) - 1))
        self.serve(self.TAGS, self.listing())
        code, out, err = self.run_main("--channel", "stable", "--json")
        self.assertEqual(code, 2)
        many = impact.size(len(self.listing()) - 1)
        reason = f"Couldn't look up the newest release: GitHub's answer to git/matching-refs/tags/v passed {many}"
        self.assertEqual(json.loads(out), impact.failure(reason))
        self.assertEqual(err, reason + "\n")

    def test_notes_past_their_size_leave_one_line_and_no_file(self):
        notes = json.dumps({"body": "notes"}).encode()
        self.enterContext(mock.patch.object(impact, "LARGEST_ANSWER", len(notes) - 1))
        self.serve(self.ARCHIVE, self.archive())
        self.serve(self.NOTES, notes)
        code, _, err = self.run_main("v1.2.3")
        self.assertEqual(code, 1)
        self.assertIn(f"GitHub's answer to releases/tags/v1.2.3 passed {impact.size(len(notes) - 1)}", err)
        self.assertFalse((self.cache / "omaupdateimpact/v1.2.3" / impact.NOTES).exists())

    def test_an_alarm_set_before_a_deadline_is_set_again_after(self):
        signal.setitimer(signal.ITIMER_REAL, 20)
        with impact.deadline(5):
            self.assertLessEqual(signal.getitimer(signal.ITIMER_REAL)[0], 5)
        self.assertGreater(signal.getitimer(signal.ITIMER_REAL)[0], 19)


def too_long_run():
    """The --json document and exit code of a run past the archive's deadline, for the plugin's tests."""
    case = Deadlines()
    case.setUp()
    try:
        case.serve(case.ARCHIVE, case.archive(), pause=600, first=100)
        code, out, _ = case.run_main("v1.2.3", "--json")
        return out, code
    finally:
        case.doCleanups()


def too_large_run():
    """The --json document and exit code of a run past a download limit, for the plugin's tests."""
    case = DownloadLimits()
    case.setUp()
    try:
        case.limits(members=1)
        code, out, _ = case.get(case.archive(), "--json")
        return out, code
    finally:
        case.doCleanups()


class FullDisk(ProgramCase):
    """A file system that fills up mid-download is a failed download, and leaves no half release."""

    def full(self, *_):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    def assert_full(self, result):
        self.assert_download_failed(result)
        self.assertEqual(result[2], f"Couldn't download the release: [Errno {errno.ENOSPC}] {os.strerror(errno.ENOSPC)}\n")

    def test_while_the_archive_is_written(self):
        written = []

        class Filling(io.BufferedWriter):
            def write(this, chunk):
                written.append(len(chunk))
                if len(written) > 1:
                    self.full()
                return super().write(chunk)

        opened = Path.open

        def opening(path, mode="r", *args, **kwargs):
            handle = opened(path, mode, *args, **kwargs)
            return Filling(handle.detach()) if mode == "wb" else handle

        data = self.archive() + bytes(3 << 20)
        with mock.patch.object(impact.Path, "open", opening):
            self.assert_full(self.download(io.BytesIO(data)))
        self.assertEqual(len(written), 2)

    def test_while_the_release_is_unpacked(self):
        files = []
        make = impact.tarfile.TarFile.makefile

        def filling(tar, member, path):
            files.append(path)
            if len(files) > 2:
                Path(path).write_bytes(b"half")
                self.full()
            return make(tar, member, path)

        with mock.patch.object(impact.tarfile.TarFile, "makefile", filling):
            self.assert_full(self.download(io.BytesIO(self.archive())))
        self.assertEqual(len(files), 3)


class RateLimits(ProgramCase):
    def api_failure(self, error):
        """The API turns the list of tags down, and so does github.com, if it is asked."""
        # Closed here, as github.com is only asked after a rate limit.
        with refused(503) as other:
            return self.download(error, other, args=("--channel", "stable"))

    def assert_limited(self, result, advice, step="look up the newest release", problem="used up"):
        code, out, err = result
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, f"Couldn't {step}: GitHub's rate limit is {problem}. {advice}\n")

    def test_a_403_with_no_requests_left_says_so(self):
        self.assert_limited(self.api_failure(refused(403, x_ratelimit_remaining="0")), "Try again later, or set GITHUB_TOKEN.")

    def test_a_429_and_a_retry_after_say_so_too(self):
        for error in (refused(429, x_ratelimit_remaining="0"), refused(403, retry_after="soon"), refused(429, retry_after="soon")):
            with self.subTest(code=error.code):
                self.assert_limited(self.api_failure(error), "Try again later, or set GITHUB_TOKEN.")

    def at(self, clock):
        """Make it this time on 2026-12-25, in this machine's own zone, and give it in seconds."""
        when = datetime.datetime.fromisoformat(f"2026-12-25T{clock}").astimezone()
        self.enterContext(mock.patch.object(impact, "now", return_value=when))
        return int(when.timestamp())

    def test_it_says_when_the_limit_resets_in_local_time(self):
        present = self.at("00:12:10")
        then = "Try again then, or set GITHUB_TOKEN."
        cases = {
            # The limit of 2026-12-25 reset at 00:36:25, so a try at 00:36 would have failed.
            "00:37": refused(403, x_ratelimit_remaining="0", x_ratelimit_reset=str(present + 24 * 60 + 15)),
            "00:36": refused(429, x_ratelimit_remaining="0", x_ratelimit_reset=str(present + 23 * 60 + 50)),
            "00:14": refused(403, retry_after="60"),
            # Retry-After is about this request, and the reset about the hour's count.
            "00:15": refused(429, retry_after="120", x_ratelimit_remaining="12", x_ratelimit_reset=str(present + 3000)),
        }
        for clock, error in cases.items():
            with self.subTest(clock):
                self.assert_limited(self.api_failure(error), then, problem=f"used up until {clock}")

    def test_a_reset_that_cant_be_read_or_said_is_left_out(self):
        present = self.at("00:12:10")
        for value in ("", "soon", "-5", "1.5", "9" * 12, "9" * 40, "\u0661", str(present - 1), str(present + 24 * 3600)):
            with self.subTest(value):
                error = refused(403, x_ratelimit_remaining="0", x_ratelimit_reset=value)
                self.assert_limited(self.api_failure(error), "Try again later, or set GITHUB_TOKEN.")

    def test_the_notes_say_when_the_limit_resets_too(self):
        reset = self.at("00:12:10") + 24 * 60
        with refused(403, x_ratelimit_remaining="0", x_ratelimit_reset=str(reset)) as error:
            limit = impact.RateLimited(impact.rate_limit(error.headers, token_helps=True))
        with mock.patch.object(impact, "api", side_effect=limit):
            code, _, err = self.download(io.BytesIO(self.archive()))
        self.assertEqual((code, err), (0, (
            "Couldn't fetch the release notes, so no finding says why: GitHub's rate limit is used up until 00:37. "
            "Try again then, or set GITHUB_TOKEN.\n"
        )))

    def test_a_token_that_is_already_set_is_not_suggested(self):
        with mock.patch.dict(os.environ, GITHUB_TOKEN="fictional"):
            self.assert_limited(self.api_failure(refused(403, x_ratelimit_remaining="0")), "Try again later.")

    def test_the_archive_is_not_helped_by_a_token(self):
        self.assert_limited(self.download(refused(429, retry_after="soon")), "Try again later.", "download the release")

    def test_other_refusals_stay_as_they_are(self):
        for error in (refused(401), refused(403), refused(403, x_ratelimit_remaining="12"), refused(404), refused(500, retry_after="60")):
            with self.subTest(code=error.code):
                code, _, err = self.api_failure(error)
                self.assertEqual(code, 2)
                self.assertNotIn("rate limit", err)
                self.assertIn("Couldn't look up the newest release: HTTP Error", err)


class Tokens(ProgramCase):
    def requests(self, *args):
        """What was sent for a stable run: the API request, the archive request, then the notes request."""
        answers = [io.BytesIO(tag_refs("v1.2.3")), io.BytesIO(self.archive()), io.BytesIO(b'{"body": ""}')]
        with mock.patch.object(impact.urllib.request, "urlopen", side_effect=answers) as urlopen, \
                mock.patch.object(impact, "installed_packages", return_value=set()):
            self.assertEqual(self.run_main("--channel", "stable")[0], 0)
        return [call.args[0] for call in urlopen.call_args_list]

    def test_github_token_goes_to_the_api_and_no_further(self):
        with mock.patch.dict(os.environ, GITHUB_TOKEN="fictional"):
            listing, archive, notes = self.requests()
        self.assertEqual(listing.get_header("Authorization"), "Bearer fictional")
        self.assertEqual(listing.headers, {})
        self.assertFalse(archive.has_header("Authorization"))
        self.assertEqual(notes.get_header("Authorization"), "Bearer fictional")
        self.assertTrue(notes.full_url.startswith("https://api.github.com/"))

    def test_no_token_sends_no_header(self):
        for environment in ({}, {"GITHUB_TOKEN": ""}):
            with self.subTest(environment=environment), mock.patch.dict(os.environ, environment):
                listing, *_ = self.requests()
                self.assertFalse(listing.has_header("Authorization"))
                shutil.rmtree(self.cache)

    def test_a_token_with_a_trailing_newline_still_works(self):
        for token in ("fictional\n", "fictional\r\n", "  fictional "):
            with self.subTest(token=token), mock.patch.dict(os.environ, GITHUB_TOKEN=token):
                listing, *_ = self.requests()
                self.assertEqual(listing.get_header("Authorization"), "Bearer fictional")
                shutil.rmtree(self.cache)

    def test_a_token_a_header_cannot_carry_is_never_printed(self):
        for token in ("fictional\nsecret", "fictional\r\nsecret", "fictional secret", "fictional\u00e9secret"):
            for flags in ((), ("--debug",)):
                with self.subTest(token=token, flags=flags), mock.patch.dict(os.environ, GITHUB_TOKEN=token), \
                        mock.patch.object(impact.urllib.request, "urlopen") as urlopen:
                    code, out, err = self.run_main("--channel", "stable", *flags)
                    self.assertEqual((code, out), (2, ""))
                    self.assertTrue(err.endswith("Couldn't look up the newest release: GITHUB_TOKEN holds characters a request header can't carry\n"))
                    self.assertNotIn("fictional", err)
                    self.assertNotIn("secret", err)
                    urlopen.assert_not_called()
                    if not flags:
                        self.assertEqual(len(err.splitlines()), 1)

    def test_a_rejected_token_is_named_and_never_printed(self):
        for flags in ((), ("--debug",)):
            with self.subTest(flags=flags), mock.patch.dict(os.environ, GITHUB_TOKEN="fictional"), \
                    mock.patch.object(impact.urllib.request, "urlopen", side_effect=refused(401)):
                code, out, err = self.run_main("--channel", "stable", *flags)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.endswith("Couldn't look up the newest release: GitHub rejected GITHUB_TOKEN. Fix it or unset it.\n"))
                self.assertNotIn("fictional", err)

    def test_a_redirect_drops_the_token(self):
        with mock.patch.dict(os.environ, GITHUB_TOKEN="fictional"):
            listing, *_ = self.requests()
        followed = impact.urllib.request.HTTPRedirectHandler().redirect_request(
            listing, None, 302, "Found", {}, "https://elsewhere.invalid/",
        )
        self.assertFalse(followed.has_header("Authorization"))


class GitList(unittest.TestCase):
    """Reading git's own list of refs. The tags come last, so a list cut short must never pass for the list."""

    def test_every_ref_is_read(self):
        self.assertEqual(impact.read_refs(git_list("v1.2.3", "v2.0.0-rc1")), [
            "HEAD", "refs/heads/fictional", "refs/pull/7/head",
            "refs/tags/v1.2.3", "refs/tags/v1.2.3^{}", "refs/tags/v2.0.0-rc1", "refs/tags/v2.0.0-rc1^{}",
        ])

    def test_a_list_cut_anywhere_is_refused(self):
        whole = git_list("v1.2.3", "v2.0.0-rc1")
        for end in range(len(whole)):
            with self.subTest(end=end), self.assertRaises(ValueError):
                impact.read_refs(whole[:end])

    def test_a_malformed_list_is_refused(self):
        service, line = packet("# service=git-upload-pack\n") + b"0000", packet("0123 refs/tags/v1.2.3\n")
        bad = {
            "a page": b"<!DOCTYPE html>",
            "a length that isn't hex": service + b"00zz" + line[4:] + b"0000",
            "a signed length": service + b"+" + line[1:] + b"0000",
            "a length shorter than itself": service + b"0" + line + b"0000",
            "a length past its line": service + b"0fff" + line[4:] + b"0000",
            "another service": packet("# service=git-receive-pack\n") + b"0000" + line + b"0000",
            "no service": line + b"0000",
            "a third part": service + line + b"0000" + line + b"0000",
            "a line with no name": service + packet("0123\n") + b"0000",
            "something after the end": service + line + b"0000" + b"\n",
        }
        for name, data in bad.items():
            with self.subTest(name), self.assertRaises(ValueError):
                impact.read_refs(data)


class TagsApi(ProgramCase):
    def test_the_newest_tag_is_downloaded(self):
        for channel in ("stable", "rc"):
            with self.subTest(channel=channel):
                shutil.rmtree(self.cache, ignore_errors=True)
                api, archive = io.BytesIO(tag_refs("v1.2.3")), io.BytesIO(self.archive())
                self.assertEqual(self.download(api, archive, args=("--channel", channel))[0], 0)

    def test_bad_answers_exit_2(self):
        bad = (
            b"", b"not json", b"\xff", b"[]", b"{}", b'{"message": "Not Found"}', b"[1]", b"[{}]",
            b'[{"ref": null}]', b'[{"ref": 1}]', tag_refs("x"), b'[{"ref": "v1.2.3"}]',
        )
        bodies = {"rc": bad, "stable": (*bad, tag_refs("v1.2.3-rc1"))}
        for channel, answers in bodies.items():
            for body in answers:
                with self.subTest(channel=channel, body=body):
                    self.assert_download_failed(
                        self.download(io.BytesIO(body), args=("--channel", channel)), "look up the newest release",
                    )


class Channels(ProgramCase):
    """Fictional tags: stable is v1.2.3, and v2.0.0-rc2 is the newest of all.

    GitHub's Releases stop at v1.2.2, as Omarchy publishes a Release after it tags and
    ships. The command never asks for them, and a test that picks a newer tag shows it.
    """

    def setUp(self):
        super().setUp()
        self.listing = tag_refs("v2.0.0-rc2", "v2.0.0-rc1", "v1.2.3", "v1.2.2")
        self.listing_error = None
        # What github.com says to git's own request, or None when it turns that down too.
        self.git_listing = None

    def stub(self, version, channel):
        directory = self.base / "stub"
        directory.mkdir(exist_ok=True)
        for name, line in (("omarchy-version", version), ("omarchy-version-channel", channel)):
            command = directory / name
            command.write_text(f"#!/bin/sh\n{line}\n")
            command.chmod(0o755)
        patcher = mock.patch.dict(os.environ, PATH=f"{directory}:{os.environ['PATH']}")
        patcher.start()
        self.addCleanup(patcher.stop)

    def on_channel(self, channel, version="1.0.0-1"):
        self.stub(f'echo "{version}"', f'echo "{channel}"')

    def answer(self, request, *args, **kwargs):
        url = request.full_url
        self.urls.append(url)
        if url.endswith("/git/matching-refs/tags/v"):
            if self.listing_error:
                raise self.listing_error() if callable(self.listing_error) else self.listing_error
            return io.BytesIO(self.listing)
        if "/info/refs" in url:
            if self.git_listing is None:
                raise refused(503)
            return io.BytesIO(self.git_listing)
        if url.endswith("/releases/latest"):
            return io.BytesIO(b'{"tag_name": "v1.2.2"}')
        if "/releases?" in url:
            return io.BytesIO(b'[{"tag_name": "v1.2.2"}]')
        if url.endswith("/releases/tags/v1.2.2"):
            return io.BytesIO(b'{"body": null}')
        if "/releases/tags/" in url:
            raise refused(404)
        return io.BytesIO(self.archive())

    def fetch(self, *args, own_tree=False, packages=frozenset()):
        """Run against the fictional API, keeping the URLs it was asked for in self.urls."""
        self.urls = []
        with mock.patch.object(impact.urllib.request, "urlopen", side_effect=self.answer), \
                mock.patch.object(impact, "installed_packages", return_value=packages):
            if own_tree:
                with mock.patch.dict(os.environ, OMARCHY_PATH=str(self.base / "current")):
                    return self.run_argv("--home", str(self.home), *args)
            return self.run_main(*args)

    def assert_downloaded(self, tag):
        archives = [url for url in self.urls if "/archive/" in url]
        self.assertTrue(archives[-1].endswith(f"/archive/refs/tags/{tag}.tar.gz"), self.urls)

    def test_stable_takes_the_newest_stable_tag(self):
        self.on_channel("stable")
        code, out, _ = self.fetch()
        self.assertEqual(code, 0)
        self.assertEqual(self.urls[0], "https://api.github.com/repos/omacom/omarchy/git/matching-refs/tags/v")
        self.assert_downloaded("v1.2.3")
        self.assertIn("-> v1.2.3 (stable channel, not a prerelease).", out.splitlines()[0])

    def test_stable_takes_a_tag_with_no_release_yet(self):
        # Issue 4: v4.6.0 was tagged and shipped while releases/latest still named v4.5.0.
        self.on_channel("stable", version="1.2.2-1")
        code, out, err = self.fetch()
        self.assertEqual(code, 0)
        self.assert_downloaded("v1.2.3")
        self.assertIn("-> v1.2.3 (stable channel, not a prerelease).", out.splitlines()[0])
        self.assertEqual(err, "The release notes for v1.2.3 aren't published yet, so no finding says why.\n")

    def test_rc_takes_a_final_tag_with_no_release_over_its_candidates(self):
        self.on_channel("rc", version="2.0.0rc2-1")
        self.listing = tag_refs("v2.0.0-rc2", "v2.0.0-rc1", "v2.0.0", "v1.2.3")
        self.fetch()
        self.assert_downloaded("v2.0.0")

    def test_newest_goes_by_number_not_by_name(self):
        self.listing = tag_refs("v1.9.0", "v1.10.0-rc1", "v1.10.0", "v1.2.2", "v1.9.1-rc1")
        for channel in ("stable", "rc"):
            with self.subTest(channel=channel):
                shutil.rmtree(self.cache, ignore_errors=True)
                self.on_channel(channel)
                self.fetch()
                self.assert_downloaded("v1.10.0")

    def test_stable_takes_a_patch_below_the_next_versions_candidates(self):
        # Whatever the order GitHub gives, so whatever the date.
        self.on_channel("stable")
        for listing in (("v2.0.0-rc2", "v1.2.4", "v1.2.3"), ("v1.2.4", "v2.0.0-rc2", "v1.2.3"), ("v1.2.3", "v2.0.0-rc2", "v1.2.4")):
            with self.subTest(listing=listing):
                shutil.rmtree(self.cache, ignore_errors=True)
                self.listing = tag_refs(*listing)
                self.fetch()
                self.assert_downloaded("v1.2.4")

    def test_a_channel_with_no_tag_of_its_shape_exits_2(self):
        self.on_channel("stable")
        self.listing = tag_refs("v2.0.0-rc2", "v2.0.0-beta1")
        code, out, err = self.fetch()
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "Couldn't look up the newest release: the list of tags holds no usable release\n")

    def test_rc_takes_the_newest_release(self):
        self.on_channel("rc")
        code, out, _ = self.fetch()
        self.assertEqual(code, 0)
        self.assert_downloaded("v2.0.0-rc2")
        self.assertIn("-> v2.0.0-rc2 (rc channel, prerelease).", out.splitlines()[0])

    def test_rc_goes_by_version_when_a_stable_patch_comes_later(self):
        self.on_channel("rc")
        self.listing = tag_refs("v1.2.4", "v2.0.0-rc2", "v1.2.3")
        self.fetch()
        self.assert_downloaded("v2.0.0-rc2")

    def test_rc_takes_the_final_release_over_its_candidates(self):
        self.on_channel("rc")
        self.listing = tag_refs("v2.0.0-rc2", "v2.0.0", "v2.0.0-rc1")
        self.fetch()
        self.assert_downloaded("v2.0.0")

    def test_a_channel_without_tags_exits_2_and_asks_for_one(self):
        for channel in ("edge", "dev", "unknown"):
            with self.subTest(channel=channel):
                self.on_channel(channel)
                code, out, err = self.fetch()
                self.assertEqual((code, out, self.urls), (2, "", []))
                self.assertEqual(len(err.splitlines()), 1)
                self.assertTrue(err.startswith("Can't pick a release: "), err)
                self.assertIn(f"the channel is {channel},", err)
                self.assertIn("Pass a tag", err)

    def test_a_mirror_and_packages_that_disagree_are_each_named(self):
        for channel, mirror, packages in (("stable / rc", "stable", "rc"), ("edge / unknown", "edge", "unknown")):
            with self.subTest(channel=channel):
                self.on_channel(channel)
                code, out, err = self.fetch()
                self.assertEqual((code, out, self.urls), (2, "", []))
                self.assertEqual(
                    err,
                    f"Can't pick a release: the mirror says {mirror} and the packages say {packages}, "
                    "so no one channel applies. Pass a tag, such as omaupdateimpact v4.5.0.\n",
                )

    def test_a_failing_channel_command_counts_as_unknown(self):
        self.stub('echo "1.0.0-1"', "exit 1")
        code, _, err = self.fetch()
        self.assertEqual(code, 2)
        self.assertIn("the channel is unknown,", err)

    def test_a_dev_checkout_is_the_dev_channel_whatever_its_mirrors_say(self):
        self.on_channel("stable", version="dev (abc1234)")
        code, _, err = self.fetch()
        self.assertEqual((code, self.urls), (2, []))
        self.assertIn("the channel is dev,", err)

    def test_channel_flag_overrides_the_system(self):
        self.on_channel("edge")
        self.assertEqual(self.fetch("--channel", "rc")[0], 0)
        self.assert_downloaded("v2.0.0-rc2")

    def test_channel_flag_can_name_a_channel_without_tags(self):
        self.on_channel("stable")
        code, _, err = self.fetch("--channel", "edge")
        self.assertEqual((code, self.urls), (2, []))
        self.assertIn("Pass a tag", err)

    def test_a_tag_overrides_the_channel(self):
        self.on_channel("stable")
        code, out, _ = self.fetch("v2.0.0-rc1", "--channel", "rc")
        self.assertEqual((code, [url.rsplit("/", 1)[-1] for url in self.urls]), (0, ["v2.0.0-rc1.tar.gz", "v2.0.0-rc1"]))
        self.assertIn("-> v2.0.0-rc1 (rc channel, prerelease).", out.splitlines()[0])

    def test_a_tag_works_on_a_channel_without_tags(self):
        self.on_channel("edge")
        code, out, _ = self.fetch("v1.2.3")
        self.assertEqual(code, 0)
        self.assertIn("(edge channel, not a prerelease)", out.splitlines()[0])

    def test_a_target_directory_works_on_a_channel_without_tags(self):
        self.on_channel("edge")
        code, out, _ = self.fetch("--target", str(self.base / "target"))
        self.assertEqual((code, self.urls), (0, []))
        self.assertIn("-> target (edge channel, can't tell if it's a prerelease).", out.splitlines()[0])

    def test_up_to_date_exits_0_and_names_the_newer_rc(self):
        self.on_channel("stable", version="1.2.3-1")
        code, out, err = self.fetch(own_tree=True)
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(" ".join(lines[:2]), "Omarchy 1.2.3-1 is already v1.2.3 (stable channel, not a prerelease). There is no update.")
        self.assertEqual(lines[2:], ["Newer on the rc channel: v2.0.0-rc2. To check it: omaupdateimpact v2.0.0-rc2"])

    def test_up_to_date_names_a_newer_tag_with_no_release(self):
        self.on_channel("stable", version="1.2.3-1")
        self.listing = tag_refs("v1.2.3", "v1.3.0-rc1", "v1.2.2")
        code, out, err = self.fetch(own_tree=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[2:], ["Newer on the rc channel: v1.3.0-rc1. To check it: omaupdateimpact v1.3.0-rc1"])

    def test_up_to_date_with_a_listing_that_isnt_a_list_says_newer_is_unknown(self):
        self.on_channel("stable", version="1.2.3-1")
        code, out, _ = self.fetch("v1.2.3", "--json", own_tree=True)
        self.assertEqual(json.loads(out)["newer"], [{"tag": "v2.0.0-rc2", "channel": "rc", "cached": False}])
        self.listing = b'{"message": "Not Found"}'
        code, out, _ = self.fetch("v1.2.3", "--json", own_tree=True)
        document = json.loads(out)
        self.assertEqual((code, document["newer"]), (0, None))
        self.assertEqual(document["newerProblem"], "Couldn't check for newer releases on other channels.")

    def test_up_to_date_downloads_nothing_and_asks_once(self):
        self.on_channel("stable", version="1.2.3-1")
        self.fetch(own_tree=True)
        self.assertEqual(self.urls, ["https://api.github.com/repos/omacom/omarchy/git/matching-refs/tags/v"])
        self.assertFalse(self.cache.exists())

    def test_up_to_date_on_the_newest_release_names_nothing_else(self):
        self.on_channel("rc", version="2.0.0rc2-1")
        code, out, _ = self.fetch(own_tree=True)
        self.assertEqual(code, 0)
        self.assertEqual(
            out.splitlines(),
            ["Omarchy 2.0.0rc2-1 is already v2.0.0-rc2 (rc channel, prerelease). There is no update."],
        )

    def test_installed_newer_than_the_stable_target_is_no_update(self):
        # 0.3.10 on 4.6.0-1 compared it with v4.5.0 backwards: 147 deleted commands, exit 3.
        self.on_channel("stable", version="1.3.0-1")
        code, out, err = self.fetch(own_tree=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            "Omarchy 1.3.0-1 is newer than v1.2.3, the newest on the stable channel. There is no",
            "update.",
            "Newer on the rc channel: v2.0.0-rc2. To check it: omaupdateimpact v2.0.0-rc2",
        ])
        self.assertEqual(self.urls, ["https://api.github.com/repos/omacom/omarchy/git/matching-refs/tags/v"])
        self.assertFalse(self.cache.exists())

    def test_installed_newer_than_the_rc_target_is_no_update(self):
        self.on_channel("rc", version="2.0.0-1")
        code, out, err = self.fetch(own_tree=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            out.splitlines(),
            ["Omarchy 2.0.0-1 is newer than v2.0.0-rc2, the newest on the rc channel. There is no", "update."],
        )
        self.assertFalse(any("/archive/" in url for url in self.urls))

    def test_no_update_fits_a_narrow_terminal(self):
        self.terminal = True
        limited = partial(refused, 403, x_ratelimit_remaining="0")
        for columns in (60, 40):
            self.descriptor = pseudo_terminal(self, columns)
            # The same version, one past the channel's, and one with no list of what is newer.
            for version, error in (("1.2.3-1", None), ("1.3.0-1", None), ("1.2.3-1", limited)):
                with self.subTest(columns=columns, version=version, error=error):
                    self.on_channel("stable", version=version)
                    self.listing_error = error
                    out = self.fetch(*(["v1.2.3"] if error else []), own_tree=True)[1]
                    self.assertIn("There is no update.", " ".join(out.split()))
                    self.assertEqual(too_wide(out, columns), [])
                    self.assertEqual(split_to_copy(out), (0 if error else 1, 0))

    def test_installed_newer_than_the_target_is_a_no_update_document(self):
        self.on_channel("stable", version="1.3.0-1")
        code, out, err = self.fetch("--json", own_tree=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {
            "schemaVersion": 1,
            "result": "noUpdate",
            "installed": "1.3.0-1",
            "channel": "stable",
            "target": {"name": "v1.2.3", "prerelease": False},
            "newer": [{"tag": "v2.0.0-rc2", "channel": "rc", "cached": False}],
            "newerProblem": None,
            "prediction": None,
        })

    def test_a_tag_older_than_what_is_installed_is_still_compared(self):
        self.on_channel("stable", version="1.3.0-1")
        code, out, _ = self.fetch("v1.2.3", own_tree=True)
        self.assertEqual(code, 0)
        self.assert_downloaded("v1.2.3")
        self.assertIn("Omarchy 1.3.0-1 -> v1.2.3 (stable channel, not a prerelease).", out.splitlines()[0])

    def test_a_tree_given_by_hand_is_compared_even_when_it_is_older(self):
        self.on_channel("stable", version="1.3.0-1")
        code, out, _ = self.fetch()
        self.assertEqual(code, 0)
        self.assert_downloaded("v1.2.3")
        self.assertNotIn("no update", out)

    def test_a_dev_or_unknown_version_with_no_tag_is_still_checked(self):
        for version in ('echo "dev (abc1234)"', "exit 1"):
            with self.subTest(version=version):
                shutil.rmtree(self.cache, ignore_errors=True)
                self.stub(version, 'echo "stable"')
                code, out, _ = self.fetch("--channel", "stable", own_tree=True)
                self.assertEqual(code, 0)
                self.assert_downloaded("v1.2.3")
                self.assertNotIn("There is no update", out)

    def test_up_to_date_on_rc_ignores_an_older_stable_patch(self):
        self.on_channel("rc", version="2.0.0rc2-1")
        self.listing = tag_refs("v1.2.4", "v2.0.0-rc2")
        self.assertEqual(len(self.fetch(own_tree=True)[1].splitlines()), 1)

    def test_an_explicit_tag_that_is_installed_names_both_newer_releases(self):
        self.on_channel("stable", version="1.2.2-1")
        code, out, _ = self.fetch("v1.2.2", own_tree=True)
        self.assertEqual(code, 0)
        self.assertEqual(
            out.splitlines()[2:],
            [
                "Newer on the rc channel: v2.0.0-rc2. To check it: omaupdateimpact v2.0.0-rc2",
                "Newer on the stable channel: v1.2.3. To check it: omaupdateimpact v1.2.3",
            ],
        )

    def test_a_newer_stable_release_is_named_once(self):
        self.on_channel("stable", version="1.2.2-1")
        self.listing = tag_refs("v1.2.3", "v1.2.2")
        out = self.fetch("v1.2.2", own_tree=True)[1]
        self.assertEqual(out.splitlines()[2:], ["Newer on the stable channel: v1.2.3. To check it: omaupdateimpact v1.2.3"])

    def test_an_unreadable_installed_version_matches_no_release(self):
        for version, tag in (('echo "dev (abc1234)"', "v1.2.3"), ("exit 1", "v1.2.2")):
            with self.subTest(version=version):
                self.stub(version, 'echo "stable"')
                code, out, _ = self.fetch(tag, own_tree=True)
                self.assertEqual(code, 0)
                self.assert_downloaded(tag)
                self.assertNotIn("There is no update", out)

    def test_a_candidate_a_final_release_replaced_is_not_named(self):
        self.on_channel("stable", version="1.2.2-1")
        self.listing = tag_refs("v1.2.3", "v1.2.3-rc1", "v1.2.2")
        out = self.fetch("v1.2.2", own_tree=True)[1]
        self.assertNotIn("rc1", out)

    def test_up_to_date_still_exits_0_when_the_listing_fails_and_says_so(self):
        self.on_channel("stable", version="1.2.3-1")
        self.listing_error = OSError("no network")
        code, out, _ = self.fetch("v1.2.3", own_tree=True)
        self.assertEqual(code, 0)
        self.assertIn("Couldn't check for newer releases", out)

    def test_a_listing_that_fails_without_a_tag_exits_2(self):
        # The same list chooses the release, so with no tag there is nothing to compare.
        self.on_channel("stable", version="1.2.3-1")
        self.listing_error = OSError("no network")
        code, out, err = self.fetch(own_tree=True)
        self.assertEqual((code, out, err), (2, "", "Couldn't look up the newest release: no network\n"))

    def test_up_to_date_names_the_rate_limit_when_that_stopped_the_listing(self):
        self.on_channel("stable", version="1.2.3-1")
        self.listing_error = refused(403, x_ratelimit_remaining="0")
        code, out, _ = self.fetch("v1.2.3", own_tree=True)
        self.assertEqual(code, 0)
        self.assertIn("Couldn't check for newer releases on other channels. GitHub's rate limit", out)

    API = "https://api.github.com/repos/omacom/omarchy/git/matching-refs/tags/v"
    GIT = "https://github.com/omacom/omarchy.git/info/refs?service=git-upload-pack"

    def limited(self, *tags):
        """The API's rate limit is used up, and github.com lists these tags."""
        # A new error each time, as reading one closes it.
        self.listing_error = partial(refused, 403, x_ratelimit_remaining="0")
        self.git_listing = git_list(*tags)

    def test_with_the_rate_limit_used_up_the_release_comes_from_gits_list(self):
        for channel, tag in (("stable", "v1.10.0"), ("rc", "v2.0.0-rc2")):
            with self.subTest(channel=channel):
                shutil.rmtree(self.cache, ignore_errors=True)
                self.on_channel(channel)
                self.listing_error = None
                self.listing = tag_refs("v1.10.0", "v1.9.0", "v2.0.0-rc2")
                usual = self.fetch()
                self.assertEqual(self.urls[0], self.API)
                self.assertNotIn(self.GIT, self.urls)
                shutil.rmtree(self.cache)
                # A tag of another shape, and what a tag points at, aren't releases.
                self.limited("v1.10.0", "v1.9.0", "v2.0.0-rc2", "v3.0.0-beta1")
                self.assertEqual(self.fetch(), usual)
                self.assertEqual(self.urls[:2], [self.API, self.GIT])
                self.assert_downloaded(tag)

    def test_with_the_rate_limit_used_up_the_hint_comes_from_gits_list(self):
        self.on_channel("stable", version="1.2.3-1")
        self.limited("v1.2.3", "v2.0.0-rc2")
        for args in ((), ("v1.2.3",)):
            with self.subTest(args=args):
                code, out, err = self.fetch(*args, own_tree=True)
                self.assertEqual((code, err, self.urls), (0, "", [self.API, self.GIT]))
                self.assertIn("Newer on the rc channel: v2.0.0-rc2.", out)

    def test_only_the_rate_limit_leads_to_gits_list(self):
        self.on_channel("stable")
        self.git_listing = git_list("v1.2.3")
        for error in (refused(500), refused(401), refused(403), refused(404), URLError("no network"), TimeoutError("timed out")):
            with self.subTest(error=error):
                self.listing_error = error
                self.assert_download_failed(self.fetch(), "look up the newest release")
                self.assertEqual(self.urls, [self.API])
        self.listing_error, self.listing = None, b"not json"
        self.assert_download_failed(self.fetch(), "look up the newest release")
        self.assertEqual(self.urls, [self.API])

    def test_a_git_list_cut_short_never_reads_as_no_update(self):
        # Whole, it holds v1.2.4. Cut before it, the newest would be what is installed.
        self.on_channel("stable", version="1.2.3-1")
        self.limited("v1.2.3", "v1.2.4")
        whole = self.git_listing
        ends = {
            "in the middle of a line": whole.index(b"v1.2.4") + 3,
            "between two lines": whole.index(b"v1.2.4") - len("0000") - 41 - len("refs/tags/"),
            "before the tags": whole.index(b"refs/tags/v1.2.3") - 4 - 41,
            "after the first part": whole.index(b"0000") + 4,
            "before the end": len(whole) - 4,
        }
        for name, end in ends.items():
            with self.subTest(name):
                self.git_listing = whole[:end]
                code, out, err = self.fetch(own_tree=True)
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(
                    err, "Couldn't look up the newest release: GitHub's rate limit is used up. Try again later, or set GITHUB_TOKEN.\n",
                )
                self.assertIn("cut short", self.fetch("--debug", own_tree=True)[2])

    def test_when_both_lists_fail_the_reason_is_the_rate_limit(self):
        self.on_channel("stable")
        self.limited()
        for listing in (None, b"<!DOCTYPE html>"):
            with self.subTest(listing=listing):
                self.git_listing = listing
                code, out, _ = self.fetch("--json")
                self.assertEqual(code, 2)
                self.assertEqual(json.loads(out), impact.failure(
                    "Couldn't look up the newest release: GitHub's rate limit is used up. Try again later, or set GITHUB_TOKEN.",
                ))
        self.git_listing = None
        err = self.fetch("--debug")[2]
        self.assertIn("HTTP Error 503", err)
        self.assertIn("RateLimited: GitHub's rate limit is used up.", err)

    def test_up_to_date_names_a_rejected_token_when_that_stopped_the_listing(self):
        self.on_channel("stable", version="1.2.3-1")
        self.listing_error = refused(401)
        with mock.patch.dict(os.environ, GITHUB_TOKEN="fictional"):
            code, out, _ = self.fetch("v1.2.3", own_tree=True)
        self.assertEqual(code, 0)
        self.assertIn("Couldn't check for newer releases on other channels. GitHub rejected GITHUB_TOKEN.", out)
        self.assertNotIn("fictional", out)

    def test_up_to_date_is_a_document_with_the_newer_releases(self):
        self.on_channel("stable", version="1.2.2-1")
        code, out, err = self.fetch("v1.2.2", "--json", own_tree=True)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out), {
            "schemaVersion": 1,
            "result": "noUpdate",
            "installed": "1.2.2-1",
            "channel": "stable",
            "target": {"name": "v1.2.2", "prerelease": False},
            "newer": [
                {"tag": "v2.0.0-rc2", "channel": "rc", "cached": False},
                {"tag": "v1.2.3", "channel": "stable", "cached": False},
            ],
            "newerProblem": None,
            "prediction": None,
        })

    def test_up_to_date_says_which_newer_release_is_in_the_cache(self):
        # The plugin's Check button says a release downloads first, unless it is here.
        self.on_channel("stable", version="1.2.2-1")
        (self.cache / "omaupdateimpact/v1.2.3").mkdir(parents=True)
        document = json.loads(self.fetch("v1.2.2", "--json", own_tree=True)[1])
        self.assertEqual([(n["tag"], n["cached"]) for n in document["newer"]], [("v2.0.0-rc2", False), ("v1.2.3", True)])
        self.assertFalse(any("/archive/" in url for url in self.urls))

    @unittest.skipIf(os.geteuid() == 0, "root reads any folder")
    def test_a_cache_it_cant_look_in_counts_as_not_there(self):
        self.on_channel("stable", version="1.2.2-1")
        (self.cache / "omaupdateimpact/v1.2.3").mkdir(parents=True)
        self.cache.chmod(0)
        self.addCleanup(self.cache.chmod, 0o755)
        code, out, _ = self.fetch("v1.2.2", "--json", own_tree=True)
        self.assertEqual(code, 0)
        self.assertEqual([n["cached"] for n in json.loads(out)["newer"]], [False, False])

    def test_up_to_date_on_the_newest_release_names_no_newer_one(self):
        self.on_channel("rc", version="2.0.0rc2-1")
        document = json.loads(self.fetch("--json", own_tree=True)[1])
        self.assertEqual((document["newer"], document["newerProblem"]), ([], None))

    def test_up_to_date_with_no_listing_says_newer_is_unknown_and_why(self):
        self.on_channel("stable", version="1.2.3-1")
        self.listing_error = refused(403, x_ratelimit_remaining="0")
        code, out, _ = self.fetch("v1.2.3", "--json", own_tree=True)
        document = json.loads(out)
        self.assertEqual((code, document["result"], document["newer"]), (0, "noUpdate", None))
        self.assertTrue(document["newerProblem"].startswith(
            "Couldn't check for newer releases on other channels. GitHub's rate limit"
        ))

    def test_a_channel_without_tags_is_a_document(self):
        self.on_channel("edge")
        code, out, err = self.fetch("--json")
        self.assertEqual((code, json.loads(out)["reason"] + "\n"), (2, err))

    def test_a_tree_given_by_hand_is_compared_even_at_the_same_version(self):
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")
        self.on_channel("stable", version="1.2.3-1")
        code, out, _ = self.fetch(packages={"a"})
        self.assertEqual(code, 1)
        self.assertNotIn("no update", out)

    def test_a_target_given_by_hand_is_compared_even_at_the_same_version(self):
        (self.base / "target/migrations/1.sh").write_text("omarchy-pkg-drop a\n")
        self.on_channel("stable", version="1.2.3-1")
        code, out, _ = self.fetch("--target", str(self.base / "target"), "v1.2.3", own_tree=True, packages={"a"})
        self.assertEqual(code, 1)
        self.assertNotIn("no update", out)

    def test_the_channel_command_in_a_tree_is_never_run(self):
        marker = self.base / "ran"
        for name in ("current", "target"):
            command = self.base / name / "bin/omarchy-version-channel"
            command.write_text(f"#!/bin/sh\ntouch {marker}\n")
            command.chmod(0o755)
        with mock.patch.dict(os.environ, PATH=str(self.base / "nowhere")):
            out = self.check()[1]
        self.assertIn("(unknown channel,", out.splitlines()[0])
        self.assertFalse(marker.exists())


class Versions(unittest.TestCase):
    def test_a_package_and_its_tag_count_as_the_same_version(self):
        for package, tag in (
            ("4.0.6-1", "v4.0.6"),
            ("4.0.6-2", "v4.0.6"),
            ("1:4.0.6-1", "v4.0.6"),
            ("4.5.0rc2-1", "v4.5.0-rc2"),
        ):
            with self.subTest(package=package):
                self.assertEqual(impact.version_key(package), impact.version_key(tag))

    def test_different_releases_stay_different(self):
        for package, tag in (("4.0.6-1", "v4.0.6-rc1"), ("4.0.6-1", "v4.0.60"), ("4.5.0rc2-1", "v4.5.0-rc1")):
            with self.subTest(package=package, tag=tag):
                self.assertNotEqual(impact.version_key(package), impact.version_key(tag))

    def test_a_dev_or_unknown_version_has_no_key(self):
        for version in ("dev (abc1234)", "dev", "dev.abc1234-1", "unknown", ""):
            with self.subTest(version=version):
                self.assertIsNone(impact.version_key(version))

    def test_a_candidate_sorts_before_its_final_release(self):
        tags = ["v4.0.6", "v4.5.0", "v4.5.0-rc10", "v4.5.0-rc2"]
        self.assertEqual(sorted(tags, key=impact.version_key), ["v4.0.6", "v4.5.0-rc2", "v4.5.0-rc10", "v4.5.0"])

    def test_whether_a_name_is_a_prerelease(self):
        self.assertEqual(
            [impact.is_prerelease(name) for name in ("v4.5.0-rc2", "v4.0.6", "my-tree")], [True, False, None]
        )


if __name__ == "__main__":
    unittest.main()
