# -*- coding: utf-8 -*-
"""战斗画面阶段分类器（路线 A 状态机的基础）。

阶段定义（依据本会话实测）：
- command      ：技能/行动选择界面。特征：右下角蓝色圆形"攻击"按钮
                 （R<100, 60<=G<=150, B>100，区域 1350..1600 x 600..900，
                 实测约 11000+ 像素命中）。
- card_select  ：选卡界面。特征：攻击按钮消失；底部 y560..780 出现 5 张
                 指令卡（高饱和彩色像素，按 200px 桶分布，>=4 桶超过阈值）。
- bond_up      ：羁绊等级提升面板（2026-09-05 月光关现场）：结算"战斗结果"页
                 弹出的全屏金色横幅弹窗，点击任意处继续（模板 anchors/bond_up_banner.png）。
- other        ：以上都不满足（结算/主界面/弹窗/未知），后续用锚点扩展细分。

另提供：
- frames_differ(img1, img2)：画面变化比例（用于"点击后确认生效"与等待稳定）。
- profile(paths)：打印各帧特征值，供阈值调参（新增界面时先跑这个）。
"""
import copy
import json
import os
import sys
import numpy as np
import cv2

# S2-B1：画面库（cv.json）。数值全部搬进数据，判定顺序仍在本文件。
# 加载失败/文件缺失 → 本文件的类属性兜底（= B1 之前的行为），绝不因此崩。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv as cv_lib  # noqa: E402


