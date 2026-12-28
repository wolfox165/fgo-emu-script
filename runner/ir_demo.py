# -*- coding: utf-8 -*-
"""IR 计划的"一条命令"现场验收（S3-3 / S3-1 的收口跑）。

做四件事，任何一步失败就停下并打印原因：

1. 进关：关卡面板 → 助战选择（按 `quests/<关>/support_profile.json` 切职阶、
   按参照行挑人）→ 队伍指纹校验 → 开始任务；
2. 等 `command`；
3. 跑 `plan.ir.json`（模板引用版）并录帧包；
4. 用帧包离线回放，打印 `mismatch`。
5. （可选）再跑 `plan.json`（录像版）做对照——默认不做，避免无谓消耗 AP。

用法（默认 dry：只打印将要做什么，不点一下）：

```bash
py -3.10 -X utf8 runner/ir_demo.py                       # 预演
py -3.10 -X utf8 runner/ir_demo.py --live                # 真跑（要人在旁边看）
py -3.10 -X utf8 runner/ir_demo.py --live --compare      # 真跑 + 回放校验
py -3.10 -X utf8 runner/ir_demo.py --live --compare --node 455,420   # 面板没展开时
```

★ 前提（2026-11-08 现场踩过两次）：
  `keymap.loop.quest_panel_tap` 是"点**已经展开的**关卡面板"，**不是**"点地图节点"。
  面板没展开时，往那个坐标点会选中**附近的另一个节点**（实测把「宅邸残迹」AP3 的面板
  点开了，然后 20s 等不到助战列表）。要么先把目标关节点开，要么用 `--node X,Y`
  让脚本按"先点节点 → 再点面板"走。

退出码：0 = 全绿；2 = 某步失败（看 reason）；6 = 配置问题（缺模板/缺参照/参数格式）。
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "gui"))

QUEST_DEFAULT = os.path.join(ROOT, "quests", "通用三面")
IR_PLAN = "plan.ir.json"


def _log(msg):
    print("[ir-demo] %s" % msg, flush=True)


def preflight_quest_data(quest_dir, plan_path):
    """开跑前的关卡体检：计划回合数 vs 关卡面数（读本地快照，不联网、不点屏幕）。

    少写一回合 = 最后一面没人清 = 白烧一管 AP，所以这里**拦**，不是警告。
    没有 `waves.json` 时直接放行——离线数据是可选的，不能因为缺数据就不让人跑。
    """
    import json as _json
    import actions as A
    import quest_data as Q
    import templates as TPL
    try:
        waves = Q.load(quest_dir)
    except A.PlanError as e:
        _log("✗ 关卡快照非法 [%s]：%s" % (getattr(e, "code", "?"), e))
        return False
    if waves is None:
        _log("（没有 %s，跳过面数体检）" % Q.WAVES_FILE)
        return True
    _log("关卡 %s：%d 面 / %s AP"
         % (waves["quest"], len(waves["waves"]), waves.get("consume_ap")))
    try:
        with open(plan_path, "r", encoding="utf-8-sig") as f:
            d = _json.load(f)
        if isinstance(d, dict) and "dsl_version" in d:
            import dsl as D
            d = D.compile_to_ir(d)
        plan = TPL.expand(A.plan_from_dict(d), ROOT)
    except A.PlanError as e:
        _log("✗ 计划读不了 [%s]：%s" % (getattr(e, "code", "?"), e))
        return False
    errors, infos = Q.check_plan(waves, plan, os.path.basename(plan_path))
    for i in infos:
        _log("  · %s" % i)
    for e in errors:
        _log("  ✗ %s" % e)
    return not errors


def prepare_battle(quest_dir, live, outdir, node=None):
    """进关：助战选择 + 队伍指纹 + 开始任务。返回 True=已开战。

    ★ `node`：地图上的**关节点**坐标（`--node x,y`）。2026-11-08 现场踩到：
      `quest_panel_tap` 的语义是"点**已经展开的**关卡面板"，不是"点地图节点"。
      面板没展开时，往面板位置点会**选中该位置附近的另一个关卡节点**
      （实测把「宅邸残迹」(AP3) 的面板点开了），然后一路等不到助战列表。
      给了 `--node` 就按"先点节点 → 再点面板"的顺序走。
    """
    import battle_loop as BL
    bl = BL.BattleLoop(clickset={}, live=live, outdir=outdir,
                       log_cb=_log, quest_dir=quest_dir)
    os.makedirs(bl.outdir, exist_ok=True)
    km = bl.km.get("loop") or {}
    if node:
        _log("点地图节点 %s（打开关卡面板）" % (tuple(node),))
        bl._tap(int(node[0]), int(node[1]), "关卡节点")
        time.sleep(2.5 if live else 0)
    panel = km.get("quest_panel_tap") or (900, 220)
    _log("点关卡面板 %s" % (tuple(panel),))
    bl._tap(int(panel[0]), int(panel[1]), "关卡面板")
    time.sleep(7 if live else 0)
    if not bl._support_select():
        _log("助战选择失败：%s" % (getattr(bl, "summary", "") or "见上"))
        return False
    if not bl._team_start():
        _log("开始任务失败：%s" % (getattr(bl, "summary", "") or "见上"))
        return False
    return True


def run_plan(quest_dir, plan_path, live, outdir, record_frames):
    import json
    import plan_runner as PR
    with open(plan_path, "r", encoding="utf-8-sig") as f:
        plan = json.load(f)
    plan.setdefault("_path", plan_path)
    r = PR.PlanRunner(plan, quest_dir, live=live, outdir=outdir,
                      record_frames=record_frames, log_cb=_log)
    rc, summary = r.run()
    try:
        r.trace.close()
    except Exception:                                # noqa: BLE001
        pass
    return rc, summary, getattr(r, "reason", None), getattr(r.trace, "path", None)


def replay_check(frames_dir):
    """回放帧包，返回 mismatch 条数（0 = 全绿；None = 帧包缺失/读不了）。

    ★2026-11-08 修：旧实现写的是 `replay.main(argv)`，但 `replay.main()` 是
    **零参数**的（它自己 parse sys.argv）→ 真机跑完一局、正要校验时直接
    `TypeError: main() takes 0 positional arguments but 1 was given` 崩掉
    （第 11 跑现场，rc=0 的好局被这个 bug 打断）。改成直接调底层
    `replay.replay_pack()`，返回 (mismatches, checked, rows)。
    """
    import os as _os
    import replay
    if not _os.path.isdir(frames_dir):
        return None
    mismatches, checked, _rows = replay.replay_pack(frames_dir)
    _log("回放 %d 帧，mismatch=%d" % (checked, len(mismatches)))
    for m in mismatches[:10]:
        _log("  ✗ %s" % (m,))
    return len(mismatches)


def main(argv=None):
    ap = argparse.ArgumentParser(description="IR 计划现场验收（一条命令）")
    ap.add_argument("--quest", default=QUEST_DEFAULT)
    ap.add_argument("--plan", default=None, help="默认 <quest>/plan.ir.json")
    ap.add_argument("--live", action="store_true", help="真实注入（默认预演）")
    ap.add_argument("--compare", action="store_true",
                    help="跑完用帧包离线回放校验（mismatch 必须 0）")
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--node", default=None, metavar="X,Y",
                    help="地图关节点坐标（面板未展开时必给：先点节点再点面板）")
    args = ap.parse_args(argv)

    node = None
    if args.node:
        try:
            node = tuple(int(v) for v in str(args.node).replace("，", ",").split(","))
        except ValueError:
            _log("--node 格式应为 X,Y：%r" % (args.node,))
            return 6
        if len(node) != 2:
            _log("--node 需要两个数：%r" % (args.node,))
            return 6

    quest_dir = os.path.abspath(args.quest)
    plan_path = args.plan or os.path.join(quest_dir, IR_PLAN)
    if not os.path.exists(plan_path):
        _log("计划不存在：%s" % plan_path)
        return 6
    outdir = args.outdir or os.path.join(ROOT, "tests", "_tmp",
                                         "ir_demo_%s" % time.strftime("%H%M%S"))
    frames = os.path.join(outdir, "frames")
    os.makedirs(outdir, exist_ok=True)

    _log("模式=%s 计划=%s" % ("LIVE" if args.live else "预演(dry)",
                              os.path.relpath(plan_path, ROOT)))
    _log("输出=%s" % os.path.relpath(outdir, ROOT))

    if not preflight_quest_data(quest_dir, plan_path):
        _log("预检不通过：计划连面都清不完，先别花 AP（改计划再来）")
        return 6

    if not args.live:
        _log("预演：不点任何东西。真跑请加 --live（并确认人在旁边）。")
        return 0

    if not prepare_battle(quest_dir, True, outdir, node=node):
        return 2
    # 首个原子自己会等 command（且要求连续 4 拍确认），这里只给演出一点余量
    _log("已开战，等演出结束（首个原子内部还会等 command 稳定）…")
    time.sleep(8)

    rc, summary, reason, trace = run_plan(quest_dir, plan_path, True, outdir,
                                          frames)
    _log("计划结果 rc=%d reason=%s" % (rc, reason))
    _log("summary: %s" % summary)
    if trace:
        _log("trace: %s" % trace)
    if rc != 0:
        return 2
    if args.compare:
        if not os.path.isdir(frames):
            _log("没有帧包可回放（--record-frames 未写入？）")
            return 2
        _log("离线回放帧包 …")
        bad = replay_check(frames)
        if bad is None:
            _log("没有帧包可回放（%s）" % frames)
            return 2
        if bad:
            _log("回放校验失败（mismatch=%d）" % bad)
            return 2
    _log("✅ 全绿")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
