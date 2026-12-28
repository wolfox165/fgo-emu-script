# -*- coding: utf-8 -*-
"""battle_loop 离线单测：AP 不足"行动力回复"弹窗检测与处理（真实现场帧回归）。

2026-09-01 23:21 实机：AP 不足弹窗在"连续出击"后、助战列表前弹出，
其 2 条行带会骗过 _is_support_screen → 必须先检测处理再进助战匹配。
现场帧 = work/ap_recover_live.png（脚本曾把它当助战列表滚动/刷新，rc=6）。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'anchors', 'gui/support_templates')
import json
import os
import sys
import unittest
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))

from phase_detect import load_frame  # noqa: E402
import battle_loop as BL  # noqa: E402

AP_FRAME = os.path.join(FIXTURES, "ap_recover_live.png")
BATTLE_FRAME = os.path.join(FIXTURES, "w1_cardsel.png")
# 助战选择 v3 回归帧（2026-09-02 实机）：ref帧=用户想要的"第一行"（迷悠miyo）；
# other帧=另一随机排列列表（再无话说/LICE/吾主...再临）——两帧无相同好友。
SUPPORT_REF_FRAME = os.path.join(FIXTURES, "support_ref_live.png")
SUPPORT_OTHER_FRAME = os.path.join(FIXTURES, "support_live2.png")
# 2026-09-05 13:33 现场（loop_20260905_132758）：刷新点错 → "设定选择顺序"弹窗
SUPPORT_REFRESH_FRAME = os.path.join(FIXTURES, "support_refresh_live.png")
SORT_DIALOG_FRAME = os.path.join(FIXTURES, "sort_dialog_live.png")
# 2026-09-05 20:28 现场（loop_20260905_202401）：点「列表更新」后新增确认弹窗
CONFIRM_FRAME = os.path.join(FIXTURES, "list_update_confirm_live.png")
# 2026-09-05 20:44 现场（gui_log_20260905_203927）：目标第一行名字条"深条白字+
# 金色符号"，与 20:23 参照帧（同一个人，浅条黑字）样式不一致 → 匹配 0.00
SUPPORT_SPECIAL_FRAME = os.path.join(FIXTURES, "support_special_live.png")
SUPPORT_NOAH_REF_FRAME = os.path.join(FIXTURES, "support_noah_ref_live.png")
# 2026-09-08 现场（gui_log_20260908_072932 07:34:52）：参照行（杀生院祈荒→光之
# 高扬斯卡娅）随列表刷新已从本页消失；行3（烏→特斯卡特利波卡）在 v2 宽窗下
# IoU=0.66 假阳性被点击 → 选错助战 → 第2循环固定段卡死 rc=2。
SUPPORT_0908_REF_FRAME = os.path.join(FIXTURES, "support_frame_0908_ref.png")
SUPPORT_0908_PAGE_FRAME = os.path.join(FIXTURES, "support_check_0908_page.png")
# 2026-09-21 现场（quest=剑冠武藏，用户报"助战匹配上了却找错人"）：
#   REF   = 140234 帧第 1 行御主名「水银」（= 用户要借的那位好友）
#   PAGE  = 140625 帧当前页（「绾红绫」/「虾仁炒面」/「超级无语」）——目标不在本页。
# 旧 v3 判据在该页以 **名字 IoU 0.592 / 头像 0.357** 命中第 1 行并点错人；
# v4 必须无匹配（见 test_scan_rejects_20260921_wrong_person_live）。
SUPPORT_20260921_REF_FRAME = os.path.join(FIXTURES,
                                          "support_20260921_ref_row1.png")
SUPPORT_20260921_PAGE_FRAME = os.path.join(FIXTURES,
                                           "support_20260921_page_wrong.png")
# 真机实拍（2026-09-21 用户在助战界面时采）：三行御主名 = 单字「澡」/
# 「咕哒子酱」/「阿撒托丝」，用于"页内选行"与"单字名"两处边界回归。
SUPPORT_ONSCREEN_FRAME = os.path.join(FIXTURES,
                                      "support_20260921_onscreen.png")
# 2026-09-08 22:50 现场（骑冠诺亚/冠位战斗）：队伍确认界面弹出『编制限制』弹窗
# （"在本关卡中，只有 [骑兵] 职阶 可以编队。"，仅一个『关闭』按钮）。
FORMATION_RESTRICT_FRAME = os.path.join(FIXTURES, "formation_restrict_live.png")
# 2026-09-09 00:06 现场（骑冠诺亚/冠位战斗）：战斗结束后"获得的战利品"结算页
# （点击战利品可查看详细信息 + 『下一步』）——战利品卡行带骗过 _is_support_screen
# （row_bands [(287,447),(464,605)]）→ 结算流程误判"已到助战列表"提前返回 →
# 3 轮重试后 rc=6 卡死。
LOOT_PAGE_FRAME = os.path.join(FIXTURES, "loot_page_live.png")
# 2026-09-18 现场（用户报"结算后弹出非好友的处置界面"）：非好友助战结算后的
# 『是否向提供支援的玩家 发送好友申请?』界面——左下『结束』(亮, (412,767)) /
# 右下『申请好友』(本例为灰禁用态, 中心≈(1192,768)；红字"对方收到的好友申请数
# 已达上限")。通用序列主推进键 (1389,798) 正压在『申请好友』上 → 必须专用拦下。
FRIEND_REQUEST_FRAME = os.path.join(FIXTURES, "friend_request_live.png")
# 2026-09-13 真机二次采集（用户当时停在 AP 补充界面 → 借机标定四档果实）：
# AP_FRAME2=AP 弹窗首屏（另一实例，持有数不同）；AP_SCROLLED_FRAME=拖滚动条到底后
# （白银/青铜/赤铜三行可见，用于青铜行标定与滚动定位回归）。
AP_FRAME2 = os.path.join(FIXTURES, "ap_recover_live2.png")
AP_SCROLLED_FRAME = os.path.join(FIXTURES, "ap_recover_scrolled.png")


class FakeAdb:
    def __init__(self):
        self.taps = []
        self.keys = []
        self.swipes = []

    def tap(self, x, y):
        self.taps.append((int(x), int(y)))

    def keyevent(self, code):
        self.keys.append(int(code))

    def swipe(self, x1, y1, x2, y2, ms=200):
        self.swipes.append((int(x1), int(y1), int(x2), int(y2)))


def make_loop():
    bl = BL.BattleLoop.__new__(BL.BattleLoop)
    bl.live = True
    bl.adb = FakeAdb()
    bl.km = BL.load_keymap()
    bl.support_cfg = {}
    bl.outdir = os.path.join(ROOT, "tests", "_tmp", "bl")
    os.makedirs(bl.outdir, exist_ok=True)
    bl.logs = []                      # 断言日志文案用（2026-11-15）
    bl.log_cb = bl.logs.append
    bl.stop_event = None
    bl._sleep = lambda s: None        # 加速（测试不真等）
    bl._snap = lambda name: None      # 默认不复检
    return bl


class TestApDialog(unittest.TestCase):
    """AP 弹窗：严格标题带判定 + 条件式确认步（2026-09-02 实机修正）。"""

    def test_is_ap_dialog_strict_separation(self):
        """回归：旧 ap_dialog 模板对助战列表假阳性 0.500-0.518（21:39 rc=7 根因）；
        新标题带模板 弹窗=1.0 / 助战列表≤0.21。"""
        bl = make_loop()
        self.assertTrue(bl._is_ap_dialog(load_frame(AP_FRAME)))
        self.assertFalse(bl._is_ap_dialog(load_frame(SUPPORT_REF_FRAME)))
        self.assertFalse(bl._is_ap_dialog(load_frame(SUPPORT_OTHER_FRAME)))
        self.assertFalse(bl._is_ap_dialog(load_frame(BATTLE_FRAME)))

    def test_ap_dialog_immediate_consume_no_confirm(self):
        """2026-09-02 实机：点黄金果实行后直接生效（无确认步）→ 不得再点决定
        （旧盲点 (1056,708) 会把助战列表第2行当决定点掉 = 选错助战）。"""
        bl = make_loop()
        img = load_frame(AP_FRAME)
        support = load_frame(SUPPORT_REF_FRAME)
        frames = [support, support]
        bl._snap = lambda name: frames.pop(0) if frames else None
        ok = bl._handle_ap_dialog(img)
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(745, 400)])

    def test_ap_dialog_with_confirm_step(self):
        bl = make_loop()
        img = load_frame(AP_FRAME)
        frames = [img, load_frame(SUPPORT_REF_FRAME),
                  load_frame(SUPPORT_REF_FRAME)]
        bl._snap = lambda name: frames.pop(0) if frames else None
        ok = bl._handle_ap_dialog(img)
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(745, 400), (1056, 708)])

    def test_ap_dialog_still_there_fails_after_rechecks(self):
        bl = make_loop()
        img = load_frame(AP_FRAME)
        frames = [img] * 6
        bl._snap = lambda name: frames.pop(0) if frames else None
        ok = bl._handle_ap_dialog(img)
        self.assertFalse(ok)          # 3 次复检仍在 → 人工接管
        self.assertEqual(bl.adb.taps, [(745, 400), (1056, 708)])

    def test_no_ap_dialog_on_battle_frame(self):
        bl = make_loop()
        img = load_frame(BATTLE_FRAME)
        self.assertFalse(bl._is_ap_dialog(img))
        ok = bl._handle_ap_dialog(img)
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [])


class TestApAppleSelection(unittest.TestCase):
    """需求 B（2026-09-13 用户提出）：AP 恢复道具可选（金/银/铜/青铜/不使用）。

    现场帧 tests/fixtures/ap_recover_live.png 实测：弹窗列表 =
    圣晶石(y≈225) / 黄金果实(y≈400) / 白银果实(y≈578)，行距≈178px（可滚动）。
    安全核心：**绝不点圣晶石** —— 点击前必须命中该档位"名称文本带"模板
    （anchors/ap_name_<key>.png，实测正确行 1.000 / 其它行 ≤0.546，阈值 0.75），
    且行 y 不得高于黄金果实行 - AP_STONE_MARGIN(100)。"""

    def _frames(self, n=6):
        """_handle_ap_dialog(img) 的 img 由调用方给出（AP 帧），
        故 _snap 序列只需要"点击之后"的帧（助战列表=弹窗已关闭）。"""
        sup = load_frame(SUPPORT_REF_FRAME)
        return [sup] * n

    def test_apple_default_is_gold_and_keeps_old_coordinate(self):
        """未指定档位 → gold，且仍点既有已实跑坐标 (745,400)（旧计划零影响）。"""
        bl = make_loop()
        self.assertEqual(bl._apple_key(), "gold")
        frames = self._frames()
        bl._snap = lambda name: frames.pop(0) if frames else None
        ok = bl._handle_ap_dialog(load_frame(AP_FRAME))
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(745, 400)])

    def test_apple_silver_taps_silver_row(self):
        """档位=silver → 点白银果实行 (745,578)（名称带模板校验通过）。"""
        bl = make_loop()
        bl.apple = "silver"
        self.assertEqual(bl._apple_key(), "silver")
        frames = self._frames()
        bl._snap = lambda name: frames.pop(0) if frames else None
        ok = bl._handle_ap_dialog(load_frame(AP_FRAME))
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(745, 578)])

    def test_apple_off_waits_for_human(self):
        """档位=off（不使用任何道具）→ 不点任何东西，停止交人工。"""
        bl = make_loop()
        bl.apple = "off"
        ok = bl._handle_ap_dialog(load_frame(AP_FRAME))
        self.assertFalse(ok)
        self.assertEqual(bl.adb.taps, [])

    def test_apple_uncalibrated_stops_without_blind_tap(self):
        """档位**无名称带模板**（如换 UI 后模板未补）→ 明确停止，绝不盲点。
        2026-09-13 起四档模板齐备（青铜/赤铜已真机标定），故用 keymap 覆盖模拟缺失。"""
        bl = make_loop()
        bl.apple = "copper"
        bl.km["loop"]["ap_name_tpl"]["copper"] = "不存在_ap_name_copper.png"
        self.assertIsNone(bl._ap_name_tpl("copper"))
        ok = bl._handle_ap_dialog(load_frame(AP_FRAME))
        self.assertFalse(ok)
        self.assertEqual(bl.adb.taps, [])

    def test_apple_name_template_guard_rejects_wrong_row(self):
        """把 silver 的名称模板冒充 gold（坐标指到圣晶石行）→ 守门拒绝，不点击。"""
        bl = make_loop()
        tpl = bl._ap_name_tpl("silver")
        self.assertIsNotNone(tpl)
        img = load_frame(AP_FRAME)
        # gold 行（y=400）用 silver 模板校验 → 不命中
        self.assertLess(bl._ap_name_score(img, 400, tpl), BL.AP_NAME_TH)
        # silver 行（y=578）→ 命中
        self.assertGreaterEqual(bl._ap_name_score(img, 578, tpl), BL.AP_NAME_TH)

    def test_no_tap_lands_on_stone_row(self):
        """安全断言：任何档位的点击都不得落在圣晶石行（y < 黄金果实行 - 余量）。"""
        bl = make_loop()
        gold_y = bl._ap_items_cfg()["gold"][1]
        for key in ("gold", "silver"):
            bl.apple = key
            frames = self._frames()
            bl._snap = lambda name: frames.pop(0) if frames else None
            bl._handle_ap_dialog(load_frame(AP_FRAME))
        for _x, y in bl.adb.taps:
            self.assertGreater(y, gold_y - BL.AP_STONE_MARGIN)

    def test_ap_dialog_second_live_instance(self):
        """2026-09-13 真机二次采集（另一 UI 实例，持有数不同）：AP 弹窗判定与
        结算归属不变；gold/silver 行坐标在第二实例上仍命中（模板跨实例稳定）。"""
        bl = make_loop()
        img = load_frame(AP_FRAME2)
        self.assertTrue(bl._is_ap_dialog(img))
        self.assertEqual(bl._settlement_state(img), "ap")
        self.assertGreaterEqual(bl._ap_locate(img, "gold")[2], 0.95)
        self.assertGreaterEqual(bl._ap_locate(img, "silver")[2], 0.95)
        self.assertEqual(bl._ap_locate(img, "gold")[:2], (745, 400))
        self.assertEqual(bl._ap_locate(img, "silver")[:2], (745, 578))

    def test_ap_name_templates_four_way_separation(self):
        """四档名称带模板交叉矩阵（真机 41 组分实测）：正确行 ≥0.97 / 错行 <0.85。
        这是"绝不点错道具"的量化守门——青铜↔赤铜名称仅一字之差，交叉分最高 0.785，
        故阈值必须 0.85（旧值 0.75 会被错行骗过）。"""
        bl = make_loop()
        top = load_frame(AP_FRAME)
        top2 = load_frame(AP_FRAME2)
        scr = load_frame(AP_SCROLLED_FRAME)
        # (标签, 帧, 行中心)
        rows = [("top/圣晶石", top, 225), ("top/黄金", top, 400),
                ("top/白银", top, 578), ("top2/黄金", top2, 400),
                ("top2/白银", top2, 578), ("scr/白银", scr, 208),
                ("scr/青铜", scr, 393), ("scr/赤铜", scr, 577)]
        own = {"gold": ("top/黄金", "top2/黄金"),
               "silver": ("top/白银", "top2/白银", "scr/白银"),
               "bronze": ("scr/青铜",), "copper": ("scr/赤铜",)}
        for key, own_labels in own.items():
            tpl = bl._ap_name_tpl(key)
            self.assertIsNotNone(tpl, key)
            for label, img, cy in rows:
                sc = bl._ap_name_score(img, cy, tpl)
                if label in own_labels:
                    self.assertGreaterEqual(sc, 0.97, (key, label, sc))
                else:
                    self.assertLess(sc, BL.AP_NAME_TH, (key, label, sc))

    def test_apple_bronze_scrolls_then_taps_located_row(self):
        """青铜果实不在首屏 → 先拖滚动条（不再用列表区滑动，防误消耗），
        再靠名称带模板定位点击（坐标随滚动变化，故 ap_items.bronze=None）。"""
        bl = make_loop()
        bl.apple = "bronze"
        top = load_frame(AP_FRAME2)          # 首屏：无青铜行
        scr = load_frame(AP_SCROLLED_FRAME)  # 滚到底：白银/青铜/赤铜
        sup = load_frame(SUPPORT_REF_FRAME)  # 点掉果实后弹窗关闭
        # 第 1 次 _snap=滚动后的列表；其后=弹窗已关闭（复检）
        frames = [scr, sup, sup, sup, sup]
        bl._snap = lambda name: frames.pop(0) if frames else sup
        self.assertIsNone(bl._ap_locate(top, "bronze"))
        ok = bl._handle_ap_dialog(top)
        self.assertTrue(ok)
        self.assertEqual(len(bl.adb.swipes), 1)
        self.assertEqual(bl.adb.swipes[0], (1288, 300, 1288, 560))
        self.assertEqual(len(bl.adb.taps), 1)
        tx, ty = bl.adb.taps[0]
        self.assertEqual(tx, 610)            # 名称文本中心（模板定位）
        self.assertLess(abs(ty - 393), 6)    # 青铜行（实测 393）

    def test_apple_copper_locate_on_scrolled_frame(self):
        bl = make_loop()
        loc = bl._ap_locate(load_frame(AP_SCROLLED_FRAME), "copper")
        self.assertIsNotNone(loc)
        self.assertLess(abs(loc[1] - 577), 6)
        self.assertGreaterEqual(loc[2], 0.95)

    def test_apple_key_from_keymap_and_plan(self):
        """档位优先级：BattleLoop.apple（含 plan.loop.apple）→ keymap.loop.ap_apple。"""
        bl = make_loop()
        self.assertEqual(bl._apple_key(), "gold")           # keymap 默认
        bl.apple = "bronze"
        self.assertEqual(bl._apple_key(), "bronze")
        bl.apple = "非法档位"
        self.assertEqual(bl._apple_key(), "gold")           # 非法值回落 gold

    def test_apple_from_plan_loop(self):
        """plan.loop.apple（GUI 保存）→ BattleLoop.apple 自动解析。"""
        bl = BL.BattleLoop({"loop": {"count": 1, "apple": "silver"}},
                           live=False, adb=FakeAdb())
        self.assertEqual(bl.apple, "silver")
        self.assertEqual(bl._apple_key(), "silver")

    def test_plan_apple_roundtrip(self):
        """plan.json 的 loop.apple 经 save_plan/load_plan 往返不丢（GUI 保存链路）。"""
        import strategy
        d = os.path.join(ROOT, "tests", "_tmp", "apple_plan")
        os.makedirs(d, exist_ok=True)
        plan = {"plan_version": 1, "sequence": [],
                "loop": {"count": 2, "interval_s": 9, "apple": "bronze"}}
        strategy.save_plan(d, plan)
        back = strategy.load_plan(d)
        self.assertEqual(back["loop"]["apple"], "bronze")


class TestSettlementGeneric(unittest.TestCase):
    """需求 A（2026-09-13 用户提出）：结算期"额外画面"通用处置。

    用户要求：满羁绊/羁绊礼装/掉落礼装/额外掉落列表/战利品页等画面都只需
    "点确认/点任意处/点左上角返回"，且不消耗资源 → 用一套通用循环推进，
    不再逐画面写模板分支。安全边界：AP 弹窗（唯一消耗资源）必须先判且专用处理；
    defeat/战斗界面一律不点；未知面板"整轮无反应"2 轮即停止（人工接管）。"""

    def _panel(self, bright=0):
        """自定义未知面板帧（顶部带一块可变亮块，用于制造"有反应"）。"""
        img = np.zeros((900, 1600, 3), dtype=np.uint8)
        if bright:
            img[100:300, 100:400] = 255
        return img

    def _repeat_frame(self):
        """连续出击弹窗帧（把弹窗模板贴到检测区域）。"""
        canvas = np.zeros((900, 1600, 3), dtype=np.uint8)
        tpl = load_frame(BL.REPEAT_BTN_TPL)
        h, w = tpl.shape[:2]
        canvas[620:620 + h, 850:850 + w] = tpl
        return canvas

    def test_is_support_screen_rejects_ap_dialog(self):
        """#1 根因回归：AP 弹窗行带与助战列表同构 → 旧判据 True（误报已到助战）→
        新判据必须 False；真助战列表帧判定不受影响。"""
        bl = make_loop()
        self.assertFalse(bl._is_support_screen(load_frame(AP_FRAME)))
        self.assertFalse(bl._is_support_screen(load_frame(LOOT_PAGE_FRAME)))
        for p in (SUPPORT_REF_FRAME, SUPPORT_OTHER_FRAME, SUPPORT_0908_REF_FRAME,
                  SUPPORT_0908_PAGE_FRAME, SUPPORT_REFRESH_FRAME,
                  SUPPORT_SPECIAL_FRAME, SUPPORT_NOAH_REF_FRAME):
            self.assertTrue(bl._is_support_screen(load_frame(p)), p)

    def test_settlement_state_order_ap_before_support(self):
        """判定顺序写死：AP 弹窗命中时归属 "ap"（不得被当作 support）。"""
        bl = make_loop()
        self.assertEqual(bl._settlement_state(load_frame(AP_FRAME)), "ap")
        self.assertEqual(bl._settlement_state(load_frame(SUPPORT_REF_FRAME)),
                         "support")
        self.assertEqual(bl._settlement_state(load_frame(LOOT_PAGE_FRAME)),
                         "loot")
        self.assertEqual(bl._settlement_state(load_frame(BATTLE_FRAME)),
                         "battle")

    def test_finish_result_flow_handles_ap_dialog_not_support(self):
        """#1 现场复现：AP 弹窗帧进入结算流程 → 必须使用果实推进（点 745,400），
        而不是旧行为"检测到助战列表"提前返回（实测 3 轮空转 rc=6）。"""
        bl = make_loop()
        ap = load_frame(AP_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        frames = [ap, sup, sup, sup, sup]
        bl._snap = lambda name: frames.pop(0) if frames else sup
        ok = bl._finish_result_flow(timeout_s=5)
        self.assertTrue(ok)
        self.assertIn((745, 400), bl.adb.taps)

    def test_generic_taps_advance_on_reaction(self):
        """有反应 → 回到序列第 1 项（点完第一项后画面已变，下一次仍从第 1 项起）。"""
        bl = make_loop()
        repeat = self._repeat_frame()
        frames = [self._panel(0), self._panel(1), self._panel(1)]
        bl._snap = lambda name: frames.pop(0) if frames else repeat
        with mock.patch.object(BL.pd, "classify",
                               return_value=("other", {"bright_frac": 0.1})):
            ok = bl._finish_result_flow(timeout_s=5)
        self.assertTrue(ok)
        # 每次"有反应"都回到序列第 1 项：两次点击都是 (1389,798)，
        # 且从未推进到第 2 项 (800,810)（无 reset 时第二次会点 800,810）
        self.assertEqual(bl.adb.taps, [(1389, 798), (1389, 798)])
        self.assertNotIn((800, 810), bl.adb.taps)

    def test_generic_taps_switch_point_then_stop(self):
        """无反应 → 依次换点（主推进→确定→任意点→左上返回），连续 2 轮无进展
        → 停止（人工接管），不再无限盲点。"""
        bl = make_loop()
        stat = self._panel(0)
        bl._snap = lambda name: stat
        with mock.patch.object(BL.pd, "classify",
                               return_value=("other", {"bright_frac": 0.1})):
            ok = bl._finish_result_flow(timeout_s=30)
        self.assertFalse(ok)
        self.assertEqual(bl.adb.taps[:4], [(1389, 798), (800, 810),
                                           (800, 450), (52, 39)])
        self.assertGreaterEqual(len(bl.adb.taps), 8)       # 两轮（2×4 点）
        self.assertEqual(bl.adb.keys, [])                  # 非模态面板不发 BACK

    def test_generic_taps_from_keymap(self):
        """keymap.loop.settlement_generic_taps 可覆盖（去重保序）。"""
        bl = make_loop()
        bl.km["loop"]["settlement_generic_taps"] = [[11, 22], [11, 22], [33, 44]]
        self.assertEqual(bl._settlement_generic_seq(), [(11, 22), (33, 44)])
        bl.km["loop"]["settlement_generic_taps"] = []
        self.assertEqual(bl._settlement_generic_seq(), [])

    def test_settlement_back_at_most_once_per_battle(self):
        """修 #8（2026-09-13）：BACK 预算是**整场结算 1 次**（旧实现每轮各 1 次
        → 最多 3 次），与 README/铁律"最多发一次 BACK"一致。"""
        bl = make_loop()
        bl._snap = lambda name: TestSettlementGeneric._panel(self)
        bl._repeat_dialog = lambda: False          # 永远等不到连续出击
        with mock.patch.object(BL.pd, "classify",
                               return_value=("overlay", {"bright_frac": 0.2})):
            ok, msg = bl._settlement_and_repeat()
        self.assertFalse(ok)
        self.assertEqual(bl.adb.keys, [4], "整场结算 BACK 最多一次")

    def test_settlement_fail_reason_reported(self):
        """失败原因数据化：_finish_result_flow 返回 False 时必须给出具体原因
        （旧实现统一报"结算流程发现战斗界面"，AP 失败/无进展也被误报为战斗界面）。"""
        bl = make_loop()
        bl._snap = lambda name: load_frame(AP_FRAME)     # AP 弹窗无法处理
        bl.apple = "off"
        bl._repeat_dialog = lambda: False
        ok, msg = bl._settlement_and_repeat()
        self.assertFalse(ok)
        self.assertIn("行动力回复弹窗", msg)
        self.assertNotIn("战斗界面", msg)

    def test_team_start_consumes_ap_check_result(self):
        """修 #7：开始任务后 AP 弹窗处理失败 → 必须明确停止（不再静默吞掉后由
        _await_battle_enter 报"30s 未进入战斗"误导排查）。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        bl = make_loop()
        bl._close_formation_restrict = lambda attempts=2: (False, True)
        bl.apple = "off"                                 # AP 弹窗处理必失败
        bl.km["loop"]["ap_apple"] = "off"
        frames = [load_frame(AP_FRAME)] * 4
        bl._snap = lambda name: frames.pop(0) if frames else load_frame(AP_FRAME)
        ok = bl._team_start()
        self.assertFalse(ok)
        self.assertIn("未消除", bl.summary)

    def test_formation_restrict_dismissed_in_settlement(self):
        """结算期撞到『编制限制』弹窗 → 点关闭推进（通用机制覆盖的已知画面之一）。"""
        bl = make_loop()
        dlg = load_frame(FORMATION_RESTRICT_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        # 第1帧=_finish_result_flow 判定；第2帧=_close_formation_restrict 检测（点击）；
        # 其后=复检已关闭 + 助战列表
        frames = [dlg, dlg, sup, sup, sup, sup, sup]
        bl._snap = lambda name: frames.pop(0) if frames else sup
        ok = bl._finish_result_flow(timeout_s=5)
        self.assertTrue(ok)
        self.assertIn((800, 749), bl.adb.taps)             # 编制限制-关闭

    def test_handle_ap_now_recovers_then_proceeds(self):
        bl = make_loop()
        img = load_frame(AP_FRAME)
        support = load_frame(SUPPORT_REF_FRAME)
        frames = [img, support, support]
        bl._snap = lambda name: frames.pop(0) if frames else None
        ok = bl._handle_ap_now()
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(745, 400)])

    def test_handle_ap_now_no_dialog_passes(self):
        bl = make_loop()
        img = load_frame(BATTLE_FRAME)
        frames = [img]
        bl._snap = lambda name: frames.pop(0) if frames else None
        ok = bl._handle_ap_now()
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [])