def _skill_ref_score(img, x, y, ref, cfg):
    """技能图标区域 vs "未释放参考模板"：返回匹配得分（0~1）。
    模板通常 80x80，取 ROI 半径 = max(40, 模板边长一半) 保证覆盖。"""
    rh, rw = ref.shape[:2]
    rr = max(40, max(rh, rw) // 2)
    h, w = img.shape[:2]
    x1, y1 = max(0, int(x) - rr), max(0, int(y) - rr)
    x2, y2 = min(w, int(x) + rr), min(h, int(y) + rr)
    roi = img[y1:y2, x1:x2]
    if roi.shape[0] < rh or roi.shape[1] < rw:
        return 0.0
    res = cv2.matchTemplate(roi, ref, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def skill_state(img, x, y, radius=35, cfg=None, key=None):
    """技能图标状态：ready(可释放) / used(已释放变灰暗)。
    保留自旧链路（deprecated；新执行器已不依赖技能状态）。"""
    cfg = cfg or PhaseConfig()
    if key and cfg.skill_refs:
        ref_file = cfg.skill_refs.get(key)
        if ref_file:
            ref_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "..", "anchors",
                ref_file)
            if os.path.exists(ref_path):
                ref = load_frame(ref_path)
                if _skill_ref_score(img, x, y, ref, cfg) >= cfg.skill_ref_tpl_score:
                    return "ready"
    h, w = img.shape[:2]
    x1, y1 = max(0, int(x) - radius), max(0, int(y) - radius)
    x2, y2 = min(w, int(x) + radius), min(h, int(y) + radius)
    sub = img[y1:y2, x1:x2].astype(int).reshape(-1, 3)
    v = sub.max(axis=1)
    mn = sub.min(axis=1)
    bright = float(v.mean())
    sat = float((v - mn).mean())
    if bright >= cfg.skill_bright_min or sat >= cfg.skill_sat_min:
        return "ready"
    return "used"


class PhaseConfig:
    # 蓝色攻击按钮圆盘检测（2026-09-01 终版，去模板）：
    # 旧法（wide 像素+旧关模板双条件）被当前版本UI击穿：wide 区吃进卡5蓝色
    # "技击"卡面+右上"战斗速度"蓝按钮（选卡帧 attack_px 9117 落入 command 带）；
    # 旧攻击模板对当前按钮（中心约(1420,770)、被御主技能面板部分覆盖）仅 0.222。
    # 实测圆盘 (1420,770) r60：command=5768 / 选卡帧=1255（4.6倍分离）→ 无需模板。
    attack_center = (1420, 770)
    attack_radius = 60
    attack_min_px = 3000
    attack_max_px = 30000
    # 攻击圆盘结构模板（2026-09-03 第7轮：入场动画误判 command 修复）。
    # 只按"圆盘区蓝像素≥3000"单条件会被战斗入场动画的蓝色水纹击穿——07:20 实机：
    # 入场帧 attack_px=4026（水纹，无圆盘/无技能键）→ 被判 command → 段首第一个
    # 技能点击在入场动画期丢失。改为双条件：蓝像素 + 圆盘模板
    # （模板=当前 UI 实采真 command 帧 work/np_now.png 裁剪 (1370,710)-(1480,820)）。
    # 实测分离：真 command 1.000 / 入场水纹 0.195 / 选卡 0.344 / 演出白闪 0.148 /
    # 报酬页 0.165 / 助战列表 0.228 → 阈值 0.60（余量 0.256）。
    attack_disc_template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "..", "anchors", "attack_disc.png")
    attack_disc_score = 0.60
    attack_disc_region = (1300, 640, 1580, 900)
    # 模板缺失时的回退分（cv.json 的 attack_disc_missing_score）：1.0 = 退回
    # "蓝像素单条件"的旧行为，0.0 = 模板缺失即判不了 command（fail-closed）。
    attack_disc_missing_score = 1.0
    # 注：2026-09-01 前旧"宽区蓝像素 + 攻击模板"双条件已彻底移除；
    # anchors/templates/s12_r1_attack_1_0.png 为历史遗留（无代码引用）。
    # 指令卡区域与桶配置（2026-08-31 本关校准：真实选卡帧最低桶 3795；
    # 非选卡帧（演出/按钮行）最高桶 2378，阈值 3000 拉开两类）。
    # B2（2026-09-05）：旧区 (280,560,1480,780) 完全排除卡1（新几何中心 x=180，
    # 文本带 85..275 全部 <280）、且截断卡5（右缘 1555>1480）——桶计数结构性
    # 依赖"卡2-4 恰好贡献 4 桶"。改为覆盖五卡全带 (60..1560)，桶宽 250。
    # 阈值复核：真选卡帧 6 桶均 ≥4300；非选卡帧 ≤1480（见 09-05 帧校验）。
    card_region = (60, 560, 1560, 780)
    card_buckets = 6
    card_bucket_min_px = 3000
    card_bucket_need = 4
    # "鲜艳像素"定义：明度高且饱和度高，排除金色（技能/宝具按钮）
    vivid_v = 190
    vivid_s = 120
    # 画面变化判定
    diff_threshold = 60
    diff_stride = 8
    changed_fraction = 0.15      # 全局切换阈值（>该比例视为界面切换）
    local_changed_fraction = 0.06  # 局部确认阈值（单按钮/单卡变化仅占局部 10% 左右）
    stable_fraction = 0.12       # < 该比例视为画面稳定（动画噪声上限约 0.09）
    # 结算界面判定：全帧亮像素(v>=200)比例
    result_bright_min = 0.45
    bright_stride = 4
    # 失败续关界面：整帧缩略模板匹配
    defeat_template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "..", "anchors", "defeat_screen.png")
    defeat_tpl_score = 0.75
    # 胜利结算界面：暗色为主，需模板识别
    victory_template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "anchors", "victory_screen.png")
    victory_tpl_score = 0.75
    # 战斗结果横幅
    result_banner_template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "..", "anchors", "result_banner.png")
    result_banner_score = 0.6
    result_banner_region = (600, 10, 1010, 120)
    # "请选择对象"目标选择弹窗
    target_template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "..", "anchors", "target_dialog.png")
    target_tpl_score = 0.7
    # 技能图标明暗判定（deprecated 保留）
    skill_bright_min = 150
    skill_sat_min = 80
    skill_refs = {"d": "d_unreleased.png"}
    skill_ref_tpl_score = 0.6
    # 通用暗屏弹窗
    overlay_bright_min = 0.16
    overlay_bright_max = 0.25
    # "状态变化"弹窗
    popup_template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "anchors", "status_popup.png")
    popup_tpl_score = 0.6
    # 『设定选择顺序』设置弹窗（2026-09-13 第 25 轮审查修复 #3）：助战列表顶栏误点
    # "等级顺序"排序按钮弹出的模态设置弹窗（"设定选择顺序 / 可以切换排序标准的条件"
    # + 登录/等级/生命值/攻击力顺序 + 取消/确定）。它覆盖在选卡/助战画面之上，
    # 整帧 classify 曾被判 **card_select**（实测 bright 0.162 / attack_px 11016 /
    # 6 桶全过）→ plan_runner._wait(("card_select")) 会接受该画面并开始"出卡"点击，
    # 点击全落在弹窗上（可能改排序/误点确定）。判据=标题带模板
    # anchors/sort_dialog_title.png（实采 (687,55)-(915,102)），实测本帧 1.000 /
    # 27 张其它证据帧 ≤0.228（阈值 0.60）→ 归 **popup**（调用方按弹窗处理：
    # plan_runner 自动 BACK 关闭，battle_loop._support_select 关闭后继续）。
    sort_dialog_template = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "anchors", "sort_dialog_title.png")
    sort_dialog_score = 0.60
    sort_dialog_region = (400, 40, 1300, 120)
    # 「请选择对象」目标选择模态（2026-11-08 真机）：某个技能点完会要求选一名
    # 己方（现场=御主技能3），选之前画面整屏压暗、只剩「请选择对象」标题。
    # 判据=**纯文字带**模板 anchors/select_target_title.png（52x194，
    # 从真模态帧裁 (706,214)-(900,266)，只含「请选择对象」六个白字）。
    # 2026-11-13 重裁（旧模板 49x217 把标题右侧暗背景也裁进去了）：
    #   实测分离 模态帧 1.000 / 389 张 work 帧第 13 名 0.476（=余量 0.524），
    #   旧模板余量只有 0.274（「技能使用」弹窗白字能打到 0.726，阈值 0.70 压不住）。
    # ★区域必须用 mid (520,190)-(900,278)：收到旧值 800 右边界会把模板右半切掉，
    #   12 张真模态帧全部掉到 0.264（一个都检不出）。
    # ★为什么必须判据先过才点立绘：模态没出现时那个坐标上是**战斗中的从者立绘**，
    #   点中会弹「宝具详细」把整回合卡死（2026-11-08 15:20 现场）。
    select_target_template = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "anchors", "select_target_title.png")
    select_target_tpl_score = 0.70
    select_target_region = (520, 190, 900, 278)
    # 换人面板（御主技能「换人服」= 换人技能点开后的前后排选择框，2026-12-13）。
    # 判据=**纯文字带**模板 anchors/order_change_title.png（34x686，从真面板帧
    # (470,188) 裁，只含「请从首发成员和候补成员中，分别挑选1名想要交换的成员」一行白字）。
    # 实测分离（区域 (430,175)-(1180,240)，1600x900）：
    #   正样本 62 张（标定目录 03_swap_dialog/after1s/07a/07b/04_slots_marked/
    #   06_sel_front1/08_sel_card2 + calib_swap_live 的 _select_target）**全部 ≥0.939**；
    #   真负样本 682 张（work/ tests/ quests/ 全部 1600x900 帧）**最高 0.452**
    #   （tests/fixtures/support_frame_0908_ref.png），第 2 名 0.392 → 阈值 0.70 余量 0.239。
    # ★用途：`order_change` 执行器**只负责在面板里点击**，开面板由前置原子负责
    #   （御主服技能 / 从者技能 / 场地效果都可能开它），所以点槽位之前必须用这条
    #   判据确认面板**真的在屏上**——面板不在时那两个坐标落在从者立绘上，
    #   点中会弹「宝具详细」把回合卡死。
    #   （2026-12-13 之前这里还兼着"别重复开面板"的用途：旧版 order_change 会自己
    #   点 `master:open`，toggle 把面板点关 → 等 command 超时 → wz_jg_s1 第 3/4
    #   原子中断。职责收窄后那部分已删除，判据本身留着当门禁。）
    # ★面板的相位归类是 **other**（bright 0.114 < overlay_bright_min 0.16），
    #   所以**不能**拿 popup 判据去等它，必须用这条独立判据。
    order_change_template = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "anchors", "order_change_title.png")
    order_change_tpl_score = 0.70
    order_change_region = (430, 175, 1180, 240)
    # 羁绊等级提升面板（2026-09-05 月光关现场）：结算"战斗结果"页弹出的全屏金色
    # 横幅弹窗（"牵绊等级提升"+从者艺术图，点击任意处继续，画面提示"请点击游戏
    # 界面"）。模板=实采现场帧横幅带 (360,72)-(1420,300)（anchors/bond_up_banner.png，
    # 只取金色文字带，避开任一侧从者艺术图）。实测分离：面板帧 1.000 / 无面板
    # 战斗结果页 0.071 / command 0.096 / 选卡 -0.017 / 助战 -0.175 /
    # AP弹窗 0.172 / 地图 -0.005 → 阈值 0.60（余量 0.43）。
    # C15（2026-09-06 第十八轮·补）：诺亚关面板样式不同——"与从者的牵绊"黑面板
    # + 5 从者头像石板（2026-09-06 15:15 现场，循环中断后结算截图；用户 09-05
    # 月光关的 bond_up_live.png 同为黑面板样式，result_page_live.png 亦同）→
    # 金色横幅模板分离度 0.292 完全失效。新增标题带模板
    # anchors/bond_up_title.png（"▶▶与从者的牵绊"金色标题带 (100,195)-(520,255)），
    # 两关面板帧 0.997~1.000 / command 0.279 / 出卡 0.214 / 白屏 0.290 →
    # 阈值 0.60（余量 0.31）。bond_up 判定改为**多模板任一命中**。
    bond_up_template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "..", "anchors", "bond_up_banner.png")
    bond_up_tpl_score = 0.60
    bond_up_region = (360, 72, 1420, 300)
    bond_up_title_template = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "anchors", "bond_up_title.png")
    bond_up_title_score = 0.60
    bond_up_title_region = (100, 195, 1550, 260)
    # C16（2026-11-16 弓冠关现场）：第三种样式——金色「牵绊等级提升」大字横幅
    # **压在"战斗结果"页上**，横幅位置/缩放与月光关那版都不同（旧横幅模板对
    # 该帧只有 0.5456 < 0.60，标题带模板更低）→ 判 other → `_wait(command)`
    # 空耗到 `after_cards_timeout`，rc=6 停循环（loop_20261116_152452/battle_06，
    # 15:55:24 点了一次面板仍被算作 other，15:57:56 超时；实际战斗已打赢）。
    # 新增第三模板 anchors/bond_up_banner2.png = 该帧文字带 (600,95)-(1560,305)，
    # 只取"牵绊等级提升"六个大字，避开两侧从者立绘。
    # 实测分离（201 帧，含 3 个 loop_* 帧包全部 battle 帧）：本样式面板帧 13 帧
    # 全部 1.000；其余 188 帧最高只有 0.166 → 与另两个通道共用
    # `bond_up_tpl_score = 0.60` 这个门槛（余量 0.43，不需要单独阈值）。
    bond_up_banner2_template = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..", "anchors", "bond_up_banner2.png")
    bond_up_banner2_region = (300, 60, 1600, 320)
    # 技能A增益图标（deprecated 保留）
    buff_template = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "..", "anchors", "buff_skillA.png")
    buff_tpl_score = 0.55
    buff_region = (650, 760, 1250, 880)

    # ---- S2-B4：分辨率自适应 ----
    #: 上面的区域/中心/半径是按这个分辨率标定的（cv.json 的 resolution）
    ref_resolution = (1600, 900)
    #: 模板按帧宽缩放的比例（1.0 = 基准分辨率；scaled() 会改这个值）
    tpl_scale = 1.0

    # ---- S2-B1：从画面库装配 ----
    def __init__(self, data=None, res=None):
        """把 `cv.json` 的数值装到本实例上；上面的类属性只是**兜底默认值**。

        - `data`：直接给一份画面库 dict（测试/回放用）；不给就读 `cv.json`。
        - 文件缺失/解析失败/结构不对 → 静默保持类属性（旧行为），
          原因在 `cv_lib.last_error()`，**不在这里抛**（感知层不许因配置崩）。
        - 认不出的键记进 `self.cv_unknown`（拼写错误必须可见，见 `cv.validate`）。
        """
        self.cv_unknown = ()
        self.cv_loaded = False
        self.ref_resolution = self.ref_resolution or (1600, 900)
        try:
            if not isinstance(data, dict):
                data = cv_lib.load()
            if not data:
                return
            use_res = res or data.get("resolution") or cv_lib.REF_RES
            self.ref_resolution = tuple(use_res)
            unknown = []
            for k, v in cv_lib.values(data, res=use_res).items():
                if k in _CONFIG_ATTRS:
                    setattr(self, k, v)
                else:
                    unknown.append(k)
            self.cv_unknown = tuple(sorted(unknown))
            self.cv_loaded = True
        except Exception:      # noqa: BLE001 - 配置坏了只能退回类属性
            self.cv_unknown = ()


