# -*- coding: utf-8 -*-
"""shortfall_audit：从一次真跑的 trace 反算「出卡到底走了哪一档兜底」。

为什么需要它
------------
`emu_trace` 记了 `hand`（手牌 + 宝具就绪）和 `tap`（点在哪），但**没有**记
`strategy.resolve` 的结论：trace 的事件只有
`run_start/include_expand/ir/cv_preflight/step/skill/master_skill/tap/hand/
select_target/wave/tap_verify/end`，没有 shortfall/fallback 事件。

于是「多档兜底链（missing=["any_red","any"]）在真机上真的命中第 1 档了吗」
这个问题，在 2026-11-14 大空洞探针那一跑里只能事后手工复算一遍
（结论：回合 1 第 2 槽解析成 `fallback_any_red` + confidence=low，实际点的
`card:2` 与之一致）。手工复算不能重复、不能上 CI、换个关卡又要重来一次。

本工具把那次手工复算固化下来：读 trace + IR 计划，对每条 `hand` 事件重跑
`strategy.resolve`，再把「解析结论」和「trace 里真实发生的点击」逐项对齐。
用的是**生产同一份** `gui/strategy.py`（`sys.path` 注入 gui 目录，与
`runner/plan_runner.py` 完全同一条路），所以它不是另写一套规则，而是
「把运行期那个决策再算一遍，并拿真机点击当外部答案」。

判据（对齐 = 通过）
------------------
* 解析出的目标序列（`card:N` / `np:<id>`）必须与 trace 里该回合的点击**逐个相等**；
* 兜底命中（`reason` 以 `fallback_` 开头，或 `confidence=="low"`）单独计数并打印；
* `issues` 里 `rule=="stop"` 的条目视为**该回合有未满足的槽**（真跑本该停下，
  若 trace 却继续点了卡，那是更大的问题）。

注意
----
* trace 的 `hand.cards[].emblem` 对应 `build_hand` 的 `emblem_id`（不是 `emblem`），
  直接喂 `resolve` 会 `KeyError: 'emblem_id'`——本工具在 `_to_cards` 里转换。
* trace 不存手牌像素坐标，`cx/cy` 按 `keymap.card_slots_layout`（x=180+N*320,
  y=660）补，够 `resolve` 用（它只拿坐标填输出，不参与判定）。
* `np_positions` 与生产同源：`keymap.np_slots.slots`（乐观点击保底要用）。

用法
----
    py -3.10 -X utf8 runner/shortfall_audit.py \
        --trace temp/_live_chain_5/trace.jsonl \
        --plan  temp/_probe_chain/plan.ir.json

    --require-fallback   本次必须至少命中一档兜底，否则退出码 1（探针自检用）
    --json OUT           把逐回合结论写成 JSON
    --quiet              只打汇总

退出码：0=全部对齐 / 1=有对不齐或未达 --require-fallback / 2=用法或数据问题。
"""
import argparse
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "gui"))

from strategy import build_hand, resolve, has_stop  # noqa: E402

KEYMAP = os.path.join(ROOT, "gui", "keymap.json")
#: 出卡界面卡面中心：x=180+N*320, y=660（keymap.card_slots_layout 的实测值）
CARD_X0 = 180
CARD_DX = 320
CARD_Y = 660


