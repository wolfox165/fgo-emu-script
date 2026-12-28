# -*- coding: utf-8 -*-
"""BattleLoop：跨战斗往复循环（战斗→结算→连续出击→助战选择→编队确认→开始任务→战斗…）。

2026-09-01 修订：
- 结算流程动态化：结算页点击次数不固定（奖励页/战利品页/多个确定），改为
  "点击→检测（连续出击弹窗/助战列表）→再点→…直到出现为止"（上限 25s）。
- 助战选择：几何自适应新版列表（行带 + 每行区域由标定时实测写入 cfg）；
  礼装版式 A（头像右侧，可多张）/ B（头像下方，单张）标定时自动判定。
"""
import base64
import json
import os
import sys
import threading
import time
import traceback

import numpy as np
import cv2

from PySide6.QtCore import QThread, Signal

sys_path = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, sys_path)
sys.path.insert(0, os.path.join(sys_path, "..", "runner"))

from adbwrap import Adb, DEFAULT_ADB, DEFAULT_SERIAL  # noqa: E402
import phase_detect as pd  # noqa: E402
from version import VERSION, RESOLUTION  # noqa: E402

try:                                    # 2026-09-21：日志显示真实落盘路径
    from quest_config import display_path as _display_path
except Exception:                       # pragma: no cover
    def _display_path(p):
        return p

try:                                    # S2-B3：坐标换算层（同目录 geom.py）
    import geom
except Exception:                       # pragma: no cover
    geom = None

BACK_KEY = 4
ANCHORS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "anchors")
REPEAT_BTN_TPL = os.path.join(ANCHORS, "loop_repeat_btn.png")
AP_DIALOG_TPL = os.path.join(ANCHORS, "ap_dialog.png")      # 旧宽条模板（有过检出，备用）
AP_RECOVER_TPL = os.path.join(ANCHORS, "ap_recover.png")    # 行动力回复标题带（2026-09-02 严格判定）
AP_RECOVER_REGION = (300, 20, 1300, 300)
AP_RECOVER_TH = 0.60    # 实测：弹窗帧 1.0 / 助战列表·战斗·结算·连续出击帧 ≤0.21


def _cv_screen(name, tpl, region, th):
    """S2-B1：这两块禁止画面（AP 回复/好友申请）改为**单一来源** cv.json。

    GUI 刷本循环与 plan_runner 的闸门3 判的是同一批画面，过去各写一套区域/阈值
    （数值当时相同，改一处另一处不会跟着动）。现在 cv.json 优先、常量兜底——
    `tests/test_cv.py` 会断言两者一致，漂移即红。
    """
    try:
        import cv as _cv
        v = (_cv.forbidden_screens() or {}).get(name)
        if v:
            return v["template"], v["region"], v["threshold"]
    except Exception:       # noqa: BLE001 - 画面库坏了/没装 → 用常量
        pass
    return tpl, region, th


AP_RECOVER_TPL, AP_RECOVER_REGION, AP_RECOVER_TH = _cv_screen(
    "ap_recover", AP_RECOVER_TPL, AP_RECOVER_REGION, AP_RECOVER_TH)
SUPPORT_TPL_DIR = os.path.join(sys_path, "support_templates")
SUPPORT_CFG = os.path.join(sys_path, "loop_support.json")
VIEW_TOTAL = 3                   # 助战列表可见行数
FINISH_TIMEOUT_S = 25            # 结算点击-检测循环上限
SETTLEMENT_ATTEMPTS = 3          # 结算流程"连续出击弹窗"检测重试轮数（2026-09-04 第8轮：
                                 # 结算可能出现羁绊提升/礼装获得等额外面板 → 单轮 25s 未识别
                                 # 就跳过去会直接中断；改为多轮重试）
# 结算额外面板处置点击（2026-09-04 第8轮）→ **2026-09-13 已退役**：
# 旧的固定坐标轮换（羁绊面板 (800,450) / 礼装面板 (800,810) / 下一步 (1340,777)…）
# 已由"结算通用处置序列"取代（`keymap.loop.settlement_generic_taps`，见下方
# SETTLEMENT_GENERIC_TAPS / `_finish_result_flow`）；keymap 旧键
# result_taps / settlement_panel_taps 同轮删除——本处不再保留死常量。
# 默认行区域（新版列表几何；标定实测写入 cfg 覆盖）
NAME_STRIP_X = (630, 1060)
CE_SEARCH_X = (360, 680)
TAP_X = 700
NAME_OFF_DY = (-25, 20)          # 名字条带相对行首 y0
CE_DY = (-25, 220)               # 礼装图标区相对行首 y0
TAP_DY = 80
#: `_row_bands` 的行高门槛。★2026-11-18 由 140 降到 120（B 级真机实测）：
#: 助战列表**页面停在网格相位上**时（下滑 495px = 整整两行，见 SUP_SCROLL_LEAD_PX），
#: 屏幕最下面那条行带恒为 139~142px——正好骑在 140 的边界上抖，于是整行时有时无：
#: `fixchk_495_20` 21 帧里丢 14 帧、`fixchk_495` 9 帧里丢 5 帧（用户报的"第三栏
#: 无法识别"就是它）。降到 120 后两组各丢 0 帧，而 44 个 fixture 帧的
#: `_is_support_screen` 判定（含 `_is_ap_dialog` / `_is_loot_page` 两道守门）
#: **变化 0 帧**，比 100 安全（100 会让 `quest_panel_live.png` 冒出 (785,887)）。
ROW_MIN_H = 120
#: 助战列表行距（相邻两行 y0 之差的实测值，恒定 250；行高 223~224）。
#: 这是"行网格"的周期，用来在两处对齐——
#:   ① 下滑距离（`support_scroll_down/up` 的**实际位移**必须 = 2×ROW_GAP，
#:      见 `SUP_SCROLL_LEAD_PX` 与 keymap 的 `_support_v6_note`）；
#:   ② 被顶边截断的首行反推真实 y0（`_grid_top_y0`）。
ROW_GAP = 250
#: 助战下拉"正好两行"所需的**拖动像素**（2026-11-18 B 级真机实测标定）。
#: ★v5 之前 keymap 里写的是 500px（= 2×ROW_GAP），依据是"拖动像素 ≈ 位移"这个
#:   从未验证过的假设；实测 `input swipe` 在 3000ms/500px 下位移是 **505px**
#:   （12 步实测 −501~−508，均值 −505.0），即每步比两行多走 ~5px、**误差累积**：
#:   8 步累计 40px、12 步累计 60px，首行真实 y0 从 245 漂到 185，被 `SUP_SCAN_TOP`
#:   吃掉的部分越来越多 → 名字窗上半截落进页头 → 认不出（用户报的"第一栏被遮"）。
#:   逐档标定（每轮先回顶再单步）：拖动 500→位移 503~508、495→495~498、
#:   490→492、480→484、470→473 ⇒ 近 1:1、且恒有 +3~8px 的正偏差。
#:   取 495px：8 步首行 y0 = 245,248,248,249,248,246,245,248（全"完整"），
#:   20 步仍在 245~252 之间不漂。keymap 的 y 终点 = 780 − 495 = **285**。
SUP_SCROLL_LEAD_PX = 495
#: 画面底部"固定覆盖条"的上边界（2026-11-18 B 级实测）：
#: 相邻帧（内容位移 505px）逐行做同 y 差，y≤884 时差 12~20、y=886 差 5~10、
#: **y≥888 恒为 0.00~0.1**，5 组帧全一致 ⇒ [888, 900) 是与列表内容无关的固定条
#: （排序条底边 + 边框）。礼装槽绝对不能采到这里：底行 y0=737 的 grand 槽2 绝对
#: 区间 843..899，含 11 行固定条，拿它当参照后同一张礼装只有 **0.359**（裁到 888
#: 后 0.851 过门），这正是"礼装 #2 总是差一点点"的全部来源。
SUP_BOTTOM_SAFE = 888
#: `_row_bands` 的扫描起点。★不要下移到 100：实测 43 个 fixture 帧里有 19 帧行带
#: 会变，其中 `quest_panel_live.png` 从 `[]` 变成 `[(157,297)]`，
#: `_is_support_screen` 于是把"地图+关卡面板"误判成助战列表。
#: 顶行 y0 < 该值时行带被截断成 `(SUP_SCAN_TOP, y1)`，改由 `_grid_top_y0` 补。
SUP_SCAN_TOP = 220
#: "完整一行"的高度门槛（真实行高实测 223~224：support_* 8 帧 223/224/223/224/
#: 223/223/204/224，底部被裁切行 142~186）。阈值 180 与"AP 弹窗 165 /
#: 战利品页 141~160"干净分离（全量证据帧实测）。
SUP_ROW_FULL_H = 180
# 队伍指纹校验的取帧重试（2026-11-14 真机暴露两件事，先记结果再记原因）：
#   ① **连续出击流程里游戏根本不显示队伍确认页**——「是否连续进行同一关卡？」
#      对话框原话就是"在助战选择之后，使用前次关卡的编队，继续开始战斗"。
#      所以选完助战直接进战斗，旧实现拿战斗画面去比三格立绘，分数恒为负
#      （实测 槽位1=-0.039 / 槽位3=0.127）→ 每次二连打都误报"队伍不一致"
#      并拒绝开战（run5 / run8）。修法见 `_wait_team_or_battle`：先判断
#      "到底有没有经过队伍确认页"，没经过就跳过守卫（队形由游戏沿用上一场，
#      上一场已经过守卫）。
#   ② 首场那条路上「助战行点击 → 队伍确认页」确实有转场延迟，到点立刻取帧
#      会是过渡/加载帧。所以判定为"队伍页"之后仍要**有界重试**。
TEAM_GUARD_TRIES = 6
TEAM_GUARD_RETRY_S = 1.0
#: 选完助战后等"到底进战斗还是进队伍确认页"的上限（秒）。
#: 连续出击是 loading 3~6s 后直接进 command；首场是队伍确认页（几乎立即）。
TEAM_WAIT_S = 12.0
#: 判定"已经在战斗里"的相位（出现任一即认为跳过了队伍确认页）。
BATTLE_ENTER_PHASES = ("command", "target_select", "card_select", "popup",
                       "bond_up")
# 礼装版式（2026-09-01 用户反馈两类）：
#   A: 头像右侧（可能 1~3 张礼装缩略图）  x 360..680, dy -25..220
#   B: 头像下方（单张礼装）              x 240..420, dy -185..45（避开头像 x<=240）
CE_REGIONS = {
    "A": [360, 680, -25, 220],
    "B": [240, 420, -185, 45],
}
NAME_TH = 0.80
CE_TH = 0.55
CE_ONLY_FALLBACK_TH = 0.92

# ---- 助战选择 v3（2026-09-02 用户设计：内存单参照 + 名字判别）----
# 参照 = GUI「保存第一行」时存的当前屏幕第一行（名字横幅），仅在内存，
# 程序退出即清除；运行期按 名字→头像 比对（2026-09-08 v3：头像改为否决门，
# 见 SUP_PORT_MIN——"仅记录"不够：参照行从本页消失时头像分是唯一拒信）。
# 名字条采样（2026-09-05 v2 → 2026-09-08 v3）：
# v2 固定窗 x280..860 高130 含大量行间共享 UI（等级180/最后登录/金图标/从者条
#   上缘）→ 异名行 IoU 仍达 0.52~0.66；2026-09-08 07:34:52 现场 0.664≥0.55
#   假阳性点中第3行（特斯卡特利波卡）→ 第2循环固定段卡死 rc=2。
# v3 收紧为纯名字文本窗（名字文本以 x≈390 起始；行带顶部 66px 覆盖名字条；
#   行首金图标 x≈560-595 属共享元素，实测残留在窗内不降判别力）。
#   实测 2026-09-08：自比 1.0 / 异名同页 ≤0.46 / 异名跨页 ≤0.62（旧 09-02 帧
#   0.521<0.55 仍拒）/ 跨样式同名 0.742（诺亚 09-05 正样本不退化）；
#   残余 0.55~0.62 假名由 SUP_PORT_MIN 头像门兜底（该行头像分 0.00~0.27）。
#
# ---- v4（2026-09-21：修「匹配上了却点错人」）----
# 用户现场（quest=剑冠武藏）：参照=「水银」行，实际以 **名字 IoU 0.592 / 头像 0.357**
#   点中了「绾红绫」那一行（gui_log_20260921_135923 14:06:27，可复现；
#   另有 14:14:02「名字=0.69 头像=0.87」点了同从者的另一位好友）。
# 根因（三条，缺一不可）：
#   ① 判据是 **OR**：IoU≥0.55 单独就能放行 → 0.55 落在错人分布（0.55~0.67）内部；
#   ② margin 在"只有一行过头像门"时形同虚设（`second is None` 直接放行）；
#   ③ 两条判据都是**零位移**逐像素比较：行带 y0 实测抖动 ±13px、字距/抗锯齿差异
#      让**同一个人跨样式**只能到 0.742，与错人上限 0.672 几乎重叠。
# v4 修法（用 tests/fixtures 全部标注对 + 现场帧标定，共 3 正 3 负）：
#   a) 名字窗改为 x366..640 / 高 46（左界前移到名字真实起点 x≈372，右界止于
#      「等级」列 x≈650 **之前**——"最后登录"会随时间变、等级会变，纳入模板会
#      把"好友升级/时间流逝"变成拒信）；
#   b) 加 **二维位移搜索**（±8 x / ±4 y）取最大 CC 与最大 IoU：同一人跨样式
#      0.742 → **0.915 IoU / 0.951 CC**（诺亚浅条黑字 vs 深条白字+金符号），
#      而错人样本上限仅 0.548 / 0.602；
#   c) 判据改 **AND**（IoU 与 CC 都要过）+ margin 收紧到 0.15，并使"唯一候选"
#      不再绕过绝对门槛。
# 标定表（v4 实测，窗口 x366..640/h46 + ±8/±4 位移）：
#   正样本 P1 self-0902 1.000/1.000 ｜ P2 self-0908 1.000/1.000 ｜
#   硬正样本 P3 跨样式 0.915/0.951
#   最差负样本（P3 同页异人行）0.650/0.768；N1 ≤0.489/0.496 ｜ N2 ≤0.279/0.225 ｜
#   现场误点 N4 ≤0.548/0.602；真机页内三行两两最大 0.481
#   阈值取 IoU≥0.82 且 CC≥0.86：IoU 余量 +0.265、CC 余量 +0.182（落在正负之间偏拒侧）。
#   ★窗口**不能收窄**：实测名字 x 起点在不同 UI 实例/时期间会漂移
#     （真机 0621 帧名字在 x≈523 起，而 0908/0905 帧实测名字列明显更靠左），
#     收窄到 (500,760) 会让 0908 的正样本行的异人分数从 0.19 涨到 0.64。
#   ★位移半径**不能放大**：±4/±8 结果一致（负最大 0.650/0.768），但 ±12 起
#     负样本被"搜索对齐"推高到 0.742/0.841（余量从 +0.265/+0.182 掉到
#     +0.173/+0.110）→ 半径固定 ±8/±4。
SUP_NAME_STRIP_X = (366, 640)      # 名字文本窗（v4）：一个宽窗，容忍名字列漂移
SUP_NAME_STRIP_H = 46              # 名字条高度（行带顶部起；名字文本 y≈y0+4..y0+42）
SUP_NAME_IOU_TH = 0.82             # 名字文本像素交集比（v4：必须与 CC 同时成立）
SUP_NAME_IOU_MARGIN = 0.15         # 与次高行的最小 IoU 优势（仅当次高行也过头像门）
SUP_NAME_CC_TH = 0.86              # 名字掩码 CCOEFF（v4 主判据）
# v4 起**两条 margin 都要满足**（旧 v3 是"IoU 或 CC 二选一"）。标定口径：
#   P3 硬正样本 IoU 差 0.265 / CC 差 0.183，两项都过；错人样本 CC ≤0.768，
#   距 0.86 的绝对门还有 0.09 余量，故该门只会让"同页有另一个也像的人"时更保守
#   （停下来等人工），不会放行新的点击。
SUP_NAME_CC_MARGIN = 0.10
SUP_NAME_SHIFT_X = 8               # 位移搜索半径（x）：吸收行带 y0/字距抖动
SUP_NAME_SHIFT_Y = 4
SUP_STRIP_H = 220                  # 整行参照条高（仅存档/调试）
SUP_STRIP_X = (60, 1560)
SUP_PORT_X = (60, 240)             # 头像区（2026-09-08 v3：否决门判据）
SUP_PORT_DY = (0, 240)

# -------------------------- 冠位 / 普通 双布局（2026-11-07 实测 1600x900）----------
# 用户实测结论：同一次刷新里**既有冠位从者行、也有普通行**，两者礼装位置不同：
#   普通行：礼装在头像**下方**单张；御主名在 x≈302..471
#   冠位行：礼装是头像**右侧**三段竖排；御主名右移到 x≈480..740
# 旧名字窗 (366..640) 是按"冠位 UI 之前"的布局标定的 → 普通行切掉名字前 1~2 字、
# 冠位行切断名字尾且吃进礼装图案，同一好友换形态就假阴性。这里按行类型分流。
SUP_CE_LABEL_TPL = os.path.join(ANCHORS, "support_ce_label.png")
SUP_CE_LABEL_REGION = (270, 4, 395, 50)   # (x1, dy1, x2, dy2) 相对行带 y0
SUP_CE_LABEL_TH = 0.60                    # 实测：冠位行 1.000 / 普通行 0.200、0.019
#: 御主名窗（x1, x2）；dy 统一 12..52（按实测名字带，含末尾星标）
SUP_NAME_BOX = {"normal": (296, 540), "grand": (470, 780)}
SUP_NAME_DY = (12, 52)
#: 名字窗里"被页头盖掉多少就从哪开始比"的门槛（2026-11-18）。
#: 页头是**绝对坐标**固定的（底边 ~y=205~221，见 SUP_SCAN_TOP），所以一行的真实
#: y0 越靠上，名字窗上半截被换成页头像素的就越多：y0 ≥ 232 时 cut=0 完全不受影响
#: （实测 cut=0 的两法逐位相同，零回归）；y0 降到 202/198/191/187/185 时 cut 依次
#: 是 6/10/17/21/23，原窗分数从 0.98 断崖掉到 0.00（用户报的"第一栏认不出"），
#: 而"两侧同 cut、只比可见部分"能稳定拿回 0.905~0.969，全部过双门。
#: 裁掉后剩余高度必须 ≥ 该值才真的裁，否则退回整窗比较（`support_live2.png`
#: 这种 cut=35、只剩 5px 的极端帧靠这条兜底，不至于把整行判死）。
#: ★定档 12（不是 20）：`sweep` 最后两帧的 cut 是 21/23（y0=187/185，名字窗
#: 只剩 19/17 行可见），阈值 20 会把它们挡在门外、退回整窗 → 分数 0.00；
#: 放到 12 后按 cut 裁，实测 0.892~0.922 过门（同时 `support_live2` 的 5 行
#: 仍然走兜底）。
SUP_NAME_CUT_MIN_H = 12
#: 头像窗（x1, x2, dy1, dy2）：普通行截止在礼装缩略图之上
SUP_PORT_BOX = {"normal": (52, 300, 0, 165), "grand": (52, 300, 0, 217)}
#: 礼装槽（x1, x2, dy1, dy2）：冠位=三段竖排（中间是牵绊礼装，可空）；普通=单张
SUP_CE_BOX = {
    "normal": [(74, 256, 164, 226)],
    "grand": [(283, 484, 44, 102), (283, 484, 106, 162), (283, 484, 166, 220)],
}
#: 礼装阈值（NCC）：实测自比 1.000 / 异礼装 -0.14~0.28 —— 0.85 两侧都有余量
SUP_CE_PAD = 6                     # 礼装槽位移容忍（±px）
SUP_CE_TH = 0.85
KIND_CN = {"normal": "普通", "grand": "冠位"}
# ★2026-09-21 标定结论：头像门**不能抬高**。实测硬负样本 N1 的 3 行头像分 0.648，
# 反而高于硬正样本 P3 的 0.610 —— 头像 CCOEFF 在本分辨率下不构成"同从者"判据，
# 只能当"完全不是同一张立绘"的粗否决。抬高会同时打掉真实正样本。
SUP_PORT_MIN = 0.30
# ★2026-11-14：按**从者**选助战（取代"按好友名选"）。
# 好友列表按「登录顺序」排、随时间翻动，钉死某一位好友的参照隔一小时必失效
# （实测 11-14 一天失效两次，每次都 fail-closed 停在人工接管）。
# 行内文字区「从者 奥伯龙」是稳定文字条，与御主名用的是同一套模板技术，
# 能跨好友认"同一个从者"；礼装继续做 AND 门（同一套配置）。
# 标定（B 级，2026-11-14，模板取自 alossio 行的奥伯龙名条）：
#   同从者异好友：0.862 / 0.862 / 0.954
#   异从者（阿瓦隆女士·同一御主）：0.484 / 0.470 / 0.226
#   最小区分度 0.378 ⇒ 取 0.70（两侧各留 0.16/0.22 余量）。
# 窗口是网格搜出来的：x 370..670、相对行带 y0 的 dy 120..164（h=44）。
SUP_SERVANT_X = (370, 670)
SUP_SERVANT_DY = (120, 164)
SUP_SERVANT_TH = 0.70
# 「从者」这一行在行内的纵向位置不固定：有御主留言的行比没留言的低约 17px
# （实测 s81 行1/行2 都是奥伯龙，固定窗 0.104 / 位移搜索后 0.939）。
SUP_SERVANT_SHIFT = 20
# 截断行（列表底部的半截行）名条/立绘都不全，属性分会被拉低 → 直接排除。
# 实测完整行 h=223、截断行 h=142（198 个采样帧里的稳定值）。
SUP_ATTR_MIN_H = 200
# 地图上的「自由关卡」徽章（2026-11-14）：用来判断"现在停在地图、关卡面板已展开"，
# 好让「从地图一键开跑」不盲点。实测分离：地图面板帧 0.997~1.000（10 帧）/
# 其他界面 ≤0.292（14 帧：助战、队伍确认、战斗、结算、据点、黑场）。
QUEST_PANEL_TPL = os.path.join(ANCHORS, "quest_panel_badge.png")
QUEST_PANEL_REGION = (830, 190, 1010, 340)
QUEST_PANEL_TH = 0.85

