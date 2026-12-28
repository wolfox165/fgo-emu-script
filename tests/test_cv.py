# -*- coding: utf-8 -*-
"""S2-B1：画面库（cv.json）的加载、换算、校验与"行为等价"回归。

这个文件的核心不是"能读 JSON"，而是三条**不许悄悄变**的约束：

1. **数据 == 代码口径**：`cv.json` 里每个键的值必须与 B1 之前写死在
   `PhaseConfig` 类属性里的值逐个相等（模板路径按 normpath 比）。任何一项
   对不上都说明"搬家搬错了"——这类错误不会报错，只会让识别在某个边角上
   悄悄变差，所以必须由测试钉住。
2. **缺文件/坏文件 = 旧行为**：`cv.json` 不存在或解析失败时，`PhaseConfig`
   必须原样退回类属性（= B1 之前），并且在 `cv.last_error()` 里留下原因；
   静默退回而不留痕，是这里最危险的失败模式。
3. **等价性用真帧验**：同一帧分别用"画面库"和"代码兜底"两套配置分类，
   结果必须一致（fixtures 全量 + 真机黄金帧包，有就比）。

第 1 条同时是**迁移证明**：数据文件是手写的，代码是旧的，两者相等才说明
"阈值真的搬出去了，而且没搬歪"。
"""

# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures', 'anchors')
import json
import os
import shutil
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
TMP = os.path.join(ROOT, "tests", "_tmp", "cv")
GOLDEN_PACK = os.path.join(ROOT, "work", "live_20261107_gate1", "live3",
                           "frames")
sys.path.insert(0, os.path.join(ROOT, "runner"))
import cv as cv_lib  # noqa: E402
import phase_detect as pd  # noqa: E402

#: 已知没有搬进 cv.json 的属性（死键：全工程 0 引用，仅历史遗留）。
#: 任何**新增**的未迁移属性都会让 test_data_matches_legacy_values 变红。
DEAD_ATTRS = frozenset({"changed_fraction", "local_changed_fraction",
                        "stable_fraction"})


class TestShippedCv(unittest.TestCase):
    """工程里那份 cv.json 本身是否完整、合法、与代码口径一致。"""

    def setUp(self):
        self.data = cv_lib.load()
        self.assertTrue(self.data, "cv.json 没读到（%s）"
                        % cv_lib.last_error())

    def test_schema_valid(self):
        problems = cv_lib.validate(self.data, known_attrs=pd._CONFIG_ATTRS)
        self.assertEqual(problems, [], "cv.json 结构问题：%r" % (problems,))

    def test_templates_exist(self):
        missing = cv_lib.check_templates(self.data)
        self.assertEqual(missing, [], "模板文件缺失：%r" % (missing,))

    def test_no_unknown_keys(self):
        """JSON 里的键必须都是代码认识的属性（拼错就会静默不生效）。"""
        cfg = pd.PhaseConfig(self.data)
        self.assertEqual(cfg.cv_unknown, (), "cv.json 有代码不认识的键：%r"
                         % (cfg.cv_unknown,))

    def test_data_matches_legacy_values(self):
        """★ 迁移证明：数据文件里的值 == B1 之前写死在代码里的值。"""
        legacy = pd.PhaseConfig(data={})          # 类属性兜底 = 旧口径
        attrs = cv_lib.values(self.data)
        missing, wrong = [], []
        for k in sorted(pd._CONFIG_ATTRS):
            if k in DEAD_ATTRS:
                continue
            self.assertIn(k, attrs, "属性 %s 没进 cv.json" % k)
            want, got = getattr(legacy, k), attrs[k]
            if isinstance(want, str) and isinstance(got, str):
                want, got = os.path.normpath(want), os.path.normpath(got)
            if want != got:
                wrong.append((k, want, got))
        self.assertEqual(wrong, [], "cv.json 与代码默认值不一致：%r" % (wrong,))

    def test_dead_attrs_are_really_dead(self):
        """DEAD_ATTRS 不能用来藏活属性：它们必须真的没人读。"""
        import glob
        import re
        srcs = {}
        for p in (glob.glob(os.path.join(ROOT, "runner", "*.py"))
                  + glob.glob(os.path.join(ROOT, "gui", "*.py"))):
            with open(p, encoding="utf-8", errors="replace") as f:
                srcs[p] = f.read()
        for k in DEAD_ATTRS:
            pat = re.compile(r"\.%s\b" % k)
            hits = [os.path.basename(p) for p, s in srcs.items()
                    if pat.search(s)]
            self.assertEqual(hits, [], "%s 其实还在被引用：%r" % (k, hits))

    def test_regions_are_normalized(self):
        """区域/中心点必须是 0~1 归一化（否则换分辨率就错位）。"""
        for _s, _v, el in cv_lib.iter_elements(self.data):
            for k, v in (el.get("conf") or {}).items():
                if k.endswith("_region") or k == "region":
                    self.assertTrue(all(0.0 <= float(x) <= 1.0 for x in v),
                                    "%s 不是归一化：%r" % (k, v))
                if k.endswith("_center") or k == "center":
                    self.assertTrue(all(0.0 <= float(x) <= 1.0 for x in v),
                                    "%s 不是归一化：%r" % (k, v))

    def test_pixel_values_stay_pixels(self):
        """像素类标量不能被"顺手归一化"（半径 60 变成 0.0375 就是事故）。"""
        attrs = cv_lib.values(self.data)
        self.assertEqual(attrs["attack_radius"], 60)
        self.assertEqual(attrs["attack_min_px"], 3000)
        self.assertEqual(attrs["card_bucket_min_px"], 3000)
        self.assertEqual(attrs["card_buckets"], 6)


