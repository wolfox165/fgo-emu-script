# -*- coding: utf-8 -*-
"""app2：FGO 刷本计划器（P5 重写版）。

取代 app.py 的"战斗板录点 + 点击集编辑器"：
- 左=计划序列（record 段 × 出卡行），右=运行/标定/助战控制，底=日志+状态。
- 数据模型 = gui/strategy.py 的 plan.json（sequence）。
- 运行 = battle_loop.LoopThread（内部走 runner/plan_runner.PlanRunner）。
- 纹章标定 = gui/calibrate_emblems（扫描+应用），助战模板复用 battle_loop。

2026-11-14：新增 **DSL 模式**（HANDOFF_20261114 §3.4 六步）。关卡目录里有
`battle.dsl.json` 时，左侧树渲染的是 DSL 的**回合**（不是 plan.json 的 sequence），
编辑走「加回合 / 技能… / 出卡槽… / 兜底链…」，保存写 `battle.dsl.json`，
运行前即时编译成 IR（键是 `atoms`）交给 `LoopThread`。
所有"点击 → dict 改动"的逻辑在 `gui/dsl_edit.py`（不依赖 Qt，可无头单测），
这里只负责把信号接过去、把结果画出来。没有 DSL 的老关卡行为完全不变。

运行：py -3.10 -X utf8 gui/app2.py（run_gui.bat 已指向本文件）
"""
import copy
import json
import os
import sys
import time as _t

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QHBoxLayout,
                               QVBoxLayout, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QLabel, QPushButton, QSpinBox,
                               QCheckBox, QPlainTextEdit, QFileDialog,
                               QDialog, QFormLayout, QComboBox, QLineEdit,
                               QTableWidget, QTableWidgetItem, QMessageBox,
                               QDialogButtonBox, QListWidget, QInputDialog,
                               QListWidgetItem, QGroupBox, QDoubleSpinBox,
                               QAbstractItemView)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))
from strategy import (load_plan, save_plan, validate_plan,  # noqa: E402
                      validate_plan_levels, load_record_segment)
import battle_loop as BL  # noqa: E402
from bridge import StatePoller  # noqa: E402
import quest_emblem as QE  # noqa: E402
import calibrate_emblems as CAL  # noqa: E402
import import_record as IR  # noqa: E402
import quest_config as QC  # noqa: E402
import dsl_model as DM  # noqa: E402
import dsl_edit as E  # noqa: E402
import dsl_templates as T  # noqa: E402
from version import (VERSION, VERSION_NAME, VERSION_DATE,  # noqa: E402
                      RESOLUTION, RESOLUTION_NOTE)

QUESTS = os.path.join(ROOT, "quests")
# 新出卡行的安全缺省（2026-09-13 修 #16）：role=np + missing=any ——
# 缺 np 时 any 兜底仍凑满 3 张（FGO 铁律），不再用 skip（缺卡必然停在选卡，
# 且会被"校验计划"告警/提示，等于让用户点一下确定就得到一个坏计划）。
DEFAULT_PICK = {"role": "np", "missing": "any"}

# 出卡行编辑：角色 → 该角色**不使用**的列（2026-09-13 用户需求 7：无效列灰锁，
# 防"改了也不生效"的无效修改）。矩阵依据 strategy.resolve：
#   np       → 用「宝具位」；纹章/颜色不参与（resolve 只读 pick["np"]）
#   emblem   → 用「纹章 token」+「颜色」（二者都是查找条件，必填）
#   badge    → 同 emblem（有纹章卡按 token+color 找）
#   no_badge → 只用「颜色」（找该色无纹章卡）
#   color    → 只用「颜色」（找该色任意卡）
#   any      → 都不用（任意未占用卡）
# 「缺失时(missing)」对所有角色都有效，故永不锁定。
# 2026-11-14：矩阵本体搬进 `dsl_edit.ROLE_COLUMNS`（DSL 出卡槽编辑器也要用同一份，
# 两处各写一套必然漂）。这里只是别名，语义完全不变。
PICK_ROLE_COLUMNS = E.ROLE_COLUMNS
PICK_COLUMN_LABELS = {"token": "纹章 token", "color": "颜色", "np": "宝具位"}

# DSL 出卡槽编辑（2026-12-16 用户需求）：主选（角色）未命中后，按第2栏→第3栏
# →第4栏依次兜底。每栏一个下拉 —— 出卡界面一共四种可点目标：宝具、红卡、蓝卡、
# 绿卡；另有「任意卡」与旧计划里的终态标记「停手 / 跳过」，仅作兼容保留。
FALLBACK_CHOICES = (
    ("", "（不设）"),
    ("any_np", "宝具"),
    ("any_red", "红卡"),
    ("any_blue", "蓝卡"),
    ("any_green", "绿卡"),
    ("any", "任意卡"),
    ("stop", "停手"),
    ("skip", "跳过"),
)
FALLBACK_LABELS = dict(FALLBACK_CHOICES)
PICK_FALLBACK_COLUMNS = 3               # 第2栏 / 第3栏 / 第4栏（保底）


def card_color_coverage(role, color, tokens):
    """主选(role/color)+兜底档位能保证命中的色卡集合 {red,blue,green}。

    宝具就绪与否不由手牌保证，因此 np 只算"额外机会"、不算色卡覆盖；
    只要红/蓝/绿三色都有某档能接住，这一行就永远不会空手（5 张手牌、前两行
    最多拿走 2 张，至少还剩 3 张）。`any` 能接任意颜色手牌。
    """
    covered = set()
    if role == "any":
        covered.update(("red", "blue", "green"))
    elif role == "color":
        covered.add(color or "red")
    for tok in tokens:
        if tok == "any":
            covered.update(("red", "blue", "green"))
        elif tok in ("any_red", "any_blue", "any_green"):
            covered.add(tok.split("_")[1])
    return covered
# 2026-09-13（用户需求 6）：`emblem` 与 `badge` 等价（badge 是超集：给 token 时两者
# 判定条件相同；badge 还支持"不给 token=任意有纹章卡"）。故 GUI 只保留 badge，
# 把 emblem 当**旧别名**在加载时归一化为 badge；数据模型仍接受 emblem（旧计划/归档帧
# fixtures 不迁移），`validate_plan_levels` 会给一条"建议改 badge"的提示。
PICK_ROLES = ["np", "badge", "no_badge", "color", "any"]
# 过渡期兜底（2026-09-13 需求 6：`emblem` 角色已删除）：万一还有旧 plan 带 emblem，
# 打开编辑时按 badge 显示（避免落到"非法角色/空白下拉"）；本仓数据已全量迁移，
# 确认无外部旧 plan 后可连这个别名一起删。
LEGACY_ROLE_ALIASES = {"emblem": "badge"}


def normalize_role(role):
    """旧角色别名归一化（emblem → badge）；其它角色原样返回（由校验判合法性）。"""
    return LEGACY_ROLE_ALIASES.get(role, role)


def _fmt_io_ctx(e):
    """把 IO 异常的落盘上下文摊平成一句可查的说明（A5，2026-09-21）。

    背景：exe 版曾把段库/配置写进 PyInstaller 的 _MEIPASS 临时目录而报
    FileNotFoundError(2)，但界面只提示"请确认 .record 文件完整"——归因方向完全
    错了。import_record.import_many 现在会把 record_path / tmp_path / store_path
    挂到异常上，这里统一格式化；没有上下文的异常退化为空串，旧行为不变。
    """
    bits = []
    for attr, label in (("record_path", "record"), ("tmp_path", "临时文件"),
                        ("store_path", "目标段库")):
        v = getattr(e, attr, None)
        if v:
            bits.append("%s=%s" % (label, v))
    errno = getattr(e, "errno", None)
    winerr = getattr(e, "winerror", None)
    if errno is not None or winerr is not None:
        bits.append("errno=%s winerror=%s" % (errno, winerr))
    tail = "（%s）" % "，".join(bits) if bits else ""
    if bits:
        tail += "；若是落盘失败请检查该关卡目录是否可写（exe 版不要放在只读位置）"
    return tail


def pick_columns(role):
    """角色 → {列名: 是否可用}（旧别名先归一化；未知角色按"都不用"处理，避免误导）。"""
    return PICK_ROLE_COLUMNS.get(
        normalize_role(role), {"token": False, "color": False, "np": False})


class PicksDialog(QDialog):
    """出卡行编辑：3 张卡的角色序列（token 化：badge:A/B，无需名字）。"""

    def __init__(self, registry, picks=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("出卡策略编辑")
        self.reg = registry
        self.setMinimumWidth(720)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("每行 = 一次出卡。角色：宝具 / 有纹章卡(选token) / 无纹章卡 / 色卡 / 任意"))
        self.table = QTableWidget(3, 5, self)
        self.table.setHorizontalHeaderLabels(
            ["角色", "纹章 token", "颜色", "缺失时", "宝具位"])
        picks = picks or []
        for i in range(3):
            # 2026-09-13 修 #16（KB 教训#9）：空行缺省由 `np + missing=skip`
            # 改为 `np + missing=any`——旧缺省直接点确定即产出会被校验报错、
            # 且缺卡时必然停在选卡的"危险计划"（skip 还使保底点击失效提示为真）。
            p = picks[i] if i < len(picks) else dict(DEFAULT_PICK)
            for j in range(5):
                item = QTableWidgetItem()
                self.table.setItem(i, j, item)
            self._fill(i, p)
        v.addWidget(self.table)
        # 需求 7：把"哪行锁了哪些列"写在下方，避免用户以为控件坏了
        self.lock_hint = QLabel("")
        self.lock_hint.setWordWrap(True)
        v.addWidget(self.lock_hint)
        for i in range(3):
            self._sync_row(i)          # 首帧即按角色灰锁（并刷新提示行）
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _fill(self, row, p):
        role_cb = QComboBox()
        self.table.setCellWidget(row, 0, role_cb)
        role_cb.addItems(list(PICK_ROLES))
        # 旧计划里的 emblem → 显示为 badge（等价角色，避免落到"非法/空白"）
        role_cb.setCurrentText(normalize_role(p.get("role", "np")))
        self.cbs = getattr(self, "cbs", [])
        if not hasattr(self, "cbs") or len(self.cbs) <= row:
            self.cbs.append({})
        self.cbs[row]["role"] = role_cb

        token_cb = QComboBox()
        self.table.setCellWidget(row, 1, token_cb)
        token_cb.addItem("", None)
        for e in (self.reg or {}).get("emblems", []):
            label = e.get("name") or e.get("token")
            token_cb.addItem("%s(%s,%s)" % (e.get("token"), e.get("color"),
                                            label), e.get("token"))
        if normalize_role(p.get("role")) == "badge":
            tk = p.get("token") or p.get("id")
            if tk:
                idx = token_cb.findData(tk)
                if idx >= 0:
                    token_cb.setCurrentIndex(idx)
                else:
                    # 2026-09-13 修 #16（KB 教训#9）：本关注册表里找不到该 token
                    # 时，旧实现静默回落空选项 → 保存时 token 变空 → resolve 静默
                    # 退化成"任意有纹章卡"（点错卡）。此处显式加占位项并选中，
                    # 保存仍保留原 token，并由「校验计划」报"纹章不存在"。
                    token_cb.addItem("(本关无此纹章: %s)" % tk, tk)
                    token_cb.setCurrentIndex(token_cb.findData(tk))
        self.cbs[row]["token"] = token_cb

        color_cb = QComboBox()
        self.table.setCellWidget(row, 2, color_cb)
        color_cb.addItems(["red", "green", "blue"])
        color_cb.setCurrentText(p.get("color", "red"))
        self.cbs[row]["color"] = color_cb

        miss_cb = QComboBox()
        self.table.setCellWidget(row, 3, miss_cb)
        miss_cb.addItems(["stop", "skip", "any", "any_red", "any_blue",
                          "any_green", "any_np"])
        # 2026-09-13 修 #16：缺省由 skip 改 any（同上：skip 缺卡必然停在选卡）
        miss_cb.setCurrentText(p.get("missing", "any"))
        self.cbs[row]["missing"] = miss_cb

        # 宝具位（2026-09-05 B3）：role=np 可指定 np1/np2/np3（从者），
        # "自动"=第一个就绪宝具位（旧行为）。resolve 读 pick["np"]。
        np_cb = QComboBox()
        self.table.setCellWidget(row, 4, np_cb)
        np_cb.addItem("自动", None)
        for nid in ("np1", "np2", "np3"):
            np_cb.addItem(nid, nid)
        np_sel = p.get("np")
        if np_sel:
            idx = np_cb.findData(np_sel)
            if idx >= 0:
                np_cb.setCurrentIndex(idx)
        self.cbs[row]["np"] = np_cb
        # 需求 7：角色变化 → 立即灰锁该角色不使用的列（值保留，切回可用）
        role_cb.currentTextChanged.connect(
            lambda _t, r=row: self._sync_row(r))
        self._sync_row(row)

    def _sync_row(self, row):
        """按当前角色灰锁无效列（2026-09-13 用户需求 7）。

        灰色+禁用（Qt 的 disabled 外观即灰）表示"该列对本角色无效"，
        从根上避免"改了纹章/颜色但角色是 np/any，白改"。禁用时值仍保留，
        切回需要的角色即恢复可用；`picks()` 只输出该角色用到的键。
        矩阵与依据见 PICK_ROLE_COLUMNS 注释（strategy.resolve 的查找条件）。"""
        c = self.cbs[row]
        role = c["role"].currentText()
        enabled = pick_columns(role)
        locked = [PICK_COLUMN_LABELS[k] for k, ok in enabled.items() if not ok]
        for key, ok in enabled.items():
            w = c[key]
            w.setEnabled(ok)
            if ok:
                w.setToolTip("")
            else:
                w.setToolTip(
                    "当前角色「%s」不使用「%s」→ 已灰锁（值保留，"
                    "切回需要的角色即可继续用）" % (role,
                                            PICK_COLUMN_LABELS[key]))
        self.cbs[row]["_locked_note"] = "、".join(locked)
        if hasattr(self, "lock_hint"):
            notes = [self.cbs[r].get("_locked_note", "")
                     for r in range(self.table.rowCount())]
            self.lock_hint.setText(
                "灰色=该角色不使用的列（已锁定）："
                + "；".join("第%d行 %s" % (i + 1, n) if n else
                            "第%d行 无" % (i + 1) for i, n in enumerate(notes)))

    def picks(self):
        out = []
        for row in range(3):
            c = self.cbs[row]
            role = c["role"].currentText()
            p = {"role": role, "missing": c["missing"].currentText()}
            if role == "badge":
                p["token"] = c["token"].currentData() or ""
                p["color"] = c["color"].currentText()
            elif role in ("no_badge", "color"):
                p["color"] = c["color"].currentText()
            elif role == "np":
                np_sel = c["np"].currentData()
                if np_sel:
                    p["np"] = np_sel
            out.append(p)
        return out