class TestSupportRef(unittest.TestCase):
    """助战选择 v3（2026-09-02 用户设计：内存单参照 + 名字判别）。"""

    def setUp(self):
        BL.clear_support_ref()

    def tearDown(self):
        BL.clear_support_ref()

    def test_support_cfg_relative_paths_resolved(self):
        """C10（2026-09-07）：loop_support.json 改存相对路径（相对 gui/）——
        工程移动/克隆不再失效；load_support_cfg 解析为绝对。旧绝对路径兼容。"""
        cfg = BL.BattleLoop.__new__(BL.BattleLoop).load_support_cfg()
        self.assertIsNotNone(cfg)
        for k in ("portrait", "ce", "name"):
            v = cfg.get(k)
            self.assertTrue(os.path.isabs(v), "%s 应为绝对路径: %r" % (k, v))
            self.assertTrue(os.path.exists(v), "%s 不存在: %s" % (k, v))

    def test_save_ref_top_row_and_match_itself(self):
        img = load_frame(SUPPORT_REF_FRAME)
        ok, msg = BL.save_support_ref(img)
        self.assertTrue(ok, msg)
        ref = BL.get_support_ref()
        self.assertIsNotNone(ref)
        bl = make_loop()
        hit = bl._scan_support_page(img, ref)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], 1)            # 第一行命中
        self.assertGreater(hit[2], 0.9)        # 名字 IoU ≈ 1.0

    def test_scan_rejects_different_list(self):
        """参照=迷悠miyo 帧；扫描另一随机排列列表（不同好友）→ 必须无匹配。"""
        img = load_frame(SUPPORT_REF_FRAME)
        BL.save_support_ref(img)
        other = load_frame(SUPPORT_OTHER_FRAME)
        bl = make_loop()
        self.assertIsNone(bl._scan_support_page(other, BL.get_support_ref()))

    def test_scan_self_page_hits_0908(self):
        """2026-09-08 参照帧自扫：行1 命中（名字窗收紧后自比仍 1.0）。"""
        BL.save_support_ref(load_frame(SUPPORT_0908_REF_FRAME))
        bl = make_loop()
        hit = bl._scan_support_page(load_frame(SUPPORT_0908_REF_FRAME),
                                    BL.get_support_ref())
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], 1)
        self.assertGreater(hit[2], 0.9)

    def test_scan_rejects_ref_absent_page_0908(self):
        """2026-09-08 现场回归（误选根因）：参照行不在本页（列表刷新整体更换）
        → 必须无匹配，绝不"近似命中"（v2 宽窗下行3 IoU 0.66 假阳性点错助战）。
        v3 名字窗实测该页各行 IoU ≤0.30 + 头像门 全拒。"""
        BL.save_support_ref(load_frame(SUPPORT_0908_REF_FRAME))
        bl = make_loop()
        page = load_frame(SUPPORT_0908_PAGE_FRAME)
        self.assertIsNone(bl._scan_support_page(page, BL.get_support_ref()))

    def test_portrait_gate_rejects_name_match_wrong_servant(self):
        """头像否决门（2026-09-08）：名字窗与参照相同（1.0）但头像被换成异从者
        （实测 0.27 < SUP_PORT_MIN 0.30）→ 该行必须被剔除，不得因名字过线而命中。
        构造：参照帧行1 头像区贴入今日误选页行1（迦摩）头像。"""
        ref_img = load_frame(SUPPORT_0908_REF_FRAME)
        BL.save_support_ref(ref_img)
        bl = make_loop()
        bands = bl._row_bands(ref_img)
        y0, y1 = bands[0]
        ph = min(BL.SUP_PORT_DY[1], ref_img.shape[0] - y0)
        other = load_frame(SUPPORT_0908_PAGE_FRAME)
        ob = bl._row_bands(other)
        oy0, oy1 = ob[0]
        oph = min(BL.SUP_PORT_DY[1], other.shape[0] - oy0)
        h = min(ph, oph)
        frame = ref_img.copy()
        frame[y0:y0 + h, BL.SUP_PORT_X[0]:BL.SUP_PORT_X[1]] = \
            other[oy0:oy0 + h, BL.SUP_PORT_X[0]:BL.SUP_PORT_X[1]]
        self.assertIsNone(bl._scan_support_page(frame, BL.get_support_ref()))

    def test_scan_style_variant_row_hits(self):
        """§36 硬正样本不退化（v4 加强）：诺亚参照（浅条黑字）vs 异样式帧
        （深条白字+金符号）——v4 名字窗+位移搜索实测 IoU 0.915 / CC 0.951
        （v3 零位移只有 0.742），且必须 ≥ v4 门槛，否则会退回 §36 的
        "反复刷新 rc=6"老问题。"""
        BL.save_support_ref(load_frame(SUPPORT_NOAH_REF_FRAME))
        bl = make_loop()
        hit = bl._scan_support_page(load_frame(SUPPORT_SPECIAL_FRAME),
                                    BL.get_support_ref())
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], 1)
        self.assertGreaterEqual(hit[2], BL.SUP_NAME_IOU_TH,
                                "跨样式硬正样本分数低于门槛 → 会误拒")

    def test_scan_rejects_20260921_wrong_person_live(self):
        """★用户 2026-09-21 现场回归（quest=剑冠武藏）。

        参照 = 140234 帧第 1 行「水银」；被扫描页 = 140625 帧（「绾红绫」/
        「虾仁炒面」/「超级无语」）。旧 v3 判据以 **名字 IoU 0.592 / 头像 0.357**
        命中第 1 行并点错人（gui_log_20260921_135923 14:06:27 实测同值）。
        v4 必须**无匹配**：宁可停下等人工，也不许点错。
        """
        BL.save_support_ref(load_frame(SUPPORT_20260921_REF_FRAME))
        bl = make_loop()
        self.assertIsNone(
            bl._scan_support_page(load_frame(SUPPORT_20260921_PAGE_FRAME),
                                  BL.get_support_ref()),
            "又出现了'匹配上了却点错人'：错人样本被判定命中")

    def test_live_page_picks_the_referenced_row(self):
        """真机帧（2026-09-21 实拍助战界面）页内选行：参照第 r 行必须命中第 r 行。

        真机三行御主名 = 单字「澡」/ 四字「咕哒子酱」/「阿撒托丝」，两两最大
        IoU 0.481（v4 实测）——这条同时守住"阈值/margin 被后来人放松"的回归：
        任何把 IoU 门槛放到 ≤0.48 的改动都会让同页的人互相顶替。
        """
        img = load_frame(SUPPORT_ONSCREEN_FRAME)
        bl = make_loop()
        n = len(bl._row_bands(img))
        self.assertGreaterEqual(n, 2, "真机夹具应至少 2 行")
        for r in range(1, n + 1):
            ok, msg = BL.save_support_ref(img, row=r)
            self.assertTrue(ok, msg)
            hit = bl._scan_support_page(img, BL.get_support_ref())
            self.assertIsNotNone(hit, "参照第%d行却整页未匹配" % r)
            self.assertEqual(hit[0], r, "参照第%d行却命中了第%d行" % (r, hit[0]))
        BL.clear_support_ref()

    def test_save_ref_row_out_of_range_is_error(self):
        """参照行越界必须报错，绝不静默退化成第 1 行（那等于点错人）。"""
        img = load_frame(SUPPORT_REF_FRAME)
        ok, msg = BL.save_support_ref(img, row=9)
        self.assertFalse(ok)
        self.assertIn("越界", msg)

    def test_support_ref_disk_roundtrip(self):
        """B1：参照落盘到关卡目录 → 清内存 → 自动载入后仍能命中同一行。"""
        import tempfile
        img = load_frame(SUPPORT_REF_FRAME)
        with tempfile.TemporaryDirectory(prefix="emu_ref_") as qdir:
            ok, msg = BL.save_support_ref(img, quest_dir=qdir, row=1)
            self.assertTrue(ok, msg)
            self.assertTrue(os.path.isfile(os.path.join(qdir,
                                                        BL.SUPPORT_REF_JSON)))
            BL.clear_support_ref()
            self.assertIsNone(BL.get_support_ref())
            self.assertTrue(BL.load_support_ref(qdir))
            hit = make_loop()._scan_support_page(img, BL.get_support_ref())
            self.assertIsNotNone(hit)
            self.assertEqual(hit[0], 1)
            self.assertGreater(hit[2], 0.9)
        BL.clear_support_ref()

    def test_support_select_loads_ref_from_disk(self):
        """B1：内存无参照但关卡目录有存档 → _support_select 自动载入（不再
        "每次运行都要手动重存"）；载入后按正常流程命中并点击。"""
        import tempfile
        img = load_frame(SUPPORT_REF_FRAME)
        with tempfile.TemporaryDirectory(prefix="emu_ref_") as qdir:
            self.assertTrue(BL.save_support_ref(img, quest_dir=qdir)[0])
            BL.clear_support_ref()
            bl = make_loop()
            bl.quest_dir = qdir
            bl._snap = lambda name: img
            self.assertTrue(bl._support_select())
            self.assertEqual(len(bl.adb.taps), 1)       # 点中第 1 行
        BL.clear_support_ref()

    def test_no_ref_stops_before_any_tap(self):
        bl = make_loop()
        self.assertFalse(bl._support_select())   # 无参照 → 直接 False
        self.assertEqual(bl.adb.taps, [])

    def test_traversal_to_end_then_refresh_stops(self):
        """无匹配页面：下滑到底 → 刷新（3 轮）→ 遍历各职阶页签 → 停止，**不点行**。

        S2 收口（2026-11-07）起，找不到目标时会依次点**职阶页签**（y=155）
        再扫描——这是有意行为（从者可能被好友放到别的职阶里）。但**任何一行
        都不能盲点**，所以断言：所有点击都落在页签条上，没有行点击。
        """
        ref_img = load_frame(SUPPORT_REF_FRAME)
        BL.save_support_ref(ref_img)
        other = load_frame(SUPPORT_OTHER_FRAME)
        bl = make_loop()
        bl._snap = lambda name: other                   # 始终同一无匹配页
        bl._drag_support_rail = lambda down=True: None  # 滑动=无操作（画面不变=到底）
        bl._tap_support_refresh = lambda: None
        ok = bl._support_select()
        self.assertFalse(ok)
        tab_y = int((bl.km.get("support_class_tabs") or {}).get("y", 155))
        row_taps = [t for t in bl.adb.taps if t[1] != tab_y]
        self.assertEqual(row_taps, [], "未命中时竟然点了行：%r" % (row_taps,))
        self.assertTrue(bl.adb.taps, "应当试过职阶页签（否则等于没做切换）")
        # 每个页签最多点一次（不来回抖动）
        self.assertEqual(len(bl.adb.taps), len(set(bl.adb.taps)))

    def test_class_tabs_parsed_from_keymap(self):
        """职阶页签表来自 keymap.support_class_tabs（data-driven，可重标定）。

        2026-11-08 加三条结构守卫（当天真机踩过）：旧表节距 75px、最左多一个
        「滚动箭头」槽位 ⇒ 整排坐标左偏一格，`extra=815` 点中的其实是 EX 按钮，
        代码却以为切到了混合职阶，一路在错的页上扫。三条守卫正好卡住这类漂移：
          · 不能有这个"点不到页签"的 x（< 100 = 落在左侧滚动箭头上）；
          · 不能有超出页签条的 x（> 950 = 落在「职阶情报」等按钮上）；
          · 相邻节距必须落在 70~95px（漂移一格就会露馅）。
        """
        bl = make_loop()
        tabs = bl._class_tabs()
        self.assertTrue(tabs)
        names = [n for n, _x, _y in tabs]
        self.assertIn("extra", names)      # EX 按钮（内含子职阶，奥伯龙=身披角色者）
        self.assertIn("mixed", names)      # 合 / 混合职阶
        self.assertTrue(all(y == 155 for _n, _x, y in tabs), tabs)
        xs = [x for _n, x, _y in tabs]
        self.assertEqual(xs, sorted(xs), "页签顺序应为 全体→七职阶→EX→合：%r" % (tabs,))
        self.assertGreaterEqual(min(xs), 100,
                                "x<100 会点在左侧滚动箭头上：%r" % (tabs,))
        self.assertLessEqual(max(xs), 950,
                             "x>950 已经出了页签条（会点到「职阶情报」按钮）：%r"
                             % (tabs,))
        gaps = [b - a for a, b in zip(xs, xs[1:])]
        self.assertTrue(all(70 <= g <= 95 for g in gaps),
                        "节距异常（UI 漂移或表过期）：%r" % (gaps,))

    def test_support_profile_read_from_quest_dir(self):
        """`quests/<关>/support_profile.json` 决定该关要哪个职阶。"""
        qd = os.path.join(ROOT, "tests", "_tmp", "bl_supprof")
        os.makedirs(qd, exist_ok=True)
        with open(os.path.join(qd, "support_profile.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"class": "extra"}')
        bl = make_loop()
        bl.quest_dir = qd
        self.assertEqual(bl._support_profile().get("class"), "extra")
        bl.quest_dir = os.path.join(ROOT, "tests", "_tmp", "bl_none")
        self.assertEqual(bl._support_profile(), {})

    def test_switches_to_required_class_before_scanning(self):
        """先切目标职阶，再扫参照——参照只在切过去之后才命中。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        page = load_frame(SUPPORT_OTHER_FRAME)
        bl = make_loop()
        bl._snap = lambda name: page
        bl._drag_support_rail = lambda down=True: None
        bl._tap_support_refresh = lambda: None
        qd = os.path.join(ROOT, "tests", "_tmp", "bl_supprof2")
        os.makedirs(qd, exist_ok=True)
        with open(os.path.join(qd, "support_profile.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"class": "extra"}')
        bl.quest_dir = qd
        extra_x = dict((n, x) for n, x, _y in bl._class_tabs())["extra"]
        hit = (1, 260, 0.9, 0.9, 0.9)

        def scan(img, ref):
            # 只有点过 extra 页签之后才"找得到"
            return hit if (extra_x, 155) in bl.adb.taps else None

        bl._scan_support_page = scan
        ok = bl._support_select()
        self.assertTrue(ok)
        self.assertIn((extra_x, 155), bl.adb.taps, "没有先切到要求的职阶页签")
        # 真正的命中行也要点（TAP_X, y0+TAP_DY）
        self.assertTrue(any(t[1] != 155 for t in bl.adb.taps), bl.adb.taps)

    def test_unknown_required_class_falls_back_to_tab_scan(self):
        """profile 写了不存在的职阶 → 不崩，继续按页签遍历。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        page = load_frame(SUPPORT_OTHER_FRAME)
        bl = make_loop()
        bl._snap = lambda name: page
        bl._drag_support_rail = lambda down=True: None
        bl._tap_support_refresh = lambda: None
        bl._scan_support_page = lambda img, ref: None
        qd = os.path.join(ROOT, "tests", "_tmp", "bl_supprof3")
        os.makedirs(qd, exist_ok=True)
        with open(os.path.join(qd, "support_profile.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"class": "not_a_class"}')
        bl.quest_dir = qd
        self.assertFalse(bl._support_select())

    def test_refresh_rolls_back_to_list_top(self):
        """修 #4（2026-09-13）：刷新前必须按下滑次数回滚到列表顶部——
        旧实现只上滑 1 次 → 刷新轮从底部视图开始遍历，上方行整轮漏扫 → 假"未找到"。

        构造：画面始终"无匹配"，故每轮都是"下滑到帧不变（到底）"；断言上滑次数
        覆盖下滑次数（旧实现 down=1..2 / up=1）。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        other = load_frame(SUPPORT_OTHER_FRAME)
        bl = make_loop()
        bl._snap = lambda name: other
        calls = {"down": 0, "up": 0}

        def drag(down=True):
            calls["down" if down else "up"] += 1

        bl._drag_support_rail = drag
        bl._tap_support_refresh = lambda: None
        ok = bl._support_select()
        self.assertFalse(ok)                            # 无匹配 → 停止（不盲点）
        self.assertGreaterEqual(calls["down"], 3)       # 每轮至少一次下滑
        self.assertGreaterEqual(calls["up"], calls["down"] - 1,
                                "刷新前的上滑次数必须覆盖下滑次数（回滚到顶部）")

    def test_failed_tab_sweep_restores_the_required_class(self):
        """★ 2026-11-15 修：职阶兜底循环失败后必须把页签复位到关卡要求的那个。

        现场（2026-11-15 弓冠）：扫完 10 个页签后页签停在 **mixed**，之后所有
        离线扫描都在混合职阶页上跑（`all` 页签甚至显示"没有符合设定条件的
        对象"），白查半小时。修法见 `_support_select` 末尾。
        """
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        page = load_frame(SUPPORT_OTHER_FRAME)
        bl = make_loop()
        bl._snap = lambda name: page
        bl._drag_support_rail = lambda down=True: None
        bl._tap_support_refresh = lambda: None
        bl._scan_support_page = lambda img, ref: None       # 永远不命中
        qd = os.path.join(ROOT, "tests", "_tmp", "bl_tabrestore")
        os.makedirs(qd, exist_ok=True)
        with open(os.path.join(qd, "support_profile.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"class": "extra"}')
        bl.quest_dir = qd
        self.assertFalse(bl._support_select())
        tab_x = {}
        for n, x, y in bl._class_tabs():
            tab_x[n] = (x, y)
        tab_taps = [t for t in bl.adb.taps if t[1] == 155]
        self.assertTrue(tab_taps, "应当试过职阶页签")
        self.assertEqual(tab_taps[-1], tab_x["extra"],
                         "失败退出前没有复位到关卡要求的页签（停在 %r）"
                         % (tab_taps[-1],))
        self.assertIn("复位到关卡要求的页签", "\n".join(bl.logs))

    def test_no_reset_when_the_first_tab_already_hit(self):
        """只试过一个页签（首次就命中）时不该多此一举去复位。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        page = load_frame(SUPPORT_OTHER_FRAME)
        bl = make_loop()
        bl._snap = lambda name: page
        bl._drag_support_rail = lambda down=True: None
        bl._tap_support_refresh = lambda: None
        qd = os.path.join(ROOT, "tests", "_tmp", "bl_norestore")
        os.makedirs(qd, exist_ok=True)
        with open(os.path.join(qd, "support_profile.json"), "w",
                  encoding="utf-8") as f:
            f.write('{"class": "extra"}')
        bl.quest_dir = qd
        bl._scan_support_page = lambda img, ref: (1, 260, 0.9, 0.9, 0.9)
        self.assertTrue(bl._support_select())
        tab_taps = [t for t in bl.adb.taps if t[1] == 155]
        self.assertEqual(len(tab_taps), 1, "命中后不该再动页签：%r" % (tab_taps,))

    # ---- 2026-11-15：礼装判定开关要能"真正生效"（存得下、读得回、改得动） ----

    def _ref_dir(self, name):
        qd = os.path.join(ROOT, "tests", "_tmp", name)
        os.makedirs(qd, exist_ok=True)
        p = os.path.join(qd, BL.SUPPORT_REF_JSON)
        if os.path.exists(p):
            os.remove(p)
        return qd

    def test_save_records_require_ce_flag(self):
        """`save_support_ref(require_ce=True)` 必须写进 support_ref.json。

        改之前这里**写死 `"require_ce": False`**，于是无论怎么存都"生效不了"——
        `mode="servant"` 下礼装分永远只记录不拦，日志里 `礼装=0.199` 一直冒
        却没有任何后果（2026-11-15 用户问"0.19 是不是三次不同礼装"才发现）。
        """
        qd = self._ref_dir("bl_require_ce_on")
        ok, msg = BL.save_support_ref(load_frame(SUPPORT_REF_FRAME),
                                      quest_dir=qd, require_ce=True)
        self.assertTrue(ok, msg)
        self.assertIs(BL.get_support_ref().get("require_ce"), True,
                      "内存参照没记下 require_ce")
        with open(os.path.join(qd, BL.SUPPORT_REF_JSON),
                  encoding="utf-8") as f:
            disk = json.load(f)
        self.assertIs(disk.get("require_ce"), True, "落盘的 require_ce 不是 True")
        # 读回来还要是 True（否则运行时拿到的还是宽松版）
        BL.clear_support_ref()
        self.assertTrue(BL.load_support_ref(qd))
        self.assertIs(BL.get_support_ref().get("require_ce"), True)

    def test_require_ce_defaults_to_false(self):
        """不传 = 关（历史行为零回归）；旧参照没有这个字段也当 False 读。"""
        qd = self._ref_dir("bl_require_ce_default")
        ok, msg = BL.save_support_ref(load_frame(SUPPORT_REF_FRAME), quest_dir=qd)
        self.assertTrue(ok, msg)
        with open(os.path.join(qd, BL.SUPPORT_REF_JSON),
                  encoding="utf-8") as f:
            disk = json.load(f)
        self.assertIs(disk.get("require_ce"), False)
        # 模拟"旧参照"：把字段删掉再读
        disk.pop("require_ce")
        with open(os.path.join(qd, BL.SUPPORT_REF_JSON), "w",
                  encoding="utf-8") as f:
            json.dump(disk, f, ensure_ascii=False, indent=1)
        BL.clear_support_ref()
        self.assertTrue(BL.load_support_ref(qd))
        self.assertIs(bool(BL.get_support_ref().get("require_ce")), False)
        self.assertIs(BL.support_ref_require_ce(qd), False)

    def test_set_require_ce_only_flips_the_flag(self):
        """拨开关只改标志位，**不动任何模板**（礼装/名字/头像 base64 必须逐字节相同）。

        用户改一个布尔值不该被迫再截一次图；模板没变，变的是它算不算判据。
        """
        qd = self._ref_dir("bl_require_ce_toggle")
        ok, msg = BL.save_support_ref(load_frame(SUPPORT_REF_FRAME), quest_dir=qd)
        self.assertTrue(ok, msg)
        path = os.path.join(qd, BL.SUPPORT_REF_JSON)
        with open(path, encoding="utf-8") as f:
            before = json.load(f)
        self.assertIs(before.get("require_ce"), False)
        ok, msg = BL.set_support_ref_require_ce(qd, True)
        self.assertTrue(ok, msg)
        with open(path, encoding="utf-8") as f:
            after = json.load(f)
        self.assertIs(after.get("require_ce"), True)
        for k in ("ce_png", "name_png", "portrait_png", "servant_png",
                  "kind", "mode", "row", "ce_boxes", "servant_box"):
            self.assertEqual(after.get(k), before.get(k),
                             "改 require_ce 时动了 %s（不该动任何模板）" % k)
        self.assertIs(BL.support_ref_require_ce(qd), True)
        # 内存参照同步（同一 quest_dir 才会同步）
        self.assertIs(BL.get_support_ref().get("require_ce"), True)
        # 能拨回去
        self.assertTrue(BL.set_support_ref_require_ce(qd, False)[0])
        self.assertIs(BL.support_ref_require_ce(qd), False)

    def test_set_require_ce_without_ref_says_so(self):
        """本关还没存过参照时，拨开关要给明确提示，不能假装成功。"""
        qd = self._ref_dir("bl_require_ce_missing")
        ok, msg = BL.set_support_ref_require_ce(qd, True)
        self.assertFalse(ok)
        self.assertIn("support_ref.json", msg)
        self.assertIsNone(BL.support_ref_require_ce(qd))
        self.assertIsNone(BL.support_ref_require_ce(None))


class TestSettlementPanels(unittest.TestCase):
    """2026-09-04 第8轮：结算画面插入"羁绊提升/礼装获得"等额外面板后不再中断。

    现象（用户实跑）：结算出现额外面板 → 旧流程单轮 25s 未识别就直接跳过出击
    → 助战匹配失败 rc=6 中断。修复：面板处置点击（屏幕中部=任意点击区/底部确定）
    + 多轮重试直到"连续出击"弹窗出现。
    """

    def _panel_frame(self):
        """模拟"羁绊提升/礼装获得"等额外面板：非战斗、非弹窗、无行带的界面。"""
        return np.zeros((900, 1600, 3), dtype=np.uint8)

    def _repeat_frame(self):
        """把连续出击弹窗模板贴到检测区域，模拟真实弹窗帧。"""
        canvas = self._panel_frame()
        tpl = load_frame(BL.REPEAT_BTN_TPL)
        h, w = tpl.shape[:2]
        canvas[620:620 + h, 850:850 + w] = tpl
        return canvas

    def test_panel_frame_requires_dismiss_taps(self):
        """面板帧 → 通用处置点击（序列第1项=主推进键 1389,798，其后是底部确定）；
        随后弹窗帧 → 成功。2026-09-13 需求A：序列改为"主推进→确定→任意点→返回"，
        不再固定从 (800,450) 起；每拍消耗两帧（点击前 + 点击后复核）。"""
        bl = make_loop()
        frames = [self._panel_frame(), self._panel_frame(),
                  self._panel_frame(), self._repeat_frame()]
        bl._snap = lambda name: frames.pop(0) if frames else None
        with mock.patch.object(BL.pd, "classify",
                               return_value=("other", {"bright_frac": 0.1})):
            ok = bl._finish_result_flow(timeout_s=10)
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(1389, 798), (800, 810)])

    def test_repeat_dialog_detected_and_clicked(self):
        bl = make_loop()
        bl._snap = lambda name: self._repeat_frame()
        ok = bl._repeat_dialog()
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(1042, 723)])       # 连续出击

    def test_repeat_dialog_not_detected_returns_false(self):
        bl = make_loop()
        bl._snap = lambda name: self._panel_frame()
        ok = bl._repeat_dialog()
        self.assertFalse(ok)
        self.assertEqual(bl.adb.taps, [])

    def test_settlement_and_repeat_retries_until_found(self):
        """第1轮未找到连续出击弹窗 → 重试；第2轮命中 → 成功（不再中断）。"""
        bl = make_loop()
        calls = []
        bl._finish_result_flow = lambda timeout_s=BL.FINISH_TIMEOUT_S: (
            calls.append(1) or True)
        bl._repeat_dialog = lambda: len(calls) >= 2
        ok, msg = bl._settlement_and_repeat()
        self.assertTrue(ok, msg)
        self.assertEqual(len(calls), 2)

    def test_settlement_and_repeat_stops_after_attempts(self):
        """始终未出现连续出击 → 达到 result_flow_attempts 上限后停止（不空转）。"""
        bl = make_loop()
        calls = []
        bl._finish_result_flow = lambda timeout_s=BL.FINISH_TIMEOUT_S: (
            calls.append(1) or True)
        bl._repeat_dialog = lambda: False
        ok, msg = bl._settlement_and_repeat()
        self.assertFalse(ok)
        self.assertEqual(len(calls), 3)                    # 默认 3 轮
        self.assertIn("连续出击", msg)

    def test_panel_never_dismissed_fires_one_back(self):
        """额外面板点击多轮后仍不消失且画面确认为模态面板（overlay/bond_up
        模板）→ 按用户方案尝试一次 BACK（且仅一次）。
        2026-09-13 需求A：通用处置"整轮无反应"连续 2 轮即停止（人工接管）——
        返回值由旧"超时→True"改为 False（更安全：不再靠 _settlement_and_repeat
        反复盲点），BACK 仍只发一次。"""
        bl = make_loop()
        bl._snap = lambda name: self._panel_frame()
        with mock.patch.object(BL.pd, "classify",
                               return_value=("overlay", {"bright_frac": 0.2})):
            ok = bl._finish_result_flow(timeout_s=1.0)
        self.assertFalse(ok)                            # 无进展 → 停止（人工接管）
        self.assertEqual(bl.adb.keys, [4])              # BACK 仍仅一次
        self.assertGreaterEqual(len(bl.adb.taps), 8)    # 多轮面板处置点击

    def test_panel_never_dismissed_no_back_without_modal_confirm(self):
        """C16（2026-09-07 用户决策3）：画面**未**确认为模态面板（如报酬页
        phase=result/other）→ 一律不发 BACK（铁律：BACK 不盲发；防报酬页
        误退），交人工接管。旧实现无条件发 BACK。"""
        bl = make_loop()
        bl._snap = lambda name: self._panel_frame()
        with mock.patch.object(BL.pd, "classify",
                               return_value=("other", {"bright_frac": 0.9})):
            ok = bl._finish_result_flow(timeout_s=1.0)
        self.assertFalse(ok)
        self.assertEqual(bl.adb.keys, [])               # 未发 BACK
        self.assertGreaterEqual(len(bl.adb.taps), 8)    # 面板处置点击仍走

    def test_settlement_and_repeat_full_flow_with_panel(self):
        """整流程：面板帧 →（通用处置 2 次点击）→ 连续出击弹窗 → 点击 连续出击。"""
        bl = make_loop()
        # 每拍消耗两帧（点击前 + 点击后复核）：panel×3 + repeat
        flow = [self._panel_frame(), self._panel_frame(),
                self._panel_frame(), self._repeat_frame()]
        repeat = self._repeat_frame()

        def snap(name):
            if name == "_result_flow.png":
                return flow.pop(0) if flow else repeat
            if name == "_repeat_check.png":
                return repeat
            return self._panel_frame()

        bl._snap = snap
        with mock.patch.object(BL.pd, "classify",
                               return_value=("other", {"bright_frac": 0.1})):
            ok, msg = bl._settlement_and_repeat()
        self.assertTrue(ok, msg)
        self.assertIn((1389, 798), bl.adb.taps)            # 通用处置（主推进键）
        self.assertIn((800, 810), bl.adb.taps)             # 通用处置（底部确定）
        self.assertIn((1042, 723), bl.adb.taps)            # 连续出击


