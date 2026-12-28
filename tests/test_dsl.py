# -*- coding: utf-8 -*-
"""S3-4a 声明式 DSL 的**等价性**与守门测试。

S3-4a 的全部价值就是一句话：**DSL 编译出来的 IR，必须和今天真机跑通的那份
IR 一模一样**。所以这里的核心测试是 `test_*_equals_shipped_ir` ——
编译产物逐原子比 `quests/大空洞/plan.ir.json`，展开后再比一次
（`templates.expand` 之后是 12 个原子，正是 11-08 验收跑实际执行的那 12 个）。

其余测试是"别让它悄悄降级"：
  · 版本、空计划、未知模板、未知键 → 明确报错；
  · `on_shortfall` 多档 → 必须报 `dsl_on_shortfall_pending`（有序兜底链是 S3-4b，
    S3-4a **不许**只用第一档偷偷跑）；
  · `missing` 与 `on_shortfall` 同时写 → 报错（二选一，别猜）。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'quests')
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")
DSL = os.path.join(QUEST, "battle.dsl.json")
#: 大空洞目录里的 plan.ir.json 从 2026-11-09 起是**生成物**（`dsl.py --write` 会覆盖它）。
IR = os.path.join(QUEST, "plan.ir.json")
#: 封板副本：2026-11-08 真机验收跑（rc=0 + mismatch=0）用的那一份 IR。
#: ★ 等价性测试只认它 —— 否则一次 `dsl.py --write quests/大空洞/plan.ir.json`
#:   就把"标准答案"换成编译器自己的输出，测试变成"dsl == dsl"，永远绿但什么都没守住。
IR_FROZEN = os.path.join(ROOT, "tests", "fixtures", "ir_大空洞_20261108_frozen.json")
IR_FROZEN_SHA256 = "03103e7b28a7d90efacc5e18a143d9bec37a46875ff5f1ae41d8a8fa5e9e2e24"
sys.path.insert(0, os.path.join(ROOT, "runner"))

import actions as A      # noqa: E402
import dsl as D          # noqa: E402
import templates as TPL  # noqa: E402


def _load(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def _norm(atoms):
    """去掉只给人看的 note 字段，再逐原子比较。"""
    return [{k: v for k, v in a.items() if k != "note"} for a in atoms]


def _loop_semantic(loop):
    """`loop` 里决定战斗语义的键（去掉运行期档位 `apple`）。

    与 `runner/plan_equivalence.py::LOOP_RUNTIME_ONLY` 同口径：apple 不影响
    任何一个技能/出卡动作，只影响 AP 不足时点哪种果实。
    """
    import plan_equivalence as EQ
    return {k: v for k, v in (loop or {}).items()
            if k not in EQ.LOOP_RUNTIME_ONLY}


class TestEquivalence(unittest.TestCase):
    """★核心：DSL 编译产物 == 2026-11-08 真机验收跑用的那份 IR（封板副本）。"""

    def test_compiled_equals_frozen_ir(self):
        plan = D.compile_to_ir(_load(DSL))
        frozen = _load(IR_FROZEN)
        self.assertEqual(_norm(plan["atoms"]), _norm(frozen["atoms"]),
                         "DSL 编译产物与封板副本不一致")
        self.assertEqual(plan["quest"], frozen["quest"])
        self.assertEqual(plan["record_store"], frozen["record_store"])
        # loop 里 apple 是运行期档位（AP 不够吃哪种果实），不改变任何战斗动作，
        # 且用户会按当天存货换（2026-11-14 指定"吃铜苹果、不碰晶石"）。
        # 只比 count / interval_s —— 它们才真的改变"打几遍、隔多久"。
        self.assertEqual(_loop_semantic(plan["loop"]),
                         _loop_semantic(frozen["loop"]))
        self.assertEqual(plan["schema_version"], frozen["schema_version"])

    def test_frozen_fixture_is_immutable(self):
        """封板副本只读：它一旦被改，上面的"标准答案"就失效了，所以钉 sha256。"""
        import hashlib
        with open(IR_FROZEN, "rb") as f:
            got = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(got, IR_FROZEN_SHA256,
                         "tests/fixtures/ir_大空洞_20261108_frozen.json 被改动过——"
                         "那是验收跑的封板副本，要改结论请重新跑真机再换，别改文件")

    def test_expanded_equals_frozen_expansion(self):
        """展开模板后同样逐原子相等（= 11-08 真机实际执行的 12 个原子）。"""
        mine = TPL.expand(A.plan_from_dict(D.compile_to_ir(_load(DSL))), ROOT)
        theirs = TPL.expand(A.plan_from_dict(_load(IR_FROZEN)), ROOT)
        self.assertEqual(len(theirs.atoms), 12,
                         "验收跑的展开结果应为 12 个原子（改动需同步本测试）")
        self.assertEqual(_norm(mine.atoms), _norm(theirs.atoms))

    def test_shipped_ir_in_sync_with_dsl(self):
        """防手改：大空洞/plan.ir.json 是生成物，原子必须与 DSL 编译结果一致。

        这条**不是**封板证明（两边同源，天然一致），只是"生成物有没有被人手改"的看门狗；
        真正的封板证明是上面的 `test_compiled_equals_frozen_ir`。
        """
        shipped = _load(IR)
        plan = D.compile_to_ir(_load(DSL))
        self.assertEqual(_norm(shipped["atoms"]), _norm(plan["atoms"]),
                         "生成物 plan.ir.json 与 battle.dsl.json 不同步——"
                         "别手改它，改动请写进 battle.dsl.json 再重新生成")

    def test_compiled_plan_passes_ir_validation(self):
        plan = D.compile_to_ir(_load(DSL))       # 内部已跑 plan_from_dict
        self.assertEqual(A.unsupported_ops(A.plan_from_dict(plan)), [])


class TestGuards(unittest.TestCase):
    def _base(self):
        return _load(DSL)

    def _assert_code(self, d, code):
        with self.assertRaises(A.PlanError) as cm:
            D.compile_to_ir(d)
        self.assertEqual(getattr(cm.exception, "code", None), code,
                         "错误码不对：%s" % (cm.exception,))

    def test_bad_version(self):
        d = self._base()
        d["dsl_version"] = 2
        self._assert_code(d, "dsl_bad_version")

    def test_empty_turns(self):
        d = self._base()
        d["turns"] = []
        self._assert_code(d, "dsl_empty")

    def test_unknown_template(self):
        d = self._base()
        d["turns"][0]["skills"] = ["不存在的模板"]
        self._assert_code(d, "dsl_unknown_skill")

    def test_unknown_top_level_key(self):
        d = self._base()
        d["waves"] = [1, 2, 3]        # 故意用错层（wave 是 S3-4 之后才考虑）
        self._assert_code(d, "dsl_unknown_field")

    def test_duplicate_turn(self):
        d = self._base()
        d["turns"][1]["turn"] = 1
        self._assert_code(d, "dsl_bad_turn")

    def test_multi_tier_shortfall_compiles_to_chain(self):
        """S3-4b（2026-11-11）：多档现在编译成**数组**（有序兜底链），不再是报错。"""
        d = self._base()
        d["turns"][0]["cards"]["slots"][0] = {
            "role": "np",
            "on_shortfall": ["any_red", "any", "skip"],
        }
        plan = D.compile_to_ir(d)
        self.assertEqual(plan["atoms"][1]["slots"][0],
                         {"role": "np", "missing": ["any_red", "any", "skip"]})

    def test_single_tier_still_compiles_to_string(self):
        """单档必须仍然是**字符串**——否则现有 IR 逐字节就不等（封板副本会红）。"""
        plan = D.compile_to_ir(self._base())
        self.assertEqual(plan["atoms"][1]["slots"][0]["missing"], "any")

    def test_chain_rejects_bad_tier_and_empty(self):
        d = self._base()
        d["turns"][0]["cards"]["slots"][0] = {
            "role": "np", "on_shortfall": ["any_red", "随便点"]}
        self._assert_code(d, "dsl_bad_cards")
        d = self._base()
        d["turns"][0]["cards"]["slots"][0] = {"role": "np", "on_shortfall": []}
        self._assert_code(d, "dsl_bad_cards")

    def test_single_tier_shortfall_is_accepted(self):
        d = self._base()
        d["turns"][0]["cards"]["slots"][0] = {
            "role": "np", "on_shortfall": ["any_red"]}
        plan = D.compile_to_ir(d)
        self.assertEqual(plan["atoms"][1]["slots"][0],
                         {"role": "np", "missing": "any_red"})

    def test_missing_and_shortfall_conflict(self):
        d = self._base()
        d["turns"][0]["cards"]["slots"][0] = {
            "role": "np", "missing": "any", "on_shortfall": ["skip"]}
        self._assert_code(d, "dsl_bad_cards")

    def test_bad_role(self):
        d = self._base()
        d["turns"][0]["cards"]["slots"][0] = {"role": "全部都要"}
        self._assert_code(d, "dsl_bad_cards")

    def test_bad_apple(self):
        d = self._base()
        d["loop"]["apple"] = "钻石苹果"
        self._assert_code(d, "dsl_bad_loop")

    def test_turn_without_body(self):
        d = self._base()
        d["turns"][0] = {"turn": 9}
        self._assert_code(d, "dsl_bad_turn")

    def test_shipped_dsl_files_are_valid(self):
        """仓库里所有 battle.dsl.json 都必须能编译（防止留下坏样例）。"""
        n = 0
        for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "quests")):
            for fn in files:
                if not fn.endswith(".dsl.json"):
                    continue
                p = os.path.join(dirpath, fn)
                with open(p, "r", encoding="utf-8-sig") as f:
                    D.compile_to_ir(json.load(f))
                n += 1
        self.assertGreaterEqual(n, 1, "一个 DSL 文件都没找到？")


class TestSemanticLayerBoundary(unittest.TestCase):
    """2026-11-08 拍板 / 11-11 落地：语义层与逃生口的边界。

    规则：`skills` 只收模板名；`actions` 只收**语义层还没有写法**的原子，且必须写 note。
    这里把每条规则钉死——否则"顺手写个原子"会慢慢把语义层绕空。
    """

    def _base(self):
        return _load(DSL)

    def _assert_code(self, d, code):
        with self.assertRaises(A.PlanError) as cm:
            D.compile_to_ir(d)
        self.assertEqual(getattr(cm.exception, "code", None), code,
                         "错误码不对：%s" % (cm.exception,))

    def test_skills_rejects_inline_atom(self):
        """skills 里塞动作必须报错（以前能编译通过，是把语义层绕空的第一个口子）。"""
        d = self._base()
        d["turns"][0]["skills"].append({"op": "wait_phase", "phases": ["command"]})
        self._assert_code(d, "dsl_bad_skills")

    def test_escape_hatch_rejects_implemented_op(self):
        """已经有语义层写法的原子（macro/pick/技能）不许走逃生口。"""
        d = self._base()
        d["turns"][0]["actions"] = [{"op": "macro", "src": "x.record",
                                     "seg": "S1", "note": "录像回放"}]
        self._assert_code(d, "dsl_escape_hatch_closed")

    def test_escape_hatch_is_empty_after_semantic_fields(self):
        """五个动作都有字段了 ⇒ 逃生口是空表：以前能写的 select_enemy 现在必须报错。"""
        d = self._base()
        d["turns"][0]["actions"] = [{"op": "select_enemy", "index": 1,
                                     "note": "中间那只才是 boss 的从者"}]
        self._assert_code(d, "dsl_escape_hatch_closed")

    def test_escape_hatch_error_points_at_the_field(self):
        """报错要直接告诉人该改用哪个字段，否则只知道"不许写"照样卡住。"""
        d = self._base()
        d["turns"][0]["actions"] = [{"op": "wait_phase", "phases": ["command"],
                                     "note": "等出牌"}]
        with self.assertRaises(A.PlanError) as cm:
            D.compile_to_ir(d)
        self.assertIn("turn.wait", str(cm.exception))

    def test_note_rule_still_armed_for_future_ops(self):
        """逃生口将来若再放进新原子，"必须写 note"这条仍要生效（机制不能拆掉）。"""
        d = self._base()
        d["turns"][0]["actions"] = [{"op": "select_enemy", "index": 1}]
        old = D.ESCAPE_HATCH_OPS
        try:
            D.ESCAPE_HATCH_OPS = ("select_enemy",)
            self._assert_code(d, "dsl_escape_hatch_no_note")
            d["turns"][0]["actions"][0]["note"] = "中间那只才是 boss 的从者"
            plan = D.compile_to_ir(d)
            self.assertIn({"op": "select_enemy", "index": 1,
                           "note": "中间那只才是 boss 的从者"}, plan["atoms"])
        finally:
            D.ESCAPE_HATCH_OPS = old

    # ---------- 五个语义动作（2026-11-11）----------
    def test_turn_verbs_compile_in_documented_order(self):
        """固定展开顺序：cancel → wait → swap → skills → select_enemy → reread → pick。"""
        d = self._base()
        d["turns"][0].update({
            "cancel": True, "wait": "command", "swap": {"from": 1, "to": 4},
            "select_enemy": 2, "reread": True})
        atoms = D.compile_to_ir(d)["atoms"]
        self.assertEqual([a["op"] for a in atoms[:7]],
                         ["cancel", "wait_phase", "order_change", "include",
                          "select_enemy", "reread_hand", "pick"])
        self.assertEqual(atoms[1]["phases"], ["command"])
        self.assertEqual(atoms[2], {"op": "order_change", "from": 1, "to": 4})
        self.assertEqual(atoms[4], {"op": "select_enemy", "index": 2})

    def test_wait_accepts_phase_array(self):
        d = self._base()
        d["turns"][0]["wait"] = ["command", "card_select"]
        atoms = D.compile_to_ir(d)["atoms"]
        self.assertEqual(atoms[0], {"op": "wait_phase",
                                    "phases": ["command", "card_select"]})

    def test_verbs_alone_make_a_valid_turn(self):
        """只有 swap 的回合是有意义的（换人那回合不一定出卡）。"""
        d = self._base()
        d["turns"][0].clear()
        d["turns"][0].update({"turn": 1, "swap": {"from": 1, "to": 4}})
        atoms = D.compile_to_ir(d)["atoms"]
        self.assertEqual(atoms[0], {"op": "order_change", "from": 1, "to": 4})
        self.assertEqual([a["op"] for a in atoms], ["order_change", "include",
                                                    "pick", "include", "pick"])

    def test_wait_rejects_unknown_phase(self):
        d = self._base()
        d["turns"][0]["wait"] = "commnad"        # 故意拼错
        self._assert_code(d, "dsl_bad_turn")

    def test_swap_rejects_out_of_range_and_same(self):
        d = self._base()
        d["turns"][0]["swap"] = {"from": 0, "to": 4}
        self._assert_code(d, "dsl_bad_turn")
        d = self._base()
        d["turns"][0]["swap"] = {"from": 2, "to": 2}
        self._assert_code(d, "dsl_bad_turn")

    def test_select_enemy_rejects_out_of_range(self):
        d = self._base()
        d["turns"][0]["select_enemy"] = 4
        self._assert_code(d, "dsl_bad_turn")

    def test_cancel_and_reread_are_booleans(self):
        d = self._base()
        d["turns"][0]["cancel"] = "yes"
        self._assert_code(d, "dsl_bad_turn")

    def test_badge_slot_can_carry_token(self):
        """`role=badge` 要 token 才能过 IR 校验；以前白名单没 token ⇒ 这种槽永远编译不过。"""
        d = self._base()
        d["turns"][0]["cards"]["slots"][0] = {"role": "badge", "color": "red",
                                              "token": "A",
                                              "on_shortfall": ["skip"]}
        plan = D.compile_to_ir(d)
        self.assertEqual(plan["atoms"][1]["slots"][0],
                         {"role": "badge", "color": "red", "token": "A",
                          "missing": "skip"})

    def test_slots_over_three_rejected_by_dsl(self):
        """4 槽应报 dsl_bad_cards（以前报 dsl_compile_invalid，把锅甩给编译器）。"""
        d = self._base()
        d["turns"][0]["cards"]["slots"].append({"role": "any"})
        self._assert_code(d, "dsl_bad_cards")

    def test_slot_rejects_non_ir_field(self):
        """`emblem`/`optimistic` 文档里曾写成"透传"，但 IR 不认——现在写在槽里就报错。"""
        d = self._base()
        d["turns"][0]["cards"]["slots"][0]["emblem"] = 1
        self._assert_code(d, "dsl_unknown_field")


if __name__ == "__main__":
    unittest.main(verbosity=2)
