# -*- coding: utf-8 -*-
"""strategy：出战计划模型 + 出卡解析（P3）。

计划 schema（quests/<quest>/plan.json）：
  {
    "plan_version": 1,
    "quest": "U奥尔加玛丽",
    "record_store": "record_store",
    "sequence": [
      {"type": "record", "src": "xxx.record", "seg": "S1", "name": "T1_技能"},
      {"type": "cards", "turn": 1, "needs_attack": true,
       "picks": [{"role": "badge", "token": "A", "color": "red",
                  "missing": "any_red"},
                 {"role": "np", "missing": "any"},
                 {"role": "badge", "token": "B", "color": "red",
                  "missing": "any_red"}]}
    ],
    "loop": {"count": 3, "interval_s": 12}
  }

pick.role ∈ {np, badge, no_badge, color, any}
pick.missing ∈ {stop, skip, any, any_red, any_blue, any_green, any_np}

resolve(hand, picks, np_ready=None)：纯函数。hand 项来自 card_find.find_cards(img, quest=reg)
+ build_hand；np_ready = phase_detect.np_slots_at 输出 [{id,x,y,gold}]（宝具位，不属于
5 张手牌）。返回 {"slots": [...], "issues": [...]}。
role=np：点宝具位，pick["np"] 可选 np1/np2/np3 指定从者（**为偏好而非硬性**：
指定位未就绪但存在其它就绪位时回退到第一个就绪位，reason 标注回退；
全部未就绪才走 missing 规则）。missing=any_np 同义（任意就绪宝具位，
2026-09-05 修正旧实现点击手牌槽坐标的缺陷）。
**同一宝具位在一轮出卡里只能用一次**（2026-12-16 修）：FGO 里对已选中的宝具卡
再点一次是**反选**。旧实现每个 role=np 槽都各自取「首个就绪位」，两行「自动」
在 np1/np2 都就绪时都解析成 np1 → 同一坐标连点两下 → 取消宝具、只选中一张
普通卡 → 3 张不满卡死在选卡界面。现在自动档取「首个未被前面槽选中的就绪位」；
指定位已就绪但已被占用（或未就绪）时回退到首个未占用的就绪位；任何兜底档
（含 any_np）与乐观点击也绝不重复使用已选过的宝具位。
lookahead：missing 回退不得抢占后续 badge 的"唯一命中"卡
（2026-09-01 实机踩坑：np 缺卡时 any_red 抢走 B 卡 → 后续 STOP）。
"""
import json
import os

PLAN_VERSION = 1
VALID_ROLES = ("np", "badge", "no_badge", "color", "any")
# 2026-09-13（用户需求 6）：role="emblem" 已**删除**（与 badge 等价、badge 为其超集）。
# 旧数据改用 badge + token（本仓 quests/ 与 fixtures 已全量迁移）；
# 校验对残留 emblem 报"角色非法"并给出定向提示。
VALID_MISSING = ("stop", "skip", "any", "any_red", "any_blue", "any_green",
                 "any_np")
COLORS = ("red", "green", "blue")


def build_hand(cards, np_cards=None, quest_root=None):
    """cards(find_cards 输出) + np_cards(可选，旧 np_cards() 列位检测) → hand 列表。
    每项: {slot, cx, cy, color, np(bool), emblem_id, emblem_name3,
          has_emblem, emblem_gate, usable}
    注：np 旗标仅为记录（生产路径 plan_runner 不传 np_cards → 恒 False）；
    宝具位决策请用 resolve(…, np_ready=np_slots_at(...))，勿用 hand[].np。"""
    np_cards = np_cards or []
    hand = []
    for c in cards:
        slot = c["slot"]
        np_flag = False
        best_d = 1e9
        for nx, _ny in np_cards:
            d = abs(nx - c["cx"])
            if d < best_d:
                best_d = d
                np_flag = d <= 160
        hand.append({
            "slot": slot,
            "cx": c.get("cx", 0), "cy": c.get("cy", 0),
            "color": c["color"],
            "np": np_flag,
            "emblem_id": c.get("emblem_id"),
            "emblem_name3": c.get("emblem_name3") or "",
            "emblem_score": c.get("emblem_score") or 0.0,
            "emblem_margin": c.get("emblem_margin") or 0.0,
            "has_emblem": c.get("has_emblem"),
            "emblem_gate": c.get("emblem_gate"),
            "usable": c["color"] not in ("none", ""),
        })
    return hand


