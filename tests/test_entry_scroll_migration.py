# -*- coding: utf-8 -*-
"""打包态「改值」配置迁移：助战滚动坐标的取值变化只能靠这一支迁移送达。

为什么需要这条测试（2026-11-15 发现的真空档）：
    `entry.migrate_config()` 的 `_merge_missing` 只补**缺失的键**，绝不覆盖已有值。
    这对坐标类配置本身是对的（用户可能重新标定过），但 v2.0.0 把
    `support_scroll_down/up` 从 330px 改成 500px 是**同一批键换取值**，
    于是 HOME 侧永远停在 330px；而同版本又把 swipe 时长写成 3000ms，
    两者组合（慢拖 330px）几乎不滚动 —— 打包态比修之前更糟，且**日志一切正常**。

    `migrate_scroll_calibration()` 就是补这个洞；这里钉死它的行为：
    没改过 → 换成新值；改过 → 保留不动；已经是当前 schema → 不碰文件。
    v7（2026-12-29）一次两行改一行后，旧默认 support_max_scrolls=40 要升到 80，
    自定义值保留。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if os.path.join(ROOT, "package") not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, "package"))

import entry  # noqa: E402

#: 当前（v7，2026-12-29）包内默认值：一次一行，拖动 247px。
NEW_DOWN = [1100, 780, 1100, 533]
NEW_UP = [1100, 533, 1100, 780]
#: v6 默认值（一次两行，拖动 495px）——现在也算"旧值"，必须能被 v7 覆盖。
V6_DOWN = [1100, 780, 1100, 285]
V6_UP = [1100, 285, 1100, 780]
#: v5 默认值（拖动 500px）。
V5_DOWN = [1100, 780, 1100, 280]
V5_UP = [1100, 280, 1100, 780]
#: v4 默认值（拖动 330px，< v2.0.0）。
OLD_DOWN = [1100, 610, 1100, 280]
OLD_UP = [1100, 280, 1100, 610]


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")


def _read_json(path):
    with io.open(path, encoding="utf-8-sig") as f:
        return json.load(f)


class _Sandbox(object):
    """mixin：把 entry 的 BUNDLE/HOME 指到临时目录，跑完还原。

    继承 `object` 而不是 `unittest.TestCase` —— `tests/test_test_integrity.py`
    要求每个 TestCase 子类至少有一个 `test_` 方法；纯装配用 mixin 就不受这条管。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="scroll_mig_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = os.path.join(self.tmp, "home")
        self.bundle = os.path.join(self.tmp, "bundle")
        os.makedirs(self.home)
        os.makedirs(self.bundle)
        self._old = (entry.BUNDLE, entry.HOME)
        entry.BUNDLE, entry.HOME = self.bundle, self.home
        self.addCleanup(self._restore)

    def _restore(self):
        entry.BUNDLE, entry.HOME = self._old

    def _seed(self, home_loop, bundle_loop=None):
        bundle_loop = bundle_loop if bundle_loop is not None else {
            "support_scroll_down": list(NEW_DOWN),
            "support_scroll_up": list(NEW_UP),
            "support_scroll_ms": 3000,
            "support_scroll_schema": 7,
            "support_max_scrolls": 80,
        }
        _write_json(os.path.join(self.bundle, "gui", "keymap.json"),
                    {"loop": dict(bundle_loop)})
        _write_json(os.path.join(self.home, "gui", "keymap.json"),
                    {"loop": dict(home_loop)})

    def _home_path(self):
        return os.path.join(self.home, "gui", "keymap.json")


