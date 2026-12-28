# -*- coding: utf-8 -*-
r"""import_record：.record → 固定段段库（P1）。

设计见 docs/dev/P1_record_import_design.md。只做一件事：
把 LDPlayer .record（含 mergedRecords）解析成"按角色游程切分"的固定段 JSON，
剥离选卡区（随机部分），可疑点击进 suspicious，无攻击的固定游程进 tail。

用法：
  py -3.10 -X utf8 runner\import_record.py "a.record" "b.record" -o quests/<quest>/record_store --preview
接口：
  import_record_file(path) -> dict      # 单个源文件
  import_many(paths, out_dir, preview)  # 批量落盘 + console 摘要
"""
import argparse
import json
import os
import sys
import time

SCALE = 12.0
DEFAULT_RES = [1600, 900]

# ---- 手势角色（1600x900 设备坐标） ----
_SKILL_KEYS_CACHE = [None]


def skill_keys():
    """keymap 九键权威坐标（用于歧义带/未知区点击的技能键归属判定）。"""
    if _SKILL_KEYS_CACHE[0] is None:
        try:
            gui_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "..", "gui")
            km_path = os.path.join(gui_dir, "keymap.json")
            # S2-B3：keymap 里坐标是 0~1 归一化，必须经 geom 还原成像素
            _added = gui_dir not in sys.path
            if _added:
                sys.path.insert(0, gui_dir)
            try:
                import geom
                km = geom.load_keymap(km_path)
            finally:
                if _added:
                    try:
                        sys.path.remove(gui_dir)
                    except ValueError:
                        pass
            _SKILL_KEYS_CACHE[0] = [tuple(int(v) for v in xy)
                                    for xy in km.get("skill_keys", {}).values()]
        except Exception:
            _SKILL_KEYS_CACHE[0] = []
    return _SKILL_KEYS_CACHE[0]


def match_skill_key(x, y, tol=28):
    """点击是否落在某个技能九键内（±tol）。返回 key 序号或 None。"""
    for i, (kx, ky) in enumerate(skill_keys(), 1):
        if abs(x - kx) <= tol and abs(y - ky) <= tol:
            return i
    return None
ROLE_ATK = "ATK"      # 攻击键 x>=1300 y>=650（段尾判据）
ROLE_BAR = "BAR"      # 技能条 y>=650 x<1300
ROLE_TOPR = "TOPR"    # 右上收拢 x>=1050 y<=330（选卡界面内，仍固定）
ROLE_ENEMY = "ENEMY"  # 敌人标签/目标切换带 y<=235 x 60..1400（2026-09-09 新增）
ROLE_MASTER = "MASTER"  # 御主技能面板顶排 x>=1050 340<=y<470（固定；实测 (1499,391)/(1235,393)）
ROLE_DLG = "DLG"        # 目标弹窗项 x>=1050 470<=y<560（固定；用户确认 (1193,502)=C技能目标弹窗、
                         # (1156,519)=御主技目标弹窗——同为固定动作，仅标注区分）
ROLE_CARD = "CARD"    # 选卡带 280..1560 x 500..720（随机·剥离）
ROLE_UNKNOWN = "UNKNOWN"