def _first_of(hand, picked, pred):
    for c in hand:
        if c["slot"] in picked:
            continue
        if pred(c):
            return c
    return None


def _exclusive_later_slots(hand, picked, picks, idx):
    """后续 badge picks 的"唯一命中"槽集合（回退候选不应抢占）。"""
    exclusive = set()
    for p2 in picks[idx:]:
        role = p2.get("role")
        if role == "badge" and (p2.get("token") or p2.get("id")):
            token = p2.get("token") or p2.get("id")
            color = p2.get("color") or "red"   # B4：缺省红（防色空失配）
            direct = [c["slot"] for c in hand
                      if c["slot"] not in picked
                      and c.get("emblem_id") == token
                      and c.get("color") == color
                      and c.get("has_emblem") is not False]
            if len(direct) == 1:
                exclusive.add(direct[0])
    return exclusive


def _pick_fallback(cand_hand, picked, exclusive):
    """候选优先选"非后续唯一占用"；全部被占用 → None（由调用方跨色兜底）。"""
    for c in cand_hand:
        if c["slot"] not in picked and c["slot"] not in exclusive:
            return c
    return None


def _normalize_chain(missing):
    """`missing` → 有序兜底链（2026-11-11 S3-4b）。

    单档字符串（`"any"` / `"stop"` …）→ 一元链，行为与旧版**逐字等价**；
    数组 → 按顺序试，第一个能点到的档胜出；链尾的 `stop`/`skip` 决定全试完后
    是"停手"还是"少点一张继续"。非法值/空数组 → `["stop"]`（fail-closed）。
    """
    if isinstance(missing, (list, tuple)):
        chain = [str(x) for x in missing if isinstance(x, str)
                 and str(x) in VALID_MISSING]
        return chain or ["stop"]
    return [missing] if missing in VALID_MISSING else ["stop"]


def _card_slot(idx, card, reason):
    return {"pick_idx": idx, "kind": "card", "slot": card["slot"],
            "x": int(card.get("cx", 0)), "y": int(card.get("cy", 0)),
            "confidence": "low", "reason": reason}


def _try_tier(tier, hand, picked, exclusive, np_ready, used_np=None):
    """试一档兜底，返回 (slot|None, exhausted)。

    `exhausted=True` 表示"该档有候选、但都被后面的独占卡预定了"——这不是漏检，
    日志必须能区分（P1-3 的历史教训）。
    """
    if tier in ("any_red", "any_blue", "any_green"):
        want = tier.split("_")[1]
        cands = [c for c in hand if c["color"] == want]
        alt = _pick_fallback(cands, picked, exclusive)
        if alt is not None:
            return _card_slot(None, alt, "fallback_%s" % tier), False
        return None, bool(cands)
    if tier == "any":
        alt = _pick_fallback(hand, picked, exclusive)
        if alt is not None:
            return _card_slot(None, alt, "fallback_any"), False
        return None, any(c["slot"] not in picked for c in hand)
    if tier == "any_np":
        used_np = used_np or set()
        for a in (np_ready or []):       # np_slots_at 按 np1..np3 排序
            if a.get("id") in used_np:
                continue                 # 已选过的宝具位不能再点（二次=反选）
            return {"pick_idx": None, "kind": "np", "np_id": a["id"],
                    "x": int(a["x"]), "y": int(a["y"]), "slot": None,
                    "confidence": "high", "reason": "fallback_any_np"}, False
        return None, False
    return None, False


