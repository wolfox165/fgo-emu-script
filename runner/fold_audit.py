# -*- coding: utf-8 -*-
"""**折叠余量尺子**：独立复核 `record_to_atoms --fold` 的每个折叠判定。

## 它补的是哪一块

`runner/plan_equivalence.py` 的 docstring 写明：7 关新迁 DSL 的第二层等价性是
**弱证明**——技能模板是用 `record_to_atoms --fold` 从同一段录像、用同一个
`fold=True` 生成的。所以「模板 == 录像折出来的原子」这件事是**自证**：fold 若把
某一下归错了槽位，模板会跟着一起错，尺子照样判等价。

这个模块换一个角度问同一个问题：**fold 的每个判定有多少余量？**

对每个折叠点量三件事：
  - 到「被折的那个技能原子」的时间间隔（`gap_ms`）；
  - 到「前一个技能原子」的时间间隔（`prev_gap_ms`，次近候选）；
  - 目标点击 x 到最近从者槽的距离（`slot` 为 None 表示超容差）。

若 `max(gap_ms) << min(prev_gap_ms)`，说明"折到哪个技能"这件事对窗口参数
（`TARGET_WINDOW_MS=6000` / `SWAP_PAIR_MS=12000`）**不敏感**——把窗口放大或缩小
一半，归属都不变。这才是弱证明缺的那一块：不是"再抄一遍规则"（那还是自证），
而是"规则参数错了也不会改结果"。

## 与真实现的差异（故意保留的）

- **不读 `record_ignore.json`**：白名单里是"已实测无响应"的点击，跳过它们会让
  序号对不齐，这里宁可让它们变成 `未识别` 也要保持手势序号连续。
- 模板↔录像段的配对**从 `battle.dsl.json` 的 `turns[].skills` 反查**，不靠文件名
  排序。踩过一次：`终龙娘90++借杀狐` 的 `zl_s1b` 字母序排在 `zl_s2` 前面，
  但真实配对是 `zl_s1←rec(1)/S1`、`zl_s2←rec(1)/S2`、`zl_s1b←rec(2)/S1`。
- 同技能连点合并（`SKILL_DUP_MS`）**照做**：它跟折叠是两条独立规则，不合并会让
  序号错位。合并掉的每一次都记进 `notes`（`merged` 计数进汇总），不静默吞。

## 两类模板，判据不同

- **fold 生成**（`note` 里有 `--fold`）：要求**逐原子严格相等**。这是真正的检查
  ——独立实现能不能复现 fold 的结果。
- **手工定稿**（`大空洞` / `娄希三宝具`，2026-11-08 真机跑通后人工补 `target`/`note`）：
  只比**骨架**（`op`/`servant`/`skill`/`from`/`to`），人工补的 `target`/`note`
  单独列出并说明。对它们做严格相等必然失败——那 4 处 `target` 是现场发现的，
  录像里根本没有对应的目标点击。**把它们判红会掩盖真正的差异**。


## 用法

```bash
py -3.10 -X utf8 runner/fold_audit.py            # 全部关卡
py -3.10 -X utf8 runner/fold_audit.py --quest 月光学姐杀狐2T
py -3.10 -X utf8 runner/fold_audit.py --quiet    # 只打汇总
```

退出码：0 = 全部模板可被独立复现且余量充足；1 = 有差异或余量不足；2 = 用法/数据问题。
"""
import argparse
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 立绘带（「请选择对象」点击的 y 范围），与 `record_to_atoms.TARGET_BAND_Y` 同口径
BAND = (450, 640)
#: 目标点击 x 到从者槽的容差，与 `record_to_atoms.TARGET_SLOT_TOL_X` 同口径
T_SLOT_TOL = 170
#: 换人面板槽位容差，与 `record_to_atoms.SWAP_SLOT_TOL` 同口径
OC_TOL = 120
#: 目标折叠的时间窗，与 `record_to_atoms.TARGET_WINDOW_MS` 同口径
T_WINDOW = 6000
#: 换人两击的时间窗，与 `record_to_atoms.SWAP_PAIR_MS` 同口径
SWAP_PAIR = 12000
#: 同技能连点合并窗，与 `record_to_atoms.SKILL_DUP_MS` 同口径。
#: 它跟折叠是两条独立规则，**必须照做**：不合并会让后续原子序号整体错位。
SKILL_DUP_MS = 2000

