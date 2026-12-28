# -*- coding: utf-8 -*-
"""迁移尺子（`runner/plan_equivalence.py`）的测试。

两件事必须钉死：
1. **能过**：大空洞（唯一已迁移的关）两份计划判等价，且那 3 个 `target` 被识别成
   「允许的人工语义修正」而不是不一致；
2. **能抓错**：少写一个回合、把 `skip` 写成 `any`、漏掉 `np`/`token`、loop 改一个数、
   模板里多一个技能——这些都必须报不一致。**尺子抓不到错就等于没有尺子。**
"""


# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'quests')
import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import plan_equivalence as EQ  # noqa: E402

QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")
TMP = os.path.join(ROOT, "tests", "_tmp", "equivalence")


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


class _TmpQuest(object):
    """把一个关卡目录复制到 tests/_tmp 下改着玩。"""

    def __init__(self, name="quest"):
        self.dir = os.path.join(TMP, name)
        if os.path.isdir(self.dir):
            shutil.rmtree(self.dir)
        shutil.copytree(QUEST, self.dir)

    def patch(self, fname, fn):
        p = os.path.join(self.dir, fname)
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        fn(d)
        _write(p, d)

    def cleanup(self):
        if os.path.isdir(self.dir):
            shutil.rmtree(self.dir)


def _serialize(res):
    """把结果压成一行，便于断言时看清是哪条。"""
    return "\n".join(res["problems"] or res["unverified"] or res["notes"])


class TestShippedQuestIsEquivalent(unittest.TestCase):
    """大空洞：唯一的迁移样板，必须是"等价"。"""

    @classmethod
    def setUpClass(cls):
        cls.res = EQ.compare_quest(QUEST)

    def test_ok(self):
        self.assertTrue(self.res["ok"], _serialize(self.res))
        self.assertEqual(self.res["problems"], [])

    def test_nothing_left_unverified(self):
        # 大空洞三段录像都是 unmapped=0，第二层必须真比过而不是绕过
        self.assertEqual(self.res["unverified"], [])

    def test_targets_are_reported_as_allowed(self):
        text = "\n".join(self.res["notes"])
        self.assertIn("补了 1 个 target", text)
        self.assertIn("补了 3 个 target", text)

    def test_wrong_loop_breaks_it(self):
        q = _TmpQuest("bad_loop")
        try:
            q.patch("battle.dsl.json",
                    lambda d: d.update({"loop": {"count": 2,
                                                 "interval_s": 12,
                                                 "apple": "gold"}}))
            res = EQ.compare_quest(q.dir)
            self.assertFalse(res["ok"])
            self.assertIn("loop 不一致", "\n".join(res["problems"]))
        finally:
            q.cleanup()

    def test_apple_alone_does_not_break_it(self):
        """只换 AP 果实档位 → 仍等价。

        `apple` 是"AP 不够时点哪种果实"，不改变任何一个战斗动作，且随用户当天
        存货而变（2026-11-14 指定吃铜苹果、不碰晶石）。若把它算进等价性，
        用户在 GUI 里改一下下拉框，这份忠实迁移就永久判"不等价"。
        `count` / `interval_s` 仍严格比（见 `test_wrong_loop_breaks_it`）。
        """
        q = _TmpQuest("apple_only")
        try:
            q.patch("battle.dsl.json",
                    lambda d: d["loop"].update({"apple": "copper"}))
            res = EQ.compare_quest(q.dir)
            self.assertTrue(res["ok"], _serialize(res))
        finally:
            q.cleanup()


