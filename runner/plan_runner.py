# -*- coding: utf-8 -*-
"""plan_runner：固定段玩家 + 出卡玩家 + 计划编排（P4）。

设计要点（与 docs/P1+P2 契约一致）：
- SegmentPlayer：按录制节奏回放固定段；段首/段尾只做阶段校验；
  失败不重试（重试=技能二次释放），只停止+存档，交人工。
- CardPlayer：轮询 card_select → 检测手牌（色/NP/本关纹章小分类）
  → strategy.resolve → 逐张点击；needs_attack=true 时先进 command 点攻击键。
- PlanRunner：按 plan.sequence 编排一场战斗；rc 约定：
  0=正常结束 2=超时 3=失败界面 4=意外目标弹窗 5=用户停止 6=策略停止（缺卡等）。

用法（无 GUI 联调）：
  py -3.10 -X utf8 runner/plan_runner.py --plan quests/<quest>/plan.json
"""
import argparse
import json
import os
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "gui"))

from adbwrap import Adb, DEFAULT_ADB, DEFAULT_SERIAL  # noqa: E402
import phase_detect as pd  # noqa: E402
import quest_emblem as QE  # noqa: E402
# S2-B2：关卡配置的**唯一入口**（profile.json 只存 diff，旧 quest.json 只读兼容）。
# 旧实现在这里直接 json.load(quest.json)，于是"关卡配置"有两个解析入口。
import quest_config as QCfg  # noqa: E402
from strategy import build_hand, resolve, has_stop, load_plan, load_record_segment  # noqa: E402
# S1-A3/A4（2026-11-07）：失败原因分类 + 结构化 trace。
# 二者都是**观测层**：不改任何判定，只把"为什么停/每一步做了什么"变成
# 机器可读，供 A7（回放）、A8（影子对比）和排障使用。
import reasons  # noqa: E402
from emu_trace import open_trace  # noqa: E402
# S1 闸门1/闸门3（2026-11-07 真机实证）：点击后复检 + 有界重试 / 禁止区前置拦截。
# 纯判定（角色分类、禁区表、模板阈值）在 tap_gate；编排在这里（才有 adb/日志）。
import tap_gate  # noqa: E402
import geom  # noqa: E402  （S2-B3：keymap 归一化坐标 → 像素的换算层）
import cv as cv_lib  # noqa: E402  （S2-B6：画面库自检）
# S1-A5（单帧快照）/ A7（帧包）：一次决策 = 一个 Frame；帧包供无 adb 回放。
import emu_frame  # noqa: E402
# S3-4b 后半（2026-11-13）：右上「战斗场次 N/M」的离线 CV 读数器。
# 纯观测——`run()` 里只把读数写进 trace，**不据此改变任何走向**（见 _observe_wave）。
import hud_wave  # noqa: E402
# 2026-12-10：敌方血条槽位读取器 —— `select_enemy` 用它把「第几个敌人」
# 翻译成「第几个槽位」。旧实现把两者当同一件事，敌人一死 index 就点空。
import enemy_bars  # noqa: E402

BACK_KEY = 4
POLL_SLEEP = 0.8
RUN_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
#: 点「御主技能」展开后等待面板可拍的时长（面板有展开动画，太快点会吞）
MASTER_OPEN_SETTLE_S = 1.6
#: 面板展开判据（★2026-11-08 重写）：三个技能位里"亮块占比"达标的**至少 2 个**。
#:
#: 旧判据是"三个技能位的平均亮度都 ≥120"（MASTER_PANEL_MIN_V）——它在**有御主技能
#: 进了 CD** 时会永远判"没展开"：CD 图标是暗的。真机实测（2026-11-08 20:24 第 10 跑，
#: 卡在最后一个原子 use_master_skill{skill:1}）同一场战斗的两张帧：
#:     面板关着：亮块占比 [0.002, 0.238, 0.501]（槽3 恰好是手牌区，反而更亮）
#:     面板展开：亮块占比 [0.834, 0.791, 0.022]（槽3=御主技能3 在 CD，暗）
#: 所以改成"数格子"：≥2 格达标 = 展开。CD 越多越保守（判不出来就停，不乱点）。
MASTER_PANEL_FRAC_MIN = 0.40      # 单格"亮块(HSV V≥150)占比"门槛
MASTER_PANEL_SLOT_NEED = 2        # 三格里至少几格达标才算展开
MASTER_PANEL_BOX_HALF = 20        # 取样半径（px，比旧版的 30 更贴图标本体）
#: 技能点完后等「请选择对象」模态出现的时长（模态有淡入，太快拍会漏判）
SELECT_TARGET_SETTLE_S = 1.2
#: 点完目标后等模态关闭的时长
SELECT_TARGET_TAP_SETTLE_S = 1.0
#: 换人面板出现的最长等待（御主技能「换人服」点完到面板可拍；实测 <1s，留足动画）
SWAP_PANEL_TIMEOUT_S = 6.0
#: 换人面板轮询间隔
SWAP_PANEL_POLL_S = 0.35
#: 换人时两击之间的间隔（选区反馈；真机标定件里记的是 0.8s）
SWAP_SLOT_GAP_S = 0.8
SEGMENT_ENTRY_TIMEOUT = 30
SEGMENT_EXIT_TIMEOUT = 40
CARD_PHASE_TIMEOUT = 20
#: S1-A6 闸门2（借自 cdp_apply_verified 的「数据一致」闸门）：
#: `resolve` 决定"打第 N 槽"，真正点的却是 `card_find` 检测到的 (cx,cy)。
#: 两者若不一致，点下去就是**另一张卡**——即"点错人"类事故，而且不会报错。
#: 这里在点击前核对检测坐标与该槽标定中心的偏差，超限即停、绝不点。
#: 容差 60px：卡槽间距 320px，60px 远小于半槽距（160px），不会误伤正常的
#: 检测抖动；又能挡住"整槽错位"这种真事故。
CARD_SLOT_TOL = 60

CARD_SELECT_SETTLE_S = 3.0     # 进选卡后静置（keymap card_select_settle_s 可调）：
#                              2026-09-05 娄希三宝具现场："行动开始/全指令卡"横幅期
#                              （~1.5-3s）截图会盖住 np 卡（真 np3 只剩 123 金<阈值）
#                              且金色背景金币假阳性（np2=351→误报就绪）→ 静置到横幅
#                              结束再切手牌帧（横幅后选卡界面为真静止）。
AFTER_CARDS_TIMEOUT = 180
AFTER_CARDS_LEAVE_S = 20        # 出卡后须在 20s 内离开选卡界面（3张齐→演出开始）
# P1-1（2026-09-14）：出卡"假阳性空点"导致 still_card_select 的一次有界纠正。
# 背景：np 假就绪时第 3 下点在敌人名牌上（空点）→ 实际只选到 2 张 → 停选卡。
# 纠正只在 card_select 界面内补点手牌，不消耗任何资源；兜底上限很保守。
CARD_RETRY_ON_STUCK = True      # keymap 顶层 card_retry_on_stuck 可关
CARD_RETRY_MAX_EXTRA = 2        # 纠正最多补点张数（防把已满 3 张点成第 4 张）
CARD_RETRY_POLL_S = 8           # 每补一张后等待"离开选卡"的上限
FINAL_RESULT_TIMEOUT = 300
MIN_GAP_MS = 80
# 运行产物清理策略（2026-09-13 修 #13）：数量 + 总量双上限；散件（_err_*.txt）单独限流
PRUNE_KEEP_RUNS = 15            # 保留最近 N 个时间戳运行目录（旧值 50 上限过大）
PRUNE_MAX_BYTES = int(1.5 * 1024 ** 3)   # runner/out 总量上限（超了从最旧删）
PRUNE_KEEP_LEFTOVERS = 200      # 每个 adb 工作目录保留 _err_*.txt 个数
SEGMENT_ENTRY_SETTLE_S = 1.0   # 段首缓冲：command 确认→首个手势（2026-09-03 第7轮）。
                              # 07:20 实机：入场动画帧被误判 command 后首个技能点击丢失；
                              # 且记录前导空闲（start_ms≈1796/1889ms）被 import 重基到
                              # t=0 丢弃 → 此处补回 1s 兜底（keymap 可调）。
TERMINAL_STABLE_FRAC = 0.02     # 终态确认：后两帧画面变化 < 此值（防演出白闪误判）
TERMINAL_CONFIRM_S = 1.0        # 终态两帧间隔（跨越白闪间隙）
COMMAND_CONFIRM_POLLS = 4       # command 连续确认拍数（keymap command_confirm_polls 可调）。
                                # 2026-09-04：先试"两帧像素静止"判据，实测**待机 command
                                # 界面本身每帧变化 0.10-0.12**（从者立绘/敌人特效常动）
                                # → 像素判据不可用；改为**连续 N 拍都是 command**才放行，
                                # 回合结束/敌方行动窗口内 classify 会在 command↔other
                                # 间抖动，连续 N 拍兜住"提前一拍"（loop_20260903_205154）。
AFTER_CARDS_SETTLE_S = 12.0     # 出卡演出后静置（keymap after_cards_settle_s 可调）：
                                # 月光水晶魔偶关实测回合结束/敌方行动窗口 ~20-30s，
                                # "演出后阶段=command"可能提前一拍出现；静置+复检兜底。
AFTER_CARDS_PROBE_TIMES = (30.0, 60.0, 90.0)  # 出卡后 overlay 试探点击时间点表
                                # （keymap **顶层** after_cards_probe_times 可调，
                                # 列表；2026-09-07 A9 修层级错位——旧实现读
                                # loop.after_cards_probe_times 静默忽略自定义）：
                                # 宝具/击杀/结算过渡动画期会出现动画暗屏帧落 overlay
                                # （bright 0.16-0.25）→ 旧逻辑（静默 45s 后连点 3 拍
                                # 内点完）在演出长/结算额外面板晚出现时全砸在演出期
                                # （用户 09-06 反馈：结算画面图像不符循环仍中断）。
                                # 新版（C13，用户方案）：试探点击放在出卡后
                                # 30s/60s/90s **各一次**——留足宝具演出时间（双/三
                                # 宝具可超 90s），每次间隔 30s 覆盖更长时间轴；
                                # 触发条件是"出卡完成时刻 + 时间点已到"，与该拍
                                # 画面 overlay/other 无关（结算额外面板可跳过，
                                # 战斗画面中部无按钮=无影响）。
                                # C14（2026-09-06）：删除"战斗结束信号提前解除"
                                # （演出白屏/动画帧假阳性一拍即解锁全部时间点，
                                # 违背留足演出时间）——真 result（结构命中确认）
                                # 由 run() 直接终止序列，无需提前解除。
                                # 画面连续两拍确认进入下一阶段（非 overlay/other）
                                # → 取消剩余全部试探（用户 09-06：确定进入下个
                                # 阶段就取消点击）。
BOND_UP_TAP = (800, 450)        # 羁绊等级提升面板点击任意处（keymap loop.bond_up_tap 可调）
OVERLAY_PROBE_TAP = (800, 450)  # 试探点击坐标（战斗画面中部=无按钮区）
PROBE_DOUBLE_GAP_S = 2.0        # 同一时间点的两次试探点击间隔（用户 2026-09-06 意见）

# ---- S1 闸门1（点击后复检 + 有界重试）----
# 2026-11-07 大空洞 live 实证：S2 段尾攻击 (1448,739) 被技能演出吞掉，旧实现
# 只验证"点击区有变化"（0.386，来自按钮光效）→ 段退出校验 40s 超时 rc=2。
# 现在：攻击键点完必须**阶段**到位（command→card_select），没到位就在有界
# 次数内重试；技能类只做证据判定、绝不重试（重试=技能二次释放）。
TAP_VERIFY_MAX_ATTEMPTS = 2     # 攻击键最多点几次（keymap tap_verify_max_attempts）
TAP_VERIFY_TIMEOUT_S = 5.0      # 每次点击后等"期望阶段"的上限（秒）
#: 选敌点击后等多久再读「蓝色选中框」自检。真机实测 tap → 描边亮起 ≈1.08s，
#: 0.25~0.5s 采样会全部 MISS（把成功读成失败、进而重复点击）。
SELECT_ENEMY_SETTLE_S = 1.1
TAP_RETRY_BACKOFF_S = 1.0       # 重试前额外等待（× 第几次；留出演出结束的时间）
TAP_VERIFY_SETTLE_S = 0.35      # 点击后先等一小段再判定（让 UI 有反应时间）
TAP_VERIFY_CHANGE_MIN = 0.06    # 技能类"点到了"的点击区变化阈值（idle 0.03~0.04）
TAP_VERIFY_CHANGE_RETRY_MIN = 0.02  # 只有"确定什么都没动"(<此值)才允许重试一次；
                                    # 0.02~0.06 之间的灰带一律不重试（宁可漏一次
                                    # 技能，也不冒"技能二次释放"的险）


def load_keymap():
    """读 keymap 并解析成**像素**（S2-B3：文件里坐标是 0~1 归一化）。

    路径口径保持原样（冻结态由 package/entry.py 的路径映射处理）；
    这里只多一步 `geom.resolve_keymap`，下游拿到的仍是像素值。
    """
    km_path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "gui", "keymap.json")
    with open(km_path, "r", encoding="utf-8-sig") as f:
        return geom.resolve_keymap(json.load(f))


def _np_ev(n):
    """宝具位证据串（2026-09-14）：gold+pale 一起打印。
    测试桩的 np_ready 条目可能没有 pale → 打 '?'（不伪装成 0=真阴性）。"""
    return "金%s,pale%s" % (n.get("gold", "?"), n.get("pale", "?"))


def unique_dir(base):
    """C10（2026-09-05）：时间戳目录同秒冲突 → base、base_2、base_3…"""
    if not os.path.exists(base):
        return base
    n = 2
    while os.path.exists("%s_%d" % (base, n)):
        n += 1
    return "%s_%d" % (base, n)


def prune_output_dirs(root, keep=None):
    """B12（2026-09-05）+ 2026-09-13 第 25 轮审查修 #13：只清理本工程 runner/out。

    背景（审查实测）：`runner/out` 已 3.6GB / 76 个运行目录，单目录最高 771MB
    （一场 480 张全尺寸 PNG），旧 keep=50 → 上限可达数十 GB；且 `_gui_poll`
    （StatePoller 工作目录）不在任何清理范围内，累积 6000+ 个 `_err_*.txt`。

    防御（保持原有 1)/2) 语义）：
    1) root 必须等于 runner/out（测试/临时目录绝不清理）；
    2) 只删"时间戳运行目录"命名（plan_/loop_/verify_/smoke_/battle_/_gui_ +
       8位日期_6位时间，可带 _N 后缀），不匹配的一律不动（2026-09-05 曾因误删
       loop_20260904_072434 测试现场帧导致离线测试缺件）；
    3) 数量上限：保留最近 PRUNE_KEEP_RUNS(默认 keep=15) 个；
    4) 总量上限：按最旧优先删除，直到 `runner/out` 总量 ≤ PRUNE_MAX_BYTES
       （默认 1.5GB；单个运行目录 0.1~0.8GB，故数量上限之外还需兜底）；
    5) 散件清理：`_err_*.txt`（adb 失败残留）保留最近 PRUNE_KEEP_LEFTOVERS 个，
       `_poll_gui.png`/`_panel_unknown_*.png` 之类的覆盖式文件不累积（无需处理）。
    所有路径都走 ignore_errors，且任何异常整体吞掉（清理失败不得影响跑图）。"""
    if os.path.abspath(root) != os.path.abspath(RUN_OUT):
        return
    if keep is None:
        keep = PRUNE_KEEP_RUNS
    import re as _re
    pat = _re.compile(r"^(plan|loop|verify|smoke|battle|_gui)_\d{8}_\d{6}(_\d+)?$")
    try:
        items = []
        for d in os.listdir(root):
            p = os.path.join(root, d)
            if not os.path.isdir(p) or not pat.match(d):
                continue
            items.append((p, os.path.getmtime(p)))
        items.sort(key=lambda kv: kv[1], reverse=True)
        for p, _mt in items[keep:]:
            shutil.rmtree(p, ignore_errors=True)
        # 总量兜底：从最旧开始删（保留最近 1 个，防把"刚开的这场"删掉）
        if len(items) > 1:
            total = sum(_dir_size(p) for p, _mt in items[:keep])
            if total > PRUNE_MAX_BYTES:
                for p, _mt in reversed(items[1:]):
                    if total <= PRUNE_MAX_BYTES:
                        break
                    if not os.path.isdir(p):
                        continue
                    total -= _dir_size(p)
                    shutil.rmtree(p, ignore_errors=True)
        _prune_err_files(root)
    except Exception:
        pass


def _dir_size(path):
    """目录占用字节数（失败按 0 计，仅供清理策略估算）。"""
    total = 0
    for r, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(r, f))
            except OSError:
                pass
    return total


def _prune_err_files(root, keep=PRUNE_KEEP_LEFTOVERS):
    """散件清理（修 #13）：adb 封装把 stderr 落 `_err_N.txt`（失败保留供排查），
    但 StatePoller 每次轮询一次调用 → `runner/out/_gui_poll` 实测累积 6183 个。
    只保留各工作目录里最近的 keep 个（按 mtime）。"""
    for d in os.listdir(root):
        p = os.path.join(root, d)
        if not os.path.isdir(p) or not (d == "_gui_poll" or d.startswith("_adb")):
            continue
        errs = []
        for f in os.listdir(p):
            if not f.startswith("_err_") or not f.endswith(".txt"):
                continue
            fp = os.path.join(p, f)
            try:
                errs.append((fp, os.path.getmtime(fp)))
            except OSError:
                pass
        errs.sort(key=lambda kv: kv[1], reverse=True)
        for fp, _mt in errs[keep:]:
            try:
                os.remove(fp)
            except OSError:
                pass


