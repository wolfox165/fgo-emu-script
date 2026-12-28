# -*- coding: utf-8 -*-
"""显示口径 = 落盘口径（2026-09-21，v1.27.3）。

背景：exe 版工程常量按 `<_MEIPASS>/…` 算，真正落盘由 `package/entry.py` 的
patch_paths 映射到 exe 同目录。旧日志直接打原串，于是出现
    `已保存: …\\_MEI0000523c2\\quests\\剑冠武藏\\plan.json`
    `已删除关卡 test → …\\_MEI…\\archive\\quest-deleted\\test-…`
这类**看着像数据被丢进临时目录**的行——v1.27.2 那个路径映射 bug 因此极难被肉眼
发现（实测文件好好落在 exe 旁边）。

修法是 `gui/quest_config.display_path()` 镜像 `entry._map_path()`。**两处实现一旦
分叉，日志又会说谎**，所以本文件把它们逐字节钉在一起：任何一侧改了映射规则
（白名单前缀、runner 下只有 out/ 是数据、前缀匹配/大小写口径）而另一侧没跟，测试立刻红。
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "package"))

import entry          # noqa: E402  （package/entry.py，非冻结态可安全导入）
import quest_config as QC  # noqa: E402


class TestDisplayPathMatchesEntryMapPath(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="emu_disp_")
        base = self._tmp.name
        self.bundle = os.path.join(base, "MEI")
        self.home = os.path.join(base, "dist")
        os.makedirs(self.bundle)
        os.makedirs(self.home)
        # 伪造冻结态：display_path 看 sys.frozen/_MEIPASS/EMU_HOME_DIR
        self._saved = (getattr(sys, "frozen", None), getattr(sys, "_MEIPASS", None),
                       os.environ.get("EMU_HOME_DIR"), entry._PRE)
        sys.frozen = True
        sys._MEIPASS = self.bundle
        os.environ["EMU_HOME_DIR"] = self.home
        # entry 侧：手工算好同一对根（它平时由 patch_paths 在冻结态设置）
        entry._PRE = {"bundle": entry._norm_abs(self.bundle),
                      "home": entry._norm_abs(self.home)}

    def tearDown(self):
        frozen, meipass, home_env, pre = self._saved
        # 用例可能自己删过 sys.frozen（开发态恒等用例），故先 hasattr 再删
        if frozen is None:
            if hasattr(sys, "frozen"):
                del sys.frozen
        else:
            sys.frozen = frozen
        if meipass is None:
            if hasattr(sys, "_MEIPASS"):
                del sys._MEIPASS
        else:
            sys._MEIPASS = meipass
        if home_env is None:
            os.environ.pop("EMU_HOME_DIR", None)
        else:
            os.environ["EMU_HOME_DIR"] = home_env
        entry._PRE = pre
        self._tmp.cleanup()

    def _cases(self):
        b = self.bundle
        return [
            # 白名单前缀：必须映射，且两侧结果逐字节一致
            os.path.join(b, "quests", "剑冠武藏", "plan.json"),
            os.path.join(b, "quests", "剑冠武藏", "record_store", "a.json"),
            os.path.join(b, "archive", "quest-deleted", "test-20260921_210326"),
            os.path.join(b, "anchors", "attack_disc.png"),
            os.path.join(b, "gui", "keymap.json"),
            os.path.join(b, "work", "某关_cardsel_20260921.png"),
            # runner：只有 out/ 是数据，源码不映射
            os.path.join(b, "runner", "out", "loop_20260921_210438", "_preflight.png"),
            os.path.join(b, "runner", "plan_runner.py"),
            # 非白名单 / 非 BUNDLE / 相对路径：两侧都应原样返回
            os.path.join(b, "package", "entry.py"),
            os.path.join(b, "tests", "fixtures", "x.png"),
            r"<LDPlayer-root>\LDPlayer14\vms\operationRecords\a.record",
            os.path.join(self.home, "quests", "剑冠武藏", "plan.json"),
            "quests\\relative\\plan.json",
            "",
            None,
        ]

    def test_identical_to_entry_map_path(self):
        for p in self._cases():
            got = QC.display_path(p)
            want = entry._map_path(p) if p else p
            self.assertEqual(
                got, want,
                "display_path 与 entry._map_path 分叉（日志会说谎）：\n  p=%r\n"
                "  display=%r\n  entry  =%r" % (p, got, want))

    def test_new_quest_path_really_points_into_home(self):
        """用户现场那条日志：新建关卡的 plan.json 必须显示在 HOME 下。"""
        p = os.path.join(self.bundle, "quests", "剑冠武藏", "plan.json")
        shown = QC.display_path(p)
        self.assertTrue(os.path.normcase(shown).startswith(
            os.path.normcase(self.home)), shown)
        self.assertNotIn("MEI", shown.replace(self.home, ""))

    def test_dev_mode_is_identity(self):
        """开发态（未冻结）恒等返回——日志与落盘都在工程根，不该被改写。"""
        del sys.frozen
        p = os.path.join(self.bundle, "quests", "x", "plan.json")
        self.assertEqual(QC.display_path(p), p)

    def test_never_raises_on_weird_input(self):
        for p in (123, b"bytes", object(), "", None):
            self.assertIs(QC.display_path(p) if p not in ("", None) else p,
                          p if p in ("", None) else QC.display_path(p))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    unittest.main()