SUP_SCROLL_STOP_FRAC = 0.03        # 下拉一屏后帧变化 < 此值 = 列表到底
SUP_MAX_SCROLLS = 40               # 单轮遍历最大下滑次数（异常保护）
SUP_MAX_REFRESH = 3                # 刷新重试轮数（用户要求：重复三次）
# S2 收口（2026-11-07）：助战职阶页签。列表**默认停在某个职阶**，而计划需要的
# 从者可能只在别的页签里（实测：默认弓阶，奥伯龙只在「混合职阶」x=815）。
# 页签名→x 存 keymap.support_class_tabs（实测标定）；这里只留 y 的兜底值。
SUP_CLASS_TAB_Y = 155
SUP_CLASS_SETTLE_S = 2.5           # 切页签后等列表重排

# 助战列表"列表更新"按钮（2026-09-05 13:33 现场 C12）：旧固定坐标 (1470,165)
# 在当前 UI 落在"等级顺序"排序按钮上 → 弹出"设定选择顺序"设置弹窗 → 流程
# 错乱中断。修复=模板锚点定位（anchors/support_refresh_btn.png，↻图标按钮，
# 实测 1.000 / "等级顺序"带 0.251 → 阈值 0.75）先命中再点击；keymap 坐标
# 仅作模板缺失/未命中时的兜底（已同步修正为真按钮中心 (1165,152)）。
SUPPORT_REFRESH_BTN = (1165, 152)
REFRESH_BTN_TPL = os.path.join(ANCHORS, "support_refresh_btn.png")
REFRESH_SEARCH_REGION = (1030, 90, 1330, 230)
REFRESH_LOCATE_TH = 0.75
# 『列表更新』确认弹窗（2026-09-05 诺亚关现场，疑似新加）：点「列表更新」后
# 弹"将更新「助战选择」界面的成员列表。是否确认执行？"，否(553,705)/是(1048,705)。
# 旧流程不认识弹窗 → 助战匹配空转 → rc=6 卡死。模板=『是』按钮（实采 20:28
# 现场帧 (890,655)-(1210,755)），实测弹窗 1.0 / 助战列表 ≤0.45（阈值 0.75）。
REFRESH_CONFIRM_TPL = os.path.join(ANCHORS, "refresh_confirm_btn.png")
REFRESH_CONFIRM_REGION = (850, 620, 1280, 800)
REFRESH_CONFIRM_TH = 0.75
REFRESH_CONFIRM_TAP = (1048, 705)
# 『编制限制』职阶限制弹窗（2026-09-08 冠位战斗·骑冠诺亚 现场 22:50 实采帧）：
# 进入"队伍确认/编队"界面时弹出"在本关卡中，只有 [骑兵] 职阶 可以编队。"，
# 仅一个『关闭』按钮——旧流程直接点 开始任务 → 点击被弹窗吃掉 → 后一场
# plan_runner 空等 command → rc=2。模板=『编制限制』金色标题带（实采帧
# (705,96)-(894,146)），实测分离：弹窗帧 1.000 / 26 张负样本（助战/结算/AP/
# bond_up/出卡/演出等）≤0.190（阈值 0.60，余量 0.41）；『关闭』按钮=白色胶囊
# 中心 (800,749)（anchor 同帧实测 bbox (651,717)-(950,781)），keymap
# loop.formation_restrict_close_tap 可调。
FORMATION_RESTRICT_TITLE_TPL = os.path.join(ANCHORS, "formation_restrict_title.png")
FORMATION_RESTRICT_REGION = (550, 60, 1100, 190)
FORMATION_RESTRICT_TH = 0.60
FORMATION_RESTRICT_CLOSE_TAP = (800, 749)
# 战利品结算页（2026-09-09 冠位战斗·骑冠诺亚 00:06 现场）：战斗结束后的
# "获得的战利品"页（点击战利品可查看详细信息 + 『下一步』）。战利品卡行带会
# 骗过 _is_support_screen（实测 row_bands [(287,447),(464,605)] ≥2 且高
# 100..300）→ 结算流程误判"已到助战列表"提前返回 → 连续出击弹窗永不出现 →
# 3 轮重试后 rc=6 卡死（gui_log_20260908_231052.txt 00:06:17-00:06:24）。
# 修复=『获得的战利品』金色标题带模板（实采帧 (149,46)-(416,86)）+ 点
# 『下一步』（==白色按钮 bbox (1200,760)-(1579,837) 中心 (1389,798)）。
LOOT_TITLE_TPL = os.path.join(ANCHORS, "loot_page_title.png")
LOOT_REGION = (100, 30, 700, 120)
LOOT_TH = 0.60
LOOT_NEXT_TAP = (1389, 798)
# 『是否发送好友申请』（非好友助战）界面 —— 用户需求（2026-09-18）：
# 结算后弹出"是否向提供支援的玩家 发送好友申请?"（非好友助战时出现），
# 下方两键：左下『结束』(亮) / 右下『申请好友』。
# ★为何必须专用处理（本界面是**唯一带"不该点的键"的结算界面**）：
#   通用处置序列的主推进键 (1389,798) 正压在右下『申请好友』按钮
#   （实测该按钮 bbox (984,727)-(1389,809)）上 → 未知面板兜底会把
#   "是否发送好友申请"点成**发送好友申请**（对非好友好友发出申请=副作用），
#   而左下『结束』(bbbox (213,729)-(613,809) 中心 (412,767)) 通用序列既不覆盖、
#   兜底点 (800,810) 又落在两键之间的空白 → 旧实现在此界面必然 rc=6 或误发申请。
# 判据（实采现场帧 2026-09-18 runner/out/_live/nofriend_now.png）：
#   ① 主判据=两行标题文字带模板 anchors/friend_request_title.png（实采
#      (470,195)-(1135,305)），实测分离 **本帧 1.000 / 171 张负样本
#      （tests/fixtures + work/ 全量证据帧：助战/结算/战利品/AP/bond_up/出卡/
#      演出/卡面特写等）≤0.298**（阈值 0.60，余量 0.30）；
#   ② 正向辅证=左下按钮为**亮**胶囊（实测 结束区 mean 211.8 / 申请好友区 106.0；
#      红字提示"对方收到的好友申请数已达上限"时右下是灰禁用态）。纯亮度几何
#      单独**不可用**（171 帧中最大负样本"左亮右暗"差 156 > 本帧 106，属
#      §45(b)/§46(b) 同类"结构弱判别"陷阱）→ 只作辅证，不作主判据。
# 动作=只点『结束』；**绝不点 (1389,798)**（防误发好友申请），AP/圣晶石无关。
FRIEND_REQ_TITLE_TPL = os.path.join(ANCHORS, "friend_request_title.png")
FRIEND_REQ_REGION = (380, 150, 1220, 360)
FRIEND_REQ_TH = 0.60
FRIEND_REQ_TITLE_TPL, FRIEND_REQ_REGION, FRIEND_REQ_TH = _cv_screen(
    "friend_request", FRIEND_REQ_TITLE_TPL, FRIEND_REQ_REGION, FRIEND_REQ_TH)
FRIEND_REQ_END_TAP = (412, 767)      # 左下『结束』按钮中心（bbox (213,729)-(613,809)）
FRIEND_REQ_END_BOX = (213, 729, 613, 809)      # 结束（亮）
FRIEND_REQ_APPLY_BOX = (984, 727, 1389, 809)   # 申请好友（可能灰禁用）
FRIEND_REQ_BTN_BRIGHT = 150.0        # 亮按钮正向辅证阈值（结束 211.8 / 申请好友 106.0）

# ==================== 结算期"额外画面"通用处置（需求 A，2026-09-13）====================
# 背景（用户 2026-09-13 需求）：战斗结束后的结算阶段，因满羁绊/获得羁绊礼装/获得掉落
# 礼装/额外掉落列表/战利品页/详情弹窗等原因，会额外冒出若干"只需要点确认、点任意处或
# 点返回就能继续"的画面，且**都不消耗资源**（不用苹果/晶石/体力）——与其给每个画面写
# 模板分支，不如用一套通用循环把它们推到"连续出击弹窗/助战列表"。
#
# 设计三要素：
#   ① 停止条件优先（顺序固定，见 _settlement_state）：连续出击 → 助战列表 → **AP 弹窗**
#      → 战斗界面/失败界面 → 面板处置。顺序错位是 2026-09-09 战利品页 rc=6 与本轮
#      AP 弹窗 rc=6 的共同根因，故写死在函数里。
#   ② 通用点击序列（可 keymap 覆盖）：主推进键(右下 下一步/确认) → 底部确定 →
#      面板任意点 → **左上角返回**。每拍"有反应才前进"：画面变化 ≥progress_frac →
#      回到序列第 1 项继续；无变化 → 换下一个点；整轮无反应计一轮。
#   ③ 安全边界（写死，测试守护）：
#      · AP 弹窗是结算期**唯一消耗资源**的画面（含圣晶石行 + 右下『兑换青铜树苗』），
#        `_is_ap_dialog` 命中时通用序列**一律不执行**，只走需求 B 的专用路径；
#      · `defeat`/`command`/`card_select` 一律不点（撤退/令咒/圣晶石铁律 + 防误点战斗）；
#      · 未知画面照常推进（用户要求"能进连续出击就行"），但日志标 unknown_panel 并留帧。
SETTLEMENT_GENERIC_TAPS = [(1389, 798),      # 主推进键（右下 下一步/确认，实采战利品页）
                           (800, 810),       # 底部确定
                           (800, 450),       # 面板任意点（"请点击游戏界面"类）
                           (52, 39)]         # 左上角返回/关闭（实测 FGO『返回』按钮
#                                            中心：sort_dialog_live 帧 (12,18)-(93,60)；
#                                            无返回键的面板上=点暗底，无副作用）
SETTLEMENT_PROGRESS_FRAC = 0.02       # 一次点击后画面变化 ≥ 此值 = 该点"有反应"
SETTLEMENT_MAX_NO_PROGRESS = 2        # 整轮序列全部无反应 → 连续 N 轮后停止（人工接管）
SETTLEMENT_MAX_TAPS = 24              # 单次 _finish_result_flow 内点击上限（防死循环）
SETTLEMENT_UNKNOWN_KEEP = 3           # 未知面板留帧张数（_panel_unknown_NN.png）
SETTLEMENT_TAP_GAP_S = 1.6            # 每次点击后的观察间隔
AP_DIALOG_SETTLE_S = 2.0

# ==================== AP 恢复道具（苹果）可选（需求 B，2026-09-13）====================
# 用户需求：金/银/铜/青铜苹果可选（默认黄金果实=现有行为），绝不点圣晶石。
# 判据（2026-09-02 现场帧 tests/fixtures/ap_recover_live.png 实测）：
#   行中心（device 1600x900）= 圣晶石 y≈225 / 黄金果实 y≈400 / 白银果实 y≈578，
#   行距 ≈178px；列表可滚动（铜/青铜在更下方，需标定）。
#   档位校验=该行"名称文本带"模板命中（实测 正确行 1.000 / 其它行 ≤0.546 → 阈值 0.75），
#   因此铜/青铜只要按同一几何裁剪名称模板即可用，无需改代码。
AP_APPLES = ("gold", "silver", "copper", "bronze", "off")
AP_APPLE_LABELS = {"gold": "黄金果实", "silver": "白银果实",
                   "copper": "赤铜果实", "bronze": "青铜果实",
                   "off": "不使用（人工）"}
AP_ITEMS = {"gold": (745, 400), "silver": (745, 578),
            "copper": None, "bronze": None}
# 行坐标随滚动位置变化 → copper/bronze 默认不配坐标，靠名称带模板 + 必要时滚动定位
# （2026-09-13 真机标定：列表顶行=圣晶石/黄金/白银；滚动后=白银/青铜/赤铜）。
AP_NAME_TPL = {"gold": "ap_name_gold.png", "silver": "ap_name_silver.png",
               "copper": "ap_name_copper.png", "bronze": "ap_name_bronze.png"}
# 名称带模板阈值 = 0.85（2026-09-13 真机标定实测，41 组交叉分）：
#   正确行 0.971~1.000（gold 0.989/0.988 两个 UI 实例；silver 0.988/0.971；
#   青铜/赤铜 1.000）；错行 ≤0.785（青铜↔赤铜 名称仅"青/赤"一字之差 → 交叉分最高 0.785）。
# 故 0.85 分离（正确 ≥0.97 / 错行 ≤0.785）；若沿用旧值 0.75，目标果实行不在列表里时
# 可能被"一字之差"的另一果实行骗过（例：要赤铜却命中青铜行 → 用错道具）。
AP_NAME_TH = 0.85                     # keymap.loop.ap_name_th 可覆盖
AP_NAME_ROW_TOL = 70                  # 配置行坐标 ±y 内搜索名称带
AP_NAME_SEARCH_X = (480, 780)         # 名称文本带 x 范围（device）
AP_LIST_REGION = (380, 140, 1240, 700)  # 弹窗内列表区（整体搜索用）
AP_STONE_MARGIN = 100                 # 行 y 必须 ≥ 黄金果实行 - 此值（防点到圣晶石行）
AP_LIST_SCROLL = (1300, 600, 1300, 250)  # 列表滚动（keymap.loop.ap_list_scroll）
AP_SCROLL_MAX = 3

# 内存单参照（GUI 保存；进程生命周期内有效；B1 起可落盘到关卡目录）
_SUPPORT_REF = {"name": None, "strip": None, "portrait": None, "label": "",
                "row": 1, "quest_dir": None,
                # 2026-11-14：按属性选助战（见 SUP_SERVANT_* 注释）
                "mode": "name", "servant": None, "servant_th": SUP_SERVANT_TH,
                "require_ce": False, "ce_th": SUP_CE_TH, "kind": None, "ce": None}
# A5：参照由 GUI 线程保存、后台线程读取——用锁 + 快照避免读到半更新状态
_SUPPORT_LOCK = threading.Lock()


def _text_mask(c):
    """文本像素掩码（2026-09-05 v2 样式无关化）：旧版 (v<140)|(v-mn>=60) 只认
    "浅条深字"；现行 UI 行首名字条样式多变（深条白字/行首金色符号/深浅条随
    状态切换，诺亚 20:44 现场：同一个人参照帧浅条 vs 运行帧深条 → 旧掩码把
    白字当背景 → 名字 IoU=0.00）。新掩码=相对裁剪中位的对比度
    |v - median| > 35：深字/白字/金色符号皆命中，条背景剔除。"""
    r, g, b = c[..., 2].astype(int), c[..., 1].astype(int), c[..., 0].astype(int)
    v = np.maximum(np.maximum(r, g), b)
    return np.abs(v.astype(float) - float(np.median(v))) > 35


def _text_iou(a, b):
    """文本像素交集比（掩码样式无关，2026-09-05）。
    A4（2026-09-05）：名字横幅高度随亮行浮动（28-30px），两幅裁剪形状不同直接
    位与会 ValueError → 按公共裁剪区域比较（名字文本在左上，裁剪底部 1-2px 差异
    不影响判别力）。"""
    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    if h < 8 or w < 8:
        return 0.0
    m1, m2 = _text_mask(a[:h, :w]), _text_mask(b[:h, :w])
    inter = int((m1 & m2).sum())
    union = int((m1 | m2).sum())
    return (inter / union) if union else 0.0


def _tpl_score(a, b):
    """掩码 CCOEFF 二重确认（样式无关，2026-09-05 随 _text_mask 同步改造）。
    实测（诺亚现场帧）：同名异样式 IoU 0.890 / CC 0.916；异名同页 0.741/0.784；
    旧参照帧 自比 1.0 / 异人 0.330/0.132。"""
    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    if h < 8 or w < 8:
        return 0.0
    ma = _text_mask(a[:h, :w]).astype(np.float32)
    mb = _text_mask(b[:h, :w]).astype(np.float32)
    res = cv2.matchTemplate(ma, mb, cv2.TM_CCOEFF_NORMED)
    v = float(res.max())
    return 0.0 if v != v else v     # 平坦掩码 NaN 守卫


_TPL_CACHE = {}