#: 图像区域类属性（B4 缩放时按帧宽/高分别换算）
_REGION_ATTRS = ("attack_disc_region", "card_region", "result_banner_region",
                 "sort_dialog_region", "select_target_region", "bond_up_region",
                 "bond_up_title_region", "bond_up_banner2_region", "buff_region",
                 "order_change_region")
#: 像素**计数**类属性（按面积比缩放：同一画面在 720p 上的鲜艳像素数只有 1600p 的 0.64 倍）
_COUNT_ATTRS = ("attack_min_px", "attack_max_px", "card_bucket_min_px")


def _scaled_config(cfg, w, h):
    """按帧尺寸把配置缩放到位；同尺寸/坏帧 → 原配置（幂等）。

    S2-B4：区域按 (w/ref_w, h/ref_h) 各自缩放，半径按宽比、像素计数按面积比，
    模板按帧宽比缩放（`tpl_scale`）。这样 1280x720 的真机帧也能照常识别，
    不用重标定一整套区域。
    """
    try:
        ref = tuple(getattr(cfg, "ref_resolution", (1600, 900)))
        if not w or not h or (int(w), int(h)) == (int(ref[0]), int(ref[1])):
            return cfg
        sx, sy = float(w) / ref[0], float(h) / ref[1]
        area = sx * sy
        out = copy.copy(cfg)
        for attr in _REGION_ATTRS:
            v = getattr(cfg, attr, None)
            if isinstance(v, (tuple, list)) and len(v) == 4:
                setattr(out, attr, (int(round(v[0] * sx)), int(round(v[1] * sy)),
                                    int(round(v[2] * sx)), int(round(v[3] * sy))))
        c = getattr(cfg, "attack_center", None)
        if isinstance(c, (tuple, list)) and len(c) == 2:
            out.attack_center = (int(round(c[0] * sx)), int(round(c[1] * sy)))
        r = getattr(cfg, "attack_radius", None)
        if isinstance(r, (int, float)) and not isinstance(r, bool):
            out.attack_radius = int(round(r * sx))
        for attr in _COUNT_ATTRS:
            v = getattr(cfg, attr, None)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                setattr(out, attr, int(round(v * area)))
        out.tpl_scale = float(getattr(cfg, "tpl_scale", 1.0)) * sx
        # 标记"这份配置已经是按该尺寸缩放过的"——否则 classify→features
        # 会各缩一次（实测 720p 下区域被缩两次，全部判 other）
        out._scaled_for = (int(round(w)), int(round(h)))
        return out
    except Exception:      # noqa: BLE001 - 缩放失败就按原配置跑（宁可粗也不炸）
        return cfg


