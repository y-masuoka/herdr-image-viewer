"""Tests for the registry and the herdr event hook (closing a viewer with its pane)."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import ROOT, FakeHerdr

import hook
import registry


class HookTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.herdr = FakeHerdr()
        env = {"HERDR_IMG_REGISTRY": self.tmp.name, **self.herdr.env()}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        # claude runs in w1:p1, its viewer is w1:p5 in tab w1:t1
        registry.write("panes", "w1:t1", "w1:p5")
        registry.write("owners", "w1:p1", "w1:p5")

    def tearDown(self):
        self.herdr.cleanup()
        self.tmp.cleanup()

    def event(self, name, data):
        hook.handle(name, {"event": name, "data": data})

    def test_owner_closed_closes_its_viewer(self):
        self.event("pane.closed", {"pane_id": "w1:p1"})
        self.assertEqual(self.herdr.calls(), [["pane", "close", "w1:p5"]])
        self.assertEqual(registry.entries("owners"), [])
        self.assertEqual(registry.entries("panes"), [])

    def test_owner_exited_closes_its_viewer(self):
        self.event("pane.exited", {"pane_id": "w1:p1"})
        self.assertEqual(self.herdr.calls(), [["pane", "close", "w1:p5"]])

    def test_viewer_closed_is_only_forgotten(self):
        self.event("pane.closed", {"pane_id": "w1:p5"})
        self.assertEqual(self.herdr.calls(), [])
        self.assertEqual(registry.entries("owners"), [])
        self.assertEqual(registry.entries("panes"), [])

    def test_unrelated_pane_closed_does_nothing(self):
        self.event("pane.closed", {"pane_id": "w2:p1"})
        self.assertEqual(self.herdr.calls(), [])
        self.assertEqual(registry.read("owners", "w1:p1"), "w1:p5")

    def test_other_tabs_are_left_alone(self):
        registry.write("panes", "w2:t1", "w2:p7")
        registry.write("owners", "w2:p1", "w2:p7")
        self.event("pane.closed", {"pane_id": "w1:p1"})
        self.assertEqual(registry.read("owners", "w2:p1"), "w2:p7")
        self.assertEqual(registry.read("panes", "w2:t1"), "w2:p7")

    def test_moved_owner_keeps_its_viewer(self):
        self.event("pane.moved", {"previous_pane_id": "w1:p1", "pane": {"pane_id": "w3:p2"}})
        self.assertIsNone(registry.read("owners", "w1:p1"))
        self.assertEqual(registry.read("owners", "w3:p2"), "w1:p5")
        self.event("pane.closed", {"pane_id": "w3:p2"})
        self.assertEqual(self.herdr.calls(), [["pane", "close", "w1:p5"]])

    def test_moved_viewer_is_followed(self):
        self.event("pane.moved", {"previous_pane_id": "w1:p5", "pane": {"pane_id": "w3:p9"}})
        self.assertEqual(registry.read("owners", "w1:p1"), "w3:p9")
        self.assertEqual(registry.read("panes", "w1:t1"), "w3:p9")

    def test_bad_payloads_are_ignored(self):
        self.event("pane.closed", {})
        self.event("pane.moved", {"previous_pane_id": "w1:p1"})
        hook.handle("pane.closed", None)
        hook.handle("startup", {})
        self.assertEqual(self.herdr.calls(), [])
        self.assertEqual(registry.read("owners", "w1:p1"), "w1:p5")

    def test_runs_as_a_herdr_event_command(self):
        env = {**os.environ,
               "HERDR_PLUGIN_EVENT": "pane.closed",
               "HERDR_PLUGIN_EVENT_JSON": json.dumps({"event": "pane.closed", "data": {"pane_id": "w1:p1"}})}
        subprocess.run([sys.executable, "hook.py"], cwd=ROOT, env=env, check=True)
        self.assertEqual(self.herdr.calls(), [["pane", "close", "w1:p5"]])

    def test_broken_event_json_does_not_crash(self):
        env = {**os.environ, "HERDR_PLUGIN_EVENT": "pane.closed", "HERDR_PLUGIN_EVENT_JSON": "{oops"}
        subprocess.run([sys.executable, "hook.py"], cwd=ROOT, env=env, check=True)
        self.assertEqual(self.herdr.calls(), [])


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.dict(os.environ, {"HERDR_IMG_REGISTRY": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_remove_only_if_still_ours(self):
        registry.write("panes", "w1:t1", "w1:p5")
        registry.remove("panes", "w1:t1", only_if="w1:p6")
        self.assertEqual(registry.read("panes", "w1:t1"), "w1:p5")
        registry.remove("panes", "w1:t1", only_if="w1:p5")
        self.assertIsNone(registry.read("panes", "w1:t1"))

    def test_ids_cannot_escape_the_folder(self):
        registry.write("owners", "../../evil", "w1:p5")
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "owners")), [".._.._evil"])

    def test_missing_folder_reads_as_empty(self):
        self.assertEqual(registry.entries("owners"), [])
        self.assertIsNone(registry.read("owners", "w1:p1"))


if __name__ == "__main__":
    unittest.main()
