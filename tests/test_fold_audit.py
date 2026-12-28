# -*- coding: utf-8 -*-
"""`runner/fold_audit.py` 的看门狗 + 折叠余量判据。

## 为什么要有这个文件

`runner/plan_equivalence.py` 的第二层是**弱证明**：技能模板用 `record_to_atoms
--fold` 从同一段录像、同一个 `fold=True` 生成，所以"模板 == 录像折出来的原子"
是自证。`runner/fold_audit.py` 用一个**不共享 fold 代码**的独立实现重算一遍，
并且量出每个折叠点的判定余量。这里把它的结论钉成回归测试。

它挡的是两类未来事故：
1. 有人改了 `record_to_atoms` 的折叠规则（窗口、容差、槽位判定）但没重生成模板
   → 独立实现和模板对不上，红；
2. 有人改了 `keymap.json` 的坐标（标定漂了）→ 同上，红；
3. 模板被手改（比如把某个 `target` 从 1 改成 2）→ 严格比会红
   （手工定稿的两关只比骨架，但骨架改动照样红）。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('quests')
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import fold_audit as FA  # noqa: E402


def _auditor():
    return FA.Auditor(FA._load_km(ROOT))


class TestEveryTemplateIsReproducible(unittest.TestCase):
    """所有技能模板都能被独立实现逐原子复现（fold 生成的严格比）。

    2026-12-16：关卡已同步为 2.1.9 运行目录里用户真机调优后的版本，
    下面两项模板与录像折叠结果不再逐原子一致，按现状钉成已知清单
    （不是放宽判据：不在清单里的模板仍然必须逐原子复现）。
    """

    #: 已知不可逐原子复现的模板 → (kind, mine, shipped, 原因)
    KNOWN_UNREPRODUCIBLE = {
        ("剑冠武藏", "jgwz_s1.json"): (
            "manual", 15, 9,
            "2.1.9 调优：改用 9 原子模板 jgwz_s1（note 为空、无 --fold 标记，"
            "manual 分支只比骨架；录像折叠结果仍是旧序列 wz_jg_s1 的 15 原子）"),
        ("骑冠诺亚", "qgnoah_s1.json"): (
            "fold", 7, 10,
            "2.1.9 调优：手工改为 10 原子（s2 加技3/技2、s3 加技2/技3、"
            "master 改技1），note 仍残留 --fold 标记，按 fold 严格比不等；"
            "录像折叠结果仍是旧 7 原子"),
    }

    def test_all_quests_reproduce(self):
        aud = _auditor()
        bad = []
        known = []
        checked = 0
        for qdir in sorted(os.listdir(os.path.join(ROOT, "quests"))):
            full = os.path.join(ROOT, "quests", qdir)
            if not os.path.isdir(full):
                continue
            for r in FA.audit_quest(full, aud):
                checked += 1
                if not r["ok"]:
                    item = (qdir, r["name"], r["kind"],
                            len(r["mine"]), len(r["shipped"]))
                    if (qdir, r["name"]) in self.KNOWN_UNREPRODUCIBLE:
                        known.append(item)
                    else:
                        bad.append("%s / %s（%s）：mine=%d shipped=%d"
                                   % item)
        self.assertGreater(checked, 0, "一份模板都没检查到——判据没生效")
        self.assertEqual(bad, [], "这些模板无法被独立实现复现：\n"
                         + "\n".join(bad))
        want_known = sorted(
            (q, n, v[0], v[1], v[2])
            for (q, n), v in self.KNOWN_UNREPRODUCIBLE.items())
        self.assertEqual(sorted(known), want_known,
                         "不可复现清单漂移了（同步/调优后请更新本清单与原因）")

    def test_fold_generated_templates_are_the_majority(self):
        """9 份 fold 生成 + 4 份手工定稿（`通用三面` 3 个回合 + 剑冠 jgwz_s1）。

        这个数字掉了说明判据被悄悄放宽了：要么有人把手工模板的 note 改掉让它们
        落到 manual 分支（只比骨架），要么 `--fold` 标记丢了。
        """
        aud = _auditor()
        kinds = {"fold": 0, "manual": 0}
        manual_quests = set()
        for qdir in sorted(os.listdir(os.path.join(ROOT, "quests"))):
            full = os.path.join(ROOT, "quests", qdir)
            if not os.path.isdir(full):
                continue
            for r in FA.audit_quest(full, aud):
                kinds[r["kind"]] += 1
                if r["kind"] == "manual":
                    manual_quests.add(qdir)
        # 2026-11-15：`终龙娘90++借杀狐` 删掉后带走它那 3 份 fold 模板
        # （zl_s1 / zl_s1b / zl_s2）→ 11 → 8。
        # 2026-11-16：`弓冠借提妈` 从 HOME 收进仓库，带来 2 份 fold 模板
        # （ag_t1_skills / ag_t2_master1）→ 8 → 10。
        # 2026-12-03：删掉 `大空洞` 与 `娄希三宝具`（各 3 份 manual），
        # 用 `通用三面` 顶替（同一套 3 个手工模板）→ manual 6 → 3；
        # fold 侧两关都不带自己的模板，仍是 10。
        # 2026-12-16：同步 2.1.9 运行目录调优后——剑冠武藏改用 9 原子模板
        # `jgwz_s1`（note 为空 ⇒ manual）→ manual 3 → 4；骑冠诺亚 `qgnoah_s1`
        # 手工改成 10 原子但 note 仍带 --fold ⇒ 仍归 fold，fold 侧 10 → 9。
        self.assertEqual(kinds["fold"], 9,
                         "fold 生成模板应当是 9 份，实际 %d" % kinds["fold"])
        self.assertEqual(kinds["manual"], 4,
                         "手工定稿模板应当是 4 份，实际 %d" % kinds["manual"])
        self.assertEqual(manual_quests, {"剑冠武藏", "通用三面"},
                         "手工定稿只应出现在剑冠武藏/通用三面，实际：%s"
                         % manual_quests)


class TestFoldMargins(unittest.TestCase):
    """折叠点的判定余量：每个 target 都必须明显比"折到前一个技能"更近。"""

    def test_every_target_fold_has_margin(self):
        aud = _auditor()
        thin = []
        total = 0
        for qdir in sorted(os.listdir(os.path.join(ROOT, "quests"))):
            full = os.path.join(ROOT, "quests", qdir)
            if not os.path.isdir(full):
                continue
            for r in FA.audit_quest(full, aud):
                total += len([m for m in r["margins"]
                              if m["kind"] == "target"])
                for m in FA.margin_problems(r["margins"]):
                    thin.append("%s / %s t=%s gap=%s prev=%s"
                                % (qdir, r["name"], m.get("t"),
                                   m.get("gap_ms"), m.get("prev_gap_ms")))
        self.assertGreater(total, 0, "一个 target 折叠点都没量到——判据没生效")
        self.assertEqual(thin, [],
                         "这些折叠点余量不足（窗口参数一抖就可能折错）：\n"
                         + "\n".join(thin))

    def test_margin_ratio_is_not_vacuous(self):
        """判据不能松到"什么都过"：构造一个必然不够的点，必须被抓出来。"""
        m = {"kind": "target", "gap_ms": 5900, "prev_gap_ms": 6000}
        self.assertTrue(FA.margin_problems([m]),
                        "gap=5900 prev=6000 应当判余量不足")
        ok = {"kind": "target", "gap_ms": 1500, "prev_gap_ms": 8000}
        self.assertFalse(FA.margin_problems([ok]))

    def test_swap_pairs_are_well_inside_window(self):
        """换人两击间隔必须远小于 SWAP_PAIR_MS（12000）。"""
        aud = _auditor()
        dts = []
        for qdir in sorted(os.listdir(os.path.join(ROOT, "quests"))):
            full = os.path.join(ROOT, "quests", qdir)
            if not os.path.isdir(full):
                continue
            for r in FA.audit_quest(full, aud):
                dts += [m["dt_ms"] for m in r["margins"]
                        if m["kind"] == "swap" and m["dt_ms"] is not None]
        for dt in dts:
            self.assertLess(dt, FA.SWAP_PAIR / 2.0,
                            "换人两击 %dms 离窗口 %dms 太近"
                            % (dt, FA.SWAP_PAIR))


class TestAuditorGeometry(unittest.TestCase):
    """独立实现的几何判定（防止它自己悄悄变成"什么都折不上"）。"""

    def test_nearest_x_ignores_y(self):
        """目标点击 y 实测在 471..522，keymap 记的是 420——只按 x 比。"""
        aud = _auditor()
        k, d = aud.nearest_x((420, 502), aud.t_slots, FA.T_SLOT_TOL)
        self.assertIsNotNone(k, "y=502 的点击应当能落到槽位上（只看 x）")

    def test_target_band_excludes_low_taps(self):
        """立绘带 y=450..640 之外的点不折（那是别的东西）。"""
        aud = _auditor()
        # 卡面在 y≈725，必须不是 target
        atoms, notes, margins = aud.audit(
            [{"t_ms": 0, "type": "tap", "x": 96, "y": 725},
             {"t_ms": 1000, "type": "tap", "x": 400, "y": 720}])
        self.assertEqual(margins, [])

    def test_promo_none_past_x900_is_still_a_target(self):
        """import_record 的 POPUP_PICK_ZONE 右边界是 x=900，第三格没有 promo。"""
        aud = _auditor()
        # 先放一个技能键，再放一个 x>900 的立绘带内点击（无 promo）
        atoms, notes, margins = aud.audit(
            [{"t_ms": 0, "type": "tap", "x": 887, "y": 722},
             {"t_ms": 1500, "type": "tap", "x": 1155, "y": 525}])
        self.assertTrue(atoms, "第一个点击应当被认成技能键")
        self.assertEqual(len(margins), 1, "x=1155 的点击应当折成 target")
        self.assertIsNotNone(margins[0]["slot"])

    def test_enemy_target_promo_is_never_a_target(self):
        """「给敌人选目标」也落在 y=498 那一行，靠 promo 排除，不靠几何猜。"""
        aud = _auditor()
        atoms, notes, margins = aud.audit(
            [{"t_ms": 0, "type": "tap", "x": 887, "y": 722},
             {"t_ms": 1500, "type": "tap", "x": 1155, "y": 525,
              "promo": "enemy_target"}])
        self.assertEqual(margins, [])

    def test_duplicate_skill_taps_merge(self):
        """同技能 2s 内连点只算一次（与真实现同口径）。"""
        aud = _auditor()
        atoms, notes, margins = aud.audit(
            [{"t_ms": 0, "type": "tap", "x": 887, "y": 722},
             {"t_ms": 700, "type": "tap", "x": 887, "y": 722}])
        self.assertEqual(len(atoms), 1, "连点应当合并成一个原子")
        self.assertTrue(any("合并" in n for n in notes))


if __name__ == "__main__":
    unittest.main()