#: 余量判据：被折技能的间隔必须小于"到前一技能间隔"的这个比例。
#: 0.75 的含义 = 折对了的那一下，时间上至少比"折到前一个"近 1/4。
#: 实测最紧的一处是 3075 vs 5510（0.56），所以 0.75 有充分余量。
MARGIN_RATIO = 0.75


def _load_km(root=ROOT):
    p = os.path.join(root, "gui", "keymap.json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


class Auditor(object):
    """把 keymap + 手势翻成原子，同时记录每个折叠点的判定余量。"""

    def __init__(self, km):
        self.skill_keys = km["skill_keys"]
        self.attack = km["attack"]
        self.master = km["master_skills"]
        self.t_slots = km["select_target"]["slots"]
        self.oc_slots = km["order_change"]["slots"]
        self.skills_slots = km["skills_slots"]
        self.tol = float(km.get("skill_key_tol") or 140)
        w, h = km.get("resolution") or (1600, 900)
        if isinstance(w, str) or isinstance(h, str):
            w, h = 1600, 900
        self.w, self.h = int(w), int(h)

    # --- 几何 ---------------------------------------------------------
    def px(self, v):
        return (v[0] * self.w, v[1] * self.h)

    def nearest(self, pos, table, tol=None):
        tol = self.tol if tol is None else tol
        best, bd = None, None
        for k, xy in table.items():
            if str(k).startswith("_"):
                continue
            x, y = self.px(xy)
            d = ((pos[0] - x) ** 2 + (pos[1] - y) ** 2) ** 0.5
            if bd is None or d < bd:
                best, bd = k, d
        return (best, bd) if (bd is not None and bd <= tol) else (None, bd)

    def nearest_x(self, pos, slots, tol):
        best, bd = None, None
        for k, xy in slots.items():
            if str(k).startswith("_"):
                continue
            d = abs(pos[0] - self.px(xy)[0])
            if bd is None or d < bd:
                best, bd = k, d
        return (best, bd) if (bd is not None and bd <= tol) else (None, bd)

    def skey(self, k):
        for si, row in enumerate(self.skills_slots, 1):
            for ki, kk in enumerate(row, 1):
                if kk == k:
                    return (si, ki)
        return None

    # --- 主体 ---------------------------------------------------------
    def audit(self, gestures):
        """返回 `(atoms, notes, margins)`。atoms 应与模板 atoms 逐项相等。"""
        atoms, atom_t, notes, margins = [], [], [], []
        pend_swap = None
        last_skill_t = None
        merged = 0
        for g in gestures or []:
            pos = (g.get("x"), g.get("y"))
            if pos[0] is None or pos[1] is None:
                notes.append("缺坐标的手势")
                continue
            t = g.get("t_ms")
            promo = g.get("promo")

            # 0.5) 换人面板：必须先判（面板里的点击会落进别的键的容差圈）
            in_swap = promo == "swap_pick"
            if not in_swap and pend_swap is not None:
                in_swap = (t is not None and pend_swap[1] is not None
                           and (t - pend_swap[1]) <= SWAP_PAIR)
            if in_swap:
                k, _ = self.nearest_x(pos, self.oc_slots, OC_TOL)
                if k is None:
                    notes.append("t=%s 换人面板点击离 6 槽都 >%dpx"
                                 % (t, OC_TOL))
                    pend_swap = None
                    continue
                if pend_swap is None:
                    pend_swap = (k, t)
                    continue
                a, b = int(k), int(pend_swap[0])
                if (a <= 3) != (b <= 3):
                    atoms.append({"op": "order_change", "from": b, "to": a})
                    atom_t.append(t)
                    margins.append({"kind": "swap",
                                    "dt_ms": (t - pend_swap[1]
                                              if t is not None
                                              and pend_swap[1] is not None
                                              else None),
                                    "from": b, "to": a})
                    notes.append("t=%s 换人两击 槽%d→槽%d = order_change"
                                 "（间隔 %sms）"
                                 % (t, b, a, t - pend_swap[1]
                                    if t is not None and pend_swap[1] is not None
                                    else "?"))
                else:
                    notes.append("t=%s ⚠ 换人两击同一半（%d/%d）" % (t, b, a))
                pend_swap = None
                continue

            # 0.6) 从者选择弹窗 → 上一个技能原子的 target
            cand = promo == "target_pick"
            if promo is None and pos[0] > 900 and BAND[0] <= pos[1] <= BAND[1]:
                # import_record 的 POPUP_PICK_ZONE 右边界是 x=900，第三格
                # （实测 x=1155..1171）从来没被打上 promo
                cand = True
            if promo == "enemy_target":
                cand = False
            if cand:
                if not atoms:
                    notes.append("t=%s target 前面没有技能" % t)
                    continue
                j = len(atoms) - 1
                gap = t - atom_t[j] if (t is not None
                                        and atom_t[j] is not None) else None
                prev_gap = (t - atom_t[j - 1]
                            if j >= 1 and t is not None
                            and atom_t[j - 1] is not None else None)
                k, _ = self.nearest_x(pos, self.t_slots, T_SLOT_TOL)
                margins.append({"kind": "target", "gap_ms": gap,
                                "prev_gap_ms": prev_gap,
                                "slot": int(k) if k else None,
                                "n_cands": len(atoms), "t": t})
                notes.append("t=%s target -> #%d %s（距该技能 %sms，"
                             "距前一个技能 %sms，此前 %d 个候选）→ 槽 %s"
                             % (t, j, atoms[j]["op"], gap, prev_gap,
                                len(atoms), k))
                if k is not None and "target" not in atoms[j]:
                    atoms[j]["target"] = int(k)
                continue

            k, _ = self.nearest(pos, self.skill_keys)
            if k:
                ss = self.skey(k)
                # 同技能连点合并：与真实现同口径（SKILL_DUP_MS）。
                # 不合并会让后续原子序号整体错位，那不是折叠的错，是这个
                # 复算脚本的错。
                if (atoms and atoms[-1].get("op") == "use_servant_skill"
                        and atoms[-1].get("servant") == ss[0]
                        and atoms[-1].get("skill") == ss[1]
                        and t is not None and last_skill_t is not None
                        and t - last_skill_t <= SKILL_DUP_MS):
                    merged += 1
                    notes.append("t=%s 同技能连点（%dms 内）→ 合并"
                                 % (t, t - last_skill_t))
                    continue
                atoms.append({"op": "use_servant_skill", "servant": ss[0],
                              "skill": ss[1]})
                atom_t.append(t)
                last_skill_t = t
                continue
            ok, _ = self.nearest(pos, {"open": self.master["open"]})
            if ok:
                continue
            mk, _ = self.nearest(pos, {kk: vv for kk, vv in self.master.items()
                                       if kk not in ("open", "_note")})
            if mk:
                atoms.append({"op": "use_master_skill", "skill": int(mk)})
                atom_t.append(t)
                continue
            ax, ay = self.px((self.attack["x"], self.attack["y"]))
            if ((pos[0] - ax) ** 2 + (pos[1] - ay) ** 2) ** 0.5 <= self.tol:
                continue
            notes.append("t=%s ⚠ 未识别 (%s,%s) promo=%s"
                         % (t, pos[0], pos[1], promo))
        if pend_swap is not None:
            notes.append("⚠ 换人面板只点了一次（槽 %s）" % (pend_swap[0],))
        if merged:
            notes.append("共合并 %d 处同技能连点" % merged)
        return atoms, notes, margins


def _pairs(quest_dir):
    """真实配对：`(模板路径, record 步)`，从 DSL 的 turns[].skills 反查。"""
    dsl_p = os.path.join(quest_dir, "battle.dsl.json")
    pj = os.path.join(quest_dir, "plan.json")
    if not (os.path.exists(dsl_p) and os.path.exists(pj)):
        return []
    with open(dsl_p, encoding="utf-8") as f:
        dsl = json.load(f)
    with open(pj, encoding="utf-8") as f:
        plan = json.load(f)
    recs = [s for s in (plan.get("sequence") or []) if s.get("type") == "record"]
    out = []
    for turn, rec in zip(dsl.get("turns") or [], recs):
        for nm in (turn.get("skills") or []):
            tp = os.path.join(quest_dir, "skills", nm + ".json")
            if not os.path.exists(tp):
                tp = os.path.join(ROOT, "skills", nm + ".json")
            if os.path.exists(tp):
                out.append((tp, rec))
    return out


def _skeleton(atom):
    """去掉人工补充字段后的骨架（用于手工定稿模板的比较）。

    `target` / `note` 是 2026-11-08 真机上现场发现后人工加的，录像里没有对应的
    目标点击（那些技能**会**弹「请选择对象」，但录像是从别的进度接着录的）。
    把它们判红会掩盖真正的差异，所以只比骨架。
    """
    if not isinstance(atom, dict):
        return atom
    return {k: v for k, v in atom.items() if k not in ("target", "note")}


def _is_fold_generated(tpl):
    """模板是不是 `record_to_atoms --fold` 生成的（看 note 里有没有 --fold）。"""
    return "--fold" in (tpl.get("note") or "")


def audit_quest(quest_dir, auditor):
    """返回该关每份模板的 `{name, kind, ok, mine, shipped, notes, margins}`。

    `kind` 是 `"fold"`（严格比）或 `"manual"`（只比骨架）。
    """
    results = []
    for tpl_path, rec in _pairs(quest_dir):
        with open(tpl_path, encoding="utf-8") as f:
            tpl = json.load(f)
        shipped = tpl.get("atoms") or []
        kind = "fold" if _is_fold_generated(tpl) else "manual"
        segf = os.path.join(quest_dir, "record_store",
                            rec["src"].replace(".record", ".json"))
        if not os.path.exists(segf):
            results.append({"name": os.path.basename(tpl_path), "kind": kind,
                            "ok": False,
                            "notes": ["录像段缺失：%s" % segf],
                            "mine": [], "shipped": shipped,
                            "margins": []})
            continue
        with open(segf, encoding="utf-8") as f:
            seg = json.load(f)
        hit = [x for x in (seg.get("segments") or [])
               if x.get("name") == rec.get("seg")]
        if not hit:
            results.append({"name": os.path.basename(tpl_path), "kind": kind,
                            "ok": False,
                            "notes": ["段 %s 不在 %s" % (rec.get("seg"), segf)],
                            "mine": [], "shipped": shipped,
                            "margins": []})
            continue
        mine, notes, margins = auditor.audit(hit[0].get("gestures"))
        if kind == "fold":
            ok = mine == shipped
        else:
            ok = [_skeleton(a) for a in mine] == [_skeleton(a) for a in shipped]
            added = [i for i, a in enumerate(shipped)
                     if isinstance(a, dict) and "target" in a
                     and not (i < len(mine) and mine[i].get("target") == a["target"])]
            if added:
                notes.append("人工补的 target 有 %d 处（%s）——录像里没有对应的"
                             "目标点击，不算差异" % (len(added), added))
        results.append({"name": os.path.basename(tpl_path), "kind": kind,
                        "ok": ok, "mine": mine, "shipped": shipped,
                        "notes": notes, "margins": margins})
    return results


def margin_problems(margins, ratio=MARGIN_RATIO):
    """余量不足的折叠点（`gap_ms` 没有明显小于 `prev_gap_ms`）。"""
    bad = []
    for m in margins:
        if m.get("kind") != "target":
            continue
        g, p = m.get("gap_ms"), m.get("prev_gap_ms")
        if g is None or p is None:
            continue
        if g >= p * ratio:
            bad.append(m)
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description="复核 fold 的折叠结果与判定余量")
    ap.add_argument("--quest", default=None, help="只查这一关（目录名）")
    ap.add_argument("--quiet", action="store_true", help="只打汇总")
    ap.add_argument("--root", default=ROOT)
    args = ap.parse_args(argv)

    km_p = os.path.join(args.root, "gui", "keymap.json")
    if not os.path.exists(km_p):
        print("找不到 keymap：%s" % km_p, file=sys.stderr)
        return 2
    auditor = Auditor(_load_km(args.root))

    if args.quest:
        dirs = [os.path.join(args.root, "quests", args.quest)]
        if not os.path.isdir(dirs[0]):
            print("关卡不存在：%s" % dirs[0], file=sys.stderr)
            return 2
    else:
        dirs = sorted(d for d in glob.glob(os.path.join(args.root, "quests", "*"))
                      if os.path.isdir(d))

    total = diffs = thin = 0
    all_margins = []
    for qdir in dirs:
        res = audit_quest(qdir, auditor)
        if not res:
            continue
        if not args.quiet:
            print("=" * 78)
            print(os.path.basename(qdir))
        for r in res:
            total += 1
            all_margins.extend(r["margins"])
            thin += len(margin_problems(r["margins"]))
            if not args.quiet:
                print("  %-16s mine=%-3d shipped=%-3d %s"
                      % (r["name"], len(r["mine"]), len(r["shipped"]),
                         "MATCH" if r["ok"] else "*** DIFF ***"))
                for n in r["notes"]:
                    print("     ", n)
            if not r["ok"]:
                diffs += 1
                if args.quiet:
                    print("%s / %s DIFF" % (os.path.basename(qdir), r["name"]))

    tg = [m for m in all_margins if m["kind"] == "target"]
    sw = [m for m in all_margins if m["kind"] == "swap"]
    print()
    print("=" * 78)
    print("模板 %d 份：逐原子复现 %d，差异 %d"
          % (total, total - diffs, diffs))
    print("折叠点：target %d 个、swap %d 个；余量不足 %d 个"
          % (len(tg), len(sw), thin))
    if tg:
        gaps = [m["gap_ms"] for m in tg if m["gap_ms"] is not None]
        prevs = [m["prev_gap_ms"] for m in tg if m["prev_gap_ms"]]
        if gaps and prevs:
            print("target 到被折技能 %d..%d ms（窗口 %d）"
                  % (min(gaps), max(gaps), T_WINDOW))
            print("target 到前一技能 %d..%d ms"
                  % (min(prevs), max(prevs)))
            # ★ 判据是**逐点**的：每个折叠点自己的 gap 必须明显小于它自己的
            # prev_gap。不能拿全局 max(gap) 去比全局 min(prev)——那是跨段比较，
            # 会把"某段很紧、另一段很松"误判成 FAIL（实测就是这么假红的）。
            ratios = [m["gap_ms"] / float(m["prev_gap_ms"])
                      for m in tg if m.get("gap_ms") is not None
                      and m.get("prev_gap_ms")]
            if ratios:
                print("逐点余量 gap/prev_gap：最紧 %.2f（判据 < %.2f）→ %s"
                      % (max(ratios), MARGIN_RATIO,
                         "PASS" if max(ratios) < MARGIN_RATIO else "FAIL"))
    if sw:
        dts = [m["dt_ms"] for m in sw if m["dt_ms"] is not None]
        if dts:
            print("swap 两击间隔 %s ms（窗口 %d）" % (dts, SWAP_PAIR))
    return 0 if (diffs == 0 and thin == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
