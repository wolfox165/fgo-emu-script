# -*- coding: utf-8 -*-
"""P1 import_record 离线单测（无需模拟器）。"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('example')
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
import import_record as ir  # noqa: E402

EXAMPLE = os.path.join(ROOT, "example")


def tap_at(t, x, y, dur=60):
    """构造一次 tap 的 operations（state=1 down, 同步帧, state=0 up）。"""
    return [
        {"timing": t, "operationId": "PutMultiTouch",
         "points": [{"id": 1, "x": x * 12, "y": y * 12, "state": 1}]},
        {"timing": t + 2, "operationId": "PutMultiTouch", "points": []},
        {"timing": t + dur, "operationId": "PutMultiTouch",
         "points": [{"id": 1, "x": x * 12, "y": y * 12, "state": 0}]},
    ]


def swipe_at(t, x1, y1, x2, y2, ms=200):
    return [
        {"timing": t, "operationId": "PutMultiTouch",
         "points": [{"id": 1, "x": x1 * 12, "y": y1 * 12, "state": 1}]},
        {"timing": t + ms // 2, "operationId": "PutMultiTouch",
         "points": [{"id": 1, "x": x2 * 12, "y": y2 * 12, "state": 1}]},
        {"timing": t + ms, "operationId": "PutMultiTouch",
         "points": [{"id": 1, "x": x2 * 12, "y": y2 * 12, "state": 0}]},
    ]


def make_record(ops, res=(1600, 900), name="syn"):
    return {"recordInfo": {"resolutionWidth": res[0],
                           "resolutionHeight": res[1],
                           "createTime": "2026-09-01"},
            "operations": ops}


def write_tmp(root, obj, fn=""):
    os.makedirs(root, exist_ok=True)
    p = os.path.join(root, fn or "tmp.record")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    return p


class TestRegions(unittest.TestCase):
    def test_gbk_record_imports_with_fallback(self):
        """C5（2026-09-07）：.record 为 GBK 编码（中文 Windows 其它工具产出）
        时 utf-8-sig 解码失败 → 回退 gbk 成功解析；旧实现直接 UnicodeDecodeError。"""
        root = os.path.join(ROOT, "tests", "_tmp", "import_gbk")
        os.makedirs(root, exist_ok=True)
        p = os.path.join(root, "gbk.record")
        # "测试" 的 GBK 字节（b2 e2 ca d4）——非法 UTF-8，必触发回退
        raw = ('{"recordInfo": {"resolutionWidth": 1600, "resolutionHeight": 900,'
               ' "createTime": "\u6d4b\u8bd5"}, "operations": []}'
               .encode("utf-8"))
        raw = raw.replace("\u6d4b\u8bd5".encode("utf-8"), b"\xb2\xe2\xca\xd4")
        with open(p, "wb") as f:
            f.write(raw)
        st = ir.import_record_file(p)
        self.assertEqual(st["res"], [1600, 900])
        self.assertEqual(st["segments"], [])

    def test_unknown_encoding_raises_clear_error(self):
        """C5：utf-8-sig 与 gbk 均失败 → 明确 ValueError（含文件名）。"""
        root = os.path.join(ROOT, "tests", "_tmp", "import_bad")
        os.makedirs(root, exist_ok=True)
        p = os.path.join(root, "bad.record")
        with open(p, "wb") as f:
            f.write(b"\xff\xfe\x00\x00\x00\x01")     # 两种编码都非法
        with self.assertRaises(ValueError) as cm:
            ir.import_record_file(p)
        self.assertIn("无法解析", str(cm.exception))

    def test_region_table(self):
        self.assertEqual(ir.region_role(1464, 742)[0], "ATK")
        self.assertEqual(ir.region_role(1007, 731)[0], "BAR")
        self.assertEqual(ir.region_role(1130, 499)[0], "DLG")      # 目标弹窗项 y≈498
        self.assertEqual(ir.region_role(1193, 502)[0], "DLG")      # C技能目标弹窗
        self.assertEqual(ir.region_role(1156, 519)[0], "DLG")      # 御主技目标弹窗
        self.assertEqual(ir.region_role(1499, 391)[0], "MASTER")   # 御主技能面板
        self.assertEqual(ir.region_role(390, 560)[0], "CARD")
        self.assertEqual(ir.region_role(1100, 602)[0], "CARD")
        # 歧义带：技能 c(313,716) / 卡最下沿(893,713)
        self.assertEqual(ir.region_role(313, 716)[0], "UNKNOWN")
        self.assertEqual(ir.region_role(893, 713)[1], "ambig_card_bar")
        # 敌人标签/目标切换带（2026-09-09）：点击=切目标，固定保留进段
        self.assertEqual(ir.region_role(301, 47)[0], "ENEMY")     # 骑冠诺亚现场
        self.assertEqual(ir.region_role(725, 51)[0], "ENEMY")     # 学姐月光现场
        self.assertEqual(ir.region_role(1100, 120)[0], "ENEMY")   # 敌3名牌（原 TOPR）
        self.assertEqual(ir.region_role(1500, 150)[0], "TOPR")    # 右侧菜单域不动
        self.assertEqual(ir.region_role(1102, 238)[0], "TOPR")    # np3 卡（y>235）
        # 宝具卡金色区点击提示
        self.assertEqual(ir.region_role(780, 350)[1], "maybe_np_card")

    def test_card5_coords_not_attack(self):
        """2026-09-05 复审：新几何第 5 卡中心 (1460,660) 必须归 CARD 而非 ATK。
        旧顺序 ATK 先于 CARD（x>=1300 & y>=650）会把"选第 5 卡"误编为攻击键，
        污染段边界并回放成攻击点击。"""
        self.assertEqual(ir.region_role(1460, 660)[0], "CARD")
        self.assertEqual(ir.region_role(1350, 660)[0], "CARD")   # 旧几何 1350
        self.assertEqual(ir.region_role(1420, 770)[0], "ATK")    # 真攻击键不动
        self.assertEqual(ir.region_role(1398, 736)[0], "ATK")


class TestSynthetic(unittest.TestCase):
    def test_turn_clip_two_segments(self):
        """技能x4 → 攻击 → 卡x3 → 技能x2 → 攻击 → 卡x3 → 结算点击x2。"""
        ops = []
        t = 1000
        for x in (77, 207, 313, 491):     # 技能 a/b/c/d（实际录点 y≈721-739）
            ops += tap_at(t, x, 724)
            t += 400
        ops += tap_at(t, 1398, 736)        # 攻击
        t += 500
        for x in (500, 820, 1140):         # 卡（窗口内，异槽防 dbltap 合并）
            ops += tap_at(t, x, 602)
            t += 400
        # 第二回合
        for x in (609, 697):
            ops += tap_at(t, x, 724)
            t += 400
        ops += tap_at(t, 1398, 736)
        t += 500
        for x in (500, 820, 1140):
            ops += tap_at(t, x, 602)
            t += 400
        # 结算（模拟场外点击）
        for x, y in ((800, 810), (1200, 817)):
            ops += tap_at(t, x, y)
            t += 500
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 2)
        for seg in st["segments"]:
            self.assertTrue(seg["has_attack"])
            self.assertEqual(seg["exit_hint"], "card_select")
        self.assertEqual(st["dropped_cards"], 6)
        self.assertEqual(len(st["tail"]), 2)
        for w in st["tail"]:
            self.assertEqual(w["why"], "fixed_run_without_attack")
        s1 = st["segments"][0]
        self.assertEqual(s1["gestures"][0]["t_ms"], 0)
        self.assertGreater(int(s1["end_ms"] - s1["start_ms"]), 0)
        atk = [g for g in s1["gestures"] if g["x"] == 1398]
        self.assertEqual(len(atk), 1)

    def test_card5_click_dropped_after_attack(self):
        """2026-09-05 复审：攻击后点击第 5 卡 (1460,660) 必须剥离（dropped），
        不得被旧 ATK 抢先误编为段内攻击手势。"""
        ops = []
        ops += tap_at(1000, 77, 724)        # 技能a
        ops += tap_at(2400, 1398, 736)      # 攻击（键位 y=736）
        ops += tap_at(3200, 1460, 660)      # 第5卡（新几何中心，x>=1300,y>=650）
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 1)
        seg = st["segments"][0]
        self.assertTrue(seg["has_attack"])
        self.assertEqual(st["dropped_cards"], 1)
        # 段内只有 技能+攻击 两个手势；第5卡点击不得成为第二击
        self.assertEqual(len(seg["gestures"]), 2)
        atk = [g for g in seg["gestures"] if g["x"] == 1398]
        self.assertEqual(len(atk), 1)
        xs = {g.get("x") for g in seg["gestures"]}
        self.assertNotIn(1460, xs)

    def test_np_select_tap_stripped_from_segment(self):
        """2026-09-05 娄希三宝具（用户定案）：段内"攻击后 <=8s、np 区
        (x>=1050,y<=330)点击"（np 卡选中 (1107,253)）属出卡操作——一概删除
        由出卡行接管（段已选 np 卡 + 出卡行再点 = 取消选中 → 只剩 2 张）。"""
        ops = []
        ops += tap_at(1000, 77, 724)        # 技能a
        ops += tap_at(3000, 1398, 736)      # 攻击
        ops += tap_at(4200, 1107, 253)      # np 卡选中（选卡窗口内 → 删除）
        ops += tap_at(6000, 500, 602)       # 卡1（窗口内 → dropped）
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 1)
        seg = st["segments"][0]
        self.assertEqual(len(seg["gestures"]), 2)     # 技能+攻击，无 np 点击
        self.assertTrue(seg["has_attack"])
        self.assertEqual(st["dropped_cards"], 2)      # np点击 + 卡1
        whys = {s.get("why") for s in st["suspicious"]}
        self.assertNotIn("np_select_stripped", whys)

    def test_unknown_does_not_break_run(self):
        """UNKNOWN/窗口外点击不打断游程：战斗前点击并入含攻击的段，只进 suspicious。"""
        ops = []
        ops += tap_at(1000, 1100, 740)    # 战斗前（疑似场外 BAR 点击）
        ops += tap_at(2000, 1200, 745)
        ops += tap_at(2400, 780, 350)     # 疑似宝具区点击 → suspicious
        ops += tap_at(3000, 77, 718)      # 战斗开始技能
        ops += tap_at(3400, 1398, 736)    # 攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"),
                      make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 1)
        self.assertEqual(len(st["tail"]), 0)
        self.assertTrue(st["segments"][0]["has_attack"])
        whys = {s["why"] for s in st["suspicious"]}
        self.assertIn("maybe_np_card", whys)

    def test_card_outside_window_dropped(self):
        """技能→(误点卡区)→技能→攻击：窗口外卡区点击按用户定案"出卡操作一概
        删除"处理（dropped，不再进 suspicious —— 正常出卡不构"可疑"）；
        歧义带的技能键点击（313,716≈c）仍被提升进段，不滞留可疑。"""
        ops = []
        ops += tap_at(1000, 207, 722)
        ops += tap_at(1500, 1000, 602)    # 窗口外卡区点击（弹窗区外）
        ops += tap_at(2000, 313, 716)     # 歧义带（技能c，±28px 命中 → 提升）
        ops += tap_at(2500, 1398, 736)    # 攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"),
                      make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(st["dropped_cards"], 1)
        whys = [s["why"] for s in st["suspicious"]]
        self.assertNotIn("card_outside_window", whys)
        self.assertNotIn("ambig_card_bar", whys)
        seg = st["segments"][0]
        self.assertEqual(len(seg["gestures"]), 3)     # 技能b + 技能c(提升) + 攻击
        promo = [g for g in seg["gestures"] if g.get("promo") == "skill_key"]
        self.assertEqual(len(promo), 1)
        self.assertEqual((promo[0]["x"], promo[0]["y"]), (313, 716))

    def test_dblclick_merged(self):
        ops = []
        ops += tap_at(1000, 207, 722)
        ops += tap_at(1200, 207, 722)     # 同点 <800ms → dbltap
        ops += tap_at(2000, 1398, 736)
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"),
                      make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        types = [g["type"] for g in st["segments"][0]["gestures"]]
        self.assertEqual(types, ["dbltap", "tap"])

    def test_resolution_fallback(self):
        rec = make_record([], res=(0, 0))
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), rec)
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(st["res"], [1600, 900])

    def test_merged_records_offset(self):
        r1_ops = (tap_at(1000, 77, 718) + tap_at(2000, 1398, 736)
                  + tap_at(2600, 500, 602) + tap_at(3000, 820, 602)
                  + tap_at(3400, 1140, 602))
        r1 = make_record(r1_ops)
        r2 = make_record(tap_at(500, 609, 724) + tap_at(1000, 1398, 736))
        merged = {"recordInfo": r1["recordInfo"], "mergedRecords": [r1, r2]}
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), merged)
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 2)
        s1, s2 = st["segments"][0], st["segments"][1]
        self.assertEqual(s1["start_ms"], 1000)
        self.assertEqual(st["dropped_cards"], 3)
        # r1 最后 op timing=3460(up) → r2 base=3460；r2 首手势 500 → 绝对 3960
        self.assertEqual(s2["start_ms"], 3960)

    def test_no_attack_record_legal(self):
        """只录技能（无攻击）的 record：segments 空、点击全在 tail。"""
        ops = tap_at(1000, 77, 718) + tap_at(1600, 207, 722)
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"),
                      make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(st["segments"], [])
        self.assertEqual(len(st["tail"]), 2)


    def test_popup_pick_promoted_into_segment(self):
        """2026-09-04：FGO 目标类技能 →"请选择对象"从者选择弹窗 →
        选中点击落选卡带 (390,560)/宝具区 (421,484)——旧逻辑当卡点击/可疑剥离
        → 回放弹窗永不关闭、后续点击全部打在底板上（22:04 实跑现场：d 未释放、
        e 弹窗后全部错位）。修复：不在攻击窗口 + 距上一技能 ≤3.5s + 弹窗区
        x280-900/y450-650 → 保留进段（promo=target_pick）。"""
        ops = []
        t = 1000
        for x, y in ((77, 718), (481, 729), (609, 724), (697, 727),
                     (900, 737), (1109, 739)):
            ops += tap_at(t, x, y)          # 技能 a/b-c/d/e/f/g/i
            t += 200
            ops += tap_at(t, 390, 560)      # 从者选择（希耶尔）
            t += 200
        ops += tap_at(t, 1398, 736)          # 攻击
        t += 400
        for x in (500, 820, 1140):           # 窗口内卡点击（剥离）
            ops += tap_at(t, x, 602)
            t += 300
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"),
                      make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 1)
        seg = st["segments"][0]
        picks = [g for g in seg["gestures"] if g.get("promo") == "target_pick"]
        self.assertEqual(len(picks), 6)                       # 全部保留
        for g in picks:
            self.assertEqual((g["x"], g["y"]), (390, 560))
        self.assertEqual(st["dropped_cards"], 3)              # 攻击后卡点击照常剥离
        self.assertEqual(st["suspicious"], [])

    def test_popup_pick_not_promoted_after_attack(self):
        """攻击之后的不在窗口卡点击仍是可疑（不得误当弹窗选中）。"""
        ops = []
        ops += tap_at(1000, 77, 718)
        ops += tap_at(1500, 1398, 736)       # 攻击
        ops += tap_at(1800, 700, 602)        # 卡点击（窗口内 → 剥离）
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"),
                      make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(st["dropped_cards"], 1)
        self.assertEqual(st["suspicious"], [])   # 窗口内剥离不算可疑


class TestRealRecords(unittest.TestCase):
    def test_5bao_record(self):
        p = os.path.join(EXAMPLE, "5宝水摩根杀狐不换人.record")
        st = ir.import_record_file(p)
        self.assertTrue(len(st["segments"]) >= 2)
        for seg in st["segments"]:
            self.assertTrue(seg["has_attack"])
        # 2026-09-05 用户定案：出卡操作一概删除（窗口内+外都计入 dropped，
        # 不再进 suspicious）→ 原 6 + 4 条窗口外卡点击 = 10
        self.assertEqual(st["dropped_cards"], 10)
        self.assertEqual(len(st["tail"]), 0)
        self.assertEqual(st["suspicious"], [])

    def test_senpai_record_merged(self):
        p = os.path.join(EXAMPLE, "学姐杀狐2T月光.record")
        st = ir.import_record_file(p)
        self.assertEqual(st["segments"], [])   # 无攻击 → 无战斗段（合法）
        # 2026-09-04：该记录含"请选择对象"从者选择点击（弹窗区），已保留在 tail
        # （promo=target_pick），不再当可疑剥离；2026-09-09：顶部敌人标签点击
        # (725,51) 由 suspicious（unknown_region）改为 tail 固定手势
        # （promo=enemy_target）→ 可疑列表应为空。
        self.assertEqual(st["suspicious"], [])
        picks = [w for w in st["tail"] if w.get("promo") == "target_pick"]
        self.assertEqual(len(picks), 6)
        enemy = [w for w in st["tail"] if w.get("promo") == "enemy_target"]
        self.assertEqual(len(enemy), 1)
        self.assertEqual((enemy[0]["x"], enemy[0]["y"]), (725, 51))
        self.assertEqual(enemy[0]["why"], "pre_first_attack_fixed_run")
        self.assertGreater(len(st["tail"]), 0)


class TestMasterSwapPick(unittest.TestCase):
    """2026-09-05 诺亚关现场：御主技能3（换人服·前后排换人）点击后弹窗内的
    两次选择点击 (689,440)/(920,439)——旧判定落 maybe_np_card（y440 出
    POPUP_PICK_ZONE 下缘 450、x920 出右缘 900）且 3.5s 窗口短于实测 3.59s →
    两击全进 suspicious → 段内无点击 → 换人弹窗永不关闭 → 流程卡死。
    修复：MASTER_SWAP_ZONE (280,340,1480,650) + 上一手势 MASTER 且 ≤6s →
    提升为固定段手势（promo=swap_pick）。"""

    def test_swap_picks_promoted_into_segment(self):
        ops = []
        ops += tap_at(1000, 1490, 384)      # 御主技能1
        ops += tap_at(3000, 1362, 385)      # 御主技能3（换人）
        ops += tap_at(6588, 689, 440)       # 换人弹窗选1（距技能3 3.588s）
        ops += tap_at(8542, 920, 439)       # 换人弹窗选2（再 1.954s）
        ops += tap_at(12000, 1444, 746)     # 攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 1)
        self.assertEqual(st["suspicious"], [])
        self.assertEqual(st["dropped_cards"], 0)
        gs = st["segments"][0]["gestures"]
        self.assertEqual(len(gs), 5)                       # 技1+技3+两次换人+攻击
        swap = [g for g in gs if g.get("promo") == "swap_pick"]
        self.assertEqual(len(swap), 2)
        self.assertEqual((swap[0]["x"], swap[0]["y"]), (689, 440))
        self.assertEqual((swap[1]["x"], swap[1]["y"]), (920, 439))
        self.assertLess(swap[0]["t_ms"], swap[1]["t_ms"])  # 段内相对时间保序

    def test_swap_pick_outside_window_stays_suspicious(self):
        """距御主技能 >6s 的弹窗带点击：不提升（保守进 suspicious 人工核对）。"""
        ops = []
        ops += tap_at(1000, 1362, 385)      # 御主技能3（换人）
        ops += tap_at(10000, 689, 440)      # 9s 后（窗口 6s 之外）
        ops += tap_at(16000, 1444, 746)     # 攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["suspicious"]), 1)
        self.assertEqual(len(st["segments"][0]["gestures"]), 2)  # 技能+攻击

    def test_swap_pick_not_misclassify_real_card_picks(self):
        """攻击窗口内的真选卡点击仍剥离（dropped），不得被 swap_pick 抢进段。"""
        ops = []
        ops += tap_at(1000, 1362, 385)      # 御主技能3
        ops += tap_at(2000, 1398, 736)      # 攻击
        ops += tap_at(3000, 500, 602)       # 真选卡点击（窗口内）
        ops += tap_at(3500, 820, 602)
        ops += tap_at(9000, 1444, 746)      # 段尾攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(st["dropped_cards"], 2)
        # 选卡窗口把固定游程切成两段：段1=技能+攻击，段2=段尾攻击；无换人提升
        self.assertEqual(len(st["segments"]), 2)
        self.assertEqual(len(st["segments"][0]["gestures"]), 2)
        self.assertEqual(len(st["segments"][1]["gestures"]), 1)
        self.assertEqual(len(st["suspicious"]), 0)


class TestEnemyTargetPick(unittest.TestCase):
    """2026-09-09 骑冠诺亚 merged_script(1) 现场（15:40 导入预览
    `[susp] t=6712 (301,47) unknown_region`）：点击敌人名牌切换攻击目标的操作
    被旧 region_role 归 UNKNOWN → suspicious → 段内缺少目标切换 → 回放攻击
    打错目标（学姐月光记录 (725,51) 同源，多年未暴露=目标恰好未换）。
    历史：2026-09-04/05 的"弹窗点击提升"只覆盖 y340..650 的弹窗区
    （popup_pick/swap_pick），顶部敌人标签带从未被识别 → 系统性吞掉。
    修复：ROLE_ENEMY 带（x 60..1400 × y<=235，避开 np 卡 y238+ 与右侧菜单
    x>=1410）+ 固定分支保留（promo=enemy_target，选卡窗口内与 np 同规则删除）。"""

    def test_enemy_tag_first_in_segment(self):
        """回合开始先切目标再技能 → 段首保留 (301,47)（骑冠诺亚现场形态）。"""
        ops = []
        ops += tap_at(1000, 301, 47)        # 切换目标（回合开始，现场形态）
        ops += tap_at(3000, 992, 724)       # 技能
        ops += tap_at(6000, 1103, 725)
        ops += tap_at(9000, 1411, 755)      # 攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(st["suspicious"], [])
        self.assertEqual(len(st["segments"]), 1)
        gs = st["segments"][0]["gestures"]
        self.assertEqual(len(gs), 4)
        self.assertEqual((gs[0]["x"], gs[0]["y"]), (301, 47))
        self.assertEqual(gs[0].get("promo"), "enemy_target")
        self.assertEqual(gs[0]["t_ms"], 0)              # 段从目标切换开始

    def test_enemy_tag_mid_segment_kept_in_order(self):
        """技能后、攻击前切目标（学姐月光形态）→ 保序进段。"""
        ops = []
        ops += tap_at(1000, 992, 724)       # 技能
        ops += tap_at(3000, 725, 51)        # 切目标
        ops += tap_at(6000, 1411, 755)      # 攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(st["suspicious"], [])
        gs = st["segments"][0]["gestures"]
        self.assertEqual(len(gs), 3)
        self.assertEqual((gs[1]["x"], gs[1]["y"]), (725, 51))
        self.assertEqual(gs[1].get("promo"), "enemy_target")

    def test_enemy_tag_in_card_window_dropped(self):
        """攻击后 8s 内（选卡窗口）的敌人带点击 → 与 np 卡同规则删除；
        目标切换在 command 阶段才有意义（出卡后攻击目标已锁定）。"""
        ops = []
        ops += tap_at(1000, 992, 724)       # 技能
        ops += tap_at(2000, 1398, 736)      # 攻击
        ops += tap_at(3000, 301, 47)        # 攻击后 1s：选卡窗口内
        ops += tap_at(3500, 500, 602)       # 真选卡
        ops += tap_at(4000, 820, 602)
        ops += tap_at(9000, 1411, 755)      # 段尾攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(st["suspicious"], [])
        self.assertEqual(len(st["segments"]), 2)         # 选卡窗口切分两段
        enemy = [g for seg in st["segments"]
                 for g in seg["gestures"]
                 if g.get("promo") == "enemy_target"]
        self.assertEqual(enemy, [])
        self.assertEqual(st["dropped_cards"], 3)         # 1 敌人带 + 2 真选卡


class TestSourceProvenance(unittest.TestCase):
    """2026-09-13（用户需求 4）：段库必须能看出「从哪份 .record 导入」。

    背景：用户裁定 **<LDPlayer-root>\\LDPlayer14\\vms\\operationRecords 才是最新录制的
    权威来源，工程 example/ 的旧拷贝全部作废**；旧段库只记文件名 → 无法判断是否最新。
    现在段库 JSON 记 source_path/source_mtime/source_size/source_sha256_16，
    preview 首行打印来源，GUI 记录步详情显示 ld14 路径。
    """

    def test_source_provenance_recorded(self):
        ops = tap_at(1000, 313, 716) + tap_at(2000, 1398, 736)
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops),
                      fn="prov.record")
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertTrue(st["source_path"].endswith("prov.record"))
        self.assertGreater(st["source_size"], 0)
        self.assertGreater(st["source_mtime"], 0)
        self.assertEqual(len(st["source_sha256_16"]), 16)
        txt = ir.preview_text(st)
        self.assertIn("source=", txt)
        self.assertIn("sha256=", txt)

    def test_provenance_distinguishes_different_files(self):
        a = write_tmp(os.path.join(ROOT, "tests", "_tmp"),
                      make_record(tap_at(1000, 77, 718)), fn="prov_a.record")
        b = write_tmp(os.path.join(ROOT, "tests", "_tmp"),
                      make_record(tap_at(1000, 207, 722)), fn="prov_b.record")
        try:
            sa = ir.import_record_file(a)
            sb = ir.import_record_file(b)
        finally:
            os.remove(a)
            os.remove(b)
        self.assertNotEqual(sa["source_sha256_16"], sb["source_sha256_16"])


class TestTurnSplitAndCardBand(unittest.TestCase):
    """2026-09-13 审查修复（第 25 轮）：
    #2 选卡窗口（8s）外的卡点击必须**关闭当前含攻击游程**——否则两回合并成一段
       （实测复现：1 段含 2 个 ATK），回放时第二回合技能/攻击被注入到选卡界面；
    #5 `region_role` CARD 带左界 280 与权威卡几何（卡1 中心 x=180 / 卡面 85..275）
       不一致 → "点卡1"被判 BAR（技能条）保留进段 → 回放时选卡界面多点一次卡。
    """

    def test_region_card1_band_is_card_not_bar(self):
        self.assertEqual(ir.region_role(180, 660)[0], "CARD")   # 旧实现 = BAR
        self.assertEqual(ir.region_role(250, 660)[0], "CARD")
        self.assertEqual(ir.region_role(1460, 660)[0], "CARD")  # 卡5 不回归
        # 卡面下沿 y690..720（与技能行重叠）→ 歧义区，不再静默归 BAR
        self.assertEqual(ir.region_role(180, 700),
                         ("UNKNOWN", "ambig_card_bar"))
        # 技能九键一律不得被判成 CARD（否则技能会被当出卡操作剥离）
        for x, y in ((77, 718), (207, 722), (313, 716), (491, 720),
                     (590, 720), (710, 720), (883, 726), (997, 721),
                     (1110, 726)):
            self.assertNotEqual(ir.region_role(x, y)[0], "CARD", (x, y))

    def test_skill_key_a_still_promoted_into_segment(self):
        """歧义区扩大后，技能键 a(77,718) 行为不回归：region_role 判 UNKNOWN，
        但 _run_split 经 match_skill_key 提升进段（promo=skill_key），不进 suspicious。"""
        ops = tap_at(1000, 77, 718) + tap_at(2000, 1398, 736)
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 1)
        promo = [g for g in st["segments"][0]["gestures"]
                 if g.get("promo") == "skill_key"]
        self.assertEqual(len(promo), 1)
        self.assertEqual((promo[0]["x"], promo[0]["y"]), (77, 718))
        self.assertEqual(st["suspicious"], [])

    def test_out_of_window_card_closes_attack_run(self):
        """两个回合（卡点击落在窗口外）→ 必须切成两段，各含 1 个攻击键。
        旧实现：1 段含 2 个 ATK（第二回合技能会在选卡界面回放）。"""
        ops = []
        ops += tap_at(1000, 313, 716)       # T1 技能
        ops += tap_at(2000, 1398, 736)      # T1 攻击
        ops += tap_at(12000, 180, 660)      # T1 卡点击（>8s，窗口外）
        ops += tap_at(12300, 500, 660)
        ops += tap_at(14000, 207, 722)      # T2 技能（旧实现被并进同一段）
        ops += tap_at(16000, 1411, 755)     # T2 攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 2, st["segments"])
        for seg in st["segments"]:
            self.assertTrue(seg["has_attack"])
            atk = [g for g in seg["gestures"]
                   if (g.get("x"), g.get("y")) in ((1398, 736), (1411, 755))]
            self.assertEqual(len(atk), 1, seg)
        # 第二回合技能不得出现在第一段里
        s1_pos = [(g.get("x"), g.get("y")) for g in st["segments"][0]["gestures"]]
        self.assertNotIn((207, 722), s1_pos)
        self.assertEqual(st["warnings"], [])

    def test_out_of_window_card_before_attack_keeps_run(self):
        """攻击**之前**的窗口外卡区点击仍不打断游程（技能不被丢进 tail）。"""
        ops = []
        ops += tap_at(1000, 207, 722)       # 技能 b
        ops += tap_at(1500, 1000, 602)      # 窗口外卡区点击（无攻击在前）
        ops += tap_at(2000, 313, 716)       # 技能 c（歧义带提升）
        ops += tap_at(2500, 1398, 736)      # 攻击
        p = write_tmp(os.path.join(ROOT, "tests", "_tmp"), make_record(ops))
        try:
            st = ir.import_record_file(p)
        finally:
            os.remove(p)
        self.assertEqual(len(st["segments"]), 1)
        self.assertEqual(len(st["segments"][0]["gestures"]), 3)
        self.assertEqual(st["tail"], [])

    def test_multi_attack_run_warns(self):
        """安全网：若某段仍含 >1 个攻击键 → store.warnings 明确告警（不静默）。"""
        segs = [{"gesture_raw": [
            {"t_ms": 100, "type": "tap", "x": 313, "y": 716, "_role": "BAR"},
            {"t_ms": 200, "type": "tap", "x": 1398, "y": 736, "_role": "ATK"},
            {"t_ms": 9000, "type": "tap", "x": 207, "y": 722, "_role": "BAR"},
            {"t_ms": 9500, "type": "tap", "x": 1411, "y": 755, "_role": "ATK"},
        ]}]
        out, warnings = ir._finalize_segments(segs)
        self.assertEqual(len(out), 1)
        self.assertEqual(len(warnings), 1)
        self.assertIn("2 个攻击键", warnings[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
