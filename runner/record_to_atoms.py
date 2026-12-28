# -*- coding: utf-8 -*-
"""S3-3 第二半：`record → 技能序列`提取器（离线可跑）。

## 为什么要它

现状 8 个关卡里 **3 关引用同一份录像**，每加一关都要重录一遍。要治这个，得先把
"录像里到底放了哪些技能"变成**语义原子**（`use_servant_skill`），再提成模板。
提取器就是这一步：不动游戏、纯读 `record_store/*.json`。

## 判据（几何，不是猜）

- **技能键**：`keymap.skill_keys`（a..i 九个坐标）+ `skill_key_tol`；
  `skills_slots` 给出 `(从者, 技能)`。落在容差内 → `use_servant_skill`。
- **攻击键**：`keymap.attack`（圆心 r 内）→ 不算原子，标记"这一段含攻击"
  （`pick` 原子的 `attack` 由此决定）。
- **其它一切**（无法归属的目标选择、无法成对的换人、落在容差外的杂点）→
  **拒绝提取**并列出未映射的手势。这是有意的：**宁可说"这段还提不出来"，
  也不能悄悄丢动作**（丢了动作的模板跑起来会点歪，比不能生成更糟）。

## 上下文折叠（`fold=True`，2026-11-13 新增）

`import_record` 早就给每个手势打好了 `promo` 标记（`target_pick` /
`swap_pick` / `skill_key` / `enemy_target`），但提取器一直没消费它 —— 于是
7 个关卡的录像里那 32 下"点完技能还要选对象"的手势全成了未映射，模板提不出来。

`fold=True` 时按上下文把两类手势折进原子（**折不了的一律仍然拒**）：

1. **「请选择对象」→ 上一个技能的 `target`**：按 `keymap.select_target.slots`
   的 **x** 最近邻定 1/2/3（三簇中心实测 413/803/1163，槽位 340/690/1180；
   y 不参与 —— 槽位记的是 y=420，实测点击在 y=471..522，比 y 必然全错）。
   必须紧跟上一个技能 6s 内；上一个原子已经是技能；且它还没有 `target`。
2. **换人面板两击 → `order_change{from,to}`**：按 `keymap.order_change.slots`
   的 x 最近邻定槽位；两击必须分别落在首发 1-3 与候补 4-6 两半，否则拒。

换人判定**必须先于御主技能判定**：实测换人第一击 `(1437,418)` 离
`master_skills.open` 只有 85px，几何上会被误判成"又点了一次展开按钮"。

`promo == "enemy_target"`（给敌人选目标）的点击虽然也落在 y=498 这一行，
但它不是"给从者选对象"，**一律不折叠**（交给 `pick` 的目标选择逻辑）。

## 已知未映射（等标定）

御主技能：现有录像里是裸坐标（如 `(1492,400)`/`(1352,397)`），
`keymap.master_skills` 还没标定（维护结束后进战斗量）。标定完把
`master_skills` 填上，提取器会自动把它们映射成 `use_master_skill`。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "gui"))

import actions as ACT  # noqa: E402


IGNORE_NAME = "record_ignore.json"


#: 同一技能键在这么短的时间内又被点一次 = 抖动/连点（**不是**两次施放）。
#: 2026-11-08 真机证据：录像 S2 里 t=12294 的 dbltap 与 t=13001 的 tap 打在同一个
#: 技能键 (225,713) 上（相隔 707ms），提取器把它们翻成两个 "从者1技能2" 原子 →
#: IR 计划里同回合连放两次同一技能 → 第二次必然撞 CD（实测 reason=skill_unavailable，
#: 停在第 7 个原子）。技能 CD 至少 5 回合，同回合重复施放物理上不可能。
SKILL_DUP_MS = 2000


#: 「请选择对象」模态里三张己方立绘的**纵向**范围（1600x900 基准，含余量）。
#: 2026-11-13 从 `work/evidence-20261108/state_1858.png` 实测：三格立绘在
#: y=430..700 之间铺满，录像里的点击落在 y=471..522。这个带只用来**排除**
#: 明显不在模态里的点击（例如卡面 y≈660 的选卡点击、y≈720 的技能键），
#: 真正的 1/2/3 判定只看 x。
TARGET_BAND_Y = (450, 640)

#: 目标点击落到三个从者槽的 x 容差。实测三簇中心 413 / 803 / 1163，
#: 槽位 x 340 / 690 / 1180 —— 最大偏差 73px（左簇对槽 1：|413-340|=73），
#: 相邻簇间最小间距 360px，取 170px 既不会跨簇也不会误收非目标点击。
TARGET_SLOT_TOL_X = 170

#: 目标点击必须落在上一个技能动作之后这么久之内（否则不认作它的 target）。
#: 2026-11-13 实测全部 25 次目标点击都紧跟所属技能 1.2~2.4s；给到 6s 是
#: 留出慢速设备/卡顿的余量，同时排除"隔了一整个技能循环"的错配。
TARGET_WINDOW_MS = 6000

#: 换人面板的点击落到 6 个槽位的 x 容差。槽位 x = 171/421/671/921/1171/1421
#: 间隔 250px；实测点击 (678,419)/(920,423)/(689,421) 偏差 ≤19px。
SWAP_SLOT_TOL = 120

#: 换人面板「选换出 → 选换入」两击的最大间隔。换人面板要弹两次（先首发、
#: 再候补），中间还有过场；实测诺亚关 3.59s / 5.54s，取 12s 容错。
SWAP_PAIR_MS = 12000


def load_ignore(quest_dir):
    """读「已实测无响应」白名单：{src: {seg: [ {x,y,why,...} ]}}。

    规则（fail-closed）：每条必须有非空 `why`；没有 why 直接报错，
    否则白名单会退化成"随手忽略"。
    """
    p = os.path.join(quest_dir, IGNORE_NAME)
    if not os.path.exists(p):
        return {}
    import json as _json
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            d = _json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("白名单 %s 读不了/不是 JSON：%r" % (p, e))
    if not isinstance(d, dict):
        raise ValueError("白名单 %s 顶层必须是对象" % p)
    out = {}
    for src, segs in d.items():
        if src.startswith("_"):
            continue
        if not isinstance(segs, dict):
            raise ValueError("白名单 %s 里 %r 必须是 {段名: [...]}" % (p, src))
        for seg, items in segs.items():
            if not isinstance(items, list):
                raise ValueError("白名单 %s 里 %s/%s 必须是列表" % (p, src, seg))
            for it in items:
                if not isinstance(it, dict):
                    raise ValueError("白名单 %s 里 %s/%s 的条目必须是对象"
                                     % (p, src, seg))
                if not str(it.get("why") or "").strip():
                    raise ValueError("白名单 %s 里 %s/%s 有一条没有 why"
                                     "（不允许「猜着忽略」）" % (p, src, seg))
                if it.get("x") is None or it.get("y") is None:
                    raise ValueError("白名单 %s 里 %s/%s 的条目缺 x/y"
                                     % (p, src, seg))
            out.setdefault(src, {})[seg] = items
    return out


def _match_ignore(pos, items):
    """pos 是否命中白名单某条（按每条自己的 tol，默认 12px）。"""
    for it in items or []:
        tol = float(it.get("tol") or 12)
        dx = float(pos[0]) - float(it["x"])
        dy = float(pos[1]) - float(it["y"])
        if (dx * dx + dy * dy) ** 0.5 <= tol:
            return it
    return None


def _nearest(pos, points, tol):
    """在 points={(key:(x,y))} 里找 tol 内最近的一个；返回 (key, dist)。"""
    best, bd = None, None
    for key, xy in points.items():
        try:
            dx = float(pos[0]) - float(xy[0])
            dy = float(pos[1]) - float(xy[1])
        except (TypeError, IndexError, ValueError):
            continue
        d = (dx * dx + dy * dy) ** 0.5
        if bd is None or d < bd:
            best, bd = key, d
    if best is None or bd is None or bd > tol:
        return None, bd
    return best, bd


def _servant_skill_for(key, km):
    """技能键名 → (从者, 技能)。"""
    for si, row in enumerate((km or {}).get("skills_slots") or [], 1):
        for ki, k in enumerate(row, 1):
            if k == key:
                return si, ki
    return None


def _nearest_x(pos, slots, tol):
    """按 **x** 最近邻挑 `{key: (x, y)}` 里的槽位；返回 `(key, dx)`。

    只看 x，不看 y：立绘/卡面的横向分区才是稳定的，而 keymap 里
    `select_target.slots` 记的是 y=420，「请选择对象」实测点击在 y=471..522
    —— 拿 y 去比会把**每一次**目标点击都判成"不在槽位上"。
    """
    best, bd = None, None
    for k, xy in (slots or {}).items():
        if str(k).startswith("_"):
            continue
        try:
            d = abs(float(pos[0]) - float(xy[0]))
        except (TypeError, IndexError, ValueError):
            continue
        if bd is None or d < bd:
            best, bd = k, d
    if best is None or bd is None or bd > tol:
        return None, bd
    return best, bd


def _slot_index(key):
    """槽位名 → 序号（"1"→1）；不是数字返回 None。"""
    try:
        return int(str(key))
    except (TypeError, ValueError):
        return None


def gestures_to_atoms(gestures, km, tol=None, ignore=None, fold=False):
    """把一段的手势翻译成原子。

    返回 `(atoms, info)`：
      - atoms: 可用的原子列表（技能/御主技能/换人），**不含**攻击；
      - info: {"attack", "unmapped", "ignored", "merged", "folded"}

    `fold=True` 时额外消费手势上的 `promo` 标记（`import_record` 打的
    `target_pick` / `swap_pick`），做两种上下文折叠：

    1. **从者选择弹窗**：`target_pick` 折成**上一个技能原子的 `target`**
       （1/2/3 由 `keymap.select_target.slots` 的 **x** 最近邻决定）。
    2. **换人面板**：两击折成一个 `order_change{from,to}`（两击必须分别落在
       首发 1-3 与候补 4-6 两半，否则仍拒）。

    折不了的一律保持 unmapped（fail-closed）：前面没有可挂的原子、两击落在
    同一半、只点了一次……都不猜。
    """
    tol = float(tol if tol is not None else (km or {}).get("skill_key_tol") or 140)
    skill_keys = (km or {}).get("skill_keys") or {}
    attack = (km or {}).get("attack") or {}
    master = (km or {}).get("master_skills") or {}
    t_slots = ((km or {}).get("select_target") or {}).get("slots") or {}
    oc_slots = ((km or {}).get("order_change") or {}).get("slots") or {}
    atoms, unmapped, ignored, merged, folded = [], [], [], [], []
    atom_t = []                 # 与 atoms 等长：该原子来自哪个手势的 t_ms
    has_attack = False
    panel_open = False          # 上一个手势是不是"点开御主技能面板"
    last_skill_t = None         # 上一个"从者技能"手势的时间戳（合并连点用）
    pend_swap = None            # (slot_key, t_ms) 换人面板第一击

    for g in gestures or []:
        pos = (g.get("x"), g.get("y"))
        if pos[0] is None or pos[1] is None:
            unmapped.append({"x": pos[0], "y": pos[1], "why": "缺坐标"})
            continue
        tm = float(g["t_ms"]) if g.get("t_ms") is not None else None
        promo = g.get("promo")
        # 0) 已实测无响应 → 跳过（白名单条目必须带 why，见 load_ignore）
        hit = _match_ignore(pos, ignore)
        if hit is not None:
            ignored.append({"x": pos[0], "y": pos[1],
                            "why": hit.get("why"),
                            "verified_at": hit.get("verified_at")})
            continue
        # 0.5) ★换人面板：**必须先判**，因为面板里的点击可能落在别的键的
        #      容差圈里（实测 (1437,418) 离 master_skills.open 只有 85px，
        #      几何上会被误判成"又点了一次展开按钮"）。
        if fold and oc_slots:
            in_swap = (promo == "swap_pick"
                       or (pend_swap is not None and tm is not None
                           and pend_swap[1] is not None
                           and tm - pend_swap[1] <= SWAP_PAIR_MS))
            if in_swap:
                oc_key, oc_d = _nearest_x(pos, oc_slots, SWAP_SLOT_TOL)
                if oc_key is None:
                    unmapped.append({"x": pos[0], "y": pos[1],
                                     "why": "像是换人面板的点击，但离 6 个槽位"
                                            "都 >%dpx（最近 %.0f）"
                                            % (SWAP_SLOT_TOL, oc_d or -1)})
                    pend_swap = None
                    continue
                a = _slot_index(oc_key)
                b = _slot_index(pend_swap[0]) if pend_swap else None
                if pend_swap is None:
                    pend_swap = (oc_key, tm)
                    continue
                if a and b and ((a <= 3) != (b <= 3)):
                    atoms.append({"op": "order_change", "from": b, "to": a})
                    atom_t.append(tm)
                    folded.append({"x": pos[0], "y": pos[1],
                                   "kind": "order_change",
                                   "from": b, "to": a,
                                   "why": "换人面板两击（槽 %s → 槽 %s）"
                                          % (b, a)})
                else:
                    unmapped.append({"x": pos[0], "y": pos[1],
                                     "why": "换人面板两击都落在同一半"
                                            "（%s / %s）——分不清换出换入"
                                            % (b, a)})
                pend_swap = None
                continue
        # 0.6) ★从者选择弹窗 → 上一个技能原子的 target
        if fold and t_slots:
            ty = float(pos[1])
            tx = float(pos[0])
            in_band = TARGET_BAND_Y[0] <= ty <= TARGET_BAND_Y[1]
            cand = (promo == "target_pick") or (
                # import_record 的 POPUP_PICK_ZONE 右边界是 x=900，第三格
                # （实测 x=1155..1171）的点击从来没被打上 target_pick。
                promo is None and tx > 900 and in_band)
            # 「给敌人选目标」也落在 y=498 这一行（keymap.target 那三个点），
            # 和立绘带重叠 —— 必须靠 promo 排除，不能靠几何猜。
            if promo == "enemy_target":
                cand = False
            if cand:
                t_key, t_d = _nearest_x(pos, t_slots, TARGET_SLOT_TOL_X)
                prev_t = atom_t[-1] if atom_t else None
                near = (prev_t is not None and tm is not None
                        and tm - prev_t <= TARGET_WINDOW_MS)
                if not in_band:
                    unmapped.append({"x": pos[0], "y": pos[1],
                                     "why": "疑似目标点击但不在立绘带 y=%d..%d"
                                            % TARGET_BAND_Y})
                elif not atoms or atoms[-1].get("op") not in (
                        "use_servant_skill", "use_master_skill"):
                    unmapped.append({"x": pos[0], "y": pos[1],
                                     "why": "目标点击前面没有可挂 target 的技能原子"
                                            "（上一原子是 %s）"
                                            % (atoms[-1].get("op") if atoms else "无")})
                elif t_key is None:
                    unmapped.append({"x": pos[0], "y": pos[1],
                                     "why": "目标点击离三个从者槽都 >%dpx"
                                            "（最近 %.0f）"
                                            % (TARGET_SLOT_TOL_X, t_d or -1)})
                elif not near:
                    unmapped.append({"x": pos[0], "y": pos[1],
                                     "why": "目标点击前面 %dms 内没有技能动作"
                                            % TARGET_WINDOW_MS})
                elif "target" in atoms[-1]:
                    unmapped.append({"x": pos[0], "y": pos[1],
                                     "why": "上一个原子已经有 target=%s，不覆盖"
                                            % atoms[-1]["target"]})
                else:
                    atoms[-1]["target"] = _slot_index(t_key)
                    folded.append({"x": pos[0], "y": pos[1], "kind": "target",
                                   "target": _slot_index(t_key),
                                   "onto": atoms[-1].get("op"),
                                   "why": "「请选择对象」点从者槽 %s"
                                          % _slot_index(t_key)})
                continue
        # 1) 攻击键（圆盘）：不算原子，只标记
        if attack:
            dx = float(pos[0]) - float(attack.get("x", -9999))
            dy = float(pos[1]) - float(attack.get("y", -9999))
            if (dx * dx + dy * dy) ** 0.5 <= tol:
                has_attack = True
                continue
        # 2) 从者技能键
        key, _d = _nearest(pos, skill_keys, tol)
        if key is not None:
            ss = _servant_skill_for(key, km)
            if ss is None:
                unmapped.append({"x": pos[0], "y": pos[1],
                                 "why": "技能键 %s 不在 skills_slots 里" % key})
            else:
                if (atoms and atoms[-1].get("op") == "use_servant_skill"
                        and atoms[-1].get("servant") == ss[0]
                        and atoms[-1].get("skill") == ss[1]
                        and tm is not None and last_skill_t is not None
                        and tm - last_skill_t <= SKILL_DUP_MS):
                    # 同一技能的连点/抖动 → 只算一次施放（见 SKILL_DUP_MS 注释）
                    merged.append({"x": pos[0], "y": pos[1],
                                   "servant": ss[0], "skill": ss[1],
                                   "why": "同技能连点 %.0fms 内重复，合并为一次施放"
                                          % (tm - last_skill_t)})
                    continue
                atoms.append({"op": "use_servant_skill",
                              "servant": ss[0], "skill": ss[1]})
                atom_t.append(tm)
                last_skill_t = tm
            continue
        # 3) 御主技能：展开按钮（open）本身不是原子，它是 use_master_skill 的
        #    前置动作（执行器会自己点 open）。所以这里只记"面板已开"，等下一
        #    个手势确认点到哪个技能；开了却没点技能 → 未映射（拒绝提取）。
        #
        #    ★2026-12-13 修「面板已开时按**谁更近**判」：`master_skills.open` 与
        #    `master_skills["3"]` 的标定坐标只差 138.4px（(1508,372) vs
        #    (1370,382)），而 `skill_key_tol` 默认 **140** —— 两个容差圈**互相
        #    重叠**。旧实现"先判 open 再判技能"，于是面板已开时点准技能 3
        #    （(1370,382)，离 open 138.4 ≤ 140）会被判成"又点了一次展开按钮"：
        #        atoms=[] + unmapped=["连续两次点展开按钮",
        #                             "点了展开按钮但后面没有点技能"]
        #    真机录像没暴露，只是因为那次点偏了 26px（(1352,397)，离 open
        #    158.9 > 140），恰好躲进技能键的容差圈。
        #    ★单纯把"技能键优先"提前**不行**：那样在 open 上连点两下会被翻成
        #    `use_master_skill{skill:3}` —— 凭空造一个没录进去的原子，比拒提更糟。
        #    两个圈子重叠时唯一稳的判据是**谁更近**：点技能 3 时技能键距离恒为 0、
        #    open 恒为 138.4；点展开按钮时正好反过来。所以这里一次取全部候选
        #    （含 open），最近的那个说了算。
        if master:
            allk = {k: v for k, v in master.items()
                    if k == "open" or not str(k).startswith("_")}
            nkey, _dn = _nearest(pos, allk, tol)
            if panel_open:
                # 面板已开：只有"技能"是原子；命中 open = 把面板又点关了，
                # 录制里没有对应原子（也没有任何计划会这么写）→ 拒提。
                if nkey is not None and nkey != "open":
                    try:
                        idx0 = int(str(nkey).lstrip("ms"))
                    except ValueError:
                        idx0 = None
                    if idx0:
                        atoms.append({"op": "use_master_skill", "skill": idx0})
                        atom_t.append(tm)
                        panel_open = False
                        continue
                elif nkey == "open":
                    unmapped.append({"x": pos[0], "y": pos[1],
                                     "why": "面板已开却又点了展开按钮"
                                            "（= 把面板关掉，没有对应原子）"})
                    panel_open = False
                    continue
            if nkey == "open":
                panel_open = True
                continue
            if nkey is not None:
                try:
                    idx = int(str(nkey).lstrip("ms"))
                except ValueError:
                    idx = None
                if idx:
                    atoms.append({"op": "use_master_skill", "skill": idx})
                    atom_t.append(tm)
                    panel_open = False
                    continue
            mkey, _d2 = _nearest(pos, {k: v for k, v in master.items()
                                       if k != "open"}, tol)
            if mkey is not None:
                try:
                    idx = int(str(mkey).lstrip("ms"))
                except ValueError:
                    idx = None
                if idx:
                    atoms.append({"op": "use_master_skill", "skill": idx})
                    atom_t.append(tm)
                    panel_open = False
                    continue
        unmapped.append({"x": pos[0], "y": pos[1],
                         "why": "不在技能键/攻击键/御主技能范围内"})
    if pend_swap is not None:
        unmapped.append({"x": None, "y": None,
                         "why": "换人面板只点了一次（槽 %s），后面没有再点"
                                % pend_swap[0]})
    if panel_open:
        unmapped.append({"x": None, "y": None,
                         "why": "点了展开按钮但后面没有点技能（面板被晾着）"})
    return atoms, {"attack": has_attack, "unmapped": unmapped,
                   "ignored": ignored, "merged": merged, "folded": folded}


def extract_segment(quest_dir, plan, src, seg_name, km, ignore=None,
                   fold=False):
    """读一段并翻译。返回 (atoms, info, segment) 或抛 FileNotFoundError。

    `ignore`：白名单（默认从 `quests/<关>/record_ignore.json` 读）。
    `fold`：消费手势上的 `promo`，把「请选择对象」点击折成上一个技能的
            `target`、把换人面板两击折成 `order_change`（见 gestures_to_atoms）。
    """
    sys.path.insert(0, os.path.join(ROOT, "gui"))
    from strategy import load_record_segment
    seg = load_record_segment(quest_dir, plan, src, seg_name)
    if seg is None:
        raise FileNotFoundError("段不存在：%s/%s" % (src, seg_name))
    if ignore is None:
        ignore = (load_ignore(quest_dir).get(src) or {}).get(seg_name) or []
    atoms, info = gestures_to_atoms(seg.get("gestures") or [], km,
                                    ignore=ignore, fold=fold)
    info["name"] = seg.get("name")
    info["has_attack_recorded"] = bool(seg.get("has_attack"))
    return atoms, info, seg


def main(argv=None):
    import argparse
    import json as _json
    import geom
    ap = argparse.ArgumentParser(
        description="把录像段翻译成 IR 原子（技能序列）；不含攻击/其它动作时拒绝")
    ap.add_argument("--quest", default=os.path.join(ROOT, "quests", "通用三面"))
    ap.add_argument("--src", default="娄希C夏借乌蝇哥三宝具.record")
    ap.add_argument("--seg", default="S1")
    ap.add_argument("--tol", type=float, default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--fold", action="store_true",
                    help="消费手势 promo：目标点击折成上一个技能的 target、"
                         "换人面板两击折成 order_change")
    args = ap.parse_args(argv)
    qd = args.quest if os.path.isabs(args.quest) else os.path.join(ROOT, args.quest)
    km = geom.load_keymap()
    import json as _j
    with open(os.path.join(qd, "plan.json"), encoding="utf-8-sig") as f:
        plan = _j.load(f)
    atoms, info, _seg = extract_segment(qd, plan, args.src, args.seg, km,
                                       fold=args.fold)
    if args.json:
        print(_json.dumps({"atoms": atoms, "info": info},
                          ensure_ascii=False, indent=1))
        return 0
    print("段 %s：%d 个可用原子，含攻击=%s"
          % (info.get("name"), len(atoms), info.get("attack")))
    for ig in info.get("ignored") or []:
        print("   （已忽略 (%s,%s)：%s）" % (ig["x"], ig["y"], ig["why"]))
    for mg in info.get("merged") or []:
        print("   （已合并 (%s,%s) 从者%s技能%s：%s）"
              % (mg["x"], mg["y"], mg["servant"], mg["skill"], mg["why"]))
    for a in atoms:
        print("   %s %s" % (a["op"], {k: v for k, v in a.items() if k != "op"}))
    if info["unmapped"]:
        print("⚠ %d 个手势无法映射（提取器拒绝把它们悄悄丢掉）："
              % len(info["unmapped"]))
        for u in info["unmapped"]:
            print("   (%s,%s) %s" % (u["x"], u["y"], u["why"]))
        print("⇒ 该段暂时不能提成模板；御主技能标定后会自动映射。")
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
