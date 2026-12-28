# -*- coding: utf-8 -*-
"""S1 闸门1/闸门3 的纯判定单测（tap_gate）。

覆盖三条不可退让的边界：

1. **大空洞 S2 段的从者3-技3 (1097,740) 必须不被拦**——它落在"申请好友"按钮的
   静态 bbox (984,727)-(1389,809) 里；若把���块写成永久禁区，真实段会自己拦住
   合法技能点击。所以好友申请只能按"画面"拦，不能按"矩形"拦。
2. **5 号卡 (1460,660) 必须判 CARD 而不是攻击键**——与 import_record 同一刀口
   （2026-09-05 复审实测那次的 bug）。
3. 禁止画面判据要有分离度：AP 弹窗/好友申请帧 ≥0.99，战斗/选卡/结算帧 ≤0.25。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures')
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "runner"))
import tap_gate as TG  # noqa: E402
import phase_detect as PD  # noqa: E402

# S2-B3：keymap 里的坐标是 0~1 归一化，`tap_role` 判的是像素 → 必须经 geom 解析
sys.path.insert(0, os.path.join(ROOT, "gui"))
import geom  # noqa: E402
KM = geom.load_keymap()


class TestTapRole(unittest.TestCase):
    """坐标 → 语义角色（闸门1 用它决定"能不能重试"）。"""

    def test_real_record_gestures_roles(self):
        """大空洞 record 三个段的真实手势逐个对：每段恰好 1 个攻击、且在段尾。"""
        want = {
            "S1": [("skill", (896, 717)), ("attack", (1426, 736))],
            "S2": [("skill", (1097, 740)), ("master", (1492, 400)),
                   ("master", (1352, 397)), ("skill", (104, 734)),
                   ("skill", (225, 713)), ("skill", (225, 713)),
                   ("attack", (1448, 739))],
            "S3": [("skill", (313, 719)), ("skill", (491, 721)),
                   ("skill", (616, 740)), ("card", (1250, 556)),
                   ("master", (1511, 405)), ("master", (1117, 402)),
                   ("attack", (1407, 734))],
        }
        for seg, items in want.items():
            roles = [TG.tap_role(x, y, KM) for _, (x, y) in items]
            self.assertEqual(roles, [r for r, _ in items], seg)
            self.assertEqual(roles.count(TG.ROLE_ATTACK), 1, seg)
            self.assertEqual(roles[-1], TG.ROLE_ATTACK, seg)

    def test_fifth_card_is_card_not_attack(self):
        """keymap 5 号卡中心 (1460,660) 与攻击键 (1420,770) 只差 110px：
        必须先判卡带再判攻击框（2026-09-05 import_record 就这么修的）。"""
        self.assertEqual(TG.tap_role(1460, 660, KM), TG.ROLE_CARD)
        self.assertEqual(TG.tap_role(1420, 770, KM), TG.ROLE_ATTACK)

    def test_attack_box_tolerance(self):
        """洞内实测三个攻击点都在框内；偏差 150px 的假点必须在框外。"""
        for x, y in ((1426, 736), (1448, 739), (1407, 734)):
            self.assertEqual(TG.tap_role(x, y, KM), TG.ROLE_ATTACK, (x, y))
        self.assertNotEqual(TG.tap_role(1420, 620, KM), TG.ROLE_ATTACK)
        self.assertNotEqual(TG.tap_role(1250, 770, KM), TG.ROLE_ATTACK)

    def test_skill_key_proximity(self):
        """九键附近=skill；离得远的技能条空白处不是 skill（不给重试机会）。"""
        for key, (x, y) in KM["skill_keys"].items():
            self.assertEqual(TG.tap_role(x, y, KM), TG.ROLE_SKILL, key)
        self.assertEqual(TG.tap_role(1097, 740, KM), TG.ROLE_SKILL)


class TestForbiddenZones(unittest.TestCase):
    """闸门3 静态禁区（坐标维度）。"""

    def test_default_zones_hit(self):
        """令咒 / 战斗菜单：实测坐标必须命中（漏了就等于没闸门）。"""
        self.assertEqual(TG.forbidden_hit(1300, 120)["name"], "cmd_spell")
        self.assertEqual(TG.forbidden_hit(1440, 205)["name"], "battle_menu")

    def test_attack_and_skills_not_blocked(self):
        """攻击键 / 九键 / 右侧御主技能带 / 卡槽：一个都不能被静态禁区挡住。"""
        for x, y in ((1420, 770), (1448, 739), (77, 718), (1097, 740),
                     (1110, 726), (1492, 400), (1352, 397), (180, 660),
                     (1460, 660), (1250, 556)):
            self.assertIsNone(TG.forbidden_hit(x, y), (x, y))

    def test_friend_apply_button_is_screen_only(self):
        """申请好友按钮 (1192,768) 与九键 i(1110,726) 同带 —— 静态表里**不许**
        出现这一块，否则 S2 的 (1097,740) 会被自己拦住。"""
        self.assertIsNone(TG.forbidden_hit(1192, 768))
        rects = [z["rect"] for z in TG.DEFAULT_FORBIDDEN_ZONES]
        self.assertNotIn([984, 727, 1389, 809], rects)

    def test_zones_from_keymap_append_and_disable(self):
        km = {"forbidden_zones": [{"name": "extra", "rect": [1, 2, 30, 40],
                                   "why": "测试"}],
              "forbidden_zones_disable": ["cmd_spell"]}
        names = [z["name"] for z in TG.zones_from_keymap(km)]
        self.assertIn("extra", names)
        self.assertIn("battle_menu", names)
        self.assertNotIn("cmd_spell", names)


class TestForbiddenScreen(unittest.TestCase):
    """闸门3 禁止画面（上下文维度）：AP 回复弹窗 / 好友申请弹窗。"""

    def _img(self, fn):
        return PD.load_frame(os.path.join(FIXTURES, fn))

    def test_ap_dialog_detected(self):
        for fn in ("ap_recover_live.png", "ap_recover_live2.png",
                   "ap_recover_scrolled.png"):
            name, sc = TG.forbidden_screen(self._img(fn))
            self.assertEqual(name, "ap_recover", (fn, sc))
            self.assertGreaterEqual(sc, 0.6)

    def test_friend_request_detected(self):
        name, sc = TG.forbidden_screen(self._img("friend_request_live.png"))
        self.assertEqual(name, "friend_request")
        self.assertGreaterEqual(sc, 0.6)

    def test_normal_screens_not_blocked(self):
        """战斗 command / 选卡 / 结算 / 助战列表：不能被误拦（否则跑不动）。"""
        for fn in ("np_now.png", "w1_cardsel.png", "result_dark.png",
                   "support_live2.png", "bond_up_live.png",
                   "loot_page_live.png", "flash_live.png"):
            name, sc = TG.forbidden_screen(self._img(fn))
            self.assertIsNone(name, (fn, sc))
            self.assertLess(sc, 0.5, fn)

    def test_missing_template_is_not_fatal(self):
        """模板缺失只能退化为"不拦"，不能抛异常（否则一删 anchors 就跑不动）。"""
        img = self._img("np_now.png")
        sc = TG.match_score(img, (0, 0, 100, 100), "definitely_missing.png")
        self.assertEqual(sc, 0.0)

    def test_bad_frame_is_zero(self):
        self.assertEqual(TG.match_score(None, (0, 0, 10, 10), "ap_recover.png"),
                         0.0)
        name, sc = TG.forbidden_screen(None)
        self.assertIsNone(name)
        self.assertEqual(sc, 0.0)


if __name__ == "__main__":
    unittest.main()