def resolve(hand, picks, np_ready=None, np_positions=None):
    """把 picks 逐条解析为目标（手牌槽 or 宝具位）。返回 {"slots":[...], "issues":[...]}。
    slots 条目：手牌 {"pick_idx","kind":"card","slot","x","y","reason"}；
            宝具 {"pick_idx","kind":"np","np_id","x","y","reason"}。
    np_positions：{np_id: (x,y)}（quest.json/keymap np_slots.slots），默认 None。
    2026-09-05 用户保底定案：role=np 且指定了 np 位（pick["np"]）时，即便检测
    全部未命中（无 np_ready），也按配置位置**乐观点击**（点空=无操作，点中=
    选中宝具卡）——不再因漏检直接 skip/stop（"有宝具卡却缺卡中止"根因）。
    未指定位置（自动）时保持原语义（无就绪位 → 走 missing 规则）。
   2026-09-14（P1-2/P1-3）：slots 带 confidence（high=直接命中/np 检测命中；
    low=fallback 兜底或乐观保底点击，乐观项另带 optimistic=True）；pick 可用
   `"optimistic": false` 关闭保底盲点（转为走 missing）。兜底"有候选但被后续
   badge 独占"时 issue 标 reason=fallback_exhausted + exhausted/exclusive，
   不再复用 pick 的 reason（旧日志看不出"有卡只是被独占"）。"""
    slots = []
    issues = []
    picked = set()
    used_np = set()      # 本轮已选中的宝具位 id（同一宝具位不可重复点击）
    for idx, pick in enumerate(picks, 1):
        role = pick.get("role")
        missing = pick.get("missing", "stop")
        if role not in VALID_ROLES:
            issues.append({"pick_idx": idx, "role": role,
                           "reason": "invalid_role", "rule": "stop"})
            continue
        # 2026-11-11 S3-4b：`missing` 可能是数组（有序兜底链），校验交给 _normalize_chain
        # （旧实现在这里把"不认识的值"一律改成 stop，会把数组误判成非法而静默降级）
        found = None
        reason = ""
        if role == "np":
            want = pick.get("np")
            ready = np_ready or []
            avail = [n for n in ready if n.get("id") not in used_np]
            ntf = None
            if want:
                # 2026-09-05 用户反馈：显式配置的宝具位未就绪但存在其它
                # 就绪宝具位（"有宝具卡却因缺卡中止"：宝具就绪 np2、计划
                # 指定 np3 → 只点 2 张 → rc=6）。指定视为"偏好"：目标
                # 未就绪时回退到首个就绪位（reason 标注回退来源）。
                for n in avail:
                    if n.get("id") == want:
                        ntf = n
                        break
            if ntf is None and avail:
                # "自动"（want 为空）→ 首个未占用的就绪位；
                # 指定位未就绪/已被前面槽选中 → 同样回退到首个未占用就绪位。
                ntf = avail[0]
            if ntf is not None:
                note = ""
                if want and ntf["id"] != want:
                    if any(n.get("id") == want for n in ready):
                        note = "(回退:%s已选→%s)" % (want, ntf["id"])
                    else:
                        note = "(回退:%s未就绪→%s)" % (want, ntf["id"])
                slots.append({"pick_idx": idx, "kind": "np",
                              "np_id": ntf["id"],
                              "x": int(ntf["x"]), "y": int(ntf["y"]),
                              "slot": None, "confidence": "high",
                              "reason": "np:%s%s" % (ntf["id"], note)})
                used_np.add(ntf["id"])
                continue
            # 保底（2026-09-05 用户定案）：全部未就绪但计划指定了 np 位
            # → 按配置位置乐观点击（点空=无操作；点中=选中宝具卡）。
            # P1-2（2026-09-14）：这是**低置信**目标（检测说没卡，仍点），
            # 标注 confidence=low + optimistic=True 供运行器告警/自愈；并支持
            # pick["optimistic"]=False 显式关闭（转为走 missing 规则）。
            if (want and want not in used_np
                    and np_positions and want in np_positions
                    and pick.get("optimistic", True)):
                px, py = np_positions[want]
                slots.append({"pick_idx": idx, "kind": "np",
                              "np_id": want,
                              "x": int(px), "y": int(py),
                              "slot": None, "confidence": "low",
                              "optimistic": True,
                              "reason": ("np:%s(保底:未检测到→仍按计划点击)"
                                         % want)})
                used_np.add(want)
                continue
            found = None
            reason = "np"
        elif role == "badge":
            token = pick.get("token") or pick.get("id")
            color = pick.get("color") or "red"   # B4：缺省红（与 GUI 下拉一致）
            if token:
                found = _first_of(
                    hand, picked,
                    lambda c: (c["emblem_id"] == token and c["color"] == color
                               and c.get("has_emblem") is not False))
                reason = "badge:%s" % token
            else:
                found = _first_of(
                    hand, picked,
                    lambda c: (c["color"] == color
                               and c.get("has_emblem") is True))
                reason = "badge_any"
        elif role == "no_badge":
            color = pick.get("color")
            found = _first_of(
                hand, picked,
                lambda c: (c["color"] == color
                           and c.get("has_emblem") is False))
            reason = "no_badge"
        elif role == "color":
            color = pick.get("color")
            found = _first_of(hand, picked, lambda c: c["color"] == color)
            reason = "color:%s" % color
        elif role == "any":
            found = _first_of(hand, picked, lambda c: True)
            reason = "any"
        if found is not None:
            picked.add(found["slot"])
            slots.append({"pick_idx": idx, "kind": "card",
                          "slot": found["slot"],
                          "x": int(found.get("cx", 0)),
                          "y": int(found.get("cy", 0)),
                          "confidence": "high",
                          "reason": reason})
            continue
        # 未命中 → 兜底链（S3-4b 2026-11-11：单档字符串就是一元链，行为不变）
        exclusive = _exclusive_later_slots(hand, picked, picks, idx)
        chain = _normalize_chain(missing)
        handled = False
        exhausted = False
        for tier in chain:
            if tier in ("stop", "skip"):
                continue                 # 终态标记：不是"能点到的卡"
            alt, exc = _try_tier(
                tier, hand, picked, exclusive,
                [n for n in (np_ready or []) if n.get("id") not in used_np],
                used_np=used_np)
            exhausted = exhausted or exc
            if alt is not None:
                alt["pick_idx"] = idx
                if alt.get("kind") == "card":
                    picked.add(alt["slot"])
                elif alt.get("kind") == "np":
                    used_np.add(alt["np_id"])
                slots.append(alt)
                handled = True
                break
        if not handled:
            # 全试完：链尾是 skip 就跳过，否则停手（没有终态标记也停 = fail-closed）
            terminal = chain[-1] if chain[-1] in ("stop", "skip") else "stop"
            why = "fallback_exhausted" if exhausted else reason
            issue = {"pick_idx": idx, "role": role, "reason": why,
                     "rule": terminal}
            if len(chain) > 1:
                issue["chain"] = list(chain)
            if exhausted:
                issue["exhausted"] = True
                issue["exclusive"] = sorted(exclusive)
            issues.append(issue)
    return {"slots": slots, "issues": issues}


