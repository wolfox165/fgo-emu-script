# -*- coding: utf-8 -*-
"""S3-3 第二半：`record → 技能序列`提取器（`runner/record_to_atoms.py`）。

用**真实录像**（`quests/大空洞/record_store/*.json`）钉住三件事：

1. 技能手势被正确翻译成 `use_servant_skill(从者, 技能)`（按 keymap 几何）；
2. 攻击手势**不算原子**，只标记（攻击由 `pick.attack` 承担）；
3. **任何映射不了的手势都拒绝提取**并点名——宁可说"这段还提不出来"，
   也不能悄悄丢掉动作（丢动作的模板会点歪，比不能生成更糟）。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'quests')
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))
import geom  # noqa: E402
import record_to_atoms as R2A  # noqa: E402

QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")
SRC = "娄希C夏借乌蝇哥三宝具.record"


def km():
    return geom.load_keymap()


class TestGestureMapping(unittest.TestCase):
    def test_skill_gesture_becomes_atom(self):
        k = km()
        pos = k["skill_keys"]["g"]           # g = 从者3 技能1
        atoms, info = R2A.gestures_to_atoms(
            [{"x": pos[0], "y": pos[1], "type": "tap"}], k)
        self.assertEqual(atoms, [{"op": "use_servant_skill",
                                  "servant": 3, "skill": 1}])
        self.assertFalse(info["attack"])
        self.assertEqual(info["unmapped"], [])

    def test_repeated_skill_tap_collapses_to_one_atom(self):
        """同一技能键的连点（700ms 内）只能算**一次**施放（2026-11-08 真机）。

        现场：录像 S2 在 (225,713) 上先 dbltap 再 tap（相隔 707ms），旧实现翻成
        两个「从者1技能2」→ IR 同回合连放两次 → 第二个撞 CD（skill_unavailable）。
        技能 CD 至少 5 回合，同回合重复施放物理上不可能。
        """
        k = km()
        pos = k["skill_keys"]["b"]           # b = 从者1 技能2
        gs = [{"x": pos[0], "y": pos[1], "type": "dbltap", "t_ms": 12294},
              {"x": pos[0], "y": pos[1], "type": "tap", "t_ms": 13001}]
        atoms, info = R2A.gestures_to_atoms(gs, k)
        self.assertEqual(atoms, [{"op": "use_servant_skill",
                                  "servant": 1, "skill": 2}])
        self.assertEqual(len(info["merged"]), 1, "合并必须留痕，不能静默吞")
        self.assertIn("225" if pos[0] == 225 else str(pos[0]),
                      str(info["merged"][0].get("x")))

    def test_skill_tap_after_long_gap_is_kept(self):
        """间隔超过 SKILL_DUP_MS 的同技能点击不合并（那是真的两次不同回合）。"""
        k = km()
        pos = k["skill_keys"]["b"]
        gs = [{"x": pos[0], "y": pos[1], "type": "tap", "t_ms": 0},
              {"x": pos[0], "y": pos[1], "type": "tap",
               "t_ms": R2A.SKILL_DUP_MS + 500}]
        atoms, _info = R2A.gestures_to_atoms(gs, k)
        self.assertEqual(len(atoms), 2)

    def test_small_offset_still_maps(self):
        """录像坐标有 ±几像素误差，容差内仍要认出来。"""
        k = km()
        pos = k["skill_keys"]["a"]
        atoms, _ = R2A.gestures_to_atoms(
            [{"x": pos[0] + 12, "y": pos[1] - 8}], k)
        self.assertEqual(atoms, [{"op": "use_servant_skill",
                                  "servant": 1, "skill": 1}])

    def test_attack_gesture_is_flagged_not_atomized(self):
        k = km()
        a = k["attack"]
        atoms, info = R2A.gestures_to_atoms([{"x": a["x"], "y": a["y"]}], k)
        self.assertEqual(atoms, [])
        self.assertTrue(info["attack"])
        self.assertEqual(info["unmapped"], [])

    def test_unmapped_gesture_is_reported(self):
        k = km()
        atoms, info = R2A.gestures_to_atoms([{"x": 1250, "y": 556}], k)
        self.assertEqual(atoms, [])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertIn("不在技能键", info["unmapped"][0]["why"])

    def test_missing_coordinates_reported(self):
        atoms, info = R2A.gestures_to_atoms([{"x": None, "y": 5}], km())
        self.assertEqual(atoms, [])
        self.assertIn("缺坐标", info["unmapped"][0]["why"])


class TestRealSegments(unittest.TestCase):
    def _seg(self, name):
        with open(os.path.join(QUEST, "plan.json"), encoding="utf-8-sig") as f:
            import json
            plan = json.load(f)
        return R2A.extract_segment(QUEST, plan, SRC, name, km())

    def test_s1_is_fully_extractable(self):
        """S1 只有"娄希技1 + 攻击"→ 无未映射手势，可直接提模板。"""
        atoms, info, _seg = self._seg("S1")
        self.assertEqual(atoms, [{"op": "use_servant_skill",
                                  "servant": 3, "skill": 1}])
        self.assertTrue(info["attack"])
        self.assertEqual(info["unmapped"], [])

    def test_s2_fully_mapped_after_master_skill_calibration(self):
        """御主技能标定后（2026-11-07 22:50），S2 应**全部**映射成原子。

        录像里那两个裸坐标其实是"点展开按钮 + 点第 3 个御主技能"——
        展开按钮不是原子（执行器自己点），所以只产出 1 个 use_master_skill。

        2026-11-08 追加：录像里 t=12294(dbltap) 与 t=13001(tap) 打在**同一个**
        技能键上（相隔 707ms）——旧实现翻成两个"从者1技能2"，真机跑到第二个
        必然撞 CD（实测 reason=skill_unavailable）。现由 SKILL_DUP_MS 合并成一次，
        并记进 info["merged"]（不静默）。所以 S2 = 4 个原子。
        """
        atoms, info, _seg = self._seg("S2")
        self.assertEqual(info["unmapped"], [])
        ops = [a["op"] for a in atoms]
        self.assertEqual(ops, ["use_servant_skill", "use_master_skill",
                               "use_servant_skill", "use_servant_skill"])
        self.assertEqual(atoms[1], {"op": "use_master_skill", "skill": 3})
        self.assertEqual(len(info.get("merged") or []), 1,
                         "同一技能键连点应合并为一次施放（且留痕）")

    def test_s3_ignores_verified_noop(self):
        """S3 的 (1250,556) 已实测**无响应**（己方立绘间空隙），在白名单里
        声明后按忽略处理 → 该段也能提模板，且 info 里留下被忽略的证据。"""
        atoms, info, _seg = self._seg("S3")
        self.assertEqual([a["op"] for a in atoms],
                         ["use_servant_skill", "use_servant_skill",
                          "use_servant_skill", "use_master_skill"])
        self.assertEqual(atoms[3], {"op": "use_master_skill", "skill": 1})
        self.assertEqual(info["unmapped"], [])
        self.assertEqual(len(info["ignored"]), 1)
        ig = info["ignored"][0]
        self.assertEqual((ig["x"], ig["y"]), (1250, 556))
        self.assertIn("无任何变化", ig["why"])

    def test_s3_without_whitelist_still_refuses(self):
        """★ 没白名单时必须继续拒绝（白名单不能变成"默认忽略"）。"""
        import json
        with open(os.path.join(QUEST, "plan.json"), encoding="utf-8-sig") as f:
            plan = json.load(f)
        atoms, info, _seg = R2A.extract_segment(QUEST, plan, SRC, "S3", km(),
                                               ignore=[])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertEqual(info["ignored"], [])

    def test_missing_segment_raises(self):
        with open(os.path.join(QUEST, "plan.json"), encoding="utf-8-sig") as f:
            import json
            plan = json.load(f)
        with self.assertRaises(FileNotFoundError):
            R2A.extract_segment(QUEST, plan, SRC, "S9", km())


class TestMasterOpenVsSkill3Ambiguity(unittest.TestCase):
    """★2026-12-13：`master_skills.open` 与 `master_skills["3"]` 的容差圈重叠。

    真机标定（`gui/keymap.json`）：`open=(1508,372)`、`3=(1370,382)`，
    两点只差 **138.4px**，而 `skill_key_tol` 默认 **140** ⇒ 两个圈子互相重叠。
    旧实现"先判 open、再判技能"，于是面板已开时**点准**技能 3 会被判成
    "又点了一次展开按钮"、整段提取失败：

        atoms=[] + unmapped=["连续两次点展开按钮",
                             "点了展开按钮但后面没有点技能（面板被晾着）"]

    真机录像 `S2` 之所以没暴露，是因为那次点偏了 26px（(1352,397)，
    离 open 158.9 > 140），恰好躲进技能键的容差圈 —— **不是判据对，是运气好**。
    判据改成"最近的那个说了算"（`_nearest` 一次取全部候选，含 open）。
    """

    def _open_skill3(self):
        k = km()
        return k, k["master_skills"]["open"], k["master_skills"]["3"]

    def test_geometric_overlap_is_real(self):
        """先把"两个圈子重叠"这个前提钉死——它变了，下面几条就该重新看。"""
        k, o, s3 = self._open_skill3()
        d = ((s3[0] - o[0]) ** 2 + (s3[1] - o[1]) ** 2) ** 0.5
        tol = float(k.get("skill_key_tol") or 140)
        self.assertLess(d, tol,
                        "open 与技能3 已不再重叠（%.1f ≥ %.1f）——本类的前提失效，"
                        "请连同实现注释一起复核" % (d, tol))

    def test_exact_skill3_tap_after_open_is_an_atom(self):
        """面板已开 + **点准**技能 3 → 必须产出原子（旧实现这里整段失败）。"""
        k, o, s3 = self._open_skill3()
        atoms, info = R2A.gestures_to_atoms(
            [{"x": o[0], "y": o[1], "t_ms": 0},
             {"x": s3[0], "y": s3[1], "t_ms": 1500}], k)
        self.assertEqual(atoms, [{"op": "use_master_skill", "skill": 3}])
        self.assertEqual(info["unmapped"], [])

    def test_offset_skill3_tap_after_open_still_an_atom(self):
        """真机那次偏 26px 的点击（(1352,397)）也要产出同一个原子。"""
        k, o, _s3 = self._open_skill3()
        atoms, info = R2A.gestures_to_atoms(
            [{"x": o[0], "y": o[1], "t_ms": 0},
             {"x": 1352, "y": 397, "t_ms": 1500}], k)
        self.assertEqual(atoms, [{"op": "use_master_skill", "skill": 3}])
        self.assertEqual(info["unmapped"], [])

    def test_double_open_tap_is_not_fabricated_into_skill3(self):
        """★反向守护：在 open 上连点两下**不许**被翻成 `use_master_skill{skill:3}`。

        这是"技能键优先"那个偷懒改法的致命后果——凭空造一个没录进去的原子，
        比拒绝提取更糟（计划会少一步/多一步，而且看起来完全合法）。
        正确行为：第二下是"把面板点关"，录制里没有对应原子 → 拒提。
        """
        k, o, _s3 = self._open_skill3()
        atoms, info = R2A.gestures_to_atoms(
            [{"x": o[0], "y": o[1], "t_ms": 0},
             {"x": o[0], "y": o[1], "t_ms": 1500}], k)
        self.assertEqual(atoms, [], "连点展开按钮不该造出任何原子")
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertIn("面板已开却又点了展开按钮", info["unmapped"][0]["why"])

    def test_open_then_nothing_still_refuses(self):
        """展开后没点技能 → 仍然拒提（这条老防线不许被这次改动带走）。"""
        k, o, _s3 = self._open_skill3()
        atoms, info = R2A.gestures_to_atoms([{"x": o[0], "y": o[1], "t_ms": 0}], k)
        self.assertEqual(atoms, [])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertIn("面板被晾着", info["unmapped"][0]["why"])

    def test_skill3_without_open_still_maps(self):
        """没先点展开、直接点技能 3 → 照旧产出原子（老行为不变）。"""
        k, _o, s3 = self._open_skill3()
        atoms, info = R2A.gestures_to_atoms(
            [{"x": s3[0], "y": s3[1], "t_ms": 0}], k)
        self.assertEqual(atoms, [{"op": "use_master_skill", "skill": 3}])
        self.assertEqual(info["unmapped"], [])


class TestIgnoreWhitelist(unittest.TestCase):
    """白名单规则：必须有 why、缺 why 直接报错、没白名单不忽略。"""

    def setUp(self):
        self.qd = os.path.join(ROOT, "tests", "_tmp", "rec_ignore")
        os.makedirs(self.qd, exist_ok=True)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.qd, ignore_errors=True)

    def _write(self, payload):
        import json
        with open(os.path.join(self.qd, R2A.IGNORE_NAME), "w",
                  encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)

    def test_missing_why_is_rejected(self):
        self._write({"a.record": {"S1": [{"x": 10, "y": 20}]}})
        with self.assertRaises(ValueError) as ctx:
            R2A.load_ignore(self.qd)
        self.assertIn("why", str(ctx.exception))

    def test_notes_key_is_skipped(self):
        self._write({"_note": "说明文字",
                     "a.record": {"S1": [{"x": 1, "y": 2, "why": "实测无响应"}]}})
        d = R2A.load_ignore(self.qd)
        self.assertIn("a.record", d)
        self.assertNotIn("_note", d)

    def test_tolerance(self):
        items = [{"x": 1250, "y": 556, "tol": 12, "why": "x"}]
        self.assertIsNotNone(R2A._match_ignore((1255, 560), items))
        self.assertIsNone(R2A._match_ignore((1300, 556), items))

    def test_default_tol_is_twelve(self):
        items = [{"x": 100, "y": 100, "why": "x"}]
        self.assertIsNotNone(R2A._match_ignore((105, 105), items))
        self.assertIsNone(R2A._match_ignore((120, 100), items))

    def test_no_file_means_no_ignore(self):
        self.assertEqual(R2A.load_ignore(self.qd), {})


class TestShippedTemplateMatchesExtraction(unittest.TestCase):
    def _compare_allowing_human_fields(self, atoms, tpl, name):
        """模板 == 提取结果；但允许人手补 `note` / `target`（必须写理由）。

        2026-11-08：FGO 现在有"点完技能要选对象"的技能，而"选谁"提取器无从得知
        （录像里那一下会按技能键几何被翻成别的技能）。所以 target 允许手补，
        但**必须**在模板顶层 note 里说明——否则就是静默改模板，测试会红。
        """
        import json
        with open(os.path.join(ROOT, "skills", name + ".json"),
                  encoding="utf-8-sig") as f:
            raw = json.load(f)

        def norm(a):
            return {k: v for k, v in a.items() if k not in ("note", "target")}
        self.assertEqual([norm(a) for a in atoms], [norm(t) for t in tpl])
        for a in tpl:
            if "target" not in a:
                continue
            self.assertIn("target", raw.get("note") or "",
                          "模板 %s 给原子加了 target，但顶层 note 没写理由：%r"
                          % (name, a))

    """`skills/t1_luoxi_skill1.json` 必须与提取器对 S1 的结果一致（防手工漂移）。"""

    def test_template_equals_s1_atoms(self):
        import json
        import actions as ACT
        import templates as TPL
        with open(os.path.join(QUEST, "plan.json"), encoding="utf-8-sig") as f:
            plan = json.load(f)
        atoms, info, _seg = R2A.extract_segment(QUEST, plan, SRC, "S1", km())
        self.assertEqual(info["unmapped"], [])
        tpl = TPL.load_template("t1_luoxi_skill1", ROOT)
        self.assertEqual(atoms, tpl)

    def test_s2_template_equals_extraction(self):
        """`skills/t2_oberon_burst_chain.json` 必须与提取器对 S2 的结果一致。

        2026-11-08 例外：御主技3 真机会弹「请选择对象」，而"选谁"提取器无从得知
        （录像里那一下被按技能键几何翻译成了"夏洛特技1"）→ **人手补 `target`**。
        所以比较时剥掉 `note` 与 `target`，但要求带了 `target` 的原子**必须在
        模板 note 里写明理由**（防止将来有人静默改模板）。
        """
        import json
        import templates as TPL
        with open(os.path.join(QUEST, "plan.json"), encoding="utf-8-sig") as f:
            plan = json.load(f)
        atoms, info, _seg = R2A.extract_segment(QUEST, plan, SRC, "S2", km())
        self.assertEqual(info["unmapped"], [])
        tpl = TPL.load_template("t2_oberon_burst_chain", ROOT)
        self._compare_allowing_human_fields(atoms, tpl,
                                            "t2_oberon_burst_chain")

    def test_s3_template_equals_extraction(self):
        """`skills/t3_char_lotte_finish.json` 必须与提取器对 S3 的结果一致。

        同 S2 的例外规则：`note` 与 `target` 是**人手补充**（提取器无从得知"选谁"），
        比较时剥掉；但带 `target` 的原子必须在模板顶层 note 里写明理由。
        """
        import json
        import templates as TPL
        with open(os.path.join(QUEST, "plan.json"), encoding="utf-8-sig") as f:
            plan = json.load(f)
        atoms, info, _seg = R2A.extract_segment(QUEST, plan, SRC, "S3", km())
        self.assertEqual(info["unmapped"], [])
        self.assertEqual(len(info["ignored"]), 1)
        tpl = TPL.load_template("t3_char_lotte_finish", ROOT)
        self._compare_allowing_human_fields(
            atoms, tpl, "t3_char_lotte_finish")

    def test_ir_demo_plan_expands_without_include(self):
        import actions as ACT
        import templates as TPL
        p = os.path.join(QUEST, "plan.ir.json")
        plan = ACT.load_plan(p)
        self.assertTrue(ACT.has_include(plan))
        out = TPL.expand(plan, ROOT)
        self.assertFalse(ACT.has_include(out))
        # plan.ir.json 现在三段技能全走模板 → 12 个原子（3 个技能段 + 3 个 pick）
        # 2026-11-08：t2 由 5 个原子变 4 个（同技能连点被合并，见上一个测试）
        self.assertEqual([a["op"] for a in out.atoms],
                         ["use_servant_skill", "pick",
                          "use_servant_skill", "use_master_skill",
                          "use_servant_skill", "use_servant_skill",
                          "pick",
                          "use_servant_skill", "use_servant_skill",
                          "use_servant_skill", "use_master_skill", "pick"])
        self.assertEqual(sorted({o for o in out.origins if o}),
                         ["t1_luoxi_skill1", "t2_oberon_burst_chain",
                          "t3_char_lotte_finish"])
        self.assertEqual(ACT.unsupported_ops(out), [])


class TestContextFold(unittest.TestCase):
    """`fold=True`：消费手势上的 `promo`，把目标点击/换人两击折进原子。

    背景（2026-11-13）：`import_record` 早就给手势打好了 `promo`，但提取器一直
    没消费它 —— 7 个关卡的录像里 32 下"点完技能还要选对象"的手势全成了未映射，
    模板提不出来。折叠规则见 `runner/record_to_atoms.py` 模块 docstring。

    这里钉两件事，缺一不可：

    1. **该折的折干净**（unmapped 归零），否则 7 关永远迁不动；
    2. **不该折的一个都不许折**（fail-closed）——折错的 target 比不折更糟，
       因为它会让执行器去点一个错误的从者。
    """

    def _seg(self, quest, seg, fold, nth=0):
        """取第 `nth` 个 (src, seg) 匹配的段。

        有的关卡两段都叫 `S1` 但录像文件不同（`月光学姐杀狐2T` 就是），
        所以按出现顺序取第 nth 个，而不是按名字。
        """
        import json
        qd = os.path.join(ROOT, "quests", quest)
        with open(os.path.join(qd, "plan.json"), encoding="utf-8-sig") as f:
            plan = json.load(f)
        hits = [s.get("src") for s in (plan.get("sequence") or [])
                if s.get("type") == "record" and s.get("seg") == seg]
        self.assertGreater(len(hits), nth,
                           "关卡 %s 没有第 %d 个 %s 段" % (quest, nth, seg))
        src = hits[nth]
        return R2A.extract_segment(qd, plan, src, seg, km(), fold=fold)

    def test_fold_off_is_still_the_old_behaviour(self):
        """默认 `fold=False` 时行为一字不变（老测试都靠这个）。"""
        atoms, info, _seg = self._seg("月光学姐杀狐2T", "S1", fold=False)
        self.assertEqual(len(info["unmapped"]), 6)
        self.assertEqual(info["folded"], [])

    def test_target_picks_are_folded_to_previous_skill(self):
        """月光关 S1 的 6 次「请选择对象」全部折成上一个技能的 target=1。"""
        atoms, info, _seg = self._seg("月光学姐杀狐2T", "S1", fold=True)
        self.assertEqual(info["unmapped"], [])
        self.assertEqual(len(info["folded"]), 6)
        got = [(a["op"], a.get("servant"), a.get("skill"), a.get("target"))
               for a in atoms]
        self.assertEqual(got, [
            ("use_servant_skill", 1, 1, None),
            ("use_servant_skill", 1, 2, None),
            ("use_servant_skill", 1, 3, None),
            ("use_servant_skill", 2, 1, 1),
            ("use_servant_skill", 2, 2, None),
            ("use_servant_skill", 2, 3, 1),
            ("use_servant_skill", 3, 1, 1),
            ("use_servant_skill", 3, 2, 1),
            ("use_servant_skill", 3, 3, 1),
            ("use_master_skill", None, 3, 1),
        ])
        for f in info["folded"]:
            self.assertEqual(f["kind"], "target")
            self.assertIn(f["onto"], ("use_servant_skill", "use_master_skill"))

    def test_swap_pair_becomes_order_change(self):
        """剑冠武藏 S1 的两次换人点击（槽3 → 槽4）折成一个 order_change。"""
        atoms, info, _seg = self._seg("剑冠武藏", "S1", fold=True)
        self.assertEqual(info["unmapped"], [])
        ocs = [a for a in atoms if a["op"] == "order_change"]
        self.assertEqual(ocs, [{"op": "order_change", "from": 3, "to": 4}])
        kinds = [f["kind"] for f in info["folded"]]
        self.assertIn("order_change", kinds)

    def test_skill_slot_offsets_survive_folding(self):
        """折叠**不许挪动**原有原子：只给某些原子补 `target` / 插一个换人。"""
        no_fold, _i0, _s = self._seg("剑冠武藏", "S1", fold=False)
        yes_fold, _i1, _s = self._seg("剑冠武藏", "S1", fold=True)

        def strip(a):
            return {k: v for k, v in a.items() if k != "target"}

        self.assertEqual([strip(a) for a in yes_fold
                          if a["op"] != "order_change"],
                         [strip(a) for a in no_fold])
        self.assertEqual(len(yes_fold), len(no_fold) + 1,
                         "换人插了一条原子，其余数量必须不变")

    def test_enemy_target_is_never_folded(self):
        """`promo="enemy_target"`（给敌人选目标）不能当成「给从者选对象」。

        它和立绘带同在 y=498 这一行，只靠几何分不开 —— 必须看 promo。
        """
        k = km()
        slot2 = k["select_target"]["slots"]["2"]
        atoms, info = R2A.gestures_to_atoms([
            {"x": k["skill_keys"]["g"][0], "y": k["skill_keys"]["g"][1],
             "type": "tap", "t_ms": 0, "promo": "skill_key"},
            {"x": slot2[0], "y": slot2[1], "type": "tap", "t_ms": 1500,
             "promo": "enemy_target"},
        ], k, fold=True)
        self.assertEqual(atoms, [{"op": "use_servant_skill",
                                  "servant": 3, "skill": 1}])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertEqual(info["folded"], [])

    def test_target_without_preceding_skill_is_refused(self):
        """前面没有技能原子 → 折不了，仍然拒（fail-closed，不猜）。"""
        k = km()
        slot1 = k["select_target"]["slots"]["1"]
        atoms, info = R2A.gestures_to_atoms([
            {"x": slot1[0], "y": 510, "type": "tap", "t_ms": 0,
             "promo": "target_pick"},
        ], k, fold=True)
        self.assertEqual(atoms, [])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertIn("没有可挂", info["unmapped"][0]["why"])

    def test_target_too_late_is_refused(self):
        """目标点击必须紧跟所属技能；隔太久就不认（防错配到后面的技能）。"""
        k = km()
        slot1 = k["select_target"]["slots"]["1"]
        atoms, info = R2A.gestures_to_atoms([
            {"x": k["skill_keys"]["g"][0], "y": k["skill_keys"]["g"][1],
             "type": "tap", "t_ms": 0, "promo": "skill_key"},
            {"x": slot1[0], "y": 510, "type": "tap",
             "t_ms": R2A.TARGET_WINDOW_MS + 1, "promo": "target_pick"},
        ], k, fold=True)
        self.assertEqual(atoms, [{"op": "use_servant_skill",
                                  "servant": 3, "skill": 1}])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertIn("没有技能动作", info["unmapped"][0]["why"])

    def test_existing_target_is_not_overwritten(self):
        """上一个原子已经带 target 时不再覆盖（宁可拒，也不改人手写的东西）。"""
        k = km()
        slot1 = k["select_target"]["slots"]["1"]
        atoms, info = R2A.gestures_to_atoms([
            {"x": k["skill_keys"]["g"][0], "y": k["skill_keys"]["g"][1],
             "type": "tap", "t_ms": 0, "promo": "skill_key"},
            {"x": slot1[0], "y": 510, "type": "tap", "t_ms": 1200,
             "promo": "target_pick"},
            {"x": slot1[0], "y": 510, "type": "tap", "t_ms": 2400,
             "promo": "target_pick"},
        ], k, fold=True)
        self.assertEqual(atoms, [{"op": "use_servant_skill",
                                  "servant": 3, "skill": 1, "target": 1}])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertIn("已经有 target", info["unmapped"][0]["why"])

    def test_swap_pair_in_same_half_is_refused(self):
        """两击都落在首发半 → 分不清换出换入，拒。"""
        k = km()
        s = k["order_change"]["slots"]
        atoms, info = R2A.gestures_to_atoms([
            {"x": s["1"][0], "y": s["1"][1], "type": "tap", "t_ms": 0,
             "promo": "swap_pick"},
            {"x": s["2"][0], "y": s["2"][1], "type": "tap", "t_ms": 3000,
             "promo": "swap_pick"},
        ], k, fold=True)
        self.assertEqual(atoms, [])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertIn("同一半", info["unmapped"][0]["why"])

    def test_single_swap_click_is_refused(self):
        """只点了一次换人面板 → 后面没接上，拒。"""
        k = km()
        s = k["order_change"]["slots"]
        atoms, info = R2A.gestures_to_atoms([
            {"x": s["1"][0], "y": s["1"][1], "type": "tap", "t_ms": 0,
             "promo": "swap_pick"},
        ], k, fold=True)
        self.assertEqual(atoms, [])
        self.assertEqual(len(info["unmapped"]), 1)
        self.assertIn("只点了一次", info["unmapped"][0]["why"])

    def test_every_shipped_quest_folds_cleanly(self):
        """回归门禁：凡有 plan.json 的关卡，每一段都必须折到 unmapped==0。

        这是 7 关能不能迁的前提。哪天换了录像 / 改了 keymap 导致折不动，
        这里先红，而不是等到迁完才发现模板提不出来。
        """
        import json
        bad = []
        for name in sorted(os.listdir(os.path.join(ROOT, "quests"))):
            qd = os.path.join(ROOT, "quests", name)
            pj = os.path.join(qd, "plan.json")
            if not os.path.isdir(qd) or not os.path.exists(pj):
                continue
            with open(pj, encoding="utf-8-sig") as f:
                plan = json.load(f)
            for step in plan.get("sequence") or []:
                if step.get("type") != "record":
                    continue
                atoms, info, _seg = R2A.extract_segment(
                    qd, plan, step["src"], step["seg"], km(), fold=True)
                if info["unmapped"]:
                    bad.append((name, step["seg"], info["unmapped"]))
        self.assertEqual(bad, [], "这些段折完还有未映射手势，7 关迁不动：%r"
                         % (bad,))


if __name__ == "__main__":
    unittest.main(verbosity=2)