def _cfg_for(img, cfg):
    """取"适配这一帧尺寸"的配置（classify 与各打分函数的统一入口）。

    **幂等**：已经按该尺寸缩放过的配置原样返回（否则 classify→features 会
    各缩一次）。
    """
    try:
        key = (int(img.shape[1]), int(img.shape[0]))
        if getattr(cfg, "_scaled_for", None) == key:
            return cfg
        return _scaled_config(cfg, key[0], key[1])
    except Exception:      # noqa: BLE001
        return cfg


#: 运行期推导值，**不是**画面库数据（cv.json 里不该出现，也不许被覆盖）：
#: - ref_resolution：来自 cv.json 的 resolution
#: - tpl_scale：B4 按帧宽算出来的模板缩放比
_RUNTIME_ATTRS = frozenset({"ref_resolution", "tpl_scale"})

#: 可被画面库覆盖的属性名（= PhaseConfig 的类属性里所有非下划线、非可调用的，
#: 去掉运行期推导值）
_CONFIG_ATTRS = frozenset(
    k for k, v in vars(PhaseConfig).items()
    if not k.startswith("_") and not callable(v)) - _RUNTIME_ATTRS


def load_frame(path):
    # 用 np.fromfile + imdecode：cv2.imread 在 Windows 上打不开中文/空格路径
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise IOError("cannot read image: %s" % path)
    return img


def load_frame_alpha(path):
    """保留 alpha 通道的加载（np.fromfile + IMREAD_UNCHANGED；2026-09-13 修 #19）。

    用途：Chaldea 纹章库图标（32bit RGBA）需要 alpha 蒙版——`load_frame` 走
    IMREAD_COLOR 会丢 alpha。旧实现在 gui/emblem_match._asset 与
    benchmark_emblem_lib.load_alpha 里用 `cv2.imread`，与工程约定
    （KB 教训#3 / B4：一律 np.fromfile + imdecode，兼容中文/空格路径）不一致；
    实测该路径当前可用，此处统一到同一入口。"""
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise IOError("cannot read image: %s" % path)
    return img


_TPL_CACHE = {}


def _tpl(path, cfg):
    """取模板（按配置的 tpl_scale 缩放）；拿不到就记进 `_MISSING_TLS`。

    S2-B6：**"模板缺失"与"模板没命中"必须分开**。旧实现两者都变成 0 分，
    调用方无法区分"这个画面没出现"和"我根本判不了这个画面"。
    """
    tpl = _load_tpl(path, getattr(cfg, "tpl_scale", 1.0))
    if tpl is None:
        _MISSING_TLS.append(path)
    return tpl
#: S2-B6：本轮 classify 里加载失败的模板（"未知"必须可见，不能当成"否定"）。
#: 单线程轮询模型（plan_runner/GUI 都是串行），所以用模块级列表足够；
#: classify 入口清空、出口写进 feat["missing_tpl"]。
_MISSING_TLS = []


def _load_tpl(path, scale=1.0):
    """模板缓存（2026-09-13 修 #14；S2-B4 支持按帧宽缩放）。

    classify() 每帧要 decode 7~8 张模板（target/popup/sort_dialog/bond_up×2/
    defeat/victory/result_banner/attack_disc）→ 轮询期每帧重复磁盘 IO+解码，
    是该路径的主要 CPU 开销。按 (路径, mtime, size, scale) 缓存；模板数量固定
    （<20），无需淘汰。

    `scale`（S2-B4）：模板是按基准分辨率裁的，换分辨率时按帧宽比缩放后匹配，
    而不是把同一张 1600p 模板硬贴到 1280p 画面上（那会全部漏检）。
    文件缺失/损坏 → None（调用方按"该通道 0 分"处理，与旧行为一致）。
    """
    try:
        st = os.stat(path)
    except OSError:
        _MISSING_TLS.append(path)
        return None
    scale = round(float(scale or 1.0), 4)
    key = (st.st_mtime_ns, st.st_size, scale)
    hit = _TPL_CACHE.get(path)
    if hit is not None and hit[0] == key:
        return hit[1]
    try:
        tpl = load_frame(path)
    except Exception:
        _MISSING_TLS.append(path)
        return None
    if abs(scale - 1.0) > 1e-3:
        try:
            h, w = tpl.shape[:2]
            nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
            interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
            tpl = cv2.resize(tpl, (nw, nh), interpolation=interp)
        except Exception:      # noqa: BLE001 - 缩放失败就按原尺寸匹配
            tpl = load_frame(path)
    _TPL_CACHE[path] = (key, tpl)
    return tpl


def _nan0(v):
    """NaN 守卫（2026-09-05 C5）：TM_CCOEFF_NORMED 对平坦模板/空白搜索区返回
    NaN（与阈值比较恒 False → 静默"未命中"）；统一转 0.0。"""
    return 0.0 if v != v else float(v)