def _log(msg):
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def load_events(path):
    evs = []
    with io.open(path, encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                evs.append(json.loads(line))
            except ValueError as e:
                raise SystemExit("trace 第 %d 行不是 JSON：%s" % (ln, e))
    return evs


def _to_cards(hand_event):
    """trace 的 hand.cards → build_hand 吃的卡片字典（带 cx/cy 与 emblem_id）。"""
    out = []
    for c in hand_event.get("cards") or []:
        slot = int(c["slot"])
        emblem = c.get("emblem")
        out.append({
            "slot": slot,
            "cx": CARD_X0 + (slot - 1) * CARD_DX,
            "cy": CARD_Y,
            "color": c.get("color"),
            "emblem_id": emblem,
            # score=0 且无纹章 = 检测明确说"这张没有纹章"；有纹章则 True
            "has_emblem": (emblem is not None),
            "emblem_score": c.get("score") or 0.0,
        })
    return out


def _np_positions():
    try:
        with io.open(KEYMAP, encoding="utf-8") as f:
            km = json.load(f)
        slots = (km.get("np_slots") or {}).get("slots") or {}
        if isinstance(slots, dict) and slots:
            return {k: (int(v[0]), int(v[1])) for k, v in slots.items()}
    except Exception:
        pass
    return None


def _tag_of(slot):
    if slot.get("kind") == "np":
        return "np:%s" % slot.get("np_id")
    return "card:%s" % slot.get("slot")


def audit(trace_path, plan_path):
    """→ (rows, problems)。rows 每条 = 一个 pick 回合的对齐结论。"""
    evs = load_events(trace_path)
    with io.open(plan_path, encoding="utf-8") as f:
        plan = json.load(f)
    atoms = plan.get("atoms") or []
    picks = [a for a in atoms if a.get("op") == "pick"]
    hands = [e for e in evs if e.get("kind") == "hand"]

    problems = []
    if not picks:
        problems.append("计划里没有 pick 原子（%s）" % os.path.basename(plan_path))
        return [], problems
    if len(hands) != len(picks):
        problems.append("hand 事件 %d 条 ≠ pick 原子 %d 个（有回合没读到牌，或计划与"
                        "这次跑的不是同一份）" % (len(hands), len(picks)))

    # 点击按回合归组（保持时间顺序）；role=topr 是宝具位点击
    taps_by_turn = {}
    for e in evs:
        if e.get("kind") != "tap":
            continue
        tag = str(e.get("tag") or "")
        if not (tag.startswith("card:") or tag.startswith("np:")):
            continue
        taps_by_turn.setdefault(e.get("turn"), []).append(tag)

    np_pos = _np_positions()
    rows = []
    for i, h in enumerate(hands):
        turn = h.get("turn")
        if i >= len(picks):
            problems.append("第 %d 条 hand 没有对应的 pick 原子" % (i + 1))
            break
        atom = picks[i]
        want_turn = atom.get("turn")
        if want_turn is not None and turn is not None and int(want_turn) != int(turn):
            problems.append("手牌顺序与计划不一致：第 %d 个 pick 的 turn=%s，"
                            "但第 %d 条 hand 的 turn=%s"
                            % (i + 1, want_turn, i + 1, turn))
        hand = build_hand(_to_cards(h))
        np_ready = h.get("np") or []
        r = resolve(hand, atom.get("slots") or [], np_ready=np_ready,
                    np_positions=np_pos)
        got = [_tag_of(s) for s in r["slots"]]
        actual = taps_by_turn.get(turn, [])
        fallbacks = [s for s in r["slots"]
                     if str(s.get("reason") or "").startswith("fallback_")
                     or s.get("confidence") == "low"]
        row = {
            "turn": turn,
            "picks": atom.get("slots") or [],
            "resolved": [{"tag": _tag_of(s), "reason": s.get("reason"),
                          "confidence": s.get("confidence"),
                          "optimistic": bool(s.get("optimistic"))}
                         for s in r["slots"]],
            "actual": actual,
            "issues": r["issues"],
            "fallback_hits": [s.get("reason") for s in fallbacks],
            "aligned": got == actual,
        }
        if not row["aligned"]:
            problems.append("回合 %s：解析 %s ≠ 实际点击 %s"
                            % (turn, got, actual))
        # 缺牌停手本身是对的（一张都没点）；只有"该停却还在点"才是问题。
        if has_stop(r["issues"]) and actual:
            problems.append("回合 %s：resolve 报 rule=stop（该停手），"
                            "但 trace 里还是点了 %s"
                            % (turn, " ".join(actual)))
        rows.append(row)
    return rows, problems


def _print_rows(rows, quiet):
    for row in rows:
        mark = "✓" if row["aligned"] else "✗"
        _log("%s 回合 %-3s  解析=%s  实际=%s"
             % (mark, row["turn"],
                " ".join("%s(%s/%s)" % (x["tag"], x["reason"], x["confidence"])
                         for x in row["resolved"]) or "(空)",
                " ".join(row["actual"]) or "(无点击)"))
        if not quiet and row["fallback_hits"]:
            _log("      ↳ 兜底命中：%s" % ", ".join(row["fallback_hits"]))
        for iss in row["issues"]:
            _log("      ↳ issue: pick%d role=%s reason=%s rule=%s%s"
                 % (iss.get("pick_idx"), iss.get("role"), iss.get("reason"),
                    iss.get("rule"),
                    (" chain=%s" % iss["chain"]) if "chain" in iss else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(description="从 trace 反算兜底链走了哪一档")
    ap.add_argument("--trace", required=True)
    ap.add_argument("--plan", required=True, help="IR 计划（含 atoms）")
    ap.add_argument("--json", default=None, help="逐回合结论写出 JSON")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--require-fallback", action="store_true",
                    dest="require_fallback",
                    help="本次必须至少命中一档兜底，否则退出码 1")
    args = ap.parse_args(argv)

    for p in (args.trace, args.plan):
        if not os.path.exists(p):
            _log("文件不存在：%s" % p)
            return 2

    rows, problems = audit(args.trace, args.plan)
    _print_rows(rows, args.quiet)

    hits = sum(len(r["fallback_hits"]) for r in rows)
    _log("")
    _log("回合 %d 个，逐项对齐 %d/%d，兜底命中 %d 处"
         % (len(rows), sum(1 for r in rows if r["aligned"]), len(rows), hits))

    if args.json:
        with io.open(args.json, "w", encoding="utf-8") as f:
            f.write(json.dumps({"trace": args.trace, "plan": args.plan,
                                "rows": rows, "problems": problems},
                               ensure_ascii=False, indent=2))
        _log("结论已写出：%s" % args.json)

    if problems:
        _log("")
        for p in problems:
            _log("✗ %s" % p)
        return 1
    if args.require_fallback and hits == 0:
        _log("✗ 要求至少命中一档兜底，本次一处都没有（计划可能压根没配兜底链）")
        return 1
    _log("✅ 全部对齐")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