class TestCatchesMigrationMistakes(unittest.TestCase):
    """每一种真迁移会犯的错，尺子都得报出来。"""

    def setUp(self):
        self.q = _TmpQuest("mut")

    def tearDown(self):
        self.q.cleanup()

    def _problems(self):
        res = EQ.compare_quest(self.q.dir)
        return res, "\n".join(res["problems"])

    def test_missing_turn(self):
        self.q.patch("battle.dsl.json", lambda d: d["turns"].pop())
        res, text = self._problems()
        self.assertFalse(res["ok"])
        self.assertIn("回合数不一致", text)

    def test_skip_downgraded_to_any(self):
        def f(d):
            d["turns"][0]["cards"]["slots"][0]["on_shortfall"] = ["any"]
        # 先把 legacy 改成 skip，再让 DSL 写成 any
        self.q.patch("plan.json",
                     lambda d: d["sequence"][1]["picks"][0].update(
                         {"missing": "skip"}))
        self.q.patch("battle.dsl.json", f)
        # 另一边仍是 any —— 必须报
        res, text = self._problems()
        self.assertFalse(res["ok"])
        self.assertIn("回合 1 槽 1", text)

    def test_color_dropped(self):
        self.q.patch("plan.json",
                     lambda d: d["sequence"][1]["picks"][0].update(
                         {"role": "color", "color": "red"}))
        res, text = self._problems()
        self.assertFalse(res["ok"])

    def test_attack_flag_changed(self):
        self.q.patch("battle.dsl.json",
                     lambda d: d["turns"][0]["cards"].update({"attack": False}))
        res, text = self._problems()
        self.assertFalse(res["ok"])
        self.assertIn("attack 不一致", text)

    def test_turn_number_changed(self):
        self.q.patch("battle.dsl.json",
                     lambda d: d["turns"][1].update({"turn": 5}))
        res, text = self._problems()
        self.assertFalse(res["ok"])
        self.assertIn("turn 不一致", text)


class TestCatchesSkillMistakes(unittest.TestCase):
    """第二层：模板里多/少/换一个技能，都得报。"""

    def setUp(self):
        self.q = _TmpQuest("skillmut")
        # 复制一份模板到关卡的 skills/ 下，改它不动全局模板
        self.skdir = os.path.join(self.q.dir, "skills")
        os.makedirs(self.skdir, exist_ok=True)
        src = os.path.join(ROOT, "skills", "t1_luoxi_skill1.json")
        with open(src, encoding="utf-8") as f:
            self.tpl = json.load(f)

    def tearDown(self):
        self.q.cleanup()
        shutil.rmtree(self.skdir, ignore_errors=True)

    def _put(self, atoms):
        d = dict(self.tpl)
        d["atoms"] = atoms
        _write(os.path.join(self.skdir, "t1_luoxi_skill1.json"), d)
        self.q.patch("battle.dsl.json",
                     lambda x: x["turns"][0].update(
                         {"skills": ["t1_luoxi_skill1"]}))

    def test_wrong_servant(self):
        self._put([{"op": "use_servant_skill", "servant": 1, "skill": 1}])
        res = EQ.compare_quest(self.q.dir)
        text = "\n".join(res["problems"])
        self.assertFalse(res["ok"])
        self.assertIn("回合 1 技能 1 不一致", text)
        # 关卡自己的 skills/ 优先于全局，改完要清理，否则污染后续用例
        os.remove(os.path.join(self.skdir, "t1_luoxi_skill1.json"))

    def test_extra_skill(self):
        self._put([{"op": "use_servant_skill", "servant": 3, "skill": 1},
                   {"op": "use_servant_skill", "servant": 3, "skill": 2}])
        res = EQ.compare_quest(self.q.dir)
        self.assertFalse(res["ok"])
        self.assertIn("技能个数不一致", "\n".join(res["problems"]))
        os.remove(os.path.join(self.skdir, "t1_luoxi_skill1.json"))

    def test_target_is_allowed(self):
        # 反过来：模板里给本来没有 target 的技能补一个 target → 仍然等价
        self._put([{"op": "use_servant_skill", "servant": 3, "skill": 1,
                    "target": 3}])
        res = EQ.compare_quest(self.q.dir)
        self.assertTrue(res["ok"], "\n".join(res["problems"]))
        os.remove(os.path.join(self.skdir, "t1_luoxi_skill1.json"))


