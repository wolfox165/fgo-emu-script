# -*- coding: utf-8 -*-
"""关卡墓碑：删掉的关卡不许在下次启动被 seed 从包内补回来。

为什么值得一组测试（2026-11-16 用户实测暴露）：
    发行包带 `quests/`（`DATA_DIRS` 里有它），而 `entry.seed_data()` 只做
    "HOME 缺了就从包内写回"。于是**包内自带的关卡一删就复活**——用户在 GUI 里
    删掉 `大空洞`，`archive/quest-deleted/` 里明明有归档，下次启动它又回来了。
    只有"从来不在包里"的关卡（自己新建的）才删得掉。

    修法是把删除意图**记下来**：`delete_quest()` 写墓碑
    `<root>/../data/deleted_quests.json`，`seed_data()` 读到就跳过该关的所有文件。
    这里钉死四件事：
      1. 删除 → 墓碑里有一条，且记住归档路径；
      2. 墓碑里的名字，seed 一个文件都不补（别的关不受影响）；
      3. 恢复 → 搬回目录 + 清墓碑，恢复后 seed 又能正常补；
      4. 各种残缺（墓碑损坏 / 归档被挪走 / 目标已存在）不能炸，只能明确报错。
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
for p in (ROOT, os.path.join(ROOT, "gui"), os.path.join(ROOT, "package")):
    if p not in sys.path:
        sys.path.insert(0, p)

import quest_config as QC  # noqa: E402
import entry  # noqa: E402

DSL = '{"name": "%s", "turns": []}\n'


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _read_json(path):
    with io.open(path, encoding="utf-8") as f:
        return json.load(f)


class _TmpRoot(object):
    """mixin：造一个隔离的 <tmp>/quests 根，墓碑落在 <tmp>/data/。

    继承 object 而不是 TestCase —— `tests/test_test_integrity.py` 要求每个
    TestCase 子类至少有一个 `test_` 方法，纯装配用 mixin 不受这条管。
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tomb_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = os.path.join(self.tmp, "quests")
        os.makedirs(self.root)
        self.tomb = os.path.join(self.tmp, "data", "deleted_quests.json")

    def make_quest(self, name):
        qd = os.path.join(self.root, name)
        _write(os.path.join(qd, "battle.dsl.json"), DSL % name)
        return qd


class TestDeleteWritesTombstone(_TmpRoot, unittest.TestCase):
    def test_delete_records_tombstone_and_archive(self):
        self.make_quest("甲关")
        dst = QC.delete_quest("甲关", root=self.root)
        self.assertTrue(os.path.isdir(dst), "归档目录应当存在")
        self.assertFalse(os.path.isdir(os.path.join(self.root, "甲关")))
        rec = _read_json(self.tomb)
        self.assertEqual(rec["version"], 1)
        ent = rec["quests"]["甲关"]
        self.assertEqual(ent["archive_path"], dst)
        self.assertTrue(ent["deleted_utc"])

    def test_tombstone_location_is_data_beside_quests(self):
        """打包态要靠这条路径被 entry 读到：<root>/../data/deleted_quests.json。"""
        self.assertEqual(os.path.normcase(QC.deleted_file(self.root)),
                         os.path.normcase(self.tomb))

    def test_deleted_names_and_is_deleted(self):
        self.make_quest("甲关")
        self.make_quest("乙关")
        QC.delete_quest("甲关", root=self.root)
        self.assertEqual(QC.deleted_names(self.root), ["甲关"])
        self.assertTrue(QC.is_deleted("甲关", self.root))
        self.assertFalse(QC.is_deleted("乙关", self.root))

    def test_hard_delete_also_marks(self):
        """to_archive=False 也要登记：否则包内关卡"删了还会回来"。"""
        self.make_quest("丙关")
        self.assertIsNone(QC.delete_quest("丙关", root=self.root,
                                          to_archive=False))
        self.assertTrue(QC.is_deleted("丙关", self.root))
        self.assertIsNone(_read_json(self.tomb)["quests"]["丙关"]["archive_path"])

    def test_missing_quest_raises(self):
        with self.assertRaises(ValueError):
            QC.delete_quest("不存在", root=self.root)
        self.assertFalse(os.path.exists(self.tomb), "失败不该留下墓碑")


