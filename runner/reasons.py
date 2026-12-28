# -*- coding: utf-8 -*-
"""S1-A3：失败原因分类学（reason taxonomy）。

## 为什么需要它

旧实现只用整数 rc，而 rc 的语义**不是一一对应**的现场事实：

| rc | 旧实现里的实际成因（至少） |
|---|---|
| 2 | 固定段阶段校验失败 / 结算等待超时 |
| 3 | 战斗提前结束·失败 / 失败界面停止 |
| 6 | 计划为空 / 段库缺失 / 出卡停止 / 未知步骤类型 |

结果是：日志里出现 `rc=6` 时，人要先翻前几十行才知道到底是"缺段库"
（配置错）还是"still_card_select"（现场问题）——前者重跑无用，后者
重跑可能过。**这两种的处置完全不同，却在同一个码里。**

## 做法

把"为什么停"收敛成**稳定字符串码** `code`：

- 每个 code 在 `REASONS` 里登记 `legacy_rc`，因此**旧调用方按 rc 判断
  的行为完全不变**（零破坏，264 项测试照跑）。
- 新调用方按 code 精确分流（例如"段库缺失"直接报配置错误，不重试）。
- code 是**对外契约**：写进 trace、写进 summary 前缀、可被测试断言。

## 纪律

- 新增失败路径**必须**先在这里登记 code，再在调用点用 `_fail(code, ...)`；
  未登记的 code 会 `KeyError`（fail-closed，防止又退回"随手写个 rc"）。
- `legacy_rc` 只增不改：它是给老脚本的兼容层，不是新的分类维度。
"""

from typing import NamedTuple


class ReasonInfo(NamedTuple):
    """一条失败原因的定义。"""

    legacy_rc: int   # 兼容旧 rc 约定（0/2/3/4/5/6/7/99）
    title: str       # 中文短标题（人读，进日志/summary）
    hint: str        # 出现时先查什么（排障指引）