def region_role(x, y, hint_np=True):
    """返回 (role, hint)。hint 用于 suspicious 附注。"""
    # 敌人标签/目标切换带（2026-09-09 骑冠诺亚 merged 现场 (301,47)、学姐月光
    # 现场 (725,51) 被吞）：顶部敌人名牌带 —— 点击=切换攻击目标，属固定手势
    # 必须保留进段。刀口：y<=235 避开 np 卡（np1/2/3 实测 y238..252，left在
    # TOPR 域处理）；x<=1400 避开右侧 战斗菜单/令咒（x>=1410+）；敌3名牌
    # (x1027..1335) 由本带接管（原属 TOPR，行为不变——TOPR 同样保留）。
    if 60 <= x <= 1400 and y <= 235:
        return ROLE_ENEMY, ""
    if x >= 1050 and y <= 330:
        return ROLE_TOPR, ""
    if x >= 1050 and 340 <= y < 470:
        return ROLE_MASTER, ""
    if x >= 1050 and 470 <= y < 560:
        return ROLE_DLG, ""
    # 选卡带 500..690（实测卡点击 y<=622；技能键 y>=715；带间 690..720 为歧义区）
    # ——必须先于 ATK 判定：keymap 新几何第 5 卡中心 (1460,660) 落在 x>=1300 &
    # y>=650 内，若 ATK 抢先会把"选第 5 卡"误编为攻击键（2026-09-05 复审实测
    # region_role(1460,660)=('ATK',...) 复现；后果=段边界污染+卡点击被回放成攻击）。
    # 注意 DLG/TOPR/MASTER 在 CARD 之前是有意为之：目标弹窗项实测
    # (1193,502)/(1156,519) 与 CARD 带 y 500..560 重叠但属固定动作。
    # 左界 280→60（2026-09-13 修 #5）：keymap 权威卡几何 卡1 中心 x=180 / 卡面
    # 85..275（phase_detect B2 卡桶区同样自 x=60 起）——旧左界 280 把"点卡1"
    # 判成 BAR（技能条），该点击会被保留进固定段，回放时在选卡界面多点一次卡
    # （选卡铁律=恰好 3 次点击，多一次会反选/打乱出卡）。实测复现：
    # region_role(180,660)=('BAR','')（旧）/(‘CARD’,'')（新）。
    if 60 <= x <= 1560 and 500 <= y <= 690:
        return ROLE_CARD, ""
    if x >= 1300 and y >= 650:
        return ROLE_ATK, ""
    # 攻击键/底栏判定放到 CARD 之后：技能键 c(313,716) 等落入歧义区，
    # 与卡面最下沿重叠——干脆让用户看（suspicious），不静默归类。
    if y >= 650 and x < 1300:
        if 60 <= x <= 1560 and 690 <= y <= 720:
            return ROLE_UNKNOWN, "ambig_card_bar"
        return ROLE_BAR, ""
    if hint_np and 240 <= x <= 1480 and 340 <= y < 500:
        return ROLE_UNKNOWN, "maybe_np_card"
    return ROLE_UNKNOWN, "unknown_region"


# ---- 手势重建（沿用已验证逻辑；历史参考 semantic/parse_record.py） ----
def parse_gestures(ops, scale=SCALE):
    """PutMultiTouch 状态机 → 手势列表 [{start,end,points:[(x,y)...]}]。"""
    gestures = []
    cur = {}
    for op in ops or []:
        t = op.get("timing", 0)
        oid = op.get("operationId")
        if oid == "ImeClipboard":
            continue
        if oid != "PutMultiTouch":
            continue
        for p in op.get("points") or []:
            pid = p.get("id", 1)
            px, py = float(p["x"]) / scale, float(p["y"]) / scale
            if p.get("state") == 1:
                if pid not in cur:
                    cur[pid] = {"start": t, "points": [(px, py)], "last": t}
                else:
                    cur[pid]["points"].append((px, py))
                    cur[pid]["last"] = t
            elif p.get("state") == 0 and pid in cur:
                g = cur.pop(pid)
                gestures.append({"start": g["start"], "end": t,
                                 "points": g["points"]})
    return gestures


def classify_gesture(g):
    """raw → tap/swipe/long_press（路径/时长规则已实测验证）。"""
    pts = g["points"]
    if not pts:
        return "tap"
    x0, y0 = pts[0]
    xe, ye = pts[-1]
    dur = g["end"] - g["start"]
    path = max(max(abs(px - x0), abs(py - y0)) for px, py in pts)
    if dur > 500 and path < 25:
        return "long_press"
    if path >= 30:
        return "swipe"
    return "tap"