class TestEveryMigratedQuestIsEquivalent(unittest.TestCase):
    """★ 尺子的日常用法：凡是**两份都有**的关，必须判等价。

    这条把尺子从"手工作具"变成"回归门禁"——以后每迁一关，这里自动多覆盖一关；
    迁错了 CI 就红。今天覆盖：大空洞（S3-4a 样板）、娄希三宝具（S3-4b 第二关）。

    2026-12-16：`plan.json` 只是迁移前的旧格式原件，`battle.dsl.json` 才是唯一入口。
    2.1.9 出包后用户在运行目录里把 6 关的 DSL 调优了（循环数/回合/槽位），
    旧原件不再逐项等价。按用户裁定（2026-12-16）把已知不等价的关钉成清单，
    其余已迁移的关仍必须等价；所有关的 `plan.ir.json` 与 DSL 同步由
    `TestEveryMigratedQuestIsFullyVerified.test_every_plan_ir_is_in_sync_with_its_dsl`
    单独守卫。
    """

    #: 已知与 legacy 旧原件不等价的关（原因：2.1.9 运行目录调优后的 DSL 已取代旧原件）
    KNOWN_TUNED_QUESTS = {
        "剑冠武藏",           # loop 40→50，回合 4→5（第 5 回合继承第 4 回合出卡）
        "弓冠借提妈",         # loop 1→50
        "杀冠亚兹拉尔-借杀狐",  # loop 9→50
        "枪冠借两宝红宝具",     # loop 20/15→50/12
        "狂冠海叔借水呆",       # loop 30→3
        "骑冠诺亚",           # loop 3→40，回合 1 槽 3 红/any→绿/any_red
    }

    def test_all_migrated(self):
        root = os.path.join(ROOT, "quests")
        migrated, bad, tuned = [], [], {}
        for name in sorted(os.listdir(root)):
            d = os.path.join(root, name)
            if not os.path.isdir(d):
                continue
            if not (os.path.exists(os.path.join(d, "plan.json"))
                    and os.path.exists(os.path.join(d, "battle.dsl.json"))):
                continue
            migrated.append(name)
            res = EQ.compare_quest(d)
            if not res["ok"]:
                if name in self.KNOWN_TUNED_QUESTS:
                    tuned[name] = res["problems"]
                else:
                    bad.append("%s：%s" % (name, "\n".join(res["problems"])))
        self.assertGreaterEqual(len(migrated), 1,
                                "已迁移的关不该少于 1 个（通用三面）")
        self.assertEqual(bad, [], "迁移不等于原计划：\n" + "\n".join(bad))
        self.assertEqual(sorted(tuned), sorted(self.KNOWN_TUNED_QUESTS),
                         "已知调优不等价清单漂移了（增减后请更新清单与原因）")

    def test_louxi_quest_covers_all_three_segments(self):
        """娄希三宝具：三段录像都要在第二层真比过（不能被 unverified 绕过）。"""
        d = os.path.join(ROOT, "tests", "fixtures", "quests", "娄希三宝具")
        res = EQ.compare_quest(d)
        self.assertEqual(res["unverified"], [],
                         "不该有没验的段：%s" % "\n".join(res["unverified"]))
        self.assertTrue(res["ok"], "\n".join(res["problems"]))

    def test_louxi_keeps_the_skip_np3_slot(self):
        """`np3 + missing:"skip"` 是本关的**核心打法**（np3 没就绪就跳过这一槽），
        迁成 `any` 会变成"随便点一张"，必须由尺子抓住。"""
        d = os.path.join(ROOT, "tests", "fixtures", "quests", "娄希三宝具")
        with open(os.path.join(d, "battle.dsl.json"), encoding="utf-8") as f:
            dsl = json.load(f)
        for t in dsl["turns"]:
            s0 = t["cards"]["slots"][0]
            self.assertEqual(s0.get("np"), "np3")
            self.assertEqual(s0.get("on_shortfall"), ["skip"])