#: code -> 定义。key 是对外契约，禁止随意改名（改名等于破坏 trace 兼容）。
REASONS = {
    # ---------- 正常结束 ----------
    "ok": ReasonInfo(0, "正常结束", "无需处理"),
    "dry_done": ReasonInfo(0, "dry 演练完成", "行为验证需 --live"),

    # ---------- 计划/数据问题（配置错，重跑无用）----------
    "plan_missing": ReasonInfo(6, "计划文件不存在", "查 quest 目录下的 plan.json"),
    "plan_invalid": ReasonInfo(6, "计划结构非法", "查 run() 入参；正常走 load_plan"),
    "plan_empty": ReasonInfo(6, "计划为空或非法", "查 plan.json 的 sequence 是否非空"),
    "segment_missing": ReasonInfo(6, "段库缺失", "查 record_store/<stem>.json 是否导入"),
    "step_unknown": ReasonInfo(6, "未知步骤类型", "查 plan.sequence[].type 拼写"),
    "plan_schema_unsupported": ReasonInfo(
        6, "计划 schema 版本不支持",
        "plan.json 的 schema_version/plan_version 与程序不符（见 runner/actions.py）"),
    "wait_phase_timeout": ReasonInfo(
        2, "等待目标画面超时", "看 trace 的 last 相位；演出过长可调 timeout_s"),
    "select_enemy_bad_index": ReasonInfo(
        6, "select_enemy 的 index 非法", "index 只能是从 1 起（1–3）"),
    "select_enemy_unreadable": ReasonInfo(
        2, "读不到敌方血条，无法确定槽位",
        "看 trace 的 slots/why：no_band=不是战斗面（演出/结算），"
        "not_battle=有血条像素但没槽过门限，可截图后调 cv.json 的 enemy_bars"),
    "select_enemy_no_target": ReasonInfo(
        2, "要选的敌人不存在（index 大于场上活着的敌人数）",
        "计划里的 select_enemy 写死序号，敌人提前死了就会这样；"
        "改成先 select_enemy 再出卡，或把序号调到 ≤ 实际敌数"),
    "cancel_uncalibrated": ReasonInfo(
        6, "cancel 坐标未标定（keymap.cancel 缺 x/y）",
        "进战斗截图标定「返回/取消」按钮一次，写进 gui/keymap.json 的 cancel"),
    "cancel_ineffective": ReasonInfo(
        2, "点了取消但画面相位没变",
        "看 trace 的相位前后值：按钮坐标可能偏了，或当前弹窗不吃这个按钮"),
    "order_change_uncalibrated": ReasonInfo(
        6, "换人坐标未标定（keymap.order_change 缺 slots/confirm）",
        "标定换人面板里前后排 6 个从者位中心 +「进行更替」，写进 keymap.order_change"),
    "order_change_bad_index": ReasonInfo(
        6, "order_change 的 from/to 非法", "只有 1–6（1–3 前排，4–6 后排）"),
    "order_change_panel_not_open": ReasonInfo(
        2, "换人面板不在屏上（order_change 只管在面板里点，不管开面板）",
        "打开面板由**前置原子**负责：先写 use_master_skill{skill:3}（换人服）、"
        "或用开出面板的那个从者技能/场地效果，再写 order_change。"
        "查 trace 的 order_change_panel_missing 分数确认当时画面"),
    "reread_not_in_card_select": ReasonInfo(
        2, "reread_hand 不在选卡相位（读到的手牌一定是错的）",
        "把 reread 放在出卡之前、且确认已进入平铺选卡；否则先 wait/wait_phase"),
    "master_panel_not_open": ReasonInfo(
        2, "御主技能面板没打开（点了两次仍未展开）",
        "面板有展开动画，点击会被吞；已给 1.6s 复检，仍失败则人工看一眼"),
    "master_skill_not_calibrated": ReasonInfo(
        6, "御主技能坐标未标定", "进战斗截图标定 keymap.master_skills（open/1/2/3）"),
    "master_skill_bad_index": ReasonInfo(
        6, "御主技能序号非法", "skill 只能是 1–3"),
    "skill_unavailable": ReasonInfo(
        2, "技能在 CD（灰色）", "换一个技能/等回合；CD 判定见 runner/skill_state.py"),
    "skill_state_unknown": ReasonInfo(
        2, "技能状态读不出（淡出帧/无基线）", "重跑；持续出现则检查 skill_state 基线"),
    "unsupported_atom": ReasonInfo(
        6, "计划里用了执行器还没接的动作原子",
        "该原子已在 IR 里定义（S3-1）但执行器未实现，先从计划里去掉或改回 macro"),
    "support_ref_missing": ReasonInfo(6, "未保存助战参照",
                                      "GUI 点「保存第一行(参照)」后重试"),
    "cv_invalid": ReasonInfo(6, "画面库不合法（S2-B6 闸门）",
                             "cv.json 解析/结构问题；跑 tests.test_cv 看明细"),
    "template_missing": ReasonInfo(6, "必需模板缺失（S2-B6 闸门）",
                                   "标了 required 的判据模板不存在；缺模板会把"
                                   "『未知』当成『否定』静默降级，故拒绝开跑"),

    # ---------- 战斗推进（现场/时序问题，重跑可能过）----------
    "battle_ended_result": ReasonInfo(0, "战斗提前结束·结算", "本场已正常结束"),
    "battle_ended_defeat": ReasonInfo(3, "战斗提前结束·失败", "铁律：撤退，等人工"),
    "segment_phase_failed": ReasonInfo(2, "固定段阶段校验失败",
                                       "查该段入场/退场帧与 anchors"),
    "tap_not_effective": ReasonInfo(2, "点击未生效（闸门1 已重试）",
                                    "闸门1：攻击键点完必须进 card_select；"
                                    "查演出时长/时序（keymap tap_verify_timeout_s、"
                                    "tap_retry_backoff_s）与该手势坐标"),
    "tap_forbidden_zone": ReasonInfo(6, "点击落在禁止区（闸门3）",
                                     "坐标命中静态禁区（令咒/战斗菜单）；"
                                     "查 record_store 手势坐标与该画面"),
    "tap_forbidden_screen": ReasonInfo(6, "禁止画面上一律不点（闸门3）",
                                       "当前画面=行动力回复弹窗/好友申请弹窗"
                                       "（含圣晶石、申请好友入口）；人工接管"),
    "card_terminal_result": ReasonInfo(0, "出卡阶段遇终态·结算", "战斗已结束，剩余序列跳过"),
    "card_terminal_defeat": ReasonInfo(3, "出卡阶段遇终态·失败", "铁律：撤退，等人工"),
    "card_target_popup": ReasonInfo(4, "意外目标弹窗", "不盲点；查现场帧 target_popup"),
    "card_stop": ReasonInfo(6, "出卡停止", "查 phase 与手牌识别；常见=缺卡/still_card_select"),
    "card_target_mismatch": ReasonInfo(6, "出卡目标与坐标不一致",
                                       "闸门2：检测到的卡坐标偏离该槽标定中心，"
                                       "点下去会点到别的卡；查 card_find 与 "
                                       "keymap.card_slots_layout"),
    "settle_timeout": ReasonInfo(2, "结算等待超时", "查最终阶段；演出过长或未进结算"),
    "wave_boundary_unexpected": ReasonInfo(
        2, "面边界分歧（计划落后于现实）",
        "本回合还没出卡，右上「战斗场次」已经跳数：剩余原子是按旧面写的"
        "（技能/目标都对不上），已停止不盲点。查 plan 的回合数与关卡面数是否"
        "一致（runner/quest_data.py --plan 可离线体检）；重跑前先人工看一眼现场"),

    # ---------- 人为/异常 ----------
    "user_stop": ReasonInfo(5, "用户停止", "主动停止，正常"),
    "exception": ReasonInfo(99, "未捕获异常", "查 traceback 与 trace.jsonl 末条"),
}


def rc_of(code):
    """code → 兼容的 legacy rc。

    未登记即 `KeyError`：这是**故意的**。旧实现的教训就是"随手写个 rc 数字"，
    结果同一码混多种成因。fail-closed 逼着先登记再使用。
    """
    try:
        return REASONS[code].legacy_rc
    except KeyError:
        raise KeyError(
            "未登记的失败原因码 %r；请先在 runner/reasons.py 的 REASONS 里登记"
            "（含 legacy_rc / title / hint），再到调用点用 _fail(code, ...)。"
            % (code,))


def title_of(code):
    """code → 中文短标题（未登记时返回 code 本身，日志用不抛）。"""
    info = REASONS.get(code)
    return info.title if info else code


def hint_of(code):
    """code → 排障提示（未登记时返回空串）。"""
    info = REASONS.get(code)
    return info.hint if info else ""


def is_failure(code):
    """该 code 是否算"失败"（legacy_rc 非 0 即失败；对账用）。"""
    return rc_of(code) != 0


def all_codes():
    """全部已登记 code（测试用：保证调用点不越界）。"""
    return tuple(REASONS.keys())