def merge_dblclicks(gestures):
    """相邻同点 tap（<18px 且 <800ms）合并为 dbltap（只对 tap 合并）。
    输入为 parse_gestures 原始手势（points 未归一化），x/y 在此由中点推导。"""
    def _mid(g):
        pts = g["points"]
        xs = [q[0] for q in pts]
        ys = [q[1] for q in pts]
        return sum(xs) / len(xs), sum(ys) / len(ys)

    out = []
    for g in gestures:
        if g.get("type") == "tap":
            gx, gy = _mid(g)
            g = {**g, "x": gx, "y": gy}
        if (g.get("type") == "tap" and out and out[-1].get("type") == "tap"
                and "x" in g and "x" in out[-1]):
            p1 = out[-1]
            d = ((p1["x"] - g["x"]) ** 2 + (p1["y"] - g["y"]) ** 2) ** 0.5
            if d < 18 and (g["start"] - p1["end"]) < 800:
                p1["type"] = "dbltap"
                p1["end"] = g["end"]
                p1["x"] = (p1["x"] + g["x"]) / 2
                p1["y"] = (p1["y"] + g["y"]) / 2
                continue
        out.append(dict(g))
    return out


def normalize(gestures, res, scale=SCALE):
    """补全 type/坐标/绝对毫秒。返回 [{t_ms,type,x,y[,x1,y1,x2,y2,ms]}]。"""
    out = []
    for g in gestures:
        pts = g["points"]
        if g.get("type") in ("tap", "dbltap", "long_press"):
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            item = {"t_ms": int(g["start"]), "type": g["type"],
                    "x": round(sum(xs) / len(xs)),
                    "y": round(sum(ys) / len(ys)),
                    "dur_ms": g["end"] - g["start"]}
        elif g.get("type") == "swipe":
            x1, y1 = pts[0]
            x2, y2 = pts[-1]
            item = {"t_ms": int(g["start"]), "type": "swipe",
                    "x1": round(x1), "y1": round(y1),
                    "x2": round(x2), "y2": round(y2),
                    "ms": max(120, g["end"] - g["start"])}
        else:
            continue
        out.append(item)
    return out


def _tagged(specs):
    tagged = []
    for g in specs:
        if g["type"] == "swipe":
            x, y = g["x1"], g["y1"]
        else:
            x, y = g["x"], g["y"]
        role, hint = region_role(x, y)
        tagged.append({**g, "_role": role, "_hint": hint})
    return tagged