def features(img, cfg=None):
    """返回特征 dict：attack_px(圆盘) / card_bucket_counts / size。
    C6（2026-09-05）：空帧/坏帧（None/0 尺寸/非 3 通道）返回全零特征，
    classify 自然落 other，不再除零/越界崩溃。"""
    cfg = cfg or PhaseConfig()
    if img is not None and getattr(img, "ndim", 0) == 3 and img.size:
        cfg = _cfg_for(img, cfg)          # S2-B4：区域按帧尺寸缩放
    if img is None or img.ndim != 3 or img.size == 0:
        return {"size": (0, 0), "attack_px": 0,
                "card_bucket_counts": [0] * cfg.card_buckets,
                "bright_frac": 0.0}
    h, w = img.shape[:2]

    r, g, b = img[..., 2].astype(int), img[..., 1].astype(int), img[..., 0].astype(int)
    m = (b > 100) & (r < 100) & (g >= 60) & (g <= 150)
    cx, cy = cfg.attack_center
    rr = cfg.attack_radius
    yy, xx = np.ogrid[:h, :w]
    disc = ((xx - cx) ** 2 + (yy - cy) ** 2) <= rr * rr
    attack_px = int((m & disc).sum())

    x1, y1, x2, y2 = cfg.card_region
    x1, y1 = min(x1, w - 1), min(y1, h - 1)
    x2, y2 = min(x2, w), min(y2, h)
    sub = img[y1:y2, x1:x2].astype(np.int16)
    r, g, b = sub[..., 2], sub[..., 1], sub[..., 0]
    v = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    vivid = (v >= cfg.vivid_v) & ((v - mn) >= cfg.vivid_s)
    gold = (r > 200) & (g > 140) & (b < 130)
    mask = vivid & (~gold)
    bw = (x2 - x1) // cfg.card_buckets
    counts = [int(mask[:, i * bw:(i + 1) * bw].sum())
              for i in range(cfg.card_buckets)]

    # 全帧亮像素比例（结算界面偏亮，战斗界面偏暗）
    small = img[::cfg.bright_stride, ::cfg.bright_stride].astype(np.int16)
    v = np.maximum(np.maximum(small[..., 2], small[..., 1]), small[..., 0])
    bright_frac = float((v >= 200).sum()) / float(v.size)

    return {"size": (w, h), "attack_px": attack_px,
            "card_bucket_counts": counts, "bright_frac": round(bright_frac, 3)}


