# -*- coding: utf-8 -*-
"""S2 收口需求：队伍指纹守卫（`runner/team_guard.py`）。

背景（2026-11-07 真机事故，用户指出）：助战列表默认停在弓阶 → 选了阿尔托莉雅
→ 三段手势"机械全部成功"但第 3 面剩 25,416 血打不完。**闸门 1/2/3 保证点对、
不乱点，但不保证队伍对。**

这里钉三件事：

1. 同一张队伍确认页 → 指纹必须 1.000 通过（不能误伤自己）；
2. 换掉任一格的从者 → 必须判失败，并点名是哪一格（不能"整体低分说不清"）；
3. 没有指纹 → 返回 None（**不阻塞**老关卡），且日志明确"未校验"。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures')
import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
TMP = os.path.join(ROOT, "tests", "_tmp", "team_guard")
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))
import team_guard as TG  # noqa: E402
import phase_detect as pd  # noqa: E402

TEAM_FRAME = os.path.join(FIXTURES, "team_confirm_live.png")


class TestCaptureAndCheck(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        # ★ 用**中文目录名**：cv2.imwrite 对中文路径会静默失败，这里专门覆盖
        self.qd = os.path.join(TMP, "大空洞")
        os.makedirs(self.qd, exist_ok=True)
        self.img = pd.load_frame(TEAM_FRAME)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_capture_then_check_same_frame(self):
        prof = TG.capture(self.img, self.qd, note="测试")
        self.assertEqual(sorted(prof["slots"]), ["1", "2", "3"])
        for k in ("1", "2", "3"):
            self.assertTrue(os.path.exists(os.path.join(self.qd,
                                                        prof["slots"][k])),
                            "槽位 %s 的裁剪图没落盘（中文路径写失败？）" % k)
        state, det = TG.check(self.img, self.qd)
        self.assertTrue(state, det)
        for k, sc in det["slots"].items():
            self.assertGreaterEqual(sc, 0.999, (k, sc))

    def test_wrong_servant_in_one_slot_is_caught(self):
        """把第 2 格换成第 3 格的画面 → 必须点名 slot 2 不通过。"""
        TG.capture(self.img, self.qd)
        bad = self.img.copy()
        (x1, y1, x2, y2) = TG.SLOT_BOXES["2"]
        (sx1, sy1, sx2, sy2) = TG.SLOT_BOXES["3"]
        bad[y1:y2, x1:x2] = self.img[sy1:sy2, sx1:sx2]
        state, det = TG.check(bad, self.qd)
        self.assertFalse(state, det)
        self.assertEqual([f["slot"] for f in det["failed"]], ["2"], det)
        self.assertIn("槽位2", TG.describe(state, det))

    def test_missing_profile_does_not_block(self):
        state, det = TG.check(self.img, self.qd)
        self.assertIsNone(state)
        self.assertIn("未保存队伍指纹", TG.describe(state, det))

    def test_corrupt_profile_does_not_block(self):
        with open(TG.profile_path(self.qd), "w", encoding="utf-8") as f:
            f.write("{ 这不是 json")
        state, _det = TG.check(self.img, self.qd)
        self.assertIsNone(state)

    def test_missing_slot_image_is_reported_not_crash(self):
        prof = TG.capture(self.img, self.qd)
        os.remove(os.path.join(self.qd, prof["slots"]["3"]))
        state, det = TG.check(self.img, self.qd)
        self.assertFalse(state)
        self.assertEqual([f["slot"] for f in det["failed"]], ["3"], det)

    def test_custom_min_score_is_respected(self):
        TG.capture(self.img, self.qd, min_score=0.99)
        with open(TG.profile_path(self.qd), encoding="utf-8") as f:
            prof = json.load(f)
        self.assertAlmostEqual(prof["min_score"], 0.99)


class TestIgnoredSlots(unittest.TestCase):
    """助战位（槽位 2）每次换助战都会变 → 必须能从指纹里排除。

    否则守卫逼着用户"每换一次助战就重存一次"，用户最后只会无脑重存，
    守卫等于没设。助战该由 support_ref.json（名字横幅 + 头像）去认。
    """

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        self.qd = os.path.join(TMP, "大空洞")
        os.makedirs(self.qd, exist_ok=True)
        self.img = pd.load_frame(TEAM_FRAME)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _swap_slot2(self):
        bad = self.img.copy()
        (x1, y1, x2, y2) = TG.SLOT_BOXES["2"]
        (sx1, sy1, sx2, sy2) = TG.SLOT_BOXES["3"]
        bad[y1:y2, x1:x2] = self.img[sy1:sy2, sx1:sx2]
        return bad

    def test_ignored_slot_is_not_saved(self):
        prof = TG.capture(self.img, self.qd, ignore=["2"])
        self.assertNotIn("2", prof["slots"])
        self.assertEqual(prof["ignore"], ["2"])
        self.assertFalse(os.path.exists(
            os.path.join(self.qd, "team_slot_2.png")))

    def test_swapping_support_slot_passes_when_ignored(self):
        TG.capture(self.img, self.qd, ignore=[2])       # 整数也要认
        state, det = TG.check(self._swap_slot2(), self.qd)
        self.assertTrue(state, det)
        self.assertIn("忽略槽位 2", TG.describe(state, det))
        self.assertEqual(det["ignored"], ["2"])

    def test_swapping_support_slot_fails_when_not_ignored(self):
        """不忽略时仍是失败——不能因为"能忽略"就把判据放松了。"""
        TG.capture(self.img, self.qd)
        state, det = TG.check(self._swap_slot2(), self.qd)
        self.assertFalse(state, det)
        self.assertEqual([f["slot"] for f in det["failed"]], ["2"], det)

    def test_other_slots_still_guarded_when_one_is_ignored(self):
        TG.capture(self.img, self.qd, ignore=["2"])
        bad = self.img.copy()
        (x1, y1, x2, y2) = TG.SLOT_BOXES["1"]
        w = x2 - x1
        (sx1, sy1, _sx2, sy2) = TG.SLOT_BOXES["3"]
        # 槽位框宽度不等（1=230, 3=210），按宽度贴，别整块赋值
        bad[y1:y2, x1:x2] = self.img[sy1:sy2, sx1 - (w - 210):sx1 + 210]
        state, det = TG.check(bad, self.qd)
        self.assertFalse(state, det)
        self.assertEqual([f["slot"] for f in det["failed"]], ["1"], det)

    def test_ignoring_everything_is_rejected(self):
        """全忽略 = 指纹形同虚设，宁可报错也不写一份"永远通过"的档案。"""
        with self.assertRaises(ValueError):
            TG.capture(self.img, self.qd, ignore=["1", "2", "3"])


class TestBattleLoopWiring(unittest.TestCase):
    """battle_loop._team_start 必须先过队伍指纹，不一致就一次点击都不发。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        self.qd = os.path.join(TMP, "q")
        os.makedirs(self.qd, exist_ok=True)
        self.img = pd.load_frame(TEAM_FRAME)
        TG.capture(self.img, self.qd)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _loop(self):
        import battle_loop as BL
        bl = BL.BattleLoop.__new__(BL.BattleLoop)
        bl.live = True
        bl.adb = type("A", (), {"taps": [], "tap": lambda s, x, y: s.taps.append((x, y)),
                                "keyevent": lambda s, k: None})()
        bl.km = BL.load_keymap()
        bl.outdir = os.path.join(TMP, "out")
        os.makedirs(bl.outdir, exist_ok=True)
        bl.log_cb = lambda m: None
        bl.stop_event = None
        bl.quest_dir = self.qd
        bl._sleep = lambda s: None
        bl._snap = lambda name: self.img
        bl._close_formation_restrict = lambda attempts=2: (True, True)
        return bl

    def test_team_start_blocks_on_mismatch(self):
        bl = self._loop()
        bad = self.img.copy()
        (x1, y1, x2, y2) = TG.SLOT_BOXES["2"]
        (sx1, sy1, sx2, sy2) = TG.SLOT_BOXES["3"]
        bad[y1:y2, x1:x2] = self.img[sy1:sy2, sx1:sx2]
        bl._snap = lambda name: bad
        ok = bl._team_start()
        self.assertFalse(ok)
        self.assertEqual(bl.adb.taps, [], "队伍不对却已经点了开始任务：%r"
                         % (bl.adb.taps,))
        self.assertIn("队伍", bl.summary)

    def test_team_start_passes_when_team_matches(self):
        bl = self._loop()
        ok = bl._team_start()
        self.assertTrue(ok)
        self.assertTrue(bl.adb.taps, "队伍一致却连开始任务都没点")


if __name__ == "__main__":
    unittest.main(verbosity=2)