def _run_split(tagged):
    """按角色游程切分（详见 docs/P1 §5）。

    语义：
    - 段 = 含 ATK 的固定游程（技能+目标弹窗+右上+攻击）。
    - 剥离的选卡点击必须满足"前一固定游程含 ATK 且距该 ATK < CARD_WINDOW_MS"，
      否则视为 command 阶段误点（如技能间点到卡区）→ suspicious，由人裁决。
    - 首次 ATK 之前的固定游程 → tail（why=pre_first_attack_fixed_run，疑为场外/出击前界面）。
    - 690..720 歧义区点击 → suspicious(ambig_card_bar)。
    """
    CARD_WINDOW_MS = 8000
    # 从者选择弹窗（"请选择对象"）选中点击（2026-09-04 月光关实跑取证）：
    # FGO 目标类技能点击后弹出"请选择对象"，3 个从者头像（设备坐标）≈
    # 希耶尔(390,530)/斯卡蒂(757,495)/高扬斯卡娅(1170,480) —— 该点击落在
    # 选卡带/宝具区 → 旧逻辑当作卡点击/可疑剥离 → 回放时弹窗永远没人关、
    # 后续点击全部打在弹窗底板上（22:04 实跑：d 未释放、e 弹窗、全部错位）。
    # 判据升级：不在攻击窗口内 + 距上一技能键(BAR/MASTER/DLG)≤3.5s + 弹窗区
    # （x 280..900, y 450..650）→ 提升为 TARGET 保留进段。
    POPUP_PICK_ZONE = (280, 450, 900, 650)
    POPUP_PICK_WINDOW_MS = 3500
    # 换人服·前后排换人弹窗（2026-09-05 诺亚关现场）：御主技能3（换人）点击后
    # 弹出前后排选择框，用户两次点击完成换人（实测 (689,440)/(920,439)，距
    # 御主技能点击 3.59s / 5.54s）。旧判定漏收：POPUP_PICK_ZONE 下缘 y450 切掉
    # y440、右缘 x900 切掉 x920，且 3.5s 窗口短于实测 3.59s → 两击全进
    # suspicious → 段内无点击 → 换人弹窗永不关闭 → 流程卡死。
    MASTER_SWAP_ZONE = (280, 340, 1480, 650)
    MASTER_SWAP_WINDOW_MS = 6000
    segments = []
    dropped = 0
    card_windows = []
    tail = []
    suspicious = []
    cur_run = []
    cur_kind = None
    cur_card_start = None
    seen_atk = False
    last_fix_had_atk = False
    last_atk_t = None
    cur_run_has_atk = False
    cur_atk_t = None

    def flush_fix():
        nonlocal cur_run, cur_kind, seen_atk, last_fix_had_atk, last_atk_t
        if not cur_run:
            cur_kind = None
            return
        has_atk = any(g.get("_role") == "ATK" for g in cur_run)
        if has_atk:
            segments.append({"gesture_raw": list(cur_run)})
            last_fix_had_atk = True
            for g in cur_run:
                if g.get("_role") == "ATK":
                    last_atk_t = g["t_ms"]
        else:
            why = ("pre_first_attack_fixed_run" if not seen_atk
                   else "fixed_run_without_attack")
            for g in cur_run:
                tail.append({"t_ms": g["t_ms"], "type": g["type"],
                             "x": g.get("x"), "y": g.get("y"), "why": why,
                             "promo": g.get("promo")})
            last_fix_had_atk = False
        cur_run = []
        cur_kind = None

    for g in tagged:
        t = g["t_ms"]
        role = g["_role"]

        def _popup_pick():
            """从者选择弹窗选中点击判定（见 POPUP_PICK_ZONE 注释）。"""
            x, y = g.get("x", 0), g.get("y", 0)
            zx1, zy1, zx2, zy2 = POPUP_PICK_ZONE
            if not (zx1 <= x <= zx2 and zy1 <= y <= zy2):
                return False
            if role == "CARD" and (cur_kind == "FIX" and cur_run_has_atk
                                   or last_fix_had_atk):
                return False                     # 攻击前卡点击/窗口内=真选卡
            last_skill_t = None
            for gs in reversed(cur_run):
                if gs.get("_role") in ("BAR", "MASTER", "DLG"):
                    last_skill_t = gs["t_ms"]
                    break
            return (last_skill_t is not None
                    and 0 <= t - last_skill_t <= POPUP_PICK_WINDOW_MS)

        def _swap_pick():
            """御主技能（换人服 1/3 号位等）弹窗选中点击判定（2026-09-05 诺亚关：
            御主技能点击后弹前后排换人框，两次点击选择换入/换出从者）。判据：
            落点在 MASTER_SWAP_ZONE + 上一固定手势为 MASTER（该技能）且 ≤6s。
            与 _popup_pick 互补：后者只管 y450..650 x280..900 的"从者选择"弹窗。"""
            x, y = g.get("x", 0), g.get("y", 0)
            zx1, zy1, zx2, zy2 = MASTER_SWAP_ZONE
            if not (zx1 <= x <= zx2 and zy1 <= y <= zy2):
                return False
            if role == "CARD" and (cur_kind == "FIX" and cur_run_has_atk
                                   or last_fix_had_atk):
                return False                     # 攻击窗口内=真选卡
            last_master_t = None
            for gs in reversed(cur_run):
                if gs.get("_role") == "MASTER":
                    last_master_t = gs["t_ms"]
                    break
            return (last_master_t is not None
                    and 0 <= t - last_master_t <= MASTER_SWAP_WINDOW_MS)

        if role == "CARD":
            in_window = (
                (cur_kind == "FIX" and cur_run_has_atk and cur_atk_t is not None
                 and t - cur_atk_t <= CARD_WINDOW_MS)
                or (last_fix_had_atk and last_atk_t is not None
                    and t - last_atk_t <= CARD_WINDOW_MS))
            if not in_window:
                # 2026-09-13 修 #2（两回合并成一段，实测复现）：**攻击之后**的
                # 窗口外卡点击必须关闭当前"含攻击游程"——否则该回合没有 CARD 游程
                # 来收尾，下一回合的技能/攻击会被并进同一段，回放时被注入到选卡
                # 界面（技能键 y≈716 落卡面区 → 乱选卡，破坏"恰好 3 次点击"铁律）。
                # 攻击之前（纯技能游程）保持"不打断游程"的既有语义——那里丢点击
                # 会把整段技能送进 tail（2026-09-05 已定案）。
                if cur_kind == "FIX" and cur_run_has_atk:
                    flush_fix()
                if _popup_pick():
                    # 从者选择弹窗选中 → 提升为固定段手势（不剥离！）
                    cur_run.append({**g, "_role": "DLG",
                                    "promo": "target_pick"})
                    continue
                if _swap_pick():
                    # 御主技能（换人服等）弹窗选中 → 提升为固定段手势（2026-09-05）
                    cur_run.append({**g, "_role": "DLG",
                                    "promo": "swap_pick"})
                    continue
                # 2026-09-05 用户定案：出卡操作（含选卡卡区点击，窗口外也一样）
                # 一概删除——出卡归出卡行处理（窗口内 dropped；窗口外不再进
                # suspicious，避免"可疑点击"把正常出卡当风险项）。
                dropped += 1
                continue
            if cur_kind != "CARD":
                flush_fix()
                cur_kind = "CARD"
                cur_card_start = t
            dropped += 1
        elif role == "UNKNOWN":
            # 技能键容差归属（2026-09-01 实测：歧义带/底部未知点击几乎全是技能九键，
            # 如 (880,720)≈g / (325,712)≈c / (893,713)≈g——若留在 suspicious 会导致技能漏放）。
            mk = match_skill_key(g.get("x", 0), g.get("y", 0)) \
                if g.get("y", 0) >= 560 else None
            if mk is not None:
                if cur_kind == "CARD":
                    card_windows.append([cur_card_start, t])
                    cur_kind = None
                    cur_card_start = None
                if cur_kind != "FIX":
                    cur_run = []
                    cur_kind = "FIX"
                    cur_run_has_atk = False
                    cur_atk_t = None
                cur_run.append({**g, "_role": "BAR", "promo": "skill_key"})
                continue
            # 从者选择弹窗选中（可能落 x<500 的"宝具区"提示带，如 (421,484)）
            if _popup_pick():
                cur_run.append({**g, "_role": "DLG", "promo": "target_pick"})
                continue
            # 御主技能（换人服等）弹窗选中（y340..500 带：诺亚 (689,440)/(920,439)）
            if _swap_pick():
                cur_run.append({**g, "_role": "DLG", "promo": "swap_pick"})
                continue
            # 其余 UNKNOWN/窗口外卡点击：**不打断游程**，仅记录（人工核对）
            suspicious.append({"t_ms": t, "type": g["type"],
                               "x": g.get("x"), "y": g.get("y"),
                               "why": g["_hint"] or "unknown_region"})
        else:  # ATK/BAR/TOPR/ENEMY/MASTER/DLG = 固定
            if role in ("TOPR", "ENEMY") and (
                    (cur_kind == "FIX" and cur_run_has_atk
                     and cur_atk_t is not None
                     and t - cur_atk_t <= CARD_WINDOW_MS)
                    or (last_fix_had_atk and last_atk_t is not None
                        and t - last_atk_t <= CARD_WINDOW_MS)):
                # 2026-09-05 娄希三宝具现场（用户定案）：选卡窗口内"np 区点击"
                # （x>=1050,y<=330，如 np 卡选中 (1107,253)）属出卡操作——
                # 一概删除由出卡行接管（与月光关一致段内不含；若段内保留会造成
                # "段已选 np 卡 + 出卡行再点 = 取消选中 → 只剩 2 张"）。
                # ENEMY（2026-09-09）同域：目标切换发生在 command 阶段才有
                # 意义（出卡后攻击目标已锁定），选卡窗口内的敌人带点击按出卡期
                # 误触处理——与 TOPR 同规则删除，不静默留段。
                dropped += 1
                continue
            if cur_kind == "CARD":
                card_windows.append([cur_card_start, t])
                cur_kind = None
                cur_card_start = None
            if cur_kind != "FIX":
                cur_run = []
                cur_kind = "FIX"
                cur_run_has_atk = False
                cur_atk_t = None
            if role == "ENEMY":
                cur_run.append({**g, "promo": "enemy_target"})
            else:
                cur_run.append(g)
            if role == "ATK":
                seen_atk = True
                cur_run_has_atk = True
                cur_atk_t = t
    flush_fix()
    if cur_card_start is not None:
        last_t = tagged[-1]["t_ms"] if tagged else cur_card_start
        card_windows.append([cur_card_start, last_t])
    return segments, dropped, card_windows, tail, suspicious