class DslCardsDialog(QDialog):
    """DSL 版出卡槽编辑（HANDOFF §3.4 ③）。

    与 legacy `PicksDialog` 的区别：
    - 主选（角色 + 纹章/颜色/宝具位）未命中时，按 **第2栏 → 第3栏 → 第4栏**
      三栏依次兜底；每栏下拉可选 宝具 / 红卡 / 蓝卡 / 绿卡（外加任意卡、
      停手、跳过以兼容旧计划）。写回仍是同一条 `on_shortfall` 有序链；
      下方实时预览「第 N 档 → 第 N+1 档 → …」，非法档位就地提示；
    - 行数 = 该回合 `cards.slots` 的条数（1–3，DSL 硬约束），不再是固定 3 行；
    - 多一个「先点攻击」勾选（`cards.attack`，legacy 里恒为 True）。

    写回走 `dsl_edit.apply_chain_text()`，因此**保留原写法**（`missing` 字符串 vs
    `on_shortfall` 数组）——坑表 #11：不保留的话"打开→不改→保存"会产生假 diff。
    """

    def __init__(self, registry, slots=None, attack=True, parent=None):
        super().__init__(parent)
        self.setWindowTitle("出卡槽编辑（DSL）")
        self.setMinimumWidth(980)
        self.reg = registry
        slots = list(slots or []) or [dict(DM.DEFAULT_SLOT)]
        self._rows = []                     # 每行的控件 dict（只含界面态）
        v = QVBoxLayout(self)
        v.addWidget(QLabel(
            "每行 = 一次出卡。主选（角色）未命中时，按「第2栏 → 第3栏 → 第4栏」"
            "依次尝试；每栏可选 宝具 / 红卡 / 蓝卡 / 绿卡（或任意卡）。\n"
            "三栏都不设 = 不写兜底（缺卡按执行器默认停手）。"
            "主选 + 三栏把四类卡都列全时，任何手牌/宝具就绪情况都能凑满 3 张。"))
        self.table = QTableWidget(len(slots), 4 + PICK_FALLBACK_COLUMNS, self)
        self.table.setHorizontalHeaderLabels(
            ["角色（主选）", "纹章 token", "颜色", "宝具位",
             "第2栏", "第3栏", "第4栏（保底）"])
        self.table.horizontalHeader().setStretchLastSection(True)
        for i, s in enumerate(slots):
            self._fill(i, s)
        v.addWidget(self.table)
        self.preview = QLabel("")
        self.preview.setWordWrap(True)
        v.addWidget(self.preview)
        self.lock_hint = QLabel("")
        self.lock_hint.setWordWrap(True)
        v.addWidget(self.lock_hint)
        self.attack_cb = QCheckBox("出卡前先点「攻击」")
        self.attack_cb.setChecked(bool(attack))
        self.attack_cb.setToolTip(
            "对应 DSL 的 cards.attack。FGO 铁律：出卡前必须先进攻击选卡界面。")
        v.addWidget(self.attack_cb)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        for i in range(len(slots)):
            self._sync_row(i)
        self._refresh_preview()

    def _fill(self, row, slot):
        c = {"slot": slot}
        chain = DM.slot_chain(slot)
        role_cb = QComboBox()
        self.table.setCellWidget(row, 0, role_cb)
        role_cb.addItems(list(E.ROLES))
        role_cb.setCurrentText(normalize_role(slot.get("role", "any")))
        c["role"] = role_cb

        token_cb = QComboBox()
        self.table.setCellWidget(row, 1, token_cb)
        token_cb.addItem("", None)
        for e in (self.reg or {}).get("emblems", []):
            label = e.get("name") or e.get("token")
            token_cb.addItem("%s(%s,%s)" % (e.get("token"), e.get("color"),
                                            label), e.get("token"))
        tk = slot.get("token") or slot.get("id")
        if tk:
            idx = token_cb.findData(tk)
            if idx < 0:
                token_cb.addItem("(本关无此纹章: %s)" % tk, tk)
                idx = token_cb.findData(tk)
            token_cb.setCurrentIndex(idx)
        c["token"] = token_cb

        color_cb = QComboBox()
        self.table.setCellWidget(row, 2, color_cb)
        color_cb.addItems(["red", "green", "blue"])
        color_cb.setCurrentText(slot.get("color") or "red")
        c["color"] = color_cb

        # 宝具位（2026-12-04 修，用户 m02359）：role=np 时指定从者位 np1/np2/np3。
        # 旧实现这一列压根没有，用户想让三个从者按 3-2-1 顺序放宝具时无路可走
        # ——执行器 `strategy.resolve` 早就支持 `pick["np"]`（仓库里 7 个关的
        # DSL 也都在用），纯粹是 DSL 编辑界面漏了。默认「自动」= 第一个就绪位，
        # 与旧行为逐字节一致（不写 np 键），保证「打开→不改→确定」无假 diff。
        np_cb = QComboBox()
        # 列序：角色0 / 纹章1 / 颜色2 / 宝具位3 / 第2栏4 / 第3栏5 / 第4栏6。
        # 2026-12-16 修：这里曾写成列4，正好压住第2栏的兜底下拉（宝具位空、
        # 被顶掉的 np 控件残影还会叠到首行角色格上）。
        self.table.setCellWidget(row, 3, np_cb)
        np_cb.addItem("自动", None)
        for nid in ("np1", "np2", "np3"):
            np_cb.addItem(nid, nid)
        np_sel = slot.get("np")
        if np_sel:
            idx = np_cb.findData(np_sel)
            if idx >= 0:
                np_cb.setCurrentIndex(idx)
        c["np"] = np_cb

        # 第2栏 / 第3栏 / 第4栏：主选失败后的有序兜底（链前 3 档）。
        # 旧计划里超过 3 档或不在选项表里的原始档位：前者保存在 c["extras"]
        # 原样接在链尾，后者作为"(原值: …)"占位项保留 —— 保证「打开→不改→
        # 保存」不产生假 diff，非法档位也仍会被校验报出来。
        c["fallbacks"] = []
        c["extras"] = list(chain[PICK_FALLBACK_COLUMNS:])
        for k in range(PICK_FALLBACK_COLUMNS):
            tok = chain[k] if k < len(chain) else ""
            cb = QComboBox()
            self.table.setCellWidget(row, 4 + k, cb)
            for val, label in FALLBACK_CHOICES:
                cb.addItem(label, val)
            idx = cb.findData(tok)
            if idx < 0:
                cb.addItem("(原值: %s)" % tok, tok)
                idx = cb.findData(tok)
            cb.setCurrentIndex(idx)
            cb.setToolTip(
                "主选未命中时按 第2栏→第3栏→第4栏 依次尝试："
                "宝具=任一未选过的就绪宝具位；红/蓝/绿卡=对应颜色的未占用卡；"
                "任意卡=任意未占用卡")
            cb.currentIndexChanged.connect(self._refresh_preview)
            c["fallbacks"].append(cb)
        self._rows.append(c)
        role_cb.currentTextChanged.connect(lambda _t, r=row: self._sync_row(r))

    def _sync_row(self, row):
        """按角色灰锁不参与查找的列（与 legacy `PicksDialog._sync_row` 同矩阵）。"""
        c = self._rows[row]
        role = c["role"].currentText()
        enabled = E.role_columns(role)
        for key, ok in enabled.items():
            if key not in c:
                continue
            w = c[key]
            w.setEnabled(ok)
            w.setToolTip("" if ok else
                         "当前角色「%s」不使用该列 → 已灰锁（值保留）" % role)
        parts = []
        for i, row in enumerate(self._rows, 1):
            locked = [PICK_COLUMN_LABELS[k] for k, ok
                      in E.role_columns(row["role"].currentText()).items()
                      if not ok]
            parts.append("第%d行 %s" % (i, "、".join(locked) or "无"))
        self.lock_hint.setText("灰色=该角色不使用的列（已锁定）："
                               + "；".join(parts))

    def _refresh_preview(self):
        """实时把每行三栏翻译成「第 N 档 → …」，非法/超长旧链标出来。"""
        bits = []
        for i, c in enumerate(self._rows, 1):
            txt = E.chain_preview(", ".join(self._row_chain(c)))
            cover = self._row_color_coverage(c)
            missing = [v for k, v in (("red", "红卡"), ("blue", "蓝卡"),
                                      ("green", "绿卡")) if k not in cover]
            if not missing:
                cov = "  ✓ 三色卡全覆盖（任何手牌都能出满这一张）"
            else:
                cov = ("  ⚠ 未覆盖：%s（这些卡面只剩它们时这一行会凑不满）"
                       % "/".join(missing))
            extra = ""
            if c.get("extras"):
                extra = ("  ⚠ 原有兜底链超过 %d 档，其余档原样保留在末尾：%s"
                         % (PICK_FALLBACK_COLUMNS,
                            ", ".join(c["extras"])))
            bits.append("第%d行：%s%s%s" % (i, txt, cov, extra))
        self.preview.setText("\n".join(bits))

    def _row_color_coverage(self, c):
        """该行（主选 + 三栏）能保证命中的色卡集合 {red,blue,green}。"""
        return card_color_coverage(c["role"].currentText(),
                                   c["color"].currentText(),
                                   self._row_chain(c))

    def _row_chain(self, c):
        """一行当前的所有兜底档位（三栏中已设的 + 旧计划保留的多余档）。"""
        toks = [cb.currentData() for cb in c["fallbacks"]]
        toks = [t for t in toks if t]
        return toks + [t for t in c.get("extras") or [] if t]

    def chains(self):
        """每行的链文本（原样，由调用方 `apply_chain_text` 写回）。"""
        return [", ".join(self._row_chain(c)) for c in self._rows]

    def slots(self):
        """写回后的槽数组（**原地改传入的槽 dict**，保留原写法）。"""
        out = []
        for c in self._rows:
            s = dict(c["slot"])
            s["role"] = c["role"].currentText()
            role = s["role"]
            s.pop("token", None)
            s.pop("id", None)
            s.pop("color", None)
            # `np`（宝具位 np1/np2/np3，2026-12-04 起可编辑）：role=np 时写选中值，
            # 「自动」= None 就不写这个键；换角色一律清掉（别的角色不读它，
            # 留着会让 diff 看起来没改）。
            s.pop("np", None)
            if role == "np":
                np_sel = c["np"].currentData()
                if np_sel:
                    s["np"] = np_sel
            if role == "badge":
                tk = c["token"].currentData()
                if tk:
                    s["token"] = tk
                s["color"] = c["color"].currentText()
            elif role in ("no_badge", "color"):
                s["color"] = c["color"].currentText()
            E.apply_chain_text(s, ", ".join(self._row_chain(c)))
            out.append(s)
        return out

    def attack(self):
        return bool(self.attack_cb.isChecked())


class FallbackDialog(QDialog):
    """只改选中槽的兜底链：与 DslCardsDialog 第2/3/4栏同一套下拉，不能手填。

    选项只有 宝具/红卡/蓝卡/绿卡/任意卡（兼容旧计划保留 停手/跳过/不设）。
    旧计划里超长链或非法档位与出卡槽编辑一样原样保留在链尾，取消不写任何东西。
    """

    def __init__(self, slot, index=1, parent=None):
        super().__init__(parent)
        self.setWindowTitle("兜底链（槽 #%d）" % index)
        self.setMinimumWidth(820)
        self._slot = slot
        chain = DM.slot_chain(slot)
        self._extras = list(chain[PICK_FALLBACK_COLUMNS:])
        v = QVBoxLayout(self)
        v.addWidget(QLabel(
            "主选（角色）未命中时按 第2栏 → 第3栏 → 第4栏 依次尝试；"
            "三栏都不设 = 不写兜底（缺卡按执行器默认停手）。"))
        row = QHBoxLayout()
        self._cbs = []
        for k, title in enumerate(("第2栏", "第3栏", "第4栏（保底）")):
            box = QVBoxLayout()
            box.addWidget(QLabel(title))
            cb = QComboBox()
            for val, label in FALLBACK_CHOICES:
                cb.addItem(label, val)
            tok = chain[k] if k < len(chain) else ""
            idx = cb.findData(tok)
            if idx < 0:
                cb.addItem("(原值: %s)" % tok, tok)
                idx = cb.findData(tok)
            cb.setCurrentIndex(idx)
            cb.setToolTip(
                "主选未命中时按 第2栏→第3栏→第4栏 依次尝试："
                "宝具=任一未选过的就绪宝具位；红/蓝/绿卡=对应颜色的未占用卡；"
                "任意卡=任意未占用卡")
            cb.currentIndexChanged.connect(self._refresh)
            box.addWidget(cb)
            row.addLayout(box, 1)
            self._cbs.append(cb)
        v.addLayout(row)
        self.preview = QLabel()
        self.preview.setWordWrap(True)
        v.addWidget(self.preview)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._refresh()

    def chain_tokens(self):
        """三栏当前已设的档位（按顺序）+ 旧计划超长链保留的末尾档位。"""
        toks = [cb.currentData() for cb in self._cbs]
        toks = [t for t in toks if t]
        return toks + [t for t in self._extras if t]

    def chain_text(self):
        return ", ".join(self.chain_tokens())

    def _refresh(self):
        toks = self.chain_tokens()
        txt = E.chain_preview(", ".join(toks))
        cover = card_color_coverage(self._slot.get("role") or "any",
                                    self._slot.get("color") or "red", toks)
        missing = [v for k, v in (("red", "红卡"), ("blue", "蓝卡"),
                                  ("green", "绿卡")) if k not in cover]
        if not missing:
            cov = "  ✓ 三色卡全覆盖（任何手牌都能出满这一张）"
        else:
            cov = ("  ⚠ 未覆盖：%s（这些卡面只剩它们时这一行会凑不满）"
                   % "/".join(missing))
        extra = ""
        if self._extras:
            extra = ("  ⚠ 原有兜底链超过 %d 档，其余档原样保留在末尾：%s"
                     % (PICK_FALLBACK_COLUMNS, ", ".join(self._extras)))
        self.preview.setText("预览：" + txt + cov + extra)


class SkillsDialog(QDialog):
    """§3.4 ④：编辑一个回合的 `skills`（模板名数组，顺序 = include 展开顺序）。

    左边是候选模板（`dsl_model.template_names`：全局 `skills/` + 本关 `skills/`），
    右边是本回合已选。**顺序有意义**（编译器按数组顺序展开成 include 原子），
    所以带「上移/下移」；旁边显示原子数（`template_atoms`）帮用户确认选对了模板。
    """

    def __init__(self, d, index, quest_dir=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("技能编辑（DSL · T%s）" % (E.turn_at(d, index) or {}
                                                      ).get("turn", index + 1))
        self.setMinimumSize(720, 420)
        self.quest_dir = quest_dir
        self._d = d
        self._index = index
        t = E.turn_at(d, index) or {}
        v = QVBoxLayout(self)
        v.addWidget(QLabel(
            "技能 = 模板名数组，**按从上到下的顺序展开**成 include 原子。"
            "括号里是该模板的原子数（缺失=模板文件找不到）。"))
        row = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("可用模板"))
        self.avail = QListWidget()
        self.avail.itemDoubleClicked.connect(lambda _i: self._add())
        left.addWidget(self.avail)
        row.addLayout(left, 1)
        mid = QVBoxLayout()
        mid.addStretch(1)
        self.add_btn = QPushButton("加入 →")
        self.add_btn.clicked.connect(self._add)
        mid.addWidget(self.add_btn)
        self.del_btn = QPushButton("← 移除")
        self.del_btn.clicked.connect(self._del)
        mid.addWidget(self.del_btn)
        mid.addStretch(1)
        row.addLayout(mid)
        right = QVBoxLayout()
        right.addWidget(QLabel("本回合技能（顺序即执行顺序）"))
        self.chosen = QListWidget()
        right.addWidget(self.chosen)
        ord_row = QHBoxLayout()
        self.up_btn = QPushButton("上移")
        self.down_btn = QPushButton("下移")
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))
        ord_row.addWidget(self.up_btn)
        ord_row.addWidget(self.down_btn)
        right.addLayout(ord_row)
        row.addLayout(right, 1)
        v.addLayout(row)
        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        names = DM.template_names(quest_dir)
        for n in names:
            self.avail.addItem(E.skill_text(n, quest_dir))
            self.avail.item(self.avail.count() - 1).setData(Qt.UserRole, n)
        for n in (t.get("skills") or []):
            self.chosen.addItem(E.skill_text(n, quest_dir))
            self.chosen.item(self.chosen.count() - 1).setData(Qt.UserRole, n)
        # 本回合已选但不在候选里的模板（比如模板被删了）：也要显示出来
        self._missing = [n for n in (t.get("skills") or [])
                        if n not in names]
        self._refresh()

    def _refresh(self):
        lines = []
        for n in getattr(self, "_missing", []):
            lines.append("⚠ 模板缺失：%s（此关/全局 skills/ 都找不到，编译会报 dsl_unknown_skill）" % n)
        lines.append("已选 %d 个技能；展开后共 %d 个原子" % (self.chosen.count(), self._atoms()))
        self.hint.setText(chr(10).join(lines))

    def _atoms(self):
        total = 0
        for i in range(self.chosen.count()):
            name = self.chosen.item(i).data(Qt.UserRole)
            a = DM.template_atoms(name, quest_dir=self.quest_dir)
            total += len(a or [])
        return total

    def _add(self):
        it = self.avail.currentItem()
        if it is None:
            return
        name = it.data(Qt.UserRole)
        for i in range(self.chosen.count()):
            if self.chosen.item(i).data(Qt.UserRole) == name:
                return                       # 去重（同一模板不重复展开）
        self.chosen.addItem(E.skill_text(name, self.quest_dir))
        self.chosen.item(self.chosen.count() - 1).setData(Qt.UserRole, name)
        self._refresh()

    def _del(self):
        i = self.chosen.currentRow()
        if i >= 0:
            self.chosen.takeItem(i)
            self._refresh()

    def _move(self, delta):
        i = self.chosen.currentRow()
        j = i + delta
        if i < 0 or j < 0 or j >= self.chosen.count():
            return
        it = self.chosen.takeItem(i)
        self.chosen.insertItem(j, it)
        self.chosen.setCurrentRow(j)

    def names(self):
        return [self.chosen.item(i).data(Qt.UserRole)
                for i in range(self.chosen.count())]


