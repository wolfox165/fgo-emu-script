# -*- coding: utf-8 -*-
"""开始前检查必须认「已落盘的助战参照」（2026-11-14 修的真 bug）。

背景：`_support_select` 早就实现了"内存优先、磁盘兜底"（B1 2026-09-21：
存过一次就不必再存），但 `_preflight_battle_start` 在更早的位置只看内存
`get_support_ref()`，不认磁盘 ⇒ GUI 重启后磁盘上有 `support_ref.json` 也被拦，
报"参照为内存态，GUI 重启后需重新保存"。磁盘兜底那段代码永远执行不到。

这里钉两件事：
1. 关卡目录有参照 → 开战前检查通过，并打日志说明从哪载入的；
2. 关卡目录没有参照 → 仍然拦下（fail-closed，绝不盲点第一行）。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'anchors')
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import battle_loop as BL  # noqa: E402

QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")


class _Bare(object):
    """不跑 __init__（会连 adb），只装 preflight 需要的那几个属性。"""

    def __init__(self, quest_dir):
        self.logs = []
        self.bl = BL.BattleLoop.__new__(BL.BattleLoop)
        self.bl.live = True
        self.bl.quest_dir = quest_dir
        self.bl.summary = ""
        self.bl._log = self.logs.append
        # 截图打桩：返回 None → preflight 在画面分支前就放行（本测试只关心参照）
        self.bl._snap = lambda name: None

    def run(self):
        return self.bl._preflight_battle_start()


class TestSupportRefPreflight(unittest.TestCase):
    def setUp(self):
        BL.clear_support_ref()
        self.tmp = tempfile.mkdtemp(prefix="supref_")

    def tearDown(self):
        BL.clear_support_ref()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _copy_ref(self):
        src = os.path.join(QUEST, BL.SUPPORT_REF_JSON)
        if not os.path.exists(src):
            self.skipTest("仓库里没有%s（%s）" % (BL.SUPPORT_REF_JSON, QUEST))
        shutil.copy2(src, os.path.join(self.tmp, BL.SUPPORT_REF_JSON))

    def test_disk_ref_lets_preflight_pass(self):
        self._copy_ref()
        case = _Bare(self.tmp)
        self.assertTrue(case.run(), "磁盘有参照却仍被拦")
        self.assertTrue(any("已从关卡目录载入" in m for m in case.logs),
                        case.logs)
        self.assertIsNotNone(BL.get_support_ref())

    def test_missing_ref_still_blocks(self):
        case = _Bare(self.tmp)
        self.assertFalse(case.run())
        self.assertIn("未保存助战参照", case.bl.summary)
        self.assertIsNone(BL.get_support_ref())

    def test_dry_run_is_not_blocked_by_missing_ref(self):
        """演练不注入点击、不走助战匹配，不该被参照拦。"""
        case = _Bare(self.tmp)
        case.bl.live = False
        self.assertTrue(case.run())

    def test_quest_dir_absent_does_not_crash(self):
        case = _Bare(None)
        self.assertFalse(case.run())
        self.assertIn("未保存助战参照", case.bl.summary)


if __name__ == "__main__":
    unittest.main()