def _finalize_segments(segments_raw):
    """段落库（重基时间轴）。返回 (segments, warnings)：
    warnings 记录"一段内含多个攻击键"等结构异常（数据可疑 → 人工核对预览）。
    2026-09-13 修 #2 的安全网：正常一回合=一段一个 ATK；超过 1 个说明切分判定
    又被绕过（历史 bug：窗口外卡点击不关闭游程 → 两回合并段 → 回放把第二回合
    技能/攻击注入选卡界面）。此处不静默——明确告警，由人决定是否重导。"""
    out = []
    warnings = []
    for i, seg in enumerate(segments_raw, 1):
        raw = seg["gesture_raw"]
        base = raw[0]["t_ms"] if raw else 0
        gs = []
        for g in raw:
            g2 = {k: v for k, v in g.items() if not k.startswith("_")}
            g2["t_ms"] = g["t_ms"] - base
            gs.append(g2)
        atk_ts = [g["t_ms"] for g in raw if g.get("_role") == "ATK"]
        has_atk = bool(atk_ts)
        if len(atk_ts) > 1:
            warnings.append(
                "S%d 段内含 %d 个攻击键（t=%s）：疑似多回合并段——回放会把后续"
                "回合手势注入选卡界面，请人工核对预览/重导 .record"
                % (i, len(atk_ts), ",".join(str(t) for t in atk_ts)))
        # B6（2026-09-05）：无攻击段 exit_hint 由"open"改为"command"——
        # classify() 无 open 阶段，plan_runner._wait(("open",)) 必然超时死锁。
        # 纯技能段回放后画面仍在 command（等待攻击/出卡）。
        out.append({
            "name": "S%d" % i,
            "has_attack": has_atk,
            "exit_hint": "card_select" if has_atk else "command",
            "start_ms": raw[0]["t_ms"] if raw else 0,
            "end_ms": raw[-1]["t_ms"] if raw else 0,
            "gestures": gs,
        })
    return out, warnings


