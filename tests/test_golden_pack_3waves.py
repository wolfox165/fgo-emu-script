"""黄金帧包回归：2026-11-13 真机完整通关（3 面）的那一场（S3-4b 后半验证）。

## 为什么单独一个文件

`tests/fixtures/frames_大空洞_20261113_3waves/` 是**第一份三面全通过**的真机
帧包（原 64 帧 / 15MB，这里留 10 张代表帧 / 2.8MB）。它和
`work/live_2026110*/frames/` 那四包的区别是：那四包全是 `(1,3)→(2,3)→(3,3)`
的**单场多面**记录，但 `phase` 条目里从来没有 `target_select`；这一包的
价值主要在**面边界**——三次 `first/next/next` 全落在真机上，HUD 读数
1/3 → 2/3 → 3/3 三次都对。

## 钉什么

1. `replay_pack()` 在这包上必须 **mismatch=0**（10 帧全对，含 hand 条目）；
2. 三张面边界帧的 HUD 读数必须逐帧是 `(1,3)`/`(2,3)`/`(3,3)`，
   且分数远高于阈值（真机帧实测 num_score ≥ 0.998）；
3. 用 `WaveTracker` 顺序喂这三帧必须走出 `first → next → next`；
4. 无 HUD 的那几帧（`card_select`/`result`/`overlay`/`bond_up`）必须**读不出**
   ——这是 fail-closed 的根，判据不许在非战斗画面上"猜"一个面号。

## 为什么不用 work/ 下的大包

`work/` 不进 git（`.gitignore` 里），CI/换机都拿不到。这里挑的 10 帧是
**覆盖全部相位 + 三次面边界的最小集合**（见 `pack_meta.json`）。
"""


# --- 素材夹具门禁：公开仓库不带游戏画面素材（见 docs/ASSETS.md），缺了就整体跳过 ---
try:
    from _assets_guard import require_assets as _require_assets
except ImportError:  # 以包方式运行 tests.* 时
    from tests._assets_guard import require_assets as _require_assets
_require_assets('tests/fixtures')
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))

import hud_wave as HW            # noqa: E402
import phase_detect as PD        # noqa: E402
import replay as RP              # noqa: E402

PACK = os.path.join(ROOT, "tests", "fixtures", "frames_大空洞_20261113_3waves")

#: 三张面边界帧 → 期望读数（真机逐帧实跑，见 pack_meta.json）
BOUNDARY = (("f0001", 1, 3), ("f0058", 2, 3), ("f0145", 3, 3))