class TestPreflightBattleStart(unittest.TestCase):
    """开战前检查（2026-09-04：月光关演练在助战界面中止 loop_20260903_203823）。

    现场：游戏停在"助战选择"界面，演练(dry)不注入点击 → 空等 30s 等 command
    → 「段启动失败：需要 command，得到 None」晦涩报错。
    修复：dry 在助战/非战斗界面快速停止并给操作指引；live 在助战界面
    （已保存参照）自动 选助战→开始任务→等进入战斗。
    """

    def tearDown(self):
        BL.clear_support_ref()

    def test_preflight_at_command_passes(self):
        bl = make_loop()
        bl.live = False
        bl._snap = lambda name: load_frame(
            os.path.join(FIXTURES, "np_now.png"))
        ok = bl._preflight_battle_start()
        self.assertTrue(ok)

    def test_preflight_dry_at_support_stops_with_guidance(self):
        """演练 + 助战界面 → 快速停止（不空等 30s），并提示先手动进战斗。"""
        bl = make_loop()
        bl.live = False
        bl._snap = lambda name: load_frame(SUPPORT_REF_FRAME)
        ok = bl._preflight_battle_start()
        self.assertFalse(ok)
        self.assertIn("演练", bl.summary)
        self.assertIn("手动", bl.summary)
        self.assertEqual(bl.adb.taps, [])       # 演练不注入任何点击

    def test_preflight_live_support_no_ref_stops(self):
        bl = make_loop()
        bl.live = True
        bl._snap = lambda name: load_frame(SUPPORT_REF_FRAME)
        ok = bl._preflight_battle_start()
        self.assertFalse(ok)
        self.assertIn("保存第一行", bl.summary)
        self.assertEqual(bl.adb.taps, [])       # 无参照绝不盲点

    def test_preflight_live_support_autonavigates(self):
        """实跑 + 助战界面 + 已保存参照 → 自动 选助战→开始任务→等战斗。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        bl = make_loop()
        bl.live = True
        calls = []
        bl._support_select = lambda: (calls.append("support") or True)
        bl._team_start = lambda: (calls.append("team") or True)
        state = {"n": 0}

        def snap(name):
            state["n"] += 1
            if state["n"] == 1:
                return load_frame(SUPPORT_REF_FRAME)
            return load_frame(os.path.join(FIXTURES, "np_now.png"))

        bl._snap = snap
        ok = bl._preflight_battle_start()
        self.assertTrue(ok)
        self.assertEqual(calls, ["support", "team"])
        self.assertEqual(bl.adb.taps, [])       # 被 mock 的支援/开战不产生盲点

    def test_preflight_live_no_ref_stops_before_battle(self):
        """C13（2026-09-05 用户要求）：未保存助战参照直接点执行 → 开始前报错停止，
        不得先打一场（旧行为：从战斗界面开跑，第一场结束的助战匹配才失败）。"""
        bl = make_loop()
        bl.live = True
        bl.loops = 2
        bl._snap = lambda name: load_frame(
            os.path.join(FIXTURES, "np_now.png"))    # 战斗界面也不行
        ok = bl._preflight_battle_start()
        self.assertFalse(ok)
        self.assertIn("保存第一行", bl.summary)
        self.assertIn("不执行", bl.summary)
        self.assertEqual(bl.adb.taps, [])       # 零点击零注入

    def test_preflight_live_with_ref_at_command_passes(self):
        """已保存参照 + 战斗界面 → 正常放行（不误拦）。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        bl = make_loop()
        bl.live = True
        bl.loops = 2
        bl._snap = lambda name: load_frame(
            os.path.join(FIXTURES, "np_now.png"))
        ok = bl._preflight_battle_start()
        self.assertTrue(ok)

    def test_preflight_unknown_screen_stops(self):
        bl = make_loop()
        bl.live = False
        bl._snap = lambda name: np.zeros((900, 1600, 3), dtype=np.uint8)
        ok = bl._preflight_battle_start()
        self.assertFalse(ok)
        self.assertIn("请先进入战斗", bl.summary)