# ---- 文件级入口 ----
def _expand_record(d):
    """支持顶层 operations 或 mergedRecords；返回 [{'ops','res','base'}]。"""
    if d.get("operations") is not None:
        info = d.get("recordInfo") or {}
        res = [int(info.get("resolutionWidth") or DEFAULT_RES[0]),
               int(info.get("resolutionHeight") or DEFAULT_RES[1])]
        return [{"ops": d["operations"], "res": res, "base": 0}]
    # 注（2026-09-13 审查 #19）：跨记录只在上一段 max(timing) 处拼接，**不插入**
    # 记录之间的真实空闲（LDPlayer mergedRecords 不保留该间隔）→ 恰跨边界的
    # 段内手势间隔可能偏小，由 plan_runner MIN_GAP_MS(80ms) 兜底。
    recs = d.get("mergedRecords") or []
    out = []
    base = 0
    for r in recs:
        info = r.get("recordInfo") or {}
        res = [int(info.get("resolutionWidth") or DEFAULT_RES[0]),
               int(info.get("resolutionHeight") or DEFAULT_RES[1])]
        out.append({"ops": r.get("operations") or [], "res": res, "base": base})
        last = 0
        for op in r.get("operations") or []:
            last = max(last, int(op.get("timing", 0)))
        base += last
    return out


