# -*- coding: utf-8 -*-
"""S2-B3：归一键位 + 设备档案（gui/geom.py）。

三条不许悄悄变的东西：

1. **迁移是"只改形式、不改值"**：`geom.load_keymap()` 解析出来的像素必须与迁移前
   写死的像素**逐键相同**（1600x900）。这是整块 B3 的验收线——归一化最容易在
   四舍五入上错 1px，而 1px 在执行层就是"技能没放出来"。
2. **容错必须双向**：文件里写 0~1 按归一化解释；写 1420 这种旧像素值也必须能跑
   （按基准分辨率解释再缩放）。否则手改一个数值就会静默偏到屏幕外。
3. **坐标键必须显式声明**：新增一个坐标键却忘了加进 `COORD_SCHEMA`，换分辨率时
   它就会被漏掉——所以用"扫 keymap 找像坐标却没声明的键"来兜。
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
TMP = os.path.join(ROOT, "tests", "_tmp", "geom")
sys.path.insert(0, os.path.join(ROOT, "gui"))
sys.path.insert(0, os.path.join(ROOT, "runner"))
import geom  # noqa: E402
import cv as cv_lib  # noqa: E402

KEYMAP = os.path.join(ROOT, "gui", "keymap.json")

#: 迁移前的像素值（B3 之前 keymap.json 里写死的那些数）。收敛点：分辨率一变就得重算，
#: 所以只钉"换算链是恒等的"，不钉全部 150 个坐标。
PINNED = {
    "attack": (1420, 770),
    "target": (808, 498),
    "top_right": (1138, 262),
    "skill_keys.a": (77, 718),
    "skill_keys.i": (1110, 726),
    "np_slots.slots.np1": (515, 245),
    "np_slots.slots.np3": (1102, 238),
    "enemy_targets.enemy_1": (193, 420),
    "loop.team_start": (1450, 810),
    "loop.friend_request_end_tap": (412, 767),
}


def _dig(d, dotted):
    cur = d
    for part in dotted.split("."):
        cur = cur[part]
    return cur


class TestDevice(unittest.TestCase):
    def test_device_profile_consistent_with_cv(self):
        """设备档案的基准分辨率必须与画面库一致（同一套坐标基准）。"""
        dev = geom.load_device()
        self.assertEqual(tuple(dev["reference_resolution"]),
                         tuple(cv_lib.load().get("resolution") or (1600, 900)))
        self.assertGreater(int(dev["resolution"][0]), 0)
        self.assertGreater(int(dev["resolution"][1]), 0)

    def test_missing_device_falls_back(self):
        dev = geom.load_device(os.path.join(TMP, "nope.json"))
        self.assertEqual(tuple(dev["reference_resolution"]), (1600, 900))
        self.assertEqual(tuple(dev["resolution"]), (1600, 900))


class TestConversion(unittest.TestCase):
    def test_fraction_and_legacy_px_both_work(self):
        self.assertEqual(geom.to_px_pt([0.8875, 0.855556]), (1420, 770))
        # 旧像素值（>1）按基准分辨率解释 → 同分辨率下恒等
        self.assertEqual(geom.to_px_pt([1420, 770]), (1420, 770))

    def test_roundtrip_is_exact_at_reference(self):
        for pt in ((1420, 770), (77, 718), (60, 560), (1460, 660), (1535, 515)):
            frac = geom.to_frac_pt(pt)
            self.assertEqual(geom.to_px_pt(frac), pt, (pt, frac))

    def test_scales_to_other_resolution(self):
        got = geom.to_px_pt([0.8875, 0.855556], resolution=(1280, 720))
        self.assertEqual(got, (1136, 616))
        # 旧像素值也要按"基准 → 当前"缩放，而不是当成屏幕外的 1420
        got2 = geom.to_px_pt([1420, 770], resolution=(1280, 720))
        self.assertEqual(got2, (1136, 616))

    def test_bad_values_pass_through(self):
        self.assertEqual(geom.resolve_value("pt", "不是坐标"), "不是坐标")
        self.assertEqual(geom.resolve_value("pt", [1, 2, 3]), [1, 2, 3])
        self.assertEqual(geom.resolve_value("pt_map", {"a": "x"}), {"a": "x"})


class TestKeymapResolution(unittest.TestCase):
    def setUp(self):
        with open(KEYMAP, encoding="utf-8-sig") as f:
            self.raw = json.load(f)
        self.km = geom.load_keymap()

    def test_pinned_pixels_match_legacy(self):
        """★ 迁移证明：归一化后解析出来的像素 == B3 之前写死的像素。"""
        for path, want in PINNED.items():
            got = _dig(self.km, path)
            if isinstance(got, dict):
                got = (got.get("x"), got.get("y"))
            self.assertEqual(tuple(int(v) for v in got), want, path)

    def test_all_cards_and_badges(self):
        cards = self.km["card_slots_layout"]["cards"]
        badges = self.km["card_slots_layout"]["badges"]
        self.assertEqual([tuple(c) for c in cards],
                         [(180 + 320 * i, 660) for i in range(5)])
        self.assertEqual([tuple(b) for b in badges],
                         [(255 + 320 * i, 515) for i in range(5)])

    def test_non_coordinates_untouched(self):
        """尺寸/容差/开关/备注不许被换算（换算错这里会静默改行为）。"""
        self.assertEqual(self.km["resolution"], [1600, 900])
        self.assertEqual(self.km["np_slots"]["box"], [90, 110])
        self.assertEqual(self.km["attack_box_tol"], [110, 95])
        self.assertEqual(self.km["np_slots"]["gold_min"],
                         self.raw["np_slots"]["gold_min"])
        self.assertEqual(self.km["command_confirm_polls"],
                         self.raw["command_confirm_polls"])
        self.assertEqual(self.km["enemy_targets"].get("default_target"),
                         "enemy_3")
        self.assertEqual(self.km["loop"]["settlement_back_enabled"],
                         self.raw["loop"]["settlement_back_enabled"])

    def test_notes_survive(self):
        """注释/名称字段必须原样保留（它们是标定来源，丢了就查不到出处）。"""
        self.assertEqual(self.km["attack"].get("name"), "攻击")
        self.assertIn("_note", self.km["attack"])

    def test_shipped_keymap_is_normalized(self):
        """仓库里的坐标必须已经是 0~1（迁移完整性；漏一个就是换分辨率时错位）。"""
        bad = []
        for path, kind in geom.COORD_SCHEMA:
            v = _dig(self.raw, path)
            vals = []
            if kind in ("pt", "pt_list"):
                vals = v if kind == "pt" else v
                pts = [vals] if kind == "pt" else list(vals)
            elif kind == "pt_dict":
                pts = [(v.get("x"), v.get("y"))]
            elif kind == "pt_map":
                pts = [p for p in v.values()
                       if isinstance(p, (list, tuple)) and len(p) == 2]
            else:
                pts = []
            for pt in pts:
                if not all(abs(float(x)) <= 1.0 for x in pt):
                    bad.append((path, tuple(pt)))
        self.assertEqual(bad, [], "这些坐标还没归一化：%r" % (bad[:5],))

    def test_coord_schema_covers_every_coordinate_looking_key(self):
        """漂移守卫：keymap 里"看着像坐标"的键必须都在 COORD_SCHEMA 里。"""
        def walk(d, prefix=""):
            out = []
            for k, v in d.items():
                if str(k).startswith("_"):
                    continue
                p = prefix + str(k)
                if isinstance(v, dict) and isinstance(v.get("x"), (int, float)) \
                        and isinstance(v.get("y"), (int, float)):
                    out.append(p)
                elif isinstance(v, (list, tuple)) and len(v) == 2 and all(
                        isinstance(i, (int, float)) and not isinstance(i, bool)
                        for i in v):
                    out.append(p)
                elif isinstance(v, list) and v and all(
                        isinstance(i, (list, tuple)) and len(i) == 2
                        and all(isinstance(x, (int, float)) for x in i)
                        for i in v):
                    out.append(p)
                elif isinstance(v, dict):
                    if p in declared_map:
                        out.append(p)      # 声明为 pt_map 的父键整体算一个坐标集
                    else:
                        out.extend(walk(v, p + "."))
            return out

        declared_map = {p for p, k in geom.COORD_SCHEMA if k == "pt_map"}
        found = set(walk(self.raw))
        declared = set(geom.coord_paths())
        exempt = {p for p in found if any(
            p == x or p.endswith("." + x) for x in geom.NOT_COORDS)}
        undeclared = sorted(found - declared - exempt)
        self.assertEqual(undeclared, [],
                         "这些像坐标的键没进 COORD_SCHEMA（换分辨率会漏它们）：%r"
                         % (undeclared,))

    def test_normalize_is_idempotent(self):
        once = geom.normalize_keymap(self.raw)
        twice = geom.normalize_keymap(once, reference=(1600, 900))
        # 已经 <=1 的值不该再被除一次
        self.assertEqual(_dig(once, "attack")["x"], _dig(twice, "attack")["x"])
        self.assertEqual(_dig(once, "skill_keys.a"), _dig(twice, "skill_keys.a"))

    def test_temp_keymap_with_fractions(self):
        os.makedirs(TMP, exist_ok=True)
        p = os.path.join(TMP, "km.json")
        try:
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"attack": {"x": 0.8875, "y": 0.855556},
                           "loop": {"team_start": [0.90625, 0.9]}}, f)
            km = geom.load_keymap(p)
            self.assertEqual((km["attack"]["x"], km["attack"]["y"]), (1420, 770))
            self.assertEqual(tuple(km["loop"]["team_start"]), (1450, 810))
        finally:
            shutil.rmtree(TMP, ignore_errors=True)


class TestPerceptionUsesResolvedKeymap(unittest.TestCase):
    """真回归：`np_slots_at` 不带参数时走 keymap——B3 迁移后必须仍然是像素。

    这条是 2026-11-07 真踩到的坑：keymap 改成 0~1 后 `np_slots_at` 里的
    `int(0.32)=0` 把三个宝具位全框到左上角 → 宝具就绪恒为空，而单测因为都
    显式传 slots 而全绿。**46 帧黄金回放**（replay.py）当场报 2 处 np 不一致。
    """

    def test_default_path_detects_np3(self):
        import phase_detect as pd
        img = pd.load_frame(os.path.join(ROOT, "tests", "fixtures",
                                         "np3_cutin_fixture.png"))
        out = pd.np_slots_at(img)          # 不传 slots → 读 keymap
        self.assertIn("np3", [r["id"] for r in out], out)
        # 坐标必须落在屏幕内（归一化没还原的话会是 (0,0)）
        for r in out:
            self.assertGreater(r["x"], 100, r)
            self.assertGreater(r["y"], 100, r)


if __name__ == "__main__":
    unittest.main(verbosity=2)
