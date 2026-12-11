"""Tests for bin/herdr-img: the herdr command it builds, and closing the previous viewer."""

import os
import subprocess
import tempfile
import unittest

from helpers import ROOT, FakeHerdr, write_png

SCRIPT = os.path.join(ROOT, "bin", "herdr-img")


class HerdrImgTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = os.path.join(self.tmp.name, "registry")
        self.imgs = os.path.join(self.tmp.name, "shots")
        os.makedirs(self.imgs)
        self.png = write_png(os.path.join(self.imgs, "a.png"), 4, 4)
        self.herdr = FakeHerdr()

    def tearDown(self):
        self.herdr.cleanup()
        self.tmp.cleanup()

    def run_img(self, *args, **env):
        e = {"PATH": os.environ["PATH"], "HOME": self.tmp.name, "HERDR_IMG_REGISTRY": self.reg,
             **self.herdr.env(), **env}
        return subprocess.run(["sh", SCRIPT, *args], env=e, capture_output=True, text=True)

    def open_call(self):
        calls = [c for c in self.herdr.calls() if c[:3] == ["plugin", "pane", "open"]]
        self.assertEqual(len(calls), 1)
        return calls[0]

    @staticmethod
    def opt(call, name):
        return [call[i + 1] for i, a in enumerate(call) if a == name]

    def test_split_next_to_the_calling_pane(self):
        r = self.run_img("--split", self.imgs, HERDR_PANE_ID="w1:p1", HERDR_TAB_ID="w1:t1")
        self.assertEqual(r.returncode, 0, r.stderr)
        call = self.open_call()
        self.assertEqual(self.opt(call, "--plugin"), ["image-viewer"])
        self.assertEqual(self.opt(call, "--placement"), ["split"])
        self.assertEqual(self.opt(call, "--direction"), ["right"])
        self.assertEqual(self.opt(call, "--target-pane"), ["w1:p1"])
        envs = self.opt(call, "--env")
        self.assertIn("HERDR_IMG_OWNER=w1:p1", envs)
        # (the fake herdr logs one call per line, so the trailing newline of the path list is dropped)
        self.assertIn(f"HERDR_IMG_PATHS={os.path.realpath(self.imgs)}", envs)

    def test_down(self):
        self.run_img("--down", self.png)
        self.assertEqual(self.opt(self.open_call(), "--direction"), ["down"])

    def test_without_pane_id_no_owner(self):
        self.run_img("--split", self.png)
        call = self.open_call()
        self.assertEqual(self.opt(call, "--target-pane"), [])
        self.assertFalse(any(e.startswith("HERDR_IMG_OWNER=") for e in self.opt(call, "--env")))

    def test_closes_the_previous_viewer_in_the_tab(self):
        os.makedirs(os.path.join(self.reg, "panes"))
        with open(os.path.join(self.reg, "panes", "w1:t1"), "w") as f:
            f.write("w1:p5")
        self.run_img("--split", self.png, HERDR_PANE_ID="w1:p1", HERDR_TAB_ID="w1:t1")
        calls = self.herdr.calls()
        self.assertEqual(calls[0], ["pane", "close", "w1:p5"])
        self.assertEqual(calls[1][:3], ["plugin", "pane", "open"])
        self.assertFalse(os.path.exists(os.path.join(self.reg, "panes", "w1:t1")))

    def test_missing_file_fails_without_opening(self):
        r = self.run_img("--split", os.path.join(self.tmp.name, "nope.png"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not found", r.stderr)
        self.assertEqual(self.herdr.calls(), [])


if __name__ == "__main__":
    unittest.main()