def _load_record_json(path):
    """C5（2026-09-07 第20轮）：.record JSON 读取——utf-8-sig 失败回退 gbk
    （中文 Windows 其它工具产出的 .record 可能 GBK；旧实现唯一无编码兜底的
    open()：UnicodeDecodeError 直接崩溃且无用户提示）。"""
    with open(path, "rb") as f:
        raw = f.read()
    last_err = None
    for enc in ("utf-8-sig", "gbk"):
        try:
            return json.loads(raw.decode(enc))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            last_err = e
    raise ValueError(
        "无法解析 .record 编码（尝试 utf-8-sig/gbk 均失败）：%s（%s）"
        % (path, last_err))


def _file_provenance(path):
    """源 .record 的出处指纹（2026-09-13 用户需求：段库要能看出"从哪个 record 导入"）。

    背景：用户明确 **<LDPlayer-root>\LDPlayer14\vms\operationRecords 才是最新录制的
    权威来源，工程 example/ 下的旧拷贝全部作废**；旧段库 JSON 只记 `source`=文件名
    去扩展名（无路径/时间/哈希）→ 无法判断"这个段库来自哪份 record、是否最新"。
    此处补：绝对路径 + mtime + size + sha256 前 16 位。失败返回 None（不影响导入）。"""
    try:
        import hashlib
        st = os.stat(path)
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return {
            "source_path": os.path.abspath(path),
            "source_mtime": int(st.st_mtime),
            "source_size": int(st.st_size),
            "source_sha256_16": h.hexdigest()[:16],
        }
    except Exception:
        return None


def import_record_file(path, scale=SCALE):
    """单个 .record → record_store dict（schema 见设计文档 §3）。"""
    d = _load_record_json(path)
    parts = _expand_record(d)
    all_specs = []
    for part in parts:
        gs = parse_gestures(part["ops"], scale)
        for g in gs:
            g["type"] = classify_gesture(g)
        gs = merge_dblclicks(gs)
        norm = normalize(gs, part["res"], scale)
        for item in norm:
            item["t_ms"] = item.get("t_ms", 0) + part["base"]
        all_specs.extend(norm)

    tagged = _tagged(all_specs)
    segments_raw, dropped, card_windows, tail, suspicious = _run_split(tagged)
    segments, warnings = _finalize_segments(segments_raw)

    if isinstance(d.get("mergedRecords"), list) and d["mergedRecords"]:
        src_info = d["mergedRecords"][0].get("recordInfo")
    else:
        src_info = d.get("recordInfo")
    res = [int((src_info or {}).get("resolutionWidth") or DEFAULT_RES[0]),
           int((src_info or {}).get("resolutionHeight") or DEFAULT_RES[1])]

    store = {
        "record_store_version": 1,
        "source": os.path.splitext(os.path.basename(path))[0],
        "source_files": [os.path.basename(path)],
        "res": res,
        "scale": scale,
        "segments": segments,
        "dropped_cards": dropped,
        "card_windows_ms": card_windows,
        "tail": tail,
        "suspicious": suspicious,
        "warnings": warnings,
    }
    prov = _file_provenance(path)
    if prov:
        store.update(prov)
    return store


