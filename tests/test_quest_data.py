# -*- coding: utf-8 -*-
"""关卡快照（`quests/<关>/waves.json`）+ 计划面数体检。

体检的价值只有一句话：**"计划少写一回合"这种错，加载期就该红，不该等你烧掉一管 AP 才发现。**
所以这里的核心测试是 `test_short_plan_is_caught`，其余是"别让坏快照把体检带偏"：
版本、缺 waves、缺 source.data_utc、以及"没快照时不许拦路"。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'quests')
import copy
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEST = os.path.join(ROOT, "tests", "fixtures", "quests", "大空洞")
DSL = os.path.join(QUEST, "battle.dsl.json")
sys.path.insert(0, os.path.join(ROOT, "runner"))

import actions as A      # noqa: E402
import dsl as D          # noqa: E402
import quest_data as Q   # noqa: E402
import templates as TPL  # noqa: E402


def _load(p):
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def _plan(dsl_dict):
    return TPL.expand(A.plan_from_dict(D.compile_to_ir(dsl_dict)), ROOT)


class TestSnapshot(unittest.TestCase):
    def test_snapshot_is_valid_and_matches_device(self):
        """大空洞的静态数据必须与 11-08 真机跑对得上：7 AP、3 面、第 3 面 25416 HP。"""
        w = Q.load(QUEST)
        self.assertIsNotNone(w, "quests/大空洞/waves.json 缺失")
        self.assertEqual(w["waves_schema"], 1)
        self.assertEqual(w["quest"], "大空洞")
        self.assertEqual(w["quest_id"], 93000008)
        self.assertEqual(w["consume_ap"], 7)
        self.assertEqual(len(w["waves"]), 3, "面数必须取 stages 的条数")
        third = w["waves"][2]
        self.assertEqual(len(third["enemies"]), 1)
        self.assertEqual(third["enemies"][0]["hp"], 25416)

    def test_wave_content(self):
        w = Q.load(QUEST)
        self.assertEqual([e["hp"] for e in w["waves"][0]["enemies"]], [3763] * 3)
        self.assertEqual(sum(e["hp"] for e in w["waves"][1]["enemies"]),
                         4835 + 5140 + 4988)
        self.assertEqual(w["waves"][2]["enemies"][0]["class"], "saber")

    def test_source_records_data_version(self):
        """快照必须能追溯是哪一版数据——否则数值变了分不清是数据旧还是计划错。"""
        w = Q.load(QUEST)
        self.assertTrue(w["source"]["data_utc"])
        self.assertTrue(w["source"]["min_app"])


class TestCheckPlan(unittest.TestCase):
    def _base(self):
        return _load(DSL)

    def test_shipped_dsl_passes(self):
        waves = Q.load(QUEST)
        errors, infos = Q.check_plan(waves, _plan(self._base()))
        self.assertEqual(errors, [])
        self.assertTrue(any("3" in i for i in infos), infos)

    def test_short_plan_is_caught(self):
        """核心：少写一回合 = 最后一面没人清，必须红。"""
        d = self._base()
        d["turns"] = d["turns"][:-1]
        waves = Q.load(QUEST)
        errors, _ = Q.check_plan(waves, _plan(d))
        self.assertEqual(len(errors), 1)
        self.assertIn("面", errors[0])

    def test_more_turns_than_waves_is_allowed(self):
        """一面打两回合是正常打法，不许拦。"""
        d = self._base()
        extra = copy.deepcopy(d["turns"][-1])
        extra["turn"] = 4
        d["turns"].append(extra)
        errors, infos = Q.check_plan(Q.load(QUEST), _plan(d))
        self.assertEqual(errors, [])
        self.assertTrue(any("4" in i for i in infos), infos)

    def test_no_snapshot_does_not_block(self):
        """离线数据是可选的：没快照时必须放行，不能因为缺数据就不让人跑。"""
        errors, infos = Q.check_plan(None, _plan(self._base()))
        self.assertEqual(errors, [])
        self.assertTrue(infos)


class TestSnapshotGuards(unittest.TestCase):
    def _base(self):
        return _load(os.path.join(QUEST, "waves.json"))

    def test_bad_version(self):
        d = self._base()
        d["waves_schema"] = 2
        with self.assertRaises(A.PlanError) as cm:
            Q.validate(d)
        self.assertEqual(getattr(cm.exception, "code", None), "waves_bad_version")

    def test_missing_source_utc(self):
        d = self._base()
        d["source"] = {"kind": "chaldea"}
        with self.assertRaises(A.PlanError) as cm:
            Q.validate(d)
        self.assertEqual(getattr(cm.exception, "code", None), "waves_bad_source")

    def test_enemy_without_hp(self):
        d = self._base()
        del d["waves"][0]["enemies"][0]["hp"]
        with self.assertRaises(A.PlanError) as cm:
            Q.validate(d)
        self.assertEqual(getattr(cm.exception, "code", None), "waves_bad_waves")

    def test_empty_waves(self):
        d = self._base()
        d["waves"] = []
        with self.assertRaises(A.PlanError) as cm:
            Q.validate(d)
        self.assertEqual(getattr(cm.exception, "code", None), "waves_bad_waves")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestAtlasBuilder(unittest.TestCase):
    """活动/冠位关卡的快照来源：Atlas 单关 JSON（`/quest/<id>/1`）。

    Chaldea 的数据包只收免费关卡，所以这条路是冠位关的唯一来源。这里用一份
    合成的最小 JSON 钉住"读哪几个字段"，避免真去联网。
    """

    def _quest(self):
        return {
            "id": 99999999, "name": "冠位研鑽戦〔テスト〕 Ⅶ", "consume": 40,
            "stages": [{"wave": 1, "enemies": [
                {"name": "ボス", "hp": 3000000, "lv": 100,
                 "svt": {"id": 9946490, "classId": 4, "className": "rider"}},
                {"name": "取り巻き", "hp": 150000, "lv": 84,
                 "svt": {"id": 9946890, "classId": 4}},
            ]}],
        }

    def test_builds_waves_and_classes(self):
        d = Q.build_from_atlas_quest(self._quest(), "测试关")
        self.assertEqual(d["quest"], "测试关")
        self.assertEqual(d["quest_id"], 99999999)
        self.assertEqual(d["consume_ap"], 40)
        self.assertEqual(len(d["waves"]), 1)
        es = d["waves"][0]["enemies"]
        self.assertEqual([e["hp"] for e in es], [3000000, 150000])
        self.assertEqual(es[0]["class"], "rider")
        self.assertEqual(es[1]["class"], "rider")      # classId 兜底
        self.assertEqual(d["source"]["kind"], "atlas")
        self.assertTrue(d["source"]["fetched_utc"])

    def test_rejects_quest_without_stages(self):
        """漏了 URL 末尾的 `/1` 就没有 stages——必须报出来，不许生成空快照。"""
        q = self._quest()
        q.pop("stages")
        with self.assertRaises(A.PlanError) as cm:
            Q.build_from_atlas_quest(q)
        self.assertEqual(getattr(cm.exception, "code", None), "waves_bad_atlas")


class TestGrandSnapshots(unittest.TestCase):
    """五个冠位关（都刷最高档 Ⅶ）的快照：1 面大血牛，HP 必须对得上。"""

    EXPECTED = {
        "剑冠武藏": (94145407, 3153860),
        "枪冠借两宝红宝具": (94146807, 3531284),
        "狂冠海叔借水呆": (94146507, 3600806),
        "骑冠诺亚": (94149807, 2713490),
        "杀冠亚兹拉尔-借杀狐": (94150507, 2050356),
    }

    def test_all_grand_snapshots(self):
        for name, (qid, hp) in self.EXPECTED.items():
            with self.subTest(name=name):
                w = Q.load(os.path.join(ROOT, "quests", name))
                self.assertIsNotNone(w, "%s 缺 waves.json" % name)
                self.assertEqual(w["quest_id"], qid)
                self.assertEqual(len(w["waves"]), 1,
                                 "%s 的 Ⅶ 是单面关（面数取 stages 条数）" % name)
                total = sum(e["hp"] for e in w["waves"][0]["enemies"])
                self.assertEqual(total, hp)

    def test_generic_quest_has_no_snapshot(self):
        """娄希三宝具是**通用解**（对绝大多数 333 关卡），不绑单一关卡 ⇒ 不该有快照。

        有快照反而危险：那会把一个通用计划钉在某一关上。
        """
        d = os.path.join(ROOT, "tests", "fixtures", "quests", "娄希三宝具")
        self.assertIsNone(Q.load(d), "通用计划不该有关卡快照")
