# -*- coding: utf-8 -*-
"""quest_config 关卡管理纯逻辑单测（2026-09-05）。"""
import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gui"))
import quest_config as QC  # noqa: E402

TMP = os.path.join(ROOT, "tests", "_tmp", "qc")


def mkdir_clean(p):
    shutil.rmtree(p, ignore_errors=True)
    os.makedirs(p, exist_ok=True)
    return p


class TestQuestConfig(unittest.TestCase):
    def setUp(self):
        self.root = mkdir_clean(TMP)   # 独立根，不碰真 quests/

    def test_create_quest(self):
        qd = QC.create_quest("测试关A", root=self.root)
        self.assertTrue(os.path.isdir(qd))
        self.assertTrue(os.path.isdir(os.path.join(qd, "record_store")))
        cfg = QC.load_quest_config(qd)
        self.assertEqual(len(cfg["layout"]["cards"]), 5)
        self.assertEqual(len(cfg["layout"]["badges"]), 5)
        self.assertTrue(cfg["np_slots"]["slots"])
        # 2026-12-04：新关默认建 DSL（技能/御主技能靠 skills/ 模板编辑），
        # 不再写 legacy plan.json。
        self.assertTrue(os.path.isfile(os.path.join(qd, "battle.dsl.json")))
        self.assertTrue(os.path.isfile(os.path.join(qd, "plan.ir.json")))
        self.assertFalse(os.path.exists(os.path.join(qd, "plan.json")))

    def test_create_quest_legacy_opt_in(self):
        """`with_dsl=False` 保留老行为（外部脚本/测试用）。"""
        qd = QC.create_quest("老式关", root=self.root, with_dsl=False)
        self.assertTrue(os.path.isfile(os.path.join(qd, "plan.json")))
        self.assertFalse(os.path.exists(os.path.join(qd, "battle.dsl.json")))
        with open(os.path.join(qd, "plan.json"), "r", encoding="utf-8") as _f:
            plan = json.load(_f)
        self.assertEqual(plan["quest"], "老式关")
        self.assertEqual(plan["sequence"], [])

    def test_new_quest_dsl_is_runnable(self):
        """新关的 DSL 必须开箱可编译、IR 与 DSL 同步（否则一建就是坏关）。"""
        import dsl_model as DM
        qd = QC.create_quest("可跑关", root=self.root)
        d = DM.load(qd)
        self.assertEqual(d["quest"], "可跑关")
        self.assertEqual(DM.validate(d, ROOT), [])
        ir = DM.compile_ir(d, ROOT)
        self.assertEqual([a["op"] for a in ir["atoms"]], ["pick"])
        with open(os.path.join(qd, "plan.ir.json"), "r",
                  encoding="utf-8") as _f:
            on_disk = json.load(_f)
        self.assertEqual(on_disk["atoms"], ir["atoms"])
        self.assertEqual(on_disk["quest"], "可跑关")

    def test_create_rejects_bad_names(self):
        for bad in ("", "  ", "a b", "a/b", "a:b", "a*b", "a?b", "a|b"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                QC.create_quest(bad, root=self.root)
        with self.assertRaises(ValueError):
            QC.create_quest("重复", root=self.root)
            QC.create_quest("重复", root=self.root)   # 已存在

    def test_rename_updates_plan_and_registry(self):
        qd = QC.create_quest("旧名", root=self.root)
        with open(os.path.join(qd, "plan.json"), "w", encoding="utf-8") as f:
            json.dump({"plan_version": 1, "quest": "旧名", "sequence": []}, f)
        with open(os.path.join(qd, "emblems.json"), "w", encoding="utf-8") as f:
            json.dump({"quest": "旧名", "emblems": []}, f)
        new = QC.rename_quest("旧名", "新名", root=self.root)
        self.assertEqual(os.path.basename(new), "新名")
        with open(os.path.join(new, "plan.json"), "r", encoding="utf-8") as _f:
            plan = json.load(_f)
        self.assertEqual(plan["quest"], "新名")
        with open(os.path.join(new, "emblems.json"), "r", encoding="utf-8") as _f:
            reg = json.load(_f)
        self.assertEqual(reg["quest"], "新名")
        with self.assertRaises(ValueError):
            QC.rename_quest("不存在", "xyz", root=self.root)

    def test_duplicate_copies_profile_and_quest_assets(self):
        """修 #15（2026-09-13）：复制关卡必须带上关卡配置（几何/宝具位/np_template）
        与关卡级资源（如 np3_tpl.png）——旧实现显式跳过配置，复制出的新关静默丢失
        关卡几何（与"复制当前关卡为模板"的提示矛盾）。
        S2-B2 起配置文件是 profile.json（只存与 keymap 的差异）。"""
        qd = QC.create_quest("源关2", root=self.root)
        # 写入与 keymap 默认不同的关卡几何 + np 模板，并放一个关卡级 PNG
        cfg = QC.load_quest_config(qd)
        cfg["np_slots"]["slots"] = {"np1": [111, 222]}
        cfg["note"] = "自定义"
        QC.save_quest_config(qd, cfg)
        with open(os.path.join(qd, "np3_tpl.png"), "wb") as f:
            f.write(b"PNG")
        dq = QC.duplicate_quest("源关2", "目标关2", root=self.root)
        with open(os.path.join(dq, QC.PROFILE_NAME), "r", encoding="utf-8") as f:
            got = json.load(f)
        self.assertEqual(got["np_slots"]["slots"], {"np1": [111, 222]})
        self.assertEqual(got["note"], "自定义")
        self.assertTrue(os.path.exists(os.path.join(dq, "np3_tpl.png")))
        # 合并后的配置也必须一样（差异键搬全了）
        self.assertEqual(QC.load_quest_config(dq)["np_slots"]["slots"],
                         {"np1": [111, 222]})
        self.assertFalse(os.path.exists(
            os.path.join(dq, "record_store", "r1.json")))

    def test_duplicate_excludes_records(self):
        qd = QC.create_quest("源关", root=self.root)
        os.makedirs(os.path.join(qd, "record_store"), exist_ok=True)
        with open(os.path.join(qd, "record_store", "r1.json"), "w",
                  encoding="utf-8") as f:
            f.write("{}")
        with open(os.path.join(qd, "plan.json"), "w", encoding="utf-8") as f:
            json.dump({"plan_version": 1, "quest": "源关",
                       "sequence": [{"type": "record", "src": "r1"}]}, f)
        dq = QC.duplicate_quest("源关", "目标关", root=self.root)
        self.assertFalse(os.path.exists(
            os.path.join(dq, "record_store", "r1.json")))
        with open(os.path.join(dq, "plan.json"), "r", encoding="utf-8") as _f:
            plan = json.load(_f)
        self.assertEqual(plan["quest"], "目标关")

    def test_duplicate_dsl_keeps_name_in_sync(self):
        """2026-12-04：复制 DSL 关卡时 `battle.dsl.json` 的 quest 名与
        `plan.ir.json` 都要跟着改（旧实现只改 plan.json/emblems/candidates）。"""
        import dsl_model as DM
        QC.create_quest("dsl源", root=self.root)
        dq = QC.duplicate_quest("dsl源", "dsl副本", root=self.root)
        d = DM.load(dq)
        self.assertEqual(d["quest"], "dsl副本")
        with open(os.path.join(dq, "plan.ir.json"), "r",
                  encoding="utf-8") as _f:
            self.assertEqual(json.load(_f)["quest"], "dsl副本")

    def test_duplicate_legacy_stays_legacy(self):
        """legacy 源关复制出来不许凭空多一份 DSL ——否则等价性比对会拿
        一份骨架去比源计划，判"不忠实迁移"。"""
        import dsl_model as DM
        QC.create_quest("老源", root=self.root, with_dsl=False)
        dq = QC.duplicate_quest("老源", "老副本", root=self.root)
        self.assertFalse(DM.has_dsl(dq))
        self.assertTrue(DM.has_legacy(dq))

    def test_rename_updates_dsl(self):
        """2026-12-04：DSL 关改名后 `battle.dsl.json` 与 `plan.ir.json` 同步。"""
        import dsl_model as DM
        QC.create_quest("旧DSL", root=self.root)
        new = QC.rename_quest("旧DSL", "新DSL", root=self.root)
        self.assertEqual(DM.load(new)["quest"], "新DSL")
        with open(os.path.join(new, "plan.ir.json"), "r",
                  encoding="utf-8") as _f:
            self.assertEqual(json.load(_f)["quest"], "新DSL")

    def test_delete_archives(self):
        QC.create_quest("待删", root=self.root)
        dst = QC.delete_quest("待删", root=self.root)
        self.assertTrue(os.path.isdir(dst))
        # 归档目录必须跟随 root（隔离），不得落到真工程 archive/
        self.assertIn(os.path.normpath(os.path.join(
            self.root, "..", "archive", "quest-deleted")), dst)
        self.assertNotIn(os.path.normpath(os.path.join(ROOT, "archive")), dst)
        self.assertFalse(os.path.exists(QC.quest_path("待删", self.root)))
        with self.assertRaises(ValueError):
            QC.delete_quest("不存在", root=self.root)

    def test_load_missing_quest_dir_falls_back_to_keymap(self):
        cfg = QC.load_quest_config(os.path.join(self.root, "无此关"))
        self.assertEqual(len(cfg["layout"]["cards"]), 5)
        self.assertTrue(cfg["np_slots"]["slots"])


class TestProfileDiff(unittest.TestCase):
    """S2-B2：profile.json 只存与 keymap 默认的差异；旧 quest.json 只读兼容。"""

    def setUp(self):
        self.root = mkdir_clean(TMP)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def test_new_quest_writes_no_redundant_keys(self):
        """新建关卡除了 quest 名，不该抄一份 keymap 默认值。"""
        qd = QC.create_quest("新关", root=self.root)
        with open(os.path.join(qd, QC.PROFILE_NAME), encoding="utf-8") as f:
            got = json.load(f)
        self.assertEqual(got, {"quest": "新关"})

    def test_save_writes_only_diff(self):
        qd = QC.create_quest("差异关", root=self.root)
        cfg = QC.load_quest_config(qd)
        cfg["np_slots"]["gold_min"] = 2000      # 唯一真实差异
        QC.save_quest_config(qd, cfg)
        with open(os.path.join(qd, QC.PROFILE_NAME), encoding="utf-8") as f:
            got = json.load(f)
        self.assertEqual(got.get("np_slots"), {"gold_min": 2000})
        self.assertNotIn("layout", got)
        again = QC.load_quest_config(qd)
        self.assertEqual(again["np_slots"]["gold_min"], 2000)
        self.assertEqual(len(again["layout"]["cards"]), 5)

    def test_save_drops_legacy_full_snapshot(self):
        """写新格式后，旧的 quest.json 全量副本必须消失（否则又变成两份真相）。"""
        qd = QC.create_quest("迁移关", root=self.root)
        legacy = os.path.join(qd, QC.QUEST_NAME)
        with open(legacy, "w", encoding="utf-8") as f:
            json.dump({"quest": "迁移关",
                       "layout": QC.load_keymap_defaults()["layout"],
                       "np_slots": {"gold_min": 2000}}, f)
        self.assertTrue(os.path.exists(legacy))
        QC.save_quest_config(qd, QC.load_quest_config(qd))
        self.assertFalse(os.path.exists(legacy))
        self.assertTrue(os.path.exists(os.path.join(qd, QC.PROFILE_NAME)))

    def test_load_prefers_profile_over_legacy(self):
        qd = QC.create_quest("双文件关", root=self.root)
        with open(os.path.join(qd, QC.QUEST_NAME), "w", encoding="utf-8") as f:
            json.dump({"quest": "双文件关", "np_slots": {"gold_min": 500}}, f)
        with open(os.path.join(qd, QC.PROFILE_NAME), "w", encoding="utf-8") as f:
            json.dump({"quest": "双文件关", "np_slots": {"gold_min": 2000}}, f)
        cfg = QC.load_quest_config(qd)
        self.assertEqual(cfg["np_slots"]["gold_min"], 2000)
        self.assertEqual(cfg["_source"], QC.PROFILE_NAME)

    def test_np_template_flows_through_single_entry(self):
        """np_template 过去是 plan_runner 自己再读一遍 quest.json；现在同一入口。"""
        qd = QC.create_quest("模板关", root=self.root)
        with open(os.path.join(qd, QC.PROFILE_NAME), "w", encoding="utf-8") as f:
            json.dump({"quest": "模板关",
                       "np_template": {"slots": {"np3": "np3_tpl.png"},
                                       "pad": 150, "min_score": 0.5}}, f)
        cfg = QC.load_quest_config(qd)
        self.assertEqual(cfg["np_template"]["slots"], {"np3": "np3_tpl.png"})

    def test_repo_has_no_full_snapshots_left(self):
        """★ 漂移守卫：工程里每个 profile.json 的 layout/np_slots 只能是差异键。

        有人（或某个工具）再写回全量副本时这条会红——那正是 B2 要根治的
        "改全局默认不生效"。
        """
        import glob
        defaults = QC.load_keymap_defaults()
        for p in sorted(glob.glob(os.path.join(ROOT, "quests", "*",
                                               QC.PROFILE_NAME))):
            with open(p, encoding="utf-8-sig") as f:
                cfg = json.load(f)
            for sec in ("layout", "np_slots"):
                for k, v in (cfg.get(sec) or {}).items():
                    self.assertNotEqual(
                        defaults[sec].get(k), v,
                        "%s 的 %s.%s 与 keymap 默认相同 → 应删掉这个键"
                        % (os.path.basename(os.path.dirname(p)), sec, k))

    def test_legacy_quest_json_still_loads(self):
        """旧关卡（只有 quest.json）照旧能读——运行目录/发行版数据不用迁移。"""
        qd = os.path.join(self.root, "旧关")
        os.makedirs(qd, exist_ok=True)
        with open(os.path.join(qd, QC.QUEST_NAME), "w", encoding="utf-8") as f:
            json.dump({"quest": "旧关", "np_slots": {"gold_min": 2000},
                       "note": "老格式"}, f)
        cfg = QC.load_quest_config(qd)
        self.assertEqual(cfg["np_slots"]["gold_min"], 2000)
        self.assertEqual(cfg["note"], "老格式")
        self.assertEqual(cfg["_source"], QC.QUEST_NAME)


class TestQuestPlanFixture(unittest.TestCase):
    """真实关卡：现状（无 quest.json）回退 keymap 且不报错。"""

    def test_real_quests_unchanged(self):
        for name in ["U奥尔加玛丽", "月光学姐杀狐2T"]:
            qd = os.path.join(ROOT, "quests", name)
            if not os.path.isdir(qd):
                continue
            cfg = QC.load_quest_config(qd)
            self.assertEqual(len(cfg["layout"]["cards"]), 5)
            self.assertIn("np1", cfg["np_slots"]["slots"])
            # 关键：不应覆盖现有关卡（不允许自动改写）
            self.assertFalse(os.path.exists(os.path.join(qd, "quest.json")),
                             "%s 不应被迁移测试改写" % name)


if __name__ == "__main__":
    unittest.main(verbosity=2)