class TestEveryMigratedQuestIsFullyVerified(unittest.TestCase):
    """★ 2026-11-13 收尾：十关全迁完之后，**每一关的第二层都要真比过**。

    `test_all_migrated` 只要求「没有 problems」，而 unverified 是「没验」——
    按「未知 ≠ 否定」它不算失败，但迁完还留着 unverified 就意味着尺子在那一段
    其实什么都没证明。这里把「不许有 unverified」从娄希一关推广到所有关。
    """

    def _migrated(self):
        root = os.path.join(ROOT, "quests")
        out = []
        for name in sorted(os.listdir(root)):
            d = os.path.join(root, name)
            if os.path.isdir(d) and os.path.exists(os.path.join(d, "plan.json")) \
                    and os.path.exists(os.path.join(d, "battle.dsl.json")):
                out.append(d)
        return out

    def test_no_quest_is_left_unverified(self):
        bad = []
        for d in self._migrated():
            res = EQ.compare_quest(d)
            if res["unverified"]:
                bad.append("%s：%s" % (os.path.basename(d),
                                       "；".join(res["unverified"])))
        self.assertEqual(bad, [], "这些关还有没验的段：\n" + "\n".join(bad))

    def test_all_legacy_quests_are_migrated(self):
        """每份 legacy plan.json 都必须有对应的 battle.dsl.json。

        2026-11-15：`quests/杀冠亚兹拉尔` 空壳（只有 waves.json）已并入 `-借杀狐`，
        仓库里不再有「只有 waves.json 的关卡」。
        2026-11-15：`quests/终龙娘90++借杀狐` 因活动结束整目录删除，9 → 8 关。
        2026-11-16：`quests/弓冠借提妈` 从 HOME 收进仓库，8 → 9 关。
        2026-12-03：删掉 `大空洞` + `娄希三宝具`、新建 `通用三面`，9 → 8 关。
        """
        legacy = [os.path.basename(d) for d in self._migrated()]
        self.assertEqual(len(legacy), 8,
                         "应该 8 关带 legacy plan.json，实际：%s" % legacy)
        for name in legacy:
            self.assertTrue(
                os.path.exists(os.path.join(ROOT, "quests", name,
                                            "battle.dsl.json")), name)

    def test_every_plan_ir_is_in_sync_with_its_dsl(self):
        """`plan.ir.json` 是生成物，必须与 `battle.dsl.json` 的编译结果一致。

        `tests/test_dsl.py::test_shipped_ir_in_sync_with_dsl` 只盯大空洞那一关
        （它是封板样板）；这里把同样的看门狗推广到所有已迁移的关，防止有人手改
        生成物——改了就红，要去改 `battle.dsl.json` 再重新生成。
        """
        import dsl as D
        bad = []
        for d in self._migrated():
            ir_path = os.path.join(d, "plan.ir.json")
            name = os.path.basename(d)
            if not os.path.exists(ir_path):
                bad.append("%s：没有 plan.ir.json" % name)
                continue
            with open(ir_path, encoding="utf-8") as f:
                shipped = json.load(f)
            with open(os.path.join(d, "battle.dsl.json"),
                      encoding="utf-8") as f:
                dsl = json.load(f)
            want = D.compile_to_ir(dsl, ROOT)
            if shipped.get("atoms") != want.get("atoms"):
                bad.append("%s：plan.ir.json 与 battle.dsl.json 不同步" % name)
        self.assertEqual(bad, [], "\n".join(bad))


class TestUnverifiedPath(unittest.TestCase):
    """录像里有认不出的手势时，第二层必须报 unverified 而不是 problem。"""

    def test_note_when_no_dsl(self):
        # 十关现在全迁完了，所以"还没迁"这个分支只能靠临时副本造出来
        # （2026-11-13 前这条用的是 剑冠武藏，它迁掉之后就不再触发）。
        q = _TmpQuest("no_dsl")
        try:
            os.remove(os.path.join(q.dir, "battle.dsl.json"))
            res = EQ.compare_quest(q.dir)
            self.assertTrue(res["ok"])
            self.assertIn("还没迁", "\n".join(res["notes"]))
        finally:
            q.cleanup()

    def test_note_when_no_legacy(self):
        # 2026-11-15：`quests/杀冠亚兹拉尔` 空壳（只有 waves.json）并入 `-借杀狐` 之后，
        # 仓库里不再有「只有 waves.json 的关卡」这种目录，这个分支改用临时目录造。
        q = _TmpQuest("no_legacy")
        try:
            os.remove(os.path.join(q.dir, "plan.json"))
            res = EQ.compare_quest(q.dir)
            self.assertTrue(res["ok"])
            self.assertIn("不是迁移对象", "\n".join(res["notes"]))
        finally:
            q.cleanup()

    def test_blocks_rejects_unknown_op(self):
        with self.assertRaises(Exception):
            EQ.blocks([{"op": "teleport"}], ("macro",))


class TestNormalization(unittest.TestCase):
    """归一化：单档数组 ↔ 字符串、去掉 note。"""

    def test_single_tier_list_becomes_string(self):
        self.assertEqual(EQ.norm_missing(["any"]), "any")
        self.assertEqual(EQ.norm_missing(["any_red", "any"]),
                         ["any_red", "any"])
        self.assertEqual(EQ.norm_missing("stop"), "stop")

    def test_note_is_dropped(self):
        self.assertEqual(
            EQ.norm_atom({"op": "use_servant_skill", "note": "x", "skill": 1}),
            {"op": "use_servant_skill", "skill": 1})

    def test_slot_key_order_is_stable(self):
        a = EQ.norm_slot({"role": "np", "np": "np1", "missing": ["skip"]})
        b = EQ.norm_slot({"missing": "skip", "np": "np1", "role": "np"})
        self.assertEqual(a, b)
        self.assertEqual(a["missing"], "skip")


if __name__ == "__main__":
    unittest.main()