class TestDryRunLoop(unittest.TestCase):
    """演练(dry)循环（2026-09-04）：dry 不注入点击 → 结算/助战/开战导航无法推进，
    循环间必须跳过（否则会 '连续出击弹窗未出现' rc=6 报错或空等）。"""

    def test_dry_run_skips_settlement_between_battles(self):
        bl = make_loop()
        bl.live = False
        bl.loops = 3
        bl.interval_s = 12
        bl.summary = ""
        calls = []
        bl._battle_once = lambda i: (calls.append("b%d" % i) or 0)
        bl._settlement_and_repeat = lambda: (calls.append("settle") or
                                             (True, ""))
        bl._support_select = lambda: (calls.append("support") or True)
        bl._team_start = lambda: calls.append("team")
        rc, summary = bl.run()
        self.assertEqual(rc, 0, summary)
        self.assertEqual(calls, ["b1", "b2", "b3"])   # 结算/助战/开战未触发
        self.assertEqual(bl.adb.taps, [])


class TestSupportRefreshButton(unittest.TestCase):
    """2026-09-05 13:33 现场（loop_20260905_132758）：旧 keymap 刷新坐标
    (1470,165) 点在"等级顺序"排序按钮上 → 弹出"设定选择顺序"设置弹窗
    （现场帧 work/sort_dialog_live.png）→ 流程错乱中断。
    修复：模板锚点定位"列表更新"按钮（anchors/support_refresh_btn.png，
    ↻图标，实测 1.000 / "等级顺序"带 0.251）+ keymap 兜底坐标修正为真按钮。"""

    def test_locate_on_live_frame(self):
        """实机帧定位：命中中心 ≈ (1162,152)（误差 ≤20px）。"""
        bl = make_loop()
        bl._snap = lambda name: load_frame(SUPPORT_REFRESH_FRAME)
        pos = bl._locate_refresh_btn()
        self.assertIsNotNone(pos)
        self.assertLess(abs(pos[0] - 1162), 20)
        self.assertLess(abs(pos[1] - 152), 20)

    def test_support_list_has_name_banners(self):
        """现场帧确为助战列表（行带 ≥2）——定位结果可信。"""
        bl = make_loop()
        bands = bl._row_bands(load_frame(SUPPORT_REFRESH_FRAME))
        self.assertGreaterEqual(len(bands), 2)

    def test_locate_not_fooled_by_sort_button(self):
        """同带"等级顺序"按钮（触发弹窗的那个）不得高分（实测 0.251）。"""
        bl = make_loop()
        img = load_frame(SUPPORT_REFRESH_FRAME)
        sc = bl._match(img, (1350, 95, 1560, 215), BL.REFRESH_BTN_TPL, 0.75)
        self.assertLess(sc, BL.REFRESH_LOCATE_TH)

    def test_locate_none_on_sort_dialog_frame(self):
        """"设定选择顺序"弹窗帧（13:33 现场）无"列表更新"按钮 → 不命中。"""
        bl = make_loop()
        bl._snap = lambda name: load_frame(SORT_DIALOG_FRAME)
        self.assertIsNone(bl._locate_refresh_btn())

    def test_sort_dialog_classified_popup_not_card_select(self):
        """修 #3（2026-09-13）：『设定选择顺序』弹窗覆盖在选卡画面上，旧判据整帧
        判 card_select（attack_px 11016 / 6 桶全过）→ plan_runner 会接受该画面并
        开始"出卡"点击（点击落在弹窗上）。新判据=标题带模板 → popup。"""
        import phase_detect as pd
        img = load_frame(SORT_DIALOG_FRAME)
        self.assertGreaterEqual(pd.sort_dialog_score(img), pd.PhaseConfig().sort_dialog_score)
        self.assertEqual(pd.classify(img)[0], "popup")
        # 真选卡帧不得受影响
        for p in (os.path.join(FIXTURES, "w1_cardsel.png"),
                  os.path.join(FIXTURES, "cardsel_noah_b09_fail.png"),
                  os.path.join(FIXTURES, "badges_float_live.png")):
            self.assertEqual(pd.classify(load_frame(p))[0], "card_select", p)

    def test_sort_dialog_template_separation(self):
        """标题带模板分离：本帧 1.000 / 其它 27 张证据帧 ≤0.228（阈值 0.60）。"""
        import glob
        import phase_detect as pd
        tpl_frame = load_frame(SORT_DIALOG_FRAME)
        self.assertGreaterEqual(pd.sort_dialog_score(tpl_frame), 0.90)
        worst = 0.0
        for p in sorted(glob.glob(os.path.join(FIXTURES, "*.png"))):
            if os.path.basename(p) == os.path.basename(SORT_DIALOG_FRAME):
                continue
            worst = max(worst, pd.sort_dialog_score(load_frame(p)))
        self.assertLess(worst, 0.60, "其它证据帧不得命中排序弹窗模板")

    def test_support_select_closes_sort_dialog_via_back(self):
        """助战匹配期出现排序弹窗 → BACK 关闭后继续（旧流程=非列表画面守卫直接停）。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        bl = make_loop()
        dlg = load_frame(SORT_DIALOG_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        frames = [dlg, sup, sup, sup, sup, sup, sup, sup]
        bl._snap = lambda name: frames.pop(0) if frames else sup
        ok = bl._support_select()
        self.assertTrue(ok)                       # 关弹窗 → 命中参照第一行
        self.assertIn(4, bl.adb.keys)             # BACK 关闭弹窗
        self.assertTrue(bl.adb.taps)              # 随后点助战行

    def test_tap_uses_located_position_over_stale_keymap(self):
        """模板命中时即使 keymap 还是旧坏坐标 (1470,165) 也必须点真按钮。"""
        bl = make_loop()
        bl._locate_refresh_btn = lambda: (1162, 152)
        bl.km["loop"]["support_refresh_btn"] = [1470, 165]
        bl._tap_support_refresh()
        self.assertEqual(bl.adb.taps, [(1162, 152)])

    def test_tap_falls_back_to_keymap_with_warning(self):
        """模板缺失/未命中 → 按 keymap 兜底点击并打警告日志（可读可排）。"""
        bl = make_loop()
        msgs = []
        bl.log_cb = lambda m: msgs.append(m)
        bl._locate_refresh_btn = lambda: None
        bl.km["loop"]["support_refresh_btn"] = [1165, 152]
        bl._tap_support_refresh()
        self.assertEqual(bl.adb.taps, [(1165, 152)])
        self.assertTrue(any("未命中" in m for m in msgs))


class TestRefreshConfirm(unittest.TestCase):
    """2026-09-05 诺亚关现场（loop_20260905_202401）：点「列表更新」后弹出
    "将更新「助战选择」界面的成员列表。是否确认执行？"（否/是）——疑似新增
    确认窗，脚本不认识 → 助战流程卡死（rc=6 空转）。
    修复：『是』按钮模板判定 + 自动点『是』（_tap_support_refresh 内 +
    助战就绪/恢复等待兜底；实测弹窗 1.0 vs 助战列表 ≤0.45）。"""

    def test_is_refresh_confirm_separation(self):
        bl = make_loop()
        self.assertTrue(bl._is_refresh_confirm(load_frame(CONFIRM_FRAME)))
        self.assertFalse(bl._is_refresh_confirm(load_frame(SUPPORT_REF_FRAME)))
        self.assertFalse(bl._is_refresh_confirm(load_frame(SUPPORT_OTHER_FRAME)))
        self.assertFalse(bl._is_refresh_confirm(load_frame(AP_FRAME)))
        self.assertFalse(bl._is_refresh_confirm(load_frame(BATTLE_FRAME)))

    def test_handle_taps_yes_button(self):
        bl = make_loop()
        bl._snap = lambda name: load_frame(CONFIRM_FRAME)
        ok = bl._handle_refresh_confirm()
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(1048, 705)])       # 『是』

    def test_tap_support_refresh_confirms_dialog(self):
        """刷新点击 → 确认弹窗 → 自动点『是』（不再卡死）。"""
        bl = make_loop()
        bl._locate_refresh_btn = lambda: None               # 走 keymap 兜底坐标
        bl._snap = lambda name: load_frame(CONFIRM_FRAME)
        bl._tap_support_refresh()
        self.assertIn((1165, 152), bl.adb.taps)             # 刷新按钮
        self.assertIn((1048, 705), bl.adb.taps)             # 列表更新-确认『是』

    def test_no_dialog_refresh_plain(self):
        """无确认弹窗（旧 UI）：只点刷新坐标，无额外点击。"""
        bl = make_loop()
        bl._locate_refresh_btn = lambda: None
        bl._snap = lambda name: load_frame(SUPPORT_REF_FRAME)
        bl._tap_support_refresh()
        self.assertEqual(bl.adb.taps, [(1165, 152)])

    def test_support_select_ready_wait_confirms_late_dialog(self):
        """就绪等待期遇到晚出的确认弹窗 → 点『是』→ 恢复列表匹配（不卡死）。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        bl = make_loop()
        frames = [load_frame(CONFIRM_FRAME),          # 初始 img
                  load_frame(CONFIRM_FRAME),          # _handle_refresh_confirm 内部截图
                  load_frame(SUPPORT_REF_FRAME)]      # 点『是』后恢复列表
        bl._snap = lambda name: (frames.pop(0) if frames
                                 else load_frame(SUPPORT_REF_FRAME))
        ok = bl._support_select()
        self.assertTrue(ok)
        self.assertIn((1048, 705), bl.adb.taps)      # 确认弹窗被点『是』
        self.assertGreater(len(bl.adb.taps), 1)      # 之后正常进入匹配/点击


