# -*- coding: utf-8 -*-
"""A2（2026-09-21）：exe 版路径映射回归测试。

背景（现场 Bug）
    package/entry.py 的 patch_paths() 用 wrap1() 包装"接路径的叶子函数"，
    但 wrap1 **只映射第一个位置参数**；它同时被用来包 os.rename / os.replace
    与 shutil.copy/copy2/copyfile/copytree/move —— 于是：

        os.replace(HOME\\x.json.tmp, <_MEIPASS>\\quests\\新关\\x.json)

    目的地仍在 _MEIPASS（PyInstaller 临时解包目录）。对"运行时新建的关卡"
    该目录不存在 → FileNotFoundError(2, '系统找不到指定的路径。')：
      · exe 版「导入 record」全失败
        （残留 package/dist/quests/剑冠武藏/record_store/剑冠剑r五宝.json.tmp）
      · exe 版「新建关卡」半途崩溃
        （package/dist/runner/out/_crash_main_20260921_133947.log、
          残留 package/dist/quests/剑冠武藏/quest.json.tmp）
    对"安装包内已有的关卡"更隐蔽：替换会成功但文件被搬进 _MEIPASS，
    进程退出即随临时目录消失（界面当下正常、重启后数据没了）。

本测试只跑离线（无需模拟器）。分两层：
  1. TestWrapMapping      —— 纯单元：wrap1 映射 1 个参数、wrap2 映射 2 个参数。
  2. TestFrozenPathMap    —— 子进程里伪造 frozen（sys.frozen/_MEIPASS/
     sys.executable）后真正跑 entry.patch_paths()，再走
     create_quest → import_many → save_template（纹章 PNG）。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "package"))

import entry  # noqa: E402


# --------------------------------------------------------------- 1. 单元层
class TestWrapMapping(unittest.TestCase):
    """"第一个参数被映射、第二个被漏掉"这件事本身要有一条常驻断言。"""

    def setUp(self):
        self.bundle = os.path.normcase(os.path.normpath(
            os.path.join(tempfile.gettempdir(), "_emu_bundle_unit")))
        self.home = os.path.normcase(os.path.normpath(
            os.path.join(tempfile.gettempdir(), "_emu_home_unit")))
        self._old_pre = entry._PRE
        entry._PRE = {"bundle": self.bundle, "home": self.home}

    def tearDown(self):
        entry._PRE = self._old_pre

    def _record(self):
        calls = []

        def fake(*a, **kw):
            calls.append((a, kw))
            return "ok"
        return fake, calls

    def test_wrap1_maps_only_first_arg(self):
        fake, calls = self._record()
        entry.wrap1(fake)(self.bundle + r"\quests\a\x.json")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0][0], self.home + r"\quests\a\x.json")

    def test_wrap2_maps_both_args(self):
        fake, calls = self._record()
        entry.wrap2(fake)(self.bundle + r"\quests\a\x.json.tmp",
                          self.bundle + r"\quests\a\x.json")
        self.assertEqual(len(calls), 1)
        src, dst = calls[0][0]
        self.assertEqual(src, self.home + r"\quests\a\x.json.tmp")
        # ★这就是旧实现漏掉的一半：dst 必须也被映射
        self.assertEqual(dst, self.home + r"\quests\a\x.json")

    def test_wrap2_keeps_kwargs_and_extra_args(self):
        fake, calls = self._record()
        entry.wrap2(fake)(self.bundle + r"\quests\a", self.bundle + r"\quests\b",
                          True, foo="bar")
        (src, dst, extra), kw = calls[0]
        self.assertEqual((src, dst, extra), (self.home + r"\quests\a",
                                             self.home + r"\quests\b", True))
        self.assertEqual(kw, {"foo": "bar"})

    def test_non_bundle_paths_untouched(self):
        """HOME 侧/其它盘符路径不得被改写（幂等，防自递归改错）。"""
        fake, calls = self._record()
        entry.wrap2(fake)(r"<LDPlayer-root>\LDPlayer14\vms\a.record",
                          self.home + r"\quests\a\x.json")
        src, dst = calls[0][0]
        self.assertEqual(src, r"<LDPlayer-root>\LDPlayer14\vms\a.record")
        self.assertEqual(dst, self.home + r"\quests\a\x.json")


# --------------------------------------------------- 2. 冻结态端到端（子进程）
CHILD_SRC = r'''
import json, os, sys
EMU = os.environ["EMU_ROOT"]
BUNDLE = os.environ["BUNDLE_ROOT"]
HOME = os.environ["HOME_ROOT"]
REC = os.environ["RECORD_PATH"]
for p in (os.path.join(EMU, "package"), os.path.join(EMU, "runner"),
          os.path.join(EMU, "gui")):
    sys.path.insert(0, p)

# 伪造 PyInstaller 冻结态（必须在 import entry 之前，entry 在导入期算常量）
sys.frozen = True
sys._MEIPASS = BUNDLE
sys.executable = os.path.join(HOME, "Emu-Script-test.exe")

import entry
assert entry.FROZEN, "FROZEN 未生效"
assert os.path.normcase(entry.BUNDLE) == os.path.normcase(BUNDLE), entry.BUNDLE
if os.environ.get("EMU_PATHTEST_BUGGY") == "1":
    # ★反向对照用：把 wrap2 换回 wrap1（= 修复前的行为，只映射第一个参数）。
    # patch_paths 在调用时按模块全局解析 wrap2，故这里赋值即可还原旧行为。
    entry.wrap2 = entry.wrap1
entry.setup_io()
assert os.path.normcase(entry.resolve_home()) == os.path.normcase(HOME)
entry.patch_paths()

import quest_config as QC
import import_record as IR
import quest_emblem as QE
import numpy as np

qroot_bundle = os.path.join(BUNDLE, "quests")
qroot_home = os.path.join(HOME, "quests")
stem = os.path.splitext(os.path.basename(REC))[0]

def check(cond, msg):
    if not cond:
        print("CHILD_FAIL: " + msg)
        raise SystemExit(3)

def raw_exists(p):
    """**绕过映射**的精确定位：patch_paths 生效后 os.stat/listdir/os.path.exists
    全部被映射（BUNDLE 路径会被改写成 HOME 路径再查询），所以"文件究竟落在
    BUNDLE 还是 HOME"根本无法用 os.path 判断 —— 临时清空 _PRE 才是真相探针。"""
    saved = entry._PRE
    entry._PRE = {}
    try:
        return os.path.exists(p)
    finally:
        entry._PRE = saved