class TurnActionsDialog(QDialog):
    """§5 入口 0 ③：一个回合的五个语义动作（写回 `turns[i]` 的同名字段）。

    这里**只改有/没有**和参数，不改顺序——编译展开顺序是语义约定
    （cancel → wait → swap → skills → select_enemy → reread → cards），
    让用户拖顺序等于让 UI 撒谎。

    三个"不写键"的约定由 `dsl_edit.apply_turn_actions` 负责（不写 `false`、
    单相位保留字符串写法、None 就删键），本对话框只负责收集值。
    """

    def __init__(self, turn, parent=None):
        super().__init__(parent)
        t = turn or {}
        self.setWindowTitle("回合动作（DSL · T%s）" % t.get("turn", "?"))
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(
            "五个语义动作各自独立；留空/不勾 = 这个回合没有这个动作。"))
        form = QFormLayout()
        self.cancel_cb = QCheckBox("取消弹窗（cancel）")
        self.cancel_cb.setToolTip("战斗里遇到确认/取消弹窗时点取消")
        form.addRow(self.cancel_cb)
        self.reread_cb = QCheckBox("重读手牌（reread）")
        self.reread_cb.setToolTip("重新识别当前手牌（手牌被技能/宝具改动后用）")
        form.addRow(self.reread_cb)
        # 等待画面：相位多选（必须至少一个，否则空数组会被 dsl 校验拒）
        self.phase_list = QListWidget()
        self.phase_list.setMaximumHeight(130)
        for ph in E.PHASES:
            it = QListWidgetItem(ph)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.phase_list.addItem(it)
        form.addRow("等待画面（wait）", self.phase_list)
        # 换人
        self.swap_cb = QCheckBox("启用换人（swap）")
        self.swap_cb.toggled.connect(self._sync_enabled)
        self.swap_from = QSpinBox()
        self.swap_from.setRange(*E.SWAP_RANGE)
        self.swap_from.setPrefix("换下 ")
        self.swap_to = QSpinBox()
        self.swap_to.setRange(*E.SWAP_RANGE)
        self.swap_to.setPrefix("换上 ")
        self.swap_to.setValue(2)
        srow = QHBoxLayout()
        srow.addWidget(self.swap_cb)
        srow.addWidget(self.swap_from)
        srow.addWidget(self.swap_to)
        srow.addStretch(1)
        form.addRow(srow)
        # 选敌
        self.enemy_cb = QCheckBox("启用选敌（select_enemy）")
        self.enemy_cb.toggled.connect(self._sync_enabled)
        self.enemy_sp = QSpinBox()
        self.enemy_sp.setRange(1, 3)
        self.enemy_sp.setPrefix("第 ")
        self.enemy_sp.setSuffix(" 位")
        erow = QHBoxLayout()
        erow.addWidget(self.enemy_cb)
        erow.addWidget(self.enemy_sp)
        erow.addStretch(1)
        form.addRow(erow)
        v.addLayout(form)
        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.set_values(E.turn_actions(t))
        self._sync_enabled()

    # ---- 值 ----
    def set_values(self, vals):
        vals = vals or {}
        self.cancel_cb.setChecked(bool(vals.get("cancel")))
        self.reread_cb.setChecked(bool(vals.get("reread")))
        want = list(vals.get("wait") or [])
        for i in range(self.phase_list.count()):
            it = self.phase_list.item(i)
            it.setCheckState(Qt.Checked if it.text() in want else Qt.Unchecked)
        sw = vals.get("swap")
        self.swap_cb.setChecked(sw is not None)
        if sw:
            self.swap_from.setValue(int(sw.get("from") or 1))
            self.swap_to.setValue(int(sw.get("to") or 2))
        se = vals.get("select_enemy")
        self.enemy_cb.setChecked(se is not None)
        if se is not None:
            self.enemy_sp.setValue(int(se))

    def check_phases(self, names):
        """只勾这几个相位（测试/复用入口；不勾 = 清空）。"""
        want = list(names or [])
        for i in range(self.phase_list.count()):
            it = self.phase_list.item(i)
            it.setCheckState(Qt.Checked if it.text() in want else Qt.Unchecked)

    def phases(self):
        out = []
        for i in range(self.phase_list.count()):
            it = self.phase_list.item(i)
            if it.checkState() == Qt.Checked:
                out.append(it.text())
        return out

    def values(self):
        return {"cancel": self.cancel_cb.isChecked(),
                "reread": self.reread_cb.isChecked(),
                "wait": self.phases(),
                "swap": ({"from": self.swap_from.value(),
                          "to": self.swap_to.value()}
                         if self.swap_cb.isChecked() else None),
                "select_enemy": (self.enemy_sp.value()
                                 if self.enemy_cb.isChecked() else None)}

    # ---- 联动 ----
    def _sync_enabled(self, *_a):
        self.swap_from.setEnabled(self.swap_cb.isChecked())
        self.swap_to.setEnabled(self.swap_cb.isChecked())
        self.enemy_sp.setEnabled(self.enemy_cb.isChecked())

    def accept(self):
        """提交前先按 `dsl.validate` 的判据自检，坏值不当场放过去。"""
        errs = []
        ph = self.phases()
        if self.swap_cb.isChecked() and self.swap_from.value() == \
                self.swap_to.value():
            errs.append("swap 的 from 与 to 不能相同（现在都是 %d）"
                        % self.swap_from.value())
        if ph and any(p not in E.PHASES for p in ph):
            errs.append("相位名不在合法表里：%s"
                        % ", ".join(p for p in ph if p not in E.PHASES))
        if errs:
            self.hint.setText(chr(10).join("⚠ " + e for e in errs))
            return
        self.hint.setText("")
        super().accept()


class ActionDialog(QDialog):
    """§5 入口 0 ①：表格化编辑一个模板的 `atoms`（每行一个动作）。

    契约全部来自 `dsl_templates`：`fields_for(op)` 决定显示哪些参数、
    `validate_atoms(atoms)` 决定能不能提交。**保存不在这里做**（由调用方
    写盘并记日志），这个对话框只负责"把 atoms 编出来"。
    """

    #: 表格列（序号 / 动作 / 说明）
    COLS = ("#", "动作", "说明")

    def __init__(self, path, quest_dir=None, parent=None, template=None):
        super().__init__(parent)
        self.path = path
        self.quest_dir = quest_dir
        d = template if template is not None else T.load(path)
        self._name = d.get("name") or os.path.splitext(
            os.path.basename(path))[0]
        self._note = d.get("note") or ""
        self._atoms = [dict(a) for a in (d.get("atoms") or [])]
        self._cur = -1
        self._loading = False
        self.setWindowTitle("动作编辑（%s）" % self._name)
        self.setMinimumSize(820, 520)
        v = QVBoxLayout(self)
        self.head = QLabel("")
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        row = QHBoxLayout()
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(list(self.COLS))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setColumnWidth(0, 42)
        self.table.setColumnWidth(1, 150)
        self.table.itemSelectionChanged.connect(self._on_select)
        row.addWidget(self.table, 3)
        right = QVBoxLayout()
        self.form_box = QGroupBox("这一行的参数")
        self.form = QFormLayout(self.form_box)
        right.addWidget(self.form_box)
        self.op_cb = QComboBox()
        for op in T.OP_ORDER:
            self.op_cb.addItem("%s（%s）" % (T.OP_LABELS.get(op, op), op))
            self.op_cb.setItemData(self.op_cb.count() - 1, op)
        self.op_cb.currentIndexChanged.connect(self._on_op_changed)
        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("动作类型"))
        op_row.addWidget(self.op_cb, 1)
        right.addLayout(op_row)
        right.addStretch(1)
        row.addLayout(right, 2)
        v.addLayout(row)
        brow = QHBoxLayout()
        self.ins_btn = QPushButton("插入")
        self.ins_btn.clicked.connect(self.on_insert)
        self.del_btn = QPushButton("删除")
        self.del_btn.clicked.connect(self.on_delete)
        self.up_btn = QPushButton("上移")
        self.down_btn = QPushButton("下移")
        self.up_btn.clicked.connect(lambda: self.move_row(-1))
        self.down_btn.clicked.connect(lambda: self.move_row(1))
        for b in (self.ins_btn, self.del_btn, self.up_btn, self.down_btn):
            brow.addWidget(b)
        brow.addStretch(1)
        v.addLayout(brow)
        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        self.hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._widgets = {}
        self._reload()

    # ---- 表格 ----
    def _reload(self, keep=None):
        self._loading = True
        # 重建表格时选中行会变，`itemSelectionChanged` 会调 `_on_select()`，
        # 而它第一件事是 `_commit()`——把**上一行**的控件值写进**新列表**的
        # 同一格（`set_atoms`/`on_delete` 之后就变成"改动被旧值覆盖"）。
        # 把 `_cur` 归 -1，`_commit()` 会直接返回；行选中后再由 `_on_select`
        # 重新赋值。
        self._cur = -1
        self.table.setRowCount(0)
        for i, a in enumerate(self._atoms):
            self.table.insertRow(i)
            for j, txt in enumerate(("%d" % (i + 1),
                                     T.OP_LABELS.get(a.get("op"), a.get("op")),
                                     T.describe_atom(a))):
                it = QTableWidgetItem(txt)
                it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(i, j, it)
            self.table.item(i, 0).setData(Qt.UserRole, i)
        self._loading = False
        n = len(self._atoms)
        if n:
            idx = 0 if keep is None else max(0, min(keep, n - 1))
            self.table.selectRow(idx)
        else:
            self._cur = -1
            self._build_form("use_servant_skill")
        self.head.setText(
            "模板 %s：%d 个动作。顺序 = 执行顺序（编译器按数组顺序展开）。"
            % (self._name, n))
        self._refresh_hint()

    def _refresh_hint(self):
        errs = T.validate_atoms(self._atoms)
        self.hint.setText(chr(10).join("⚠ " + e for e in errs) if errs
                          else "✓ 这 %d 个动作都能编译（模板里不允许 macro/pick）"
                          % len(self._atoms))

    def _on_select(self):
        if self._loading:
            return
        self._commit()
        i = self.table.currentRow()
        if i < 0 or i >= len(self._atoms):
            return
        self._cur = i
        self._build_form(self._atoms[i].get("op"))

    # ---- 参数面板 ----
    def _build_form(self, op):
        self._loading = True
        while self.form.rowCount():
            self.form.removeRow(0)
        self._widgets = {}
        # 控件对某些"文件里本来就没有/写坏了"的值无法如实显示，这里记住
        # 哪些格是**占位值**：`_commit()` 会跳过没被动过的占位值，免得
        # "打开一个坏模板、什么都不改、保存"就把字段悄悄补上一个 1。
        self._auto = {}
        if op not in T.OP_ORDER:
            self.form.addRow(QLabel("不支持的 op：%r" % (op,)))
            self._loading = False
            return
        idx = T.OP_ORDER.index(op)
        self.op_cb.setCurrentIndex(idx)
        atom = self._atoms[self._cur] if 0 <= self._cur < len(
            self._atoms) else {}
        needed = T.required_for(op)
        for k in T.fields_for(op):
            spec = T.FIELDS[k]
            kind = spec["kind"]
            val = T.row_values(atom).get(k)
            if kind == "int":
                w = QSpinBox()
                lo = spec["lo"] if k in needed else 0
                hi = spec["hi"]
                # 文件里可能写着超范围的值（手改坏的）。QSpinBox 会把
                # `setValue(9)` 静默夹到 3 —— 等于"打开就没收证据"，用户
                # 还以为已经被改好了。把范围临时放宽到能显示原值，让校验
                # 去过它、由对话框原样报错。
                if isinstance(val, int) and not (lo <= val <= hi):
                    lo, hi = min(lo, val), max(hi, val)
                w.setRange(lo, hi)
                if k not in needed:
                    w.setSpecialValueText("（不写）")
                if isinstance(val, int):
                    w.setValue(val)
                elif k in needed:
                    w.setValue(spec["lo"])
                    self._auto[k] = w.value()
            elif kind == "float":
                w = QDoubleSpinBox()
                w.setRange(0.0, 999.0)
                w.setDecimals(1)
                w.setSingleStep(0.5)
                w.setSpecialValueText("（默认）")
                if isinstance(val, (int, float)):
                    w.setValue(float(val))
            elif kind == "phases":
                w = QListWidget()
                w.setMaximumHeight(120)
                # 不认识的相位名也要显示出来（勾着），否则打开就被无声删掉，
                # 而真正的错（相位名写错）要到真机 `wait_phase_timeout` 才暴露。
                names = list(E.PHASES)
                for x in (val or []):
                    if x not in names:
                        names.append(x)
                for ph in names:
                    it = QListWidgetItem(ph)
                    it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                    it.setCheckState(Qt.Checked if ph in (val or [])
                                     else Qt.Unchecked)
                    if ph not in E.PHASES:
                        it.setToolTip("不是合法相位名（提交时会被校验拦住）")
                    w.addItem(it)
            elif kind == "template":
                w = QComboBox()
                w.setEditable(True)
                w.addItem("")
                for n in T.names(self.quest_dir):
                    w.addItem(n)
                if val:
                    w.setCurrentText(str(val))
            else:
                w = QLineEdit()
                w.setText("" if val is None else str(val))
            self._widgets[k] = w
            self.form.addRow(spec["label"] + ("*" if k in needed else ""), w)
            # 右侧控件一改动就立刻回写当前行、刷新左边表格的文字。
            # 以前只有切行/插入/删除/移动/点 OK 才 `_commit()`，于是"连插
            # 七条动作"时左边一直显示打开时的「从者 1 技 1」——用户以为参数
            # 没生效（2026-12-04 用户报障）。
            # ★ 必须按**控件类型**分派，不能按"有没有这个属性"探测：
            #   `QListWidget` 同时有 `currentTextChanged`（选中项变化）与
            #   `itemChanged`（勾选状态变化），按属性名顺序探测会先撞上前者，
            #   于是勾选相位时空心一场（相位多选刷新失效，2026-12-04 实测）。
            #   `QSpinBox` 也有 `textChanged`，取 `valueChanged` 才拿得到数值。
            if isinstance(w, (QSpinBox, QDoubleSpinBox)):
                w.valueChanged.connect(self._on_value_changed)
            elif isinstance(w, QListWidget):
                w.itemChanged.connect(self._on_value_changed)
            elif isinstance(w, QComboBox):
                w.currentTextChanged.connect(self._on_value_changed)
                # 可编辑下拉（模板名）手打字时不改 currentText，另接一条。
                if w.isEditable():
                    w.editTextChanged.connect(self._on_value_changed)
            elif isinstance(w, QLineEdit):
                w.textChanged.connect(self._on_value_changed)
        self._loading = False

    def _on_value_changed(self, *_a):
        """参数面板改动 → 立刻 `_commit()` 并刷新那一行的「动作 / 说明」。

        `QListWidget.itemChanged` 会带一个 `QListWidgetItem` 实参、
        `valueChanged` 带 int、`textChanged` 带 str —— 统一用 `*_a` 吃掉。
        """
        if self._loading:
            return
        self._commit()
        if 0 <= self._cur < len(self._atoms):
            self._refresh_row_text(self._cur)
        self._refresh_hint()

    def _refresh_row_text(self, i):
        """只改第 i 行的「动作」「说明」两格。

        不重建表格：`_reload()` 会清空重填，选中行和焦点都会被挪走，正在
        输入的数字框会失焦。另外刷新时要把 `_loading` 抬起来——`itemChanged`
        由复选框状态变化触发，`setText` 不会回环，但万一以后加了可编辑格，
        有了这道闸也不会自激。
        """
        if not (0 <= i < len(self._atoms)):
            return
        a = self._atoms[i]
        for j, txt in ((1, T.OP_LABELS.get(a.get("op"), a.get("op"))),
                       (2, T.describe_atom(a))):
            it = self.table.item(i, j)
            if it is not None and it.text() != txt:
                it.setText(txt)

    def _on_op_changed(self, _i):
        if self._loading or not (0 <= self._cur < len(self._atoms)):
            return
        op = self.op_cb.currentData()
        if op is None:
            return
        if op == self._atoms[self._cur].get("op"):
            return
        old = T.row_values(self._atoms[self._cur])
        keep = {k: v for k, v in old.items() if k in T.fields_for(op)}
        self._atoms[self._cur] = T.default_atom(op, **keep)
        self._reload(keep=self._cur)
        self._build_form(op)

    def _commit(self):
        if self._loading or not (0 <= self._cur < len(self._atoms)):
            return
        op = self._atoms[self._cur].get("op")
        if op not in T.OP_ORDER:
            return
        needed = T.required_for(op)
        vals = {}
        for k, w in self._widgets.items():
            if isinstance(w, QSpinBox):
                v = w.value()
                # 占位值没被动过 → 不写（原来一定写 `1`，"打开坏模板再保存"
                # 会顺手补一个合法值，把真正的报错消掉）。
                if k in self._auto and v == self._auto[k]:
                    continue
                if k not in needed and v == 0:
                    continue
                vals[k] = v
            elif isinstance(w, QDoubleSpinBox):
                if w.value() > 0:
                    vals[k] = w.value()
            elif isinstance(w, QListWidget):
                got = [w.item(i).text() for i in range(w.count())
                       if w.item(i).checkState() == Qt.Checked]
                if got:
                    vals[k] = got
            elif isinstance(w, QComboBox):
                s = w.currentText().strip()
                if s:
                    vals[k] = s
            else:
                s = w.text().strip()
                if s:
                    vals[k] = s
        self._atoms[self._cur] = T.atom_from_row(op, vals)

    # ---- 增删移 ----
    def on_insert(self):
        self._commit()
        op = self.op_cb.currentData() or "use_servant_skill"
        at = self._cur + 1 if 0 <= self._cur < len(self._atoms) else len(
            self._atoms)
        self._atoms.insert(at, T.default_atom(op))
        self._reload(keep=at)

    def on_delete(self):
        if not (0 <= self._cur < len(self._atoms)):
            return
        del self._atoms[self._cur]
        self._reload(keep=max(0, self._cur - 1) if self._atoms else None)
        self._refresh_hint()

    def move_row(self, delta):
        self._commit()
        i, j = self._cur, self._cur + delta
        if i < 0 or j < 0 or j >= len(self._atoms):
            return
        self._atoms[i], self._atoms[j] = self._atoms[j], self._atoms[i]
        self._cur = j
        self._reload(keep=j)

    # ---- 给测试/调用方的读接口 ----
    def atoms(self):
        self._commit()
        return [dict(a) for a in self._atoms]

    def set_atoms(self, atoms):
        self._atoms = [dict(a) for a in (atoms or [])]
        self._cur = 0 if self._atoms else -1
        self._reload(keep=0)

    def select_row(self, i):
        if 0 <= i < len(self._atoms):
            self.table.selectRow(i)
            self._on_select()
            self._cur = i

    def set_field(self, key, value):
        w = self._widgets.get(key)
        if w is None:
            return
        if isinstance(w, QSpinBox):
            w.setValue(int(value))
        elif isinstance(w, QDoubleSpinBox):
            w.setValue(float(value))
        elif isinstance(w, QListWidget):
            want = list(value or [])
            for i in range(w.count()):
                it = w.item(i)
                it.setCheckState(Qt.Checked if it.text() in want
                                 else Qt.Unchecked)
        elif isinstance(w, QComboBox):
            w.setCurrentText(str(value))
        else:
            w.setText("" if value is None else str(value))

    def field_keys(self):
        return list(self._widgets.keys())

    def template_dict(self):
        return {"schema_version": T.A.SCHEMA_VERSION,
                "name": self._name,
                "note": self._note,
                "atoms": self.atoms()}

    def accept(self):
        self._commit()
        errs = T.validate_atoms(self._atoms)
        if errs:
            self._refresh_hint()
            self.hint.setText("⚠ 有 %d 条问题，先改好才能提交：" % len(errs)
                              + chr(10) + chr(10).join(errs))
            return
        super().accept()