class PlanRunner:
    def __init__(self, plan, quest_dir, live=False, outdir=None, adb=None,
                 log_cb=None, state_cb=None, stop_event=None, turn_cb=None,
                 phase_fn=None, trace=None, record_frames=None,
                 shadow=False, wave=True):
        # 修 #9（2026-09-13 审查）：空值守卫——旧实现在此对 quest_dir=None 直接
        # 走到 QE.load_registry(None) → TypeError；plan=None 则在 run() 里
        # AttributeError（现场表现为 rc=99 异常 + 无中文提示）。
        if not isinstance(plan, dict):
            raise ValueError("PlanRunner: plan 必须是 plan.json 解析出的 dict"
                             "（当前=%r；请检查 --plan 路径/plan.json 是否存在）"
                             % (type(plan).__name__))
        if not quest_dir or not isinstance(quest_dir, str):
            raise ValueError("PlanRunner: 需要 quest_dir（关卡目录，内含 plan.json/"
                             "emblems.json/record_store），当前=%r" % (quest_dir,))
        self.plan = plan
        # S3-1：IR 解析报错时用来指明是哪个文件（None = 内存里的 dict）
        self.plan_path = (plan or {}).get("_path") if isinstance(plan, dict) else None
        self.plan_ir = None
        self.quest_dir = quest_dir
        self.live = live
        # S1-A8 影子模式：读帧、出决策、**绝不注入**。用于把"新引擎会怎么做"
        # 和一次真跑的决策逐回合对比（trace diff），不碰游戏状态。
        self.shadow = bool(shadow)
        self.outdir = unique_dir(outdir or os.path.join(
            RUN_OUT, "plan_%s" % time.strftime("%Y%m%d_%H%M%S")))
        self.log_cb = log_cb or (lambda m: print(m))
        self.state_cb = state_cb or (lambda d: None)
        self.stop_event = stop_event
        self.turn_cb = turn_cb or (lambda t: None)
        self.adb = adb or Adb(dry_run=not live,
                              workdir=os.path.join(self.outdir, "_adb"))
        self.km = load_keymap()
        self.quest = QE.load_registry(quest_dir)
        # 关卡配置（keymap 默认 ⊕ profile.json），一次装载、全链路共用
        self.qcfg = QCfg.load_quest_config(quest_dir)
        self.phase_fn = phase_fn or pd.classify
        #: `reread_hand` 的产物（C5 换卡事务用；None = 还没读过）
        self.last_hand = None
        self.turn = 0
        self.summary = ""
        # C13（2026-09-06 第十八轮）：出卡后 overlay 试探点击"时间点表"状态。
        # _probe_times：时间点列表（keymap **顶层** after_cards_probe_times /
        # 默认 30/60/90；2026-09-07 A9：旧实现读 loop.after_cards_probe_times，
        # 与 keymap.json 顶层键位层级错位 → 用户调时间点表被静默忽略）；
        # _probe_t0：出卡完成时刻（play_cards 设置；0.0=未出卡=时间点全部视为已到，
        #            仅最终结算等待时按最初拍消耗——兼容"无出卡步"计划）；
        # _probe_used：已消耗的时间点索引（每时间点恰好一组，防死循环）；
        # _probe_cancelled：画面连续两拍确认进入明确阶段（非 overlay/other 的
        #            终态/下一阶段）→ 取消剩余全部试探点击（用户 2026-09-06 意见）。
        # C14：不再有"提前解除"——result 假阳性（演出白屏）一拍会误触发，违背
        # "留足演出时间"；真 result（结构命中确认）后由 run() 终止序列（B），
        # 无需提前解除。
        _ptimes = self.km.get("after_cards_probe_times") \
            or AFTER_CARDS_PROBE_TIMES
        self._probe_times = [float(x) for x in _ptimes]
        self._probe_t0 = 0.0
        self._probe_used = set()
        self._probe_cancelled = False
        os.makedirs(self.outdir, exist_ok=True)
        # S1-A3：本轮结束的原因码（reasons.REASONS 的键）。与 rc 并列——
        # rc 兼容旧脚本，reason 供人和机器精确分流（rc=6 不再是一个大杂烩）。
        self.reason = "ok"
        self.reason_detail = {}
        # S1-A4：结构化 trace，默认落 <outdir>/trace.jsonl。
        # 传 trace=NullTrace() 可关闭（测试/无需观测时）。
        self.trace = (trace if trace is not None
                      else open_trace(os.path.join(self.outdir, "trace.jsonl")))
        # S1 闸门3（2026-11-07）：静态禁区表（keymap 可覆盖/追加）+ 最近一帧缓存。
        # 最近一帧给"禁止画面"判定复用，避免每次点击都多截一张图。
        self._forbidden_zones = tap_gate.zones_from_keymap(self.km)
        self._last_img = None
        self._last_img_ts = 0.0
        self._g3_screen = (0.0, None)      # (帧时间戳, 命中的禁止画面名)
        # S1-A5：帧序号 + 最近一帧的 Frame（决策事件都带它的 frame_id/sha1）。
        self._frame_seq = 0
        self.last_frame = None
        # S3-4b 后半（2026-11-13）：面边界**观测**（不是判定）。
        # `--no-wave` 可关；关掉只影响 trace 里有没有 wave 事件，不影响任何走向。
        # `self.wave` 延迟到第一次真需要时再建（避免每次都读 cv.json 的 hud 段）。
        self._wave_on = bool(wave)
        self.wave = None
        self.wave_reading = None
        #: 见过的面序号（按出现顺序去重，给收尾与排障看）
        self.waves_seen = []
        # S1-A7：帧包（只在 --record-frames 时开；默认零开销）。
        self._rec_phase = None
        self.frames = (emu_frame.FrameRecorder(self._resolve_frames_dir(record_frames))
                       if record_frames else None)

    def _resolve_frames_dir(self, record_frames):
        """把 `--record-frames` 解析成**绝对路径**（2026-11-13 修 #16）。

        旧实现在 `main()` 里把相对路径拼到 outdir 上，想实现"`--record-frames
        frames` 落在 `<outdir>/frames`"这个简写；但 outdir 自己在 `__init__`
        里还要过一遍 `unique_dir()`（同秒冲突改名 `_2`），所以拼出来的路径
        可能指向一个**没人用的目录**。更糟的是传 `temp/x/frames` 这种已经带了
        目录的相对路径时会被拼成 `<outdir>/temp/x/frames` —— 多套一层，事后
        按 README 里的路径找不到帧包（2026-11-13 真机首跑踩到）。

        现在改成与 `--plan`/`--outdir` 一致的口径：**相对路径按当前目录解析**，
        不拼 outdir。`ir_demo.py` 自己会把 outdir 与 frames 拼好再传进来，
        所以那边的老用法不受影响；README 里的 `--record-frames frames` 简写
        改为写全路径。
        """
        p = os.path.expanduser(str(record_frames))
        return os.path.abspath(p)

    # ---------- S2-B6：画面库自检（fail-closed）----------
    def _preflight_cv(self):
        """跑之前查画面库；有问题就直接收尾（返回 _end 的结果，否则 None）。

        只拦"配置错/必需模板缺失"，**不拦"cv.json 不存在"**——那是"没启用
        画面库"的合法状态（退回代码默认值）。
        """
        try:
            pf = cv_lib.preflight()
        except Exception as e:       # noqa: BLE001 - 自检自身坏了按通过处理
            self._log("[画面库] 自检异常（忽略）：%r" % (e,))
            return None
        self._trace("cv_preflight", **{k: (v if not isinstance(v, list) else len(v))
                                       for k, v in pf.items()})
        if not pf.get("cv_present"):
            self._log("[画面库] 未启用（cv.json 不存在）→ 用代码默认值")
            return None
        if pf["problems"]:
            self.summary = ("画面库不合法（%d 处）→ 拒绝开跑：%s"
                            % (len(pf["problems"]), "；".join(pf["problems"][:3])))
            self._log(self.summary)
            return self._end("cv_invalid", self.summary,
                             problems=pf["problems"][:10])
        if pf["missing_required"]:
            self.summary = ("必需模板缺失 %d 个 → 拒绝开跑（缺模板会把『未知』"
                            "当成『否定』）：%s"
                            % (len(pf["missing_required"]),
                               "、".join(x[3] for x in pf["missing_required"])))
            self._log(self.summary)
            return self._end("template_missing", self.summary,
                             missing=[x[3] for x in pf["missing_required"]])
        if pf["missing_optional"]:
            self._log("[画面库] 可选模板缺失 %d 个（只告警）：%s"
                      % (len(pf["missing_optional"]),
                         "、".join(x[3] for x in pf["missing_optional"][:3])))
        return None

    # ---------- 观测（S1-A3/A4）----------
    def _trace(self, kind, **fields):
        """写一条 trace 事件，自动补 quest/live/turn 上下文。

        观测层**绝不参与判定**：`self.trace` 永远是 JsonlTrace 或 NullTrace，
        两者的 emit 都不抛异常。
        """
        fields.setdefault("quest", os.path.basename(self.quest_dir or ""))
        fields.setdefault("live", bool(self.live))
        fields.setdefault("turn", self.turn)
        # A5：每条事件都带"当时用的是哪一帧"（帧包里能找到对应图）。
        if "frame" not in fields:
            lf = getattr(self, "last_frame", None)
            fields["frame"] = lf.frame_id if lf is not None else None
        self.trace.emit(kind, **fields)

    def _end(self, code, summary, **detail):
        """统一出口：登记原因码、写 trace、返回 (legacy_rc, summary)。

        返回值形状与旧 `return N, self.summary` **逐位一致**，因此调用点
        只需把常量 rc 换成 code，rc 数值与 summary 文本都不变（零行为改动）。

        成功与失败都走这里：trace 必须能看见"正常结束"，否则最后一条永远
        是 fail，回放无法判断收尾原因。
        未登记的 code 会 KeyError（fail-closed，防止再退回"随手写个数字"）。
        """
        rc = reasons.rc_of(code)
        self.reason = code
        self.reason_detail = detail
        # S3-4b 后半：收尾时把这轮见过的面带进 end 事件（排障用）。
        # 只加一个字段，不改 code/rc/summary 三者任何一个。
        # （`getattr` 是为了 `PlanRunner.__new__` 造的测试替身——它们没有这些属性）
        _seen = getattr(self, "waves_seen", None)
        if _seen:
            detail = dict(detail)
            detail.setdefault("waves_seen", list(_seen))
        self._trace("end", code=code, rc=rc, summary=summary,
                    hint=reasons.hint_of(code), **detail)
        if self.frames is not None:
            try:
                self._record_frame(self.last_frame, phase=None, reason="last")
                self.frames.close()
            except Exception:       # noqa: BLE001 - 观测层不许中断收尾
                pass
        # 本轮已收尾 → 关掉 trace，避免句柄泄漏（_end 只会在退出点被调用）。
        self.trace.close()
        if rc != 0:
            self._log("[reason] %s → rc=%d（%s）"
                      % (code, rc, reasons.title_of(code)))
        return rc, summary

    # ---------- 基础 ----------
    def _log(self, m):
        self.log_cb(m)

    def _stopped(self):
        return self.stop_event is not None and self.stop_event.is_set()

    def _sleep(self, s):
        t0 = time.time()
        while time.time() - t0 < s:
            if self._stopped():
                return
            time.sleep(0.1)

    def _snap(self, name):
        p = os.path.join(self.outdir, name)
        try:
            self.adb.screencap(p)
            # 轮询帧留档（保留最近 12 拍，覆盖式）——2026-09-04：失败排查需要
            # "演出→command→段注入"逐帧证据（旧版 _poll.png 覆盖只剩最后一帧）。
            if name == "_poll.png":
                n = getattr(self, "_seq_n", 0) + 1
                self._seq_n = n
                sp = os.path.join(self.outdir,
                                  "_poll_seq_%02d.png" % (n % 12))
                try:
                    shutil.copyfile(p, sp)
                except Exception:
                    pass
            img = pd.load_frame(p)
            self._last_img = img
            self._last_img_ts = time.time()
            # S1-A5：每次截图产出一个 Frame；下游识别器只读 `frame.img`。
            self._frame_seq += 1
            self.last_frame = emu_frame.make_frame(
                img, ts=self._last_img_ts, path=p, tag=name,
                seq=self._frame_seq)
            return img
        except Exception as e:
            self._log("截图失败 %s: %s" % (name, e))
            return None

    # ---------- S1-A5/A7：单帧快照 + 帧包 ----------
    def _frame(self, name="_poll.png"):
        """截一帧并返回 `Frame`（img + frame_id/ts/hash）。识别器只读它。"""
        self._snap(name)
        return self.last_frame

    def _record_frame(self, frame, phase=None, reason="", **extra):
        """把帧写进帧包（A7 回放素材）。没开帧包时是零操作。"""
        if self.frames is None:
            return None
        return self.frames.record(frame, phase=phase, reason=reason, **extra)

    def _km_loop(self, key, default):
        """keymap.loop 取值（缺失/为空回退 default）。"""
        v = (self.km.get("loop") or {}).get(key)
        return v if v is not None else default

    # ---------- S1 闸门3：禁止区前置拦截（点之前）----------
    def _fresh_img(self, max_age=2.5, name="_poll.png"):
        """拿一帧"够新"的画面：最近一帧没超过 max_age 秒就复用，否则重截。

        闸门3 不能吃掉额外的一次截屏（每决策 1-2s 已经够慢）——绝大多数点击
        前面刚做过一次截图/阶段判定，直接复用即可。
        """
        if (self._last_img is not None
                and (time.time() - self._last_img_ts) <= max_age):
            return self._last_img
        return self._snap(name)

    def _forbidden_screen_name(self, img=None):
        """当前画面是否属于"一律不许点"的禁止画面（AP 回复弹窗/好友申请弹窗）。

        返回画面名或 None。同一帧只算一次（按帧时间戳缓存）。
        """
        if not bool(self.km.get("forbidden_guard_enabled", True)):
            return None
        img = img if img is not None else self._fresh_img()
        if img is None:
            return None
        ts = self._last_img_ts
        if self._g3_screen[0] == ts:
            return self._g3_screen[1]
        name, sc = tap_gate.forbidden_screen(img)
        if name:
            self._log("⚠ 闸门3：当前画面=「%s」(%.3f) —— 该画面一律不点击"
                      % (name, sc))
        self._g3_screen = (ts, name)
        return name

    def _gate3(self, x, y, tag="", img=None):
        """点之前的两道拦截：静态禁区（坐标）+ 禁止画面（上下文）。

        返回拦截原因字符串（`zone:xxx` / `screen:xxx`）或 None。
        **拦截只阻止点击，不改任何状态**——后续由调用方决定是停止还是跳过。
        """
        if not bool(self.km.get("forbidden_guard_enabled", True)):
            return None
        zone = tap_gate.forbidden_hit(x, y, self._forbidden_zones)
        if zone:
            self._log("⚠ 闸门3：%s (%d,%d) 落在 %s → **不点击**"
                      % (tag or "点击", int(x), int(y),
                         tap_gate.describe_zone(zone)))
            self._trace("tap_blocked", x=int(x), y=int(y), tag=tag,
                        block="zone", zone=zone.get("name"),
                        why=zone.get("why"))
            return "zone:%s" % zone.get("name")
        scr = self._forbidden_screen_name(img)
        if scr:
            self._log("⚠ 闸门3：%s (%d,%d) —— 当前是禁止画面「%s」"
                      " → **不点击**（该画面含圣晶石/申请好友入口）"
                      % (tag or "点击", int(x), int(y), scr))
            self._trace("tap_blocked", x=int(x), y=int(y), tag=tag,
                        block="screen", screen=scr)
            return "screen:%s" % scr
        return None

    def _tap(self, x, y, tag="", img=None):
        """**所有点击的唯一入口**（闸门3 在这里生效）。

        返回 True=已注入；否则返回拦截原因字符串（`zone:xxx` / `screen:xxx`）。
        ★调用方必须用 `is True` 判断——字符串是**真值**，`if not self._tap(...)`
        会把"被拦截"当成"已点过"。不变量测试会扫 adb.tap 的调用点。
        """
        block = self._gate3(x, y, tag, img=img)
        if block:
            return block
        if self.shadow:
            self._log("[影子] 不注入 %s (%d,%d)（只记录决策）"
                      % (tag or "点击", int(x), int(y)))
            self._trace("shadow_tap", x=int(x), y=int(y), tag=tag,
                        role=tap_gate.tap_role(x, y, self.km))
            return True
        self.adb.tap(int(x), int(y))
        self._trace("tap", x=int(x), y=int(y), tag=tag,
                    role=tap_gate.tap_role(x, y, self.km))
        return True

    # ---------- S1 闸门1：点击后复检 + 有界重试 ----------
    def _tap_attempts(self, retryable):
        """本次点击允许的尝试次数（不可重试的角色恒为 1）。

        影子模式（A8）恒为 1：它**不注入**，重试只会让"决策序列"多出一条，
        把真跑/影子的逐条对比搞脏。
        """
        if self.shadow or not retryable:
            return 1
        raw = self.km.get("tap_verify_max_attempts", TAP_VERIFY_MAX_ATTEMPTS)
        try:
            n = int(raw)
        except (TypeError, ValueError):
            n = TAP_VERIFY_MAX_ATTEMPTS
        return max(1, min(n, 3))     # 硬上限 3：再多就不是"重试"而是乱点

    def _pre_tap_frame(self, g):
        """点击前留存基线：整帧（给闸门3 复用）+ 点击区 ROI（给生效判定）。"""
        self._gest_roi = None
        img = self._fresh_img(1.5)
        if img is None:
            return None
        x, y = int(g.get("x", 0)), int(g.get("y", 0))
        if x >= 0 and y >= 560:
            x1, y1, x2, y2 = self._gesture_roi(x, y)
            try:
                self._gest_roi = img[y1:y2, x1:x2].copy()
            except Exception:      # noqa: BLE001 - 取证失败不影响点击
                self._gest_roi = None
        return img

    def _judge_tap(self, role, g, expect, pre_img):
        """闸门1 判定一次点击是否生效。返回 (effective, detail)。

        - 攻击键：**阶段**判定（等 `expect`），这是唯一可靠的判据；
        - 技能类：点击区画面变化量（图标变灰/弹窗出现 ≥0.06），只作证据；
        - 其余角色（御主技能带/弹窗项/敌人名牌）：只记变化量，**不判生效**
          （返回 None）——这些位置重复点击可能选中别的对象，不允许重试。
        """
        if role == tap_gate.ROLE_ATTACK and expect:
            tmo = float(self.km.get("tap_verify_timeout_s",
                                    TAP_VERIFY_TIMEOUT_S))
            ph, last = self._wait((expect,), tmo, strict_result=True)
            return (ph == expect), {"expect": expect,
                                    "phase": ph or last,
                                    "kind": "phase"}
        if pre_img is None:
            return None, {"kind": "none"}
        x1, y1, x2, y2 = self._gesture_roi(int(g.get("x", 0)),
                                           int(g.get("y", 0)))
        vframe = self._frame("_poll.png")
        img = vframe.img if vframe is not None else None
        if img is None:
            return None, {"kind": "change", "change": None}
        try:
            sub = img[y1:y2, x1:x2]
            pre = pre_img[y1:y2, x1:x2]
        except Exception:          # noqa: BLE001
            return None, {"kind": "change", "change": None}
        chg = None
        if pre.shape == sub.shape and pre.size:
            import numpy as _np
            dd = _np.abs(sub.astype(_np.int16) - pre.astype(_np.int16)).sum(axis=2)
            chg = float((dd > 60).mean())
        detail = {"kind": "change", "change": None if chg is None
                  else round(chg, 3)}
        if role != tap_gate.ROLE_SKILL:
            return None, detail
        th = float(self.km.get("tap_verify_change_min", TAP_VERIFY_CHANGE_MIN))
        rth = float(self.km.get("tap_verify_change_retry_min",
                                TAP_VERIFY_CHANGE_RETRY_MIN))
        if chg is None:
            return None, detail
        self._record_frame(vframe, reason="tap_verify",
                           role=role, x=int(g.get("x", 0)),
                           y=int(g.get("y", 0)), change=detail["change"])
        if chg >= th:
            return True, detail
        if chg < rth:
            # 确定"什么都没动" → 这一下几乎肯定没被游戏收到，允许重试一次
            return False, detail
        return None, detail

    def _inject_tap_guarded(self, idx, g, img=None):
        """段内 tap/dbltap：过闸门3 后**按记录的手势类型**注入（保留 dbltap 语义）。

        不能用 `_tap`——`_tap` 一律发单击，会把 record 里的双击降级成两下单击
        （FGO 对双击的判定依赖间隔，2026-09-01 起就是 `adb.dbltap` 单条 shell）。
        """
        x, y = int(g.get("x", 0)), int(g.get("y", 0))
        block = self._gate3(x, y, tag="seg#%d" % idx, img=img)
        if block:
            return block
        self._inject_gesture(g)
        # 影子模式不注入：事件名必须是 shadow_tap（写 `tap` 等于在 trace 里撒谎）
        kind = "shadow_tap" if self.shadow else "tap"
        self._trace(kind, x=x, y=y, tag="seg#%d" % idx, type=g.get("type"),
                    role=tap_gate.tap_role(x, y, self.km))
        return True

    def _inject_gesture_guarded(self, idx, g, x0, y0):
        """非 tap 手势（swipe/long_press）注入：同样过闸门3 静态禁区。

        返回 True=已注入；否则返回拦截原因字符串（`zone:xxx` / `screen:xxx`）。
        """
        block = self._gate3(x0, y0, tag="seg#%d:%s" % (idx, g.get("type")))
        if block:
            return block
        self._inject_gesture(g)
        kind = "shadow_gesture" if self.shadow else "gesture"
        self._trace(kind, idx=idx, type=g.get("type"),
                    x=int(x0), y=int(y0))
        return True

    def _play_segment_tap(self, idx, g, exit_hint, verify):
        """段内一次 tap/dbltap：闸门3 → 注入 → 闸门1 复检（有界重试）。

        返回 (ok, why)：ok=False 时 why ∈ {"stop", "tap_not_effective",
        "result", "defeat"} 或闸门3 的 `zone:xxx` / `screen:xxx`。
        """
        x, y = int(g.get("x", 0)), int(g.get("y", 0))
        role = tap_gate.tap_role(x, y, self.km)
        expect = (exit_hint or "card_select") \
            if role == tap_gate.ROLE_ATTACK else None
        retryable = role in (tap_gate.ROLE_ATTACK, tap_gate.ROLE_SKILL)
        verify_on = bool(verify) or role == tap_gate.ROLE_ATTACK
        pre_img = self._pre_tap_frame(g) if verify_on else None
        attempts = self._tap_attempts(retryable)
        settle = float(self.km.get("tap_verify_settle_s", TAP_VERIFY_SETTLE_S))
        backoff = float(self.km.get("tap_retry_backoff_s", TAP_RETRY_BACKOFF_S))
        last_ph = None
        eff = None
        detail = {}
        for attempt in range(1, attempts + 1):
            if self._stopped():
                return False, "stop"
            if attempt > 1:
                # 重试前先复检：可能"晚一拍"就到了（别把第二次点击砸进新界面）
                ph, _ = self._poll(2.0)
                last_ph = ph
                if expect and ph == expect:
                    self._log("  [闸门1] 手势#%d 重试前复检：画面已到 %s → "
                              "不再补点" % (idx, ph))
                    eff = True
                    break
                if ph in ("result", "defeat"):
                    self._log("  [闸门1] 手势#%d 重试前复检：已是终态 %s → "
                              "停止补点" % (idx, ph))
                    return False, ph
                self._sleep(backoff * (attempt - 1))
            ok_inject = self._inject_tap_guarded(
                idx, g, img=pre_img if attempt == 1 else None)
            if ok_inject is not True:
                # 闸门3 拦截：原样把 zone:/screen: 传给上层（便于精确报因）
                return False, ok_inject or "forbidden"
            self._sleep(settle)
            if self.shadow:
                # 影子模式：不注入 → 没有"生效"可言，只记录决策
                self._log("  [影子] 手势#%d (%d,%d) 只记录，不判定生效"
                          % (idx, x, y))
                self._trace("shadow_verify", idx=idx, role=role, x=x, y=y)
                return True, None
            eff, detail = self._judge_tap(role, g, expect, pre_img)
            self._log_tap_evidence(idx, role, x, y, eff, detail, attempt,
                                   attempts)
            if eff is True and attempt > 1:
                # 补点才成功 = 录制里"特效能完 + ~3s 余量"的习惯被吃掉了
                # （演出变长 / 机器负载 / 战斗速度）。这是**时序余量不足**，
                # 不是坐标错——不要因此去加长整段录制间隔（那会拖慢每一段，
                # 而且换个更长的技能照样踩边界）。
                self._log("  [闸门1] 手势#%d 第 %d 次才生效 → 该手势的录制"
                          "间隔余量不足（技能演出 +3s 没够），已兜住；频繁发生"
                          "再考虑重录该段" % (idx, attempt))
            self._trace("tap_verify", idx=idx, role=role, x=x, y=y,
                        attempt=attempt, attempts=attempts,
                        effective=eff, detail=detail)
            if eff is not False:
                # True=已生效；None=不可判定（技能类之外的角色一律不重试）
                break
        else:
            eff = False
        if eff is False:
            if last_ph in ("result", "defeat"):
                return False, last_ph
            self._log("  [闸门1] 手势#%d (%d,%d) 点击 %d 次均未生效 → 停止"
                      "（不无限重试；现场帧已存档）"
                      % (idx, x, y, attempts))
            return False, "tap_not_effective"
        return True, None

    def _log_tap_evidence(self, idx, role, x, y, eff, detail, attempt,
                          attempts):
        """逐手势证据日志（保持 2026-09-04 起的既有格式，追加闸门1 结论）。"""
        kind = (detail or {}).get("kind")
        if kind == "phase":
            note = ("界面已到 %s" % detail.get("phase")
                    if eff else "未到 %s（当前=%s）"
                    % (detail.get("expect"), detail.get("phase")))
            self._log("  [验证] 手势#%d (%d,%d) 后 phase=%s %s%s"
                      % (idx, x, y, detail.get("phase"), note,
                         "" if attempt == 1 else
                         "（第 %d/%d 次点击）" % (attempt, attempts)))
            return
        if kind == "change":
            chg = detail.get("change")
            chgs = "?" if chg is None else "%.3f" % chg
            if eff is True:
                note = "已生效(图标变化)"
            elif eff is False:
                note = "无明显变化(未生效)"
            else:
                note = "仅记录(该位置不重试)"
            self._log("  [验证] 手势#%d (%d,%d) 后 %s 点击区变化=%s %s"
                      % (idx, x, y, role, chgs, note))
            return
        if role == tap_gate.ROLE_ATTACK:
            self._log("  [验证] 手势#%d (%d,%d) 攻击：等待 %s"
                      % (idx, x, y, detail.get("expect")))

    def _tap_attack_verified(self, x, y, expect="card_select", tag="attack"):
        """攻击键点击 + 闸门1 复检/重试（play_cards 的 needs_attack 用）。

        返回 (state, ph)：state ∈ {"ok", "forbidden", "ineffective",
        "stop", "result", "defeat"}；ph 为最后一次见到的阶段。
        """
        attempts = self._tap_attempts(True)
        settle = float(self.km.get("tap_verify_settle_s", TAP_VERIFY_SETTLE_S))
        backoff = float(self.km.get("tap_retry_backoff_s", TAP_RETRY_BACKOFF_S))
        tmo = float(self.km.get("tap_verify_timeout_s", TAP_VERIFY_TIMEOUT_S))
        ph = None
        for attempt in range(1, attempts + 1):
            if self._stopped():
                return "stop", ph
            if attempt > 1:
                ph, _ = self._poll(2.0)
                if ph == expect:
                    self._log("[闸门1] 攻击重试前复检：画面已到 %s → 不再补点"
                              % ph)
                    return "ok", ph
                if ph in ("result", "defeat"):
                    return ph, ph
                self._sleep(backoff * (attempt - 1))
            block = self._tap(x, y, tag="%s#%d" % (tag, attempt))
            if block is not True:
                return "forbidden", block
            if self.shadow:
                self._log("[影子] 攻击键只记录，不等待 %s" % expect)
                self._trace("shadow_verify", role=tap_gate.ROLE_ATTACK,
                            x=int(x), y=int(y), expect=expect)
                return "ok", None
            self._sleep(settle)
            ph, last = self._wait((expect,), tmo, strict_result=True)
            if ph != expect:
                ph = ph or last
                self._log("[闸门1] 攻击点击后未进入 %s（当前=%s，第 %d/%d 次）"
                          % (expect, ph, attempt, attempts))
                self._trace("tap_verify", role=tap_gate.ROLE_ATTACK,
                            x=int(x), y=int(y), attempt=attempt,
                            attempts=attempts, effective=False,
                            expect=expect, phase=ph)
                continue
            self._trace("tap_verify", role=tap_gate.ROLE_ATTACK,
                        x=int(x), y=int(y), attempt=attempt,
                        attempts=attempts, effective=True,
                        expect=expect, phase=ph)
            return "ok", ph
        return "ineffective", ph

    def _poll(self, timeout_s, allow_probe=False):
        """轮询阶段。返回 (phase, img)；popup 自动 BACK；终态立即返回。
        allow_probe=True（仅出卡后/最终结算等待）：overlay 帧做"试探点击"——
        按**出卡后时间点表**（C13，2026-09-06 用户方案：30s/60s/90s 各一组）
        执行：每组点两次、间隔 2s（PROBE_DOUBLE_GAP_S），留足宝具演出时间；
        每时间点恰好一组（防死循环/AP 弹窗误触发），遇非 overlay 帧计数复位。
        **画面连续两拍确认进入明确阶段（非 overlay/other 的终态/下一阶段）→
        取消剩余全部试探点击**（用户 2026-09-06 意见：确定进入下个阶段就取消
        点击，避免画蛇添足误触后续流程）。旧实现（静默 45s 后连点 ≤3 拍）在
        演出长/结算额外面板晚出现时全砸在演出期——用户反馈结算画面因图像不符
        循环仍中断，改时间点表 + 双次点击 + 阶段确认取消。"""
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self._stopped():
                return None, None
            img = self._snap("_poll.png")
            if img is None:
                time.sleep(POLL_SLEEP)
                continue
            ph, feat = self.phase_fn(img)
            self.state_cb({"phase": ph, "feat": feat, "turn": self.turn})
            # A7：阶段**切换**才记帧（一局 5 分钟若每拍都记会几百帧 100MB）。
            if self.frames is not None and ph != self._rec_phase:
                self._rec_phase = ph
                self._record_frame(self.last_frame, phase=ph, reason="phase")
            # C14：不再有"战斗结束信号提前解除"——result/bond_up 假阳性（演出
            # 白屏/动画帧）一拍即解锁会把试探点击砸在演出期；真 result（结构
            # 命中确认后）由 _wait 返回 → play_cards/run 终止序列（B），无需
            # 提前解除时间点表。bond_up 由下方模板分支精确处理。
            # 明确阶段连续两拍确认 → 取消剩余全部试探点击（用户 2026-09-06：
            # 确定进入下个阶段就取消点击）。overlay/other 不参与取消判定
            # （其他=未分类过渡帧，overlay=仍待试探）；bond_up 由上面模板分支
            # 精确处理，不取消。
            if (allow_probe and not self._probe_cancelled
                    and ph not in ("overlay", "other", "bond_up")):
                if getattr(self, "_clear_ph", None) == ph:
                    self._probe_cancelled = True
                    self._log("画面连续两拍确认 %s（确定进入下一阶段）→ "
                              "取消剩余试探点击" % ph)
                else:
                    self._clear_ph = ph
            elif allow_probe and ph in ("overlay", "other"):
                self._clear_ph = None
            if ph == "bond_up":
                # C11（2026-09-05 月光关现场）：羁绊等级提升面板=全屏模态弹窗，
                # 点击任意处继续（画面自带"请点击游戏界面"提示；面板帧为当前
                # "战斗结果"页+横幅叠加，整体 classify 旧判 overlay）。不 BACK
                # （模态弹窗 BACK 行为未验证），按用户方案点屏幕中部。
                bx, by = self._km_loop("bond_up_tap", BOND_UP_TAP)
                self._log("羁绊等级提升面板（点击任意处继续）→ 点击 (%d,%d)"
                          % (int(bx), int(by)))
                self._tap(int(bx), int(by), tag="bond_up", img=img)
                time.sleep(1.2)
                continue
            if ph == "overlay":
                # B7（2026-09-05）：overlay=通用暗屏弹窗（含 AP 弹窗帧实测
                # classify 落 overlay）。铁律：不自动 BACK（只在 popup/明确阶段
                # 安全），但打日志明示，避免 _wait 静默烧满超时（诊断黑洞）。
                if not getattr(self, "_overlay_logged", False):
                    self._overlay_logged = True
                    self._log("overlay（暗屏弹窗/AP 弹窗等）：不自动处理，"
                              "等待画面恢复或人工接管（超时后将打印最后阶段）")
                # 试探点击仅限结算期（allow_probe）+ 时间点表已到且未消耗；
                # 每组点两次（间隔 PROBE_DOUBLE_GAP_S）；点后继续轮询。
                if allow_probe:
                    due, wait_s = self._probe_due()
                    if due is not None:
                        tx, ty = self._km_loop("overlay_probe_tap",
                                               OVERLAY_PROBE_TAP)
                        self._log("overlay 试探点击（时间点 %s，%d/%d）(%d,%d) "
                                  "×2（间隔 %.0fs）（结算额外面板可跳过；战斗画面"
                                  "中部无按钮=无影响）"
                                  % (due, len(self._probe_used) + 1,
                                     len(self._probe_times), int(tx), int(ty),
                                     PROBE_DOUBLE_GAP_S))
                        # 闸门3：试探点击也要过禁区（AP 弹窗就是 overlay 帧的
                        # 高频来源，而圣晶石行就在那画面上——宁可不点）。
                        if self._tap(int(tx), int(ty), tag="overlay_probe",
                                     img=img) is not True:
                            self._log("闸门3：overlay 试探点击被拦 → 本拍不点")
                        else:
                            time.sleep(PROBE_DOUBLE_GAP_S)
                            self._tap(int(tx), int(ty), tag="overlay_probe",
                                      img=img)
                        self._probe_used.add(due)
                        time.sleep(1.2)
                        continue
                    # 未到时间点/已全部用完/已取消：不点击，仅打一次日志
                    if not getattr(self, "_probe_silent_logged", False):
                        self._probe_silent_logged = True
                        if self._probe_cancelled:
                            self._log("overlay 试探点击已取消（画面已确认进入"
                                      "下一阶段）→ 本拍不点击")
                        elif wait_s is None:
                            self._log("overlay 试探点击已全部用完（%d 个时间点）"
                                      "→ 本拍不点击，只等待"
                                      % len(self._probe_times))
                        else:
                            self._log("overlay 试探点击未到时间点（%.0fs 后）→ "
                                      "本拍不点击（留足宝具演出时间）" % wait_s)
                return ph, img
            self._overlay_logged = False
            if ph == "popup":
                self._log("popup 弹窗 → BACK 关闭")
                self.adb.keyevent(BACK_KEY)
                time.sleep(1.0)
                continue
            return ph, img
        return None, None

    def _probe_due(self):
        """C13：出卡后 overlay 试探点击时间点判定。
        返回 (due_index_or_None, wait_s_or_None)：
        - due_index：当前应消耗的时间点索引（= 最早未用且已到期的时间点）；
        - wait_s：距下一个时间点的剩余秒数（无可用且未耗尽时；耗尽/取消为 None）。
        画面已确认进入下一阶段（_probe_cancelled）→ 全部取消（不再返回 due）。
        C14：无"提前解除"（见 __init__ 注释）。"""
        if self._probe_cancelled:
            return None, None
        now = time.time()
        if self._probe_t0 <= 0.0:
            # 未出卡（计划无 cards 步 / 桩）：视为全部时间点已到期
            # （仅最终结算等待会走到，与原"默认立即允许"行为兼容）
            for i in range(len(self._probe_times)):
                if i not in self._probe_used:
                    return i, None
            return None, None
        for i, t in enumerate(self._probe_times):
            if i in self._probe_used:
                continue
            if now >= self._probe_t0 + t:
                return i, None
            return None, max(0.0, self._probe_t0 + t - now)
        return None, None

    def _terminal_confirmed(self, ph, strict_result=False):
        """终态确认（2026-09-02 两场现场校准）：
        - result 有两条判据：A) 结构模板（'战斗结果'页 banner=0.987/胜利页，
          白闪 banner≤0.354）；B) bright 兜底（白色'报酬'页 21:54 现场 bright=1.0、
          结构分=0）→ 需连续 4 拍 result 且两组帧对都静止（白闪 0.027-0.941 被拒）。
        - strict_result=True（C14，2026-09-06 第十八轮·补）：出卡后的演出等待
          （play_cards AFTER_CARDS_TIMEOUT 等）里 result **必须结构命中**
          （victory/banner 模板）才承认——诺亚方舟 T1 双宝具演出长，14:58 现场
          （loop_20260906_144120/battle_05）演出白屏（bright 0.897~1.0、banner≈0.2）
          整体判 result 且纯白帧间恰好静止（frames_differ<0.02）→ 旧确认把
          "演出=战斗结束"误判 → play_cards 提前返回 result → run() 继续序列 3/3
          等 command/card_select 20s 超时 rc=6。结构要求把"演出白屏"档在终态外；
          最终结算等待（run FINAL_RESULT_TIMEOUT）仍用宽松双静止兜底（白色报酬页
          无结构，bright=1.0 是唯一线索）。
        - defeat/target_select：classify 本身已用模板 → 双拍 + 画面静止即可。"""
        ph2, img2 = self._poll(2.0)
        if ph2 != ph or img2 is None:
            return False
        self._sleep(TERMINAL_CONFIRM_S)
        ph3, img3 = self._poll(2.0)
        if ph3 != ph or img3 is None:
            return False
        if ph == "result":
            cfg = pd.PhaseConfig()
            if (pd._victory_score(img3, cfg) >= cfg.victory_tpl_score
                    or pd._result_banner_score(img3, cfg)
                    >= cfg.result_banner_score):
                return True          # 结构命中：'战斗结果/胜利'页（静止与否都算）
            if strict_result:
                self._log("终态 result 结构未命中（strict_result：疑似演出白屏）→ "
                          "继续等待演出结束")
                return False
            self._log("终态 result 结构未命中（疑似 bright 兜底/演出白闪）→ 双静止复核")
            self._sleep(TERMINAL_CONFIRM_S)
            ph4, img4 = self._poll(2.0)
            if ph4 != ph or img4 is None:
                return False
            ok = (pd.frames_differ(img2, img3) < TERMINAL_STABLE_FRAC
                  and pd.frames_differ(img3, img4) < TERMINAL_STABLE_FRAC)
            if not ok:
                self._log("终态 result 画面仍变化(疑似演出动画) → 继续等待")
            return ok
        d = pd.frames_differ(img2, img3)
        if d >= TERMINAL_STABLE_FRAC:
            self._log("终态 %s 画面仍变化(%.3f≥%.2f，疑似演出动画) → 继续等待"
                      % (ph, d, TERMINAL_STABLE_FRAC))
            return False
        return True

    def _overlay_as_cardsel(self, img):
        """D1（2026-09-06 第十七轮，C12 兜底）：overlay 帧卡桶强证据复核。
        背景：出卡界面亮度域（本关实测 0.162-0.167）与 overlay 带 [0.16,0.25]
        结构性重叠，classify 曾把诺亚关出卡界面整帧判 overlay（08:43 实机
        battle_09 段退出校验 40s 空烧 → rc=2）。M1 已在 classify 加同款守卫，
        本函数是第二道保险：等待 card_select 的路径若见到 overlay 帧且卡桶
        证据 ≥card_bucket_need（≥4 桶 ≥3000），视为出卡界面。
        返回 True = 实质是出卡界面。"""
        if img is None:
            return False
        cfg = pd.PhaseConfig()
        feat = pd.features(img, cfg)
        strong = sum(1 for c in feat["card_bucket_counts"]
                     if c >= cfg.card_bucket_min_px)
        return bool(strong >= cfg.card_bucket_need)

    # ---------- 技能目标选择「请选择对象」（2026-11-08） ----------
    def _select_target_score(self, img):
        """「请选择对象」模态判据（默认走 phase_detect；单测可注入）。"""
        fn = getattr(self, "select_target_score_fn", None)
        try:
            if fn is not None:
                return float(fn(img))
            return float(pd.select_target_score(img))
        except Exception as e:                              # noqa: BLE001
            self._log("选择对象判据失败: %r（按未出现处理）" % e)
            return 0.0

    # ---------- 换人面板（2026-12-13） ----------
    def _order_change_score(self, img):
        """换人面板（前后排选择框）判据（默认走 phase_detect；单测可注入）。"""
        fn = getattr(self, "order_change_score_fn", None)
        try:
            if fn is not None:
                return float(fn(img))
            return float(pd.order_change_score(img))
        except Exception as e:                              # noqa: BLE001
            self._log("换人面板判据失败: %r（按未出现处理）" % e)
            return 0.0

    def _wait_order_change_panel(self, timeout_s):
        """等换人面板出现：返回 (score, img)；超时返回 (最后分数, None)。"""
        th = float(pd.PhaseConfig().order_change_tpl_score)
        deadline = time.time() + timeout_s
        best = 0.0
        img = None
        while True:
            f = self._frame("_swap_panel.png")
            img = getattr(f, "img", None) if f is not None else None
            if img is not None:
                best = self._order_change_score(img)
                if best >= th:
                    return best, img
            if time.time() > deadline or self._stopped():
                return best, None
            self._sleep(SWAP_PANEL_POLL_S)

    def _wait_order_change_panel_gone(self, timeout_s):
        """等换人面板消失：返回 (score, img)；消失时 score 已低于阈值。

        超时返回 (最后分数, None) —— 调用方据此判断"面板还挂着"。
        """
        th = float(pd.PhaseConfig().order_change_tpl_score)
        deadline = time.time() + timeout_s
        best = 1.0
        img = None
        while True:
            f = self._frame("_swap_panel_gone.png")
            img = getattr(f, "img", None) if f is not None else None
            if img is not None:
                best = self._order_change_score(img)
                if best < th:
                    return best, img
            if time.time() > deadline or self._stopped():
                return best, None
            self._sleep(SWAP_PANEL_POLL_S)

    def _resolve_skill_target(self, atom, img):
        """技能点完 → 若弹出「请选择对象」，点 `atom['target']` 指定的从者槽。

        返回 (ok, reason)。**铁律**：只有模态判据命中才点立绘。模态没出现时
        那几个坐标上是**战斗中的从者立绘**，点中会弹「宝具详细」把整回合卡死
        （2026-11-08 15:20 现场，白花 7 AP）。

        实测（2026-11-08）：御主技能 3 = 要求选一名己方；点完模态立即关闭，
        画面回 command。
        """
        need = atom.get("target")
        if not self.live:
            if need:
                self._log("[DRY] 目标选择 slot=%s（不注入）" % (need,))
            return True, None
        slots = (self.km.get("select_target") or {}).get("slots") or {}
        pos = slots.get(str(need)) if need else None
        if need and not pos:
            self._log("select_target 槽位 %r 未标定（keymap.select_target.slots）"
                      "→ 不点（fail-closed）" % (need,))
            return False, "select_target_not_calibrated"
        th = float(pd.PhaseConfig().select_target_tpl_score)
        self._sleep(float(self.km.get("select_target_settle_s",
                                      SELECT_TARGET_SETTLE_S)))
        f = self._frame("_select_target.png")
        cur = getattr(f, "img", None) if f is not None else None
        if cur is None:
            return False, "screencap"
        sc = self._select_target_score(cur)
        if sc < th:
            if need:
                self._log("技能点完后未见「请选择对象」（模板分=%.3f < %.2f）→ "
                          "该技能这次不需要选目标，继续" % (sc, th))
            return True, None
        # ★2026-11-08 防呆：计划里**没写** target 却弹出了模态 → 立刻点名停手。
        #   旧行为是让模态悬着，直到下一个原子等 command 超时（~90s）才报一句
        #   含糊的 tap_not_effective/other——今天两次（御主技3、夏洛特技3）
        #   都是这么绕进去的。
        if not need:
            self._log("技能弹出了「请选择对象」（模板分=%.3f），但计划里没有 "
                      "target（从者%s技能%s）→ 停止：先确认该选谁，"
                      "再在模板里补 target"
                      % (sc, atom.get("servant", "?"), atom.get("skill", "?")))
            return False, "select_target_unexpected"
        self._log("检测到「请选择对象」（模板分=%.3f）→ 点从者槽 %s"
                  % (sc, need))
        for attempt in (1, 2):
            via = self._tap(int(pos[0]), int(pos[1]),
                            tag="target:%s" % (need,), img=cur)
            if via is not True:
                return False, via
            self._trace("select_target", slot=need,
                        x=int(pos[0]), y=int(pos[1]), attempt=attempt)
            self._sleep(float(self.km.get("select_target_tap_settle_s",
                                          SELECT_TARGET_TAP_SETTLE_S)))
            f2 = self._frame("_select_target_after.png")
            nxt = getattr(f2, "img", None) if f2 is not None else None
            if nxt is None:
                return False, "screencap"
            sc2 = self._select_target_score(nxt)
            if sc2 < th:
                self._log("「请选择对象」已关闭（模板分 %.3f → %.3f）"
                          % (sc, sc2))
                return True, None
            self._log("点目标后模态仍在（第 %d 次，模板分=%.3f）→ 重试"
                      % (attempt, sc2))
            cur = nxt
        return False, "select_target_failed"

    def _cardsel_phase(self, img):
        """对**已抓到的那张帧**判相位（只回答"扇形待机 还是 平铺选卡"）。

        2026-11-08：新 UI 把出卡拆成两步（command 扇形 → 点攻击 → card_select
        平铺），两步在分类器里是两个相位，但 `_wait(("command","card_select"))`
        可能被飞入期的**一拍** card_select 骗过去，静置后画面已回到扇形。
        所以出卡流程在「读手牌之前」必须对同一帧再判一次。

        不复用 `self.phase_fn`（那会消耗轮询帧序、也会掩盖脚本化测试的意图）；
        默认直接调 `pd.classify`，单测可用 `runner.cardsel_phase_fn` 注入。
        异常一律返回 None（= 判不出，调用方按原逻辑继续，不新增动作）。
        """
        fn = getattr(self, "cardsel_phase_fn", None)
        try:
            if fn is not None:
                return fn(img)
            return pd.classify(img)[0]
        except Exception as e:                              # noqa: BLE001
            self._log("出卡相位复检失败: %r（按未知处理，不改流程）" % e)
            return None

    def _wait(self, wants, timeout_s, stable_command=False, allow_probe=False,
              strict_result=False):
        """等待 phase ∈ wants；终态 result/defeat/target_select 需画面稳定确认
        （防战斗演出白闪误判，2026-09-02 21:56 现场）。
        strict_result=True（C14）：result 必须**结构命中**（victory/banner 模板）
        才承认终态——出卡后演出等待专用（诺亚 14:58 演出白屏被误判战斗结束）；
        最终结算等待保持宽松（白色报酬页无结构，bright 兜底+双静止是唯一线索）。
        stable_command=True 时：command 需**连续 command_confirm_polls(默认4) 拍**
        都是 command 才放行（2026-09-04：待机 command 界面本身每帧变化 0.1+（从者
        立绘/敌人特效），像素静止判据不可用；回合结束/敌方行动演出期 classify 在
        command↔other 间抖动——连续 N 拍 command 才视为真就绪，多等 ~3-5s）。
        allow_probe=True（仅出卡后/最终结算等待）：overlay 帧探索点击
        （见 _poll；战斗期等待一律 False，绝不盲点）。
        wants 含 card_select 时叠加 D1 兜底：overlay 帧卡桶证据强 → 按 card_select
        处理（M1 修复的第二道保险，防阈值再漂移）。
        返回 (phase, None)；超时/停止 → (None, last_ph)，调用方用 last_ph 打印
        最后阶段（I1，2026-09-06：原返回 (None,None) 使失败日志只能显示 None，
        误导排查——08:43 现场"期望 card_select 得到 None"实际是 overlay）。"""
        deadline = time.time() + timeout_s
        last_ph = None
        cmd_consec = 0
        cmd_need = int(self.km.get("command_confirm_polls", COMMAND_CONFIRM_POLLS))
        while True:
            if time.time() > deadline:
                self._log("等待 %s 超时；最后阶段=%s" % (wants, last_ph))
                return None, last_ph
            if self._stopped():
                return None, last_ph
            ph, img = self._poll(2.0, allow_probe=allow_probe)
            if ph is None:
                continue
            last_ph = ph
            # D1：等待出卡界面时，overlay 帧做卡桶复核（分类器亮度带误判的兜底）
            if (ph == "overlay" and "card_select" in wants
                    and self._overlay_as_cardsel(img)):
                cfg = pd.PhaseConfig()
                strong = sum(1 for c in pd.features(img, cfg)["card_bucket_counts"]
                             if c >= cfg.card_bucket_min_px)
                self._log("overlay 帧卡桶证据强（%d/%d 桶）→ 按出卡界面处理（D1 兜底）"
                          % (strong, cfg.card_buckets))
                ph = "card_select"
            if ph in ("result", "defeat", "target_select"):
                if self._terminal_confirmed(ph, strict_result=strict_result):
                    return ph, None
                continue
            if ph == "command" and stable_command and "command" in wants:
                cmd_consec += 1
                if cmd_consec >= cmd_need:
                    self._log("command 连续 %d 拍确认（回合结束/敌方行动演出已结束）"
                              % cmd_need)
                    return ph, None
                self._log("command 已见 %d/%d 拍（连续确认，防回合结束/敌方行动"
                          "演出假阳性）" % (cmd_consec, cmd_need))
                continue
            cmd_consec = 0
            if ph in wants:
                return ph, None

    # ---------- 固定段 ----------
    def play_segment(self, seg):
        entry = "command"
        ph, last = self._wait((entry,), SEGMENT_ENTRY_TIMEOUT,
                              stable_command=True, strict_result=True)
        if ph != entry:
            self._log("段启动失败：需要 command，得到 %s → 停止(不重试)"
                      % (ph or last))
            return False, (ph or last)
        self._log("段 %s 启动（command 稳定确认）" % seg.get("name", "?"))
        # 段首缓冲（2026-09-03 第7轮）：command 确认→首个手势之间补回一个小延时。
        # 背景：07:20 实机入场动画帧被误判 command 后，段首第一个技能点击（t=0，0ms
        # 延时注入）在入场期丢失；且记录前导空闲被 import 重基丢弃。结构模板双条件
        # 已挡误判；此处缓冲兜住"UI 刚出现瞬间输入未激活"的边界。
        settle = float(self.km.get("segment_entry_settle_s",
                                   SEGMENT_ENTRY_SETTLE_S))
        if settle > 0:
            self._log("段首缓冲 %.1fs（command 确认→首个手势）" % settle)
            self._sleep(settle)
        gs = seg.get("gestures", [])
        exit_hint = seg.get("exit_hint", "card_select")
        # 段内逐手势回读取证（2026-09-04，keymap segment_verify_each_gesture 可关）：
        # 每个 tap/dbltap 注入后截图回读 → 点击区画面变化量（技能图标不变≈未生效）
        # + 当前 phase（攻击后应转 card_select）。排查"只释放了 abc"类问题必备。
        # 2026-11-07 闸门1：攻击键额外做**阶段**复检 + 有界重试（见 tap_gate）；
        # 这一步与 verify 开关无关，实跑必开。
        verify = bool(self.km.get("segment_verify_each_gesture", True)) and self.live
        prev_end = None
        for i, g in enumerate(gs, 1):
            if self._stopped():
                return False, "stop"
            if "t_ms" not in g:
                # C2：record_store 被手工编辑/污染时不得 KeyError 崩溃
                self._log("  [警告] 手势#%d 缺 t_ms（数据异常）→ 跳过本手势"
                          % i)
                continue
            t_ms = int(g["t_ms"])
            if prev_end is not None:
                gap = max(MIN_GAP_MS, t_ms - prev_end)
                self._sleep(gap / 1000.0)
            if g.get("type") == "swipe":
                dur = int(g.get("ms", 200))
            else:
                dur = int(g.get("dur_ms", 60))
            prev_end = t_ms + dur
            if g.get("type") in ("tap", "dbltap"):
                ok, why = self._play_segment_tap(i, g, exit_hint, verify)
                if not ok:
                    return False, why
            else:
                # swipe/long_press：闸门3 静态禁区也管（起点即落点，长按同点）
                x0 = g.get("x", g.get("x1", 0))
                y0 = g.get("y", g.get("y1", 0))
                if not self._inject_gesture_guarded(i, g, x0, y0):
                    return False, "forbidden"
        self._log("段 %s 手势回放完成（%d 个）" % (seg.get("name"), len(gs)))
        if not self.live:
            # 演练(dry)不注入点击 → 游戏画面不会自己推进，退出校验必然超时。
            # 演练只做"计划排练"（手势/时机/坐标），直接放行（2026-09-04）。
            self._log("[DRY] 跳过段退出校验（dry 不注入点击，画面无法推进）")
            return True, seg.get("exit_hint", "card_select")
        ph2, last = self._wait((exit_hint,), SEGMENT_EXIT_TIMEOUT,
                               strict_result=True)
        if ph2 == exit_hint:
            self._log("段 %s 退出确认：%s" % (seg.get("name"), ph2))
            return True, ph2
        # I1（2026-09-06）：失败原因数据化——区分"攻击未触发"与"画面被误判"。
        # 08:43 诺亚现场：段尾攻击已生效（与成功场次同一 record 段尾），画面已是
        # 出卡界面（卡桶 6/6 全过）却被 classify 亮度带误判 overlay → 40s 空烧。
        # 卡桶证据强 = 攻击已生效、画面实为出卡界面（C12/D1 已修，此处保底打印）。
        tail = ",".join("%d,%d" % (g.get("x", 0), g.get("y", 0))
                        for g in gs[-1:]
                        if g.get("type") in ("tap", "dbltap"))
        got = ph2 or last
        cfg = pd.PhaseConfig()
        if ph2 is None:
            self._log("段 %s 退出校验超时：期望 %s，最后阶段=%s"
                      % (seg.get("name"), exit_hint, got))
        else:
            self._log("段 %s 退出校验失败：期望 %s 得到 %s"
                      % (seg.get("name"), exit_hint, got))
        if got == "overlay":
            img = self._snap("_poll.png")
            if img is not None:
                feat = pd.features(img, cfg)
                strong = sum(1 for c in feat["card_bucket_counts"]
                             if c >= cfg.card_bucket_min_px)
                self._log("  段尾=攻击(%s)；最后阶段=overlay（bright=%.3f, "
                          "attack_px=%d, 卡桶 %d/%d 桶≥%d%s）——卡桶证据强则攻击"
                          "已生效、画面实为出卡界面（C12 亮度带误判，已修复）"
                          % (tail, feat["bright_frac"], feat["attack_px"],
                             strong, cfg.card_buckets, cfg.card_bucket_min_px,
                             "← 疑似误判" if strong >= cfg.card_bucket_need
                             else ""))
            else:
                self._log("  段尾=攻击(%s)；最后阶段=overlay（截图失败，"
                          "无法复核卡桶证据）" % tail)
        else:
            self._log("  段尾=攻击(%s)未触发或被演出期吞掉；检查段尾攻击坐标与 "
                      "keymap attack(%d,%d)" % (tail, cfg.attack_center[0],
                                                cfg.attack_center[1]))
        return False, got

    def _gesture_roi(self, x, y):
        """tap/dbltap 点击点周边 ROI（100x100，防越界）。"""
        x1, y1 = max(0, int(x) - 50), max(0, int(y) - 50)
        x2, y2 = min(1600, int(x) + 50), min(900, int(y) + 50)
        return x1, y1, x2, y2

    def _np_ready(self, img):
        """宝具位检测（测试可打桩）。v5：关卡级 np_slots（quest_config），
        缺失回退 keymap.json（np_slots_at 内置）。
        2026-09-05 娄希三宝具：金色像素法在该关失效（背景金币 351 假阳性 /
        cut-in 形态 np 卡 gold=123 漏检）→ quest.json 可配 np_template（模板
        裁剪+滑窗匹配），金色 OR 模板任一命中即就绪。"""
        qc = self.qcfg or {}
        npc = qc.get("np_slots") or {}
        slots = (npc.get("slots") if isinstance(npc.get("slots"), dict)
                 and npc["slots"] else None)
        if slots:
            out = pd.np_slots_at(
                img, slots=slots,
                box=npc.get("box") or [90, 110],
                gold_min=npc.get("gold_min") or 800,
                pale_min=npc.get("pale_min") or 6000,
                # 2026-09-14：gold 需 pale 辅证（None → keymap/常量 3000）
                pale_corr_min=npc.get("pale_corr_min"))
        else:
            out = pd.np_slots_at(img)
        # 模板分支：金色检测对该关失效时按 np_template 兜底
        tpl_cfg = qc.get("np_template") or {}
        ts = tpl_cfg.get("slots") or {}
        if isinstance(ts, dict) and ts:
            pad = int(tpl_cfg.get("pad", 150))
            min_score = float(tpl_cfg.get("min_score", 0.5))
            for nid, f in ts.items():
                if any(r["id"] == nid for r in out):
                    continue
                tp = os.path.join(self.quest_dir, f)
                pos = slots.get(nid) if slots else None
                if not pos or not os.path.exists(tp):
                    continue
                try:
                    tpl = pd.load_frame(tp)
                    sc = pd.np_tpl_score(img, pos[0], pos[1], tpl, pad)
                except Exception:
                    continue
                if sc >= min_score:
                    out.append({"id": nid, "x": int(pos[0]), "y": int(pos[1]),
                                "gold": 0, "tpl": round(sc, 3)})
        return out

    def _inject_gesture(self, g):
        t = g["type"]
        if self.shadow:
            # 事件由调用方（guarded 包装）统一写，避免一个动作两条 trace
            self._log("[影子] 不注入手势 %s (%s,%s)（只记录决策）"
                      % (t, g.get("x", g.get("x1")), g.get("y", g.get("y1"))))
            return
        if t in ("tap", "dbltap"):
            if t == "dbltap":
                # 用单条 shell 双击（间隔≈记录时长一半，~150ms）——旧实现是两次
                # 独立 adb 进程（间隔 300-500ms），FGO 可能把第二击当作新点击。
                gap = max(120, int(g.get("dur_ms", 300)) // 2)
                self.adb.dbltap(g["x"], g["y"], gap_ms=gap)
            else:
                self.adb.tap(g["x"], g["y"])
        elif t == "swipe":
            self.adb.swipe(g["x1"], g["y1"], g["x2"], g["y2"],
                           int(g.get("ms", 200)))
        elif t == "long_press":
            # input tap 无时长语义 → 用同点 swipe 模拟长按
            self.adb.swipe(g["x"], g["y"], g["x"], g["y"],
                           max(500, int(g.get("dur_ms", 600))))
        else:
            self._log("未知手势类型 %s，跳过" % t)

    # ---------- 出卡 ----------
    def _card_retry_enabled(self):
        """P1-1：出卡卡死的纠正开关（keymap 顶层 card_retry_on_stuck 可关）。"""
        return bool(self.km.get("card_retry_on_stuck", CARD_RETRY_ON_STUCK))

    def _retry_missing_cards(self, hand, picks, r, np_ready):
        """P1-1（2026-09-14）：`still_card_select` 的一次有界纠正。

        背景（骑冠诺亚 4 次 rc=6 现场）：宝具位金色假阳性 → 第 3 下点在常驻
        金色 UI（敌方名牌）上=空点 → 实际只选到 2 张 → 游戏停在选卡。日志里
        "出卡解析 3 个目标/点击 3 次" 看着正常，`missing=any` 保底因"np 有目标"
        而永不触发（见 strategy.resolve），所以必须在这一层补救。

        做法：把 np 一律视为未就绪、把所有 `missing=stop/skip` 放宽为 any →
        重解析出"纯手牌 3 张"，**只补点首遍没点过的槽**（不重复点已选卡，避免
        反选）；每补一张立刻轮询，离开选卡即成功；最多补 CARD_RETRY_MAX_EXTRA 张。
        安全边界：只在 card_select 界面点手牌，不碰 BACK/宝具位/资源。

        返回：离开选卡时看到的阶段字符串（如 command/result）；仍卡住或放弃 → None。"""
        max_extra = int(self.km.get("card_retry_max_extra", CARD_RETRY_MAX_EXTRA))
        clicked = {s["slot"] for s in r["slots"] if s.get("kind") == "card"}
        retry_picks = []
        for p in picks:
            p2 = dict(p)
            if p2.get("role") == "np":
                p2["role"] = "any"
                p2.pop("np", None)
            if p2.get("missing") in ("stop", "skip"):
                p2["missing"] = "any"
            retry_picks.append(p2)
        self._log("出卡后仍停在选卡 → 触发一次有界纠正（np 视为未就绪、"
                  "stop/skip 放宽为 any，重解析纯手牌；最多补 %d 张）" % max_extra)
        img2 = self._snap("_hand_retry.png")
        if img2 is None:
            self._log("纠正重解析：截图失败 → 放弃纠正")
            return None
        try:
            from card_find import find_cards
            cards2 = find_cards(img2, quest=self.quest)
        except Exception as e:
            self._log("纠正重解析：手牌检测失败 %r → 放弃纠正" % e)
            return None
        hand2 = build_hand(cards2)
        r2 = resolve(hand2, retry_picks, np_ready=[])
        extra = [s for s in r2["slots"]
                 if s.get("kind") == "card" and s["slot"] not in clicked]
        if not extra:
            self._log("纠正重解析：没有可补的新卡槽（首遍已点 %s）→ 放弃纠正"
                      % sorted(clicked))
            return None
        self._log("纠正重解析：首遍已点手牌 %s，补点候选 %s"
                  % (sorted(clicked), [s["slot"] for s in extra]))
        for s in extra[:max_extra]:
            if self._stopped():
                return None
            card = next((c for c in hand2 if c["slot"] == s["slot"]), None)
            if card is None:
                continue
            self._log("纠正补点卡槽 %d (%s-%s) (%d,%d)"
                      % (card["slot"], card["color"],
                         card["emblem_id"] or "-", card["cx"], card["cy"]))
            if self._tap(card["cx"], card["cy"],
                         tag="retry_card:%d" % card["slot"]) is not True:
                self._log("闸门3：纠正补点被拦截 → 放弃纠正（不继续点）")
                return None
            self._sleep(0.45)
            t1 = time.time()
            while time.time() - t1 < CARD_RETRY_POLL_S:
                if self._stopped():
                    return None
                ph5, _ = self._poll(2.0, allow_probe=True)
                if ph5 is None:
                    continue
                if ph5 == "target_select":
                    return None
                if ph5 != "card_select":
                    self._log("纠正补点后已离开选卡界面（%s）" % ph5)
                    return ph5
        self._log("纠正补点后仍在选卡界面 → 放弃纠正")
        return None

    def _slot_center(self, slot):
        """槽号(1..5) → keymap 标定的卡面中心 (x, y)；无配置返回 None。

        只用于**核对**（闸门2），不参与点击坐标的决定——真实点击坐标仍取
        `card_find` 的检测值，这样既保留了检测的鲁棒性，又能发现"检测跑偏"。
        """
        try:
            layout = (self.km.get("card_slots_layout") or {}).get("cards") or []
            idx = int(slot) - 1
            if 0 <= idx < len(layout):
                return int(layout[idx][0]), int(layout[idx][1])
        except (TypeError, ValueError, IndexError):
            pass
        return None

    def play_cards(self, step):
        picks = step.get("picks", [])
        needs_attack = bool(step.get("needs_attack", False))
        # A7（2026-09-07）：计划显式 turn 优先（出卡行可跳号/重排时显示与
        # 计划一致）；不一致仅告警（当前入库计划 turn 均顺序，无功能影响）。
        want_turn = step.get("turn")
        if want_turn is not None:
            try:
                want_turn = int(want_turn)
            except (TypeError, ValueError):
                want_turn = None
        if want_turn is not None and want_turn != self.turn + 1:
            self._log("计划 turn=%d 与当前回合计数 %d 不一致（按计划显示，仅告警）"
                      % (want_turn, self.turn + 1))
        self.turn = want_turn if want_turn is not None else self.turn + 1
        self.turn_cb(self.turn)
        ph, last = self._wait(("command", "card_select"), CARD_PHASE_TIMEOUT,
                              stable_command=True, strict_result=True)
        if ph is None:
            self._log("出卡阶段等待超时（最后阶段=%s）→ 停止" % last)
            return False, "timeout"
        if ph in ("result", "defeat"):
            return True, ph        # 战斗已结束，无卡可出（视为正常）
        if ph == "target_select":
            return False, "target_select"
        if not self.live:
            # 演练(dry)：不注入点击，游戏画面不推进 → 攻击/选卡/手牌校验全部跳过，
            # 只做"计划排练"（2026-09-04）。picks 解析留待实跑。
            self._log("[DRY] 演练模式：跳过 攻击→选卡→手牌解析（画面无法推进），"
                      "出卡行仅作结构校验")
            if len(picks) != 3:
                return False, "fewer_than_3_cards"
            return True, ph
        if ph == "command" and needs_attack:
            ax, ay = self.km["attack"]["x"], self.km["attack"]["y"]
            self._log("needs_attack: 点击攻击键 (%d,%d)（闸门1：点后复检 "
                      "card_select，未生效有界重试）" % (ax, ay))
            # 闸门1（2026-11-07）：这里和固定段段尾是同一类点击——被技能演出
            # 吞掉就会静默卡住。走同一个"复检 + 有界重试"入口。
            state, ph2 = self._tap_attack_verified(int(ax), int(ay),
                                                   expect="card_select",
                                                   tag="needs_attack")
            if state == "forbidden":
                self._log("攻击键点击被闸门3拦截 → 停止（人工接管）")
                return False, ph2 or "forbidden"
            if state == "stop":
                return False, "stop"
            if state in ("result", "defeat"):
                return True, state
            if state == "ineffective":
                self._log("攻击后未进入选卡（%s，已按闸门1重试）→ 停止" % (ph2,))
                return False, "tap_not_effective"
        elif ph == "command" and not needs_attack:
            self._log("警告：出卡步骤进入 command 阶段但未配置 needs_attack；"
                      "等待 card_select 超时即停")
            ph3, last3 = self._wait(("card_select",), 15, strict_result=True)
            if ph3 != "card_select":
                self._log("未进入选卡（%s）" % (ph3 or last3))
                return False, ph3 or last3 or "timeout"
        # 已在 card_select：静置选卡横幅期（行动开始/全指令卡 buff 提示），
        # 防 np 卡被盖/背景金币假阳性（2026-09-05 娄希三宝具现场：
        # 横幅期内抓帧 np3=123 漏检 + np2=351 背景金币假阳性）。
        settle = float(self.km.get("card_select_settle_s", CARD_SELECT_SETTLE_S))
        if settle > 0:
            self._log("出卡界面静置 %.1fs（选卡横幅期，防 np 卡被盖/金币假阳性）"
                      % settle)
            self._sleep(settle)
        # 检测手牌
        # S1-A5：手牌检测与宝具位检测**必须读同一帧**（旧实现两次截图相隔
        # 数百毫秒，"日志说 np3 就绪、实际点空"无法复现就是栽在这里）。
        hand_frame = self._frame("_hand.png")
        img = hand_frame.img if hand_frame is not None else None
        if img is None:
            return False, "screencap"
        # ★★2026-11-08（新 UI 两步式出卡）：FGO 现在回合开始是
        #   **command（扇形待机画面，右下角一个「攻击」）** → 点攻击 →
        #   **card_select（5 张平铺，就是 card_slots_layout 那套坐标）**。
        #   而 _wait 只要**一拍** card_select 就返回（卡牌飞入那几帧的形状就是
        #   平铺、卡桶计数也够），静置 3s 后画面已经塌回扇形 → 旧代码直接拿
        #   这张帧读手牌，读到的是「扇形+从者立绘」，却报 5 张卡全 1.00
        #   （2026-11-08 15:20 现场：三个点击落在从者立绘上 → 弹出「宝具详细」
        #   → 卡一张没出 → card_stop，白花 7 AP）。
        #   处置：**读完帧先复检相位**；仍是 command 就按闸门1点「攻击」，
        #   拿到真平铺画面再读手牌。判据复用 pd.classify（不猜、不看日志）。
        ph_now = self._cardsel_phase(img)
        if ph_now == "command":
            ax, ay = self.km["attack"]["x"], self.km["attack"]["y"]
            self._log("出卡相位复检=command（扇形待机，卡牌还没平铺）→ "
                      "新 UI 要先点「攻击」(%d,%d)" % (int(ax), int(ay)))
            state, ph2 = self._tap_attack_verified(int(ax), int(ay),
                                                   expect="card_select",
                                                   tag="cardsel_enter")
            if state in ("forbidden", "stop"):
                self._log("点「攻击」被闸门拦截 → 停止（人工接管）")
                return False, ph2 or state
            if state in ("result", "defeat"):
                return True, state
            if state == "ineffective":
                self._log("点「攻击」后仍未进入平铺选卡（%s）→ 停止" % (ph2,))
                return False, "tap_not_effective"
            hand_frame = self._frame("_hand_after_attack.png")
            img = hand_frame.img if hand_frame is not None else None
            if img is None:
                return False, "screencap"
            ph_after = self._cardsel_phase(img)
            if ph_after == "command":
                self._log("点「攻击」后画面仍是扇形待机 → 停止（不猜、不点卡）")
                return False, "tap_not_effective"
            self._log("已进入平铺选卡（复检=%s）→ 读手牌" % (ph_after,))
        try:
            from card_find import find_cards
            cards = find_cards(img, quest=self.quest)
        except Exception as e:
            self._log("手牌检测失败: %r" % e)
            return False, "card_find"
        # 宝具位：固定绝对点检测（NP≥100% 出现；与手牌无关）
        np_ready = self._np_ready(img)
        hand = build_hand(cards)
        # np 位坐标表（保底乐观点击用：resolve 未检测到但计划指定 np 位时仍按
        # 配置位置点击——2026-09-05 用户定案，点空=无操作/点中=选中宝具卡）
        np_positions = None
        try:
            _s = ((self.qcfg or {}).get("np_slots") or {}).get("slots") or {}
            if not _s:
                _s = (self.km.get("np_slots") or {}).get("slots") or {}
            if isinstance(_s, dict) and _s:
                np_positions = {k: (int(v[0]), int(v[1]))
                                for k, v in _s.items()}
        except Exception:
            np_positions = None
        # 手牌日志带分数（2026-09-05 诊断改进：缺卡时看得到每槽证据，而非
        # 只有 True/False —— skip 中断保留给人工处置，但要给出"哪张卡差在哪"）
        self._log("手牌: " + ", ".join(
            "s%d:%s%s(%.2f)" % (c["slot"], c["color"],
                                "-" + (c["emblem_id"] or str(c.get("has_emblem"))),
                                c.get("emblem_score") or 0.0)
            for c in hand))
        if np_ready:
            self._log("宝具就绪: " + ", ".join(
                # 2026-09-14：同时打印 pale —— 旧日志只有"金"，假阳性（金高 pale 低）
                # 与真卡（金可低至 465 但 pale ≥6996）在日志里长得一样，无法排查。
                "%s(%d,%d,%s)" % (n["id"], n["x"], n["y"], _np_ev(n))
                for n in np_ready))
        else:
            self._log("宝具就绪: 无")
        r = resolve(hand, picks, np_ready=np_ready, np_positions=np_positions)
        # A5/A7：这次决策看的就是 hand_frame 这一帧；帧包里存下判断依据。
        self._trace("hand", cards=[{"slot": c["slot"], "color": c["color"],
                                    "emblem": c.get("emblem_id"),
                                    "score": c.get("emblem_score")}
                                   for c in hand],
                    np=[{"id": n["id"], "x": n["x"], "y": n["y"],
                         "gold": n.get("gold"), "pale": n.get("pale")}
                        for n in np_ready])
        self._record_frame(hand_frame, phase="card_select", reason="hand",
                           cards=len(hand), np=len(np_ready))
        self._log("出卡解析: %s 问题: %s"
                  % ("; ".join(
                      # 带 reason 打印（含 np 回退来源，2026-09-05 用户反馈：
                      # 指定宝具位未就绪回退时需可见）
                      "%s(%s)" % ((s.get("slot") or s.get("np_id")),
                                  s.get("reason"))
                      for s in r["slots"]),
                     r["issues"]))
        if has_stop(r["issues"]):
            self._log("策略停止（存在 missing=stop 的问题）→ 停止")
            return False, "strategy_stop"
        # FGO 铁律：一场出卡必须恰好 3 次点击（np 位也算一次），
        # 否则游戏永远停在选卡（2026-09-01 实机 22:47 现场：np 缺卡+skip → 只点 2 张静默卡死）。
        if len(r["slots"]) != 3:
            # 诊断（2026-09-05）：skip 中断是正确行为（流程已偏差，交人工），
            # 但要讲清楚"差在哪"——每个 pick 的目标/未命中候选。证据：_hand.png。
            detail = []
            for idx, p in enumerate(picks, 1):
                goal = "np" if p.get("role") == "np" else (
                    ("%s:%s" % (p.get("role"), p.get("token") or p.get("id")))
                    if p.get("role") == "badge"
                    else str(p.get("role")) + (
                        ":" + str(p.get("color", "")) if p.get("color") else ""))
                done = any(s["pick_idx"] == idx for s in r["slots"])
                detail.append("pick%d %s→%s" % (idx, goal,
                                                "已解析" if done else "未命中"))
            self._log("出卡解析仅 %d 次点击（需要恰好 3 次）：%s；"
                      "现场 _hand.png 已存档；计划缺卡走 missing 规则=人工处置"
                      % (len(r["slots"]), "; ".join(detail)))
            return False, "fewer_than_3_cards"
        for s in r["slots"]:
            if s.get("kind") == "np":
                if s.get("optimistic"):
                    # P1-2：保底盲点是低置信目标（检测说没卡）；显式告警，
                    # 与真检测命中区分开，便于事后归因。
                    self._log("⚠ 点击宝具位 %s (保底乐观点击：检测未命中，"
                              "点空=无操作) (%d,%d)"
                              % (s["np_id"], s["x"], s["y"]))
                else:
                    self._log("点击宝具位 %s (%d,%d)"
                              % (s["np_id"], s["x"], s["y"]))
                np_tap = self._tap(s["x"], s["y"],
                                   tag="np:%s" % s.get("np_id"), img=img)
                if np_tap is not True:
                    # 出卡铁律=恰好 3 次点击；被拦一张就不能继续（少点=静默卡死）
                    self._log("闸门3：宝具位点击被拦截 → 停止（出卡必须恰好 3 次，"
                              "少点会静默卡在选卡界面）")
                    return False, np_tap
                self._sleep(0.45)
                continue
            card = next((c for c in hand if c["slot"] == s["slot"]), None)
            if card is None:
                # C2：解析出的槽不在手牌数据中（数据不一致）→ 明确停止而非
                # next() StopIteration 崩溃
                self._log("出卡解析槽 %d 不在手牌数据中（数据不一致）→ 停止"
                          % s["slot"])
                return False, "card_data"
            # 闸门2（S1-A6）：点击前核对"要打的槽"与"将要点的坐标"是同一张卡。
            expect = self._slot_center(s["slot"])
            if expect is not None:
                ex, ey = expect
                dx = abs(int(card["cx"]) - ex)
                dy = abs(int(card["cy"]) - ey)
                if dx > CARD_SLOT_TOL or dy > CARD_SLOT_TOL:
                    self._log(
                        "⚠ 闸门2：槽 %d 的检测坐标 (%d,%d) 偏离该槽标定中心 "
                        "(%d,%d) 超 %dpx（dx=%d dy=%d）→ **不点击**、停止"
                        % (s["slot"], card["cx"], card["cy"], ex, ey,
                           CARD_SLOT_TOL, dx, dy))
                    return False, "card_target_mismatch"
            self._log("点击卡槽 %d (%s-%s)"
                      % (s["slot"], card["color"], card["emblem_id"] or "-"))
            c_tap = self._tap(card["cx"], card["cy"],
                              tag="card:%d" % s["slot"], img=img)
            if c_tap is not True:
                self._log("闸门3：卡槽点击被拦截 → 停止（出卡必须恰好 3 次）")
                return False, c_tap
            self._sleep(0.45)
        self._log("出卡完成：%d 张；等待演出" % len(r["slots"]))
        # 出卡完成：设定 overlay 试探点击"时间点表"（C13，2026-09-06 用户方案）：
        # 30s/60s/90s 各一次——旧逻辑（出卡后静默 45s、之后连点 ≤3 拍）在三宝具
        # 演出长/结算额外面板晚出现时全砸在演出期（用户 09-06 反馈：结算画面
        # 因图像不符循环仍中断）；时间点表留足演出时间、每次间隔 30s。
        # bond_up 精准模板点击不受时间点表限制（模板与动画帧分离 ≥0.9）。
        # A9（2026-09-07）：读 keymap **顶层** after_cards_probe_times（与
        # keymap.json 键位一致；旧读 loop.* 层级错位=键静默失效）。
        times = self.km.get("after_cards_probe_times") \
            or AFTER_CARDS_PROBE_TIMES
        self._probe_times = [float(x) for x in times]
        self._probe_t0 = time.time()
        self._probe_used = set()
        self._probe_cancelled = False
        self._clear_ph = None
        self._log("出卡完成：overlay 试探点击时间点表 %s（各一组 ×2，间隔 %.0fs；"
                  "画面连续两拍确认下一阶段即取消）" % (
                      "/".join("%.0fs" % t for t in self._probe_times),
                      PROBE_DOUBLE_GAP_S))
        # 先确认"离开选卡界面"：3 张齐 → 演出应立即开始；若仍在 card_select
        # 即选卡未完成（静默卡死），立即停止，不空耗 180s。
        left = False
        soft_term = None      # C15：单帧判终态但结构未命中的候选（不立即当数）
        t0 = time.time()
        while time.time() - t0 < AFTER_CARDS_LEAVE_S:
            if self._stopped():
                return False, "stop"
            ph4, _ = self._poll(2.0, allow_probe=True)   # 结算期：overlay 探索点击
            if ph4 is None:
                continue
            if ph4 in ("result", "defeat"):
                # C15（2026-11-15 弓冠借提妈现场）：**单帧**判 result 不能当终态。
                # 冠位戴冠战的宝具演出/亮金背景 classify 会落 result（实测该帧
                # bright_frac=0.608、victory=0.140、banner=0.112，结构阈值
                # 0.75/0.6 全不命中），旧代码在此处直接 `return True, ph4`
                # → 第 2 回合出卡后 2s 就"战斗提前结束"（boss 还剩 1,643,002 血、
                # 仍 1/1 面），用户看到的就是"第一回合执行完就结束了"。
                # 与非 strict 路径同源：result 必须过 `_terminal_confirmed`
                # （strict 结构优先；软命中留到离开循环后再做双静止复核）。
                if self._terminal_confirmed(ph4, strict_result=True):
                    return True, ph4        # 战斗已结束（结构命中）
                if soft_term is None:
                    self._log("出卡后单帧判 %s 但结构未命中（疑似演出白屏/亮色"
                              "背景）→ 不作为终态，继续等离开选卡界面" % ph4)
                soft_term = ph4
                continue
            if ph4 == "target_select":
                return False, "target_select"
            if ph4 != "card_select":
                left = True
                break
        if not left and soft_term is not None:
            # 走完 AFTER_CARDS_LEAVE_S 一直是软 result → 用宽松双静止复核兜底
            # （白色报酬页无结构，bright=1.0 是唯一线索；见 _terminal_confirmed）
            if self._terminal_confirmed(soft_term, strict_result=False):
                return True, soft_term
            soft_term = None
        if not left and self._card_retry_enabled():
            retry_ph = self._retry_missing_cards(hand, picks, r, np_ready)
            if retry_ph in ("result", "defeat"):
                if self._terminal_confirmed(retry_ph, strict_result=True):
                    return True, retry_ph   # 补点期间战斗结束（结构命中）
                soft_term = retry_ph        # 补点帧里的软终态也不当数
                left = False
            else:
                left = retry_ph is not None
        if not left and soft_term is not None:
            if self._terminal_confirmed(soft_term, strict_result=False):
                return True, soft_term
        if not left:
            # P0-3（2026-09-14）：把"点了哪 3 个目标 / 每个目标的图像证据"打全，
            # 让"假阳性空点"这类故障不再需要翻帧才能定位。
            ev = []
            for s in r["slots"]:
                if s.get("kind") == "np":
                    n = next((n for n in np_ready
                              if n.get("id") == s.get("np_id")), None)
                    ev.append("%s(%s)" % (s.get("np_id"),
                                          _np_ev(n) if n else "检测缺失"))
                else:
                    ev.append("槽%s" % s.get("slot"))
            np_now = ("; ".join("%s(%s)" % (n["id"], _np_ev(n))
                                for n in np_ready) or "无")
            self._log("出卡后 %ds 仍未离开选卡界面（点击数=%d）→ 停止，请检查计划；"
                      "本次目标: %s；本帧宝具位检测: %s；现场 _hand.png 已存档"
                      % (AFTER_CARDS_LEAVE_S, len(r["slots"]), "; ".join(ev),
                         np_now))
            return False, "still_card_select"
        self._log("演出开始（已离开选卡界面）")
        ph4, last4 = self._wait(("command",), AFTER_CARDS_TIMEOUT,
                                stable_command=True, allow_probe=True,
                                strict_result=True)
        self._log("演出后阶段：%s" % (ph4 or last4))
        if ph4 in ("defeat", "result"):
            return True, ph4
        if ph4 is None:
            return False, "after_cards_timeout"
        # 2026-09-04：回合结束/敌方行动演出窗口（月光水晶魔偶关实测 ~20-30s）——
        # "演出后阶段=command"可能提前一拍出现；command 连续确认后再静置
        # after_cards_settle_s 并复检，防段首手势在演出期注入被吞
        # （20:51 实跑 T2 段 a/b/c/攻击 4 手势全部无效的根因）。
        settle = float(self.km.get("after_cards_settle_s",
                                   AFTER_CARDS_SETTLE_S))
        if settle > 0:
            self._log("演出后静置 %.1fs（防敌方行动窗口提前判 command）" % settle)
            self._sleep(settle)
            ph4, last4 = self._wait(("command",), 30, stable_command=True,
                                    strict_result=True)
            if ph4 != "command":
                self._log("静置后 command 复检失败（%s）→ 停止"
                          % (ph4 or last4))
                return False, ph4 or last4 or "after_cards_settle"
        return True, ph4

    # ---------- S3-1 下半：语义化技能原子 ----------
    def _skill_watcher(self):
        """惰性建 SkillWatcher（每场战斗一个，基线在第一次用到时采）。"""
        if getattr(self, "_skill_w", None) is None:
            import skill_state as SS
            self._skill_w = SS.SkillWatcher(self.km)
        return self._skill_w

    def play_servant_skill(self, atom):
        """执行 `use_servant_skill`：先判可用性（CD 只有变色，没有数字），再点。

        返回 (ok, phase_or_reason)：
          - ok=True           → 已点且闸门1 复检通过
          - "skill_unavailable" → 该技能在 CD（**不点**，fail-closed）
          - "skill_state_unknown" → 读不出状态（淡出帧/无基线）→ 不点
          - "skill_slot_bad"  → servant/skill 越界（计划写错）
          - 其它 = 闸门1 的失败原因（透传）
        """
        import skill_state as SS
        servant, skill = atom.get("servant"), atom.get("skill")
        key = SS.slot_key(self.km, servant, skill)
        if key is None:
            self._log("技能原子越界：从者%s 技能%s（keymap.skills_slots 只有 3x3）"
                      % (servant, skill))
            return False, "skill_slot_bad"
        pos = (self.km.get("skill_keys") or {}).get(key)
        if not pos:
            return False, "skill_slot_bad"
        # 必须在 command 才能判/点技能（card_select 上这些位置是手牌）
        ph, last = self._wait(("command",), SEGMENT_ENTRY_TIMEOUT,
                              stable_command=True)
        if ph is None:
            self._log("等 command 超时（最后阶段=%s）→ 不点技能" % last)
            return False, last or "command_timeout"
        frame = self._frame("_skill_state.png")   # 强制新拍：CD 判据不能吃旧帧
        img = getattr(frame, "img", None) if frame is not None else None
        if img is None:
            return False, "frame_missing"
        watcher = self._skill_watcher()
        if not watcher.primed:
            # 第一次用到：当前帧若"全亮"就顺势当基线；否则拒绝（不猜）
            if not watcher.prime(img):
                self._log("无法建立技能基线（画面偏暗/非 command？）→ 不点技能")
                return False, "skill_state_unknown"
        st = watcher.states(img)
        state = st.get(key, "unknown")
        self._log("%s（%s：从者%s 技能%s）"
                  % (watcher.describe(img), key, servant, skill))
        if state != "ready":
            self._log("技能 %s 状态=%s → 不点击（CD 只有变色，判不准就不动）"
                      % (key, state))
            return False, ("skill_unavailable" if state == "on_cd"
                           else "skill_state_unknown")
        via = self._tap(pos[0], pos[1], tag="skill:%s" % key, img=img)
        self._trace("skill", key=key, servant=servant, skill=skill,
                    state=state, tap_ok=(via is True))
        if via is not True:
            return False, via
        # 2026-11-08：从者技能同样可能"点完要选对象"（暂未在真机遇到，
        # 但 schema 里 use_servant_skill 本来就允许 target，行为保持一致）
        return self._resolve_skill_target(atom, img)

    def play_wait_phase(self, atom):
        """`wait_phase`：等到相位进入 phases 之一（不改游戏状态）。"""
        wants = atom.get("phases")
        if isinstance(wants, str):
            wants = [wants]
        wants = tuple(wants or ())
        if not wants:
            return False, "wait_phase_no_target"
        timeout = atom.get("timeout_s")
        timeout = (float(timeout) if timeout is not None
                   else float(SEGMENT_ENTRY_TIMEOUT))
        ph, last = self._wait(wants, timeout,
                              stable_command=("command" in wants))
        self._trace("wait_phase", wants=list(wants), phase=ph, last=last)
        if ph is None:
            return False, last or "wait_phase_timeout"
        return True, ph

    def _master_panel_open(self, img, cfg):
        """面板是否已展开：三格里**至少 2 格**是"亮块"（见 MASTER_PANEL_FRAC_MIN 注释）。

        ★不看平均亮度：御主技能进 CD 后图标变暗，平均值会被拉到 120 以下，
        旧判据就会把"明明展开了"判成没展开（2026-11-08 第 10 跑真机现场）。
        返回 False 时调用方**不应该**再盲点一次——面板是 toggle，再点会关掉。
        """
        import cv2
        try:
            boxes = 0
            for i in (1, 2, 3):
                xy = cfg.get(str(i))
                if not xy:
                    return False
                x, y = int(xy[0]), int(xy[1])
                r = MASTER_PANEL_BOX_HALF
                sub = img[max(0, y - r):y + r, max(0, x - r):x + r]
                if sub.size == 0:
                    return False
                v = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)[..., 2]
                if float((v >= 150).mean()) >= MASTER_PANEL_FRAC_MIN:
                    boxes += 1
            return boxes >= MASTER_PANEL_SLOT_NEED
        except Exception:            # noqa: BLE001
            return False

    def play_master_skill(self, atom):
        """`use_master_skill`：点「御主技能」展开 → 点第 N 个 → 复检。

        坐标来自 `keymap.master_skills = {"open":[x,y], "1":[x,y], ...}`。
        **未标定时 fail-closed**（`master_skill_not_calibrated`）——宁可停下，
        也不要拿猜的坐标去点御主技能（那是"点歪到别处"的高危位置）。
        """
        cfg = self.km.get("master_skills") or {}
        idx = atom.get("skill")
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            return False, "master_skill_bad_index"
        if not 1 <= idx <= 3:
            return False, "master_skill_bad_index"
        if not cfg.get("open") or not cfg.get(str(idx)):
            self._log("御主技能坐标未标定（keymap.master_skills 缺 open/%d）"
                      "→ 不点" % idx)
            return False, "master_skill_not_calibrated"
        ph, last = self._wait(("command",), SEGMENT_ENTRY_TIMEOUT,
                              stable_command=True)
        if ph is None:
            return False, last or "command_timeout"
        frame = self._frame("_master_pre.png")    # 强制新拍
        img = getattr(frame, "img", None) if frame is not None else None
        open_xy = cfg["open"]
        # 展开面板要给足时间并**复检真的开了**：面板有展开动画，动画期内的点击
        # 会被吞（2026-11-07 真机首次实测：0.6s 后点技能 = 被当成"点空白"关面板，
        # 技能没放出去，而且屏幕看起来"恢复正常"，很难发现）。
        opened = False
        for attempt in (1, 2):
            if attempt > 1:
                # ★2026-11-08：面板是 toggle——上一次点击"没被确认"不代表没开。
                # 重试前先拍一帧复检，避免"刚点上就又点一次"把它关掉。
                f_pre = self._frame("_master_recheck.png")
                img_pre = getattr(f_pre, "img", None) if f_pre is not None else None
                if img_pre is not None and self._master_panel_open(img_pre, cfg):
                    self._log("重试前复检：面板其实已经展开 → 不再补点")
                    opened = True
                    break
            via = self._tap(int(open_xy[0]), int(open_xy[1]),
                            tag="master:open", img=img)
            if via is not True:
                return False, via
            self._sleep(MASTER_OPEN_SETTLE_S)
            f2 = self._frame("_master_panel.png")   # 必须强制新拍（见下）
            img2 = getattr(f2, "img", None) if f2 is not None else None
            if img2 is not None and self._master_panel_open(img2, cfg):
                opened = True
                break
            self._log("御主技能面板未确认展开（第 %d 次）→ 再点一次展开按钮"
                      % attempt)
        if not opened:
            return False, "master_panel_not_open"
        xy = cfg[str(idx)]
        via = self._tap(int(xy[0]), int(xy[1]), tag="master:%d" % idx,
                        img=img2)
        self._trace("master_skill", index=idx, tap_ok=(via is True))
        if via is not True:
            return False, via
        # 2026-11-08：御主技能 3 这类"点完要选对象"的技能——模态命中才点立绘。
        return self._resolve_skill_target(atom, img2)

    def play_select_enemy(self, atom):
        """`select_enemy`：**按活着的敌人从左到右**点第 index 个（2026-12-10 重写）。

        相位边界（真机实测 2026-11-07）：command 阶段点敌方=设定本回合目标；
        card_select 阶段点敌方=为当前攻击卡换目标。两个相位都接受；其它相位
        （演出/结算）一律不点。

        ## 为什么不再"点 keymap 固定像素"

        旧实现是 `pos = keymap.enemy_targets["enemy_%d" % idx]` —— 那把
        **"第几个敌人"和"第几个槽位"当成同一件事**。敌人一死，槽位就空掉：
        场上只剩 1、3 两槽时，`index=2` 会点到 `enemy_2`（中间那个**空槽**），
        真机表现为「点了没反应 / 停在第二面不动」（用户 2026-12-10 报）。

        现在：`enemy_bars.detect()` 读顶部血条得**实际活着的槽位**（按 x 排好），
        `index` 是**这个列表里的序号**；落点再从 keymap 的 `enemy_<槽号>` 取。

        ## 落点：**直接点血条本体**（2026-12-10 重测，推翻 11-07 的结论）

        2026-11-07 记的是「血条正下方点不中、要点立绘」。那次判据是**红色的「目标」
        准星**，而敌方受击/技能特效大量是红/品红，掩码噪声极大——真机 A/B 复核
        （`temp/emu-probe/probe3/6/9.py`）证明：`tap(血条 cx, 52)` 与
        `tap(立绘 193,420)` **切换结果完全一致**，切换成功率 6/6。

        正确判据是被选中敌人身上的**「目标」标记**（`enemy_bars.selected_slots()`）：
        菱形双圈 + 中心「目标」二字，画在**立绘胸口**（cy≈237），不在血条上；
        且**有红/蓝两种配色**，两色取并集才不漏帧。现在点完就**读它自检**，
        读不到就重试——不再依赖"点完看准星"这种噪声判据。

        ★ 不要退回「职阶徽章的亮蓝描边」那套：Saber/Caster 徽章本身就是蓝青色
        星芒，未选中时也满蓝（2026-12-10 标注图复核）。

        ## 「点已选中 → 弹窗」必须先挡掉

        点**已经选中**的敌人（血条或立绘都算）会弹「状态变化详细」模态窗口，
        而 `phase_detect.classify()` **认不出它**（实测判成 command），`_poll` 的
        BACK 分支救不了。所以点之前先读选中态：已选中 ⇒ 直接成功，不点。
        万一还是弹了（时序竞态），`status_popup()` 兜住：command 相位用 BACK 关
        （实测空操作安全、选中不变），card_select 相位**不敢 BACK**（会取消出卡），
        只重拍等它自己消失 / 走重试。

        ## fail-closed

        读不出血条 / index 超出活着的敌人数 → 报错停下，**绝不**退回
        「点默认坐标」或「点第一行」。空表最常见的来源是**相位没到位**
        （演出帧整屏强光），所以给 3 次重拍，仍读不出才算失败。
        """
        idx = atom.get("index")
        try:
            idx = int(idx)
        except (TypeError, ValueError):
            return False, "select_enemy_bad_index"
        # 上限是**槽位总数**（3），不是"当前活着的敌人数"：
        #   · 1..3 但敌人已死 → `select_enemy_no_target`（战斗中的事实问题）
        #   · 0/4/非数字   → `select_enemy_bad_index`（计划写错了，重跑无用）
        # 这两类混在一起，排障时会分不清"计划写错"还是"敌人提前死了"。
        if idx < 1 or idx > len(enemy_bars.load_config().get("slots") or ()):
            return False, "select_enemy_bad_index"
        # 选敌在两个相位都成立（真机 2026-11-07 验证）：
        #   · command：设定本回合攻击的目标（点敌方立绘，目标标记会移过去）
        #   · card_select：为当前攻击卡切换目标
        ph, last = self._wait(("command", "card_select"), CARD_PHASE_TIMEOUT,
                              stable_command=True)
        if ph is None:
            self._log("等 command/card_select 超时（最后阶段=%s）→ 不选敌" % last)
            return False, last or "card_select_timeout"
        cfg = enemy_bars.load_config()
        spots, info = None, {}
        for attempt in range(1, 4):
            frame = self._frame(("_enemy_pre.png" if attempt == 1
                                 else "_enemy_pre_%d.png" % attempt))
            img = getattr(frame, "img", None) if frame is not None else None
            info = {}
            spots = enemy_bars.detect(img, cfg, info)
            if spots:
                break
            self._log("  [选敌] 第 %d 次拍帧没读到敌方血条（%s）→ 稍后重拍"
                      % (attempt, info.get("why") or "?"))
            self._sleep(0.5)
        self._trace("select_enemy_bars", index=idx, slots=info.get("slots"),
                    why=info.get("why"), alive=len(spots or []))
        if not spots:
            self._log("  [选敌] 连续 3 次都读不到敌方血条（%s）→ 不点"
                      "（无法确定槽位时不盲点）" % (info.get("why") or "?"))
            return False, "select_enemy_unreadable"
        if idx > len(spots):
            self._log("  [选敌] 要选第 %d 个，但画面上只有 %d 个敌人（槽 %s）→ 不点"
                      % (idx, len(spots),
                         [s[0] for s in spots]))
            return False, "select_enemy_no_target"
        cx, cy, (x0, x1) = spots[idx - 1]
        slot_no = self._enemy_slot_no(cfg, x0, x1)
        # 血条本体是可点中的（2026-12-10 A/B 实测）：点槽位中心 + 血条带竖直中点。
        bar_x, bar_y = int(cx), int(cy)
        # 备用落点：keymap 的立绘点（血条被 Boss 图标遮住的极端布局）。
        pos = (self.km.get("enemy_targets") or {}).get("enemy_%d" % slot_no)
        sprite = None
        if pos and (x0 - 40) <= float(pos[0]) <= (x1 + 40):
            sprite = (int(pos[0]), int(pos[1]))

        # 活着的槽号：标记 x 会随立绘漂移，归槽必须只和活槽比（见 selected_slots 文档）。
        alive = [self._enemy_slot_no(cfg, s[2][0], s[2][1]) for s in spots]
        # ★ 先读一次选中态：目标已经选中时**绝不能再点**（会弹「状态变化详细」）。
        pre_img = getattr(self._frame("_enemy_pre_sel.png"), "img", None)
        if pre_img is not None and enemy_bars.selected_slots(
                pre_img, cfg, alive=alive) == [slot_no]:
            self._log("  [选敌] 槽 %d 已经是当前目标 → 不点击" % slot_no)
            self._trace("select_enemy", index=idx, slot=slot_no,
                        already=True, tap_ok=True)
            return True, None
        popup_pre = pre_img is not None and enemy_bars.status_popup(pre_img, cfg)

        attempts = []
        # 前两次点血条本体，第三次才退到 keymap 立绘点（血条被遮时）。
        for k in range(3):
            tx, ty = sprite if (k >= 2 and sprite) else (bar_x, bar_y)
            attempts.append({"n": k + 1, "x": tx, "y": ty,
                             "where": "sprite" if (k >= 2 and sprite) else "bar"})
        for att in attempts:
            # 弹窗还开着（上一拍留下的）→ 先处理掉，否则点下去全落在弹窗上。
            if popup_pre and ph == "command":
                self._log("  [选敌] 屏上有「状态变化详细」弹窗（command）→ BACK 关掉")
                self.adb.keyevent(BACK_KEY)
                self._sleep(1.0)
                popup_pre = False
            via = self._tap(att["x"], att["y"], tag="enemy:%d" % idx, img=None)
            self._trace("select_enemy", index=idx, slot=slot_no,
                        x=att["x"], y=att["y"], where=att["where"],
                        attempt=att["n"], tap_ok=(via is True))
            if via is not True:
                return False, via
            # 生效自检：点完约 1s 后「目标」标记会移到新槽（实测 +1.08s 可读到）。
            self._sleep(SELECT_ENEMY_SETTLE_S)
            img2 = getattr(self._frame("_enemy_verify.png"), "img", None)
            if img2 is None:
                self._sleep(0.5)
                img2 = getattr(self._frame("_enemy_verify2.png"), "img", None)
            sel = (enemy_bars.selected_slots(img2, cfg, alive=alive)
                   if img2 is not None else [])
            popup_now = img2 is not None and enemy_bars.status_popup(img2, cfg)
            self._trace("select_enemy_verify", index=idx, slot=slot_no,
                        attempt=att["n"], selected=sel, popup=bool(popup_now))
            if sel == [slot_no]:
                self._log("  [选敌] 点 %s (%d,%d) → 槽 %d 已选中（第 %d 次）"
                          % (att["where"], att["x"], att["y"], slot_no,
                             att["n"]))
                return True, None
            if popup_now:
                self._log("  [选敌] 点下去弹了「状态变化详细」→ 这次点击作废")
                popup_pre = True
                if ph != "command":
                    # card_select 相位不敢 BACK（会取消出卡），只等它自己消失。
                    self._sleep(1.5)
                    popup_pre = enemy_bars.status_popup(
                        getattr(self._frame("_enemy_popup.png"), "img"), cfg)
                continue
            self._log("  [选敌] 第 %d 次点 %s (%d,%d) 后仍是 %s → 重试"
                      % (att["n"], att["where"], att["x"], att["y"],
                         sel or "读不到选中框"))
        self._log("  [选敌] 3 次都没能选中槽 %d → 报错（不盲点）" % slot_no)
        return False, "select_enemy_not_selected"

    @staticmethod
    def _enemy_slot_no(cfg, x0, x1):
        """槽位几何 → 槽号（1 起）。对不上就按中心 x 就近归。"""
        for i, pair in enumerate(cfg.get("slots") or ()):
            if int(pair[0]) == int(x0) and int(pair[1]) == int(x1):
                return i + 1
        cx = (int(x0) + int(x1)) / 2.0
        best, best_d = 1, None
        for i, pair in enumerate(cfg.get("slots") or ()):
            d = abs((int(pair[0]) + int(pair[1])) / 2.0 - cx)
            if best_d is None or d < best_d:
                best, best_d = i + 1, d
        return best

    # ---------- S3-1 欠账补齐（2026-11-11）：cancel / order_change / reread_hand ----------
    def _num(self, v):
        try:
            float(v)
            return True
        except (TypeError, ValueError):
            return False

    # ---------- S3-4b 后半：面边界观测（观测 + 分歧即停）----------
    @staticmethod
    def _wave_diverged(ev, prev_op, prev2_op=None):
        """这一拍的面边界读数是否说明「计划落后于现实」。

        用户 2026-11-13 拍板的策略是「**只在分歧时 fail-closed 停下**」，
        不是「读到 next 就干预」——因为正常路径上读到 next 是**应该发生**的：

          - 一个回合的最后一个原子永远是 `pick`（出卡），出完卡才会换面。
            所以「上一步是 `pick`」时读到 `next` = 计划与现实一致，**不算分歧**。
            真机 2026-11-13 的 3 条 `next` 全部落在这个位置（seq3/seq8 紧跟
            seq2/seq7 的 pick，最后一次在 seq12 之后战斗结束）。
          - 上一拍不是 `pick` 却已经换面 ⇒ 本回合还有技能没打，剩余原子
            是按**旧面**写的（技能 CD、目标、敌人都对不上）。继续点是拿金卡
            CD 和错误目标去赌 —— 这正是 fail-closed 该管的那一类。
          - `back`（面数往回走）任何情况下都不是正常现场。

        `first`/`same`/`unknown`/`None` 一律不算分歧：`first` 是刚进战斗的
        基准读数；`unknown` 是这一帧没读出 HUD —— 按「未知 ≠ 否定」，
        读不出**不能**当成「面没变」，更不能当成「面变了」。

        2026-12-03 补的一条（用户报「操作到第二面就不动了」）：
        **`next` 的判据放宽到「上两步之内出现过 `pick`」**。原来只看紧邻
        上一步 `prev_op != "pick"` 就停下，真机上换面会有**一秒级的晚到**：
        出完卡那一步（`pick`）刚点完，HUD 还显示旧面；等到下一个原子
        （`use_servant_skill` / `use_master_skill`）之前再读，才读到 `next`。
        这时 `prev_op` 已经是技能而不是 `pick`，被误判成分歧——
        2026-11-24 09:14:38 的 `娄希三宝具` 就是这么停的（日志
        `gui_log_20261124_073459.txt` 第 438-440 行，面号 1/3 → 2/3，
        上一步 `use_servant_skill`、上两步 `pick`）。
        放宽后仍然 fail-closed：`back` 一律停；`next` 时如果**上两步都不是
        `pick`**，说明确实跳过了整回合的技能，照样停。
        """
        if ev == "back":
            return True
        if ev == "next":
            return prev_op != "pick" and prev2_op != "pick"
        return False

    def _observe_wave(self, img=None, tag=""):
        """读右上「战斗场次 N/M」，把「是不是进下一面了」写进 trace。

        **观测层 + 分歧判据的输入**（2026-11-13，S3-4b 后半）：
          - 它一次点击都不发、一次截图都不额外拍（默认复用 `_last_img`）；
          - 读出事件返回给 `run()`，由 `_wave_diverged()` 判「是不是分歧」；
            幸福路径（`first`/`same`/`unknown`、以及出卡后的 `next`）不干预；
          - 任何异常都吞掉（观测层坏了不能把战斗搞停，见 emu_trace 的硬约束）。

        为什么不是「读到 next 就跳过剩余原子」：真机 trace 证明三个 `next`
        全部落在 `pick` 之后、下一回合第一个技能之前——那个位置的「剩余原子」
        就是下一面的技能，跳过反而错。详见 `_wave_diverged` 的 docstring。

        参数 `img`：调用方**已经拿到**的那一帧。默认 `self._last_img`
        （最近一次决策用的帧）。没有帧就直接返回 None，不去补拍。
        """
        try:
            # `getattr`：测试替身用 `__new__` 造，没有跑过 __init__。
            # 没开 = 当作没这一层，静默返回（不是异常）。
            if not getattr(self, "_wave_on", False):
                return None
            frame_img = img if img is not None else getattr(self, "_last_img", None)
            if frame_img is None:
                return None
            if getattr(self, "wave", None) is None:
                self.wave = hud_wave.WaveTracker()
            info = {}
            got = hud_wave.read_wave(frame_img, self.wave.cfg, info)
            if got:
                self.wave_reading = got
            ev = self.wave.observe_reading(got)
            if ev in ("first", "next", "back"):
                # 只在「有变化」时落一条：每拍一条会把 trace 灌满，
                # 而这些数字逐拍相同（同一面里 N/M 不动）。
                self._trace("wave", num=(got or {}).get("num"),
                            den=(got or {}).get("den"),
                            event=ev, tag=tag,
                            num_score=(got or {}).get("num_score"),
                            den_score=(got or {}).get("den_score"))
                self._log("[面边界] 战斗场次 %s/%s（%s%s）"
                          % ((got or {}).get("num"), (got or {}).get("den"),
                             ev, "，" + tag if tag else ""))
                if ev in ("first", "next"):
                    seen = getattr(self, "waves_seen", None)
                    if seen is not None:
                        seen.append((got or {}).get("num"))
            return ev
        except Exception as e:                              # noqa: BLE001
            # 观测层：任何异常都降级为「没看见」，绝不向外抛。
            self._log("[面边界] 读取失败（忽略）：%r" % (e,))
            return None

    def _sniff_phase(self, name="_phase.png"):
        """拍一张、判当前相位（复用 self.phase_fn，脚本化测试可控）。判不出返回 None。"""
        f = self._frame(name)
        img = getattr(f, "img", None) if f is not None else None
        if img is None:
            return None
        try:
            return self.phase_fn(img)[0]
        except Exception as e:                              # noqa: BLE001
            self._log("相位探测失败: %r（按未知处理）" % e)
            return None

    def play_cancel(self, atom):
        """`cancel`：关掉当前弹窗 / 退出选卡。

        **fail-closed 两条**：
          1. 没有 `keymap.cancel`（游戏坐标）→ `cancel_uncalibrated`，一个都不点；
          2. 当前相位本来就没有弹窗/选卡 → **不点**，直接算成功（"取消一个不存在的
             东西"不该变成盲点）；点了之后相位没动 → `cancel_ineffective`。
        """
        pos = self.km.get("cancel") or {}
        if not (self._num(pos.get("x")) and self._num(pos.get("y"))):
            return False, "cancel_uncalibrated"
        open_phases = ("popup", "target_select", "card_select", "overlay")
        ph = self._sniff_phase()
        only = pos.get("only_phase")
        if only and ph != only:
            # 坐标只在标定过的相位里成立：别拿"选卡的返回键"去点别的弹窗
            self._log("cancel：标定范围只到 %s，当前相位=%s → 不点" % (only, ph))
            return True, None
        if ph not in open_phases:
            self._log("cancel：当前相位=%s，没有可取消的弹窗/选卡 → 不点" % (ph,))
            return True, None
        via = self._tap(int(pos["x"]), int(pos["y"]), tag="cancel")
        if via is not True:
            return False, via
        ph2 = self._sniff_phase("_cancel_after.png")
        if ph2 == ph:
            return False, "cancel_ineffective"
        self._log("cancel：%s → %s" % (ph, ph2))
        return True, None

    def play_order_change(self, atom):
        """`order_change`：**只**在已经打开的换人面板里点两名从者 + 「进行更替」。

        标定件（缺任何一样就 `order_change_uncalibrated`，不盲点）：
          `keymap.order_change = {"slots": {"1": [x, y], … "6": [x, y]},
                                 "confirm": [x, y], "close": [x, y]}`
          —— 1–3 前排、4–6 后排。

        ## ★2026-12-13 职责收窄（用户 m05172 拍板）：开面板**不归它管**

        「换人面板是怎么出来的」有不止一种可能——御主礼装「换人服」技能、
        从者技能、乃至场地/礼装效果。这些都属于**前置原子**（如
        `use_master_skill{skill:3}`）：它们只管按下去，面板弹出来即可。

        本原子只做一件事：**面板在屏上 → 点 `from` → 点 `to` → 点「进行更替」**。

        旧的两种写法都已删除：
          · 旧版无条件 `play_master_skill`：前置原子已经把面板点开了，这里再点
            一次 `master:open`，面板是 toggle 会被**点关**，随后等 command 必然
            超时 → 计划中断（2026-12-13 现场：`wz_jg_s1` 第 3/4 原子）。
          · 中间版「面板没开就自己点御主技能」：仍然把 order_change 绑死在
            「御主技能」这一条路径上，从者技能/场地效果开的面板就走不通。
        现在面板不在屏 → 直接 `order_change_panel_not_open` 停手，**一个槽位
        都不点**（那两个坐标在战斗画面上是从者立绘，点中会弹「宝具详细」）。
        """
        cfg = self.km.get("order_change") or {}
        slots = cfg.get("slots") or {}
        try:
            f, t = int(atom.get("from")), int(atom.get("to"))
        except (TypeError, ValueError):
            return False, "order_change_bad_index"
        for k in (f, t):
            pos = slots.get(str(k)) or []
            if len(pos) < 2 or not (self._num(pos[0]) and self._num(pos[1])):
                return False, "order_change_uncalibrated"
        confirm = cfg.get("confirm") or []
        if len(confirm) < 2 or not (self._num(confirm[0]) and self._num(confirm[1])):
            # 只点两名从者不点「进行更替」= 什么都没发生（面板会一直挂着）
            return False, "order_change_uncalibrated"
        th = float(pd.PhaseConfig().order_change_tpl_score)
        if self.live:
            # 有界等面板出现（前置原子的点击到面板可拍之间有展开动画）。
            # 注意这**不是**"自己开面板"：只等，不点。每次轮询都是强制新拍，
            # 所以不会复用 `_fresh_img` 的 1.5s 缓存（上一次换人刚收尾时缓存
            # 里那张正是"面板已开"的帧，复用它会把两下槽位点在战斗画面上）。
            sc, _img = self._wait_order_change_panel(SWAP_PANEL_TIMEOUT_S)
            if sc < th:
                self._log("换人面板不在屏上（模板分=%.3f < %.2f，等了 %.1fs）"
                          "→ 不点任何槽位；打开面板应由前置原子负责"
                          "（如 use_master_skill{skill:3}）"
                          % (sc, th, SWAP_PANEL_TIMEOUT_S))
                self._trace("order_change_panel_missing", score=round(sc, 4),
                            threshold=th)
                return False, "order_change_panel_not_open"
            self._trace("order_change_panel_open", score=round(sc, 4))
        else:
            self._log("[DRY] 换人面板判据不截图，直接演练两槽 + 确认")
        for k in (f, t):
            x, y = slots[str(k)][0], slots[str(k)][1]
            via = self._tap(int(x), int(y), tag="swap:%d" % k)
            if via is not True:
                return False, via
            self._sleep(SWAP_SLOT_GAP_S)       # 选区反馈
        via = self._tap(int(confirm[0]), int(confirm[1]), tag="swap:confirm")
        if via is not True:
            # 点了两下却没按成「进行更替」⇒ 面板会一直挂着、后续全部点击都打在它上面。
            # 有 close 坐标就先关掉面板再报错（fail-closed，但别把场面留成死局）。
            cl = cfg.get("close") or []
            if len(cl) >= 2:
                self._tap(int(cl[0]), int(cl[1]), tag="swap:close")
                self._log("order_change：确认键没点成（%s），已按 close 关掉面板" % (via,))
            return False, via
        self._sleep(1.0)
        # 收尾复检：确认键按下后面板应当消失。**只记证据、不判失败** ——
        # 换人动画/网络抖动都可能让面板多留一会儿，为它新增一条中断路径，
        # 就等于把刚修掉的"误中断"换个位置再犯一次。真出问题时后续原子的
        # 相位判据会拦下来，而这里的 trace 是排查时唯一的现场。
        if self.live:
            gone_th = float(pd.PhaseConfig().order_change_tpl_score)
            sc2, _img2 = self._wait_order_change_panel_gone(SWAP_PANEL_TIMEOUT_S)
            self._trace("order_change_panel_close", score=round(sc2, 4),
                        closed=bool(sc2 < gone_th))
            if sc2 >= gone_th:
                self._log("换人已确认，但面板仍在屏（模板分=%.3f）——"
                          "若后续原子报相位不对，先看这张帧" % sc2)
        self._trace("order_change", **{"from": f, "to": t})
        self._log("换人：%d → %d 已点并确认（效果由后续原子的相位判据兜底）" % (f, t))
        return True, None

    def play_reread_hand(self, atom):
        """`reread_hand`：在选卡界面重新读一次手牌（不点任何东西）。

        用途是 C5 换卡事务：换人/取消之后手牌变了，需要一份新的读数。
        读数落到 `self.last_hand` 并打日志；**不在选卡相位就拒绝**
        （`reread_not_in_card_select`），因为别处读到的一定是错的。
        """
        ph = self._sniff_phase()
        if ph != "card_select":
            return False, "reread_not_in_card_select"
        f = self._frame("_reread_hand.png")
        img = getattr(f, "img", None) if f is not None else None
        if img is None:
            return False, "screencap"
        try:
            from card_find import find_cards
            cards = find_cards(img, quest=self.quest)
        except Exception as e:                              # noqa: BLE001
            self._log("重读手牌失败: %r" % e)
            return False, "card_find"
        hand = build_hand(cards)
        self.last_hand = hand
        self._log("重读手牌: " + ", ".join(
            "s%d:%s%s" % (c["slot"], c["color"], "-" + (c["emblem_id"] or ""))
            for c in hand))
        self._trace("reread_hand", n=len(hand))
        return True, None

    def _preflight_atoms(self, seq):
        """开跑前检查"这个计划里的原子到底能不能跑"（缺标定就别开打）。

        目前只有本节这三个需要标定件；`select_enemy` 用的是既有的
        `keymap.enemy_targets`（缺了会在原子内报 `select_enemy_bad_index`）。
        2026-12-10 起选敌不再依赖「每关一套坐标」，`enemy_targets` 只是**槽号→立绘点**
        的换算表（缺了会退回血条中心 x，并在日志里说一声），所以**不在这里拦**。
        返回 (code, 说明) 或 None。
        """
        for st in seq:
            op = st.get("op")
            if op == "cancel":
                pos = self.km.get("cancel") or {}
                if not (self._num(pos.get("x")) and self._num(pos.get("y"))):
                    return ("cancel_uncalibrated",
                            "计划里有 cancel，但 keymap.cancel 没标定（缺 x/y）")
            elif op == "order_change":
                cfg = self.km.get("order_change") or {}
                slots = cfg.get("slots") or {}
                for k in (st.get("from"), st.get("to")):
                    if len(slots.get(str(k)) or []) < 2:
                        return ("order_change_uncalibrated",
                                "计划里有 order_change，但 keymap.order_change.slots"
                                " 缺第 %s 个位置" % (k,))
                if len(cfg.get("confirm") or []) < 2:
                    return ("order_change_uncalibrated",
                            "计划里有 order_change，但 keymap.order_change.confirm 缺失"
                            "（不点「进行更替」等于没换）")
        return None

    # ---------- 编排 ----------
    def run(self):
        if not isinstance(self.plan, dict):
            self.summary = "计划为空/非法（plan.json 缺失或格式错误）"
            self._log(self.summary)
            return self._end("plan_empty", self.summary)
        # trace 的第一条永远是"这一轮开始了"（S1-A3 的既有约定，别动顺序）：
        # 解析失败也要先留下 run_start，否则现场只剩一条 end，看不出从哪来的。
        _raw = (self.plan.get("sequence")
                if isinstance(self.plan.get("sequence"), list)
                else self.plan.get("atoms"))
        self._trace("run_start", seq_len=len(_raw or []),
                    plan_version=self.plan.get("plan_version"),
                    shadow=self.shadow)
        # S3-1：统一走 IR（v1 的 sequence 自动转成 atoms；v2 直接校验）。
        # 版本不认识/结构非法 → 既有 reason code，绝不猜着跑。
        try:
            import actions as ACT
            import templates as TPL
            ir = ACT.plan_from_dict(self.plan, self.plan_path or "<plan>")
            # S3-3：展开 include（跨关命名技能序列）。没模板目录时原样返回。
            if ACT.has_include(ir):
                # 模板根 = 工程根（quests/<关> 的上两级）：skills/ 在工程根下
                _qd = os.path.abspath(self.quest_dir or ".")
                _root = os.path.dirname(os.path.dirname(_qd))
                ir = TPL.expand(ir, _root)
                self._log("include 已展开 → %d 个原子（含模板来源见 trace）"
                          % len(ir.atoms))
                self._trace("include_expand",
                            atoms=[a["op"] for a in ir.atoms],
                            origins=[o for o in ir.origins])
        except ACT.PlanError as e:
            code = getattr(e, "code", None) or "plan_invalid"
            self.summary = "计划无法解析成 IR：%s" % e
            self._log(self.summary)
            return self._end(code, self.summary, detail=str(e))
        self.plan_ir = ir
        seq = ir.atoms
        self._trace("ir", schema_version=ir.schema_version,
                    source_version=ir.source_version,
                    atoms=[a["op"] for a in seq])
        # S2-B6：开跑前先自检画面库。**模板缺失/配置非法就不许动游戏**——
        # 缺模板时识别会静默退回"没这个画面"（把未知当否定），那比停更危险。
        # 放在 run_start 之后：trace 的第一条永远是"这一轮开始了"。
        gate = self._preflight_cv()
        if gate is not None:
            return gate
        bad = self._preflight_atoms(seq)
        if bad is not None:
            # 缺标定就别开打：先花掉一管 AP 再在第一个原子停下是最差的结果。
            code, why = bad
            self.summary = "预检不通过：%s → 未执行、已停止" % why
            self._log(self.summary)
            return self._end(code, self.summary)
        for i, step in enumerate(seq, 1):
            if self._stopped():
                self.summary = "用户停止（第 %d 步前）" % i
                return self._end("user_stop", self.summary, seq=i)
            stype = step.get("op")
            if stype in ACT.OPS and not ACT.OPS[stype]["runnable"]:
                # IR 里已定义、执行器还没接（S3-1 先定契约）。fail-closed。
                self.summary = ("计划里用了尚未接入执行器的原子 op=%s"
                                "（IR 已定义，执行器未实现）→ 未执行、已停止"
                                % stype)
                self._log(self.summary)
                return self._end("unsupported_atom", self.summary, seq=i,
                                 op=stype)
            self._log("=== 序列 %d/%d: %s ===" % (i, len(seq), stype))
            self._trace("step", seq=i, total=len(seq), step=stype)
            # S3-4b 后半：每步之前顺手读一眼「战斗场次 N/M」。
            # 用 `_last_img`（上一步留下的帧），**不额外截图**——每步多拍一帧
            # 就是每步多 0.3~0.6s，真机 20 步的代价肉眼可见。
            #
            # 处置策略（用户 2026-11-13 拍板，2026-12-03 放宽一拍）：
            #   **只在分歧时 fail-closed 停下**。
            #   · 上一步或上两步是 `pick`（= 上个回合已出卡，本来就该换面）
            #     → 读到 next 是计划与现实一致，继续跑；
            #   · 上两步都不是 `pick` 却已换面 → 本回合还有技能没打，剩余原子
            #     是按旧面写的（技能 CD/目标/敌人全对不上），**停下不盲点**；
            #   · `back`（面数往回走）无论在哪都不正常 → 同样停。
            # 只停、不跳过、不重试、不插等待：跳过或重试都是"替现场做决定"，
            # 而这里唯一确定的事实是"计划已经和现实对不上了"。
            _prev_op = seq[i - 2].get("op") if i >= 2 else None
            _prev2_op = seq[i - 3].get("op") if i >= 3 else None
            if self._wave_diverged(self._observe_wave(
                    tag="before:%s" % stype), _prev_op, _prev2_op):
                self.summary = ("面边界分歧：上一步是 %r（上两步 %r），"
                                "还没出卡「战斗场次」"
                                "就已跳到 %s/%s → 剩余原子按旧面写的，"
                                "已停止（不盲点）"
                                % (_prev_op, _prev2_op,
                                   self.wave_reading.get("num")
                                   if self.wave_reading else "?",
                                   self.wave_reading.get("den")
                                   if self.wave_reading else "?"))
                return self._end("wave_boundary_unexpected", self.summary,
                                 seq=i, step=stype, prev_op=_prev_op,
                                 prev2_op=_prev2_op,
                                 wave=self.wave_reading)
            if stype == "macro":
                seg = load_record_segment(self.quest_dir, self.plan,
                                          step.get("src", ""),
                                          step.get("seg", ""))
                if seg is None:
                    self.summary = "段不存在: %s/%s" % (step.get("src"),
                                                        step.get("seg"))
                    return self._end("segment_missing", self.summary, seq=i,
                                     src=step.get("src"), seg=step.get("seg"))
                ok, ph = self.play_segment(seg)
                if not ok and ph in ("result", "defeat"):
                    self.summary = "战斗提前结束（%s）" % ph
                    return self._end(
                        "battle_ended_result" if ph == "result"
                        else "battle_ended_defeat",
                        self.summary, seq=i, phase=ph)
                if not ok and ph == "tap_not_effective":
                    # 闸门1：点击已按有界重试点过仍然没生效（典型=演出期吞点击）
                    self.summary = ("固定段点击未生效（闸门1 已重试，"
                                    "不无限重点）→ 已停止，现场帧已存档")
                    return self._end("tap_not_effective", self.summary,
                                     seq=i, seg=step.get("seg"))
                if not ok and str(ph).startswith(("zone:", "screen:")):
                    code = ("tap_forbidden_zone" if str(ph).startswith("zone:")
                            else "tap_forbidden_screen")
                    self.summary = ("固定段点击被闸门3拦截（%s）→ 未点击、停止"
                                    "（人工接管）" % ph)
                    return self._end(code, self.summary, seq=i,
                                     seg=step.get("seg"), block=ph)
                if not ok:
                    self.summary = "固定段失败(阶段=%s)，已停止不重试" % ph
                    return self._end("segment_phase_failed", self.summary,
                                     seq=i, phase=ph)
            elif stype == "use_servant_skill":
                ok, ph = self.play_servant_skill(step)
                if not ok:
                    code = ph if ph in ("skill_unavailable", "skill_state_unknown",
                                        "skill_slot_bad") else "tap_not_effective"
                    self.summary = ("技能原子失败（从者%s 技能%s）：%s → 已停止"
                                    "（CD 只有变色，判不准就不点）"
                                    % (step.get("servant"), step.get("skill"), ph))
                    return self._end(code, self.summary, seq=i, op=stype,
                                     detail=str(ph))
            elif stype == "wait_phase":
                ok, ph = self.play_wait_phase(step)
                if not ok:
                    self.summary = ("wait_phase 超时/失败（期望 %s，最后=%s）"
                                    % (step.get("phases"), ph))
                    return self._end("wait_phase_timeout", self.summary,
                                     seq=i, op=stype, detail=str(ph))
            elif stype == "use_master_skill":
                ok, ph = self.play_master_skill(step)
                if not ok:
                    code = ph if ph in ("master_skill_not_calibrated",
                                        "master_skill_bad_index")                         else "tap_not_effective"
                    self.summary = ("御主技能原子失败（技能%s）：%s → 已停止"
                                    % (step.get("skill"), ph))
                    return self._end(code, self.summary, seq=i, op=stype,
                                     detail=str(ph))
            elif stype == "select_enemy":
                ok, ph = self.play_select_enemy(step)
                if not ok:
                    code = ph if ph in ("select_enemy_bad_index",
                                        "select_enemy_unreadable",
                                        "select_enemy_no_target",
                                        "select_enemy_not_selected") \
                        else "tap_not_effective"
                    self.summary = ("select_enemy 失败（index=%s）：%s"
                                    % (step.get("index"), ph))
                    return self._end(code, self.summary, seq=i, op=stype,
                                     detail=str(ph))
            elif stype == "cancel":
                ok, ph = self.play_cancel(step)
                if not ok:
                    code = ph if ph in ("cancel_uncalibrated",
                                        "cancel_ineffective") else "tap_not_effective"
                    self.summary = "cancel 失败：%s → 已停止" % (ph,)
                    return self._end(code, self.summary, seq=i, op=stype,
                                     detail=str(ph))
            elif stype == "order_change":
                ok, ph = self.play_order_change(step)
                if not ok:
                    _oc_codes = ("order_change_uncalibrated",
                                 "order_change_bad_index",
                                 "order_change_panel_not_open",
                                 "master_panel_not_open",
                                 "master_skill_not_calibrated",
                                 "master_skill_bad_index")
                    code = ph if ph in _oc_codes else "tap_not_effective"
                    self.summary = ("order_change 失败（%s→%s）：%s → 已停止"
                                    % (step.get("from"), step.get("to"), ph))
                    return self._end(code, self.summary, seq=i, op=stype,
                                     detail=str(ph))
            elif stype == "reread_hand":
                ok, ph = self.play_reread_hand(step)
                if not ok:
                    code = ph if ph in ("reread_not_in_card_select", "card_find",
                                        "screencap") else "card_find"
                    self.summary = ("reread_hand 失败：%s → 已停止"
                                    "（在非选卡相位读到的手牌一定是错的）" % (ph,))
                    return self._end(code, self.summary, seq=i, op=stype,
                                     detail=str(ph))
            elif stype == "pick":
                # IR 的 pick → play_cards 读的旧形状（slots → picks）。
                # S3-1 只搬"动作边界"，卡片解析/闸门2/兜底链**一行不动**。
                step = {"turn": step.get("turn"),
                        "needs_attack": step.get("attack", True),
                        "picks": [dict(x) for x in (step.get("slots") or [])]}
                ok, ph = self.play_cards(step)
                # B（C14，2026-09-06）：ok=True 也可能带终态 ph——出卡行本身返回
                # (True, "result"/"defeat") 表示"战斗已结束，无卡可出"，此时战斗
                # 提前结束，后续序列步骤（如诺亚 plan 的 cards×2）不应再执行
                # （14:58 现场：演出白屏误判 result → play_cards 提前返回 →
                # 序列 3/3 等 command/card_select 20s 超时 rc=6）。
                if ph in ("defeat", "result"):
                    # ★2026-11-15：原句无条件写"剩余序列跳过"，但在**最后一个原子**
                    #   （出卡本身就是这场的最后一步）时根本没有剩余序列，日志读起来
                    #   像"又被截断了"，而实际上是正常收尾。分成两句。
                    if i >= len(seq):
                        self.summary = ("出卡阶段遇终态（%s）；这是最后一个原子，"
                                        "本场正常收尾" % ph)
                    else:
                        self.summary = ("出卡阶段遇终态（%s，战斗提前结束，"
                                        "剩余序列跳过）" % ph)
                    return self._end(
                        "card_terminal_result" if ph == "result"
                        else "card_terminal_defeat",
                        self.summary, seq=i, phase=ph,
                        turn=step.get("turn"))
                if not ok and ph == "target_select":
                    self.summary = "意外目标弹窗，停止（不盲点；现场已存档）"
                    return self._end("card_target_popup", self.summary,
                                     seq=i, phase=ph, turn=step.get("turn"))
                if not ok and ph == "card_target_mismatch":
                    # 闸门2：坐标与槽不一致 → 已**不点击**并停止（不是"点错了
                    # 再报错"，是"根本没点"）。summary 保持可读，便于现场处理。
                    self.summary = ("出卡目标与检测坐标不一致（闸门2）→ "
                                    "未点击，已停止")
                    return self._end("card_target_mismatch", self.summary,
                                     seq=i, turn=step.get("turn"))
                if not ok and str(ph).startswith(("zone:", "screen:")):
                    code = ("tap_forbidden_zone" if str(ph).startswith("zone:")
                            else "tap_forbidden_screen")
                    self.summary = ("出卡点击被闸门3拦截（%s）→ 停止"
                                    "（出卡必须恰好 3 次，少点会静默卡死）" % ph)
                    return self._end(code, self.summary, seq=i, block=ph,
                                     turn=step.get("turn"))
                if not ok and ph == "tap_not_effective":
                    self.summary = ("出卡前攻击键点击未生效（闸门1 已重试）→ "
                                    "已停止，现场帧已存档")
                    return self._end("tap_not_effective", self.summary, seq=i,
                                     turn=step.get("turn"))
                if not ok:
                    self.summary = "出卡停止：%s（现场已存档）" % ph
                    return self._end("card_stop", self.summary, seq=i,
                                     phase=ph, turn=step.get("turn"))
            else:
                self.summary = ("未知步骤类型: %s（IR 里没有这个 op；"
                                "见 runner/actions.py 的 OPS）" % stype)
                return self._end("step_unknown", self.summary, seq=i, step=stype)
        # 序列完成 → 等结算（dry 跳过：不注入点击、画面不推进，等结算必然 300s 超时）
        if not self.live:
            self._log("[DRY] 演练完成：跳过最终结算等待（dry 不注入点击，画面无法推进）")
            self.summary = ("dry 排练完成（计划结构/手势/时机均通过；"
                            "真实推进需实跑验证）")
            return self._end("dry_done", self.summary)
        ph, last = self._wait(("result",), FINAL_RESULT_TIMEOUT, allow_probe=True)
        if ph == "defeat":
            self.summary = "失败界面：停止操作，等人工撤退（铁律）"
            return self._end("battle_ended_defeat", self.summary, phase=ph)
        if ph == "result":
            self.summary = "单场战斗完成"
            return self._end("ok", self.summary, phase=ph)
        self.summary = "等待结算超时（最后阶段=%s）" % (ph or last)
        return self._end("settle_timeout", self.summary, phase=ph or last)