def _entries():
    with open(os.path.join(PACK, "frames.jsonl"), encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def _img(fn):
    return PD.load_frame(os.path.join(PACK, fn))


class TestPackShape(unittest.TestCase):
    def test_pack_is_complete(self):
        rows = _entries()
        self.assertEqual(len(rows), 10, "黄金帧包必须是 10 帧")
        for r in rows:
            self.assertTrue(os.path.exists(os.path.join(PACK, r["file"])),
                            "帧图缺失: %s" % r["file"])

    def test_meta_explains_provenance(self):
        with open(os.path.join(PACK, "pack_meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual(meta["run"]["quest"], "大空洞")
        self.assertIn("waves_seen=[1,2,3]", meta["run"]["traces"])
        self.assertTrue(meta["_为什么挑这些"])

    def test_reasons_cover_every_phase(self):
        reasons = {r["reason"] for r in _entries()}
        self.assertEqual(reasons, {"phase", "hand", "last"},
                         "帧包的 reason 类型变了: %r" % (reasons,))


class TestReplayZeroMismatch(unittest.TestCase):
    def test_golden_pack_replays_clean(self):
        mism, checked, rows = RP.replay_pack(PACK, quiet=True)
        self.assertEqual(mism, [], "黄金帧包回放必须零不一致：%r" % (mism,))
        self.assertEqual(checked, 10)
        self.assertEqual(len(rows), 10)

    def test_every_recorded_phase_is_reproduced(self):
        """逐帧断言：录下来的 phase 必须被 classify 一模一样地还回来。"""
        for r in _entries():
            if r.get("phase") is None:
                continue
            got = PD.classify(_img(r["file"]))[0]
            self.assertEqual(got, r["phase"],
                             "%s 相位漂移：录 %s / 读 %s"
                             % (r["frame_id"], r["phase"], got))


class TestWaveBoundary(unittest.TestCase):
    """这一包的核心价值：三次面边界都是真机录下来的。"""

    def test_three_boundaries_read_exactly(self):
        for fid, num, den in BOUNDARY:
            r = next(x for x in _entries() if x["frame_id"] == fid)
            got = HW.read_wave(_img(r["file"]))
            self.assertIsNotNone(got, "%s 读不出 HUD（面边界判据退化）" % fid)
            self.assertEqual((got["num"], got["den"]), (num, den),
                             "%s 面号漂移" % fid)
            # 真机帧的分离度远好于阈值，留个下限防止模板被换坏。
            # 注：帧包里的图是 JPEG q=85 重编码过的（原帧 PNG 能到 1.000，
            # 冲压后降到 0.92 附近），所以这里不能钉 0.95。
            self.assertGreaterEqual(got["num_score"], 0.88,
                                    "%s 分子分数过低: %r" % (fid, got))
            self.assertGreaterEqual(got["den_score"], 0.80,
                                    "%s 分母分数过低: %r" % (fid, got))
            # 边际比绝对分更关键：真模态帧的 margin 一直很宽。
            # 注：'2' 与 '3' 是全套字形里最像的一对（互打 0.48），所以
            # 「2/3」那帧的 margin 只有 0.40，不能按 0.5 钉；
            # 阈值本身是 0.25，这里留 0.05 余量防止模板被换坏。
            self.assertGreaterEqual(got["num_margin"], 0.30,
                                    "%s 分子边际过低: %r" % (fid, got))

    def test_pack_meta_wave_field_matches_reader(self):
        """frames.jsonl 里我们补的 `wave` 字段必须与实时读的一致（防手改）。"""
        for r in _entries():
            if not r.get("wave"):
                continue
            got = HW.read_wave(_img(r["file"]))
            self.assertIsNotNone(got, "%s 元数据写了 wave 但读不出" % r["frame_id"])
            self.assertEqual([got["num"], got["den"]], r["wave"],
                             "%s 元数据与读者不一致" % r["frame_id"])

    def test_tracker_walks_first_next_next(self):
        trk = HW.WaveTracker()
        events = []
        seen = []
        for fid, _, _ in BOUNDARY:
            r = next(x for x in _entries() if x["frame_id"] == fid)
            got = HW.read_wave(_img(r["file"]))
            events.append(trk.observe_reading(got))
            if got:
                seen.append(got["num"])
        self.assertEqual(events, ["first", "next", "next"], events)
        self.assertEqual(seen, [1, 2, 3], "读到的面序号不对: %r" % (seen,))
        self.assertEqual(trk.last["num"], 3, "tracker 的 last 没跟上最后一帧")


def _trace():
    """这一场真机跑的原始 trace（与帧包同目录，65 条事件）。"""
    with open(os.path.join(PACK, "trace.jsonl"), encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


class TestDivergenceJudgeOnRealTrace(unittest.TestCase):
    """★ 面边界分歧判据的**真机旁证**（不需要再花 AP）。

    `_wave_diverged` 的两条规则（`next` 必须紧跟 `pick`、`back` 一律停）在
    2026-11-13 的离线测试里验过，但真机从没触发过——因为幸福路径不该触发。
    这一包 trace 是那一场真机跑的**完整事件流**（65 条，含 3 条 `wave` 与
    12 条 `step`），用它把判据在**真实时序**上重放一遍：
    三次面边界必须全部判成「不分歧」（否则就是误伤，正常跑会被无故打断）。
    """

    def test_real_trace_never_diverges(self):
        import plan_runner as PR
        steps = []
        checked = []
        for r in _trace():
            if r.get("kind") == "step":
                # 注意 trace 里的顺序：`step i` 先落，`wave` 后落（见 run()），
                # 而 `_wave_diverged` 拿的是 `seq[i-2]` —— 也就是**上一个** step。
                # 所以这里要取「当前 step 之前的那一个」，不是当前这一个。
                prev_op = steps[-1] if steps else None
                prev2_op = steps[-2] if len(steps) >= 2 else None
                steps.append(r.get("step"))
            elif r.get("kind") == "wave":
                got = PR.PlanRunner._wave_diverged(r.get("event"), prev_op,
                                                   prev2_op)
                checked.append((r.get("event"), prev_op, got))
        self.assertEqual(len(checked), 3,
                         "这一场应该恰好 3 条 wave 事件：%r" % (checked,))
        for ev, prev_op, got in checked:
            self.assertFalse(got, "幸福路径被判成分歧（误伤）："
                                  "event=%s prev_op=%s" % (ev, prev_op))
        # 三条的形状也钉住：first 在 pick 之前、两个 next 都紧跟 pick。
        self.assertEqual([c[0] for c in checked], ["first", "next", "next"])
        self.assertEqual([c[1] for c in checked],
                         ["use_servant_skill", "pick", "pick"],
                         "next 必须落在 pick 之后——这是判据的全部依据")

    def test_same_trace_with_a_shifted_boundary_would_stop(self):
        """反证：把第一条 next 的 prev_op 换成非 pick，判据必须报分歧。

        这条不伪造 trace，只是用同一批事件验证「规则本身有效」——
        真机上要看到这个行为，得故意把计划少写一个回合（要花 7 AP，没做）。
        """
        import plan_runner as PR
        self.assertTrue(PR.PlanRunner._wave_diverged("next",
                                                     "use_servant_skill"))
        self.assertTrue(PR.PlanRunner._wave_diverged("next", "wait_phase"))
        self.assertFalse(PR.PlanRunner._wave_diverged("next", "pick"))

    def test_non_combat_frames_refuse_to_read(self):
        """非战斗画面必须读不出面号（fail-closed），不许"猜"。"""
        for fid in ("f0013", "f0017", "f0022", "f0224", "f0216"):
            r = next(x for x in _entries() if x["frame_id"] == fid)
            info = {}
            got = HW.read_wave(_img(r["file"]), info=info)
            self.assertIsNone(got, "%s（%s）不该读出 HUD，却读到 %r"
                              % (fid, r["phase"], got))
            self.assertTrue(info.get("why"), "%s 拒绝时没写理由" % fid)


class TestTargetSelectStillIndependent(unittest.TestCase):
    """target_select 不在这一包里，但那条判据的夹具必须还在。

    2026-11-13 真跑时「请选择对象」只在临时截图里出现过（录进帧包的采样
    没撞上），所以这里只做存在性 + 分数的冒烟，详细断言在
    `tests/test_select_target.py`。
    """

    def test_modal_fixture_still_available(self):
        p = os.path.join(ROOT, "tests", "fixtures",
                         "select_target_modal_20261108.png")
        self.assertTrue(os.path.exists(p), "「请选择对象」夹具丢了")
        self.assertGreaterEqual(PD.select_target_score(PD.load_frame(p)), 0.95)


if __name__ == "__main__":
    unittest.main(verbosity=2)
