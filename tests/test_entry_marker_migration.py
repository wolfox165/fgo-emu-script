# -*- coding: utf-8 -*-
"""打包态「改值」配置迁移：目标标记尺寸门限 90/70 → 64/78 只能靠这一支送达。

为什么需要这条测试（2026-12-10 出包前发现的真空档）：
    v2.1.3 修的是「假阳性」——v2.1.2 的尺寸过滤只有下限（`h>=70 & w<=90`），
    把立绘红块（w67/h131）与砖墙（w73/h116）读成「已选中」。新门限是
    `marker_max_w=64`、`marker_min_h=78`。

    但这两个键在 HOME 的 `cv.json` 里**早就存在**（v2.1.2 就写进去了），而
    `entry.migrate_config()` 的 `_merge_missing` 只补**缺失的键**、绝不覆盖已有值
    ⇒ 新 exe 装上去，生效值仍是 90/70，**等于没修**。

    实测（B 级）：用部署侧生效配置重跑误报帧
    `tests/fixtures/bright_false_result_20261115.png` 与 `temp/_live/a4.png`，
    `selected_slots()` 依旧返回 `[1]`（仓库配置下是 `[]`）——`select_enemy`
    照样认为"已经选中"，根本不切人。

    `migrate_enemy_bars_thresholds()` 就是补这个洞；这里钉死它的行为：
    旧默认值 → 换成新值；用户自调过 → 保留不动；已是当前 schema → 不碰文件。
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

#: 当前（v2.1.3）包内默认值：双侧有界。
NEW_MAX_W = 64
NEW_MIN_H = 78
#: v2.1.2 及以前的默认值（只有下界 / 上界单侧）——必须被覆盖。
OLD_MAX_W = 90
OLD_MIN_H = 70
#: 迁移写入的版本标记。
SCHEMA = 1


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
        self.tmp = tempfile.mkdtemp(prefix="marker_mig_")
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

    def _seed(self, home_eb, bundle_eb=None):
        bundle_eb = bundle_eb if bundle_eb is not None else {
            "marker_max_w": NEW_MAX_W,
            "marker_min_h": NEW_MIN_H,
            "_marker_schema": SCHEMA,
        }
        _write_json(os.path.join(self.bundle, "cv.json"),
                    {"enemy_bars": dict(bundle_eb)})
        _write_json(os.path.join(self.home, "cv.json"),
                    {"enemy_bars": dict(home_eb)})

    def _home_path(self):
        return os.path.join(self.home, "cv.json")

    def _home_eb(self):
        return _read_json(self._home_path())["enemy_bars"]


class TestMigrateMarkerThresholds(_Sandbox, unittest.TestCase):
    def test_old_thresholds_are_replaced(self):
        """部署侧现状（B 级实测）：marker_max_w=90、marker_min_h=70。"""
        self._seed({"marker_max_w": OLD_MAX_W, "marker_min_h": OLD_MIN_H})
        self.assertTrue(entry.migrate_enemy_bars_thresholds())
        eb = self._home_eb()
        self.assertEqual(eb["marker_max_w"], NEW_MAX_W)
        self.assertEqual(eb["marker_min_h"], NEW_MIN_H)
        self.assertEqual(eb["_marker_schema"], SCHEMA)

    def test_only_one_stale_key_is_replaced(self):
        """逐键独立判断：一个键旧、另一个键已被用户调过。"""
        self._seed({"marker_max_w": OLD_MAX_W, "marker_min_h": 96})
        self.assertTrue(entry.migrate_enemy_bars_thresholds())
        eb = self._home_eb()
        self.assertEqual(eb["marker_max_w"], NEW_MAX_W, "旧默认值没被覆盖")
        self.assertEqual(eb["marker_min_h"], 96, "用户自调的值被覆盖了")

    def test_customised_thresholds_are_kept(self):
        custom_w = 70
        custom_h = 84
        self._seed({"marker_max_w": custom_w, "marker_min_h": custom_h})
        self.assertTrue(entry.migrate_enemy_bars_thresholds())
        eb = self._home_eb()
        self.assertEqual(eb["marker_max_w"], custom_w,
                         "用户自调的上界被覆盖了")
        self.assertEqual(eb["marker_min_h"], custom_h)
        self.assertEqual(eb["_marker_schema"], SCHEMA,
                         "即使保留数值，也必须写入 schema 免得每次启动都重跑")

    def test_schema_added_by_merge_does_not_fake_a_migration(self):
        """`migrate_config()` 先跑会把 `_marker_schema` 当"新键"直接补进 HOME，
        于是 schema 说已升级、数值却还是 90/70 —— `migrate_scroll_calibration()`
        在 2026-11-15 21:28 正是这样踩过一次。判据必须是数值本身。"""
        self._seed({"marker_max_w": OLD_MAX_W,
                    "marker_min_h": OLD_MIN_H,
                    "_marker_schema": SCHEMA})   # 被 merge 假填的 schema
        self.assertTrue(entry.migrate_enemy_bars_thresholds())
        eb = self._home_eb()
        self.assertEqual(eb["marker_max_w"], NEW_MAX_W)
        self.assertEqual(eb["marker_min_h"], NEW_MIN_H)

    def test_already_migrated_is_a_noop(self):
        self._seed({"marker_max_w": NEW_MAX_W,
                    "marker_min_h": NEW_MIN_H,
                    "_marker_schema": SCHEMA})
        before = os.stat(self._home_path()).st_mtime_ns
        self.assertFalse(entry.migrate_enemy_bars_thresholds())
        self.assertEqual(os.stat(self._home_path()).st_mtime_ns, before,
                         "已经是当前 schema 却又写了文件")

    def test_float_spelling_counts_as_the_same_value(self):
        """JSON 里 90 与 90.0 是同一个门限，必须同样被判为"没改过"。"""
        self._seed({"marker_max_w": 90.0, "marker_min_h": 70.0})
        self.assertTrue(entry.migrate_enemy_bars_thresholds())
        eb = self._home_eb()
        self.assertEqual(eb["marker_max_w"], NEW_MAX_W)
        self.assertEqual(eb["marker_min_h"], NEW_MIN_H)

    def test_a_backup_file_is_left_behind(self):
        self._seed({"marker_max_w": OLD_MAX_W, "marker_min_h": OLD_MIN_H})
        self.assertTrue(entry.migrate_enemy_bars_thresholds())
        names = os.listdir(self.home)
        self.assertTrue(any(n.startswith("cv.json.bak-") for n in names),
                        "改配置前必须留备份，实际目录：%s" % names)

    def test_other_enemy_bars_keys_survive(self):
        """迁移只碰那两个门限，别的判据（含用户手写的注释键）一律不动。"""
        self._seed({"marker_max_w": OLD_MAX_W,
                    "marker_min_h": OLD_MIN_H,
                    "marker_dx_max": 130,
                    "marker_cx": [150, 358, 545],
                    "_marker_note": "用户手写注释"})
        entry.migrate_enemy_bars_thresholds()
        eb = self._home_eb()
        self.assertEqual(eb["marker_dx_max"], 130)
        self.assertEqual(eb["marker_cx"], [150, 358, 545])
        self.assertEqual(eb["_marker_note"], "用户手写注释")

    def test_missing_files_do_not_raise(self):
        # 连 cv.json 都没有（首次启动）→ 返回 False，不抛
        self.assertFalse(entry.migrate_enemy_bars_thresholds())

    def test_enemy_bars_block_absent_is_a_noop(self):
        _write_json(os.path.join(self.bundle, "cv.json"),
                    {"enemy_bars": {"marker_max_w": NEW_MAX_W}})
        _write_json(self._home_path(), {"other": 1})
        self.assertFalse(entry.migrate_enemy_bars_thresholds())


class TestRepoCvCarriesSchema(_Sandbox, unittest.TestCase):
    """包内 cv.json 必须带 schema 标记与当前门限，否则迁移永远判不出"已升级"。"""

    def test_shipped_cv_has_current_marker_schema(self):
        eb = _read_json(os.path.join(ROOT, "cv.json")).get("enemy_bars") or {}
        self.assertEqual(eb.get("_marker_schema"), SCHEMA)
        self.assertEqual(eb.get("marker_max_w"), NEW_MAX_W)
        self.assertEqual(eb.get("marker_min_h"), NEW_MIN_H)

    def test_shipped_defaults_match_cv(self):
        """`runner/enemy_bars.py` 的 DEFAULTS 与 cv.json 必须一致。

        两者漂移时，`load_config()` 用 cv 的值覆盖 DEFAULTS —— 单测读仓库 cv
        会绿，但用户手删 cv.json 后行为就变了，且迁移的"历史默认值"判断也会错。
        """
        sys.path.insert(0, os.path.join(ROOT, "runner"))
        import enemy_bars  # noqa: E402
        eb = _read_json(os.path.join(ROOT, "cv.json")).get("enemy_bars") or {}
        self.assertEqual(enemy_bars.DEFAULTS["marker_max_w"],
                         eb.get("marker_max_w"))
        self.assertEqual(enemy_bars.DEFAULTS["marker_min_h"],
                         eb.get("marker_min_h"))
        self.assertEqual(enemy_bars.DEFAULTS["marker_min_w"],
                         eb.get("marker_min_w"))
        self.assertEqual(enemy_bars.DEFAULTS["marker_max_h"],
                         eb.get("marker_max_h"))


if __name__ == "__main__":
    unittest.main()