def _load_tpl(path):
    """模板读取（按 mtime 缓存）；缺失/损坏 → None（不抛）。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (st.st_mtime_ns, st.st_size)
    hit = _TPL_CACHE.get(path)
    if hit is not None and hit[0] == key:
        return hit[1]
    try:
        tpl = pd.load_frame(path)
    except Exception:                      # noqa: BLE001
        return None
    _TPL_CACHE[path] = (key, tpl)
    return tpl


def _row_kind(img, y0, y1=None):
    """行类型：'grand'（冠位从者）/ 'normal'。

    判据 = 行内「概念礼装」小标签模板（只在冠位行出现；实测冠位 1.000 /
    普通 0.200、0.019）。模板缺失 → 一律按 normal（退化为旧行为，不阻断）。
    """
    tpl = _load_tpl(SUP_CE_LABEL_TPL)
    if tpl is None:
        return "normal"
    x1, dy1, x2, dy2 = SUP_CE_LABEL_REGION
    ya, yb = y0 + dy1, y0 + dy2
    try:
        reg = img[ya:yb, x1:x2]
        if reg.shape[0] < tpl.shape[0] or reg.shape[1] < tpl.shape[1]:
            return "normal"
        sc = float(cv2.matchTemplate(reg, tpl, cv2.TM_CCOEFF_NORMED).max())
        return "grand" if sc >= SUP_CE_LABEL_TH else "normal"
    except Exception:                      # noqa: BLE001
        return "normal"


def _crop_box(img, y0, box):
    """(x1, x2, dy1, dy2) → 裁剪；越界返回 None。"""
    try:
        x1, x2, dy1, dy2 = box
        ya, yb = max(0, y0 + dy1), y0 + dy2
        h = img.shape[0]
        yb = min(h, yb)
        if yb - ya < 8 or x2 - x1 < 8:
            return None
        return img[ya:yb, x1:x2]
    except Exception:                      # noqa: BLE001
        return None


def _ce_crops(img, y0, kind):
    """按行类型裁礼装槽；空槽、或压在上下边缘固定覆盖物上的槽返回 None。

    ★ 2026-11-15 修（现场实测发现）：`_crop_box` 会把超出画面的部分**静默截掉**，
    于是保存"底部那一行"时攒下的礼装模板是不完整的两段：grand 三段
    `(283,484,44,102)/(106,162)/(166,220)` 在 y0=745 时绝对 y 是
    789..847 / 851..907 / 911..965，屏幕只有 900 高 ⇒ 槽2 从 56 行截成 49 行、
    槽3 直接出界。截断的模板除了"被屏幕下缘压暗"（画面底部有渐晕），还会在
    之后拿它去比对**同一张礼装但位置正常**的行 —— 实测同一行同一礼装：
    完整模板 0.979（过 0.85 门），截断模板 0.772（**必拒**）。
    后果就是"保存第 3 行当参照，之后永远命中不了"。

    修法（fail-closed 到"不参与判定"而不是"错误地否决"）：整槽必须完整落在
    **有效画面**内才采集；否则记 None —— 扫描侧 `ref_ce[si] is None` 的槽本来就
    不参与 AND 门（`_scan_support_page` 里的 `if want is None: continue`）。
    即：宁可少校验一个槽，也不要拿被污染的模板把正确的人拒掉。

    ★ 2026-11-18 补（同样 B 级真机实测）：上面说的"完整落在画面内"用的是
    `img.shape[0]`(900)，但画面底部 [SUP_BOTTOM_SAFE, 900) 是一条**与列表内容
    无关的固定覆盖条**（逐行同 y 差恒为 0，见该常量注释）。底行 y0=737 的
    grand 槽2 是 843..899 —— 只越界 1 行就被判"完整"，于是 11 行固定条混进模板：
    同一张礼装跨页只有 **0.359**，裁到 888 后 **0.851** 过门 —— 这是 2026-11-18
    跨页基准里"礼装 #2 差一点点"的全部来源（3/13 对，改完即过门）。
    所以这里改成按 `min(h, SUP_BOTTOM_SAFE)` 判完整；扫描侧
    `_ce_score_visible` 已按可见高度截参照，参照砍到 888 后会自动同 cut 比对。
    """
    h = min(img.shape[0], SUP_BOTTOM_SAFE)
    out = []
    for box in SUP_CE_BOX.get(kind, []):
        try:
            _x1, _x2, dy1, dy2 = box
        except Exception:                        # noqa: BLE001
            out.append(None)
            continue
        if y0 + dy1 < 0 or y0 + dy2 > h:
            out.append(None)                     # 被上下边缘/底部固定条截断 → 不采集
            continue
        out.append(_crop_box(img, y0, box))
    return out


def _img_ncc(a, b):
    """灰度 NCC（模板在 a 内滑动取最大）——用于**非文字**区域（礼装立绘）。

    为什么不复用 `_tpl_score`：它是 `_text_mask`（|v-median|>35）二值化后再比对，
    那是为"名字文本"标定的；拿它比礼装立绘会先把画面打成噪声掩码，判别力归零
    （实测同一张礼装只拿 0.08）。礼装要的是"同一张图"，灰度 NCC 才对。
    """
    if a is None or b is None or a.size == 0 or b.size == 0:
        return 0.0
    ga = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gb = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY).astype(np.float32)
    if ga.shape[0] < gb.shape[0] or ga.shape[1] < gb.shape[1]:
        return 0.0
    res = cv2.matchTemplate(ga, gb, cv2.TM_CCOEFF_NORMED)
    v = float(res.max())
    return 0.0 if v != v else v


def _ce_score(img, y0, box, want, pad=None):
    """礼装槽比对（带位移搜索）。

    ★ 不能直接拿同尺寸裁剪做 matchTemplate：模板与图同尺寸时只有**唯一**位置，
    差 2~4px 就从 0.95 掉到 0.49（2026-11-07 实测：同一张礼装、只整体偏移几像素）。
    做法：当前帧取**加边**窗口，让参照模板在里面滑动 → 位移容忍 ±pad。
    """
    if want is None:
        return None
    if pad is None:
        pad = int(SUP_CE_PAD)
    x1, x2, dy1, dy2 = box
    big = _crop_box(img, y0, (x1 - pad, x2 + pad, dy1 - pad, dy2 + pad))
    if big is None or big.shape[0] < want.shape[0] or big.shape[1] < want.shape[1]:
        return 0.0
    return _img_ncc(big, want)


def _ce_score_visible(img, y0, box, want):
    """礼装槽比对，**按画面内可见部分**比（底部被截断的行专用）。

    返回 (分数, 是否参与判定)：分数可能是 None（=该槽弃权，不参与 AND 门）。

    ★ 2026-11-15：`_crop_box` 会把超出画面的部分静默截掉。底部那一行（y0=745）
    grand 三段绝对 y 是 789..847 / 851..907 / 911..965，屏幕 900 高 ⇒ 槽2 从
    56 行截成 49 行、槽3 完全出界。而 `_ce_score` 里 `big.shape[0] < want.shape[0]`
    会直接返回 0.0 → 被当成"礼装不符" → 把正确的人拒掉（实测同一行同一礼装：
    完整模板 0.979 过门，截断模板 0.772 必拒）。

    这里把参照模板同步截到可见高度再比 —— 仍然是一次**真实比对**，不是弃权；
    只有可见高度不足 8px（几乎全被裁掉）才记 None 弃权。
    """
    if want is None:
        return None, False
    if box is None:
        return None, False
    _x1, _x2, dy1, dy2 = box
    vis = min(dy2, img.shape[0] - y0) - dy1          # 可见高度（行内 dy）
    if vis < 8:
        return None, False                           # 几乎全被裁掉 → 弃权
    sub = want[:vis] if vis < want.shape[0] else want
    sc = _ce_score(img, y0, (box[0], box[1], dy1, dy1 + sub.shape[0]), sub)
    return sc, True


def _name_head_cut(img, y0, kind=None):
    """这一行的名字窗**顶部有多少行被页头盖住**（2026-11-18；只对首行非零）。

    为什么需要它：页头（顶栏图标行 + 职阶/情报按钮 + "从新到旧"排序条）是
    **绝对坐标**固定的覆盖层，底边实测 ~y=205~221（见 `SUP_SCAN_TOP`）；
    而助战列表是可以停在任意相位的，所以顶行的真实 y0 一旦 < 232，
    `SUP_NAME_DY=(12,52)` 那个窗的上半截就被页头像素替换掉了。
    实测（B 级，12 步连续下滑）：y0 = 202/198/191/187/185 时原窗名字分从
    0.98 断崖掉到 0.712/0.528/0.187/0.000/0.000，全部过不了双门
    （0.82/0.86）——这就是用户报障里"第一栏认不出"的直接原因。
    同一批帧改成"两边都从被盖住的地方往下切、只比可见部分"后是
    0.938/0.909/0.910/0.905/0.917，全部稳定过门；而 y0 ≥ 232（cut=0）的帧
    两法**逐位相同**，零回归。

    返回要切掉的行数（0 = 整窗都可见）。裁完剩余高度 < `SUP_NAME_CUT_MIN_H`
    时返回 0（退回整窗）：`support_live2.png` 这种 y0=173、只剩 5px 可见的
    极端帧不能因此把整行判死。
    """
    if kind is None:
        return 0                       # 旧口径没有页头概念，保持原行为
    dy1, _dy2 = SUP_NAME_DY
    cut = SUP_SCAN_TOP - (y0 + dy1)
    if cut <= 0:
        return 0
    if (SUP_NAME_DY[1] - SUP_NAME_DY[0]) - cut < SUP_NAME_CUT_MIN_H:
        return 0
    return int(cut)


def _name_banner_crop(img, y0, y1, kind=None, cut=0):
    """行带"名字条"裁剪（v4，2026-09-21；追溯 v3 2026-09-08 / v2 2026-09-05）：

    v2（x280..860 高130）覆盖 名字文本+行首符号+等级+从者/宝具行布局，行间共享
    UI 占比过大 → 异名行 IoU 0.52~0.66 假阳性（2026-09-08 07:34 现场 0.664 点错）。
    v3（x380..620 高66）收紧为纯名字窗，但判据仍是**零位移**比较 → 同人跨样式只到
    0.742，与错人上限 0.672 几乎重叠；用户 2026-09-21 现场（剑冠武藏）以 0.592
    点中「绾红绫」即由此而来。
    v4（x366..640 高46）：左界前移到名字真实起点（x≈372），右界止于「等级」列
    （x≈650）之前——"最后登录"随时间变、等级会变，纳入模板会把"好友升级"变成
    拒信。配合 `_name_score` 的二维位移搜索，同人跨样式实测 0.915 IoU / 0.951 CC，
    错人样本上限 0.548 / 0.602。比对掩码见 _text_mask。

    `cut`（2026-11-18）：这一行顶部被页头盖住的行数，由 `_name_head_cut` 给出。
    非零时窗口整体下移，**参照侧必须同步切掉同样行数**（`_name_score` 只比
    两图共有的部分，所以参照那边传 `ref["name"][cut:]`）——与 `_ce_score_visible`
    的 `sub = want[:vis]` 是同一个范式。
    """
    cut = max(0, int(cut or 0))
    if kind is None:
        # 旧口径（v1 参照 / 未识别行类型）：保持原行为，零回归
        return img[min(img.shape[0], y0 + cut):min(y0 + SUP_NAME_STRIP_H, y1),
                   SUP_NAME_STRIP_X[0]:SUP_NAME_STRIP_X[1]]
    x1, x2 = SUP_NAME_BOX.get(kind, SUP_NAME_BOX["normal"])
    dy1, dy2 = SUP_NAME_DY
    ya = min(img.shape[0], y0 + dy1 + cut)
    yb = min(img.shape[0], y0 + dy2)
    if yb - ya < 10:
        return None
    return img[ya:yb, x1:min(x2, img.shape[1])]


def _servant_strip_crop(img, y0):
    """行带里「从者 XXX」那一条文字（2026-11-14，按属性选助战用）。

    与 `_name_banner_crop` 的区别只在于**取的是哪一段文字**：那个取御主名
    （行顶 y0+12..52），这个取从者名（y0+120..164）——窗口由网格搜索定：
    同从者异好友 0.862~0.954、异从者 0.226~0.484（模板取 alossio 行）。
    两面在行内的相对位置固定，冠位/普通两种布局实测一致，故不按 kind 分。
    """
    dy1, dy2 = SUP_SERVANT_DY
    ya = min(img.shape[0], y0 + dy1)
    yb = min(img.shape[0], y0 + dy2)
    if yb - ya < 20:
        return None
    crop = img[ya:yb, SUP_SERVANT_X[0]:min(SUP_SERVANT_X[1], img.shape[1])]
    return crop if crop.size else None


def _servant_score(img, y0, tpl, span=SUP_SERVANT_SHIFT):
    """从者名条打分（2026-11-14）：**纵向位移搜索**后取最大 CCOEFF。

    为什么必须搜位移（真机 21:56 现场）：行带顶部固定、但「从者」这一行在行内的
    位置**不是固定的**——有御主留言的行会比没留言的行低约 17px。固定窗下同一条
    「奥伯龙」在留言行只有 0.104，位移搜索后 0.939（实测 s81 行1 vs 行2，
    两位不同好友，都是奥伯龙）。这与 `_name_score` 处理行带 y0 抖动的理由同源。
    """
    h, w = tpl.shape[:2]
    best = 0.0
    x1, x2 = SUP_SERVANT_X
    for dy in range(-span, span + 1):
        ya = y0 + SUP_SERVANT_DY[0] + dy
        yb = ya + h
        if ya < 0 or yb > img.shape[0]:
            continue
        sub = img[ya:yb, x1:min(x2, img.shape[1])]
        if sub.shape != tpl.shape:
            continue
        sc = _tpl_score(sub, tpl)
        if sc > best:
            best = sc
    return best


def pick_servant_row(rows, servant_th=SUP_SERVANT_TH, ce_th=SUP_CE_TH,
                     require_ce=False, min_h=SUP_ATTR_MIN_H):
    """按属性挑一行（2026-11-14）：**不认好友名**，只认"同一个从者(+同一套礼装)"。

    `rows` 每条需带 `i`(行号) / `y0` / `h`(行高) / `s`(从者名条分) / `ce_bad`。
    返回 `(row | None, why)`；`why` 是给人看的一句话（进日志/失败摘要）。

    为什么不能用立绘当主键：2026-09-21 标定过——同从者换灵基后立绘分会掉到
    0.61，而异从者硬负样本能到 0.648，两者重叠，抬阈值会打掉真实正样本。
    文字条没有这个问题（异从者上限 0.484）。
    礼装默认**只作否决**（`require_ce=False` 时仍记 `ce_bad` 但不因此排除）：
    好友把礼装满破/换一张，不影响这个从者能不能用；要"同一套配置"才传 True。
    """
    if not rows:
        return None, "行带为空"
    whole = [r for r in rows if int(r.get("h") or 0) >= min_h]
    if not whole:
        return None, ("没有完整行（最高 %d px < %d）"
                      % (max(int(r.get("h") or 0) for r in rows), min_h))
    ok = [r for r in whole if float(r.get("s") or 0.0) >= servant_th]
    if not ok:
        best = max(whole, key=lambda r: float(r.get("s") or 0.0))
        return None, ("本页没有这个从者（最高 行%d=%.3f < %.2f）"
                      % (best["i"], float(best.get("s") or 0.0), servant_th))
    if require_ce:
        ce_ok = [r for r in ok if not r.get("ce_bad")]
        if not ce_ok:
            return None, ("从者对上但礼装不符（行%s）→ 不点击"
                          % "、".join(str(r["i"]) for r in ok))
        ok = ce_ok
    ok.sort(key=lambda r: float(r.get("s") or 0.0), reverse=True)
    top = ok[0]
    why = ("行%d 从者分=%.3f（候选 %d 行）"
           % (top["i"], float(top.get("s") or 0.0), len(ok)))
    if top.get("ce_bad"):
        # ★ 2026-11-15：`ce_bad` 是 `[(槽号, 分数), ...]`，槽号从 1 起。
        #   旧文案直接 % 出整个列表（`[(1, 0.332)]`），读起来像"1 号行 0.332 分"，
        #   实际是"第 1 个礼装槽只拿到 0.332"。这里拆开写清楚。
        why += "；礼装不符（%s）（require_ce=False → 仍可用）" % (
            "、".join("槽%d=%.3f" % (int(si), float(sc))
                      for si, sc in top["ce_bad"]),)
    return top, why


def _name_score(a, b, sx=None, sy=None):
    """名字窗比对（v4）：**二维位移搜索**下取最大掩码 CCOEFF 与最大掩码 IoU。

    为什么必须搜索位移：行带 y0 实测在 232/245/338 之间抖动（±13px），字距与
    抗锯齿也随 UI 样式变化；零位移逐像素比较会把这些"同一行"的差异误算成"不同
    的人"。加 ±(SUP_NAME_SHIFT_X, SUP_NAME_SHIFT_Y) 搜索后：
      · 同一个人跨样式（诺亚浅条黑字 vs 深条白字+金符号）0.742 → 0.915/0.951
      · 错人样本上限仍只有 0.548/0.602（全量 fixtures + 现场帧实测）
    返回 (cc, iou)；任一侧墨迹不足时返回 (0.0, 0.0)。
    """
    if sx is None:
        sx = SUP_NAME_SHIFT_X
    if sy is None:
        sy = SUP_NAME_SHIFT_Y
    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    if h < 8 or w < 8:
        return 0.0, 0.0
    ma = _text_mask(a[:h, :w])
    mb = _text_mask(b[:h, :w])
    if int(ma.sum()) < 8 or int(mb.sum()) < 8:
        return 0.0, 0.0                    # 平坦/空掩码：无从比较
    A = ma.astype(np.float32)
    B = mb.astype(np.float32)
    ab = ma.astype(bool)
    best_cc, best_iou = 0.0, 0.0
    for dy in range(-sy, sy + 1):
        for dx in range(-sx, sx + 1):
            M = np.zeros_like(B)
            ya1, ya2 = max(0, dy), min(h, h + dy)
            xa1, xa2 = max(0, dx), min(w, w + dx)
            yb1, yb2 = max(0, -dy), min(h, h - dy)
            xb1, xb2 = max(0, -dx), min(w, w - dx)
            if ya2 <= ya1 or xa2 <= xa1:
                continue
            M[ya1:ya2, xa1:xa2] = B[yb1:yb2, xb1:xb2]
            mb_b = M.astype(bool)
            union = int((ab | mb_b).sum())
            if union:
                best_iou = max(best_iou, float((ab & mb_b).sum()) / union)
            cc = float(cv2.matchTemplate(A, M, cv2.TM_CCOEFF_NORMED).max())
            if cc == cc:                   # NaN 守卫（平坦掩码）
                best_cc = max(best_cc, cc)
    return best_cc, best_iou


SUPPORT_REF_JSON = "support_ref.json"     # 关卡目录下的参照存档（B1，2026-09-21）


def _ocr_confirm(name_crop, ref_name_crop):
    """可选 OCR 文本确认（B2）的容错包装：任何异常/缺模块都返回 None。

    放在 battle_loop 内的原因：OCR 是**可选增强**，绝不允许它的 import/运行
    失败影响助战主流程（宁可退回纯图像判据）。真正实现见 gui/support_ocr.py。
    """
    try:
        import support_ocr
        return support_ocr.confirm(name_crop, ref_name_crop)
    except Exception:                                                # noqa: BLE001
        return None


def _b64_png(arr):
    ok, buf = cv2.imencode(".png", arr)
    if not ok:
        raise IOError("imencode failed")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _png_b64(s):
    raw = base64.b64decode(s.encode("ascii"))
    arr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    return arr


def save_support_ref(img, label="", row=1, quest_dir=None, mode="name",
                     require_ce=False):
    """保存指定行（默认第 1 行）为助战参照。返回 (ok, msg)。

    `require_ce`（2026-11-15 新增）：礼装是否**参与判定**。
      · `False`（默认，历史行为）：礼装分只记录不拦，名字/从者对上就点。
        `mode="servant"` 时尤其危险——它只认从者，换个人也中，礼装自然不同，
        于是 `礼装=0.199` 这类分数会一直出现在日志里却没有任何后果。
      · `True`：礼装也进 AND 门（`mode="servant"` 走 `pick_servant_row`，
        名字模式本来**无条件**校验礼装）。只有"同一个人的同一套配置"才放行。
    注意：这个值只在**存参照**时写入，`load_support_ref` 会读回来；旧参照没有该
    字段时按 `False` 处理（零回归）。

    参照内容 = 名字窗（v4 主判据，IoU+CC 双门）+ 头像（粗否决门）+ 整行条（存档）。
    B1（2026-09-21）两项改动：
      · `row`：不再只能取"第一行"——用户可指定要借的那一行（GUI 侧对应「参照行」
        控件）；行号越界给明确报错，绝不静默退化成第 1 行（那会点错人）。
      · `quest_dir`：给了就把参照**落盘到该关卡目录**（`support_ref.json`，内嵌
        PNG 的 base64），下次运行/换关后由 `load_support_ref` 自动载入。旧版参照
        只在内存，"退出即清、换关即清"，用户每轮都要手动重存。
    """
    bl = BattleLoop.__new__(BattleLoop)
    bl.support_cfg = {}
    bl.km = {}
    bands = BattleLoop._row_bands(bl, img)
    if not bands:
        return False, "未检测到助战行带（请确认当前处于助战选择界面）"
    row = int(row or 1)
    if row < 1 or row > len(bands):
        return False, ("指定参照行 %d 越界：当前只检测到 %d 行（请确认列表已就绪）"
                       % (row, len(bands)))
    # ★2026-11-15：顶行被扫描起点截断时按行距网格补回真实 y0，再取模板。
    #   否则用户"保存第一行"存下来的名字窗其实是行中段，之后永远匹配不上
    #   （这是 `save_support_ref` 与 `_scan_support_page` 必须共用同一口径的原因）。
    y0, y1 = BattleLoop._grid_top_y0(bl, bands)[row - 1]
    # 2026-11-07：按行类型（冠位/普通）取三块——两种布局的名字列、礼装位置都不同。
    kind = _row_kind(img, y0, y1)
    name = _name_banner_crop(img, y0, y1, kind)
    if name is None:
        return False, "第 %d 行未检测到名字横幅（请确认当前处于助战选择界面）" % row
    h, w = img.shape[:2]
    strip = img[y0:min(h, y0 + SUP_STRIP_H), SUP_STRIP_X[0]:SUP_STRIP_X[1]]
    # ★ 一律 copy：切片是 numpy **视图**，参照若持有视图，原帧一被复用/修改
    #   参照内容会跟着变（2026-11-07 测试实测：改帧后参照"也跟着改"→ 假命中）。
    portrait = _crop_box(img, y0, SUP_PORT_BOX.get(kind, SUP_PORT_BOX["normal"]))
    portrait = None if portrait is None else portrait.copy()
    ces = [None if c is None else c.copy() for c in _ce_crops(img, y0, kind)]
    if name is not None:
        name = name.copy()
    # 2026-11-14：mode="servant" 额外存「从者名条」——这是跨好友认人的主键。
    servant = None
    if mode == "servant":
        servant = _servant_strip_crop(img, y0)
        servant = None if servant is None else servant.copy()
        if servant is None:
            return False, ("第 %d 行取不到从者名条（y0+%d..%d）——请确认列表已完全加载"
                           % (row, SUP_SERVANT_DY[0], SUP_SERVANT_DY[1]))
    label = label or "第%d行" % row
    require_ce = bool(require_ce)
    with _SUPPORT_LOCK:
        _SUPPORT_REF.update(name=name, strip=strip, portrait=portrait,
                            label=label, row=row, quest_dir=quest_dir,
                            kind=kind, ce=ces, mode=mode, servant=servant,
                            servant_th=SUP_SERVANT_TH, ce_th=SUP_CE_TH,
                            require_ce=require_ce)
    msg = "已保存助战参照[%s]" % label
    if quest_dir:
        try:
            p = _support_ref_path(quest_dir)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            payload = {
                # v2（2026-11-07）：按行类型存三块，并能存 1~3 张礼装。
                # 礼装是**判定项**（AND）：好友换了礼装 = 不是我们验证过的那套，
                # 宁可停下重选，也别拿变了的配置去跑 3 回合。
                "version": 2,
                "label": label,
                "row": row,
                "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "view": [int(w), int(h)],
                "kind": kind,
                "name_box": list(SUP_NAME_BOX.get(kind, SUP_NAME_BOX["normal"]))
                + list(SUP_NAME_DY),
                "portrait_box": list(SUP_PORT_BOX.get(kind,
                                                      SUP_PORT_BOX["normal"])),
                "ce_boxes": [list(b) for b in SUP_CE_BOX.get(kind, [])],
                "ce_th": SUP_CE_TH,
                "ce_png": [_b64_png(c) if c is not None else None
                           for c in ces],
                # 兼容旧读者（v1 字段）
                "name_win": [SUP_NAME_STRIP_X[0], SUP_NAME_STRIP_X[1],
                             SUP_NAME_STRIP_H],
                # v3（2026-11-14）：按从者选。mode 缺省 = "name"（旧参照零回归）。
                "mode": mode,
                "servant_box": list(SUP_SERVANT_X) + list(SUP_SERVANT_DY),
                "servant_th": SUP_SERVANT_TH,
                "require_ce": require_ce,
                "servant_png": _b64_png(servant) if servant is not None else None,
                "name_png": _b64_png(name),
                "portrait_png": _b64_png(portrait),
            }
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
            os.replace(tmp, p)
            msg += "；已写入 %s" % _display_path(p)
        except Exception as e:                       # noqa: BLE001
            msg += "；★落盘失败（本次运行仍可用内存参照）：%r" % (e,)
    else:
        msg += "（内存；程序退出即清除——本关未落盘）"
    return True, msg


def _support_ref_path(quest_dir):
    return os.path.join(quest_dir, SUPPORT_REF_JSON)


def set_support_ref_require_ce(quest_dir, require_ce):
    """改写**已落盘**参照的 `require_ce` 标志，不动任何模板。返回 (ok, msg)。

    2026-11-15 新增：用户只想把"礼装是否参与判定"从关拨到开（或反过来）时，
    没必要为此再截一次图重存参照——模板本身没变，变的是它算不算判据。
    """
    if not quest_dir:
        return False, "没有关卡目录"
    p = _support_ref_path(quest_dir)
    if not os.path.exists(p):
        return False, "本关还没有 support_ref.json（先点「保存参照行…」存一次）"
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        d["require_ce"] = bool(require_ce)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except Exception as e:                           # noqa: BLE001
        return False, "写入失败：%r" % (e,)
    with _SUPPORT_LOCK:
        qd = _SUPPORT_REF.get("quest_dir")
        if qd and os.path.abspath(qd) == os.path.abspath(quest_dir):
            _SUPPORT_REF["require_ce"] = bool(require_ce)
    return True, "已写入 %s" % _display_path(p)


def support_ref_require_ce(quest_dir):
    """读已落盘参照的 `require_ce`；没有参照/读不出来返回 None。"""
    if not quest_dir:
        return None
    p = _support_ref_path(quest_dir)
    if not os.path.exists(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            return bool(json.load(f).get("require_ce"))
    except Exception:                                # noqa: BLE001
        return None


def load_support_ref(quest_dir):
    """从关卡目录载入参照（B1）。成功返回 True 并填充内存参照。

    读的字段与 save_support_ref 对称；任何一步失败都返回 False（不抛），
    由调用方决定"没有参照就停止"（铁律：绝不盲点）。
    """
    if not quest_dir:
        return False
    p = _support_ref_path(quest_dir)
    try:
        if not os.path.exists(p):
            return False
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        name = _png_b64(d["name_png"])
        portrait = _png_b64(d["portrait_png"])
        if name is None or portrait is None:
            return False
        kind = d.get("kind")                # v1 无此字段 → None（走旧窗口）
        ces = None
        if kind and isinstance(d.get("ce_png"), list):
            ces = [_png_b64(x) if x else None for x in d["ce_png"]]
        mode = d.get("mode") or "name"
        servant = _png_b64(d["servant_png"]) if d.get("servant_png") else None
        if mode == "servant" and servant is None:
            return False                    # 声明了属性模式却没有模板 = 坏参照
        with _SUPPORT_LOCK:
            _SUPPORT_REF.update(name=name, strip=None, portrait=portrait,
                                label=d.get("label") or "存档参照",
                                row=int(d.get("row") or 1),
                                quest_dir=quest_dir, kind=kind, ce=ces,
                                mode=mode, servant=servant,
                                servant_th=float(d.get("servant_th")
                                                 or SUP_SERVANT_TH),
                                require_ce=bool(d.get("require_ce")),
                                ce_th=float(d.get("ce_th") or SUP_CE_TH))
        return True
    except Exception:                                # noqa: BLE001
        return False


def get_support_ref():
    """返回内存参照快照（dict）或 None（加锁，避免与保存/清理并发读到半更新）。"""
    with _SUPPORT_LOCK:
        if _SUPPORT_REF["name"] is None and _SUPPORT_REF.get("servant") is None:
            return None
        return dict(_SUPPORT_REF)


def clear_support_ref():
    with _SUPPORT_LOCK:
        _SUPPORT_REF.update(name=None, strip=None, portrait=None, label="",
                            row=1, quest_dir=None, mode="name", servant=None)


def load_keymap():
    """读 keymap 并解析成像素（S2-B3：文件里坐标是 0~1 归一化）。"""
    with open(os.path.join(sys_path, "keymap.json"), "r",
              encoding="utf-8-sig") as f:
        return geom.resolve_keymap(json.load(f))


def is_runnable_plan(plan):
    """计划形状判定：**legacy（`sequence`）与 IR（`atoms`）都算可跑**。

    坑表 #10（2026-11-14 修）：旧判定只认 `"sequence" in plan`，而 DSL 编译产物
    是 `{"schema_version": 1, "atoms": [...]}`（`runner/dsl.compile_to_ir`）——
    GUI 接完 DSL 控件点「运行」会直接落到"已退役"分支、**一次点击都不发**。

    判据与 `runner/actions.plan_from_dict` 的分流保持一致（它同样两种形状都吃：
    有 `atoms`/`schema_version` 走 IR 分支，否则按 `plan_version` 走 `from_v1`）。
    这里只做"看着像计划"的粗筛，真正的合法性由 `PlanRunner` 抛带 code 的错，
    免得两处各写一套校验、迟早对不上。
    """
    if not isinstance(plan, dict):
        return False
    return "sequence" in plan or "atoms" in plan


class BattleLoop:
    def __init__(self, clickset, loops=3, interval_s=12, live=True,
                 outdir=None, log_cb=None, state_cb=None, stop_event=None,
                 adb=None, support_cfg=None, turn_cb=None, quest_dir=None,
                 apple=None):
        self.clickset = clickset
        self.loops = int(loops)
        self.interval_s = int(interval_s)
        self.live = live
        # 需求 B（2026-09-13）：AP 恢复道具档位（gold/silver/copper/bronze/off）。
        # 解析顺序：显式参数 → plan.loop.apple（GUI 保存）→ keymap.loop.ap_apple
        # → 默认 gold（与既有实跑行为一致，旧计划零影响）。
        _plan_apple = ((clickset or {}).get("loop") or {}).get("apple") \
            if isinstance(clickset, dict) else None
        self.apple = apple or _plan_apple or None
        self.outdir = outdir or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "runner",
            "out", "loop_%s" % time.strftime("%Y%m%d_%H%M%S"))
        try:
            # C10 同秒冲突 → base_2…；B12 每轮开跑前清旧运行目录（保留 50）
            from plan_runner import unique_dir, prune_output_dirs
            self.outdir = unique_dir(self.outdir)
        except Exception:
            pass
        self.log_cb = log_cb or (lambda m: print(m))
        self.state_cb = state_cb or (lambda d: None)
        self.stop_event = stop_event
        self.turn_cb = turn_cb or (lambda t: None)
        self.adb = adb
        self.km = load_keymap()
        self.quest_dir = quest_dir
        self.support_cfg = support_cfg or self.load_support_cfg()
        os.makedirs(self.outdir, exist_ok=True)
        try:
            from plan_runner import prune_output_dirs
            prune_output_dirs(os.path.dirname(self.outdir))
        except Exception:
            pass
        if self.adb is None:
            self.adb = Adb(dry_run=not live,
                           workdir=os.path.join(self.outdir, "_adb_loop"))
        self.summary = ""
        # 礼装不符的可操作提示（_scan_support_page 只在**名字已对上**的行上设置）。
        # 必须在 __init__ 里显式置空：旧实现只有 setattr、没有初始化也没有复位，
        # 上一局留下的提示会让下一局的失败信息假称"本次失败与礼装有关"。
        self._ce_reject_hint = None
        # 2026-11-14：「从地图一键开跑」只代点一次关卡面板，防止面板没展开时死循环
        self._panel_tap_done = False

    # ---------- 基础 ----------
    def _log(self, m):
        self.log_cb(m)

    def _stopped(self):
        return self.stop_event is not None and self.stop_event.is_set()

    def _tap(self, x, y, tag=""):
        if not self.live:
            self._log("[DRY] %s tap(%d,%d)" % (tag, x, y))
            return
        self.adb.tap(x, y)
        self._log("%s tap(%d,%d)" % (tag, x, y))

    def _sleep(self, s):
        t0 = time.time()
        while time.time() - t0 < s:
            if self._stopped():
                return
            time.sleep(0.2)

    def _snap(self, name):
        p = os.path.join(self.outdir, name)
        try:
            self.adb.screencap(p)
            return pd.load_frame(p)
        except Exception as e:
            self._log("截图失败 %s: %s" % (name, e))
            return None

    def _match(self, img, region, tpl_path, score_th=0.55):
        if not os.path.exists(tpl_path):
            return 0.0
        tpl = pd.load_frame(tpl_path)
        x1, y1, x2, y2 = region
        h, w = img.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        sub = img[y1:y2, x1:x2]
        if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
            return 0.0
        import cv2
        res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
        mx = float(res.max())
        return 0.0 if mx != mx else mx      # NaN 守卫（平坦模板/空白区）

    # ---------- 单场战斗 ----------
    def _battle_once(self, idx):
        self._log("===== 战斗 %d/%d 开始 =====" % (idx, self.loops))
        outdir = os.path.join(self.outdir, "battle_%02d" % idx)
        # P4：计划走新执行器；旧点击集（bridge/emu_runner 链）已于 2026-09-01
        # 归档退役，不再兜底（避免踩已归档 anchors.json 的坑）。
        # 坑表 #10（2026-11-14）：判定放宽到 legacy 与 IR 两种形状——DSL 的
        # 编译产物键是 `atoms`，旧判定只认 `sequence` 会把可跑的计划判成"已退役"。
        if is_runnable_plan(self.clickset):
            sys.path.insert(0, os.path.join(sys_path, "..", "runner"))
            from plan_runner import PlanRunner  # noqa: E402
            ex = PlanRunner(self.clickset, self.quest_dir, live=self.live,
                            outdir=outdir, adb=self.adb, log_cb=self.log_cb,
                            state_cb=self.state_cb,
                            stop_event=self.stop_event,
                            turn_cb=self.turn_cb)
        else:
            self._log("计划形状无法识别（既无 sequence 也无 atoms）：请用"
                      "battle.dsl.json 编译出的 plan.ir.json，或旧的 plan.json"
                      "（旧 app.py 点击集已归档 archive/cut-20260901）")
            return 2
        rc, summary = ex.run()
        self._log("战斗 %d 结束 rc=%d (%s)" % (idx, rc, summary))
        return rc

    # ---------- 结算流程（动态点击直到出现"连续出击"/助战列表） ----------
    def _is_loot_page(self, img):
        """战利品结算页（获得的战利品）判定：金色标题带模板（2026-09-09 现场）。
        实测分离：本页 1.000 / 27 张负样本（助战/结算/AP/bond_up/出卡/演出/
        编制限制弹窗）≤0.248（阈值 0.60，余量 0.35）。"""
        return (os.path.exists(LOOT_TITLE_TPL)
                and self._match(img, LOOT_REGION, LOOT_TITLE_TPL, LOOT_TH)
                >= LOOT_TH)

    def _refresh_btn_score(self, img):
        """顶栏『列表更新』(↻) 按钮模板分（助战列表正向证据；无模板 → 0.0）。
        2026-09-13 抽出自 _locate_refresh_btn（同一几何/阈值），供 _is_support_screen
        作"这是助战列表"的正向判据——实测：8 张助战帧 1.00，其余 28 张证据帧 ≤0.48。"""
        if not os.path.exists(REFRESH_BTN_TPL):
            return 0.0
        tpl = pd.load_frame(REFRESH_BTN_TPL)
        x1, y1, x2, y2 = REFRESH_SEARCH_REGION
        h, w = img.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        sub = img[y1:y2, x1:x2]
        if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
            return 0.0
        res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
        if not np.isfinite(res).all():
            return 0.0
        return float(res.max())

    def _is_support_screen(self, img):
        """助战列表判定（2026-09-13 加固，修 #1）：行带结构 + **排除名单** + **正向证据**。

        旧实现只判"≥2 条行带且高 100..300"——结构弱判别，被战利品页（141/160px）
        与 AP 行动力回复弹窗（165/165px）连续击穿两次（v1.23 战利品页 rc=6、
        2026-09-13 审查实测 AP 弹窗同样通过 → 结算流程误报"检测到助战列表"）。
        新判据：
          1) 结构：≥2 条行带且每条 100..300（底部行被裁切仍算，实测 142~224）；
          2) 排除：AP 弹窗（消耗资源，必须走专用路径）、战利品页（有自己推进键）；
          3) 正向证据：≥2 条"整行"行带（SUP_ROW_FULL_H=180，真实行高 223~224）
             或 顶栏『列表更新』↻ 按钮模板命中（实测助战帧 1.000 / 其余 ≤0.48）。
        实测（tests/fixtures 全量）：助战 8 帧全 True；AP/战利品/结果页/编制限制/
        出卡/演出/暗屏 全 False。"""
        try:
            bands = self._row_bands(img)
        except Exception:
            bands = []
        if not (len(bands) >= 2
                and all(100 <= (b[1] - b[0]) <= 300 for b in bands)):
            return False
        # 负样本守门（顺序写死：AP 弹窗 → 战利品页）
        if self._is_ap_dialog(img):
            return False
        if self._is_loot_page(img):
            return False
        # 正向证据
        full = sum(1 for b in bands if (b[1] - b[0]) >= SUP_ROW_FULL_H)
        if full >= 2:
            return True
        return self._refresh_btn_score(img) >= REFRESH_LOCATE_TH

    # ---------- 结算期：通用处置（需求 A，2026-09-13） ----------
    def _settlement_generic_seq(self):
        """通用点击序列（keymap.loop.settlement_generic_taps 可覆盖；去重保序）。"""
        km = self.km.get("loop", {})
        raw = km.get("settlement_generic_taps", SETTLEMENT_GENERIC_TAPS)
        seq = []
        for xy in raw or []:
            try:
                pt = (int(xy[0]), int(xy[1]))
            except (TypeError, ValueError, IndexError):
                continue
            if pt not in seq:
                seq.append(pt)
        return seq

    def _settlement_state(self, img):
        """结算期画面归属（**顺序写死**，2026-09-13 修 #1）。

        返回 "repeat"/"support"/"ap"/"loot"/"formation"/"friend_request"/
        "battle"/"defeat"/"panel"。
        顺序依据：连续出击弹窗 → 战斗/失败（禁止点击）→ **AP 弹窗（先于助战列表）**
        → 编队限制弹窗 → 助战列表 → 战利品页（标签，只影响主推进键）→ **好友申请界面
        （只点『结束』；其右下键与通用主推进键同键，故必须在通用序列之前拦下）**
        → 未知面板。
        2026-09-13 审查实测：AP 弹窗在旧 `_is_support_screen` 判据下为 True →
        `_finish_result_flow` 误报"检测到助战列表"提前返回 → 3 轮 rc=6；根因即
        判定顺序（旧代码把 AP 分支写在助战之后 → 该分支不可达），故顺序写死在本函数
        并由测试守护。AP 弹窗是结算期**唯一消耗资源**的画面，必须优先且专用处理。"""
        if self._match(img, (850, 620, 1280, 820), REPEAT_BTN_TPL, 0.5) >= 0.5:
            return "repeat"
        ph, _ = pd.classify(img)
        if ph in ("command", "card_select"):
            return "battle"
        if ph == "defeat":
            return "defeat"
        if self._is_ap_dialog(img):
            return "ap"
        if self._is_formation_restrict(img):
            return "formation"
        if self._is_support_screen(img):
            return "support"
        if self._is_loot_page(img):
            return "loot"
        if self._is_friend_request_dialog(img):
            return "friend_request"
        return "panel"

    def _settlement_keep_unknown(self, img, n):
        """未知面板留帧（最多 SETTLEMENT_UNKNOWN_KEEP 张，供事后补模板/排查）。"""
        if n > SETTLEMENT_UNKNOWN_KEEP:
            return
        try:
            p = os.path.join(self.outdir, "_panel_unknown_%02d.png" % n)
            cv2.imencode(".png", img)[1].tofile(p)
        except Exception:
            pass

    def _finish_result_flow(self, timeout_s=FINISH_TIMEOUT_S):
        """结算期通用处置（需求 A，2026-09-13 重写）。

        用户需求（2026-09-13）：结算阶段会额外冒出"满羁绊/羁绊礼装/掉落礼装/
        额外掉落列表/战利品页/详情弹窗"等画面，它们只须"点确认/点任意处/点左上角
        返回"即可继续，且**都不消耗资源**（不用苹果/晶石/体力）→ 用一套通用循环把
        它们推到连续出击弹窗，不再逐画面写模板分支。

        算法：
          1. 每拍快照 → `_settlement_state` 判归属（顺序写死，见该函数）；
          2. "repeat"/"support"=成功；"battle"/"defeat"=停止（防误点 + 撤退铁律）；
             "ap"=交 `_handle_ap_dialog` 专用路径（通用点击**绝不碰** AP 弹窗）；
             "formation"=点关闭；"loot"=先点实测『下一步』再继续；其余=通用处置；
          3. 通用点击序列（主推进键 → 底部确定 → 面板任意点 → 左上角返回）：
             每点一次再快照——画面变化 ≥ SETTLEMENT_PROGRESS_FRAC 视为该点有反应
             （回到序列第 1 项）；无变化则换下一个点；整轮全无反应计一轮，连续
             `settlement_max_no_progress`(默认 2) 轮 → 停止（人工接管）。
             （旧实现按固定顺序盲点 4 个坐标轮换，未知面板能否消除靠运气。）
          4. BACK 仍是**最后手段**：整轮无反应且模板确认当前为模态面板
             （bond_up/overlay）时发一次；非模态（报酬页等）绝不发（C16 铁律），
             改用通用序列内的左上角返回点击。
        返回 True=已到连续出击/助战列表；False=停下（战斗/失败界面、AP 无法处理、
        多轮无进展）。"""
        km = self.km.get("loop", {})
        if not self.live:
            self._log("[DRY] 结算流程：通用面板处置直到连续出击/助战列表"
                      "（上限 %ds）" % timeout_s)
            self._sleep(0.5)
            return True
        seq = self._settlement_generic_seq()
        if not seq:
            # B9（2026-09-05）：keymap 误删点击序列 → 旧实现 i % len([]) ZeroDivisionError
            self._log("结算流程：keymap.loop 缺少 settlement_generic_taps"
                      "（点击序列为空）→ 停止（人工修正 keymap）")
            return False
        back_enabled = bool(km.get("settlement_back_enabled", True))
        max_no_progress = int(km.get("settlement_max_no_progress",
                                     SETTLEMENT_MAX_NO_PROGRESS))
        tap_gap = float(km.get("settlement_tap_gap_s", SETTLEMENT_TAP_GAP_S))
        deadline = time.time() + timeout_s
        idx = 0
        no_progress = 0
        taps_done = 0
        unknown_n = 0
        self._settlement_fail_reason = ""
        while time.time() < deadline and taps_done < SETTLEMENT_MAX_TAPS:
            if self._stopped():
                return False
            img = self._snap("_result_flow.png")
            if img is None:
                self._sleep(1.0)
                continue
            state = self._settlement_state(img)
            if state == "repeat":
                self._log("结算流程：检测到连续出击弹窗")
                return True
            if state == "support":
                self._log("结算流程：检测到助战列表（行带 + 正向证据）")
                return True
            if state == "battle":
                ph, _ = pd.classify(img)
                self._settlement_fail_reason = ("画面仍为战斗界面(%s)，未进入结算"
                                                "（防误点）" % ph)
                self._log("结算流程：%s → 停止循环" % self._settlement_fail_reason)
                return False
            if state == "defeat":
                self._settlement_fail_reason = "失败界面（铁律：等人工撤退）"
                self._log("结算流程：失败界面 → 停止")
                return False
            if state == "ap":
                # AP 弹窗：结算期唯一消耗资源的画面 → 只走专用路径（需求 B）
                if not self._handle_ap_dialog(img):
                    self._settlement_fail_reason = ("行动力回复弹窗处理失败"
                                                    "（未点圣晶石，人工接管）")
                    self._log("结算流程：%s → 停止" % self._settlement_fail_reason)
                    return False
                self._log("结算流程：行动力回复弹窗已处理 → 继续结算推进")
                idx = 0
                no_progress = 0
                continue
            if state == "formation":
                self._log("结算流程：『编制限制』弹窗 → 点关闭")
                self._close_formation_restrict()
                idx = 0
                continue
            if state == "friend_request":
                # 非好友助战结算后的『是否发送好友申请?』（2026-09-18 用户需求）：
                # 只点左下『结束』——通用序列主推进键 (1389,798) 会点到右下
                # 『申请好友』（误发好友申请），故本分支必须先于通用序列执行。
                if not self._handle_friend_request_dialog(img):
                    self._settlement_fail_reason = ("好友申请界面处理失败"
                                                    "（已点『结束』但界面仍在，"
                                                    "未点『申请好友』，人工接管）")
                    self._log("结算流程：%s → 停止" % self._settlement_fail_reason)
                    return False
                idx = 0
                no_progress = 0
                continue
            if state == "loot":
                lx, ly = km.get("loot_next_tap", LOOT_NEXT_TAP)
                tx, ty = int(lx), int(ly)
                tag = "战利品-下一步"
                self._log("结算流程：战利品/额外掉落页（获得的战利品）"
                          "→ 点『下一步』(%d,%d)" % (tx, ty))
            else:
                ph, _ = pd.classify(img)
                unknown_n += 1
                self._settlement_keep_unknown(img, unknown_n)
                tx, ty = seq[idx % len(seq)]
                tag = "结算通用处置#%d/%d" % (idx + 1, len(seq))
                self._log("结算流程：额外画面/未知面板（phase=%s，留帧 "
                          "_panel_unknown_%02d.png）→ 通用处置 (%d,%d)"
                          % (ph, unknown_n, tx, ty))
            self._tap(tx, ty, tag)
            taps_done += 1
            self._sleep(tap_gap)
            img2 = self._snap("_result_flow.png")
            if img2 is None:
                idx += 1
                continue
            d = pd.frames_differ(img, img2)
            if d >= SETTLEMENT_PROGRESS_FRAC:
                self._log("  点击 (%d,%d) 有反应（变化 %.3f）→ 回到序列第 1 项"
                          % (tx, ty, d))
                idx = 0
                no_progress = 0
            else:
                self._log("  点击 (%d,%d) 无反应（变化 %.3f）→ 试下一个点"
                          % (tx, ty, d))
                idx += 1
                if idx >= len(seq):
                    idx = 0
                    no_progress += 1
                    self._log("  整轮 %d 个点均无反应（第 %d/%d 轮）"
                              % (len(seq), no_progress, max_no_progress))
                    # BACK 最后手段：仅在模板确认模态面板时（C16，2026-09-07）；
                    # 修 #8（2026-09-13）：预算上提到 _settlement_and_repeat（整场
                    # 结算最多 1 次），旧实现是每次调用各 1 次 → 最多 3 次。
                    if back_enabled and not getattr(self, "_settlement_back_used",
                                                    False):
                        bph, _ = pd.classify(img2)
                        if bph in ("bond_up", "overlay"):
                            self._log("结算流程：画面 phase=%s（模态面板模板确认）"
                                      "→ 尝试一次 BACK（最后手段）" % bph)
                            self.adb.keyevent(BACK_KEY)
                            self._sleep(1.0)
                        else:
                            self._log("结算流程：画面 phase=%s **非模态面板"
                                      "（模板确认未过）→ 不发 BACK**"
                                      "（防报酬页误退，人工接管）" % bph)
                        self._settlement_back_used = True
                    if no_progress >= max_no_progress:
                        self._settlement_fail_reason = (
                            "连续 %d 轮无进展（点过 %s；未知面板最后截图"
                            "_panel_unknown_*.png 已留档）"
                            % (no_progress, seq))
                        self._log("结算流程：%s → 停止（人工接管）"
                                  % self._settlement_fail_reason)
                        return False
        self._log("结算流程：%ds/%d 次点击内未出现连续出击/助战列表"
                  "（最后截图留档）；将由多轮重试继续" % (timeout_s, taps_done))
        return True

    def _repeat_dialog(self):
        """是否连续进行同一关卡弹窗：命中 → 点"连续出击"并等助战列表，返回 True；
        未命中 → 返回 False（由 _settlement_and_repeat 决定重试/停止）。"""
        img = self._snap("_repeat_check.png")
        if img is None:
            return False
        km = self.km.get("loop", {})
        x, y = km.get("repeat_start", [1042, 723])
        if self._match(img, (850, 620, 1280, 820), REPEAT_BTN_TPL) >= 0.5:
            self._tap(x, y, "连续出击")
            self._sleep(4.0)
            wait_s = km.get("support_list_wait_s", 8)
            self._log("等待助战列表加载 %ds" % wait_s)
            self._sleep(wait_s)
            return True
        self._log("未检测到‘是否连续进行同一关卡’弹窗（可能仍在报酬/额外面板页）")
        return False

    def _settlement_and_repeat(self):
        """结算面板处理 + 连续出击（2026-09-04 第8轮）。

        结算可能插入"羁绊提升/礼装获得"等额外面板：旧流程 _finish_result_flow
        单轮 25s 超时后直接进入（未检测到弹窗则跳过出击）→ 助战匹配失败 rc=6
        中断。本轮改为多轮重试：每轮 = 通用面板处置 + 连续出击弹窗检测；直到弹窗
        出现并点击，或达到 result_flow_attempts 轮上限。
        2026-09-13：本函数 = **一场战斗的结算流程**，BACK 预算在此重置（整场最多 1 次，
        与 README/铁律"最多发一次 BACK"一致；旧实现每轮各发一次=最多 3 次）。
        返回 (ok, msg)。"""
        km = self.km.get("loop", {})
        attempts = int(km.get("result_flow_attempts", SETTLEMENT_ATTEMPTS))
        self._settlement_back_used = False       # 修 #8：整场结算 BACK 预算
        for i in range(1, attempts + 1):
            if self._stopped():
                return False, "用户停止（结算流程中）"
            self._settlement_fail_reason = ""
            if not self._finish_result_flow():
                reason = (getattr(self, "_settlement_fail_reason", "")
                          or "结算未触发/画面仍为战斗界面")
                return False, "结算流程停止：%s" % reason
            if self._repeat_dialog():
                return True, ""
            if i < attempts:
                self._log("结算流程第 %d/%d 轮：未检测到连续出击弹窗（可能仍在"
                          "报酬/羁绊提升/礼装获得面板页），继续点击" % (i, attempts))
                self._sleep(2.0)
        return False, ("结算流程 %d 轮仍未出现连续出击弹窗（可能是无法消除的"
                       "额外面板）→ 停止（人工接管）" % attempts)

    # ---------- 助战选择（行带自适应 + 双模板匹配；遍历页+刷新） ----------
    def load_support_cfg(self):
        if os.path.exists(SUPPORT_CFG):
            try:
                with open(SUPPORT_CFG, "r", encoding="utf-8-sig") as f:
                    cfg = json.load(f)
                # C10（2026-09-07 第20轮）：配置改存相对路径（相对 gui/，
                # 工程可移动/克隆）；旧绝对路径兼容（isabs 不再解析）。
                for _k in ("portrait", "ce", "name"):
                    _v = cfg.get(_k)
                    if isinstance(_v, str) and not os.path.isabs(_v):
                        cfg[_k] = os.path.join(sys_path, _v)
                return cfg
            except Exception:
                return None
        return None

    def _row_bands(self, img):
        """检测助战列表行：名字条带（cfg 或默认 x 630..1060）亮像素投影分段。
        每行高度 >= ROW_MIN_H；过滤顶部工具栏（y<SUP_SCAN_TOP 的短带忽略）。

        ★返回的 y0 可能是**被顶边截断的伪值**（恰好等于 SUP_SCAN_TOP）：
        那是"这一行确实存在，但上半截在扫描起点之上"。真实 y0 由
        `_grid_top_y0` 按行距网格反推，只用于裁剪/打分/点击位；
        这里的返回值保持原样，`_is_support_screen` 等形状判据才不会被改变。
        """
        cfg = self.support_cfg or {}
        nx1, nx2 = cfg.get("name_x", NAME_STRIP_X)
        r = img[..., 2].astype(int)
        g = img[..., 1].astype(int)
        b = img[..., 0].astype(int)
        v = np.maximum(np.maximum(r, g), b)
        strip = v[:, int(nx1):int(nx2)]
        rows = (strip >= 150).sum(axis=1)
        bands = []
        k = SUP_SCAN_TOP
        while k < 900:
            if rows[k] >= 8:
                k2 = k
                while k2 < 900 and rows[k2] >= 8:
                    k2 += 1
                if k2 - k >= ROW_MIN_H:
                    bands.append((k, k2))
                k = k2
            else:
                k += 1
        return bands

    def _grid_top_y0(self, bands):
        """被顶边截断的首行 → 用行距网格反推真实 y0（2026-11-15）。

        背景（B 级真机实测）：`_row_bands` 从 SUP_SCAN_TOP(220) 起扫，而滑落点
        不可能总落在行距的整数倍上，所以顶行常常只露出下半截，行带被截成
        `(220, y1)`。此时 `_name_banner_crop` 会用 `220+12 .. 220+52` 去裁，
        裁到的是行**中段**而不是名字条 → `_text_mask` 几乎无墨迹 → 分数暴跌
        （实测同一行 0.431/0.722/0.299/0.072/0.258，看不出是同一人）。
        因为行距恒定 ROW_GAP，用下一行的 y0 减去一个行距就能还原它：
        实测补回后同一批帧是 0.967/0.926/0.952/0.521/0.498，±2px 内都过双门。

        只在"首带起点就是扫描起点、且下面还有行"时生效；其它情形返回原值，
        所以未截断的页面行为与旧版完全一致。
        返回与 `bands` 等长的 `[(裁剪用 y0, y1), ...]`。
        """
        fix = []
        for idx, (y0, y1) in enumerate(bands):
            if idx == 0 and y0 <= SUP_SCAN_TOP and len(bands) >= 2:
                guess = bands[1][0] - ROW_GAP
                # 只有"补出来的这一行高度也像一整行"才认——这是 fail-closed：
                # 万一那真是列表顶部的一行（起点恰好等于扫描起点），补出来的
                # 高度会是 250-47 之类的怪值，这里直接不受理，保持原值。
                h = y1 - guess
                if 0 < guess < y0 and SUP_ROW_FULL_H <= h <= ROW_GAP + 10:
                    fix.append((guess, y1))
                    continue
            fix.append((y0, y1))
        return fix

    def _is_quest_panel(self, img):
        """当前画面是不是"地图 + 关卡面板已展开"（2026-11-14，一键开跑用）。"""
        return self._match(img, QUEST_PANEL_REGION, QUEST_PANEL_TPL,
                           QUEST_PANEL_TH) >= QUEST_PANEL_TH

    def _scan_by_servant(self, img, ref, rows):
        """按属性逐行打分并挑一行（2026-11-14，`mode="servant"` 专用）。

        返回形状与名字门一致：`(行号, y0, 命中分, 头像分, CC)`——第三位放从者分，
        第五位放礼装最低分（没有礼装模板时给 None），让调用方的日志格式不必分叉。
        """
        tpl = ref.get("servant")
        ce_th = float(ref.get("ce_th") or SUP_CE_TH)
        want_ce = ref.get("ce") or []
        for r in rows:
            r["s"] = round(_servant_score(img, r["y0"], tpl), 3)
            # 礼装 AND 判定复用老函数；只有从者已经对上的行才有意义，
            # 但这里先全算，省得后面再切一次图。
            if want_ce and r.get("kind"):
                boxes = SUP_CE_BOX.get(r["kind"], [])
                bad = []
                for si, want in enumerate(want_ce):
                    if want is None:
                        continue
                    box = boxes[si] if si < len(boxes) else None
                    # ★ 2026-11-15：走"按可见部分比"的共用实现 —— 底部行被屏幕
                    #   截断时，旧路径会拿完整模板去比加边窗口，`_crop_box` 静默
                    #   截断后 `big.shape[0] < want.shape[0]` → 返回 0.0 → 误判
                    #   "礼装不符" → 把正确的人拒掉。名字模式已修，这里同步。
                    sc, used = _ce_score_visible(img, r["y0"], box, want)
                    if not used:
                        continue
                    sc = sc or 0.0
                    if sc < ce_th:
                        bad.append((si + 1, round(sc, 3)))
                r["ce_bad"] = bad
        top, why = pick_servant_row(
            rows, servant_th=float(ref.get("servant_th") or SUP_SERVANT_TH),
            ce_th=ce_th, require_ce=bool(ref.get("require_ce")))
        self._log("按从者选助战：%s" % why)
        if top is None:
            self._log("本页无匹配从者：行=%s"
                      % [(r["i"], r.get("s"), r.get("h")) for r in rows])
            return None
        ce_min = None
        if top.get("ce"):
            vals = [v for v in top["ce"] if v is not None]
            ce_min = min(vals) if vals else None
        self._servant_match = top          # 供 _dump_support_match 之外的场景查
        return top["i"], top["y0"], float(top.get("s") or 0.0), \
            float(top.get("port") or 0.0), ce_min

    def _scan_support_page(self, img, ref):
        """当前可见页逐行比对参照（v4，2026-09-21：修「匹配上了却点错人」）。

        判据（四条**同时**成立才命中，全部来自标注对实测标定）：
          1. 名字掩码 IoU ≥ SUP_NAME_IOU_TH(0.82)
          2. 名字掩码 CCOEFF ≥ SUP_NAME_CC_TH(0.86)
          3. 与次高行的 IoU 优势 ≥ SUP_NAME_IOU_MARGIN(0.15)
          4. 与次高行的 CC 优势 ≥ SUP_NAME_CC_MARGIN(0.10)
        其中 3/4 仅当次高行也过了头像门时才有对象；**唯一候选**时不再"无比较即
        放行"，由 1/2 的绝对门槛兜底（旧 v3 的 `second is None` 分支就是这样被
        0.592/0.357 的错人行钻过去的）。
        头像门（port ≥ SUP_PORT_MIN 0.30）只作"完全不是同一张立绘"的粗否决；
        ★标定证明它**不能抬高**：硬负样本 N1 的头像分 0.648 高于硬正样本 P3 的
        0.610（见 SUP_PORT_MIN 注释）。

        为什么不再用 OR（旧实现）：旧版"IoU≥0.55 或 CC≥0.85"里，0.55 落在错人
        分布（0.55~0.67）内部，用户 2026-09-21 现场即被 0.592 命中（点中
        「绾红绫」而非参照的「水银」）。
        实测标定（窗口 x366..640/h46 + ±8/±4 位移）：
          正：self-0902 1.000/1.000、self-0908 1.000/1.000、跨样式硬正样本 0.915/0.951
          负：刷新异列表 ≤0.489/0.496、换页 0908 ≤0.279/0.225、现场误点 ≤0.548/0.602
        返回 (行号1..N, y0, 命中分数, 头像分) 或 None。"""
        bands = self._row_bands(img)
        if not bands:
            self._log("行带为空（当前画面疑似非助战列表）")
            return None
        # ★2026-11-15：顶行被扫描起点截断时用行距网格补回真实 y0。只影响
        #   "怎么裁这一行"（名字窗/头像/礼装/点击位），行带本身与日志里的
        #   原始 bands 不变——`_is_support_screen` 等形状判据不受影响。
        fix = self._grid_top_y0(bands)
        if fix and fix[0][0] != bands[0][0]:
            self._log("顶行行带被截断（行带 y0=%d）→ 按行距 %d 反推真实 y0=%d"
                      % (bands[0][0], ROW_GAP, fix[0][0]))
        ref_kind = ref.get("kind")          # v1 参照无 kind → 走旧窗口（零回归）
        ref_ce = ref.get("ce") if ref_kind else None
        ce_th = float(ref.get("ce_th") or SUP_CE_TH)
        rows = []
        for i, ((_by0, _by1), (y0, y1)) in enumerate(zip(bands, fix), 1):
            # 从这里起 y0/y1 是**裁剪用**的真实行范围：未被截断时与行带逐值相同，
            # 被截断时已按行距网格补回（见 `_grid_top_y0`）。名字窗、头像列、
            # 礼装槽、行高与最终点击位都跟着它走，行带原值只留在日志里。
            if y1 - y0 < 100:
                continue                    # 半截行忽略
            kind = _row_kind(img, y0, y1) if ref_kind else None
            # 名字窗顶部被页头盖住的行数（0 = 整窗可见；只有首行可能非零）。
            cut = _name_head_cut(img, y0, kind)
            name_ref = ref["name"]
            if cut:
                # 参照侧必须同步切掉同样行数——`_name_score` 只比两图共有部分，
                # 只切一边等于拿"半截名字"去配"整名字"，分数反而更低。
                name_ref = name_ref[cut:]
            if ref_kind and kind != ref_kind:
                # ★2026-11-18：不再一遇到 kind 不同就跳过。
                # `_row_kind` 只在 (270,4,395,50) 那个固定小窗里匹配礼装标签，
                # 实测同一物理行会 normal/grand 乱跳（命中 0.88~0.99、落空
                # 0.068~0.374，中间几乎没有样本），而它的分值分布是断崖式的：
                # 落空就代表"这个布局判定根本不可信"，不等于"布局不同"。
                # 旧实现直接 continue，于是 kind 抖一下整行就被判死（B 级：
                # 12 步跨页测试里这类跳过和"页头遮挡"数量相当）。
                # 现在按参照口径重算一次名字窗：参考布局的名字分也过双门
                # 才采用（名字仍是 AND 门，不会放松成"猜"），否则照旧跳过。
                alt = _name_head_cut(img, y0, ref_kind)
                alt_c = _name_banner_crop(img, y0, y1, ref_kind, cut=alt)
                alt_ref = ref["name"][alt:] if alt else ref["name"]
                alt_cc, alt_n = ((0.0, 0.0) if alt_c is None
                                 else _name_score(alt_c, alt_ref))
                if not (alt_n >= SUP_NAME_IOU_TH and alt_cc >= SUP_NAME_CC_TH):
                    self._log("行%d 是%s行、参照是%s行 → 布局不同（礼装位置不同），"
                              "跳过" % (i, KIND_CN.get(kind, kind),
                                        KIND_CN.get(ref_kind, ref_kind)))
                    continue
                self._log("行%d 行类型判成%s、但按%s口径名字分 %.2f/%.2f 过门 → 以参照"
                          "口径继续（`_row_kind` 小窗漏判）"
                          % (i, KIND_CN.get(kind, kind),
                             KIND_CN.get(ref_kind, ref_kind), alt_n, alt_cc))
                kind, cut, name_ref = ref_kind, alt, alt_ref
            name_c = _name_banner_crop(img, y0, y1, kind, cut=cut)
            if name_c is None:
                continue
            sc_cc, sc_n = _name_score(name_c, name_ref)
            if kind:
                port = _crop_box(img, y0, SUP_PORT_BOX.get(kind,
                                                           SUP_PORT_BOX["normal"]))
                sc_p = _tpl_score(port, ref["portrait"]) if port is not None else 0.0
            else:
                ph = min(SUP_PORT_DY[1], img.shape[0] - y0)
                if ph > 20:
                    port = img[y0:y0 + ph, SUP_PORT_X[0]:SUP_PORT_X[1]]
                    sc_p = _tpl_score(port, ref["portrait"][:ph])
                else:
                    sc_p = 0.0
            # 礼装 AND：参照里存了几张就比几张（空槽不参与）；任一不符 → 行作废
            # ★ 2026-11-15：改用共用的 `_ce_score_visible` —— 底部行被截断时按
            #   可见部分比（细节见该函数 docstring），两条选助战路径口径必须一致，
            #   否则"按名字选"能用、"按从者选"被同一个 bug 咬。
            sc_ce, ce_bad = [], []
            if kind and ref_ce:
                boxes = SUP_CE_BOX.get(kind, [])
                for si, want in enumerate(ref_ce):
                    box = boxes[si] if si < len(boxes) else None
                    sc, used = _ce_score_visible(img, y0, box, want)
                    if not used:
                        sc_ce.append(None)
                        continue
                    sc = round(sc or 0.0, 3)
                    sc_ce.append(sc)
                    if sc < ce_th:
                        ce_bad.append((si + 1, sc))
            rows.append({"i": i, "y0": y0, "h": y1 - y0,
                         "iou": sc_n, "cc": sc_cc,
                         "port": sc_p, "kind": kind, "ce": sc_ce,
                         "ce_bad": ce_bad})
        if not rows:
            self._log("行带 %s 但未检测到名字横幅（页面异常？）" % (bands,))
            return None
        # ★2026-11-14：按属性选助战（mode="servant"）——不认好友名，只认从者。
        # 旧参照（无 mode 字段）一律走下面的名字门，零回归。
        if ((ref or {}).get("mode") == "servant"
                and ref.get("servant") is not None):
            return self._scan_by_servant(img, ref, rows)
        # 头像粗否决门：剔除"完全不是同一张立绘"的行（详见 SUP_PORT_MIN 注释）
        gated = [r for r in rows if r["port"] >= SUP_PORT_MIN]
        if not gated:
            _best = max(rows, key=lambda r: r["iou"])
            self._log("本页未匹配：全部行头像分 < %.2f（参照行不在本页/全为异从者）"
                      "；名字最高=%d行(IoU %.2f/CC %.2f)"
                      % (SUP_PORT_MIN, _best["i"], _best["iou"], _best["cc"]))
            return None
        rows = gated
        # 名字门（绝对双门）先算：它决定"这一行到底是不是目标从者"。
        # ★2026-11-08 修：礼装提示**只对"名字已对上"的行**发出。
        #   旧实现在名字门**之前**就把 ce_bad 行叫「礼装不符 → 请重存参照」，
        #   而头像粗筛只有 0.30，页面上大量异从者都能过 → 每页都刷这条提示，
        #   把"页签点错 / 参照过期"误诊成"好友换了礼装"。
        #   现场（2026-11-08 14:53 大空洞验收跑）：三行被点名的其实是
        #   伊吹童子 / 摩根 / 八云武，名字分数 0.33~0.37 —— 差一点让人把
        #   一份还能用的参照重存掉（重存到错行 = 之后会点错人）。
        name_ok = [r for r in rows
                   if r["iou"] >= SUP_NAME_IOU_TH and r["cc"] >= SUP_NAME_CC_TH]
        # 礼装 AND 门：名字/头像都对，但礼装不同 = 配置不同（不是同一套助战）
        ce_ok = [r for r in rows if not r.get("ce_bad")]
        for r in name_ok:
            if r.get("ce_bad"):
                self._ce_reject_hint = ("行%d 礼装不符（%s < %.2f）→ 视为不同配置；"
                                       "若确认是同一套（例如好友刚把礼装满破），"
                                       "请在该关助战界面点一次「保存第一行」重存参照；"
                                       "否则换一个助战"
                                       % (r["i"], "、".join("#%d=%.3f" % (n, s2)
                                                           for n, s2 in r["ce_bad"]),
                                          ce_th))
                self._log(self._ce_reject_hint)
        if name_ok and not [r for r in name_ok if not r.get("ce_bad")]:
            self.summary = ("名字已对上但礼装不符 → 不点击（要的是同一套配置）。"
                            "确认配置没变就重存参照（保存第一行）")
            self._log("名字已对上、但礼装全不过 → 不点击（要换的是「那一套」）")
            return None
        rows = ce_ok or rows
        rows.sort(key=lambda r: r["iou"], reverse=True)
        top, second = rows[0], (rows[1] if len(rows) > 1 else None)
        _m2 = ("%.2f/%.2f" % (second["iou"], second["cc"])) if second is not None \
            else "无"
        # v4 判据：绝对双门（IoU+CC）**且**两条优势门都要满足；
        # 唯一候选（次高行没过头像门）时不再"无比较即放行"——由绝对门兜底。
        if (top["iou"] >= SUP_NAME_IOU_TH and top["cc"] >= SUP_NAME_CC_TH
                and (second is None
                     or (top["iou"] - second["iou"] >= SUP_NAME_IOU_MARGIN
                         and top["cc"] - second["cc"] >= SUP_NAME_CC_MARGIN))):
            # B2（2026-09-21）：可选的 OCR 文本确认——**只否决，不新增点击**。
            # 默认关闭（keymap.loop.support_ocr 未开 → confirm 恒 None，行为与
            # 纯图像判据完全一致）。实测两条引擎在本项目短名+彩色描边字上都会
            # 读错（水银→水铂/咕哒子酱→咕哒子雪），故默认不开；开启后若两侧都
            # 读出且文本不同，则本行否决（宁可漏、不可错）。详见 gui/support_ocr.py。
            # ★2026-11-18：这里也要按页头裁剪——`support_ocr=on` 时若首行名字
            #   上半截被页头盖住，OCR 读到的是残缺文字，会把**正确**的命中否决掉。
            verdict = _ocr_confirm(
                _name_banner_crop(img, top["y0"],
                                  min(img.shape[0], top["y0"] + 240),
                                  cut=_name_head_cut(img, top["y0"],
                                                     top.get("kind"))),
                ref.get("name"))
            if verdict is False:
                self._log("行%d 图像判据已过但 OCR 文本不一致 → 否决"
                          "（support_ocr=on；如频繁误拒请关闭该开关）" % top["i"])
                return None
            # 第 5 项 = CC（供命中日志同时打印两个分数：用户报障时唯一可查线索）
            return top["i"], top["y0"], top["iou"], top["port"], top["cc"]
        self._log("本页未匹配：行带=%s 最高=%d行(IoU %.2f/CC %.2f，次高 "
                  "IoU/CC %s，头像 %.2f)；门槛 IoU≥%.2f 且 CC≥%.2f，"
                  "优势 IoU≥%.2f / CC≥%.2f"
                  % (bands, top["i"], top["iou"], top["cc"], _m2, top["port"],
                     SUP_NAME_IOU_TH, SUP_NAME_CC_TH,
                     SUP_NAME_IOU_MARGIN, SUP_NAME_CC_MARGIN))
        return None

    def _dump_support_match(self, img, ref, y0, idx):
        """落一张"参照 vs 命中行"并排复核图 `_support_match_rowN.png`（B1）。

        用途：v4 判据把"错人"从"点错"变成"停下"，但用户仍需要一眼确认
        "点的是不是那个人"。复核图 = 上排[参照名字窗 | 命中行名字窗]，
        下排[参照整行 | 命中行整行]。失败只记日志，绝不影响主流程。
        """
        try:
            name_hit = _name_banner_crop(img, y0, min(img.shape[0], y0 + 240))
            ref_name = ref.get("name")
            ref_strip = ref.get("strip")
            h, w = img.shape[:2]
            strip_hit = img[y0:min(h, y0 + SUP_STRIP_H),
                            SUP_STRIP_X[0]:SUP_STRIP_X[1]]
            tiles = []
            if ref_name is not None and name_hit is not None:
                hh = min(ref_name.shape[0], name_hit.shape[0])
                tiles.append(np.hstack([ref_name[:hh], np.full((hh, 12, 3), 255,
                                                              np.uint8),
                                        name_hit[:hh]]))
            if ref_strip is not None:
                hh = min(ref_strip.shape[0], strip_hit.shape[0])
                tiles.append(np.hstack([ref_strip[:hh],
                                        np.full((hh, 12, 3), 255, np.uint8),
                                        strip_hit[:hh]]))
            if not tiles:
                return
            tw = max(t.shape[1] for t in tiles)
            canvas = np.full((sum(t.shape[0] for t in tiles) + 12, tw, 3),
                             255, np.uint8)
            yy = 0
            for t in tiles:
                canvas[yy:yy + t.shape[0], :t.shape[1]] = t
                yy += t.shape[0] + 12
            p = os.path.join(self.outdir, "_support_match_row%d.png" % idx)
            ok, buf = cv2.imencode(".png", canvas)
            if ok:
                # 走 open（不用 ndarray.tofile：后者绕过 exe 版路径映射，见 A3）
                with open(p, "wb") as f:
                    f.write(buf.tobytes())
        except Exception as e:                       # noqa: BLE001
            try:
                self._log("复核图落盘失败（不影响流程）：%r" % (e,))
            except Exception:
                pass

    def _drag_support_rail(self, down=True):
        """把助战列表向下/向上滚动**两行**（2026-11-15 改）。

        为什么是两行而不是"一行"：行距恒为 ROW_GAP(250)，用户 2026-11-15 现场
        指出的问题正是"下拉长度超过两个名字栏的宽度，某一栏被半遮挡导致无法
        判断、上次的助战被划过去了"。实测（同一页面连滑 8 步，用"上一帧每行
        名字条在下一帧找对应、CC≥0.80 算同一行"统计重叠行数）：
          · 旧值 330px / 300ms → 每步重叠 **0 行**，即一次跨 2 行以上，
            中间那行整段被跳过（这正是"目标行明明在列表里却没扫到"的机制）；
          · 500px / 3000ms → 前 6 步**重叠 1 行**（正好跨 2 行、每页留 1 行
            搭桥），位移实测 501~510px = 2.01~2.04 行；
          · 同 500px 但 MS=2000/2400 → 不连续（多数步重叠 0 行）。
        ★拖动像素数**是可以标定的**——v5 那句"不可控"只在旧的 330px/300ms 快拖
        下成立（同一组坐标快拖 461px / 慢拖 94px：惯性没走完位移就交给系统估算）。
        2026-11-18 在 **3000ms 固定时长**下逐档实测，位移与拖动量近 1:1 且稳定：
        拖动 500→503~508、495→495~498、490→492、480→484、470→473（恒有
        +3~8px 的正偏差）。所以两行的正确拖动量是 `SUP_SCROLL_LEAD_PX`(495)，
        不是 2×ROW_GAP(500)：500 会让每步多走 ~5px，12 步累积 60px，把顶行
        推进页头（用户 2026-11-18 报障"第一栏上面被遮住"就是这么来的）。
        时长仍走 keymap 的 `support_scroll_ms`（默认 3000）——换时长必须重新标定，
        惯性窗口一改，1:1 这个关系就不成立了。
        """
        km = self.km.get("loop", {})
        _lead = SUP_SCROLL_LEAD_PX
        pts = km.get("support_scroll_down" if down
                     else "support_scroll_up",
                     [1100, 780, 1100, 780 - _lead] if down
                     else [1100, 280, 1100, 280 + _lead])
        try:
            ms = int(km.get("support_scroll_ms", 3000))
        except (TypeError, ValueError):
            ms = 3000
        if not self.live:
            self._log("[DRY] support scroll %s (%s / %dms)"
                      % ("下滑" if down else "上滑", pts, ms))
            return
        self.adb.swipe(pts[0], pts[1], pts[2], pts[3], ms)
        self._log("列表%s两行（拖动 %dpx / %dms）"
                  % ("下滑" if down else "上滑",
                     abs(int(pts[3]) - int(pts[1])), ms))
        self._sleep(1.5)

    def _dismiss_modal_popup(self, img):
        """画面为模态弹窗（『设定选择顺序』设置弹窗等）→ BACK 关闭，返回 True。

        2026-09-13 修 #3：该弹窗覆盖在助战/选卡画面之上，行带判据失效 → 旧流程
        在 _support_select 的"非列表画面守卫"里直接停止（rc=6）；且整帧 classify
        旧判据为 card_select（plan_runner 会开始出卡点击）。现统一按 popup 处理：
        这里的 BACK 与 plan_runner._poll 的 popup 分支同源（弹窗=BACK 安全场景，
        铁律允许），关闭后由调用方重新截图继续。"""
        if img is None:
            return False
        if pd.classify(img)[0] != "popup":
            return False
        self._log("画面为模态弹窗（popup，如『设定选择顺序』）→ BACK 关闭后继续")
        self.adb.keyevent(BACK_KEY)
        self._sleep(1.0)
        return True

    def _is_refresh_confirm(self, img):
        """『列表更新』确认弹窗判定（2026-09-05 诺亚关现场）：点「列表更新」后
        弹出"将更新「助战选择」界面的成员列表。是否确认执行？"（否/是），
        不点『是』列表不会刷新且流程被弹窗卡死。模板=『是』按钮；实测弹窗
        1.0 vs 助战列表 ≤0.45（阈值 0.75）。"""
        return os.path.exists(REFRESH_CONFIRM_TPL) and (
            self._match(img, REFRESH_CONFIRM_REGION, REFRESH_CONFIRM_TPL,
                        REFRESH_CONFIRM_TH) >= REFRESH_CONFIRM_TH)

    def _handle_refresh_confirm(self):
        """确认弹窗 → 点『是』（keymap loop.refresh_confirm_tap 可调）。
        返回 True=已处理；False=未检测到弹窗。"""
        img = self._snap("_refresh_confirm.png")
        if img is None or not self._is_refresh_confirm(img):
            return False
        km = self.km.get("loop", {})
        x, y = km.get("refresh_confirm_tap", REFRESH_CONFIRM_TAP)
        self._log("列表更新确认弹窗 → 点『是』(%d,%d)" % (int(x), int(y)))
        self._tap(int(x), int(y), "列表更新-确认")
        self._sleep(1.2)
        return True

    def _locate_refresh_btn(self, img=None):
        """顶栏模板定位"列表更新"按钮（↻图标）；返回 (中心x, 中心y) 或 None。
        C12（2026-09-05 13:33 现场）：旧 keymap 坐标 (1470,165) 点在"等级顺序"
        排序按钮 → 弹出"设定选择顺序"设置弹窗 → 流程错乱中断。模板只在顶栏
        按钮带（REFRESH_SEARCH_REGION）搜索；实测按钮 1.000 / 同带"等级顺序"
        0.251（阈值 0.75）。
        2026-09-13：分数计算抽为 `_refresh_btn_score`（同一几何/阈值，供助战列表
        正向判据复用）；img 给定时不再自己截图。"""
        if not os.path.exists(REFRESH_BTN_TPL):
            return None
        if img is None:
            img = self._snap("_refresh_locate.png")
        if img is None:
            return None
        if self._refresh_btn_score(img) < REFRESH_LOCATE_TH:
            return None
        tpl = pd.load_frame(REFRESH_BTN_TPL)
        x1, y1, x2, y2 = REFRESH_SEARCH_REGION
        h, w = img.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        sub = img[y1:y2, x1:x2]
        res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
        if not np.isfinite(res).all():
            return None                # NaN（平坦模板/空白区）→ 本次不定位
        _, _mx, _, loc = cv2.minMaxLoc(res)
        return (int(x1 + loc[0] + tpl.shape[1] // 2),
                int(y1 + loc[1] + tpl.shape[0] // 2))

    def _tap_support_refresh(self):
        km = self.km.get("loop", {})
        rx, ry = km.get("support_refresh_btn", SUPPORT_REFRESH_BTN)
        pos = self._locate_refresh_btn()
        if pos is not None:
            rx, ry = pos
            self._log("列表更新按钮模板定位命中 (%d,%d)" % (rx, ry))
        else:
            self._log("[警告] 列表更新按钮模板未命中，按 keymap 坐标 (%d,%d) 点击"
                      "（若误点请重新标定 support_refresh_btn）" % (rx, ry))
        self._tap(rx, ry, "列表更新(刷新)")
        # 确认弹窗（2026-09-05）：点刷新后游戏弹"是否确认执行？"→ 点『是』
        #（弹窗出现 ~0.5-1s；先等一拍再检测，未出现=无弹窗，正常继续）
        self._sleep(1.0)
        if self._handle_refresh_confirm():
            self._log("确认弹窗已关闭（列表更新继续）")
        cd = int(km.get("support_refresh_cd_s", 10))
        self._log("刷新冷却等待 %ds" % cd)
        self._sleep(cd)

    # ---------- S2 收口：助战职阶页签（2026-11-07） ----------
    def _class_tabs(self):
        """[(name, x, y), ...] 职阶页签（keymap.support_class_tabs）。"""
        cfg = self.km.get("support_class_tabs") or {}
        tabs = cfg.get("tabs") or {}
        y = int(cfg.get("y", SUP_CLASS_TAB_Y))
        out = []
        for name, x in tabs.items():
            try:
                out.append((str(name), int(x), y))
            except (TypeError, ValueError):
                continue
        return out

    def _support_profile(self):
        """关卡级助战要求（`quests/<关>/support_profile.json`）。

        形状：`{"class": "extra", "note": "..."}`；读不到 → {}（= 不要求，
        保持旧行为）。`class` 是 `support_class_tabs.tabs` 里的键名。
        """
        qd = getattr(self, "quest_dir", None)
        if not qd:
            return {}
        try:
            with open(os.path.join(qd, "support_profile.json"), "r",
                      encoding="utf-8-sig") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _switch_support_class(self, name=None, x=None):
        """点职阶页签；返回 True=已点、False=没这个页签。"""
        want = None
        for n, tx, ty in self._class_tabs():
            if (x is not None and tx == int(x)) or (x is None and n == name):
                want = (n, tx, ty)
                break
        if want is None:
            self._log("助战职阶页签里没有 %r（keymap.support_class_tabs）"
                      % (name if x is None else x))
            return False
        self._tap(want[1], want[2], "助战职阶:%s" % want[0])
        self._sleep(SUP_CLASS_SETTLE_S)
        return True

    def _scan_and_click_row(self, img, ref):
        """扫当前页并点命中的行；返回 True=已点。"""
        hit = self._scan_support_page(img, ref)
        if hit is None:
            return False
        idx, y0, sc_n, sc_p = hit[0], hit[1], hit[2], hit[3]
        sc_cc = hit[4] if len(hit) > 4 else 0.0
        tx, ty = TAP_X, y0 + TAP_DY
        if (ref or {}).get("mode") == "servant":
            # 属性模式第 3 位是从者分、第 5 位是礼装最低分（可能为 None）
            self._log("助战匹配（按从者）：行%d(y=%d) 从者分=%.3f 头像=%.3f"
                      " 礼装=%s → 点击(%d,%d)"
                      % (idx, y0, sc_n, sc_p,
                         "无" if sc_cc is None else "%.3f" % sc_cc, tx, ty))
        else:
            self._log("助战匹配：行%d(y=%d) 名字IoU=%.3f 名字CC=%.3f 头像=%.3f"
                      " → 点击(%d,%d)" % (idx, y0, sc_n, sc_cc, sc_p, tx, ty))
        self._dump_support_match(img, ref, y0, idx)
        self._tap(tx, ty, "助战行%d" % idx)
        self._sleep(4.0)
        return True

    def _support_select(self):
        """助战选择 v4（2026-09-21：判据收紧见 _scan_support_page；参照改为
        "内存优先、磁盘兜底"——见 load_support_ref/_save_support_ref_disk）。

        参照 = GUI「保存第一行」/指定行 存的当前屏幕该行名字横幅。
        遍历规则：当前页行带逐行比对 → 下拉一屏 → 帧不变=到底 → 列表更新(重排)
        → 重新遍历，最多 support_max_refresh(3) 轮；全程未命中 → False 停止。
        铁律：绝不盲点第一行；不达门槛宁可停下等人工。"""
        self._ce_reject_hint = None      # 每次选助战重新累积，避免上局提示串到本局
        km = self.km.get("loop", {})
        ref = get_support_ref()
        _qdir = getattr(self, "quest_dir", None)
        if ref is None and _qdir:
            # B1（2026-09-21）：参照落盘后不必每次重存（旧版内存参照
            # "退出即清、换关即清"，用户每次运行都要手动点一次保存）。
            if load_support_ref(_qdir):
                ref = get_support_ref()
                self._log("已从关卡目录载入助战参照[%s]（%s）"
                          % (ref.get("label") or "?",
                             _display_path(_qdir)))
        if ref is None:
            self._log("未保存助战参照：请先在 GUI 点「保存第一行(参照)」→ 停止")
            return False
        img = self._snap("_support_check.png")
        if img is None:
            self._log("助战界面截图失败，停止脚本")
            return False
        # 防串扰：若当前是"行动力回复"弹窗（AP 不足，2026-09-01 23:21 实机——
        # 该弹窗在连续出击后、助战列表前弹出，且其行带会骗过 _is_support_screen）
        # → 先处理（黄金果实→确定），再重新截取助战列表。
        if self._is_ap_dialog(img):
            if not self._handle_ap_dialog(img):
                return False
            img = self._snap("_support_check.png")
            if img is None:
                self._log("助战界面截图失败，停止脚本")
                return False
        max_refresh = int(km.get("support_max_refresh", SUP_MAX_REFRESH))
        max_scrolls = int(km.get("support_max_scrolls", SUP_MAX_SCROLLS))
        # 等助战列表真正就绪（弹窗关闭动画/列表加载可能延续数秒；期间不盲滑）
        ready = False
        for t in range(10):
            if self._stopped():
                return False
            if self._dismiss_modal_popup(img):
                # 『设定选择顺序』等模态弹窗（2026-09-13 修 #3）：BACK 关闭后继续，
                # 不再被当"非列表画面"直接停止（旧流程此地即 rc=6）。
                img = self._snap("_support_check.png")
                if img is None:
                    return False
                continue
            if self._is_refresh_confirm(img):
                # 列表更新确认弹窗（可能晚于点击出现）→ 点『是』后重新截图
                self._handle_refresh_confirm()
                self._sleep(1.0)
                img = self._snap("_support_check.png")
                if img is None:
                    return False
                continue
            if self._is_ap_dialog(img):
                if not self._handle_ap_dialog(img):
                    return False
                img = self._snap("_support_check.png")
                if img is None:
                    return False
                continue
            bands = self._row_bands(img)
            if any(100 <= (y1 - y0) <= 300 for (y0, y1) in bands):
                ready = True
                break
            self._log("助战列表未就绪（等待第 %d 次，当前行带=%s）"
                      % (t + 1, bands))
            self._sleep(2.0)
            img = self._snap("_support_check.png")
            if img is None:
                return False
        if not ready:
            self._log("20s 内未见助战列表（可能停留在队伍/战斗/弹窗界面，"
                      "或关卡面板根本没展开——`quest_panel_tap` 只能点"
                      "**已展开**的面板，没开时会选中地图上附近别的节点）→ 停止")
            return False
        # S2 收口（2026-11-07）：先切到关卡要求的职阶页签再扫参照。
        # 实测背景：大空洞要奥伯龙（伪阶），而列表默认停在弓阶——不切页签
        # 永远扫不到参照；旧行为的下一步是"刷新三轮后停止"，看起来像"没好友"。
        prof = self._support_profile()
        want = prof.get("class")
        tried_tabs = set()
        if want:
            self._log("助战要求职阶=%s（%s）→ 先切页签"
                      % (want, _display_path(os.path.join(
                          getattr(self, "quest_dir", "") or ".",
                          "support_profile.json"))))
            if self._switch_support_class(str(want)):
                tried_tabs.add(str(want))
                img = self._snap("_support_check.png")
                if img is None:
                    self._log("助战界面截图失败，停止脚本")
                    return False
            else:
                self._log("⚠ 关卡要求职阶 %r 不在 keymap.support_class_tabs 里"
                          " → 按当前页签继续（可能扫不到）" % (want,))
        for cyc in range(max_refresh + 1):
            if self._stopped():
                return False
            scrolled = 0
            while True:
                if self._stopped():
                    return False
                # 非列表画面守卫：画面若丢失行带（进入队伍/战斗/弹窗），
                # 只重试 5 次×2s，仍无 → 立即停止，绝不空滑数分钟
                # （2026-09-02 21:18 现场：误入队伍/战斗界面后空滑 120 次）。
                if not any(100 <= (y1 - y0) <= 300
                           for (y0, y1) in self._row_bands(img)):
                    recovered = False
                    for k in range(5):
                        if self._stopped():
                            return False
                        self._sleep(2.0)
                        img = self._snap("_support_check.png")
                        if img is None:
                            return False
                        if self._is_refresh_confirm(img):
                            # 列表更新确认弹窗 → 点『是』后重试（晚到弹窗兜底）
                            self._handle_refresh_confirm()
                            continue
                        if self._dismiss_modal_popup(img):
                            # 『设定选择顺序』等模态弹窗 → BACK 关闭后重试
                            continue
                        if self._is_ap_dialog(img):
                            if not self._handle_ap_dialog(img):
                                return False
                            continue
                        if any(100 <= (y1 - y0) <= 300
                               for (y0, y1) in self._row_bands(img)):
                            recovered = True
                            break
                    if not recovered:
                        self._log("画面失去助战列表（可能已进入队伍/战斗界面）"
                                  "→ 停止（人工接管）")
                        return False
                if self._scan_and_click_row(img, ref):
                    return True
                if scrolled >= max_scrolls:
                    self._log("遍历达到上限 %d 次下滑（异常保护）→ 进入刷新轮"
                              % max_scrolls)
                    break
                self._drag_support_rail(down=True)
                scrolled += 1
                img2 = self._snap("_support_check.png")
                if img2 is None:
                    self._log("助战界面截图失败，停止脚本")
                    return False
                if pd.frames_differ(img, img2) < SUP_SCROLL_STOP_FRAC:
                    self._log("下滑后画面未变 → 列表到底（本页遍历完成）")
                    img = img2
                    break
                img = img2
            if cyc >= max_refresh:
                break
            # 2026-09-13 修 #4（假"未找到目标"rc=6）：刷新前必须**回滚到列表顶部**。
            # 遍历到底后视图仍停在底部，旧实现只上滑一次 → 刷新轮从底部开始遍历，
            # 上方整屏行被漏扫（未覆盖 → 匹配失败 → 停止）。改为按下滑次数等量上滑
            # （+1 冗余：到底那次"帧未变"的滑动不产生位移）。
            for _ in range(scrolled + 1):
                if self._stopped():
                    return False
                self._drag_support_rail(down=False)
            self._log("刷新前已上滑 %d 次回到列表顶部（本页下滑 %d 次）"
                      % (scrolled + 1, scrolled))
            self._tap_support_refresh()
            img = self._snap("_support_check.png")
            if img is None:
                self._log("助战界面截图失败，停止脚本")
                return False
            self._log("第 %d 轮刷新后重新遍历（排列随机）" % (cyc + 1))
        # 目标页签扫完还没命中 → 依次试其它页签（每个只扫一页，不刷新）。
        # 依据：参照只说明"哪一行"，从者可能被好友放到别的职阶页签里。
        tabs = self._class_tabs()
        if tabs:
            self._log("目标页签未命中 → 开始遍历其余 %d 个职阶页签"
                      % max(0, len(tabs) - len(tried_tabs)))
        for name, tx, ty in tabs:
            if self._stopped():
                return False
            if name in tried_tabs:
                continue
            tried_tabs.add(name)
            if not self._switch_support_class(name):
                continue
            img = self._snap("_support_check.png")
            if img is None:
                continue
            if self._scan_and_click_row(img, ref):
                self._log("在其它职阶页签（%s）找到助战目标" % name)
                return True
            self._log("页签 %s 未命中" % name)
        hint = getattr(self, "_ce_reject_hint", None)
        if hint:
            self._log("★ 本次失败与礼装有关：" + hint)
            self.summary = "助战未找到：" + hint
        # ★ 2026-11-15 修（现场踩到）：失败退出前把页签复位到关卡要求的那个。
        #   上面这个兜底循环会把页签停在**最后一个**（通常是 mixed），于是
        #   "列表更新"之后整个页面停在混合职阶上 —— 用户下次看列表、或下一次
        #   选助战时都从错误的页签起步（当天实测：失败后所有离线扫描都在
        #   mixed 页签上跑，白查半小时，`all` 页签还显示"没有符合设定条件的对象"）。
        #   只在**由我们切换过**页签时才复位；本来就没 want 的不动。
        if want and len(tried_tabs) > 1:
            self._log("遍历了 %d 个职阶页签 → 复位到关卡要求的页签 %s"
                      % (len(tried_tabs), want))
            self._switch_support_class(str(want))
        self._log("助战目标未找到（遍历 %d 个职阶页签 + 刷新 %d 轮，未盲点）"
                  "→ 停止（人工接管）" % (len(tried_tabs), max_refresh))
        return False

    def _friend_req_scores(self, img):
        """『是否发送好友申请』界面的两路证据分：返回 (标题带分, 结束按钮均亮)。
        标题带=主判据；结束按钮亮=正向辅证（灰禁用态的『申请好友』不算）。"""
        tpl_ok = os.path.exists(FRIEND_REQ_TITLE_TPL)
        sc = (self._match(img, FRIEND_REQ_REGION, FRIEND_REQ_TITLE_TPL,
                          FRIEND_REQ_TH) if tpl_ok else 0.0)
        x1, y1, x2, y2 = FRIEND_REQ_END_BOX
        h, w = img.shape[:2]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        if x2 <= x1 or y2 <= y1:
            return sc, 0.0
        gray = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
        return sc, float(gray.mean())

    def _is_friend_request_dialog(self, img):
        """『是否向提供支援的玩家 发送好友申请?』判定（2026-09-18 用户需求）。

        主判据=两行标题文字带模板（实测本帧 1.000 / 171 张负样本 ≤0.298，
        阈值 0.60）；正向辅证=左下『结束』按钮为亮胶囊（≥ FRIEND_REQ_BTN_BRIGHT）
        ——只用亮度几何会被 171 帧中的"左亮右暗"画面击穿（最大负样本差 156 >
        本帧 106），故亮度只作辅证（§45(b)/§46(b) 教训）。"""
        if img is None:
            return False
        sc, btn_bright = self._friend_req_scores(img)
        return sc >= FRIEND_REQ_TH and btn_bright >= FRIEND_REQ_BTN_BRIGHT

    def _handle_friend_request_dialog(self, img=None):
        """非好友助战结算后的『是否发送好友申请?』→ 只点左下『结束』。

        ★安全边界（写死，用户 2026-09-18 需求）：**绝不点右下『申请好友』**
        （键位中心 ≈(1192,768)，与通用序列主推进键 (1389,798) 同键）；
        『结束』是唯一出口，点击后本界面消失即返回。
        返回 True=已处理/无需处理；False=点击后界面仍在（人工接管）。"""
        km = self.km.get("loop", {})
        if img is None:
            img = self._snap("_friend_request.png")
            if img is None:
                return True
        if not self._is_friend_request_dialog(img):
            return True
        sc, btn_bright = self._friend_req_scores(img)
        ex, ey = km.get("friend_request_end_tap", FRIEND_REQ_END_TAP)
        self._log("结算流程：非好友助战『是否发送好友申请?』界面"
                  "（标题带 %.3f / 结束按钮亮 %.0f）→ 点『结束』(%d,%d)"
                  "（绝不点右下『申请好友』）" % (sc, btn_bright, int(ex), int(ey)))
        self._tap(int(ex), int(ey), "好友申请-结束")
        self._sleep(float(km.get("friend_request_settle_s", 1.5)))
        for k in range(2):
            img2 = self._snap("_friend_request.png")
            if img2 is None:
                return True
            if not self._is_friend_request_dialog(img2):
                self._log("好友申请界面已结束（继续结算推进）")
                return True
            self._log("好友申请界面复检仍在（第 %d 次）→ 重点『结束』" % (k + 1))
            self._tap(int(ex), int(ey), "好友申请-结束(重试)")
            self._sleep(1.5)
        self._log("好友申请界面 2 次复检仍在 → 停止（人工接管）")
        return False

    def _is_formation_restrict(self, img):
        """『编制限制』职阶限制弹窗判定（标题带模板，2026-09-08 冠位战斗）。
        实测分离：弹窗帧 1.000 / 26 张负样本（助战/结算/AP/bond_up/出卡/演出）
        ≤0.190（阈值 0.60，余量 0.41）。"""
        return (os.path.exists(FORMATION_RESTRICT_TITLE_TPL)
                and self._match(img, FORMATION_RESTRICT_REGION,
                                FORMATION_RESTRICT_TITLE_TPL,
                                FORMATION_RESTRICT_TH) >= FORMATION_RESTRICT_TH)

    def _close_formation_restrict(self, attempts=2):
        """『编制限制』弹窗 → 点『关闭』→ 复检（2026-09-08 冠位战斗现场）。
        返回 (found, ok)：found=本次检测到并点击了弹窗；ok=False=复检仍在
        （人工接管，绝不继续点 开始任务）。"""
        km = self.km.get("loop", {})
        cx, cy = km.get("formation_restrict_close_tap", FORMATION_RESTRICT_CLOSE_TAP)
        found = False
        for i in range(attempts):
            img = self._snap("_formation_restrict.png")
            if img is None:
                self._log("『编制限制』弹窗复检截图失败 → 停止（人工接管）")
                return found, False
            if not self._is_formation_restrict(img):
                return found, True
            found = True
            self._log("『编制限制』弹窗 → 点『关闭』(%d,%d)" % (int(cx), int(cy)))
            self._tap(int(cx), int(cy), "编制限制-关闭")
            self._sleep(1.5)
        img = self._snap("_formation_restrict.png")
        if img is None:
            self._log("『编制限制』弹窗复检截图失败 → 停止（人工接管）")
            return found, False
        if self._is_formation_restrict(img):
            self._log("『编制限制』弹窗 %d 次点击复检仍在 → 停止（人工接管）"
                      % attempts)
            return found, False
        return found, True

    def _wait_team_or_battle(self, timeout=None):
        """选完助战后判"现在到底在哪一页"。

        返回 `("battle"|"team"|"unknown", 最后一帧)`。

        2026-11-14 真机（run8）：连续出击流程里**没有队伍确认页**——游戏按
        对话框承诺"使用前次关卡的编队，继续开始战斗"，选完助战直接 loading
        进战斗。旧实现在这种现场照样去比对三格立绘，于是每场都判"队伍不一致"。
        这里先花最多 `TEAM_WAIT_S` 秒看清现场：
          - 出现战斗相位 → "battle"（调用方跳过队伍守卫与『开始任务』）；
          - 队伍指纹命中/无指纹 → "team"（走原来的守卫+开始任务）；
          - 超时仍两不像 → "unknown"（fail-closed，由调用方报错）。
        """
        try:
            import team_guard as TG
        except Exception as e:          # noqa: BLE001 - 守卫不可用不阻断
            self._log("队伍指纹守卫不可用（%r）→ 跳过这一层判断" % (e,))
            return "team", None
        qd = getattr(self, "quest_dir", None) or self.km.get("_quest_dir") or ""
        if not qd:
            return "team", None
        tmo = float(TEAM_WAIT_S if timeout is None else timeout)
        deadline = time.time() + tmo
        img = None
        while True:
            img = self._snap("_team_check.png")
            if img is None:
                self._log("取帧失败 → 跳过队伍指纹校验")
                return "battle", None
            ph = pd.classify(img)[0]
            if ph in BATTLE_ENTER_PHASES:
                return "battle", img
            state, det = TG.check(img, qd)
            if state is not False:
                return "team", img
            if time.time() >= deadline:
                return "unknown", img
            self._sleep(TEAM_GUARD_RETRY_S)

    def _team_guard_check(self):
        """队伍指纹校验（2026-11-07）：返回 True=放行/无指纹，False=不一致。

        真实事故：助战列表默认弓阶 → 选了错的从者 → 三段手势"机械成功"但
        第 3 面剩 25,416 血打不完（白花 7 AP）。进关前拿队伍确认页的三格立绘
        和 `quests/<关>/team_slot_*.png` 比对，不一致就拒绝开打。
        """
        try:
            import team_guard as TG
        except Exception as e:          # noqa: BLE001 - 守卫不可用不阻断
            self._log("队伍指纹守卫不可用（%r）→ 跳过" % (e,))
            return True
        qd = getattr(self, "quest_dir", None) or self.km.get("_quest_dir") or ""
        if not qd:
            return True
        # 2026-11-14 真机：首场那条路上「助战行点击 → 队伍确认页」确实有
        # 转场延迟，到点立刻取帧会拿到过渡/加载帧，三格分数变成负值。
        # 有界重试：页面稳定下来仍不一致才拒绝开战（真换错队伍会一直不一致）。
        # ★注意：连续出击流程**没有队伍确认页**，那一路由 `_team_start`
        #   调 `_wait_team_or_battle` 先判出来并直接跳过，不会走到这里。
        state, det = None, {}
        for attempt in range(1, TEAM_GUARD_TRIES + 1):
            img = self._snap("_team_check.png")
            if img is None:
                self._log("队伍确认页截图失败 → 跳过队伍指纹校验")
                return True
            state, det = TG.check(img, qd)
            if state is not False or attempt == TEAM_GUARD_TRIES:
                break
            self._log("队伍指纹第 %d 次不一致（%s）→ 等页面稳定后重试"
                      % (attempt, TG.describe(state, det)))
            self._sleep(TEAM_GUARD_RETRY_S)
        msg = TG.describe(state, det)
        self._log("队伍指纹：" + msg)
        if state is False:
            self.summary = ("队伍与已保存指纹不一致 → 拒绝开战（%s）。"
                            "要么换回原队伍，要么用 "
                            "`runner/team_guard.py --capture` 重存指纹" % msg)
            return False
        return True

    def _team_start(self):
        """开始任务。2026-09-08：编队确认界面先处理『编制限制』职阶限制弹窗
        （弹窗不关则 开始任务 点击被吃掉 → 下场 plan_runner 空等 command rc=2）。
        返回 True=已点开始任务；False=弹窗无法消除（self.summary 已设）。"""
        km = self.km.get("loop", {})
        # 2026-11-14：先看清现场——连续出击流程不经过队伍确认页，选完助战
        # 直接开战。这时候去比三格立绘必然"不一致"，会把每次二连打都拒掉。
        where, _img = self._wait_team_or_battle()
        if where == "battle":
            self._log("已直接进入战斗（连续出击流程，游戏跳过队伍确认页）"
                      "→ 跳过队伍指纹与『开始任务』；队形沿用上一场"
                      "（上一场已过守卫）")
            return True
        if where == "unknown":
            self.summary = ("选完助战后 %.0fs 内既没看到队伍确认页也没进入战斗"
                            " → 停止（人工接管）" % TEAM_WAIT_S)
            self._log(self.summary)
            return False
        if not self._close_formation_restrict()[1]:
            self.summary = ("『编制限制』弹窗复检仍在（未点掉）→ 停止"
                            "（人工接管）")
            self._log(self.summary)
            return False
        # 2026-11-07：队伍指纹校验——队伍不对就别花 7 AP（本轮真机事故）
        if not self._team_guard_check():
            return False
        x, y = km.get("team_start", [1450, 810])
        self._tap(x, y, "开始任务")
        self._sleep(1.5)
        # 弹窗可能晚于第一次检查出现（选中助战后才弹出）或第一次点击被弹窗吃掉：
        # 关闭后重试一次开始任务；无弹窗时这次复检只多拍一帧，无副作用。
        found, ok = self._close_formation_restrict()
        if not ok:
            self.summary = ("『编制限制』弹窗复检仍在（未点掉）→ 停止"
                            "（人工接管）")
            self._log(self.summary)
            return False
        if found:
            self._log("『编制限制』弹窗晚出/开始任务点击被弹窗吃掉 → 重试开始任务")
            self._tap(x, y, "开始任务")
        self._sleep(4.5)
        # 修 #7（2026-09-13）：AP 保底检查结果必须消费——失败则明确停止，
        # 不再静默吞掉后由 _await_battle_enter 报"未进入战斗"（误导排查）。
        if not self._ap_check():
            self.summary = ("开始任务后 AP 行动力回复弹窗未消除 → 停止"
                            "（人工接管，未点圣晶石）")
            self._log(self.summary)
            return False
        return True

    def _ap_check(self):
        """开始任务后的体力保底检查（旧位置：助战选择后）。

        修 #7（2026-09-13）：**返回值必须被消费**——旧实现丢弃
        `_handle_ap_dialog` 结果（处理失败被静默吞），后续
        `_await_battle_enter` 30s 超时后报"开始任务后未进入战斗"，误导排查。
        返回 True=无弹窗或已处理；False=弹窗未消除（人工接管，未点圣晶石）。"""
        img = self._snap("_ap_check.png")
        if img is None:
            return True
        return self._handle_ap_dialog(img)

    def _is_ap_dialog(self, img):
        """行动力回复弹窗（AP 不足）严格判定：模板=标题带"行动力回复/消耗道具回复
        行动力"（2026-09-02 实机帧标定）。实测分离：弹窗帧 1.0 / 助战列表 0.21、
        战斗 0.15、结算 0.17、连续出击 0.17（阈值 0.60）。
        ⚠️ 旧模板 ap_dialog.png 对助战列表有假阳性 0.500-0.518（2026-09-02 21:39
        实测 rc=7 根因），仅留作历史存档，不再用于判定。"""
        return (os.path.exists(AP_RECOVER_TPL)
                and self._match(img, AP_RECOVER_REGION, AP_RECOVER_TPL,
                                AP_RECOVER_TH) >= AP_RECOVER_TH)

    # ---------- AP 恢复道具（需求 B，2026-09-13） ----------
    def _apple_key(self):
        """当前 AP 恢复道具档位（gold/silver/copper/bronze/off）。
        解析顺序：BattleLoop.apple（GUI 传入/plan.loop.apple）→ keymap.loop.ap_apple
        → 默认 gold（= 2026-08-29 以来的既有实跑行为，旧计划零影响）。"""
        km = self.km.get("loop", {}) or {}
        v = getattr(self, "apple", None) or km.get("ap_apple") or "gold"
        return v if v in AP_APPLES else "gold"

    def _ap_items_cfg(self):
        """果实行坐标表 {key: (x, y) or None}。

        优先级：keymap.loop.ap_items.<key> → 旧键 keymap.loop.golden_apple（仅 gold，
        兼容 2026-08-29 起用户已标定的坐标）→ 内置默认 AP_ITEMS。"""
        items = dict(AP_ITEMS)
        km = self.km.get("loop", {}) or {}
        _legacy_gold = km.get("golden_apple")
        if (isinstance(_legacy_gold, (list, tuple)) and len(_legacy_gold) == 2
                and "gold" not in (km.get("ap_items") or {})):
            try:
                items["gold"] = (int(_legacy_gold[0]), int(_legacy_gold[1]))
            except (TypeError, ValueError):
                pass
        for k, v in (km.get("ap_items") or {}).items():
            if k in AP_APPLES and isinstance(v, (list, tuple)) and len(v) == 2:
                try:
                    items[k] = (int(v[0]), int(v[1]))
                except (TypeError, ValueError):
                    continue
        return items

    def _ap_name_tpl(self, key):
        """档位名称带模板（anchors/ap_name_<key>.png；keymap.loop.ap_name_tpl 可覆盖）；
        缺失 → None（视为未标定，调用方停止而不盲点）。"""
        km = self.km.get("loop", {}) or {}
        fn = (km.get("ap_name_tpl") or {}).get(key) or AP_NAME_TPL.get(key)
        if not fn:
            return None
        p = fn if os.path.isabs(fn) else os.path.join(ANCHORS, fn)
        if not os.path.exists(p):
            return None
        try:
            return pd.load_frame(p)
        except Exception:
            return None

    def _ap_name_score(self, img, cy, tpl, cx=None):
        """配置行坐标 ±AP_NAME_ROW_TOL 内匹配名称带模板（校验"这一行确实是该果实"）。
        返回最高分（NaN/越界 → 0.0）。"""
        x1, x2 = AP_NAME_SEARCH_X
        ty1 = max(0, int(cy) - AP_NAME_ROW_TOL)
        ty2 = min(img.shape[0], int(cy) + AP_NAME_ROW_TOL + tpl.shape[0])
        sub = img[ty1:ty2, max(0, x1):min(img.shape[1], x2)]
        if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
            return 0.0
        res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
        if not np.isfinite(res).all():
            return 0.0
        return float(res.max())

    def _ap_locate(self, img, key):
        """定位目标果实行 → (tap_x, tap_y, score) 或 None。
        ① 配置坐标行带内名称模板命中 → 用配置坐标（保持既有已实跑坐标不变）；
        ② 否则在弹窗列表区整体搜索（覆盖"列表被滚动过"）→ 用模板命中中心。
        任何一路都必须"名称模板命中"才返回，**绝不盲点坐标**。"""
        tpl = self._ap_name_tpl(key)
        if tpl is None:
            return None
        th = float((self.km.get("loop", {}) or {}).get("ap_name_th", AP_NAME_TH))
        cfg = self._ap_items_cfg().get(key)
        if cfg:
            cx, cy = int(cfg[0]), int(cfg[1])
            sc = self._ap_name_score(img, cy, tpl, cx)
            if sc >= th:
                return (cx, cy, sc)
        x1, y1, x2, y2 = AP_LIST_REGION
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(img.shape[1], x2), min(img.shape[0], y2)
        sub = img[y1:y2, x1:x2]
        if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
            return None
        res = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
        if not np.isfinite(res).all():
            return None
        _, mx, _, loc = cv2.minMaxLoc(res)
        if mx < th:
            return None
        return (int(x1 + loc[0] + tpl.shape[1] // 2),
                int(y1 + loc[1] + tpl.shape[0] // 2), float(mx))

    def _ap_scroll(self):
        """滚动 AP 弹窗列表（keymap.loop.ap_list_scroll；铜/青铜果实常在下方需滚动）。"""
        km = self.km.get("loop", {})
        pts = km.get("ap_list_scroll", AP_LIST_SCROLL)
        if not self.live:
            self._log("[DRY] AP 列表滚动 %s" % (pts,))
            return
        self.adb.swipe(pts[0], pts[1], pts[2], pts[3], 300)
        self._sleep(1.2)

    def _handle_ap_dialog(self, img, apple=None):
        """img 若为行动力回复弹窗（AP 不足）→ 使用所选果实 →（按需）确认决定。

        需求 B（2026-09-13）：档位由 GUI 选择（gold/silver/copper/bronze/off），
        默认 gold=既有行为。安全铁律：**绝不点圣晶石**——故引入"名称带模板校验"：
        只有目标行名称模板命中（实测正确行 1.000 / 其它行 ≤0.546，阈值 0.75）才点击；
        列表滚动后配置坐标失效 → 模板整体搜索定位；未标定/未命中 → 停止交人工
        （不盲点、不猜）。off=不使用任何果实（等人工）。

        2026-09-02 实机修正保留：黄金果实点击后**直接生效、无确认步**，确认步条件
        触发（行点击 2s 后弹窗仍在才点决定），防"盲点决定=点掉助战列表第 2 行"。
        返回 True=已处理；False=无法/未能处理（人工接管）。"""
        if img is None or not self._is_ap_dialog(img):
            return True
        km = self.km.get("loop", {})
        cx, cy = km.get("apple_confirm", [0, 0])
        key = apple or self._apple_key()
        label = AP_APPLE_LABELS.get(key, key)
        if key == "off":
            self._log("检测到行动力回复弹窗（AP 不足）；档位=不使用（人工）"
                      "→ 停止脚本，等待人工处理（未点圣晶石）")
            return False
        items = self._ap_items_cfg()
        if self._ap_name_tpl(key) is None:
            self._log("检测到行动力回复弹窗（AP 不足）；档位=%s 缺少名称模板 "
                      "anchors/%s → 停止（未标定档位不盲点，防误点圣晶石）"
                      % (label, AP_NAME_TPL.get(key)))
            return False
        if items.get(key) is None:
            # 坐标可选（2026-09-13 真机标定）：青铜/赤铜在列表下方、坐标随滚动位置变化
            # → 只要名称带模板在，就靠"滚动 + 模板定位"点击（仍受名称带守门约束）。
            self._log("档位 %s 无固定行坐标 → 靠名称带模板定位（必要时滚动列表）"
                      % label)
        # 行校验 + 定位（列表可能被滚动过 → 允许滚动后模板定位）
        loc = self._ap_locate(img, key)
        if loc is None:
            scroll_max = int(km.get("ap_scroll_max", AP_SCROLL_MAX))
            for i in range(scroll_max):
                self._log("AP 目标行（%s）名称模板未命中 → 滚动列表定位"
                          "（第 %d/%d 次）" % (label, i + 1, scroll_max))
                self._ap_scroll()
                img = self._snap("_ap_check.png")
                if img is None:
                    self._log("AP 弹窗截图失败 → 停止（人工接管）")
                    return False
                if not self._is_ap_dialog(img):
                    self._log("行动力回复弹窗已关闭（无需使用道具）")
                    return True
                loc = self._ap_locate(img, key)
                if loc is not None:
                    break
        if loc is None:
            self._log("行动力回复弹窗：%s 行名称模板 %d 次定位均未命中 → 停止"
                      "（人工接管，未点圣晶石；请真机停在 AP 弹窗上运行"
                      " gui/calib_settlement.py --ap-row <档位> <x> <y> 标定"
                      " ap_items / ap_name_<key>.png）"
                      % (label, int(km.get("ap_scroll_max", AP_SCROLL_MAX))))
            return False
        tx, ty, sc = loc
        # 兜底安全断言：行不得高于黄金果实行（圣晶石行在其上方）
        gold = items.get("gold")
        if gold and ty < int(gold[1]) - AP_STONE_MARGIN:
            self._log("行动力回复弹窗：%s 行 y=%d 高于黄金果实行 y=%d（疑似圣晶石行）"
                      "→ 拒绝点击，停止（人工接管）" % (label, ty, int(gold[1])))
            return False
        self._log("检测到行动力回复弹窗（AP 不足）→ 使用 %s（行校验 %.2f）"
                  "→ 点击 (%d,%d)" % (label, sc, tx, ty))
        self._tap(tx, ty, "AP-%s" % label)
        self._sleep(2.0)
        img2 = self._snap("_ap_check.png")
        if img2 is None:
            self._log("%s 点击后截图失败 → 停止（人工接管）" % label)
            return False
        if self._is_ap_dialog(img2):
            if (cx, cy) != (0, 0):
                self._log("行点击后弹窗仍在（确认弹窗）→ 点确认/决定 (%d,%d)"
                          % (cx, cy))
                self._tap(cx, cy, "确认使用")
                self._sleep(3.0)
        else:
            self._log("%s 已直接生效（无确认步，不盲点决定）" % label)
        # 复检（容忍关闭动画/列表加载）：最多 3 次，间隔 2s
        for k in range(3):
            img3 = self._snap("_ap_check.png")
            if img3 is None:
                self._log("行动力回复弹窗复检截图失败 → 停止（人工接管）")
                return False
            if not self._is_ap_dialog(img3):
                self._log("行动力回复弹窗已关闭（AP 已补充）")
                return True
            self._log("弹窗仍在复检（第 %d 次，等 2s）" % (k + 1))
            self._sleep(2.0)
        self._log("行动力回复弹窗 3 次复检仍在 → 停止（人工接管，未点圣晶石）")
        return False

    def _handle_ap_now(self):
        """当前帧若为行动力回复弹窗→处理→复检关闭；无弹窗直接通过。
        2026-09-01 23:21 实机：该弹窗在"连续出击"后、助战列表前出现，
        且其 2 条行带会骗过 _is_support_screen → 必须在助战匹配前处理。"""
        img = self._snap("_ap_check.png")
        if img is None:
            return True
        if self._is_ap_dialog(img):
            return self._handle_ap_dialog(img)
        return True

    # ---------- 主循环 ----------
    def _preflight_battle_start(self):
        """第 1 场战斗开始前检查（2026-09-04 上午反馈：月光关演练在助战界面中止）。

        现场（loop_20260903_203823/battle_01/_poll.png）：游戏停在"助战选择"界面，
        演练(dry)不注入点击 → 永远到不了 command → 空等 30s 后报晦涩错误
        「段启动失败：需要 command，得到 None」。

        现在的行为：
        - live 未保存助战参照 → 开始前直接报错停止（C13，2026-09-05 用户要求：
          不再让"第一场打完的助战匹配"失败才暴露缺参照）；
        - command/card_select（已进战斗）→ 直接开始；
        - 助战选择界面：
          · 演练(dry) → 快速停止 + 明确操作指引（dry 不注入点击，必须手动进战斗）；
          · 实跑(live) → 若已保存「保存第一行(参照)」则自动 选助战→开始任务→等战斗；
            未保存参照 → 停止 + 指引；
        - 战利品结算页（2026-09-09）：自动推进结算至 助战列表/连续出击 后走助战/战斗路径；