class TestNameMaskStyleInvariant(unittest.TestCase):
    """2026-09-05 诺亚 20:44 现场（gui_log_20260905_203927）：目标就在列表第一行，
    但名字条样式与参照帧不同（参照=浅条黑字；运行=深条白字+行首金色符号）→
    旧"亮行+暗字掩码"全失效 → 名字 IoU=0.00 → 反复刷新 3 轮后 rc=6。
    修复：对比度掩码（|v-中位|>35）+ 2026-09-08 v3 纯名字文本窗（x380..620 高66，
    替代 v2 行带顶部 280..860×130——后者行间共享 UI 致异名假阳性 0.66）。"""

    def _crop(self, frame, n=0):
        bl = make_loop()
        bands = bl._row_bands(load_frame(frame))
        self.assertGreater(len(bands), n)
        y0, y1 = bands[n]
        return BL._name_banner_crop(load_frame(frame), y0, y1)

    def test_same_supporter_cross_style_matches(self):
        """同名异样式硬正样本（浅条黑字 vs 深条白字+金符号）。

        ★v4 口径（2026-09-21）：断言必须打在**匹配时真正使用的判据**
        `_name_score()`（二维位移搜索）上——旧版这些断言用的是已退役的零位移
        `_text_iou`，又拿新阈值去比，属于"绿得偶然"。
        实测（v4 窗口 x366..640/h46 + ±8/±4）：IoU **0.915** / CC **0.951**
        （旧零位移同窗口只有约 0.85，旧 v3 窗口 0.742）→ 必须过双门。
        """
        cur = self._crop(SUPPORT_SPECIAL_FRAME, 0)
        ref = self._crop(SUPPORT_NOAH_REF_FRAME, 0)
        self.assertIsNotNone(cur)
        self.assertIsNotNone(ref)
        cc, iou = BL._name_score(cur, ref)
        self.assertGreaterEqual(iou, BL.SUP_NAME_IOU_TH, "跨样式硬正样本 IoU 低于门槛")
        self.assertGreaterEqual(cc, BL.SUP_NAME_CC_TH, "跨样式硬正样本 CC 低于门槛")
        self.assertGreaterEqual(iou, 0.90)        # 标定实测 0.915，留 0.015 余量
        self.assertGreaterEqual(cc, 0.94)         # 标定实测 0.951

    def test_different_supporter_rejected(self):
        """同页异名行（同从者不同好友）：两条绝对门 + 两条 margin 都不能过。"""
        cur1 = self._crop(SUPPORT_SPECIAL_FRAME, 0)
        cur2 = self._crop(SUPPORT_SPECIAL_FRAME, 1)
        cc, iou = BL._name_score(cur1, cur2)
        self.assertLess(iou, BL.SUP_NAME_IOU_TH,
                        "同页异人 IoU 过门 → margin 失守")
        self.assertLess(cc, BL.SUP_NAME_CC_TH,
                        "同页异人 CC 过门 → 会被当成同一个人")
        # 自比必须显著高于异人（margin 有实际余量）
        cc0, iou0 = BL._name_score(cur1, cur1)
        self.assertGreaterEqual(iou0, 0.95)
        self.assertGreater(iou0 - iou, BL.SUP_NAME_IOU_MARGIN)

    def test_old_fixture_separation_kept(self):
        """老回归帧（09-02）分离不退化：自比 ≈1.0 / 异人不过门。"""
        x = self._crop(SUPPORT_REF_FRAME, 0)
        y = self._crop(SUPPORT_OTHER_FRAME, 0)
        cc0, iou0 = BL._name_score(x, x)
        cc1, iou1 = BL._name_score(x, y)
        self.assertGreaterEqual(iou0, 0.95)
        self.assertGreaterEqual(cc0, 0.95)
        self.assertLess(iou1, BL.SUP_NAME_IOU_TH)
        self.assertLess(cc1, BL.SUP_NAME_CC_TH)