def preview_text(store):
    lines = ["=== %s ===" % store["source"]]
    if store.get("source_path"):
        lines.append("source=%s (mtime=%s size=%s sha256=%s)"
                     % (store["source_path"],
                        time.strftime("%Y-%m-%d %H:%M",
                                      time.localtime(store.get("source_mtime") or 0)),
                        store.get("source_size"),
                        store.get("source_sha256_16")))
    lines.append("res=%s scale=%s dropped=%d tail=%d suspicious=%d"
                 % (store["res"], store["scale"], store["dropped_cards"],
                    len(store["tail"]), len(store["suspicious"])))
    for w in store.get("warnings") or []:
        lines.append("  [警告] %s" % w)
    for seg in store["segments"]:
        lines.append("  [%s] exit=%s attack=%s %d g (t=%d..%dms)"
                     % (seg["name"], seg["exit_hint"], seg["has_attack"],
                        len(seg["gestures"]), seg["start_ms"], seg["end_ms"]))
        for g in seg["gestures"]:
            if g["type"] == "swipe":
                lines.append("      t=%6d %-10s (%d,%d)->(%d,%d) %dms"
                             % (g["t_ms"], g["type"], g["x1"], g["y1"],
                                g["x2"], g["y2"], g["ms"]))
            else:
                if g.get("promo") == "target_pick":
                    tag = " [从者选择]"
                elif g.get("promo") == "swap_pick":
                    tag = " [换人]"
                elif g.get("promo") == "enemy_target":
                    tag = " [切换目标]"
                elif g.get("promo"):
                    tag = " [技能键]"
                else:
                    tag = ""
                lines.append("      t=%6d %-10s (%d,%d) dur=%dms%s"
                             % (g["t_ms"], g["type"], g["x"], g["y"],
                                g.get("dur_ms", 0), tag))
    for w in store["tail"]:
        lines.append("  [tail] t=%d %s (%s,%s) %s"
                     % (w["t_ms"], w["type"], w.get("x"), w.get("y"),
                        w.get("why", "")))
    for s in store["suspicious"]:
        lines.append("  [susp] t=%d (%s,%s) %s"
                     % (s["t_ms"], s.get("x"), s.get("y"), s.get("why", "")))
    return "\n".join(lines)


def import_many(paths, out_dir=None, preview=False, rename=None):
    """批量导入。out_dir 下写 <stem>.json + <stem>_preview.txt。"""
    if rename is None:
        rename = {}
    stores = []
    for p in paths:
        st = import_record_file(p)
        for seg in st["segments"]:
            if seg["name"] in rename:
                seg["name"] = rename[seg["name"]]
        stores.append(st)
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            stem = os.path.splitext(os.path.basename(p))[0]
            # C4（2026-09-07）：段库 JSON 原子写（tmp + os.replace）——导入
            # 中断不残留半截段库（下次导入/回放即崩）。
            _store_path = os.path.join(out_dir, stem + ".json")
            _tmp = _store_path + ".tmp"
            # A5（2026-09-21）：把三个路径挂到异常上。exe 版曾因路径映射只映射
            # 第一个参数而在此抛 FileNotFoundError(2)（dst 仍在 _MEIPASS），
            # 但 GUI 只显示一句"请确认 .record 文件完整"——完全无法归因。
            try:
                with open(_tmp, "w", encoding="utf-8") as f:
                    json.dump(st, f, ensure_ascii=False, indent=2)
                os.replace(_tmp, _store_path)
            except OSError as e:
                e.record_path = p
                e.tmp_path = _tmp
                e.store_path = _store_path
                raise
            with open(os.path.join(out_dir, stem + "_preview.txt"), "w",
                      encoding="utf-8") as f:
                f.write(preview_text(st))
        if preview:
            print(preview_text(st))
    return {"sources": stores}


def main():
    ap = argparse.ArgumentParser(description=".record → 固定段段库（P1）")
    ap.add_argument("records", nargs="+", help=".record 文件路径")
    ap.add_argument("-o", "--out", default=None, help="输出目录（record_store）")
    ap.add_argument("--preview", action="store_true", help="打印段预览")
    ap.add_argument("--rename", default=None,
                    help="逗号分隔 S1=新名,S2=新名")
    args = ap.parse_args()
    rename = {}
    if args.rename:
        for kv in args.rename.split(","):
            k, _, v = kv.partition("=")
            rename[k.strip()] = v.strip()
    import_many(args.records, args.out, args.preview, rename)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()