def _defeat_score(img, cfg):
    cfg = _cfg_for(img, cfg)
    """失败续关界面整帧缩略模板匹配；模板缺失返回 0。"""
    tpl = _tpl(cfg.defeat_template, cfg)
    if tpl is None:
        return 0.0
    small_t = cv2.resize(tpl, (400, 225))
    small_i = cv2.resize(img, (400, 225))
    res = cv2.matchTemplate(small_i, small_t, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def _victory_score(img, cfg):
    cfg = _cfg_for(img, cfg)
    """胜利结算界面整帧缩略模板匹配；模板缺失返回 0。"""
    tpl = _tpl(cfg.victory_template, cfg)
    if tpl is None:
        return 0.0
    small_t = cv2.resize(tpl, (400, 225))
    small_i = cv2.resize(img, (400, 225))
    res = cv2.matchTemplate(small_i, small_t, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def _target_score(img, cfg):
    """**deprecated（2026-11-13）**：整帧上段缩放匹配 `anchors/target_dialog.png`。

    ⚠ 这个模板的内容其实是「状态变化详细 Buff&Debuff」弹窗，**不是**「请选择对象」：
    实测真模态帧上只有 -0.028 / 389 张 work 帧最高 0.332，阈值 0.7 下永远不命中
    （= `classify` 的 target_select 分支曾是死代码）。判据已改用
    `select_target_score`（纯文字带模板），本函数只为兼容旧调用者保留。
    """
    cfg = _cfg_for(img, cfg)
    tpl = _tpl(cfg.target_template, cfg)
    if tpl is None:
        return 0.0
    small_t = cv2.resize(tpl, (500, 325))
    h = img.shape[0]
    y1, y2 = min(50, h - 1), min(850, h)
    small_i = cv2.resize(img[y1:y2, :], (800, 400))
    res = cv2.matchTemplate(small_i, small_t, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def _popup_score(img, cfg):
    cfg = _cfg_for(img, cfg)
    """"状态变化"弹窗整帧缩略模板匹配；模板缺失返回 0。"""
    tpl = _tpl(cfg.popup_template, cfg)
    if tpl is None:
        return 0.0
    small_t = cv2.resize(tpl, (400, 225))
    small_i = cv2.resize(img, (400, 225))
    res = cv2.matchTemplate(small_i, small_t, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def sort_dialog_score(img, cfg=None):
    """『设定选择顺序』设置弹窗标题带模板分（2026-09-13 修 #3；模板缺失 → 0.0）。
    实测：本帧 1.000 / 27 张其它证据帧 ≤0.228（阈值 0.60）。"""
    cfg = _cfg_for(img, cfg or PhaseConfig())
    tpl = _tpl(cfg.sort_dialog_template, cfg)
    if tpl is None:
        return 0.0
    x1, y1, x2, y2 = cfg.sort_dialog_region
    h, w = img.shape[:2]
    x1, y1 = min(x1, w - 1), min(y1, h - 1)
    x2, y2 = min(x2, w), min(y2, h)
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def select_target_score(img, cfg=None):
    """「请选择对象」目标选择模态的标题带模板分（模板缺失 → 0.0）。

    2026-11-08 真机实测：模态帧 1.000 / 86 张其它证据帧 ≤0.412（阈值 0.70）。
    只在"点完需要选目标的技能之后"调用；命中才允许点从者立绘。
    """
    cfg = _cfg_for(img, cfg or PhaseConfig())
    tpl = _tpl(cfg.select_target_template, cfg)
    if tpl is None:
        return 0.0
    x1, y1, x2, y2 = cfg.select_target_region
    h, w = img.shape[:2]
    x1, y1 = min(x1, w - 1), min(y1, h - 1)
    x2, y2 = min(x2, w), min(y2, h)
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def order_change_score(img, cfg=None):
    """换人面板（前后排选择框）的标题带模板分（模板缺失 → 0.0）。

    2026-12-13 真机实测（区域 (430,175)-(1180,240)，1600x900）：
    62 张面板帧全部 ≥0.939（多数 1.000）/ 682 张其它证据帧最高 0.452
    （阈值 0.70，余量 0.239）。

    用途是给 `order_change` 执行器当门禁：面板在屏上才允许点那两个槽位。
    面板不在时，槽位坐标落在战斗画面的从者立绘上，点中会弹「宝具详细」。
    """
    cfg = _cfg_for(img, cfg or PhaseConfig())
    tpl = _tpl(cfg.order_change_template, cfg)
    if tpl is None:
        return 0.0
    x1, y1, x2, y2 = cfg.order_change_region
    h, w = img.shape[:2]
    x1, y1 = min(x1, w - 1), max(0, min(y1, h - 1))
    x2, y2 = min(x2, w), min(y2, h)
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


#: bond_up 的三个模板通道 (模板属性, 区域属性)；任一命中即算面板帧
_BOND_UP_CHANNELS = (("bond_up_template", "bond_up_region"),
                     ("bond_up_title_template", "bond_up_title_region"),
                     ("bond_up_banner2_template", "bond_up_banner2_region"))


def _bond_up_score(img, cfg=None):
    """羁绊等级提升面板模板匹配（多模板任一命中；模板缺失该通道返回 0）。

    C15（2026-09-06）：诺亚关面板样式与月光关金色横幅不同（"与从者的牵绊"
    黑面板+从者头像石板）→ 旧单模板分离度 0.292 失效；新增标题带模板
    anchors/bond_up_title.png。实测：诺亚/月光面板帧 0.997~1.000 /
    command 0.279 / 出卡 0.214 / 白屏 0.290。

    C16（2026-11-16）：弓冠关第三种样式（金色大字横幅压在"战斗结果"页上）
    对上面两个模板都不到阈值（旧横幅 0.5456 < 0.60）→ 新增第三通道
    bond_up_banner2。201 帧实测：该样式 13 帧全 1.000，其余最高 0.166。
    """
    cfg = _cfg_for(img, cfg or PhaseConfig())
    h, w = img.shape[:2]
    best = 0.0
    for tpl_attr, region_attr in _BOND_UP_CHANNELS:
        tpl = _tpl(getattr(cfg, tpl_attr, None), cfg)
        region = getattr(cfg, region_attr, None)
        if tpl is None or not region or len(region) != 4:
            continue
        x1, y1, x2, y2 = region
        x1, y1 = min(x1, w - 1), min(y1, h - 1)
        x2, y2 = min(x2, w), min(y2, h)
        sub = img[y1:y2, x1:x2]
        if sub.shape[0] >= tpl.shape[0] and sub.shape[1] >= tpl.shape[1]:
            res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
            best = max(best, _nan0(res.max()))
    return best


def buff_active(img, cfg=None):
    """技能A增益是否已生效（deprecated 保留）。"""
    cfg = _cfg_for(img, cfg or PhaseConfig())
    tpl = _tpl(cfg.buff_template, cfg)
    if tpl is None:
        return False
    x1, y1, x2, y2 = cfg.buff_region
    h, w = img.shape[:2]
    x2, y2 = min(x2, w), min(y2, h)
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return False
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max()) >= cfg.buff_tpl_score


def _attack_disc_score(img, cfg):
    cfg = _cfg_for(img, cfg)
    """攻击圆盘结构模板匹配（当前 UI 实采 anchors/attack_disc.png；
    2026-09-03 第7轮）。与 attack_px 双条件共用：防"战斗入场动画蓝色水纹"
    假阳性（07:20 实机：入场帧 attack_px=4026 无圆盘却被判 command →
    段首首个技能点击丢失）。模板缺失时回退 1.0（蓝像素单条件旧行为）。"""
    tpl = _tpl(cfg.attack_disc_template, cfg)
    if tpl is None:
        # 模板缺失 → 回退分（cv.json attack_disc_missing_score，默认 1.0 =
        # 退回"蓝像素单条件"旧行为；置 0.0 则模板缺失时不再判 command）
        return float(getattr(cfg, "attack_disc_missing_score", 1.0))
    x1, y1, x2, y2 = cfg.attack_disc_region
    h, w = img.shape[:2]
    x1, y1 = min(x1, w - 1), min(y1, h - 1)
    x2, y2 = min(x2, w), min(y2, h)
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def np_cards(img, cfg=None):
    """检测宝具(NP)卡：普通卡上方的金色卡（y270-430、x240 起避免左缘头像金框）。
    2026-09-01 实机联调修正：旧带 270..580 会吃进"100% 暴击星"金色行（y430-520），
    实测 6 列假阳性；带上沿截到 430 避开星行，NP 金框中心约 y350（用户实测）。
    阈值 500；返回 NP 卡中心列表 [(x, 350), ...]。
    注：新执行器改用 np_slots_at（三从者固定宝具位），本函数仅兼容旧链路。"""
    cfg = cfg or PhaseConfig()
    h, w = img.shape[:2]
    r, g, b = img[..., 2].astype(int), img[..., 1].astype(int), img[..., 0].astype(int)
    gold = (r > 200) & (g > 150) & (b < 130)
    y1, y2 = 270, min(430, h)
    x_start = 240
    n = (w - x_start) // 60
    col = np.array([int(gold[y1:y2, x_start + i * 60:x_start + (i + 1) * 60].sum())
                    for i in range(n)])
    cards = []
    i = 0
    while i < n:
        if col[i] >= 500:
            j = i
            while j + 1 < n and col[j + 1] >= 500:
                j += 1
            cards.append((int(x_start + (i + j) / 2 * 60 + 30), 350))
            i = j + 1
        else:
            i += 1
    return cards


# 宝具位金色通道的"正向辅证"门槛（2026-09-14）：gold 命中还必须 pale 达标才算就绪。
# 依据（骑冠诺亚真实帧全量重算）：真卡 pale ≥6996（np1 14k-18k / np2 7k-8.6k）；
# 常驻金色 UI（敌方名牌/充能条）gold 542~1063 但 pale ≤1068 → 3000 两侧均有 >2× 余量。
NP_PALE_CORR_MIN = 3000


def _keymap_np_slots():
    """keymap.json 的 `np_slots` 配置（S2-B3：坐标经 geom 还原成像素）。

    本函数原先在 np_slots_at 里直接 json.load —— keymap 改成 0~1 归一化后
    这里会拿到 0.32 这种分数并被 int() 截成 0（金框框到左上角 → 宝具就绪恒空）。
    真机 46 帧黄金回放（replay.py）当场报出 2 处 np 不一致，就是这条。
    """
    kp = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "gui", "keymap.json")
    km = {}
    try:
        gui_dir = os.path.dirname(kp)
        added = gui_dir not in sys.path
        if added:
            sys.path.insert(0, gui_dir)
        try:
            import geom
            km = geom.load_keymap(kp)
        finally:
            if added:
                try:
                    sys.path.remove(gui_dir)
                except ValueError:
                    pass
    except Exception:       # noqa: BLE001 - 换算层不可用 → 按旧口径读
        try:
            with open(kp, "r", encoding="utf-8-sig") as f:
                km = json.load(f)
        except Exception:
            km = {}
    return km.get("np_slots") or {}


def _device_resolution():
    """当前游戏分辨率（device.json）；取不到按 1600x900。"""
    try:
        import geom
        return tuple(geom.load_device()["resolution"])
    except Exception:       # noqa: BLE001
        return (1600, 900)


def np_slots_at(img, slots=None, box=None, gold_min=None, pale_min=None,
                pale_corr_min=None):
    """固定宝具位检测（np卡标定.record 实测绝对坐标，2026-09-01）。
    三个从者各一张：NP>=100% 时在固定点出现金框卡，位置与手牌随机性无关。
    np1/np2/np3 = 战斗界面从左到右第 1/2/3 位从者（用户 2026-09-05 确认：
    娄希（右位）的宝具卡出现在 np3 ∈ (1102,238)）。
    判定（2026-09-14 修：金色单通道假阳性）：
      pale ≥ pale_min(6000) —— **权威正向证据**：真宝具卡是亮白角色图/金框卡，
                                实测真卡 pale ≥6996（np1 14k-18k / np2 7k-8.6k）、
                                空位/被 UI 覆盖 ≤1068；
      gold ≥ gold_min(800) **且** pale ≥ pale_corr_min(3000) —— 金色通道必须配
                                **正向辅证**才算就绪。旧实现 `gold≥800 单条即判
                                就绪` 在骑冠诺亚被常驻金色 UI（敌方名牌职阶金星 +
                                血条充能雪佛龙）击穿：该 UI 金像素 542~1063 随状态
                                浮动、随机跨过 800，而真 np1 卡金像素反而低到 465
                                → 两边完全重叠（pale 才是干净判据）。
                                2026-09-14 现场 4 次 rc=6 `still_card_select` 全部
                                是 `np1 金932/1063、pale≈1068` 的假就绪。
      （quest.json np_template 模板匹配由 plan_runner._np_ready 叠加。）
    注意：本函数只应在 card_select 阶段调用——command 阶段金色背景会灌满
    np 框（娄希关实测 15369-22136）。返回 [{id,x,y,gold,pale}]。"""
    # 配置读取（2026-09-14）：即使调用方显式给了 slots/gold/pale（plan_runner
    # 传关卡级 np_slots），也仍读 keymap 兜底 pale_corr_min，保证单一缺省来源。
    cfg_slots = _keymap_np_slots()
    from_keymap = slots is None
    if slots is None:
        slots = cfg_slots.get("slots") or {}
        box = box or cfg_slots.get("box") or [90, 110]
        gold_min = gold_min or cfg_slots.get("gold_min") or 800
        pale_min = pale_min or cfg_slots.get("pale_min") or 6000
        # S2-B4：keymap 的宝具位是**设备分辨率**口径；帧不是这个尺寸时按比例还原
        # （否则 720p 帧上三个宝具位全落在画面外 → 宝具就绪恒空）
        try:
            dw, dh = _device_resolution()
            fw, fh = img.shape[1], img.shape[0]
            if (dw, dh) != (fw, fh) and dw and dh:
                sx, sy = float(fw) / dw, float(fh) / dh
                slots = {k: (int(round(v[0] * sx)), int(round(v[1] * sy)))
                         for k, v in slots.items()}
                box = [int(round(box[0] * sx)), int(round(box[1] * sy))]
        except Exception:      # noqa: BLE001 - 缩放失败就按原值
            pass
    if pale_corr_min is None:
        pale_corr_min = cfg_slots.get("pale_corr_min") or NP_PALE_CORR_MIN
    h, w = img.shape[:2]
    r, g, b = img[..., 2].astype(int), img[..., 1].astype(int), img[..., 0].astype(int)
    gold = (r > 200) & (g > 150) & (b < 130)
    pale = (r > 190) & (g > 190) & (b > 170)
    bx, by = int(box[0]), int(box[1])
    out = []
    for nid, (x, y) in sorted(slots.items(),
                              key=lambda kv: int(''.join(ch for ch in kv[0]
                                                          if ch.isdigit()) or 0)):
        x, y = int(x), int(y)
        x1, y1 = max(0, x - bx), max(0, y - by)
        x2, y2 = min(w, x + bx), min(h, y + by)
        gcnt = int(gold[y1:y2, x1:x2].sum())
        pcnt = int(pale[y1:y2, x1:x2].sum())
        # 2026-09-14：gold 不再单条成立——必须配 pale 辅证（防常驻金色 UI 假阳性）
        pale_ok = pcnt >= pale_min
        gold_ok = gcnt >= gold_min and pcnt >= pale_corr_min
        if pale_ok or gold_ok:
            out.append({"id": nid, "x": x, "y": y, "gold": gcnt, "pale": pcnt})
    return out


def np_tpl_score(img, cx, cy, tpl, pad=150):
    """np 卡模板匹配（2026-09-05 娄希三宝具现场）：该关选卡界面 np 卡以
    '行动 cut-in'大卡形态持久显示（绿环+角色图+宝具名，gold 仅 123——金色像素
    法完全失效：背景金币 351 假阳性 / 真卡 123 漏检）。模板=本关截图裁剪的 np
    卡面（quests/<关>/np3_tpl.png，quest.json np_template 配置），±pad 滑窗
    TM_CCOEFF_NORMED。实测：真卡 0.684 / 同关背景与其它 np 位 ≤0.097 /
    跨关（不同卡面）≤0.095。"""
    h, w = img.shape[:2]
    x1, y1 = max(0, int(cx) - pad), max(0, int(cy) - pad)
    x2, y2 = min(w, int(cx) + pad), min(h, int(cy) + pad)
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def _result_banner_score(img, cfg):
    cfg = _cfg_for(img, cfg)
    """战斗结果横幅（标题区）模板匹配；模板缺失返回 0。"""
    tpl = _tpl(cfg.result_banner_template, cfg)
    if tpl is None:
        return 0.0
    x1, y1, x2, y2 = cfg.result_banner_region
    h, w = img.shape[:2]
    x1, y1 = min(x1, w - 1), min(y1, h - 1)
    x2, y2 = min(x2, w), min(y2, h)
    sub = img[y1:y2, x1:x2]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    return _nan0(res.max())


def _with_missing(feat):
    """把"本轮加载失败的模板"附到 feat 上（S2-B6：未知 ≠ 否定）。

    调用方（plan_runner）据此区分"这个画面没出现"与"这个画面判不了"——
    后者必须停下来，而不是当成"不满足"继续往下判。
    """
    miss = tuple(sorted(set(_MISSING_TLS)))
    if not miss:
        return feat
    out = dict(feat)
    out["missing_tpl"] = list(miss)
    return out


def classify(img, cfg=None):
    """返回 (phase, feat)。phase ∈
    {target_select, popup, bond_up, card_select, defeat, result, overlay,
    command, other}。
    覆盖态优先；overlay=通用暗屏弹窗。
    C6（2026-09-05）：坏帧（None/0 尺寸/非 3 通道）直接 other，模板函数不执行。
    C11（2026-09-05）：bond_up（羁绊等级提升面板）先于 overlay——该面板帧
    bright≈0.24 落入 overlay 带，旧判定会把"战斗结果+羁绊面板"整帧当暗屏弹窗，
    演出后等待 command 的 180s 全部空耗 → rc=6 卡死（月光关 12:58 现场）。
    C12（2026-09-06 第十七轮）：overlay 增加"卡桶强证据"守卫——诺亚关 08:43
    实机（loop_20260906_080940/battle_09）：出卡界面帧 bright=0.162~0.167 恰落
    overlay 带 [0.16,0.25] 且 attack_px=1468~2944<3000 → 出卡界面被当作暗屏弹窗，
    段退出校验 40s 等待 card_select 超时 rc=2 中止；而该关出卡界面卡桶 6/6 全过
    （≥5000）。出卡界面亮度域与 overlay 带结构性重叠（对照成功场次
    loop_20260906_071646/battle_03/_hand.png bright=0.151<0.16 侥幸未触发），
    亮度不是可靠判据——卡桶证据才是。重放两会话 49 张关键帧验证：仅 battle_09
    13 帧 overlay→card_select，其余 36 帧（含真暗屏帧 bright=0.244、AP 弹窗帧）
    判定不变。"""
    cfg = cfg or PhaseConfig()
    if img is not None and getattr(img, "ndim", 0) == 3 and img.size:
        cfg = _cfg_for(img, cfg)          # S2-B4：区域/模板按帧尺寸缩放
    if img is None or img.ndim != 3 or img.size == 0:
        feat = {"size": (0, 0), "attack_px": 0,
                "card_bucket_counts": [0] * cfg.card_buckets,
                "bright_frac": 0.0}
        return "other", _with_missing(feat)
    feat = features(img, cfg)
    _MISSING_TLS.clear()
    # target_select（2026-11-13 修）：旧判据 `_target_score` 用的
    # anchors/target_dialog.png 其实是 Buff 详情弹窗 → 真模态帧 -0.028、
    # 389 张 work 帧最高 0.332，阈值 0.7 下**永远不命中**（死分支）。
    # 现改用纯文字带模板的 `select_target_score`（同一函数执行路径也在用，
    # 口径统一：模态帧 1.000 / 第 13 名 0.476）。
    if select_target_score(img, cfg) >= cfg.select_target_tpl_score:
        return "target_select", _with_missing(feat)
    # popup：状态变化弹窗 **或** 『设定选择顺序』设置弹窗（2026-09-13 修 #3：
    # 后者覆盖在选卡画面上，旧判据会整帧判 card_select → 出卡点击落在弹窗上）。
    if (_popup_score(img, cfg) >= cfg.popup_tpl_score
            or sort_dialog_score(img, cfg) >= cfg.sort_dialog_score):
        return "popup", _with_missing(feat)
    if _bond_up_score(img, cfg) >= cfg.bond_up_tpl_score:
        return "bond_up", _with_missing(feat)
    strong = sum(1 for c in feat["card_bucket_counts"]
                 if c >= cfg.card_bucket_min_px)
    if (cfg.overlay_bright_min <= feat["bright_frac"] <= cfg.overlay_bright_max
            and feat["attack_px"] < cfg.attack_min_px
            and strong < cfg.card_bucket_need):
        return "overlay", _with_missing(feat)
    if (cfg.attack_min_px <= feat["attack_px"] <= cfg.attack_max_px
            and _attack_disc_score(img, cfg) >= cfg.attack_disc_score):
        return "command", _with_missing(feat)
    strong = sum(1 for c in feat["card_bucket_counts"]
                 if c >= cfg.card_bucket_min_px)
    if strong >= cfg.card_bucket_need:
        return "card_select", _with_missing(feat)
    if _defeat_score(img, cfg) >= cfg.defeat_tpl_score:
        return "defeat", _with_missing(feat)
    # B1（2026-09-07 第20轮）：result 分支把结构得分一并暴露——旧实现只做
    # "bright≥0.45 兜底"读者无法区分"真结算页（结构命中）"与"演出白屏
    # （bright≈1.0 且结构≈0）"，必须由调用方（plan_runner strict_result）
    # 二次把关。此处**不改分类输出**（零行为回归），仅补 feat 字段：
    # result_victory_score / result_banner_score（仅 result 分支被评估时存在）。
    vs = _victory_score(img, cfg)
    bs = _result_banner_score(img, cfg)
    if (vs >= cfg.victory_tpl_score
            or feat["bright_frac"] >= cfg.result_bright_min
            or bs >= cfg.result_banner_score):
        feat = dict(feat)
        feat["result_victory_score"] = round(vs, 3)
        feat["result_banner_score"] = round(bs, 3)
        return "result", _with_missing(feat)
    return "other", _with_missing(feat)


def frames_differ(img1, img2, cfg=None):
    """采样对比两帧，返回变化比例 (0~1)。
    C6（2026-09-05）：形状/通道不一致或空帧 → 返回 1.0（视为"已变化"，
    避免广播 ValueError；调用方按不满足"静止判据"处理）。"""
    cfg = cfg or PhaseConfig()
    if (img1 is None or img2 is None or img1.ndim != 3 or img2.ndim != 3
            or img1.shape != img2.shape or img1.size == 0):
        return 1.0
    a = img1[::cfg.diff_stride, ::cfg.diff_stride].astype(np.int16)
    b = img2[::cfg.diff_stride, ::cfg.diff_stride].astype(np.int16)
    d = np.abs(a - b).sum(axis=2)
    changed = int((d > cfg.diff_threshold).sum())
    return changed / float(d.size)


def profile(paths, cfg=None):
    cfg = cfg or PhaseConfig()
    for p in paths:
        img = load_frame(p)
        phase, feat = classify(img, cfg)
        print("%-24s -> %-12s attack_px=%-6d bright=%.3f buckets=%s"
              % (p, phase, feat["attack_px"], feat["bright_frac"],
                 feat["card_bucket_counts"]))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--profile":
        profile(sys.argv[2:])
    elif len(sys.argv) > 1:
        img = load_frame(sys.argv[1])
        phase, feat = classify(img)
        print("phase=%s feat=%s" % (phase, feat))
    else:
        print(__doc__)