- 其他画面 → 快速停止 + 指引（旧行为=空等 30s）。
        返回 True=可开始；False=已停止（self.summary 已设置）。"""
        # C13（2026-09-05 用户要求）：未保存助战参照（「保存第一行」）而直接点击
        # 执行 → 开始前直接报错停止。旧逻辑只在"当前画面=助战列表"时才检查参照；
        # 从战斗界面直接开跑会浪费整场战斗（打到第一场结束的助战匹配才失败）。
        # 参照为内存态（GUI 重启即清），必须先保存才能执行循环（live）；
        # 演练(dry)不注入点击、不走助战匹配，不拦截（干跑无需参照）。
        #
        # 2026-11-14 修正：这里原来只看内存，于是"参照已落盘"的用户重启 GUI 后
        # 一按实跑就被拦（提示"参照为内存态，GUI 重启后需重新保存"）——而磁盘
        # 兜底载入只写在 `_support_select` 里，根本没机会执行。B1（2026-09-21）
        # 的目的正是"存过一次就不用再存"，被这个前置检查整段抵消。
        # 现在与 `_support_select` 同一口径：内存没有就按关卡目录载入一次。
        if self.live and get_support_ref() is None:
            _qdir = getattr(self, "quest_dir", None)
            loaded = False
            if _qdir and load_support_ref(_qdir):
                ref0 = get_support_ref()
                loaded = ref0 is not None
                if loaded:
                    self._log("开始前检查：助战参照已从关卡目录载入[%s]（%s）"
                              % (ref0.get("label") or "?",
                                 _display_path(_qdir)))
            if not loaded:
                self.summary = (
                    "开始前检查：未保存助战参照（「保存第一行」）→ 不执行。"
                    "请先在助战选择界面把目标好友滚到第一行，点击『保存第一行"
                    "(参照)』（存过就会落到关卡目录，之后不必重存）。")
                self._log(self.summary)
                return False
        # S2-B6：画面库自检（与 plan_runner 同一套闸门）。缺必需模板时识别会
        # 静默退回"没这个画面"→ 误点，所以这里也拒绝开跑（人工接管）。
        try:
            import cv as _cv
            pf = _cv.preflight()
            if pf.get("problems") or pf.get("missing_required"):
                self.summary = ("开始前检查：画面库自检失败 → 不执行。%s"
                                % _cv.format_preflight(pf))
                self._log(self.summary)
                return False
        except Exception as e:      # noqa: BLE001 - 自检自身坏了不阻断
            self._log("开始前检查：画面库自检异常（忽略）：%r" % (e,))
        img = self._snap("_preflight.png")
        if img is None:
            self._log("开始前检查：截图失败，继续（由后续等待容错）")
            return True
        ph, _ = pd.classify(img)
        if ph in ("command", "card_select"):
            self._log("开始前检查：战斗界面(%s) 就绪" % ph)
            return True
        # 2026-09-08 冠位战斗：编队确认界面可能弹出『编制限制』弹窗（只允许
        # 单一职阶编队）——关闭后自动 开始任务，否则开始前检查误报
        # "非战斗/助战界面" 停止。
        if self._is_formation_restrict(img):
            if not self.live:
                self.summary = ("开始前检查：队伍确认界面弹出『编制限制』弹窗；"
                                "演练(dry)不注入点击，请先手动点『关闭』并进入"
                                "战斗（command/选卡界面）后再演练")
                self._log(self.summary)
                return False
            self._log("开始前检查：队伍确认界面弹出『编制限制』弹窗 → 关闭后"
                      "自动 开始任务")
            if not self._team_start():
                return False
            return self._await_battle_enter()
        # 2026-09-09：战利品结算页卡死重启场景（00:06 现场 rc=6 后游戏停在
        # "获得的战利品"页）——自动推进结算（点『下一步』…）直到助战列表/
        # 连续出击/战斗界面，再走下方常规路径。
        if self._is_loot_page(img):
            if not self.live:
                self.summary = ("开始前检查：战利品结算页；演练(dry)不注入点击，"
                                "请先手动点『下一步』推进到助战/战斗界面后再演练")
                self._log(self.summary)
                return False
            self._log("开始前检查：战利品结算页（获得的战利品）→ 自动推进结算")
            ok, msg = self._settlement_and_repeat()
            if not ok:
                self.summary = "开始前检查：结算推进失败 → %s" % msg
                return False
            img = self._snap("_preflight.png")
            if img is None:
                return False
            ph, _ = pd.classify(img)
            if ph in ("command", "card_select"):
                self._log("开始前检查：已进入战斗(%s)" % ph)
                return True
        # 2026-09-18 用户需求：非好友助战结算后的『是否发送好友申请?』界面——
        # GUI 重启/首场前若正停在该界面，自动点『结束』（绝不点『申请好友』）
        # 后重新取帧走下方常规路径（否则会落到"当前画面=其他 → 停止"）。
        if self._is_friend_request_dialog(img):
            if not self.live:
                self.summary = ("开始前检查：非好友助战『是否发送好友申请?』界面；"
                                "演练(dry)不注入点击，请先手动点『结束』并进入战斗"
                                "（command/选卡界面）后再演练")
                self._log(self.summary)
                return False
            self._log("开始前检查：非好友助战『是否发送好友申请?』界面 → 点『结束』")
            if not self._handle_friend_request_dialog(img):
                self.summary = ("开始前检查：好友申请界面处理失败 → 停止"
                                "（未点『申请好友』，人工接管）")
                return False
            img = self._snap("_preflight.png")
            if img is None:
                return False
            ph, _ = pd.classify(img)
            if ph in ("command", "card_select"):
                self._log("开始前检查：已进入战斗(%s)" % ph)
                return True
        # 2026-11-14 用户需求（21:41）：「从地图一键开跑」。旧流程没有地图分支，
        # 停在关卡面板上点「播放」被判「当前画面=other」直接拒绝，用户必须自己
        # 先点一下面板进助战页。现在只要识别出「自由关卡」徽章就代点一次，
        # 然后重走本检查（这次会落到助战分支）。**只点一次**：点完还是地图就停，
        # 绝不循环点击（面板没展开/位置变了时必须人工接管）。
        if self._is_quest_panel(img):
            if not self.live:
                self.summary = ("开始前检查：当前在地图（关卡面板）；演练(dry)不注入"
                                "点击，请先手动点关卡面板进助战页再演练")
                self._log(self.summary)
                return False
            if getattr(self, "_panel_tap_done", False):
                self.summary = ("开始前检查：已点过关卡面板但没进助战页 → 停止"
                                "（面板位置变了？检查 keymap.loop.quest_panel_tap）")
                self._log(self.summary)
                return False
            tap = (self.km.get("loop") or {}).get("quest_panel_tap")
            if not tap:
                self.summary = ("开始前检查：关卡面板坐标未标定"
                                "（keymap.loop.quest_panel_tap 缺）→ 不点")
                self._log(self.summary)
                return False
            self._panel_tap_done = True
            self._log("开始前检查：在地图（关卡面板）→ 点关卡面板进助战选择")
            self._tap(int(tap[0]), int(tap[1]), "关卡面板")
            self._sleep(3.0)
            return self._preflight_battle_start()
        if self._is_support_screen(img):
            if not self.live:
                self.summary = ("开始前检查：当前为助战选择界面；演练(dry)不注入点击，"
                                "请先手动选好友→开始任务→进入战斗（command/选卡界面）"
                                "后再演练")
                self._log(self.summary)
                return False
            if get_support_ref() is None:
                self.summary = ("开始前检查：当前为助战选择界面但未保存助战参照；"
                                "请先在 GUI 点「保存第一行(参照)」（把目标好友滚到"
                                "第一行），或手动进入战斗后再开始")
                self._log(self.summary)
                return False
            self._log("开始前检查：助战选择界面 → 自动 选助战→开始任务")
            if not self._support_select():
                self.summary = "开始前检查：自动选助战失败（参见日志）→ 停止"
                return False
            if not self._team_start():
                return False
            return self._await_battle_enter()
        self.summary = ("开始前检查：当前画面=%s（非战斗/助战界面）。"
                        "请先进入战斗（command/选卡界面）再开始；实跑在助战选择"
                        "界面可自动选助战+开始任务（需先保存第一行参照）" % ph)
        self._log(self.summary)
        return False

    def _await_battle_enter(self, polls=15):
        """开始任务后等待进入战斗（command/card_select）。返回 True=已进入；
        False=超时/用户停止（self.summary 已设；2026-09-08 自
        _preflight_battle_start 抽出复用）。"""
        for _ in range(polls):
            if self._stopped():
                self.summary = "用户停止（自动开战前）"
                return False
            img2 = self._snap("_preflight.png")
            if img2 is None:
                break
            ph2, _ = pd.classify(img2)
            if ph2 in ("command", "card_select"):
                self._log("开始前检查：已进入战斗(%s)" % ph2)
                return True
            self._log("开始前检查：等待进入战斗（当前 %s）" % ph2)
            self._sleep(2.0)
        self.summary = "开始前检查：开始任务后 30s 未进入战斗 → 停止（人工接管）"
        self._log(self.summary)
        return False

    def run(self):
        """B9：异常安全包装——任何未预期异常（含 _text_iou 类形状崩溃，
        已在源头修复；此处二次兜底）→ 记录并返回 rc=99，不再裸抛。"""
        try:
            return self._run_loop()
        except Exception as e:
            # 2026-11-14：只打 %r 时 FileNotFoundError(2, "No such file or
            # directory") 完全看不出是哪个路径 —— 带栈才能定位。
            self._log("BattleLoop 运行异常: %r → 停止（现场已按步截图留档）"
                      % e)
            self._log(traceback.format_exc())
            return 99, "BattleLoop 异常: %r" % e

    def _run_loop(self):
        self._log("=== BattleLoop 开始：循环 %d 次，间隔 %ds，live=%s"
                  "（v%s · 适配分辨率 %s）==="
                  % (self.loops, self.interval_s, self.live, VERSION, RESOLUTION))
        if not self._preflight_battle_start():
            return 2, self.summary
        for i in range(1, self.loops + 1):
            if self._stopped():
                self.summary = "用户停止（第 %d 次战斗前）" % i
                return 5, self.summary
            rc = self._battle_once(i)
            if rc == 3:
                self.summary = "失败界面（铁律：停止全部操作，等待人工撤退）"
                return 3, self.summary
            if rc != 0:
                self.summary = "战斗未正常完成 rc=%d，停止循环（不再进入结算/助战流程）" % rc
                return rc, self.summary
            if i == self.loops:
                break
            if not self.live:
                # 演练(dry)：不注入点击 → 结算/连续出击/助战/开始任务导航全部
                # 无法推进（画面停在 command），跳过，只排练"每场战斗"（2026-09-04）。
                self._log("[DRY] 跳过 结算→连续出击→助战→开始任务 导航"
                          "（dry 不注入点击，画面无法推进）")
                continue
            ok, msg = self._settlement_and_repeat()
            if not ok:
                self.summary = msg
                if "战斗界面" in msg:
                    return 2, self.summary
                return 6, self.summary
            # AP 不足：行动力回复弹窗可能在"连续出击"后立刻弹出（2026-09-01
            # 23:21 实机）——必须先处理再进助战匹配，否则弹窗行带被误当助战列表。
            if not self._handle_ap_now():
                self.summary = ("行动力回复弹窗处理失败（未点圣晶石）→ 停止"
                                "（人工接管）")
                return 7, self.summary
            if not self._support_select():
                self.summary = ("助战目标未找到（内存参照遍历+刷新3轮后停止，"
                                "未盲点第一行）")
                return 6, self.summary
            if not self._team_start():
                return 6, self.summary
            # A8（2026-09-07 第20轮）：间隔缓冲移到导航**之后**（战斗 N→N+1
            # 实际间隔=该 sleep，而非旧实现的"战斗结束→结算前"——旧位置使
            # 12s 缓冲与结算/助战导航串行叠加，注释"防连续出击过快"所指的
            # 正是 连续出击→下一场 这段，语义才对。
            self._log("循环间隔 %ds（战斗 %d→%d 前缓冲，防连续出击过快）"
                      % (self.interval_s, i, i + 1))
            self._sleep(self.interval_s)
        self.summary = "循环完成：%d 次战斗" % self.loops
        self._log("=== BattleLoop 结束：%s ===" % self.summary)
        return 0, self.summary


def capture_support_templates(img, row, bands=None, tap_row1=(700, 325),
                              gap=ROW_GAP):
    """从助战选择帧按"行带自适应"裁剪 御主名 + 礼装区模板并保存配置。
    礼装版式自动判定（A 头像右侧 x360-680 / B 头像下方 x240-420）。
    记录与回放共用同一相对几何 ⇒ 匹配一致。返回 cfg dict。"""
    import cv2
    os.makedirs(SUPPORT_TPL_DIR, exist_ok=True)
    if bands is None:
        bl = BattleLoop.__new__(BattleLoop)
        bl.support_cfg = {}
        bl.km = {}
        bands = BattleLoop._row_bands(bl, img)
    if not bands or row >= len(bands):
        raise IOError("行带检测失败或行号越界: bands=%s row=%s" % (bands, row))
    y0 = bands[row][0]
    name = (630, y0 - 25, 1060, y0 + 20)
    # 版式自动判定：比较区域 A/B 的"色度像素密度"（礼装图比空白区高）
    def _colorful(x1, x2, dy1, dy2):
        sub = img[max(0, y0 + dy1):y0 + dy2, x1:x2]
        if sub.size == 0:
            return 0.0
        b, g, r = sub[..., 0].astype(int), sub[..., 1].astype(int), sub[..., 2].astype(int)
        v = np.maximum(np.maximum(r, g), b)
        mn = np.minimum(np.minimum(r, g), b)
        sat = ((v - mn) >= 50)
        return float(sat.mean())
    dens = {m: _colorful(*CE_REGIONS[m]) for m in ("A", "B")}
    mode = max(dens, key=dens.get)
    cr = CE_REGIONS[mode]
    ce = (cr[0], y0 + cr[2], cr[1], y0 + cr[3])
    portrait = (60, y0 - 25, 240, y0 + 220)
    nameimg = os.path.join(SUPPORT_TPL_DIR, "name%s.png" % (row + 1))
    ceimg = os.path.join(SUPPORT_TPL_DIR, "ce%s.png" % (row + 1))
    port = os.path.join(SUPPORT_TPL_DIR, "portrait%s.png" % (row + 1))
    cv2.imencode(".png", img[portrait[1]:portrait[3], portrait[0]:portrait[2]]
                 )[1].tofile(port)
    cv2.imencode(".png", img[ce[1]:ce[3], ce[0]:ce[2]])[1].tofile(ceimg)
    cv2.imencode(".png", img[name[1]:name[3], name[0]:name[2]])[1].tofile(nameimg)
    tap = (700, y0 + 80)
    cfg = {"portrait": os.path.relpath(port, sys_path),
           "ce": os.path.relpath(ceimg, sys_path),
           "name": os.path.relpath(nameimg, sys_path),
           "row": row + 1,
           "name_x": [630, 1060], "name_dy": [-25, 20],
           "ce_mode": mode, "ce_region": list(cr),
           "tap_x": 700, "tap_dy": 80,
           "tap_row1": list(tap), "row_gap": gap}
    # C10（2026-09-07）：写相对路径（load_support_cfg 解析回绝对）——旧版
    # 写死 <workspace>\... 绝对路径，工程移动/克隆即失效。
    with open(SUPPORT_CFG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def support_template_crops(img, row, bands=None):
    """返回 (头像crop, 礼装crop) 供 GUI 预览；越界自动裁剪。"""
    if bands is None:
        bl = BattleLoop.__new__(BattleLoop)
        bl.support_cfg = {}
        bl.km = {}
        bands = BattleLoop._row_bands(bl, img)
    if not bands or row >= len(bands):
        return None, None
    y0 = bands[row][0]
    h, w = img.shape[:2]
    pr = (max(0, 60), max(0, y0 - 25), min(w, 240), min(h, y0 + 220))
    cr = CE_REGIONS["A"]
    ce = (max(0, cr[0]), max(0, y0 + cr[2]), min(w, cr[1]), min(h, y0 + cr[3]))
    return img[pr[1]:pr[3], pr[0]:pr[2]], img[ce[1]:ce[3], ce[0]:ce[2]]


class LoopThread(QThread):
    """GUI 线程封装：异步运行 BattleLoop。"""
    log_line = Signal(str)
    done = Signal(int, str)
    turn_changed = Signal(int)

    def __init__(self, clickset, loops, interval_s, live, outdir,
                 support_cfg=None, parent=None, quest_dir=None, apple=None):
        super().__init__(parent)
        self.cs = clickset
        self.loops = loops
        self.interval_s = interval_s
        self.live = live
        self.outdir = outdir
        self.support_cfg = support_cfg
        self.quest_dir = quest_dir
        self.apple = apple          # 需求 B：AP 恢复道具档位（gold/silver/copper/bronze/off）
        self._stop = _StopEvent()

    def stop(self):
        self._stop.set()

    def run(self):
        try:
            loop = BattleLoop(self.cs, loops=self.loops,
                              interval_s=self.interval_s, live=self.live,
                              outdir=self.outdir,
                              log_cb=lambda m: self.log_line.emit(m),
                              state_cb=lambda d: None,
                              stop_event=self._stop,
                              support_cfg=self.support_cfg,
                              turn_cb=lambda t: self.turn_changed.emit(t),
                              quest_dir=self.quest_dir,
                              apple=self.apple)
            rc, summary = loop.run()
            self.done.emit(rc, summary)
        except Exception as e:
            self.log_line.emit("BattleLoop 异常: %r" % e)
            self.done.emit(99, "BattleLoop 异常")


class _StopEvent:
    def __init__(self):
        import threading
        self._e = threading.Event()

    def set(self):
        self._e.set()

    def is_set(self):
        return self._e.is_set()