# —— 场景 A：运行时新建关卡（用户现场：13:39 建「剑冠武藏」崩溃）
QC.create_quest("新关卡A", root=qroot_bundle)
qa_home = os.path.join(qroot_home, "新关卡A")
for rel in (QC.PROFILE_NAME, "battle.dsl.json", "plan.ir.json"):
    # 2026-12-04：新关默认建 DSL（plan.json 不再写）——
    # 这三份都得落到 HOME，落进 MEI 就是退出即丢。
    check(os.path.isfile(os.path.join(qa_home, rel)),
          "新建关卡的 %s 没落到 HOME" % rel)
check(os.path.isdir(os.path.join(qa_home, "record_store")),
      "新建关卡的 record_store 缺失")

# —— 场景 B：record 导入（用户现场：18:51 导入失败）
IR.import_many([REC], os.path.join(qroot_bundle, "新关卡A", "record_store"),
               preview=False)
store_home = os.path.join(qa_home, "record_store", stem + ".json")
check(os.path.isfile(store_home), "段库 JSON 没落到 HOME: " + store_home)
with open(store_home, "r", encoding="utf-8") as f:
    data = json.load(f)
check(bool(data.get("segments")), "段库没解析出任何战斗段")
check(os.path.isfile(os.path.join(qa_home, "record_store",
                                  stem + "_preview.txt")), "预览文件缺失")

# —— 场景 C：包内"已有"的关卡（旧实现在这里会**静默写进 _MEIPASS**）
os.makedirs(os.path.join(qroot_bundle, "旧关卡", "record_store"))
os.makedirs(os.path.join(qroot_home, "旧关卡", "record_store"), exist_ok=True)
IR.import_many([REC], os.path.join(qroot_bundle, "旧关卡", "record_store"),
               preview=False)
check(os.path.isfile(os.path.join(qroot_home, "旧关卡", "record_store",
                                  stem + ".json")),
      "既有关卡的段库没落到 HOME")
check(not raw_exists(os.path.join(qroot_bundle, "旧关卡", "record_store",
                                  stem + ".json")),
      "段库被写进了 BUNDLE（_MEIPASS）：退出即丢")

# —— 场景 D：纹章模板 PNG（ndarray.tofile 绕过映射的 A3 回归）
img = np.zeros((900, 1600, 3), dtype=np.uint8)
img[300:360, 200:280] = 200
QE.save_template(os.path.join(qroot_bundle, "新关卡A"), "t1", img, 240, 330)
check(os.path.isfile(os.path.join(qa_home, "emblems", "t1.png")),
      "纹章模板 PNG 没落到 HOME")
check(not raw_exists(os.path.join(qroot_bundle, "新关卡A", "emblems",
                                  "t1.png")),
      "纹章模板 PNG 被写进了 BUNDLE（_MEIPASS）")