class TemplateDialog(QDialog):
    """§5 入口 0 ②：模板管理（新建 / 重命名 / 删除 / 另存为 / 改动作）。

    **必备的一条**：选中的模板要显示"被哪些关卡/模板引用"
    （`dsl_templates.references`）——改一个被 5 个关卡引用的模板而不知道，
    等于悄悄改坏 5 个关卡。删除/重命名对**被引用的模板一律拒绝**：
    引用方不会跟着改，留着这个洞迟早出事。
    """

    def __init__(self, quest_dir=None, parent=None, root=None):
        super().__init__(parent)
        self.quest_dir = quest_dir
        self.root = root or T.ROOT
        self.changed = False
        self.setWindowTitle("模板管理")
        self.setMinimumSize(760, 460)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(
            "模板 = 一串可释放动作（从者技能/御主技能/换人/选敌/取消/等待/重读）。"
            "全局 skills/ 的模板所有关卡可用；本关 skills/ 的只给这一关用。"))
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda *_a: self._refresh_ref())
        row.addWidget(self.list, 1)
        side = QVBoxLayout()
        self.ref = QLabel("")
        self.ref.setWordWrap(True)
        self.ref.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.ref.setMinimumWidth(260)
        side.addWidget(QLabel("被谁引用"))
        side.addWidget(self.ref)
        side.addStretch(1)
        row.addLayout(side, 1)
        v.addLayout(row)
        brow = QHBoxLayout()
        self.new_btn = QPushButton("新建…")
        self.new_btn.clicked.connect(self.on_new)
        self.dup_btn = QPushButton("另存为…")
        self.dup_btn.clicked.connect(self.on_duplicate)
        self.ren_btn = QPushButton("重命名…")
        self.ren_btn.clicked.connect(self.on_rename)
        self.del_btn = QPushButton("删除")
        self.del_btn.clicked.connect(self.on_delete)
        self.edit_btn = QPushButton("编辑动作…")
        self.edit_btn.clicked.connect(self.on_edit)
        for b in (self.new_btn, self.dup_btn, self.ren_btn, self.del_btn,
                  self.edit_btn):
            brow.addWidget(b)
        brow.addStretch(1)
        v.addLayout(brow)
        self.hint = QLabel("")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        bb.accepted.connect(self.accept)
        v.addWidget(bb)
        self._reload()

    # ---- 列表 ----
    def _reload(self, keep=None):
        self.list.clear()
        want = keep or self.selected_name()
        for d in T.template_dirs(self.quest_dir, self.root):
            for fn in sorted(os.listdir(d["dir"])):
                if not fn.endswith(".json"):
                    continue
                p = os.path.join(d["dir"], fn)
                if T.scope_of(p, self.quest_dir, self.root) != d["scope"]:
                    continue
                label = "%s   [%s]" % (
                    fn[:-5], "全局" if d["scope"] == "global"
                    else "本关：%s" % d["quest"])
                it = QListWidgetItem(label)
                it.setData(Qt.UserRole, p)
                self.list.addItem(it)
                if want and fn[:-5] == want:
                    self.list.setCurrentItem(it)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self._refresh_ref()

    def selected_path(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def selected_name(self):
        p = self.selected_path()
        return os.path.splitext(os.path.basename(p))[0] if p else None

    def _refresh_ref(self):
        name = self.selected_name()
        if not name:
            self.ref.setText("（没有模板）")
            return
        p = self.selected_path()
        txt = T.reference_text(name, self.root, self.quest_dir)
        extra = ""
        sc = T.check_name_consistency(p)
        if sc:
            extra = chr(10) + chr(10).join("⚠ " + s for s in sc)
        self.ref.setText(txt + extra)

    def _say(self, msg):
        self.hint.setText(msg)

    # ---- 操作 ----
    def on_new(self):
        """新建模板：先问**存到哪一层**，再问名字。

        2026-12-04 修（用户 m02359）：旧实现把 `scope="global"` 写死、只弹一个
        输入框，用户根本没法建"只给本关用"的模板——而 `T.create(scope="quest")`
        和 `T._dir_for()` 一直是支持的，纯属 GUI 漏了入口。
        先问层、后问名：层选错整个流程要重来，名字打错了改一下就行。
        """
        if not self.quest_dir:
            self._say("⚠ 没有选中关卡，只能建全局模板（先选一个关卡再建本关模板）")
            scope = "global"
        else:
            items = ["全局 skills/（所有关卡可用）",
                     "本关 skills/（只给「%s」用）" % os.path.basename(
                         os.path.normpath(self.quest_dir))]
            pick, ok = QInputDialog.getItem(
                self, "新建模板 · 存到哪一层", "模板存在哪一层：", items, 0,
                False)
            if not ok:
                return
            scope = "quest" if items.index(pick) == 1 else "global"
        name, ok = QInputDialog.getText(
            self, "新建模板",
            "模板名（字母/数字/下划线/连字符）：" + chr(10)
            + "将存到：%s" % ("全局 skills/" if scope == "global"
                              else "本关 skills/（%s）" % os.path.basename(
                                  os.path.normpath(self.quest_dir))))
        if not ok or not name.strip():
            return
        self.new_template(name.strip(), scope, edit=True)

    def new_template(self, name, scope="global", edit=False):
        """新建一个模板。`edit=True` 时建完直接进动作编辑器。

        新建出来的模板只有一个占位原子（`dsl_templates.DEFAULT_ATOM`），
        不接着编辑的话用户还得回主窗口再找它一次——「新建」应该是"开始编辑"
        的入口，不是"造一个空壳"。
        """
        try:
            p, _tpl = T.create(name, self.quest_dir, self.root, scope=scope)
        except T.TemplateError as e:
            self._say("⚠ 新建失败 [%s] %s" % (e.code, e))
            return None
        self.changed = True
        self._say("已新建 %s（1 个动作）" % p)
        self._reload(keep=name)
        if edit:
            self.edit_selected()
        return p

    def on_duplicate(self):
        p = self.selected_path()
        if not p:
            return
        name, ok = QInputDialog.getText(
            self, "另存为新模板", "新模板名（复制内容，不动原模板）：")
        if not ok or not name.strip():
            return
        self.duplicate(name.strip())

    def duplicate(self, new_name):
        p = self.selected_path()
        if not p:
            return None
        try:
            newp, _tpl = T.duplicate(p, new_name, self.quest_dir, self.root)
        except T.TemplateError as e:
            self._say("⚠ 另存失败 [%s] %s" % (e.code, e))
            return None
        self.changed = True
        self._say("已另存为 %s" % newp)
        self._reload(keep=new_name)
        return newp

    def on_rename(self):
        p = self.selected_path()
        if not p:
            return
        name, ok = QInputDialog.getText(
            self, "重命名模板", "新名字：", text=self.selected_name())
        if not ok or not name.strip():
            return
        self.rename_to(name.strip())

    def rename_to(self, new_name):
        p = self.selected_path()
        if not p:
            return None
        stem = self.selected_name()
        refs = T.references(stem, self.root, self.quest_dir)
        if refs:
            self._say("⚠ 拒绝重命名：%s 正被引用（%s）。引用方不会跟着改名，"
                      "先改引用方，或用「另存为」+ 删除。"
                      % (stem, T.reference_text(stem, self.root,
                                                self.quest_dir)))
            return None
        try:
            newp = T.rename(p, new_name, fix_inner=True)
        except T.TemplateError as e:
            self._say("⚠ 重命名失败 [%s] %s" % (e.code, e))
            return None
        self.changed = True
        self._say("已重命名 → %s" % newp)
        self._reload(keep=new_name)
        return newp

    def on_delete(self):
        self.delete_selected()

    def delete_selected(self):
        p = self.selected_path()
        if not p:
            return False
        stem = self.selected_name()
        refs = T.references(stem, self.root, self.quest_dir)
        if refs:
            self._say("⚠ 拒绝删除：%s 正被引用（%s）。先把引用方改成别的模板。"
                      % (stem, T.reference_text(stem, self.root,
                                                self.quest_dir)))
            return False
        try:
            T.delete(p)
        except OSError as e:
            self._say("⚠ 删除失败：%r" % (e,))
            return False
        self.changed = True
        self._say("已删除 %s" % p)
        self._reload()
        return True

    def on_edit(self):
        self.edit_selected()

    def edit_selected(self):
        p = self.selected_path()
        if not p:
            return False
        dlg = ActionDialog(p, quest_dir=self.quest_dir, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return False
        errs = T.save_template(p, dlg.template_dict())[1]
        if errs:
            self._say("⚠ 保存失败：" + "；".join(errs))
            return False
        self.changed = True
        self._say("已保存 %s：%d 个动作" % (p, len(dlg.atoms())))
        self._refresh_ref()
        return True


class CalibDialog(QDialog):
    """纹章标定：显示扫描结果（含样本预览），人工填 mark → 应用。

    2026-09-05（用户反馈：点标定后不知道要做什么）：表格加"点行看样本裁剪"
    预览（右上角小徽章=有纹章），标记规则说明改为可读的分行说明。
    """

    def __init__(self, cand, parent=None, quest_dir=None):
        super().__init__(parent)
        self.setWindowTitle("纹章标定 · 贴标记")
        self.cand = cand
        self.quest_dir = quest_dir
        self.setMinimumWidth(820)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("步骤：1) 点选一行 → 下方预览该槽位右上角裁剪；"
                           "2) 在「标记」列填 none / A / B… / A:名字；"
                           "3) 5 行都填完 → 点 OK 应用。"))
        self.table = QTableWidget(len(cand["slots"]), 5, self)
        self.table.setHorizontalHeaderLabels(
            ["槽", "颜色", "样本", "提示", "标记（none / A / A:名字）"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        for i, it in enumerate(cand["slots"]):
            vals = [str(it["slot"]), it["color"],
                    os.path.basename(it["file"]),
                    "%s(%.2f)" % (it["suggested_name"] or "-",
                                  it["suggested_score"])]
            for j, val in enumerate(vals):
                self.table.setItem(i, j, QTableWidgetItem(val))
            self.table.setItem(i, 4, QTableWidgetItem(it.get("mark", "")))
        self.table.itemSelectionChanged.connect(self._on_sel)
        v.addWidget(self.table)
        self.preview_info = QLabel("（点选一行查看样本裁剪）")
        v.addWidget(self.preview_info)
        self.preview = QLabel("")
        self.preview.setMinimumHeight(300)
        self.preview.setAlignment(Qt.AlignCenter)
        v.addWidget(self.preview)
        v.addWidget(QLabel(
            "标记规则：\n"
            "  none    = 这张卡【没有纹章】（裁剪里右上角看不到金色圆形小徽章）\n"
            "           每色第一个标 none 的槽 = 该色「无纹章参照」（识别无纹章卡用）\n"
            "  A/B/C…  = 这张卡【有纹章】，同色第 1/2/3 枚；同色内字母不能重复\n"
            "  A:名字  = 字母 + 冒号 + 任意备注（如 A:沙海，仅供显示，不参与判定）\n"
            "判断技巧：点行看预览——卡面上方有金色圆徽章=有纹章；干净=填 none；\n"
            "         同一色的有纹章卡如果卡面长一样、徽章不同，就 A/B 各一枚。"))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _on_sel(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows or not self.quest_dir:
            return
        it = self.cand["slots"][rows[0].row()]
        p = os.path.join(self.quest_dir, it["file"])
        if not os.path.exists(p):
            self.preview_info.setText("（样本缺失: %s）" % os.path.basename(p))
            return
        pm = QPixmap(p).scaled(330, 462, Qt.KeepAspectRatio,
                               Qt.SmoothTransformation)
        self.preview.setPixmap(pm)
        self.preview_info.setText(
            "槽%d 样本（%s，%s）：右上角有金色圆形小徽章 → 填 A/B…；"
            "没有（卡面干净）→ 填 none" % (it["slot"], it["color"],
                                          os.path.basename(it["file"])))

    def filled(self):
        out = []
        for i, it in enumerate(self.cand["slots"]):
            txt = self.table.item(i, 4).text().strip()
            if not txt:
                continue
            out.append("%d=%s" % (it["slot"], txt))
        return ",".join(out)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        # 版本栏带适配分辨率（用户需求 2026-09-19）：坐标/模板全部按 1600x900 标定，
        # 换分辨率必须重标定，故在标题栏显式提示用户。
        self.setWindowTitle("FGO 刷本计划器 · Emu-Script v%s · 适配 %s"
                            % (VERSION, RESOLUTION))
        # 2026-09-04 界面收紧：最小 1000x640 → 820x500（按钮/字体不变，仅压缩
        # 边距/间距/日志与详情区高度），默认打开也更小。
        self.setMinimumSize(820, 500)
        self.resize(840, 520)
        os.makedirs(QUESTS, exist_ok=True)
        self.quest_dir = None
        self.plan = None
        self.reg = None
        # 2026-11-14：DSL 模式。`dsl` 非 None 表示本关走 battle.dsl.json（左侧树
        # 渲染回合而非 sequence），`legacy` 是旧的 plan.json 模型（保留不删）。
        self.dsl = None
        self.dsl_mode = False
        self._build()
        self.refresh_quests()
        self.log("就绪：Emu-Script v%s（%s · %s）"
                 % (VERSION, VERSION_NAME, VERSION_DATE))
        self.log("就绪：" + RESOLUTION_NOTE)
        self.log("就绪：请先「选择关卡」→「导入record」→「添加出卡行」→ 保存 → dry/live 运行")

    # ---------- UI ----------
    def _build(self):
        central = QWidget()
        root_v = QVBoxLayout(central)
        # 界面收紧（2026-09-04）：边距/间距压缩，不影响按钮与字体大小
        root_v.setContentsMargins(6, 6, 6, 6)
        root_v.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(4)
        top.addWidget(QLabel("关卡:"))
        self.quest_cb = QComboBox()
        self.quest_cb.currentIndexChanged.connect(self.on_quest_selected)
        top.addWidget(self.quest_cb)
        self.new_btn = QPushButton("新建")
        self.new_btn.setToolTip("新建关卡配置（profile.json + 空计划）")
        self.new_btn.clicked.connect(self.on_quest_new)
        top.addWidget(self.new_btn)
        self.dup_btn = QPushButton("复制")
        self.dup_btn.setToolTip("复制当前关卡为模板（含纹章标定，不含旧记录）")
        self.dup_btn.clicked.connect(self.on_quest_duplicate)
        top.addWidget(self.dup_btn)
        self.ren_btn = QPushButton("重命名")
        self.ren_btn.clicked.connect(self.on_quest_rename)
        top.addWidget(self.ren_btn)
        self.quest_del_btn = QPushButton("删除")
        self.quest_del_btn.setToolTip(
            "删除关卡：移入 archive/quest-deleted，并登记墓碑\n"
            "（打包态下次启动不会再从包内补回来）")
        self.quest_del_btn.clicked.connect(self.on_quest_delete)
        top.addWidget(self.quest_del_btn)
        self.quest_rest_btn = QPushButton("恢复")
        self.quest_rest_btn.setToolTip(
            "恢复已删关卡：从 archive/quest-deleted 搬回并清掉墓碑")
        self.quest_rest_btn.clicked.connect(self.on_quest_restore)
        top.addWidget(self.quest_rest_btn)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.clicked.connect(self.refresh_quests)
        top.addWidget(self.refresh_btn)
        self.validate_btn = QPushButton("校验计划")
        self.validate_btn.setToolTip("legacy plan.json 的三档校验")
        self.validate_btn.clicked.connect(self.on_validate)
        top.addWidget(self.validate_btn)
        # §3.4 ②：DSL 的两个按钮（只在 DSL 关卡可用，见 _sync_dsl_buttons）
        self.dsl_check_btn = QPushButton("校验 DSL")
        self.dsl_check_btn.setToolTip(
            "调 runner/dsl.py 的校验：逐条打印错误码（dsl_bad_*），不写盘")
        self.dsl_check_btn.clicked.connect(self.on_dsl_check)
        top.addWidget(self.dsl_check_btn)
        self.dsl_ir_btn = QPushButton("编译 IR")
        self.dsl_ir_btn.setToolTip(
            "把 battle.dsl.json 编译成 plan.ir.json（校验不过**不写**，"
            "保留上一份能跑的产物）")
        self.dsl_ir_btn.clicked.connect(self.on_dsl_write_ir)
        top.addWidget(self.dsl_ir_btn)
        top.addStretch(1)
        root_v.addLayout(top)

        mid = QSplitter(Qt.Horizontal)
        mid.setChildrenCollapsible(False)
        # 左：序列
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(4)
        lv.addWidget(QLabel("出战序列（上→下）"))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["步骤", "详情"])
        self.tree.setColumnWidth(0, 130)
        self.tree.setToolTip("record 段=固定操作（技能/攻击）；出卡行=随机手牌决策。\n"
                             "选中步骤查看分解操作；段可展开查看每个手势。")
        self.tree.currentItemChanged.connect(self.on_select_step)
        lv.addWidget(self.tree)
        seq_row = QHBoxLayout()
        seq_row.setContentsMargins(0, 0, 0, 0)
        seq_row.setSpacing(4)
        self.imp_btn = QPushButton("导入record…")
        self.imp_btn.clicked.connect(self.on_import_records)
        self.card_btn = QPushButton("添加出卡行")
        self.card_btn.clicked.connect(self.on_add_cards)
        self.edit_btn = QPushButton("编辑选中")
        self.edit_btn.clicked.connect(self.on_edit_selected)
        self.up_btn = QPushButton("上移")
        self.down_btn = QPushButton("下移")
        self.seq_del_btn = QPushButton("删除")
        self.up_btn.clicked.connect(lambda: self.on_move(-1))
        self.down_btn.clicked.connect(lambda: self.on_move(1))
        self.seq_del_btn.clicked.connect(self.on_delete)
        for b in (self.imp_btn, self.card_btn, self.edit_btn, self.up_btn,
                  self.down_btn, self.seq_del_btn):
            seq_row.addWidget(b)
        lv.addLayout(seq_row)
        # §3.4 ③④：DSL 专属的回合/技能编辑行（legacy 关卡整行禁用）
        dsl_row = QHBoxLayout()
        dsl_row.setContentsMargins(0, 0, 0, 0)
        dsl_row.setSpacing(4)
        self.turn_add_btn = QPushButton("加回合")
        self.turn_add_btn.setToolTip("在当前回合后插入一个空回合（回合号自动重排 1..N）")
        self.turn_add_btn.clicked.connect(self.on_turn_add)
        self.skill_btn = QPushButton("技能…")
        self.skill_btn.setToolTip(
            "编辑选中回合的 skills（模板名数组；顺序=展开顺序，可用上移/下移调）")
        self.skill_btn.clicked.connect(self.on_edit_skills)
        self.slot_btn = QPushButton("出卡槽…")
        self.slot_btn.setToolTip(
            "编辑选中回合的出卡槽（主选 + 第2/3/4栏三栏下拉兜底）")
        self.slot_btn.clicked.connect(self.on_edit_slots)
        self.chain_btn = QPushButton("兜底链…")
        self.chain_btn.setToolTip(
            "只改选中槽的兜底链（等价于「出卡槽…」里的第2/3/4栏下拉）")
        self.chain_btn.clicked.connect(self.on_edit_chain)
        # §5 入口 0：把"所有可释放动作"变成可点出来的东西
        self.verb_btn = QPushButton("回合动作…")
        self.verb_btn.setToolTip(
            "编辑选中回合的五个语义动作：取消弹窗 / 等画面 / 换人 / 选敌 / 重读手牌。\n"
            "写回 turns[i] 的同名字段（编译顺序固定，不在这里调）")
        self.verb_btn.clicked.connect(self.on_edit_verbs)
        self.action_btn = QPushButton("动作编辑…")
        self.action_btn.setToolTip(
            "编辑一个模板里的动作列表（每行一个：从者技能 / 御主技能 / 换人 / 选敌 /\n"
            "取消 / 等待 / 重读 / 引用其它模板）。改的是 skills/<名>.json")
        self.action_btn.clicked.connect(self.on_edit_template)
        self.tpl_btn = QPushButton("模板…")
        self.tpl_btn.setToolTip(
            "模板管理：新建 / 重命名 / 删除 / 另存为，并显示「被哪些关卡引用」")
        self.tpl_btn.clicked.connect(self.on_manage_templates)
        for b in (self.turn_add_btn, self.skill_btn, self.slot_btn,
                  self.chain_btn, self.verb_btn, self.action_btn,
                  self.tpl_btn):
            dsl_row.addWidget(b)
        lv.addLayout(dsl_row)
        # 分解操作详情（2026-09-04：导入的 record 在此按具体操作展示）
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(150)
        self.detail.setPlaceholderText("选中步骤后在此查看分解操作（手势/坐标/时机）")
        lv.addWidget(self.detail)
        mid.addWidget(left)

        # 右：控制
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(4)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(4)
        self.loops_sp = QSpinBox(); self.loops_sp.setRange(1, 999); self.loops_sp.setValue(3)
        self.interval_sp = QSpinBox(); self.interval_sp.setRange(0, 600); self.interval_sp.setValue(12)
        form.addRow("循环次数", self.loops_sp)
        form.addRow("间隔(秒)", self.interval_sp)
        # 需求 B（2026-09-13 用户提出）：AP 恢复道具可选（默认黄金果实=既有行为）。
        # 存入 plan.json 的 loop.apple（每关一份），运行时 BattleLoop._handle_ap_dialog
        # 按档位点击；铁律"绝不点圣晶石"由"名称带模板校验"守门（app2 只提供档位）。
        self.apple_cb = QComboBox()
        for _k, _label in BL.AP_APPLE_LABELS.items():
            self.apple_cb.addItem(_label, _k)
        self.apple_cb.setToolTip(
            "AP 不足（行动力回复）时自动使用的道具：\n"
            "· 黄金果实（默认，回复100%）\n"
            "· 白银果实（回复50%）/ 铜果实 / 青铜果实（需先在真机标定\n"
            "  keymap.loop.ap_items 与 anchors/ap_name_<档位>.png）\n"
            "· 不使用（人工）：弹窗出现即停止，等人工处理\n"
            "铁律：绝无自动使用圣晶石的路径（点击前用名称模板校验目标行）。")
        self.apple_cb.setCurrentIndex(
            max(0, self.apple_cb.findData("gold")))
        form.addRow("AP恢复道具", self.apple_cb)
        rv.addLayout(form)
        run_row = QHBoxLayout()
        run_row.setContentsMargins(0, 0, 0, 0)
        run_row.setSpacing(4)
        self.play_btn = QPushButton("▶ 播放(实跑)")
        self.dry_btn = QPushButton("⏱ 演练(dry)")
        self.stop_btn = QPushButton("■ 停止")
        self.stop_btn.setEnabled(False)
        self.play_btn.clicked.connect(lambda: self.on_run(True))
        self.dry_btn.clicked.connect(lambda: self.on_run(False))
        self.stop_btn.clicked.connect(self.on_stop)
        for b in (self.play_btn, self.dry_btn, self.stop_btn):
            run_row.addWidget(b)
        rv.addLayout(run_row)
        rv.addWidget(QLabel("标定/模板"))
        cal_row = QHBoxLayout()
        cal_row.setContentsMargins(0, 0, 0, 0)
        cal_row.setSpacing(4)
        self.cal_btn = QPushButton("纹章标定…")
        self.cal_btn.clicked.connect(self.on_calibrate)
        # B1（2026-09-21）：参照行可选（旧版只能取第一行——要借的好友不在第 1 行
        # 时只能靠手动滚动到顶再存，且列表刷新后行号会变）。参照同时落盘到
        # 关卡目录（support_ref.json），换关/重启后自动载入。
        self.supp_btn = QPushButton("保存参照行…")
        self.supp_btn.clicked.connect(self.on_capture_support)
        self.supp_row_sp = QSpinBox()
        self.supp_row_sp.setRange(1, 3)
        self.supp_row_sp.setValue(1)
        self.supp_row_sp.setPrefix("第 ")
        self.supp_row_sp.setSuffix(" 行")
        self.supp_row_sp.setToolTip("把当前助战列表的哪一行存为参照（1~3，"
                                     "= 你要借的那位好友所在行）")
        cal_row.addWidget(self.supp_row_sp)
        # 2026-11-15：礼装是否参与判定。默认关（历史行为：只记录不拦）；
        # 勾上之后"换个人/换张礼装"都会被拒，只有同一个人的同一套配置才放行。
        self.supp_ce_cb = QCheckBox("礼装必须一致")
        self.supp_ce_cb.setToolTip(
            "勾上 = 礼装进 AND 门（只有同一个人的同一套配置才放行）。\n"
            "不勾 = 礼装分只记录、不拦（按从者选时换个人也会命中）。\n"
            "改完这项要重新点一次「保存参照行…」才会写进 support_ref.json。")
        self.supp_ce_cb.toggled.connect(self._on_supp_ce_toggled)
        cal_row.addWidget(self.supp_ce_cb)
        for b in (self.cal_btn, self.supp_btn):
            cal_row.addWidget(b)
        rv.addLayout(cal_row)
        # §3.4 ⑤：DSL 关卡的保存走 dsl_edit.save（先校验、非法弹确认框）；
        # legacy 关卡仍走 strategy.save_plan。按钮是同一个，行为按 dsl_mode 分流。
        self.save_btn = QPushButton("保存计划")
        self.save_btn.clicked.connect(self.on_save_plan)
        rv.addWidget(self.save_btn)
        self.dsl_note = QLabel("")
        self.dsl_note.setWordWrap(True)
        self.dsl_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        rv.addWidget(self.dsl_note)
        rv.addStretch(1)
        mid.addWidget(right)
        root_v.addWidget(mid, stretch=5)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(110)
        root_v.addWidget(self.log_view)
        self.status = QLabel("阶段: -   回合: -")
        root_v.addWidget(self.status)
        self.setCentralWidget(central)

        self.loop_thread = None
        self.poller = StatePoller()
        self.poller.state_changed.connect(self.on_state)
        self.poller.state_error.connect(lambda m: self.log("[轮询] " + m))
        self.poller.start()
        # 日志落盘（2026-09-05）：GUI 只有控件日志，崩溃/卡死无文件取证 →
        # 追加写 runner/out/gui_log_<时间戳>.txt（closeEvent 关闭）。
        # C8（2026-09-07）：同秒重启会截断旧日志 → 冲突时加 _2/_3… 后缀。
        _log_name = "gui_log_%s.txt" % _t.strftime("%Y%m%d_%H%M%S")
        _log_path = os.path.join(ROOT, "runner", "out", _log_name)
        _n = 2
        while os.path.exists(_log_path):
            _log_path = os.path.join(
                ROOT, "runner", "out",
                "gui_log_%s_%d.txt" % (_t.strftime("%Y%m%d_%H%M%S"), _n))
            _n += 1
        self._log_fh = open(_log_path, "w", encoding="utf-8")

    def log(self, m):
        line = "[%s] %s" % (_t.strftime("%H:%M:%S"), m)
        self.log_view.appendPlainText(line)
        try:
            self._log_fh.write(line + "\n")
            self._log_fh.flush()
        except Exception:
            pass

    # ---------- quest/plan ----------
    def _unique_name(self, base):
        """在 QUESTS 下找不冲突名：base、base_2、base_3…"""
        name = base
        n = 1
        while os.path.exists(os.path.join(QUESTS, name)):
            n += 1
            name = "%s_%d" % (base, n)
        return name

    def on_quest_new(self):
        name, ok = QInputDialog.getText(self, "新建关卡", "关卡名（禁空格/非法字符）:")
        if not ok or not name.strip():
            return
        try:
            qd = QC.create_quest(name.strip())
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "新建关卡失败", str(e))
            return
        self.log("已新建关卡 %s（DSL 骨架：1 回合 / 3 槽兜底；"
                 "技能用「模板…」建、回合里用「技能…」挂，"
                 "御主技能是模板里的 use_master_skill 动作）" % name)
        self.quest_cb.blockSignals(True)
        self.quest_cb.clear()
        for n in QC.list_quests():
            self.quest_cb.addItem(n)
        self.quest_cb.setCurrentIndex(self.quest_cb.findText(name))
        self.quest_cb.blockSignals(False)
        self.on_quest_selected()

    def on_quest_duplicate(self):
        src = self.quest_cb.currentText()
        if not src:
            return
        base = self._unique_name(src + "_副本")
        try:
            qd = QC.duplicate_quest(src, base)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "复制关卡失败", str(e))
            return
        self.log("已复制关卡 %s → %s（含纹章标定；record_store 未复制）" % (src, base))
        self.quest_cb.blockSignals(True)
        self.quest_cb.clear()
        for n in QC.list_quests():
            self.quest_cb.addItem(n)
        self.quest_cb.setCurrentIndex(self.quest_cb.findText(base))
        self.quest_cb.blockSignals(False)
        self.on_quest_selected()

    def on_quest_rename(self):
        old = self.quest_cb.currentText()
        if not old:
            return
        new, ok = QInputDialog.getText(self, "重命名关卡", "新名:", text=old)
        if not ok or not new.strip() or new.strip() == old:
            return
        try:
            QC.rename_quest(old, new.strip())
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "重命名失败", str(e))
            return
        self.log("已重命名关卡 %s → %s" % (old, new.strip()))
        self.quest_cb.blockSignals(True)
        self.quest_cb.clear()
        for n in QC.list_quests():
            self.quest_cb.addItem(n)
        self.quest_cb.setCurrentIndex(self.quest_cb.findText(new.strip()))
        self.quest_cb.blockSignals(False)
        self.on_quest_selected()

    def on_quest_delete(self):
        name = self.quest_cb.currentText()
        if not name:
            return
        r = QMessageBox.question(
            self, "删除关卡",
            "删除关卡「%s」？\n目录将移入 archive/quest-deleted（可用「恢复」按钮搬回），\n"
            "不会硬删文件。\n\n删除会登记墓碑：打包版下次启动不会再从包内补回来。"
            % name)
        if r != QMessageBox.Yes:
            return
        try:
            dst = QC.delete_quest(name)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "删除失败", str(e))
            return
        self.log("已删除关卡 %s → %s" % (name, QC.display_path(dst)))
        self.refresh_quests()

    def on_quest_restore(self):
        """恢复已删关卡（2026-11-16）：墓碑只记名字，真身仍在 archive 里。"""
        names = QC.deleted_names()
        if not names:
            QMessageBox.information(self, "恢复已删关卡", "没有已删除的关卡。")
            return
        name, ok = QInputDialog.getItem(
            self, "恢复已删关卡",
            "选择要恢复的关卡（从 archive/quest-deleted 搬回关卡目录）：\n"
            "共 %d 个" % len(names), names, 0, False)
        if not ok or not name:
            return
        try:
            dst = QC.restore_quest(name)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "恢复失败", str(e))
            return
        self.log("已恢复关卡 %s ← %s" % (name, QC.display_path(dst)))
        self.refresh_quests()

    def refresh_quests(self):
        cur = self.quest_cb.currentText()
        self.quest_cb.blockSignals(True)
        self.quest_cb.clear()
        for name in sorted(os.listdir(QUESTS)):
            if os.path.isdir(os.path.join(QUESTS, name)):
                self.quest_cb.addItem(name)
        if cur:
            i = self.quest_cb.findText(cur)
            if i >= 0:
                self.quest_cb.setCurrentIndex(i)
        self.quest_cb.blockSignals(False)
        self.on_quest_selected()

    def on_quest_selected(self):
        name = self.quest_cb.currentText()
        new_dir = os.path.join(QUESTS, name) if name else None
        if new_dir != self.quest_dir:
            # 2026-09-05 A5：内存助战参照是"会话级/关卡相关"——换关即清，
            # 否则旧关参照会在新关匹配失败（此前 clear_support_ref 无调用者）。
            BL.clear_support_ref()
        self.quest_dir = new_dir
        self.reg = QE.load_registry(self.quest_dir) if self.quest_dir else None
        # 修 #12：轮询线程的卡片显示也要用本关注册表（与运行器同判据）
        if self.poller:
            self.poller.set_quest(self.quest_dir)
        # 2026-11-14（HANDOFF §3.4 ①）：有 battle.dsl.json 就走 DSL 分支，
        # legacy plan.json 只作为没有 DSL 的关卡的退路保留。
        self.dsl_mode = bool(self.quest_dir) and DM.has_dsl(self.quest_dir)
        self.dsl = None
        self.plan = None
        if self.dsl_mode:
            try:
                self.dsl = DM.load(self.quest_dir)
            except Exception as e:                    # 读不出来别让换关炸掉
                self.log("⚠ %s 读不出来：%s（按 legacy 处理）"
                         % (DM.DSL_NAME, e))
                self.dsl_mode = False
                self.dsl = None
        if not self.dsl_mode:
            self.plan = load_plan(self.quest_dir) if self.quest_dir else None
            if self.plan is None and self.quest_dir:
                self.plan = {"plan_version": 1, "quest": name,
                             "record_store": "record_store", "sequence": [],
                             "loop": {"count": 3, "interval_s": 12,
                                      "apple": "gold"}}
        # 2026-09-13：切换关卡时把 loop 回填到控件（旧实现只读不改，
        # 换关后仍显示上一关的循环/间隔，保存即覆盖新关计划；需求 B 的 apple 同源）。
        _loop = ((self.dsl if self.dsl_mode else self.plan) or {}).get("loop") or {}
        try:
            self.loops_sp.setValue(int(_loop.get("count", 3)))
            self.interval_sp.setValue(int(_loop.get("interval_s", 12)))
        except (TypeError, ValueError):
            pass
        # DSL 用 none / GUI 用 off（dsl_edit.APPLE_DSL_TO_GUI），别直接 findData
        _apple_gui = E.apple_to_gui(_loop.get("apple"))
        _ai = self.apple_cb.findData(_apple_gui)
        self.apple_cb.setCurrentIndex(_ai if _ai >= 0 else 0)
        self._sync_dsl_buttons()
        self._sync_supp_ce_cb()
        self.render_sequence()
        self._refresh_dsl_note()
        self.status.setText("阶段: -   回合: -")
        self._quest_readiness_hint()

    def _quest_readiness_hint(self):
        """2026-09-05：切换关卡时给出配置完整度提示（新关接入向导）。

        2026-11-14：DSL 关卡的判据搬进 `dsl_edit.readiness_notes()`（含 IR 是否
        过期、DSL 是否校验通过），这里只负责打印。
        """
        if not self.quest_dir:
            return
        if self.dsl_mode:
            notes = E.readiness_notes(self.quest_dir, self.dsl, self.reg)
            if notes:
                self.log("关卡「%s」待办：%s"
                         % (self.quest_cb.currentText(), "、".join(notes)))
            else:
                self.log("关卡「%s」配置完整（可运行）"
                         % self.quest_cb.currentText())
            return
        missing = []
        if self.reg is None or not self.reg.get("emblems"):
            missing.append("纹章未标定")
        elif not self.reg.get("no_emblem_refs"):
            missing.append("无纹章参照未标定")
        seq = (self.plan or {}).get("sequence") or []
        if not seq:
            missing.append("计划为空")
        rs = os.path.join(self.quest_dir,
                          (self.plan or {}).get("record_store", "record_store"))
        if not os.path.isdir(rs):
            missing.append("record_store 缺失")
        if missing:
            self.log("关卡「%s」待办：%s（新建后按 导入record→纹章标定→"
                     "计划→保存 接入）" % (self.quest_cb.currentText(),
                                        "、".join(missing)))
        else:
            self.log("关卡「%s」配置完整（可运行）" % self.quest_cb.currentText())

    def _sync_dsl_buttons(self):
        """按当前关卡是 DSL 还是 legacy 决定哪些按钮可用（§3.4 ②③④）。

        DSL 关卡：DSL 专属按钮全开，legacy 的「导入record/添加出卡行/编辑选中」
        关掉——它们只改 `plan["sequence"]`，在 DSL 关卡上点了会写错文件。
        legacy 关卡：反过来（DSL 按钮关掉，「校验计划」保留）。
        """
        on = bool(self.dsl_mode)
        for b in (self.dsl_check_btn, self.dsl_ir_btn, self.turn_add_btn,
                  self.skill_btn, self.slot_btn, self.chain_btn,
                  self.verb_btn, self.action_btn, self.tpl_btn):
            b.setEnabled(on)
        for b in (self.imp_btn, self.card_btn, self.edit_btn):
            b.setEnabled(not on)
        self.validate_btn.setToolTip(
            "DSL 关卡请用「校验 DSL」" if on else "legacy plan.json 的三档校验")

    # ---------- 序列渲染（2026-09-04：record 段分解为具体操作展示） ----------
    def _resolve_segment(self, step):
        """按 src/seg 从段库解析段 dict（无则 None）。"""
        if not self.quest_dir:
            return None
        return load_record_segment(self.quest_dir, self.plan,
                                   step.get("src", ""), step.get("seg", ""))

    def _segment_source_note(self, step):
        """段库出处（2026-09-13 用户需求 4）：读 <stem>.json 的 source_path/mtime/hash，
        让"这个段是从 ld14 哪份 record 导入的"在 GUI 里可见；旧段库无字段 → 空串。"""
        if not self.quest_dir:
            return ""
        rs = os.path.join(self.quest_dir,
                          (self.plan or {}).get("record_store", "record_store"))
        stem = os.path.splitext(os.path.basename(step.get("src", "")))[0]
        p = os.path.join(rs, stem + ".json")
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                st = json.load(f)
        except Exception:
            return ""
        sp = st.get("source_path")
        if not sp:
            return "出处: 旧段库（无 source_path 记录，2026-09-13 前导入）"
        mt = st.get("source_mtime")
        mts = _t.strftime("%Y-%m-%d %H:%M", _t.localtime(mt)) if mt else "?"
        return "出处: %s（录制/改动 %s，sha256 %s）" % (
            sp, mts, st.get("source_sha256_16") or "?")

    @staticmethod
    def _gesture_text(g):
        t = g.get("type")
        ms = g.get("t_ms", 0)
        if t == "swipe":
            return "swipe (%d,%d)->(%d,%d) %dms" % (
                g.get("x1"), g.get("y1"), g.get("x2"), g.get("y2"),
                g.get("ms", 200))
        if g.get("promo") == "target_pick":
            tag = " [从者选择]"
        elif g.get("promo"):
            tag = " [技能键]"
        else:
            tag = ""
        return "%s (%d,%d) %dms%s" % (t, g.get("x"), g.get("y"),
                                      g.get("dur_ms", 0), tag)

    def _record_step_text(self, seg):
        if seg is None:
            return "段不存在"
        n = len(seg.get("gestures", []))
        dur = (int(seg.get("end_ms", 0)) - int(seg.get("start_ms", 0))) / 1000.0
        parts = ["%s" % seg.get("name"), "%d 手势" % n,
                 "含攻击" if seg.get("has_attack") else "无攻击",
                 "%.1fs" % max(0.0, dur)]
        if seg.get("exit_hint"):
            parts.append("exit=%s" % seg.get("exit_hint"))
        return " · ".join(parts)

    def render_sequence(self):
        self.tree.clear()
        self.detail.clear()
        if self.dsl_mode:
            self._render_dsl()
            return
        if not self.plan:
            return
        for i, step in enumerate(self.plan.get("sequence", []), 1):
            if step.get("type") == "record":
                seg = self._resolve_segment(step)
                it = QTreeWidgetItem(["record",
                                      self._record_step_text(seg)])
                if seg is not None:
                    # 分解为具体操作（子项）
                    for j, g in enumerate(seg.get("gestures", []), 1):
                        child = QTreeWidgetItem(
                            ["  #%d %s" % (j, g.get("type", "?")),
                             "t=%dms %s" % (g.get("t_ms", 0),
                                            self._gesture_text(g))])
                        child.setData(0, Qt.UserRole, i - 1)
                        it.addChild(child)
                else:
                    child = QTreeWidgetItem(["  (段未找到: %s/%s)"
                                             % (step.get("src"),
                                                step.get("seg")), ""])
                    child.setData(0, Qt.UserRole, i - 1)
                    it.addChild(child)
            else:
                picks = ", ".join(p.get("role") + (":" + (p.get("id")
                                                          or p.get("token")
                                                          or p.get("color") or ""))
                                  for p in step.get("picks", []))
                it = QTreeWidgetItem(["cards",
                                      "T%s %s %s" % (step.get("turn"), picks,
                                                     "攻击" if step.get(
                                                         "needs_attack") else "")])
                for j, p in enumerate(step.get("picks", []), 1):
                    child = QTreeWidgetItem(
                        ["  #%d %s" % (j, p.get("role", "?")),
                         "%s / missing=%s"
                         % (p.get("id") or p.get("token") or p.get("color")
                            or "", p.get("missing", "stop"))])
                    child.setData(0, Qt.UserRole, i - 1)
                    it.addChild(child)
            it.setData(0, Qt.UserRole, i - 1)
            self.tree.addTopLevelItem(it)
        if self.plan.get("sequence"):
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def _render_dsl(self):
        """§3.4 ①：把 DSL 回合画成树（**只读预览**，不改任何写盘行为）。

        子项顺序照 `dsl.compile_to_ir` 的展开顺序（`dsl_edit.tree_rows` 保证），
        所以树里从上到下读一遍 = 执行器实际会按什么顺序打。
        """
        if not self.dsl:
            return
        rows = E.tree_rows(self.dsl, quest_dir=self.quest_dir,
                           root=self._tpl_root())
        for r in rows:
            it = QTreeWidgetItem([r["label"], r["detail"]])
            it.setData(0, Qt.UserRole, r["index"])
            for k in r["children"]:
                child = QTreeWidgetItem([k["label"], k["detail"]])
                child.setData(0, Qt.UserRole, k["index"])
                if k.get("slot") is not None:
                    child.setData(1, Qt.UserRole, k["slot"])
                it.addChild(child)
            self.tree.addTopLevelItem(it)
        if rows:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def on_select_step(self, cur, _prev):
        if cur is None:
            return
        i = cur.data(0, Qt.UserRole)
        if i is None:
            return
        if self.dsl_mode:
            self.detail.setPlainText(
                E.detail_text(self.dsl, i, quest_dir=self.quest_dir,
                              root=self._tpl_root()))
            # 选中就刷新"本回合 N 个动作"（状态行跟着选中走）
            self._refresh_dsl_note()
            return
        if not self.plan:
            return
        step = self.plan["sequence"][i]
        lines = ["=== 第 %d 步：%s ===" % (i + 1, step.get("type"))]
        if step.get("type") == "record":
            seg = self._resolve_segment(step)
            lines.append("来源: %s / 段: %s / %s"
                         % (step.get("src"), step.get("seg"),
                            self._record_step_text(seg) if seg else "段不存在"))
            src_note = self._segment_source_note(step)
            if src_note:
                lines.append(src_note)
            if seg:
                lines.append("-- 分解操作（段内相对时间）--")
                for j, g in enumerate(seg.get("gestures", []), 1):
                    lines.append("#%d t=%6dms %-9s %s"
                                 % (j, g.get("t_ms", 0), g.get("type"),
                                    self._gesture_text(g)))
        else:
            lines.append("回合: T%s  需要先点攻击: %s"
                         % (step.get("turn"),
                            "是" if step.get("needs_attack") else "否"))
            lines.append("-- 出卡解析 --")
            for j, p in enumerate(step.get("picks", []), 1):
                lines.append("#%d role=%s %s missing=%s"
                             % (j, p.get("role"),
                                p.get("id") or p.get("token")
                                or p.get("color") or "",
                                p.get("missing", "stop")))
        self.detail.setPlainText("\n".join(lines))

    def _steps_to_json(self):
        """树无重排（上移/下移直接改 plan.sequence，渲染即同步）。"""
        pass

    def _renumber_turns(self):
        """出卡行 turn 重新编号（2026-09-13 修 #17）：删除/上移下移/新增后旧实现
        留旧编号（plan_runner 只告警、状态栏回合显示错位）。turn 仅作显示与告警
        （A7 起运行时以计划为准），故按序列顺序重排为 1..N。"""
        if not self.plan:
            return
        n = 0
        for step in self.plan.get("sequence", []):
            if step.get("type") == "cards":
                n += 1
                if step.get("turn") != n:
                    step["turn"] = n

    def on_move(self, d):
        if self.dsl_mode:
            i = self._dsl_row()
            if i < 0:
                return
            if E.move_turn(self.dsl, i, d):
                self.render_sequence()
                self.tree.setCurrentItem(self.tree.topLevelItem(i + d))
            return
        if not self.plan:
            return
        i = self.tree.currentIndex().row()
        j = i + d
        if i < 0 or j < 0 or j >= len(self.plan["sequence"]):
            return
        seq = self.plan["sequence"]
        seq[i], seq[j] = seq[j], seq[i]
        self._renumber_turns()
        self.render_sequence()
        self.tree.setCurrentItem(self.tree.topLevelItem(j))

    def on_delete(self):
        if self.dsl_mode:
            i = self._dsl_row()
            if i < 0:
                return
            if len(E.turns(self.dsl)) <= 1:
                self.log("至少保留一个回合（空 turns 是 dsl_empty 硬错误）")
                return
            gone = E.delete_turn(self.dsl, i)
            if gone is not None:
                self.render_sequence()
                self.log("已删除原 T%s 回合（回合号已重排）" % gone.get("turn"))
            return
        if not self.plan:
            return
        i = self.tree.currentIndex().row()
        if i < 0:
            return
        del self.plan["sequence"][i]
        self._renumber_turns()
        self.render_sequence()

    # ---------- DSL 编辑（§3.4 ③④） ----------
    def _dsl_row(self):
        """树里当前选中的**回合**行号（选到子项时归到它的回合）；无选中 → -1。"""
        it = self.tree.currentItem()
        if it is None:
            return -1
        i = it.data(0, Qt.UserRole)
        return -1 if i is None else int(i)

    def _dsl_turn(self):
        """当前选中回合的 dict（无选中/越界 → None）。"""
        if not self.dsl:
            return None
        return E.turn_at(self.dsl, self._dsl_row())

    def _dsl_edited(self, msg):
        """改完 DSL 后的统一收尾：重画树 + 刷新 IR 同步提示 + 打日志。"""
        self.render_sequence()
        self._refresh_dsl_note()
        if msg:
            self.log(msg)

    def _refresh_dsl_note(self):
        """右下角那行 DSL 状态（回合数/槽数 + IR 是否过期 + 本回合动作数）。"""
        if not self.dsl_mode or not self.dsl:
            self.dsl_note.setText("")
            return
        parts = [DM.summary_line(self.dsl),
                 "IR: %s" % E.ir_sync_note(self.quest_dir, self.dsl,
                                           root=self._tpl_root())]
        line = E.actions_line(self.dsl, self._dsl_row(),
                              quest_dir=self.quest_dir,
                              root=self._tpl_root())
        if line:
            parts.append(line)
        self.dsl_note.setText("\n".join(parts))

    # ---------- §5 入口 0：回合语义动作 / 模板动作编辑 ----------
    def on_edit_verbs(self):
        """③ 回合级五个语义动作（cancel / wait / swap / select_enemy / reread）。"""
        if not self.dsl_mode or not self.dsl:
            return
        i = self._dsl_row()
        t = E.turn_at(self.dsl, i)
        if t is None:
            self.log("请先选中一个回合")
            return
        dlg = TurnActionsDialog(t, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        changed = E.apply_turn_actions(t, dlg.values())
        if not changed:
            self.log("T%s 回合动作没有变化" % t.get("turn"))
            self._refresh_dsl_note()
            return
        self._dsl_edited("T%s 回合动作：%s（改了 %s）"
                         % (t.get("turn"), E.verbs_text(t),
                            "、".join(changed)))
        self._warn_empty_turn(t)

    def _warn_empty_turn(self, t):
        """把 `dsl_bad_turn`（空回合）在状态行先说一遍——别等保存才报。"""
        for p in DM.validate(self.dsl, self._tpl_root()):
            if "空回合" in p:
                self.log("⚠ 「校验 DSL」会报：" + p)
                break

    def _tpl_root(self):
        """模板根目录（默认工程根；测试里可指到临时目录，避免写进仓库）。"""
        return getattr(self, "tpl_root", None) or T.ROOT

    def _pick_template_path(self, title="选择模板"):
        """选一个模板文件 → 绝对路径（取消返回 None）。没有模板时给提示。"""
        names = T.names(self.quest_dir, self._tpl_root())
        if not names:
            self.log("skills/ 下没有模板；先点「模板…」新建一个")
            return None
        name, ok = QInputDialog.getItem(self, title, "模板（全局优先）:",
                                        names, 0, False)
        if not ok or not name:
            return None
        return T.find(name, self.quest_dir, self._tpl_root())

    def on_edit_template(self):
        """① 编辑一个模板的 atoms（表格化：每行一个可释放动作）。"""
        if not self.dsl_mode or not self.dsl:
            return
        if not T.names(self.quest_dir, self._tpl_root()):
            self.log("skills/ 下还没有模板——先建一个，建完会直接进动作编辑器")
            self.on_manage_templates()
            return
        p = self._pick_template_path("编辑动作（选模板）")
        if not p:
            return
        self._edit_template_at(p)

    def _edit_template_at(self, path):
        """打开动作编辑器并保存（保存成功返回 True）。"""
        try:
            dlg = ActionDialog(path, quest_dir=self.quest_dir, parent=self)
        except T.TemplateError as e:
            self.log("⚠ 打不开模板 [%s] %s" % (e.code, e))
            return False
        if dlg.exec() != QDialog.Accepted:
            return False
        atoms = dlg.atoms()
        saved, problems = T.save_template(path, dlg.template_dict())
        if problems:
            self.log("模板校验不通过（%d 条），未写盘：" % len(problems))
            for p in problems:
                self.log("  [错误] " + p)
            return False
        refs = T.references(os.path.splitext(os.path.basename(path))[0],
                            root=self._tpl_root(), quest_dir=self.quest_dir)
        self._dsl_edited("已保存模板 %s：%d 个动作（%s）%s"
                         % (os.path.basename(path), len(atoms),
                            "；".join(T.describe_atom(a) for a in atoms)
                            or "空",
                            "；被 %d 处引用" % len(refs) if refs else ""))
        return True

    def on_manage_templates(self):
        """② 模板管理（新建/另存为/重命名/删除/编辑动作 + 显示引用）。"""
        if not self.dsl_mode or not self.dsl:
            return
        dlg = TemplateDialog(self.quest_dir, parent=self,
                             root=self._tpl_root())
        dlg.exec()
        if dlg.changed:
            self._dsl_edited("模板有改动（当前回合引用的模板可能已变）")

    def on_turn_add(self):
        if not self.dsl_mode or not self.dsl:
            return
        i = self._dsl_row()
        at = None if i < 0 else i + 1
        t = E.add_turn(self.dsl, at=at)
        self._dsl_edited("已插入 T%s 回合（空回合，请加技能或出卡槽）"
                         % t.get("turn"))

    def on_edit_skills(self):
        """§3.4 ④：技能 = 模板名数组（顺序即 include 展开顺序）。"""
        if not self.dsl_mode or not self.dsl:
            return
        i = self._dsl_row()
        t = E.turn_at(self.dsl, i)
        if t is None:
            self.log("请先选中一个回合")
            return
        dlg = SkillsDialog(self.dsl, i, quest_dir=self.quest_dir, parent=self)
        if dlg.exec() == QDialog.Accepted:
            got = E.set_skills(self.dsl, i, dlg.names())
            self._dsl_edited("T%s 技能：%s"
                             % (t.get("turn"),
                                "、".join(got) if got else "（无）"))

    def on_edit_slots(self):
        """§3.4 ③：出卡槽编辑（缺失时=兜底链）。"""
        if not self.dsl_mode or not self.dsl:
            return
        i = self._dsl_row()
        t = E.turn_at(self.dsl, i)
        if t is None:
            self.log("请先选中一个回合")
            return
        cards = t.setdefault("cards", copy.deepcopy(DM.DEFAULT_CARDS))
        dlg = DslCardsDialog(self.reg, cards.get("slots"),
                             attack=bool(cards.get("attack", True)),
                             parent=self)
        if dlg.exec() == QDialog.Accepted:
            cards["slots"] = dlg.slots()
            cards["attack"] = dlg.attack()
            self._dsl_edited("T%s 出卡槽：%s"
                             % (t.get("turn"),
                                " | ".join(DM.describe_slot(s)
                                           for s in cards["slots"])))

    def on_edit_chain(self):
        """只改选中槽的兜底链（树里选中「槽 #N」时用；选中回合则改第 1 槽）。"""
        if not self.dsl_mode or not self.dsl:
            return
        i = self._dsl_row()
        t = E.turn_at(self.dsl, i)
        if t is None:
            self.log("请先选中一个回合（或它下面的某个槽）")
            return
        slots = E.cards_slots(t)
        if not slots:
            self.log("该回合没有出卡槽；先点「出卡槽…」加一个")
            return
        j = self.tree.currentItem().data(1, Qt.UserRole)
        j = 0 if j is None else int(j)
        if not (0 <= j < len(slots)):
            j = 0
        dlg = FallbackDialog(slots[j], j + 1, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        text = dlg.chain_text()
        bad = E.apply_chain_text(slots[j], text)
        if bad:
            self.log("⚠ 不合法档位（已原样写入，校验会报错）：%s" % ", ".join(bad))
        self._dsl_edited("槽 #%d 兜底链：%s"
                         % (j + 1, E.chain_preview(text)))

    def on_dsl_check(self):
        """§3.4 ②：只校验，不写盘。"""
        if not self.dsl_mode or not self.dsl:
            self.log("当前关卡没有 %s" % DM.DSL_NAME)
            return
        problems = DM.validate(self.dsl, self._tpl_root())
        if not problems:
            self.log("DSL 校验通过 ✓（%s）" % DM.summary_line(self.dsl))
            return
        self.log("DSL 校验：%d 条问题" % len(problems))
        for p in problems:
            self.log("  [错误] " + p)

    def on_dsl_write_ir(self):
        """§3.4 ②：编译并写 plan.ir.json（校验不过**不写**）。"""
        if not self.dsl_mode or not self.dsl:
            self.log("当前关卡没有 %s" % DM.DSL_NAME)
            return
        try:
            ir, p = DM.write_ir(self.quest_dir, self.dsl,
                                root=self._tpl_root())
        except Exception as e:
            self.log("编译失败 [%s] %s" % (getattr(e, "code", "?") or "?", e))
            return
        self.log("已编译 %d 个原子 → %s"
                 % (len(ir.get("atoms") or []), QC.display_path(p)))
        self._refresh_dsl_note()

    # ---------- record 导入（2026-09-04：健壮化 + 校验自检 + 明确反馈） ----------
    def import_records(self, paths):
        """把 .record 文件导入当前关卡段库并追加到序列。

        返回 (追加段数, 警告列表)。
        2026-09-04 修复要点：
        - 解析/读写任何异常都转为警告（旧版异常被 Qt 静默吞掉 = "点击无反应"）；
        - 无战斗段（record 里没有攻击点击）给出明确提示，不再"导入后无记录"；
        - 追加后自检每个 record 步骤能否被运行器解析（防 src/seg 错位 =
          "跑起来无动作"）；
        - 旧版只在末尾笼统提示"已导入 N 个文件"，无据可查。
        """
        # 确保 plan 显式持有段库目录名（运行器按此路径解析；缺失时可能与
        # 导入落盘目录不一致 → "界面有记录、跑起来无动作"）
        self.plan.setdefault("record_store", "record_store")
        rs_dir = os.path.join(self.quest_dir,
                              self.plan.get("record_store", "record_store"))
        warns = []
        try:
            IR.import_many(paths, rs_dir, preview=False)
        except Exception as e:
            # A5（2026-09-21）：旧文案"请确认 .record 文件完整/未被占用"有误导性
            # ——本次实测的失败根本不是读 .record（解析已成功），而是**段库落盘**
            # 被 exe 版路径映射写到了 _MEIPASS（见 package/entry.py wrap2）。
            # 现在把 record/临时文件/目标段库三个路径 + errno/winerror 一并打出，
            # 并区分"读入失败"与"落盘失败"两类提示。
            return 0, ["导入失败: %r%s" % (e, _fmt_io_ctx(e))]
        added = 0
        for p in paths:
            stem = os.path.splitext(os.path.basename(p))[0]
            store_path = os.path.join(rs_dir, stem + ".json")
            try:
                with open(store_path, "r", encoding="utf-8") as f:
                    store = json.load(f)
            except Exception as e:
                warns.append("读取段库失败 %s: %s" % (stem, e))
                continue
            segs = store.get("segments") or []
            if not segs:
                warns.append("%s 未解析出任何战斗段（record 内无攻击点击；"
                             "技能点击在 tail/suspicious，请人工核对预览文件）"
                             % stem)
            for seg in segs:
                step = {"type": "record", "src": os.path.basename(p),
                        "seg": seg["name"], "name": seg["name"]}
                dup = [s for s in self.plan["sequence"]
                       if s.get("type") == "record"
                       and s.get("src") == step["src"]
                       and s.get("seg") == step["seg"]]
                if dup:
                    warns.append("序列第 %d 步已是相同 record 步骤（%s/%s）："
                                 "如需同一段使用多次，请勿重复导入，改在序列中"
                                 "拖动/复制即可" % (self.plan["sequence"].index(dup[0]) + 1,
                                                 step["src"], step["seg"]))
                self.plan["sequence"].append(step)
                added += 1
        # 自检：新追加的 record 步骤必须能在段库解析（运行器按 src/seg 查找）
        new_steps = self.plan["sequence"][-added:] if added else []
        for step in new_steps:
            if load_record_segment(self.quest_dir, self.plan,
                                   step.get("src", ""), step.get("seg", "")) is None:
                warns.append("步骤 %s/%s 无法在段库解析（请检查文件名或重新导入）"
                             % (step.get("src"), step.get("seg")))
        self.render_sequence()
        return added, warns

    def on_import_records(self):
        if not self.quest_dir:
            self.log("请先选择关卡")
            return
        if self.dsl_mode:
            self.log("DSL 关卡的技能走 skills/ 模板（用 record_to_atoms 从录像"
                     "提模板），不再往序列里塞 record 段")
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "导入 .record（多选）", os.path.join(ROOT, "example"),
            "record (*.record)")
        if not paths:
            self.log("未选择任何文件")
            return
        added, warns = self.import_records(paths)
        for w in warns:
            self.log("⚠ " + w)
        if added:
            self.log("已导入 %d 个文件，追加 %d 个段（在序列末尾，可上移/下移/"
                     "选中查看分解操作）" % (len(paths), added))
        else:
            self.log("导入完成，但未追加任何段（原因见上方警告）")

    # ---------- cards ----------
    def on_add_cards(self):
        if not self.quest_dir:
            self.log("请先选择关卡")
            return
        if self.dsl_mode:
            # 按钮在 DSL 关卡已禁用；万一被快捷键/程序调用，明确指路
            self.log("这是 DSL 关卡：出卡行请用「出卡槽…」（改 battle.dsl.json）")
            return
        dlg = PicksDialog(self.reg, parent=self)
        if dlg.exec() == QDialog.Accepted:
            turn = 1 + sum(1 for s in self.plan["sequence"]
                           if s.get("type") == "cards")
            self.plan["sequence"].append({"type": "cards", "turn": turn,
                                          "needs_attack": True,
                                          "picks": dlg.picks()})
            self._renumber_turns()
            self.render_sequence()
            self.log("已添加 T%d 出卡行" % turn)

    def on_edit_selected(self):
        if self.dsl_mode:
            self.log("这是 DSL 关卡：请用「技能…」/「出卡槽…」编辑选中回合")
            return
        i = self.tree.currentIndex().row()
        if i < 0 or not self.plan:
            return
        step = self.plan["sequence"][i]
        if step.get("type") != "cards":
            self.log("仅支持编辑「出卡行」（record 段请用导入/拖排）")
            return
        dlg = PicksDialog(self.reg, step.get("picks"), parent=self)
        if dlg.exec() == QDialog.Accepted:
            step["picks"] = dlg.picks()
            self.render_sequence()
            self.log("已更新 T%s 出卡行" % step.get("turn"))

    # ---------- 保存/校验 ----------
    def _save_dsl(self):
        """§3.4 ⑤：保存 DSL（原子写）。非法时先问一句，允许存半成品。

        `dsl_edit.save()` 在 `force=False` 时**不写盘**，所以"确认要存"必须
        显式再调一次 `force=True`——不能靠它内部弹框。
        """
        if not self.dsl:
            self.log("无可保存的 DSL")
            return False
        # 右侧控件 → loop（apple 的 off/none 由 dsl_edit 映射）
        E.apply_loop(self.dsl, self.loops_sp.value(),
                     self.interval_sp.value(),
                     self.apple_cb.currentData() or "gold")
        p, problems = E.save(self.quest_dir, self.dsl,
                             root=self._tpl_root())
        if p is None and problems:
            self.log("DSL 校验不通过（%d 条），未写盘：" % len(problems))
            for x in problems:
                self.log("  [错误] " + x)
            r = QMessageBox.question(
                self, "DSL 校验不通过",
                ("这份 DSL 编译不过（%d 条问题），仍要保存吗？\n\n"
                 "保存半成品是允许的（可能还在分步编辑），"
                 "但保存后它不能运行，也不会自动编译 IR。\n%s")
                % (len(problems), (problems[0] if problems else "")),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return False
            p, problems = E.save(self.quest_dir, self.dsl, force=True,
                                 root=self._tpl_root())
        if p is None:
            self.log("保存失败（未知原因，见上方日志）")
            return False
        loop = self.dsl.get("loop") or {}
        self.log("已保存: %s（%d 回合 / 循环 %d 次 / 间隔 %ds / AP 道具 %s）"
                 % (QC.display_path(p), len(E.turns(self.dsl)),
                    loop.get("count", 1), loop.get("interval_s", 12),
                    loop.get("apple", "gold")))
        self._refresh_dsl_note()
        return True

    def on_save_plan(self):
        if self.dsl_mode:
            self._save_dsl()
            return
        if not self.quest_dir or not self.plan:
            self.log("无可保存计划")
            return
        self.plan["loop"] = {"count": int(self.loops_sp.value()),
                             "interval_s": int(self.interval_sp.value()),
                             "apple": self.apple_cb.currentData() or "gold"}
        save_plan(self.quest_dir, self.plan)
        self.log("已保存: %s（循环 %d 次 / 间隔 %ds / AP 道具 %s）"
                 % (QC.display_path(os.path.join(self.quest_dir, "plan.json")),
                    self.plan["loop"]["count"],
                    self.plan["loop"]["interval_s"],
                    BL.AP_APPLE_LABELS.get(self.plan["loop"]["apple"],
                                           self.plan["loop"]["apple"])))

    def on_validate(self):
        """计划校验（2026-09-13 修 #11：三档分级——错误/告警/提示）。

        旧实现把 `role=np` 的 missing=skip 也当错误（运行时被"保底点击"绕过），
        三个关卡"校验计划"永久报错 → 校验退化为噪声。现按级别输出，并把
        "color 与 missing=any_<异色> 矛盾"等真错误独立标出。"""
        if not self.quest_dir or not self.plan:
            self.log("无可校验计划")
            return
        lv = validate_plan_levels(self.quest_dir, self.plan)
        n = len(lv["errors"]) + len(lv["warnings"]) + len(lv["hints"])
        if not n:
            self.log("校验通过 ✓")
            return
        self.log("校验：错误 %d / 告警 %d / 提示 %d"
                 % (len(lv["errors"]), len(lv["warnings"]), len(lv["hints"])))
        for level, key in (("错误", "errors"), ("告警", "warnings"),
                           ("提示", "hints")):
            for e in lv[key]:
                self.log("  [%s] %s" % (level, e))

    # ---------- 标定 ----------
    def _pick_calib_frame(self):
        """选卡帧来源：优先用当前模拟器画面（先把游戏停在选卡界面），
        也允许选择已有 PNG。2026-09-05：旧版直接弹文件选择框，用户不知道
        该选什么——改为先问"用当前画面？"并给操作指引。"""
        ret = QMessageBox.question(
            self, "选择选卡帧",
            "请先把游戏停在本关【选卡界面】（5 张指令卡齐全、画面静止）。\n\n"
            "是否直接抓取当前模拟器画面？")
        if ret == QMessageBox.Yes:
            try:
                from adbwrap import Adb  # 局部导入
                out = os.path.join(ROOT, "work", "%s_cardsel_%s.png"
                                   % (os.path.basename(self.quest_dir),
                                      _t.strftime("%Y%m%d_%H%M%S")))
                Adb(dry_run=False).screencap(out)
                self.log("已抓取当前画面: %s" % QC.display_path(out))
                return out
            except Exception as e:
                self.log("抓取当前画面失败: %s（请改用选择已有 PNG）" % e)
        frame, _ = QFileDialog.getOpenFileName(
            self, "选择选卡帧（本关一回合选卡界面截图）",
            os.path.join(ROOT, "work"), "PNG (*.png)")
        return frame or None

    def on_calibrate(self):
        if not self.quest_dir:
            self.log("请先选择关卡")
            return
        frame = self._pick_calib_frame()
        if not frame:
            return
        try:
            cand = CAL.scan_frame(frame, self.quest_dir)
        except Exception as e:
            QMessageBox.warning(self, "标定", "扫描失败: %s" % e)
            return
        dlg = CalibDialog(cand, self, self.quest_dir)
        if dlg.exec() == QDialog.Accepted:
            fills = dlg.filled()
            if not fills:
                self.log("未填写任何标记，跳过（标定无产出）")
                return
            marked = {x.split("=", 1)[0].strip() for x in fills.split(",")
                      if x.strip()}
            blanks = [str(it["slot"]) for it in cand["slots"]
                      if str(it["slot"]) not in marked]
            if blanks:
                QMessageBox.information(
                    self, "标定",
                    "槽 %s 未填写标记 → 将不参与建档（该槽识别为未知）。\n"
                    "建议 5 行都填：有徽章=A/B…，无徽章=none；"
                    "本次仍会应用已填写的槽。" % "、".join(blanks))
            try:
                reg = CAL.apply_candidates(
                    self.quest_dir,
                    os.path.join(self.quest_dir, "candidates.json"), fills)
            except Exception as e:
                QMessageBox.warning(self, "标定", "应用失败: %s" % e)
                return
            self.reg = QE.load_registry(self.quest_dir)
            self.log("纹章标定完成: %s"
                     % ", ".join("%s:%s(%s)" % (e["color"], e["token"],
                                                e.get("name") or "?")
                                 for e in reg["emblems"]))
            self.log("下一步：在计划里添加出卡行 → 角色=有纹章卡(选 token) / "
                     "无纹章卡 → 保存 → dry 演练 → live 运行")

    # ---------- 助战参照（内存 + 关卡目录落盘，2026-09-21 B1） ----------
    def on_capture_support(self):
        """把当前屏幕助战列表的**指定行**存为助战参照。

        已替代旧「录助战模板」（磁盘 name/ce/portrait + 版式判定链路）。
        A5：运行中禁止（会替换后台线程正在读取的匹配参照）。
        B1（2026-09-21）：
          · 行号来自「第 N 行」控件（旧版写死第 1 行——要借的好友不在第 1 行时
            只能手动滚到顶再存，且刷新后行号会变）；
          · 同时落盘到关卡目录 `support_ref.json`，换关/重启后自动载入，
            不必每轮重存（旧版内存参照"退出即清、换关即清"）。
        """
        if self.loop_thread is not None and self.loop_thread.isRunning():
            self.log("正在运行：禁止保存助战参照（参照在运行期被替换会改变匹配目标）")
            return
        if not self.quest_dir:
            QMessageBox.warning(self, "保存参照", "请先选择关卡")
            return
        row = int(self.supp_row_sp.value())
        out = os.path.join(ROOT, "runner", "out", "_gui_support")
        os.makedirs(out, exist_ok=True)
        from adbwrap import Adb, DEFAULT_ADB, DEFAULT_SERIAL
        adb = Adb(adb=DEFAULT_ADB, serial=DEFAULT_SERIAL, dry_run=True,
                  workdir=out)
        p = os.path.join(out, "support_frame.png")
        try:
            adb.screencap(p)
        except Exception as e:
            QMessageBox.warning(self, "保存参照",
                                "截图失败（请确认当前处于助战选择界面）: %s" % e)
            return
        import phase_detect as pd
        frame = pd.load_frame(p)
        # 2026-11-15：把「礼装必须一致」开关一起写进参照。默认关 = 历史行为
        # （礼装分只记录、不拦）；勾上后换个人/换张礼装都会被拒。
        require_ce = bool(getattr(self, "supp_ce_cb", None)
                          and self.supp_ce_cb.isChecked())
        ok, msg = BL.save_support_ref(frame, label="第%d行" % row, row=row,
                                      quest_dir=self.quest_dir,
                                      require_ce=require_ce)
        self.log(msg if ok else "保存失败: %s" % msg)

    def _sync_supp_ce_cb(self):
        """切关时把「礼装必须一致」复选框同步成该关 support_ref.json 的现状。

        用 `_supp_ce_sync` 守卫屏蔽 toggled，否则同步本身会触发一次写盘。
        """
        cb = getattr(self, "supp_ce_cb", None)
        if cb is None:
            return
        want = BL.support_ref_require_ce(getattr(self, "quest_dir", None))
        self._supp_ce_sync = True
        try:
            cb.setChecked(bool(want))
            cb.setEnabled(want is not None or bool(self.quest_dir))
        finally:
            self._supp_ce_sync = False

    def _on_supp_ce_toggled(self, on):
        """「礼装必须一致」开关：**直接改写已落盘参照的标志位**，不动任何模板。

        这样用户不用为了改一个布尔值再截一次图；参照里的礼装模板原样保留，
        只是从"只记录"变成"参与判定"（或反过来）。
        """
        if getattr(self, "_supp_ce_sync", False):
            return
        if not getattr(self, "quest_dir", None):
            self.log("礼装判定：%s（选关卡并保存参照后生效）"
                     % ("开" if on else "关"))
            return
        ok, msg = BL.set_support_ref_require_ce(self.quest_dir, on)
        self.log("礼装判定：%s（%s）" % ("开" if on else "关", msg))

    # ---------- 运行 ----------
    def on_run(self, live):
        if not self.quest_dir:
            self.log("请先选择关卡并保存计划")
            return
        if not self.dsl_mode:
            if not self.plan:
                self.log("请先选择关卡并保存计划")
                return
            if not self.plan.get("sequence"):
                self.log("序列为空，无法运行")
                return
        if live:
            r = QMessageBox.question(
                self, "实跑确认",
                "将向游戏注入点击并循环。请确认游戏处于可出击状态，且关卡计划已适配。\n"
                "第 1 场战斗：游戏需已在战斗界面（command/选卡）；若在助战选择界面，\n"
                "需先点「保存参照行…」（参照会存到本关目录，之后无需重存），"
                "工具会自动选助战→开始任务。\n"
                "演练(dry)不注入点击：必须先手动进入战斗（command/选卡界面）。\n"
                "失败铁律：只撤退，不用令咒/圣晶石。继续？",
                QMessageBox.Yes | QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        if self.dsl_mode:
            # §3.4 ⑥：运行的是 **battle.dsl.json 的编译产物**（IR，键是 atoms），
            # 不是磁盘上可能过期的 plan.ir.json——后者只在「编译 IR」时刷新。
            # LoopThread 现在两种形状都认（battle_loop.is_runnable_plan，坑表 #10）。
            #
            # ⚠️ 顺序要紧：**先存、再编译内存里的 self.dsl**，不要 `E.run_plan()`
            # 回头读磁盘。原因：用户若在确认框里选「仍要保存」（保存半成品），
            # 磁盘上就是一份编译不过的 DSL；`run_plan` 读它必然失败，于是
            # 用户明明刚点了「是」却得到"无法运行"，而内存里的编辑还活着。
            # 这里改成编译内存对象，语义是"跑你眼前看到的这份"。
            if not self._save_dsl():
                self.log("已取消运行（DSL 未保存）")
                return
            try:
                plan = DM.compile_ir(self.dsl)
            except Exception as e:
                self.log("无法运行：[%s] %s"
                         % (getattr(e, "code", "?") or "?", e))
                return
            plan["_path"] = DM.dsl_path(self.quest_dir)
            self.log("运行计划来源：battle.dsl.json（即时编译）")
        else:
            self.on_save_plan()
            plan = copy.deepcopy(self.plan)
        outdir = os.path.join(ROOT, "runner", "out",
                              "loop_%s" % _t.strftime("%Y%m%d_%H%M%S"))
        self.log("启动%s 循环 %d 次 × %ds → %s"
                 % ("LIVE" if live else "dry", self.loops_sp.value(),
                    self.interval_sp.value(), QC.display_path(outdir)))
        # A3：深拷贝计划——后台线程可能随时读序列；浅拷贝 dict() 会与
        # 前台编辑/换关共享 sequence/picks 可变对象（数据竞争）。
        # 运行期也禁用一切编辑/关卡管理/参照捕获按钮（见 _set_running）。
        # DSL 分支的 plan 已是新编译的 dict（run_plan 每次新建），无需再拷。
        self.loop_thread = BL.LoopThread(
            plan, int(self.loops_sp.value()),
            int(self.interval_sp.value()), live, outdir,
            quest_dir=self.quest_dir,
            apple=self.apple_cb.currentData() or "gold")
        self.loop_thread.log_line.connect(self.log)
        self.loop_thread.turn_changed.connect(
            lambda t: self.status.setText("阶段: -   回合: %d" % t))
        self.loop_thread.done.connect(self.on_done)
        self.loop_thread.start()
        self._set_running(True)
        if self.poller:
            self.poller.pause()

    def _set_running(self, running):
        """A3：运行期禁用/恢复所有会改写 计划/关卡/参照 的控件。

        2026-11-14：新增的 DSL 按钮（校验/编译 IR/加回合/技能/出卡槽/兜底链）
        一并纳入——它们在运行期改 `self.dsl`，会与后台线程正在跑的计划错位。
        """
        self.stop_btn.setEnabled(running)
        self.play_btn.setEnabled(not running)
        self.dry_btn.setEnabled(not running)
        for b in (self.imp_btn, self.card_btn, self.edit_btn, self.up_btn,
                  self.down_btn, self.seq_del_btn, self.save_btn,
                  self.supp_btn, self.cal_btn, self.validate_btn,
                  self.dsl_check_btn, self.dsl_ir_btn, self.turn_add_btn,
                  self.skill_btn, self.slot_btn, self.chain_btn,
                  self.verb_btn, self.action_btn, self.tpl_btn,
                  self.new_btn, self.dup_btn, self.ren_btn,
                  self.quest_del_btn, self.quest_rest_btn,
                  self.refresh_btn):
            b.setEnabled(not running)
        self.quest_cb.setEnabled(not running)
        for w in (self.loops_sp, self.interval_sp, self.apple_cb):
            w.setEnabled(not running)
        if not running:
            # 恢复后按关卡类型重新收敛（别把 legacy 关卡的 DSL 按钮打开）
            self._sync_dsl_buttons()

    def on_stop(self):
        if self.loop_thread:
            self.loop_thread.stop()
            self.log("已请求停止（当前步骤后生效）")

    def on_done(self, rc, summary):
        self.log("=== 回放结束 rc=%d: %s ===" % (rc, summary))
        if rc == 3:
            QMessageBox.warning(self, "失败界面",
                                "检测到失败界面：已停止，请人工撤退（勿用令咒/圣晶石）。")
        self._set_running(False)
        if self.poller:
            self.poller.resume()
        # 线程生命周期（2026-09-05 崩溃加固）：done 信号是排队投递——GUI 槽可能
        # 在 worker 线程尚未退出 run() 时执行；此处立即置 None 会销毁仍在运行的
        # QThread（"QThread: Destroyed while thread is still running" → 进程崩溃）。
        # 改为保留引用，等 finished 信号（线程真正退出）再清理。
        if self.loop_thread is not None:
            self.loop_thread.finished.connect(self._on_loop_finished)

    def _on_loop_finished(self):
        th = self.loop_thread
        self.loop_thread = None
        if th is not None:
            th.deleteLater()

    def on_state(self, st):
        self.status.setText("阶段: %s   回合: %s" % (st.get("phase", "-"),
                                                    st.get("turn", "-")))

    # 线程退出就绪时关闭（C1，2026-09-07 第20轮）：旧 closeEvent wait(2000/1000)
    # 远小于 adb 阻塞调用上限（screencap 20s / tap 15s）——线程仍活时就 accept
    # 会销毁运行中 QThread（"QThread: Destroyed while thread is still running"
    # 进程崩溃，2026-09-05 曾踩）。改为 ev.ignore() + QTimer 复查，线程全部
    # isFinished 后才真正关闭。
    def _threads_stopped(self):
        if self.poller is not None and not self.poller.isFinished():
            return False
        if self.loop_thread is not None and not self.loop_thread.isFinished():
            return False
        return True

    def _close_log_fh(self):
        try:
            self._log_fh.close()
        except Exception:
            pass

    def closeEvent(self, ev):
        if self.poller:
            self.poller.stop()
        if self.loop_thread:
            self.loop_thread.stop()
        if not self._threads_stopped():
            self.log("窗口关闭：等待轮询/回放线程退出（adb 调用最长 ~20s）…")
            ev.ignore()
            if not getattr(self, "_close_timer", None):
                self._close_timer = QTimer(self)
                self._close_timer.timeout.connect(self._retry_close)
                self._close_timer.start(500)
            return
        self._close_log_fh()
        super().closeEvent(ev)

    def _retry_close(self):
        if self._threads_stopped():
            self._close_timer.stop()
            self.close()
        # 未就绪：等待下一次定时复查（线程在 adb 阻塞调用内，无法提前终止）

    def shutdown(self, wait_ms=3000):
        """兜底停机（`QApplication.aboutToQuit` 调用）：停线程 + 等它们真的退出。

        ★ 2026-11-15 修：`closeEvent` 只在**窗口关闭**这条路上等线程；应用被
        `app.quit()`/`sys.exit()` 带走（或窗口还没构造完就退出）时不会走它，
        进程退出时销毁仍在跑的 QThread 会打印
        `QThread: Destroyed while thread is still running` —— 用户看到的是
        "窗口关了但控制台冒一句 QThread 告警"。
        这里把它接到 `aboutToQuit`，并**只等有界时间**：adb 调用可能正阻塞在
        screencap（上限 8s），等不到就返回（宁可留一句告警，也不要卡死退出）。
        幂等：重复调用无副作用。
        """
        if getattr(self, "_shutdown_done", False):
            return
        self._shutdown_done = True
        for th in (getattr(self, "poller", None),
                   getattr(self, "loop_thread", None)):
            if th is None:
                continue
            try:
                th.stop()
            except Exception:                                    # noqa: BLE001
                pass
        deadline = _t.time() + max(0.0, wait_ms / 1000.0)
        for th in (getattr(self, "poller", None),
                   getattr(self, "loop_thread", None)):
            if th is None:
                continue
            try:
                remain = int(max(0, int((deadline - _t.time()) * 1000)))
                if not th.isFinished():
                    th.wait(remain)
            except Exception:                                    # noqa: BLE001
                pass
        self._close_log_fh()


def _install_crash_hooks():
    """崩溃取证（2026-09-05）：主线程/工作线程未捕获异常 → 写 runner/out/
    _crash_<时间戳>.log（含 traceback）。旧行为：PySide6 槽内异常/线程异常会
    静默终止进程且无任何落盘证据（"执行中自己关闭"）。"""
    import threading as _threading
    import traceback as _tb

    def _dump(kind, t, v, tb):
        try:
            p = os.path.join(
                ROOT, "runner", "out",
                "_crash_%s_%s.log"
                % (kind, _t.strftime("%Y%m%d_%H%M%S")))
            with open(p, "w", encoding="utf-8") as f:
                f.write("".join(_tb.format_exception(t, v, tb)))
            import sys as _sys
            print("CRASH -> %s" % p, file=_sys.stderr)
        except Exception:
            pass

    def excepthook(t, v, tb):
        _dump("main", t, v, tb)

    def thread_excepthook(args):
        _dump("thread", args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = excepthook
    _threading.excepthook = thread_excepthook


def main():
    _install_crash_hooks()
    app = QApplication(sys.argv)
    from PySide6.QtGui import QFont
    app.setFont(QFont("Microsoft YaHei", 9))
    win = MainWindow()
    win.show()
    # ★ 2026-11-15：应用退出兜底 —— closeEvent 只覆盖"用户关窗"这条路径，
    #   `app.quit()`/异常退出时线程仍在跑，销毁中 QThread 会打印
    #   `QThread: Destroyed while thread is still running`。见 MainWindow.shutdown。
    app.aboutToQuit.connect(win.shutdown)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