class TestLoading(unittest.TestCase):
    """缺文件 / 坏文件 / 半截文件的行为。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _write(self, name, obj):
        p = os.path.join(TMP, name)
        with open(p, "w", encoding="utf-8") as f:
            if isinstance(obj, str):
                f.write(obj)
            else:
                json.dump(obj, f, ensure_ascii=False)
        return p

    def test_missing_file_falls_back_to_code_defaults(self):
        p = os.path.join(TMP, "nope.json")
        self.assertEqual(cv_lib.load(p), {})
        self.assertIn("不存在", cv_lib.last_error(p) or "")
        cfg = pd.PhaseConfig(cv_lib.load(p))
        legacy = pd.PhaseConfig(data={})
        self.assertFalse(cfg.cv_loaded)
        self.assertEqual(cfg.attack_center, legacy.attack_center)
        self.assertEqual(cfg.card_region, legacy.card_region)

    def test_corrupt_json_falls_back_and_reports(self):
        p = self._write("bad.json", "{ 这不是 json")
        self.assertEqual(cv_lib.load(p), {})
        self.assertIn("解析失败", cv_lib.last_error(p) or "")

    def test_non_dict_toplevel_falls_back(self):
        p = self._write("list.json", [1, 2, 3])
        self.assertEqual(cv_lib.load(p), {})
        self.assertIn("顶层", cv_lib.last_error(p) or "")

    def test_partial_override_only_touches_given_key(self):
        p = self._write("partial.json", {
            "cv_version": 1, "resolution": [1600, 900],
            "screens": {"result": {"variants": {"default": {"elements": [
                {"name": "bright_floor", "kind": "metric",
                 "conf": {"result_bright_min": 0.80}}]}}}}})
        cfg = pd.PhaseConfig(cv_lib.load(p))
        legacy = pd.PhaseConfig(data={})
        self.assertAlmostEqual(cfg.result_bright_min, 0.80)
        self.assertEqual(cfg.card_region, legacy.card_region)
        self.assertEqual(cfg.attack_disc_score, legacy.attack_disc_score)

    def test_unknown_key_is_recorded_not_applied(self):
        p = self._write("typo.json", {
            "cv_version": 1, "resolution": [1600, 900],
            "screens": {"result": {"variants": {"default": {"elements": [
                {"name": "bright_floor", "kind": "metric",
                 "conf": {"result_bright_mim": 0.9}}]}}}}})
        data = cv_lib.load(p)
        cfg = pd.PhaseConfig(data)
        self.assertIn("result_bright_mim", cfg.cv_unknown)
        self.assertFalse(hasattr(cfg, "result_bright_mim"))

    def test_validate_catches_structural_problems(self):
        bad = {
            "cv_version": 2,
            "resolution": [0, 0],
            "screens": {"result": {"variants": {"default": {"elements": [
                {"name": "x", "kind": "wrong", "conf": {}},
                {"name": "x", "kind": "metric", "conf": {"a": 1}}]}}}},
        }
        problems = " ".join(cv_lib.validate(bad))
        for want in ("cv_version", "resolution", "kind", "conf", "重名",
                     "command"):
            self.assertIn(want, problems, problems)

    def test_forbidden_screens_from_cv(self):
        table = cv_lib.forbidden_screens()
        self.assertEqual(set(table), {"ap_recover", "friend_request"})
        for name, v in table.items():
            self.assertTrue(os.path.isabs(v["template"]), name)
            self.assertTrue(os.path.exists(v["template"]), name)
            self.assertEqual(len(v["region"]), 4)
            self.assertGreater(v["threshold"], 0.0)
        self.assertEqual(table["ap_recover"]["region"], (300, 20, 1300, 300))
        self.assertEqual(table["friend_request"]["region"],
                         (380, 150, 1220, 360))


class TestConvert(unittest.TestCase):
    """归一化换算（B3 换设备时唯一要动的入口）。"""

    def test_region_roundtrip_is_exact_at_reference(self):
        for px in ((1300, 640, 1580, 900), (60, 560, 1560, 780),
                   (600, 10, 1010, 120), (360, 72, 1420, 300),
                   (100, 195, 1550, 260), (650, 760, 1250, 880)):
            norm = [round(px[0] / 1600.0, 6), round(px[1] / 900.0, 6),
                    round(px[2] / 1600.0, 6), round(px[3] / 900.0, 6)]
            self.assertEqual(cv_lib.to_px_region(norm), px, norm)

    def test_point_roundtrip(self):
        self.assertEqual(cv_lib.to_px_point([0.8875, 0.855556]), (1420, 770))

    def test_scales_to_other_resolution(self):
        """B3 预留：同一份数据在 1280x720 上按比例还原。"""
        self.assertEqual(cv_lib.to_px_region([0.0375, 0.622222, 0.975, 0.866667],
                                             res=(1280, 720)),
                         (48, 448, 1248, 624))

    def test_pixel_region_passes_through(self):
        """已经写成像素的区域不该被二次换算（宽容，防手改数据踩坑）。"""
        self.assertEqual(cv_lib.convert_value("card_region", [60, 560, 1560, 780]),
                         (60, 560, 1560, 780))

    def test_template_path_resolution(self):
        self.assertEqual(cv_lib.resolve_path("anchors/x.png"),
                         os.path.join(ROOT, "anchors", "x.png"))
        abs_p = os.path.join(ROOT, "anchors", "x.png")
        self.assertEqual(cv_lib.resolve_path(abs_p), abs_p)


class TestPackaging(unittest.TestCase):
    """cv.json 必须**随发行版发布**，否则 exe 会静默退回代码兜底（改了数据不生效）。"""

    def test_spec_bundles_cv_json(self):
        with open(os.path.join(ROOT, "package", "emu_portable.spec"),
                  encoding="utf-8") as f:
            spec = f.read()
        self.assertIn('"cv.json"', spec,
                      "emu_portable.spec 的 DATA_FILES 缺 cv.json")

    def test_manifest_covers_cv_json(self):
        import importlib.util
        path = os.path.join(ROOT, "package", "gen_manifest.py")
        spec = importlib.util.spec_from_file_location("gen_manifest", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertIn("cv.json", mod.DATA_FILES,
                      "gen_manifest.py 的 DATA_FILES 缺 cv.json（首启不会 seed 到 exe 旁）")

    def test_cv_json_not_a_startup_requirement(self):
        """cv.json 缺失 → 退回代码兜底（行为不变），**不该**拦住 exe 启动。"""
        with open(os.path.join(ROOT, "package", "entry.py"),
                  encoding="utf-8") as f:
            src = f.read()
        start = src.find("_REQUIRED_TEMPLATES = (")
        end = src.find(")", start)
        self.assertGreater(start, 0)
        self.assertNotIn("cv.json", src[start:end],
                         "cv.json 被列进启动必需清单：删掉它 exe 就不启动了，"
                         "但它缺失只是退回代码默认值")


class TestThresholdLedger(unittest.TestCase):
    """S2-B5：台账是 cv.json 的投影；改了数据不更新台账 → 红。"""

    def test_ledger_is_up_to_date(self):
        import threshold_ledger as TL
        ok, diff = TL.check()
        msg = ("docs/THRESHOLDS.md 过期（改完 cv.json 请跑 "
               "`py -3.10 -X utf8 runner/threshold_ledger.py --write`）："
               + diff[:1500])
        self.assertTrue(ok, msg)

    def test_ledger_covers_every_threshold(self):
        import threshold_ledger as TL
        text = TL.build()
        for _s, _v, el in cv_lib.iter_elements(cv_lib.load()):
            for k in (el.get("conf") or {}):
                self.assertIn(k, text, "台账漏了 %s" % k)

    def test_ledger_is_deterministic(self):
        import threshold_ledger as TL
        self.assertEqual(TL.build(), TL.build())


class TestPreflight(unittest.TestCase):
    """S2-B6：模板缺失 = 未知（必须停），不能当成"这个画面没出现"。"""

    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        os.makedirs(TMP, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(TMP, ignore_errors=True)

    def _cv_with(self, mutate):
        data = json.loads(json.dumps(cv_lib.load()))
        mutate(data)
        return data

    def test_shipped_cv_passes(self):
        pf = cv_lib.preflight()
        self.assertEqual(pf["problems"], [])
        self.assertEqual(pf["missing_required"], [])
        self.assertTrue(pf["cv_present"])

    def test_preflight_independent_of_cwd(self):
        """2026-12-16：cv.json 里模板是工程根相对路径（anchors/…）。
        旧 preflight/check_templates 直接 os.path.exists(v) → 随 cwd 变：
        源码版从 gui/ 启动时误报缺 4 个必需模板并拒跑。"""
        old = os.getcwd()
        os.chdir(TMP)
        try:
            pf = cv_lib.preflight()
            missing = cv_lib.check_templates()
        finally:
            os.chdir(old)
        self.assertEqual(pf["missing_required"], [], pf)
        self.assertEqual(pf["missing_optional"], [], pf)
        self.assertEqual(missing, [])

    def test_missing_required_template_blocks(self):
        def mutate(d):
            for _s, _v, el in cv_lib.iter_elements(d):
                if el.get("required"):
                    for k, v in el["conf"].items():
                        if k.endswith("_template"):
                            el["conf"][k] = v.replace(".png", "_gone.png")
                    break
        pf = cv_lib.preflight(self._cv_with(mutate))
        self.assertTrue(pf["missing_required"], pf)
        self.assertIn("必需模板", cv_lib.format_preflight(pf))

    def test_missing_optional_only_warns(self):
        def mutate(d):
            for _s, _v, el in cv_lib.iter_elements(d):
                if el.get("required"):
                    continue
                for k, v in el["conf"].items():
                    if k.endswith("_template"):
                        el["conf"][k] = v.replace(".png", "_gone.png")
                    break
        pf = cv_lib.preflight(self._cv_with(mutate))
        self.assertEqual(pf["missing_required"], [])
        self.assertTrue(pf["missing_optional"], pf)

    def test_absent_cv_is_legal(self):
        """cv.json 整个不存在 = 没启用画面库（退回代码默认值），不该拦。"""
        pf = cv_lib.preflight({})
        self.assertFalse(pf["cv_present"])
        self.assertEqual(pf["problems"], [])
        self.assertEqual(pf["missing_required"], [])

    def test_classify_flags_missing_template(self):
        """classify 必须把"加载失败的模板"写进 feat，而不是静默 0 分。"""
        img = pd.load_frame(os.path.join(FIXTURES, "np_now.png"))
        orig = pd._load_tpl
        pd._load_tpl = lambda path, scale=1.0: None
        try:
            ph, feat = pd.classify(img)
        finally:
            pd._load_tpl = orig
        self.assertIn("missing_tpl", feat, "缺模板没被标记（会被当成否定）")
        self.assertTrue(feat["missing_tpl"])


class TestSingleSourceOfTruth(unittest.TestCase):
    """GUI 刷本循环（battle_loop）与闸门3 判的是同一批画面，数值必须一致。

    B1 之前这两处各写一套（数值当时相同，但改一处另一处不会跟着动）。
    现在 battle_loop 也读 cv.json；本用例防止它悄悄漂回去。
    """

    def test_battle_loop_reads_same_forbidden_screens(self):
        sys.path.insert(0, os.path.join(ROOT, "gui"))
        import battle_loop as bl
        table = cv_lib.forbidden_screens()
        for name, (tpl_attr, region_attr, th_attr) in {
                "ap_recover": ("AP_RECOVER_TPL", "AP_RECOVER_REGION",
                               "AP_RECOVER_TH"),
                "friend_request": ("FRIEND_REQ_TITLE_TPL", "FRIEND_REQ_REGION",
                                   "FRIEND_REQ_TH")}.items():
            want = table[name]
            self.assertEqual(os.path.normpath(getattr(bl, tpl_attr)),
                             os.path.normpath(want["template"]), name)
            self.assertEqual(tuple(getattr(bl, region_attr)), want["region"],
                             name)
            self.assertAlmostEqual(float(getattr(bl, th_attr)),
                                   float(want["threshold"]), 6, name)


class TestMultiResolution(unittest.TestCase):
    """S2-B4：同一帧缩到别的分辨率，分类结论必须一样。

    B4 之前这里全塌：区域是 1600x900 的绝对像素，720p 上 pluck 到左上角，
    9 张现场帧**全部判 other**（不是"略有出入"，是彻底失效）。
    """

    #: (帧文件, 期望阶段) —— 覆盖 command/card_select/result/overlay/popup/bond_up
    GOLD = (("np_now.png", "command"),
            ("w1_cardsel.png", "card_select"),
            ("result_dark.png", "result"),
            ("flash_live.png", "result"),
            ("ap_recover_live.png", "overlay"),
            ("sort_dialog_live.png", "popup"),
            ("bond_up_live.png", "bond_up"),
            ("intro_live.png", "other"))

    def _resize(self, img, w, h):
        import cv2
        return cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)

    def test_same_verdict_across_resolutions(self):
        bad = []
        for fn, want in self.GOLD:
            img = pd.load_frame(os.path.join(FIXTURES, fn))
            self.assertEqual(pd.classify(img)[0], want, fn)
            for (w, h) in ((1280, 720), (1920, 1080)):
                got = pd.classify(self._resize(img, w, h))[0]
                if got != want:
                    bad.append((fn, w, h, want, got))
        self.assertEqual(bad, [], "换分辨率后分类变了：%r" % (bad,))

    def test_regions_and_counts_scale(self):
        cfg = pd.PhaseConfig()
        small = pd._scaled_config(cfg, 1280, 720)
        self.assertEqual(small.card_region, (48, 448, 1248, 624))
        self.assertEqual(small.attack_center, (1136, 616))
        self.assertAlmostEqual(small.tpl_scale, 0.8, 6)
        # 像素计数按面积缩放（0.8*0.8=0.64）
        self.assertEqual(small.attack_min_px, int(round(3000 * 0.64)))
        # 幂等：同一尺寸再取一次不该变
        again = pd._cfg_for(pd.load_frame(os.path.join(FIXTURES, "np_now.png")),
                            small)
        self.assertIs(again, small)

    def test_reference_resolution_is_identity(self):
        cfg = pd.PhaseConfig()
        self.assertIs(pd._scaled_config(cfg, 1600, 900), cfg)


class TestBehaviorEquivalence(unittest.TestCase):
    """同一帧、两套配置（画面库 vs 代码兜底）必须给出同一结论。"""

    def setUp(self):
        self.legacy = pd.PhaseConfig(data={})
        self.loaded = pd.PhaseConfig()

    def _frames(self, limit=40):
        out = []
        for fn in sorted(os.listdir(FIXTURES))[:limit]:
            if not fn.lower().endswith((".png", ".jpg")):
                continue
            try:
                out.append((fn, pd.load_frame(os.path.join(FIXTURES, fn))))
            except Exception:      # noqa: BLE001 - 坏帧跳过
                continue
        return out

    def test_fixtures_classify_identically(self):
        frames = self._frames()
        self.assertGreaterEqual(len(frames), 10, "fixtures 太少，等于没验")
        bad = []
        for fn, img in frames:
            a = pd.classify(img, self.legacy)[0]
            b = pd.classify(img, self.loaded)[0]
            if a != b:
                bad.append((fn, a, b))
        self.assertEqual(bad, [], "画面库改变了分类结果：%r" % (bad,))

    def test_golden_pack_classifies_identically(self):
        """真机 46 帧黄金帧包（work/ 里，不入库；没有就跳过）。"""
        import emu_frame
        if not os.path.isdir(GOLDEN_PACK):
            self.skipTest("没有黄金帧包（work/ 不入库）")
        pack = emu_frame.FramePack(GOLDEN_PACK)
        self.assertGreater(len(pack), 0)
        bad = []
        for i in range(len(pack)):
            img = pack.load(i)
            if img is None:
                continue
            a = pd.classify(img, self.legacy)[0]
            b = pd.classify(img, self.loaded)[0]
            if a != b:
                bad.append((pack.entries[i].get("frame_id"), a, b))
        self.assertEqual(bad, [], "黄金帧包上分类变了：%r" % (bad,))


if __name__ == "__main__":
    unittest.main(verbosity=2)