class TestMigrateScrollCalibration(_Sandbox, unittest.TestCase):
    def test_old_default_coords_are_replaced(self):
        self._seed({"support_scroll_down": list(OLD_DOWN),
                    "support_scroll_up": list(OLD_UP),
                    "support_scroll_ms": 3000})
        self.assertTrue(entry.migrate_scroll_calibration())
        loop = _read_json(self._home_path())["loop"]
        self.assertEqual(loop["support_scroll_down"], NEW_DOWN)
        self.assertEqual(loop["support_scroll_up"], NEW_UP)
        self.assertEqual(loop["support_scroll_schema"], 7)

    def test_v5_default_coords_are_replaced(self):
        """v5 的 500px 也要被升级掉（2026-11-18 的 bug 就出在 500px 上）。

        500px 是按"拖动量 = 2×ROW_GAP"推出来的，实测位移却是 505px/步，
        每步多 5px 且累积 → 顶行被推进页头。所以 v5 坐标同样属于"旧默认值"，
        必须被 495px 覆盖，否则已经装过 v2.0.6 的用户永远带着这个 bug。
        """
        self._seed({"support_scroll_down": list(V5_DOWN),
                    "support_scroll_up": list(V5_UP),
                    "support_scroll_ms": 3000,
                    "support_scroll_schema": 5})
        self.assertTrue(entry.migrate_scroll_calibration())
        loop = _read_json(self._home_path())["loop"]
        self.assertEqual(loop["support_scroll_down"], NEW_DOWN)
        self.assertEqual(loop["support_scroll_up"], NEW_UP)
        self.assertEqual(loop["support_scroll_schema"], 7)

    def test_v6_default_coords_are_replaced(self):
        """v6 的 495px（一次两行）→ v7 的 247px（一次一行）。

        2026-12-29 用户反馈「窗口不是正好三栏时一次滑两栏会错过正确助战」；
        装了 v2.1.10 的 HOME 里正是 v6 坐标，必须被迁移覆盖。
        """
        self._seed({"support_scroll_down": list(V6_DOWN),
                    "support_scroll_up": list(V6_UP),
                    "support_scroll_ms": 3000,
                    "support_scroll_schema": 6,
                    "support_max_scrolls": 40})
        self.assertTrue(entry.migrate_scroll_calibration())
        loop = _read_json(self._home_path())["loop"]
        self.assertEqual(loop["support_scroll_down"], NEW_DOWN)
        self.assertEqual(loop["support_scroll_up"], NEW_UP)
        self.assertEqual(loop["support_scroll_schema"], 7)
        self.assertEqual(loop.get("support_max_scrolls"), 80)

    def test_ms_is_added_when_missing(self):
        self._seed({"support_scroll_down": list(OLD_DOWN),
                    "support_scroll_up": list(OLD_UP)})
        self.assertTrue(entry.migrate_scroll_calibration())
        self.assertEqual(_read_json(self._home_path())["loop"]["support_scroll_ms"],
                         3000)

    def test_customised_coords_are_kept(self):
        custom_down = [1100, 700, 1100, 300]
        custom_up = [1100, 300, 1100, 700]
        self._seed({"support_scroll_down": custom_down,
                    "support_scroll_up": custom_up})
        self.assertTrue(entry.migrate_scroll_calibration())
        loop = _read_json(self._home_path())["loop"]
        self.assertEqual(loop["support_scroll_down"], custom_down,
                         "用户自标定的坐标被覆盖了")
        self.assertEqual(loop["support_scroll_up"], custom_up)
        self.assertEqual(loop["support_scroll_schema"], 7,
                         "即使保留坐标，也必须写入 schema 免得每次启动都重跑")

    def test_custom_max_scrolls_is_kept(self):
        """非旧默认值（不是 40）的上限属于用户自定义，必须保留。"""
        self._seed({"support_scroll_down": list(V6_DOWN),
                    "support_scroll_up": list(V6_UP),
                    "support_scroll_ms": 3000,
                    "support_scroll_schema": 6,
                    "support_max_scrolls": 60})
        self.assertTrue(entry.migrate_scroll_calibration())
        loop = _read_json(self._home_path())["loop"]
        self.assertEqual(loop.get("support_max_scrolls"), 60)

    def test_old_default_max_scrolls_bumped_even_when_coords_new(self):
        """坐标已是 v7 但上限停在旧默认 40（例如用户手动改过）→ 也要升到 80。"""
        self._seed({"support_scroll_down": list(NEW_DOWN),
                    "support_scroll_up": list(NEW_UP),
                    "support_scroll_ms": 3000,
                    "support_scroll_schema": 7,
                    "support_max_scrolls": 40})
        self.assertTrue(entry.migrate_scroll_calibration())
        loop = _read_json(self._home_path())["loop"]
        self.assertEqual(loop.get("support_max_scrolls"), 80)

    def test_schema_added_by_merge_does_not_fake_a_migration(self):
        """`migrate_config()` 先跑会把新 schema 直接补进去（它就是"新键"），
        于是 schema 说已升级、坐标却还是旧默认 —— 2026-11-15 21:28 实测踩到。
        判据必须是坐标本身，不能只看 schema。"""
        self._seed({"support_scroll_down": list(V6_DOWN),
                    "support_scroll_up": list(V6_UP),
                    "support_scroll_ms": 3000,
                    "support_scroll_schema": 7})   # 被 merge 假填的 schema
        self.assertTrue(entry.migrate_scroll_calibration())
        loop = _read_json(self._home_path())["loop"]
        self.assertEqual(loop["support_scroll_down"], NEW_DOWN)
        self.assertEqual(loop["support_scroll_up"], NEW_UP)

    def test_already_migrated_is_a_noop(self):
        self._seed({"support_scroll_down": list(NEW_DOWN),
                    "support_scroll_up": list(NEW_UP),
                    "support_scroll_ms": 3000,
                    "support_scroll_schema": 7,
                    "support_max_scrolls": 80})
        before = os.stat(self._home_path()).st_mtime_ns
        self.assertFalse(entry.migrate_scroll_calibration())
        self.assertEqual(os.stat(self._home_path()).st_mtime_ns, before,
                         "已经是 v7 却又写了文件")

    def test_a_backup_file_is_left_behind(self):
        self._seed({"support_scroll_down": list(OLD_DOWN),
                    "support_scroll_up": list(OLD_UP)})
        self.assertTrue(entry.migrate_scroll_calibration())
        names = os.listdir(os.path.join(self.home, "gui"))
        self.assertTrue(any(n.startswith("keymap.json.bak-") for n in names),
                        "改配置前必须留备份，实际目录：%s" % names)

    def test_other_loop_keys_survive(self):
        self._seed({"support_scroll_down": list(OLD_DOWN),
                    "support_scroll_up": list(OLD_UP),
                    "support_ocr": "off",
                    "_support_v3_note": "老注释"})
        entry.migrate_scroll_calibration()
        loop = _read_json(self._home_path())["loop"]
        self.assertEqual(loop["support_ocr"], "off")
        self.assertEqual(loop["_support_v3_note"], "老注释")

    def test_missing_files_do_not_raise(self):
        # 连 keymap 都没有（首次启动）→ 返回 False，不抛
        self.assertFalse(entry.migrate_scroll_calibration())


class TestRepoKeymapCarriesSchema(_Sandbox, unittest.TestCase):
    """包内 keymap 必须带 schema 标记，否则迁移永远判不出"已升级"。"""

    def test_shipped_keymap_has_current_schema(self):
        loop = _read_json(os.path.join(ROOT, "gui", "keymap.json"))["loop"]
        self.assertEqual(loop.get("support_scroll_schema"), 7)
        self.assertEqual(loop.get("support_scroll_ms"), 3000)
        self.assertEqual(loop.get("support_scroll_down"), NEW_DOWN)
        self.assertEqual(loop.get("support_scroll_up"), NEW_UP)
        self.assertEqual(loop.get("support_max_scrolls"), 80)


if __name__ == "__main__":
    unittest.main()