class TestRestore(_TmpRoot, unittest.TestCase):
    def test_restore_moves_back_and_clears_tombstone(self):
        self.make_quest("甲关")
        QC.delete_quest("甲关", root=self.root)
        dst = QC.restore_quest("甲关", root=self.root)
        self.assertTrue(os.path.isfile(os.path.join(dst, "battle.dsl.json")))
        self.assertFalse(QC.is_deleted("甲关", self.root))
        self.assertEqual(_read_json(self.tomb)["quests"], {})

    def test_restore_without_tombstone_raises(self):
        self.make_quest("甲关")
        with self.assertRaises(ValueError):
            QC.restore_quest("甲关", root=self.root)

    def test_restore_when_target_exists_raises(self):
        self.make_quest("甲关")
        QC.delete_quest("甲关", root=self.root)
        self.make_quest("甲关")          # 用户手动重建了同名关卡
        with self.assertRaises(ValueError):
            QC.restore_quest("甲关", root=self.root)

    def test_restore_when_archive_gone_raises(self):
        """归档被手动挪走时明确报错 —— 不猜、不扫全盘（会搬错关卡）。"""
        self.make_quest("甲关")
        dst = QC.delete_quest("甲关", root=self.root)
        shutil.rmtree(dst)
        with self.assertRaises(ValueError):
            QC.restore_quest("甲关", root=self.root)
        self.assertTrue(QC.is_deleted("甲关", self.root), "失败不该清墓碑")

    def test_hard_deleted_quest_cannot_be_restored(self):
        self.make_quest("丁关")
        QC.delete_quest("丁关", root=self.root, to_archive=False)
        with self.assertRaises(ValueError):
            QC.restore_quest("丁关", root=self.root)


class TestTombstoneIsRobust(_TmpRoot, unittest.TestCase):
    def test_corrupt_tombstone_is_treated_as_empty(self):
        _write(self.tomb, "{ 这不是 json")
        self.assertEqual(QC.deleted_names(self.root), [])
        self.assertFalse(QC.is_deleted("甲关", self.root))

    def test_wrong_shape_is_treated_as_empty(self):
        _write(self.tomb, '{"version": 1, "quests": ["甲关"]}')
        self.assertEqual(QC.deleted_names(self.root), [])

    def test_missing_file_is_treated_as_empty(self):
        self.assertEqual(QC.deleted_names(self.root), [])

    def test_unmark_missing_returns_false(self):
        self.assertFalse(QC.unmark_deleted("甲关", self.root))


class _SeedSandbox(object):
    """mixin：把 entry 的 BUNDLE/HOME 指到临时目录。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tomb_seed_")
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

    def bundle_quest(self, name):
        _write(os.path.join(self.bundle, "quests", name, "battle.dsl.json"),
               DSL % name)

    def home_quest(self, name):
        return os.path.join(self.home, "quests", name, "battle.dsl.json")

    def mark(self, name):
        _write(os.path.join(self.home, "data", "deleted_quests.json"),
               json.dumps({"version": 1,
                           "quests": {name: {"deleted_utc": "2026-11-16T00:00:00",
                                             "archive_path": None}}},
                          ensure_ascii=False))


class TestSeedSkipsTombstonedQuests(_SeedSandbox, unittest.TestCase):
    def test_tombstoned_quest_is_not_seeded(self):
        self.bundle_quest("甲关")
        self.bundle_quest("乙关")
        self.mark("甲关")
        entry.seed_data()
        self.assertFalse(os.path.exists(self.home_quest("甲关")),
                         "墓碑里的关卡不该被补回来")
        self.assertTrue(os.path.exists(self.home_quest("乙关")),
                        "别的关卡必须照常 seed")

    def test_without_tombstone_quest_is_seeded(self):
        self.bundle_quest("甲关")
        entry.seed_data()
        self.assertTrue(os.path.exists(self.home_quest("甲关")))

    def test_seed_still_works_with_corrupt_tombstone(self):
        self.bundle_quest("甲关")
        _write(os.path.join(self.home, "data", "deleted_quests.json"), "坏的")
        entry.seed_data()
        self.assertTrue(os.path.exists(self.home_quest("甲关")),
                        "墓碑坏了应退化到旧行为，而不是一个都不补")

    def test_restored_quest_is_seeded_again(self):
        """清墓碑后，删掉的文件必须能被 seed 重新补齐。"""
        self.bundle_quest("甲关")
        self.mark("甲关")
        entry.seed_data()
        self.assertFalse(os.path.exists(self.home_quest("甲关")))
        os.remove(os.path.join(self.home, "data", "deleted_quests.json"))
        entry.seed_data()
        self.assertTrue(os.path.exists(self.home_quest("甲关")))


class TestQuestOfRel(unittest.TestCase):
    def test_only_paths_under_quests_count(self):
        self.assertEqual(entry._quest_of_rel("quests/甲关/battle.dsl.json"), "甲关")
        self.assertIsNone(entry._quest_of_rel("quests/甲关"), "关卡目录本身不算")
        self.assertIsNone(entry._quest_of_rel("skills/t1.json"))
        self.assertIsNone(entry._quest_of_rel("gui/keymap.json"))


if __name__ == "__main__":
    unittest.main()