def main():
    ap = argparse.ArgumentParser(description="P4 计划执行器")
    ap.add_argument("--version", action="store_true", help="打印版本号")
    ap.add_argument("--plan", default=None)
    ap.add_argument("--quest", default=None, help="quest 目录（默认取 plan 上级）")
    ap.add_argument("--live", action="store_true", help="真实注入（默认 dry）")
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--record-frames", default=None, metavar="DIR",
                    help="录制帧包（A7 回放素材）；写 DIR/frames.jsonl + 帧图。"
                         "相对路径按当前目录解析（不拼 --outdir）")
    ap.add_argument("--shadow", action="store_true",
                    help="影子模式（A8）：只读帧、只出决策，绝不注入点击")
    ap.add_argument("--no-wave", action="store_true",
                    help="关掉「战斗场次 N/M」观测（默认开；它只写 trace，"
                         "不参与判定）")
    args = ap.parse_args()
    if args.version:
        from version import (VERSION, VERSION_NAME, VERSION_DATE,
                             RESOLUTION)
        print("Emu-Script v%s (%s · %s) · 适配分辨率 %s"
              % (VERSION, VERSION_NAME, VERSION_DATE, RESOLUTION))
        sys.exit(0)
    if not args.plan:
        ap.error("需要 --plan")
    # 2026-11-07：--plan 之前被**当成目录**用（quest_dir=dirname → 永远读
    # quest_dir/plan.json），于是 `--plan plan.ir.json` 静默跑的是 plan.json。
    # 现在：给的是文件就读那个文件；给的是目录才回落目录里的 plan.json。
    _plan_arg = os.path.abspath(args.plan)
    if os.path.isdir(_plan_arg):
        quest_dir = args.quest or _plan_arg
        plan = load_plan(quest_dir)
    else:
        quest_dir = args.quest or os.path.dirname(_plan_arg)
        if not os.path.exists(_plan_arg):
            print("计划不存在: %s" % _plan_arg)
            sys.exit(6)
        import json as _json
        with open(_plan_arg, "r", encoding="utf-8-sig") as _f:
            plan = _json.load(_f)
        if isinstance(plan, dict):
            plan.setdefault("_path", _plan_arg)
    if plan is None:
        # 修 #9：plan.json 缺失时旧实现直接把 None 交给 PlanRunner → 后续
        # AttributeError 崩溃（无中文提示）；此处快速失败。
        print("计划不存在: %s" % os.path.join(quest_dir, "plan.json"))
        sys.exit(6)
    # outdir 先定下来（trace 与现场帧落在同一个目录里，否则事后对不上）。
    # 注：帧包**不跟着 outdir 走**（2026-11-13 修 #16）——`--record-frames`
    # 自己的相对路径按当前目录解析，与 `--plan`/`--outdir` 口径一致。
    outdir = args.outdir or os.path.join(
        RUN_OUT, "plan_%s" % time.strftime("%Y%m%d_%H%M%S"))
    frames_dir = args.record_frames
    if frames_dir:
        # 2026-11-13 修 #16：相对路径按当前目录解析（不拼 outdir）。
        # 真正的解析在 PlanRunner._resolve_frames_dir 里做（那时 outdir 已定稿），
        # 这里只把用户写的值原样传下去。
        frames_dir = os.path.expanduser(str(frames_dir))
    r = PlanRunner(plan, quest_dir, live=args.live, outdir=outdir,
                   record_frames=frames_dir,
                   shadow=args.shadow, wave=not args.no_wave)
    rc, summary = r.run()
    r.trace.close()
    prune_output_dirs(RUN_OUT)
    # 第一行保持旧格式（rc=... + 中文 summary），避免任何既有解析器失效；
    # reason / trace 另起一行，供人快速定位与机器后续分析。
    print("rc=%d %s" % (rc, summary))
    print("reason=%s trace=%s"
          % (r.reason, getattr(r.trace, "path", None) or "-"))
    sys.exit(rc)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()