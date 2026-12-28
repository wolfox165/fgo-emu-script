# -*- coding: utf-8 -*-
"""S1-A7：帧回放 harness（无 adb 重放感知/决策，与黄金结果 diff）。
S1-A8：决策序列对比（真跑 trace vs 影子 trace，逐回合 diff）。

## 为什么

S1 之后所有判定都吃"一帧画面"（A5）。只要把那一帧和**当时的判断**一起存下来
（A7 的帧包），就能在**没有模拟器、没有游戏**的机器上重跑整套感知：

- 改阈值/改判据前先回放：`mismatch=0` 才有资格谈"没改坏"；
- 换设备/换分辨率后跑一遍就知道哪些判据塌了；
- 出事故时把帧包丢给别人，他也能复现同一份判断（不用远程连模拟器）。

`compare` 做的事更简单也更狠：把两次运行的**决策序列**并排列出来。
真跑（`tap`）与影子（`shadow_tap`）在同一个口径上对齐——坐标、顺序、出卡选择
只要有一处不同就红。这就是 A8 的"逐回合对比"。

## 用法

```bash
# 回放帧包（退出码 0=全部一致，1=有不一致，2=用法/文件问题）
py -3.10 -X utf8 runner/replay.py --frames tests/_tmp/live_run3/frames

# 只看报告，不看体量巨大的明细
py -3.10 -X utf8 runner/replay.py --frames <dir> --report replay.json --quiet

# 决策序列对比（真跑 vs 影子）
py -3.10 -X utf8 runner/replay.py compare --a <live>/trace.jsonl \
                                         --b <shadow>/trace.jsonl
```

## 口径（写死，别改）

- 回放**只读帧**：不启动 adb、不写 trace、不改任何配置。
- 一个帧包条目 = 一次决策；`phase` 是当时的黄金判断（由 plan_runner 写入）。
- `hand` 条目额外记了手牌/宝具位条数，回放会重算并比较——**只比条数与坐标**，
  不比纹章名（纹章依赖关卡的 emblems.json，回放环境不保证有）。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "gui"))

import phase_detect as pd  # noqa: E402
import cv as cv_lib  # noqa: E402
import emu_frame  # noqa: E402
import tap_gate  # noqa: E402
from emu_trace import read_trace  # noqa: E402

#: 决策事件类型（compare 用）。`shadow_tap` 与 `tap` 视为同一类。
DECISION_KINDS = ("tap", "shadow_tap", "hand", "end", "step")


def _keymap():
    """回放用的 keymap（只用于 tap_role；读不到就空表，不抛）。

    S2-B3：keymap 里坐标是 0~1 归一化，`tap_role` 判攻击框/九键用的是像素，
    所以必须经 geom 解析——漏了这一步，回放会把所有段内点击判成 other。
    """
    try:
        import geom
        return geom.load_keymap()
    except Exception:                   # noqa: BLE001
        return {}


def replay_pack(pack_dir, report_path=None, quiet=False, max_mismatch=0,
                cv_path=None):
    """回放一个帧包；返回 (mismatches, checked, rows)。

    每条不一致形如 `{"frame_id","kind","want","got"}`。
    `cv_path` 给了就用**那份**画面库（S2 的工作流：先拿候选 cv 跑一遍
    黄金帧集，mismatch=0 才允许覆盖 cv.json）。
    """
    pack = emu_frame.FramePack(pack_dir)
    km = _keymap()
    cfg = pd.PhaseConfig(cv_lib.load(cv_path)) if cv_path else pd.PhaseConfig()
    mismatches = []
    rows = []
    checked = 0
    for i, rec in enumerate(pack.entries):
        img = pack.load(i)
        if img is None:
            mismatches.append({"frame_id": rec.get("frame_id"),
                               "kind": "load", "want": "image",
                               "got": "missing"})
            continue
        checked += 1
        row = {"frame_id": rec.get("frame_id"), "reason": rec.get("reason"),
               "want_phase": rec.get("phase")}
        # 1) 阶段
        if rec.get("phase") is not None:
            ph, feat = pd.classify(img, cfg)
            row["got_phase"] = ph
            row["bright"] = round(float(feat.get("bright_frac", 0.0)), 3)
            if ph != rec["phase"]:
                mismatches.append({"frame_id": rec.get("frame_id"),
                                   "kind": "phase", "want": rec["phase"],
                                   "got": ph})
        # 2) 手势语义角色（段内点击的证据帧）
        if rec.get("reason") == "tap_verify" and rec.get("x") is not None:
            got_role = tap_gate.tap_role(rec["x"], rec["y"], km)
            row["role"] = got_role
            if rec.get("role") and got_role != rec["role"]:
                mismatches.append({"frame_id": rec.get("frame_id"),
                                   "kind": "role", "want": rec["role"],
                                   "got": got_role})
        # 3) 出卡决策（只比条数：纹章名依赖关卡配置）
        if rec.get("reason") == "hand":
            try:
                from card_find import find_cards
                cards = find_cards(img)
            except Exception as e:      # noqa: BLE001
                cards = None
                row["cards_error"] = repr(e)[:80]
            if cards is not None:
                row["cards"] = len(cards)
                if rec.get("cards") is not None and len(cards) != rec["cards"]:
                    mismatches.append({"frame_id": rec.get("frame_id"),
                                       "kind": "cards",
                                       "want": rec["cards"],
                                       "got": len(cards)})
            try:
                np_now = pd.np_slots_at(img)
            except Exception:       # noqa: BLE001
                np_now = []
            row["np"] = len(np_now)
            if rec.get("np") is not None and len(np_now) != rec["np"]:
                mismatches.append({"frame_id": rec.get("frame_id"),
                                   "kind": "np", "want": rec["np"],
                                   "got": len(np_now)})
        rows.append(row)
    rep = {"pack": os.path.abspath(pack_dir), "frames_total": len(pack),
           "frames_skipped": pack.skipped, "checked": checked,
           "mismatch": len(mismatches), "mismatches": mismatches,
           "cv": os.path.abspath(cv_path) if cv_path else "cv.json(默认)",
           "cv_loaded": bool(getattr(cfg, "cv_loaded", False)),
           "rows": rows}
    if report_path:
        try:
            with open(report_path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(rep, f, ensure_ascii=False, indent=2)
        except OSError as e:
            print("写报告失败: %s" % e)
    if not quiet:
        for r in rows:
            print("%-7s %-10s phase=%-12s want=%-12s cards=%s np=%s %s"
                  % (r.get("frame_id"), str(r.get("reason")),
                     str(r.get("got_phase")), str(r.get("want_phase")),
                     r.get("cards", "-"), r.get("np", "-"),
                     r.get("role") or ""))
        for m in mismatches:
            print("⚠ %s %s: 期望 %r 得到 %r"
                  % (m.get("frame_id"), m.get("kind"), m.get("want"),
                     m.get("got")))
    print("回放 %d 帧（%d 条决策），mismatch=%d（跳过 %d 帧：坏行/缺图）"
          % (checked, len(rows), len(mismatches), pack.skipped))
    return mismatches, checked, rows


def _decisions(trace_path):
    """从 trace 取决策序列（已归一化：shadow_tap → tap）。"""
    out = []
    for e in read_trace(trace_path):
        k = e.get("kind")
        if k not in DECISION_KINDS:
            continue
        if k == "tap" or k == "shadow_tap":
            out.append({"kind": "tap", "x": e.get("x"), "y": e.get("y"),
                        "tag": e.get("tag") or "",
                        "shadow": k == "shadow_tap"})
        elif k == "hand":
            out.append({"kind": "hand",
                        "cards": len(e.get("cards") or []),
                        "np": len(e.get("np") or [])})
        elif k == "step":
            out.append({"kind": "step", "step": e.get("step"),
                        "seq": e.get("seq")})
        elif k == "end":
            out.append({"kind": "end", "code": e.get("code")})
    return out


def compare_traces(path_a, path_b, ignore_end=True, quiet=False,
                   prefix=False):
    """逐条对比两次运行的决策序列；返回差异列表（空=一致）。

    `prefix=True`：只比"两边都观察到"的那一段（影子模式天然只能看到前缀——
    它不注入，游戏不会往下走）。严格模式（默认）会把"一边多出/少掉"也算差异。
    """
    a = _decisions(path_a)
    b = _decisions(path_b)
    diffs = []
    n = max(len(a), len(b))
    if prefix:
        # 影子侧天然以 end 收尾（不注入 → 卡在校验上）；剪掉末尾的 end 再比，
        # 否则"影子停下来"会被误报成决策差异。
        if a and a[-1]["kind"] == "end":
            a = a[:-1]
        if b and b[-1]["kind"] == "end":
            b = b[:-1]
        n = min(len(a), len(b))
        if not quiet:
            print("（prefix 模式：只比两边都有的前 %d 条决策）" % n)
    for i in range(n):
        ea = a[i] if i < len(a) else None
        eb = b[i] if i < len(b) else None
        if ea is None or eb is None:
            if ignore_end and ((ea and ea["kind"] == "end")
                               or (eb and eb["kind"] == "end")):
                continue
            diffs.append({"i": i, "kind": "missing",
                          "a": ea, "b": eb})
            continue
        if ea["kind"] != eb["kind"]:
            diffs.append({"i": i, "kind": "type", "a": ea, "b": eb})
            continue
        if ea["kind"] == "tap":
            if (ea["x"], ea["y"]) != (eb["x"], eb["y"]):
                diffs.append({"i": i, "kind": "tap_xy", "a": ea, "b": eb})
        elif ea["kind"] == "hand":
            if (ea["cards"], ea["np"]) != (eb["cards"], eb["np"]):
                diffs.append({"i": i, "kind": "hand", "a": ea, "b": eb})
        elif ea["kind"] == "step":
            if ea["step"] != eb["step"] or ea["seq"] != eb["seq"]:
                diffs.append({"i": i, "kind": "step", "a": ea, "b": eb})
        elif ea["kind"] == "end":
            if ignore_end:
                continue
            if ea["code"] != eb["code"]:
                diffs.append({"i": i, "kind": "end", "a": ea, "b": eb})
    if not quiet:
        print("A=%s（%d 条决策）  B=%s（%d 条决策）"
              % (os.path.basename(path_a), len(a),
                 os.path.basename(path_b), len(b)))
        for d in diffs:
            print("⚠ #%d %s：A=%r  B=%r"
                  % (d["i"], d["kind"], d["a"], d["b"]))
        print("差异 %d 处" % len(diffs))
    return diffs


def main():
    ap = argparse.ArgumentParser(description="S1-A7/A8 帧回放与决策对比")
    ap.add_argument("--version", action="store_true")
    ap.add_argument("--frames", default=None, help="帧包目录（含 frames.jsonl）")
    ap.add_argument("--report", default=None, help="把结果写成 JSON")
    ap.add_argument("--max-mismatch", type=int, default=0,
                    help="允许的不一致条数（默认 0=必须全一致）")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--cv", default=None, metavar="PATH",
                    help="用指定的画面库回放（默认工程根 cv.json）；"
                         "S2 换阈值时先拿候选文件跑黄金帧集")
    sub = ap.add_subparsers(dest="cmd")
    cp = sub.add_parser("compare", help="对比两次运行的决策序列")
    cp.add_argument("--a", required=True, help="trace.jsonl（真跑）")
    cp.add_argument("--b", required=True, help="trace.jsonl（影子/回放）")
    cp.add_argument("--quiet", action="store_true")
    cp.add_argument("--prefix", action="store_true",
                    help="只比两边都观察到的前缀（影子模式用）")
    args = ap.parse_args()

    if args.version:
        from version import VERSION
        print("replay.py · Emu-Script v%s" % VERSION)
        return 0

    if args.cmd == "compare":
        if not (os.path.exists(args.a) and os.path.exists(args.b)):
            print("trace 不存在：%s / %s" % (args.a, args.b))
            return 2
        diffs = compare_traces(args.a, args.b, quiet=args.quiet,
                               prefix=args.prefix)
        return 0 if not diffs else 1

    if not args.frames:
        print("需要 --frames <dir> 或 compare --a --b")
        return 2
    if not os.path.isdir(args.frames):
        print("帧包目录不存在: %s" % args.frames)
        return 2
    mismatches, _checked, _rows = replay_pack(
        args.frames, report_path=args.report, quiet=args.quiet,
        cv_path=args.cv)
    return 0 if len(mismatches) <= args.max_mismatch else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
