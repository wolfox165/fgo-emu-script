# -*- coding: utf-8 -*-
"""NAS 快照备份（runner/backup_quests.py）的行为测试。

真正跑 NAS 是人工动作（慢、依赖网络、依赖用户机器），这里只钉住"逻辑对不对"：
采集范围、dry-run 不写盘、成品 zip 可读且带 MANIFEST、旧快照剪枝、目标不可写要炸。
"""
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, os.path.join(ROOT, "runner")):
    if p not in sys.path:
        sys.path.insert(0, p)

import backup_quests as B  # noqa: E402


def _write(path, text="x\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


class _Tree(object):
    """mixin：造一对隔离的 repo/home 目录。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bk_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = os.path.join(self.tmp, "repo")
        self.home = os.path.join(self.tmp, "home")
        self.dest = os.path.join(self.tmp, "dest")
        _write(os.path.join(self.repo, "quests", "甲关", "battle.dsl.json"))
        os.makedirs(os.path.join(self.repo, "quests", "甲关", "__pycache__"))
        _write(os.path.join(self.repo, "quests", "甲关", "__pycache__",
                            "junk.pyc"))
        _write(os.path.join(self.repo, "skills", "t1.json"))
        for rel in B.CONFIG_FILES:
            _write(os.path.join(self.repo, rel.replace("/", os.sep)), "{}")
        _write(os.path.join(self.home, "quests", "弓冠借提妈",
                            "support_ref.json"), "{}")
        _write(os.path.join(self.home, "skills", "t2.json"))


class TestCollect(_Tree, unittest.TestCase):
    def test_both_sides_are_collected(self):
        entries, missing = B.collect(self.repo, self.home)
        names = [n for _, n in entries]
        self.assertIn("repo/quests/甲关/battle.dsl.json", names)
        self.assertIn("home/quests/弓冠借提妈/support_ref.json", names)
        self.assertIn("repo/skills/t1.json", names)
        self.assertIn("repo/gui/keymap.json", names)
        self.assertEqual(missing, [])

    def test_pycache_and_pyc_are_skipped(self):
        entries, _ = B.collect(self.repo, self.home)
        joined = " ".join(n for _, n in entries)
        self.assertNotIn("__pycache__", joined)
        self.assertNotIn(".pyc", joined)

    def test_missing_sources_are_reported_not_fatal(self):
        shutil.rmtree(self.home)
        entries, missing = B.collect(self.repo, self.home)
        self.assertTrue(entries)
        self.assertTrue(any("home" in m for m in missing))


class TestBackup(_Tree, unittest.TestCase):
    def test_dry_run_writes_nothing(self):
        path, n, size = B.backup(self.dest, self.repo, self.home, dry_run=True)
        self.assertIsNone(path)
        self.assertGreater(n, 0)
        self.assertEqual(size, 0)
        self.assertFalse(os.path.exists(self.dest))

    def test_backup_creates_readable_zip_with_manifest(self):
        path, n, size = B.backup(self.dest, self.repo, self.home)
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(os.path.basename(path).startswith(B.PREFIX))
        self.assertTrue(path.endswith(".zip"))
        self.assertGreater(size, 0)
        with zipfile.ZipFile(path) as zf:
            self.assertIsNone(zf.testzip())
            names = zf.namelist()
            self.assertIn("MANIFEST.txt", names)
            self.assertIn("repo/quests/甲关/battle.dsl.json", names)
            body = zf.read("MANIFEST.txt").decode("utf-8")
        self.assertIn("文件数：%d" % n, body)
        self.assertIn("repo/quests/甲关", body)

    def test_no_part_file_left_behind(self):
        path, _, _ = B.backup(self.dest, self.repo, self.home)
        left = [x for x in os.listdir(self.dest) if x.endswith(".part")]
        self.assertEqual(left, [])

    def test_keep_prunes_old_snapshots(self):
        for old in ("20200101-000000", "20200102-000000"):
            _write(os.path.join(self.dest, "%s%s.zip" % (B.PREFIX, old)), "old")
        B.backup(self.dest, self.repo, self.home, keep=2)
        left = sorted(x for x in os.listdir(self.dest) if x.endswith(".zip"))
        self.assertEqual(len(left), 2, "keep=2 应只留最近两份")
        self.assertNotIn("%s20200101-000000.zip" % B.PREFIX, left)

    def test_unwritable_dest_raises(self):
        bad = os.path.join(self.tmp, "notadir")
        _write(bad, "我是个文件不是目录")
        with self.assertRaises(SystemExit):
            B.backup(bad, self.repo, self.home)

    def test_nothing_to_back_up_raises(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        with self.assertRaises(SystemExit):
            B.backup(self.dest, empty, empty)


class TestMain(unittest.TestCase):
    def test_main_returns_zero_on_success(self):
        tmp = tempfile.mkdtemp(prefix="bkm_")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        repo = os.path.join(tmp, "repo")
        _write(os.path.join(repo, "quests", "甲关", "battle.dsl.json"))
        rc = B.main(["--dest", os.path.join(tmp, "dest"), "--repo", repo,
                     "--home", os.path.join(tmp, "nohome")])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
