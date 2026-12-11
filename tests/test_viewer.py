"""Tests for viewer.py: input parsing, layout math, zoom / scroll, and what gets drawn."""

import json
import os
import tempfile
import unittest
from unittest import mock

from helpers import FakeTerm, write_png

import viewer


class ParseInputTest(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(viewer.parse_input("q"), [("key", "q")])
        self.assertEqual(viewer.parse_input("\r"), [("key", "enter")])
        self.assertEqual(viewer.parse_input("\x7f"), [("key", "back")])
        self.assertEqual(viewer.parse_input("\x1b"), [("key", "esc")])

    def test_arrows_and_paging(self):
        self.assertEqual(viewer.parse_input("\x1b[A\x1b[B\x1b[C\x1b[D"),
                         [("key", "up"), ("key", "down"), ("key", "right"), ("key", "left")])
        self.assertEqual(viewer.parse_input("\x1b[5~\x1b[6~"), [("key", "pgup"), ("key", "pgdn")])
        self.assertEqual(viewer.parse_input("\x1bOH\x1bOF"), [("key", "home"), ("key", "end")])

    def test_mouse_press_only(self):
        # SGR mouse: press (M) is reported, release (m) is dropped
        self.assertEqual(viewer.parse_input("\x1b[<0;10;5M\x1b[<0;10;5m"), [("mouse", 0, 10, 5)])
        self.assertEqual(viewer.parse_input("\x1b[<65;3;4M"), [("mouse", 65, 3, 4)])
        # ctrl + wheel up
        self.assertEqual(viewer.parse_input("\x1b[<80;1;1M"), [("mouse", 80, 1, 1)])

    def test_several_events_in_one_read(self):
        self.assertEqual(viewer.parse_input("j\x1b[Bk"),
                         [("key", "j"), ("key", "down"), ("key", "k")])


class TextTest(unittest.TestCase):
    def test_disp_width_counts_wide_chars_twice(self):
        self.assertEqual(viewer.disp_width("abc"), 3)
        self.assertEqual(viewer.disp_width("画像"), 4)

    def test_trunc(self):
        self.assertEqual(viewer.trunc("short", 10), "short")
        self.assertEqual(viewer.trunc("abcdefghij", 5), "abcd…")
        out = viewer.trunc("スクリーンショット", 7)
        self.assertTrue(out.endswith("…"))
        self.assertLessEqual(viewer.disp_width(out), 7)


class FitTest(unittest.TestCase):
    def test_wide_image_uses_full_width(self):
        cols, rows, use_cols = viewer.fit(200, 100, 40, 40, 2.0)
        self.assertEqual((cols, use_cols), (40, True))
        self.assertEqual(rows, 10)  # 40 * 100/200 / 2

    def test_tall_image_uses_full_height(self):
        cols, rows, use_cols = viewer.fit(100, 1000, 40, 20, 2.0)
        self.assertEqual((rows, use_cols), (20, False))
        self.assertEqual(cols, 4)  # 20 * 2 * 100/1000

    def test_empty_box(self):
        self.assertEqual(viewer.fit(10, 10, 0, 5, 2.0), (0, 0, True))


class ResolveInputTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.a = write_png(os.path.join(d, "a.png"), 4, 4)
        self.b = write_png(os.path.join(d, "b.png"), 4, 4)
        open(os.path.join(d, "notes.txt"), "w").close()
        open(os.path.join(d, ".hidden.png"), "w").close()

    def tearDown(self):
        self.tmp.cleanup()

    def resolve(self, paths, last=None):
        last_file = os.path.join(self.tmp.name, "last.json")
        if last is not None:
            with open(last_file, "w") as f:
                json.dump(last, f)
        with mock.patch.dict(os.environ, {"HERDR_IMG_PATHS": "\n".join(paths)}), \
                mock.patch.object(viewer, "LAST_FILE", last_file):
            return viewer.resolve_input()

    def test_folder_opens_grid_of_images_only(self):
        files, index, mode = self.resolve([self.tmp.name])
        self.assertEqual(files, [self.a, self.b])
        self.assertEqual((index, mode), (0, "grid"))

    def test_single_file_opens_full_view_in_its_folder(self):
        files, index, mode = self.resolve([self.b])
        self.assertEqual(files, [self.a, self.b])
        self.assertEqual((index, mode), (1, "full"))

    def test_several_files_open_grid(self):
        files, index, mode = self.resolve([self.b, self.a])
        self.assertEqual(files, [self.b, self.a])
        self.assertEqual(mode, "grid")

    def test_no_paths_reopens_last(self):
        files, index, mode = self.resolve([], last={"files": [self.a, self.b], "index": 1})
        self.assertEqual((files, index, mode), ([self.a, self.b], 1, "grid"))

    def test_last_skips_deleted_files(self):
        gone = os.path.join(self.tmp.name, "gone.png")
        files, index, _ = self.resolve([], last={"files": [gone, self.b], "index": 5})
        self.assertEqual((files, index), ([self.b], 0))


class FullViewTest(unittest.TestCase):
    """Zoom / scroll math and the incremental (flicker-free) redraw."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # a phone screenshot shape: much taller than wide
        self.tall = write_png(os.path.join(self.tmp.name, "1-tall.png"), 390, 2400)
        self.wide = write_png(os.path.join(self.tmp.name, "2-wide.png"), 800, 200)
        self.term = FakeTerm(cols=60, lines=40, cell_ratio=2.0)
        self.v = viewer.Viewer(self.term, [self.tall, self.wide], 0, "full")
        patcher = mock.patch.object(viewer, "USE_SRC_RECT", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_tall_image_starts_at_top_fitting_width(self):
        self.v.draw()
        _, w, h, W, H, k0, k = self.v.metrics
        self.assertEqual((w, h), (390, 2400))
        self.assertGreater(k, k0)  # zoomed in past fit-whole so it is readable
        self.assertTrue(self.v.can_scroll("y"))
        self.assertEqual(self.v.oy, 0)
        self.assertIn("y=0,", self.term.last())

    def test_first_draw_clears_and_transmits(self):
        self.v.draw()
        out = self.term.last()
        self.assertTrue(out.startswith(viewer.SYNC_BEGIN))
        self.assertTrue(out.endswith(viewer.SYNC_END))
        self.assertIn(viewer.CLEAR_IMAGES, out)
        self.assertIn(f"a=t,f=100,i={viewer.FULL_IMAGE_ID}", out)
        self.assertIn(f"a=p,i={viewer.FULL_IMAGE_ID},p=1", out)

    def test_scroll_redraw_only_moves_the_region(self):
        self.v.draw()
        self.v.handle(("key", "down"))
        self.v.draw()
        out = self.term.last()
        self.assertNotIn(viewer.CLEAR_IMAGES, out)
        self.assertNotIn("\x1b[2J", out)
        self.assertNotIn("a=t,", out)  # no re-transmit
        self.assertGreater(self.v.oy, 0)
        self.assertIn(f"y={int(self.v.oy)},", out)
        self.assertLess(len(out), 2000)

    def test_scroll_stops_at_the_bottom(self):
        self.v.draw()
        for _ in range(100):
            self.v.handle(("key", "pgdn"))
            self.v.draw()
        _, w, h, W, H, k0, k = self.v.metrics
        self.assertAlmostEqual(self.v.oy, h - H / k, places=3)
        self.assertEqual(self.v.sel, 0)  # scrolling never jumps to the next image
        self.assertIn("↕100%", self.term.last())

    def test_wheel_scrolls_tall_image(self):
        self.v.draw()
        self.v.handle(("mouse", 65, 5, 5))
        self.assertGreater(self.v.oy, 0)
        self.assertEqual(self.v.sel, 0)

    def test_zoom_in_and_back_to_fit(self):
        self.v.draw()
        k_before = self.v.metrics[6]
        self.v.handle(("key", "+"))
        self.v.draw()
        self.assertAlmostEqual(self.v.metrics[6], k_before * viewer.ZOOM_STEP, places=6)
        self.v.handle(("key", "0"))
        self.v.draw()
        _, w, h, W, H, k0, k = self.v.metrics
        self.assertAlmostEqual(k, k0)
        self.assertFalse(self.v.can_scroll("y"))

    def test_zoom_is_capped(self):
        self.v.draw()
        for _ in range(30):
            self.v.handle(("key", "+"))
            self.v.draw()
        self.assertLessEqual(self.v.metrics[6], viewer.MAX_K)

    def test_left_right_switch_images_when_not_scrollable_sideways(self):
        self.v.draw()
        self.v.handle(("key", "right"))
        self.assertEqual(self.v.sel, 1)
        self.v.draw()
        self.assertIn("a=t,", self.term.last())  # new image -> transmitted again
        self.v.handle(("key", "left"))
        self.assertEqual(self.v.sel, 0)

    def test_switching_image_resets_the_view(self):
        self.v.draw()
        self.v.handle(("key", "pgdn"))
        self.v.handle(("key", "n"))
        self.assertEqual((self.v.sel, self.v.oy, self.v.f), (1, 0.0, None))

    def test_resize_redraws_fully(self):
        self.v.draw()
        self.term.cols = 100
        self.v.draw()
        self.assertIn(viewer.CLEAR_IMAGES, self.term.last())

    def test_click_and_esc_return_to_grid(self):
        self.v.handle(("mouse", 0, 3, 3))
        self.assertEqual(self.v.mode, "grid")
        self.v.mode = "full"
        self.v.handle(("key", "esc"))
        self.assertEqual(self.v.mode, "grid")

    def test_q_quits(self):
        self.assertFalse(self.v.handle(("key", "q")))


class GridTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.files = [write_png(os.path.join(self.tmp.name, f"{i}.png"), 40, 80) for i in range(7)]
        self.term = FakeTerm(cols=90, lines=40, cell_ratio=2.0)
        self.v = viewer.Viewer(self.term, self.files, 0, "grid")

    def tearDown(self):
        self.tmp.cleanup()

    def test_draw_records_click_areas(self):
        self.v.draw()
        ncol = self.v.layout[0]
        self.assertEqual(ncol, 3)  # 90 cols / 30 per thumbnail
        self.assertTrue(self.v.rects)
        self.assertIsNone(self.v.full_key)  # next full view must redraw from scratch

    def test_arrows_move_by_cell_and_row(self):
        self.v.draw()
        self.v.handle(("key", "right"))
        self.assertEqual(self.v.sel, 1)
        self.v.handle(("key", "down"))
        self.assertEqual(self.v.sel, 4)
        self.v.handle(("key", "G"))
        self.assertEqual(self.v.sel, 6)
        self.v.handle(("key", "right"))
        self.assertEqual(self.v.sel, 6)  # stays on the last one

    def test_click_thumbnail_opens_full_view(self):
        self.v.draw()
        r0, c0, r1, c1, idx = self.v.rects[2]
        self.v.handle(("mouse", 0, c0 + 1, r0 + 1))
        self.assertEqual((self.v.mode, self.v.sel), ("full", idx))

    def test_enter_opens_full_view(self):
        self.v.handle(("key", "enter"))
        self.assertEqual(self.v.mode, "full")

    def test_esc_quits_from_grid(self):
        self.assertFalse(self.v.handle(("key", "esc")))


class PaneControlTest(unittest.TestCase):
    def make(self, **env):
        base = {"HERDR_PANE_ID": "w1:p9", "HERDR_IMG_PLACEMENT": "split", "HERDR_IMG_DIRECTION": "right"}
        base.update(env)
        with mock.patch.dict(os.environ, base):
            return viewer.PaneControl()

    def test_zoom_follows_mode_once(self):
        p = self.make()
        with mock.patch.object(p, "_run") as run:
            p.sync("full")
            p.sync("full")
            p.sync("grid")
        self.assertEqual([c.args for c in run.call_args_list],
                         [("zoom", "--pane", "w1:p9", "--on"), ("zoom", "--pane", "w1:p9", "--off")])

    def test_overlay_does_nothing(self):
        p = self.make(HERDR_IMG_PLACEMENT="overlay")
        with mock.patch.object(p, "_run") as run:
            p.shrink()
            p.sync("full")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