def has_stop(issues):
    return any(i["rule"] == "stop" for i in issues)


# ---- 计划 IO ----
def load_plan(quest_dir):
    p = os.path.join(quest_dir, "plan.json")
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def save_plan(quest_dir, plan):
    plan["plan_version"] = PLAN_VERSION
    with open(os.path.join(quest_dir, "plan.json"), "w",
              encoding="utf-8") as f:
        json.dump(plan, f, ensure_ascii=False, indent=2)
    return plan


def load_record_segment(quest_dir, plan, src, seg_name):
    """resolve src/seg → 段 dict（含 gestures）。找不到返回 None。"""
    rs_dir = os.path.join(quest_dir, plan.get("record_store", "record_store"))
    stem = os.path.splitext(os.path.basename(src))[0]
    path = os.path.join(rs_dir, stem + ".json")
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8-sig") as f:
        store = json.load(f)
    for s in store.get("segments", []):
        if s.get("name") == seg_name:
            return s
    return None


def validate_plan_levels(quest_dir, plan):
    """返回 {"errors": [...], "warnings": [...], "hints": [...]}（2026-09-13 修 #11）。

    背景（审查）：旧实现把"`missing=skip`"一律当问题，但 `role=np` 的 skip
    实际**永远不会生效**（resolve 的"保底乐观点击"在其之前，见 resolve 注释），
    于是三个关卡的"校验计划"永久报 2~6 条 → 用户学会忽略校验（噪声化）。
    现分三级：
      errors   真错误（会中断/点错）：序列空/段不存在/未知步骤/picks≠3/角色或
               missing 非法/纹章缺 color/纹章不在本关注册表/**color 与
               missing=any_<异色> 自相矛盾**（新增，2026-09-13）；
      warnings 需人看但可能有意为之：非 np 角色的 missing=skip（缺卡会点不满 3 张）；
      hints    仅提示：role=np 的 skip（保底点击使其失效，不是问题）。
    """
    errors = []
    warnings = []
    hints = []
    seq = plan.get("sequence")
    if not isinstance(seq, list) or not seq:
        errors.append("sequence 为空")
        return {"errors": errors, "warnings": warnings, "hints": hints}
    for i, step in enumerate(seq, 1):
        if step.get("type") == "record":
            if not load_record_segment(quest_dir, plan, step.get("src", ""),
                                       step.get("seg", "")):
                errors.append("第%d条 record 段不存在: %s/%s"
                              % (i, step.get("src"), step.get("seg")))
        elif step.get("type") == "cards":
            picks = step.get("picks", [])
            # FGO 铁律：每行出卡必须恰好 3 次点击（np 位也算一次），
            # 否则游戏永远停在选卡（2026-09-01 实机 22:47 静默卡死现场）。
            if len(picks) != 3:
                errors.append("第%d条出卡行 picks 数=%d（应为3；FGO 需3张才触发攻击）"
                              % (i, len(picks)))
            for j, p in enumerate(picks, 1):
                role = p.get("role")
                missing = p.get("missing", "stop")
                if role not in VALID_ROLES:
                    if role == "emblem":
                        errors.append("第%d条 cards.picks[%d] 角色 emblem 已删除"
                                      "（2026-09-13，与 badge 等价）→ 请改为 "
                                      "role=badge + token" % (i, j))
                    else:
                        errors.append("第%d条 cards.picks[%d] 角色非法: %s"
                                      % (i, j, role))
                if isinstance(missing, (list, tuple)):
                    if not missing:
                        errors.append("第%d条 picks[%d] missing 是空兜底链"
                                      % (i, j))
                    else:
                        bad = [t for t in missing if t not in VALID_MISSING]
                        if bad:
                            errors.append("第%d条 picks[%d] 兜底链里有非法档: %s"
                                          % (i, j, bad))
                elif missing not in VALID_MISSING:
                    errors.append("第%d条 cards.picks[%d] missing 非法: %s"
                                  % (i, j, missing))
                # B4：badge 缺 color → 与 resolve 缺省(red)不一致会产生隐式默认
                # （可能点错卡，如月光关 blue A 花之魔/red A 沙海）——校验强制显式填写。
                if role == "badge" and not p.get("color"):
                    errors.append("第%d条 picks[%d] 缺少 color（badge 必填）"
                                  % (i, j))
                # 2026-09-13 新增：纹章角色必须有 token/id，否则 resolve 会静默退化
                # （badge 无 token → 走"任意有纹章卡"分支；GUI 下拉缺项时曾静默
                # 变空 —— KB 教训#9）。
                if role == "badge" and not (p.get("token") or p.get("id")):
                    errors.append("第%d条 picks[%d] 缺少纹章 token（badge）"
                                  % (i, j))
                # 2026-09-13 新增：color 与 any_<异色> 自相矛盾（现存实例：
                # 骑冠诺亚 T1 role=color color=red missing=any_green → 手里没红卡
                # 时会静默点绿卡，与"指定颜色"意图冲突）。
                for _tier in _normalize_chain(missing):
                    if (_tier in ("any_red", "any_blue", "any_green")
                            and p.get("color")
                            and _tier.split("_")[1] != p.get("color")):
                        errors.append("第%d条 picks[%d] color=%s 与兜底档 %s 矛盾"
                                      "（指定色与兜底色不一致）"
                                      % (i, j, p.get("color"), _tier))
                        break
                if _normalize_chain(missing)[-1] == "skip":
                    if role == "np":
                        hints.append("第%d条 picks[%d] role=np + missing=skip："
                                     "保底点击使其失效（仅提示，非问题）" % (i, j))
                    else:
                        warnings.append("第%d条 picks[%d] missing=skip：不就绪时"
                                        "点不满3张仍会停在选卡（建议 any_* 兜底）"
                                        % (i, j))
            # 纹章引用校验：badge 的 token 必须存在于本关 emblems.json
            try:
                import quest_emblem as _QE  # noqa: E402 局部导入防循环
                reg = _QE.load_registry(quest_dir)
            except Exception:
                reg = None
            if reg:
                known = {(e.get("color"), e.get("id") or e.get("token"))
                         for e in reg.get("emblems", []) if e.get("_tpl") is not None}
                for j, p in enumerate(picks, 1):
                    if p.get("role") == "badge":
                        tok = p.get("token") or p.get("id")
                        if tok and (p.get("color"), tok) not in known:
                            errors.append("第%d条 picks[%d] 纹章不存在于本关 emblems.json:"
                                          " color=%s token=%s" % (i, j, p.get("color"),
                                                                  tok))
        else:
            errors.append("第%d条未知步骤类型: %s" % (i, step.get("type")))
    return {"errors": errors, "warnings": warnings, "hints": hints}


def validate_plan(quest_dir, plan):
    """兼容旧接口：错误 + 告警（不含提示）的扁平列表（空=可用）。
    分级明细请用 validate_plan_levels（2026-09-13 修 #11：校验噪声化）。"""
    lv = validate_plan_levels(quest_dir, plan)
    return lv["errors"] + lv["warnings"]