# —— 反向断言：BUNDLE 侧新建关卡目录根本不该出现
check(not raw_exists(os.path.join(qroot_bundle, "新关卡A")),
      "BUNDLE 下出现了新建关卡目录，说明映射没生效")
# —— 场景 E：删除关卡写墓碑（2026-11-16 现场：v2.0.5 打包态删了关卡，
#    墓碑却落进 _MEIPASS/data/，退出即丢 → 下次启动 seed 把关卡补回来）
QC.delete_quest("旧关卡", root=qroot_bundle)
check(not raw_exists(os.path.join(qroot_home, "旧关卡")),
      "删除后关卡目录还留在 HOME")
check(not raw_exists(os.path.join(qroot_bundle, "旧关卡")),
      "删除没有真正搬走 BUNDLE 侧的关卡目录")
tomb_home = os.path.join(HOME, "data", "deleted_quests.json")
check(raw_exists(tomb_home), "墓碑没落到 HOME/data：%s" % tomb_home)
check(not raw_exists(os.path.join(BUNDLE, "data", "deleted_quests.json")),
      "墓碑被写进了 BUNDLE（_MEIPASS）：退出即丢 → 下次启动关卡复活")
with open(tomb_home, "r", encoding="utf-8") as f:
    tomb = json.load(f)
check("旧关卡" in (tomb.get("quests") or {}), "墓碑里没有旧关卡")
check(bool((tomb["quests"]["旧关卡"] or {}).get("archive_path")),
      "墓碑没记 archive_path（恢复按钮会失效）")

print("CHILD_OK")
'''


class TestFrozenPathMap(unittest.TestCase):
    """在子进程里跑真正的 patch_paths()，避免污染本进程的 os/shutil/builtins。"""

    def _run_child(self, buggy=False):
        with tempfile.TemporaryDirectory(prefix="emu_pathmap_") as base:
            bundle = os.path.join(base, "MEI")
            home = os.path.join(base, "dist")
            os.makedirs(os.path.join(bundle, "quests"))
            os.makedirs(home)
            rec = os.path.join(base, "attack.record")
            with open(rec, "w", encoding="utf-8") as f:
                json.dump({
                    "recordInfo": {"resolutionWidth": 1600,
                                   "resolutionHeight": 900},
                    "operations": [
                        # (1400,700) 落 ATK 域 → 恰好 1 个战斗段
                        {"timing": 1000, "operationId": "PutMultiTouch",
                         "points": [{"id": 1, "x": 1400 * 12, "y": 700 * 12,
                                     "state": 1}]},
                        {"timing": 1100, "operationId": "PutMultiTouch",
                         "points": [{"id": 1, "x": 1400 * 12, "y": 700 * 12,
                                     "state": 0}]},
                    ]}, f, ensure_ascii=False)
            env = dict(os.environ)
            env.update({"EMU_ROOT": ROOT, "BUNDLE_ROOT": bundle,
                        "HOME_ROOT": home, "RECORD_PATH": rec,
                        "PYTHONUTF8": "1"})
            if buggy:
                env["EMU_PATHTEST_BUGGY"] = "1"
            proc = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", CHILD_SRC],
                capture_output=True, text=True, env=env, timeout=180)
            return proc, (proc.stdout or "") + (proc.stderr or "")

    def test_frozen_quest_and_record_write_land_in_home(self):
        proc, out = self._run_child()
        self.assertIn("CHILD_OK", out, "冻结态端到端失败：\n" + out)
        self.assertEqual(proc.returncode, 0, out)

    def test_regression_actually_catches_the_bug(self):
        """★反向对照：把 wrap2 换回 wrap1（修复前的行为）时，上面的用例必须变红。

        没有这条，"回归测试"就可能退化成"永远绿的摆设"——将来有人把
        `wrap2` 改回 `wrap1`、或把某个双参数 API 从 wrap2 名单里删掉时，
        必须有一条测试立刻失败，而不是静默回到"新建关卡崩 / 静默丢数据"。
        """
        proc, out = self._run_child(buggy=True)
        self.assertNotIn("CHILD_OK", out,
                         "旧行为（wrap1 单参数）竟然通过了端到端用例：\n" + out)
        self.assertNotEqual(proc.returncode, 0, out)
        # 报错形态也要对得上现场：新建关卡的原子写撞上 _MEIPASS 不存在的目录
        merged = out.replace("\\\\", "\\")
        self.assertTrue(
            ("FileNotFoundError" in merged) or ("CHILD_FAIL" in merged),
            "反向对照的失败形态不是预期的路径缺失：\n" + out[:2000])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    unittest.main()