class TestFormationRestrict(unittest.TestCase):
    """2026-09-08 冠位战斗·骑冠诺亚现场（22:50 实采帧）：队伍确认界面弹出
    『编制限制』弹窗（"在本关卡中，只有 [骑兵] 职阶 可以编队。"，仅『关闭』
    按钮）——旧流程直接点 开始任务 → 点击被弹窗吃掉 → 下一场 plan_runner
    空等 command → rc=2。
    修复：标题带模板判定（anchors/formation_restrict_title.png，分离
    1.000 vs 负样本 ≤0.190）+ 开始任务前/后点『关闭』（_team_start）；
    开战前检查（_preflight_battle_start）也识别该弹窗（重启后卡在弹窗场景）。"""

    def test_is_formation_restrict_separation(self):
        bl = make_loop()
        self.assertTrue(
            bl._is_formation_restrict(load_frame(FORMATION_RESTRICT_FRAME)))
        negatives = (AP_FRAME, SUPPORT_REF_FRAME, SUPPORT_OTHER_FRAME,
                     os.path.join(FIXTURES, "bond_up_noah_live.png"),
                     os.path.join(FIXTURES, "cardsel_noah_b09_fail.png"),
                     os.path.join(FIXTURES, "sort_dialog_live.png"),
                     CONFIRM_FRAME,
                     os.path.join(FIXTURES, "result_dark.png"),
                     BATTLE_FRAME)
        for path in negatives:
            self.assertFalse(
                bl._is_formation_restrict(load_frame(path)),
                "%s 不应命中『编制限制』" % path)

    def test_team_start_closes_dialog_then_taps_start(self):
        """弹窗在开始任务前被检测到 → 点『关闭』→ 开始任务。"""
        bl = make_loop()
        dlg = load_frame(FORMATION_RESTRICT_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        frames = [dlg, sup, sup, sup]
        bl._snap = lambda name: (frames.pop(0) if frames else sup)
        self.assertTrue(bl._team_start())
        self.assertEqual(bl.adb.taps, [(800, 749), (1450, 810)])

    def test_team_start_dialog_late_after_start_tap_retried(self):
        """弹窗晚出（或第一次开始任务被弹窗吃掉）→ 关闭后重试开始任务。"""
        bl = make_loop()
        dlg = load_frame(FORMATION_RESTRICT_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        frames = [sup, dlg, sup, sup]
        bl._snap = lambda name: (frames.pop(0) if frames else sup)
        self.assertTrue(bl._team_start())
        self.assertEqual(bl.adb.taps, [(1450, 810), (800, 749), (1450, 810)])

    def test_team_start_no_dialog_single_tap(self):
        """无弹窗（普通关卡）→ 只点开始任务，无额外点击（不回归）。"""
        bl = make_loop()
        sup = load_frame(SUPPORT_REF_FRAME)
        bl._snap = lambda name: sup
        self.assertTrue(bl._team_start())
        self.assertEqual(bl.adb.taps, [(1450, 810)])

    def test_team_start_dialog_stuck_stops(self):
        """弹窗多次点击复检仍在 → 停止（人工接管），绝不点开始任务。"""
        bl = make_loop()
        dlg = load_frame(FORMATION_RESTRICT_FRAME)
        bl._snap = lambda name: dlg
        self.assertFalse(bl._team_start())
        self.assertIn("编制限制", bl.summary)
        self.assertEqual(bl.adb.taps, [(800, 749), (800, 749)])
        self.assertNotIn((1450, 810), bl.adb.taps)

    def test_preflight_live_formation_restrict_autostarts(self):
        """重启后卡在『编制限制』弹窗：关闭 → 开始任务 → 等待进入战斗。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        bl = make_loop()
        bl.live = True
        dlg = load_frame(FORMATION_RESTRICT_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        cmd = load_frame(os.path.join(FIXTURES, "np_now.png"))
        frames = [dlg,          # preflight 首帧
                  dlg,          # _close: 检测到 → 点关闭
                  sup,          # _close: 复检已消失
                  sup,          # _close(开始任务后): 无弹窗
                  sup,          # _ap_check: 无 AP 弹窗
                  cmd]          # _await_battle_enter: 进入战斗
        bl._snap = lambda name: (frames.pop(0) if frames else cmd)
        ok = bl._preflight_battle_start()
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(800, 749), (1450, 810)])


class TestLootPage(unittest.TestCase):
    """2026-09-09 骑冠诺亚/冠位战斗 00:06 现场（gui_log_20260908_231052.txt）：
    战利品结算页（获得的战利品）卡行带骗过 _is_support_screen（row_bands
    [(287,447),(464,605)] ≥2 且高 100..300）→ 结算流程误判"已到助战列表"
    提前返回 → 连续出击弹窗永不出现 → 3 轮重试后 rc=6 卡死。
    修复：『获得的战利品』标题带模板判定（分离 1.000 vs 负样本 ≤0.248）+
    _is_support_screen 排除该页 + 结算流程点『下一步』(1389,798) 推进 +
    开战前检查自动推进结算。"""

    def test_is_loot_page_separation(self):
        bl = make_loop()
        self.assertTrue(bl._is_loot_page(load_frame(LOOT_PAGE_FRAME)))
        negatives = (AP_FRAME, SUPPORT_REF_FRAME, SUPPORT_OTHER_FRAME,
                     FORMATION_RESTRICT_FRAME,
                     os.path.join(FIXTURES, "bond_up_noah_live.png"),
                     os.path.join(FIXTURES, "result_page_live.png"),
                     os.path.join(FIXTURES, "result_dark.png"),
                     os.path.join(FIXTURES, "sort_dialog_live.png"),
                     CONFIRM_FRAME, BATTLE_FRAME)
        for path in negatives:
            self.assertFalse(bl._is_loot_page(load_frame(path)),
                             "%s 不应命中战利品页" % path)

    def test_is_support_screen_rejects_loot_page(self):
        """战利品页行带不得再被判助战列表（00:06 假阳性根因）；
        真助战列表帧判定不受影响。"""
        bl = make_loop()
        self.assertFalse(bl._is_support_screen(load_frame(LOOT_PAGE_FRAME)))
        self.assertTrue(bl._is_support_screen(load_frame(SUPPORT_REF_FRAME)))
        self.assertTrue(bl._is_support_screen(load_frame(SUPPORT_OTHER_FRAME)))

    def test_finish_result_flow_taps_loot_next(self):
        """结算流程撞到战利品页 → 点『下一步』推进，随后正常到达助战列表。"""
        bl = make_loop()
        loot = load_frame(LOOT_PAGE_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        frames = [loot, sup]
        bl._snap = lambda name: (frames.pop(0) if frames else sup)
        ok = bl._finish_result_flow()
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(1389, 798)])       # 战利品-下一步

    def test_preflight_live_loot_page_autoadvances(self):
        """重启后卡在战利品结算页：自动推进结算 → 助战列表 → 选助战→开始任务
        （沿用助战路径，复用 _settlement_and_repeat）。"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        bl = make_loop()
        bl.live = True
        calls = []
        bl._settlement_and_repeat = lambda: (calls.append("settle") or (True, ""))
        bl._support_select = lambda: (calls.append("support") or True)
        bl._team_start = lambda: (calls.append("team") or True)
        loot = load_frame(LOOT_PAGE_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        cmd = load_frame(os.path.join(FIXTURES, "np_now.png"))
        state = {"n": 0}

        def snap(name):
            state["n"] += 1
            if state["n"] == 1:
                return loot            # preflight 首帧=战利品页
            if state["n"] == 2:
                return sup             # 结算推进后=助战列表
            return cmd                 # _await_battle_enter：进入战斗

        bl._snap = snap
        ok = bl._preflight_battle_start()
        self.assertTrue(ok)
        self.assertEqual(calls, ["settle", "support", "team"])


class TestFriendRequestDialog(unittest.TestCase):
    """2026-09-18 用户需求：非好友助战结算后弹出『是否向提供支援的玩家
    发送好友申请?』（下方两键：左下『结束』亮 / 右下『申请好友』）。

    ★为何必须专用处理：通用处置序列主推进键 (1389,798) 正压在右下
    『申请好友』按钮（实测 bbox (984,727)-(1389,809)）上 → 未知面板兜底会把
    "是否发送好友申请"点成**发送好友申请**；而左下『结束』
    (bbox (213,729)-(613,809) 中心 (412,767)) 通用序列既不覆盖、
    (800,810) 又落在两键之间空白 → 旧实现必然 rc=6 或误发申请。
    判据=两行标题文字带模板（实采现场帧 1.000 / 171 张负样本 ≤0.298）
    + 左下『结束』亮按钮正向辅证（211.5 vs 灰禁用 106.0）。"""

    def test_is_friend_request_dialog_separation(self):
        bl = make_loop()
        self.assertTrue(bl._is_friend_request_dialog(
            load_frame(FRIEND_REQUEST_FRAME)))
        negatives = (AP_FRAME, AP_FRAME2, AP_SCROLLED_FRAME,
                     SUPPORT_REF_FRAME, SUPPORT_OTHER_FRAME,
                     SUPPORT_REFRESH_FRAME, SUPPORT_SPECIAL_FRAME,
                     SUPPORT_0908_REF_FRAME, SUPPORT_0908_PAGE_FRAME,
                     FORMATION_RESTRICT_FRAME, LOOT_PAGE_FRAME,
                     SORT_DIALOG_FRAME, CONFIRM_FRAME, BATTLE_FRAME,
                     os.path.join(FIXTURES, "bond_up_noah_live.png"),
                     os.path.join(FIXTURES, "result_page_live.png"),
                     os.path.join(FIXTURES, "result_dark.png"))
        for path in negatives:
            self.assertFalse(bl._is_friend_request_dialog(load_frame(path)),
                             "%s 不应命中好友申请界面" % path)

    def test_settlement_state_reports_friend_request(self):
        """★判定顺序回归：该帧必须先被判为 friend_request，不得落进通用
        "panel"（否则通用序列第一键 (1389,798)=『申请好友』会误发申请）。"""
        bl = make_loop()
        img = load_frame(FRIEND_REQUEST_FRAME)
        self.assertEqual(bl._settlement_state(img), "friend_request")
        # 该帧不得被前置判据截走（AP/编制限制/助战/战利品）
        self.assertFalse(bl._is_ap_dialog(img))
        self.assertFalse(bl._is_formation_restrict(img))
        self.assertFalse(bl._is_support_screen(img))
        self.assertFalse(bl._is_loot_page(img))

    def test_handler_taps_end_only_never_apply(self):
        """★安全边界：只点左下『结束』(412,767)；**绝不点 (1389,798)/
        『申请好友』**（实测申请按钮中心 ≈(1192,768)，两者同键区）。
        帧序=传入帧 + 复检"界面已消失"（点击生效）。"""
        bl = make_loop()
        img = load_frame(FRIEND_REQUEST_FRAME)
        clean = load_frame(SUPPORT_REF_FRAME)
        seq = [clean]
        bl._snap = lambda name: (seq.pop(0) if seq else clean)
        self.assertTrue(bl._handle_friend_request_dialog(img))
        self.assertEqual(bl.adb.taps, [(412, 767)])
        for tx, ty in bl.adb.taps:
            self.assertNotIn((tx, ty), [(1389, 798), (1192, 768)],
                             "绝不能点『申请好友』")

    def test_handler_retries_when_dialog_persists(self):
        """点击后界面仍在（动画/未生效）→ 复检重点『结束』（有界：最多 2 次），
        且**两次都只能点『结束』**——绝不因复检而改点『申请好友』。"""
        bl = make_loop()
        img = load_frame(FRIEND_REQUEST_FRAME)
        clean = load_frame(SUPPORT_REF_FRAME)
        seq = [img, clean]              # 第 1 次复检=仍在，第 2 次复检=已消失
        bl._snap = lambda name: (seq.pop(0) if seq else clean)
        self.assertTrue(bl._handle_friend_request_dialog(img))
        self.assertEqual(bl.adb.taps, [(412, 767), (412, 767)])

    def test_finish_result_flow_ends_friend_request(self):
        """结算流程撞到该界面 → 点『结束』推进 → 复检确认消失 → 到达助战列表。

        存根按**行为**给帧：点击前一直返回该界面、点击后返回助战列表
        （贴合真实"点一下界面才消失"的语义，不赌复检循环的具体帧序）。"""
        bl = make_loop()
        fr = load_frame(FRIEND_REQUEST_FRAME)
        sup = load_frame(SUPPORT_REF_FRAME)
        bl._snap = lambda name: (sup if bl.adb.taps else fr)
        ok = bl._finish_result_flow()
        self.assertTrue(ok)
        self.assertEqual(bl.adb.taps, [(412, 767)])

    def test_preflight_live_ends_friend_request(self):
        """GUI 重启后正停在好友申请界面：自动点『结束』→ 复检 → 重新取帧 → 已进战斗。
        （live 路径前置要求=已保存助战参照，与本界面处理无关但必须先满足。
        存根按行为给帧：点击前=该界面、点击后=已进战斗。）"""
        BL.save_support_ref(load_frame(SUPPORT_REF_FRAME))
        bl = make_loop()
        fr = load_frame(FRIEND_REQUEST_FRAME)
        cmd = load_frame(os.path.join(FIXTURES, "np_now.png"))
        bl._snap = lambda name: (cmd if bl.adb.taps else fr)
        self.assertTrue(bl._preflight_battle_start())
        self.assertIn((412, 767), bl.adb.taps)
        self.assertNotIn((1389, 798), bl.adb.taps)

    def test_preflight_dry_does_not_tap(self):
        """演练(dry)不注入点击：命中该界面 → 明确停止并给操作指引。"""
        bl = make_loop()
        bl.live = False
        bl._snap = lambda name: load_frame(FRIEND_REQUEST_FRAME)
        self.assertFalse(bl._preflight_battle_start())
        self.assertEqual(bl.adb.taps, [])
        self.assertIn("好友申请", bl.summary)


class TestRunnablePlanShape(unittest.TestCase):
    """坑表 #10（2026-11-14）：`_battle_once` 只认 `"sequence"` 会把 IR 判成退役。

    DSL 编译产物是 `{"schema_version": 1, "atoms": [...]}`（`runner/dsl.compile_to_ir`），
    旧判据 `"sequence" in clickset` 直接落到"已退役"分支 → **一次点击都不发**。
    这里钉住三件事：IR 能进执行器、legacy 仍能进、真正的垃圾形状仍然被拦。
    """

    def _run_once(self, clickset):
        """跑一次 `_battle_once`，把 PlanRunner 换成只回 rc 的替身。"""
        bl = make_loop()
        bl.loops = 1
        bl.clickset = clickset
        bl.quest_dir = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")
        # make_loop() 只设了 _battle_once 用到的一部分属性（它原本只覆盖 AP/助战/
        # 结算路径）——这里补齐，否则会在构造 PlanRunner 参数时 AttributeError。
        bl.state_cb = lambda d: None
        bl.turn_cb = lambda t: None
        seen = {}

        class FakeRunner:
            def __init__(self, plan, quest_dir, **kw):
                seen["plan"] = plan
                seen["quest_dir"] = quest_dir

            def run(self):
                return 0, "fake"

        with mock.patch("plan_runner.PlanRunner", FakeRunner):
            rc = bl._battle_once(1)
        return rc, seen

    def test_ir_plan_with_atoms_is_runnable(self):
        """IR（atoms）必须进执行器——旧实现在这里返回 2 并报"已退役"。"""
        plan = {"schema_version": 1, "quest": "大空洞",
                "atoms": [{"op": "cancel"}]}
        rc, seen = self._run_once(plan)
        self.assertEqual(rc, 0)
        self.assertIs(seen["plan"], plan)      # 原样透传，不重排不包装

    def test_legacy_sequence_plan_still_runnable(self):
        """legacy 形状不能因为放宽而丢掉（9 关迁移前的旧 plan.json 仍在盘上）。"""
        plan = {"plan_version": 1, "quest": "大空洞", "sequence": []}
        rc, seen = self._run_once(plan)
        self.assertEqual(rc, 0)
        self.assertIs(seen["plan"], plan)

    def test_unknown_shape_returns_2_without_running(self):
        """既无 sequence 也无 atoms → rc=2，且**不进执行器**（不白跑一场）。"""
        for bad in ({"foo": 1}, [], None, "sequence"):
            with self.subTest(bad=bad):
                bl = make_loop()
                bl.loops = 1
                bl.clickset = bad
                bl.quest_dir = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")
                logs = []
                bl.log_cb = logs.append
                with mock.patch("plan_runner.PlanRunner") as ctor:
                    rc = bl._battle_once(1)
                self.assertEqual(rc, 2)
                ctor.assert_not_called()
                self.assertTrue(any("计划形状无法识别" in m for m in logs))

    def test_helper_matches_actions_dispatch(self):
        """判据必须与 `actions.plan_from_dict` 的分流一致（两处各写一套迟早对不上）。"""
        import actions as A
        ir = {"schema_version": 1, "quest": "q", "atoms": []}
        legacy = {"plan_version": 1, "quest": "q", "sequence": []}
        for p in (ir, legacy):
            self.assertTrue(BL.is_runnable_plan(p))
            # 执行器侧同样认它（不抛 PlanError）
            A.plan_from_dict(p, "<test>")
        self.assertFalse(BL.is_runnable_plan({"quest": "q"}))
        self.assertFalse(BL.is_runnable_plan(None))


if __name__ == "__main__":
    unittest.main(verbosity=2)
