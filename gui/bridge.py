# -*- coding: utf-8 -*-
"""GUI ↔ 模拟器桥接（2026-09-07 精简，第 20 轮批次7）：
- StatePoller : 只读轮询（抓帧→phase_detect 分类→技能亮暗/NP卡/卡桶），QThread 信号推送。

旧点击集链（LogTee/BattleExecutor/ReplayThread → emu_runner → template_match）
已整体退役归档至 archive/retired-20260907/（2026-09-01 审核即列为"可缩减"；
当前 GUI app2 只经 battle_loop.LoopThread → plan_runner 运行，旧链从不触发；
其中 ReplayThread 曾在线程中替换全局 sys.stdout——移除后该隐患一并消失）。
"""
import json
import os
import sys
import time
import threading

from PySide6.QtCore import QThread, Signal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runner"))
from adbwrap import Adb, DEFAULT_ADB, DEFAULT_SERIAL  # noqa: E402
import phase_detect as pd  # noqa: E402

BACK_KEY = 4
POLL_INTERVAL = 1.3


class StatePoller(QThread):
    state_changed = Signal(dict)
    state_error = Signal(str)

    def __init__(self, adb=None, parent=None, interval=POLL_INTERVAL,
                 quest_dir=None):
        super().__init__(parent)
        self.interval = interval
        self._pause = threading.Event()
        self._stop = threading.Event()
        # 修 #12（2026-09-13 审查）：卡片显示必须与运行器同一判据——旧实现
        # `find_cards(img)` 不传 quest → 走 legacy 路径（emblems.json 手工模板 +
        # 会话自动登记），与 plan_runner 用本关注册表的判定不一致（GUI 显示的
        # 卡色/纹章可能和实际出卡不同），且 legacy 会向进程级 _SESSION_REFS
        # 自动登记"假纹章"。此处持有当前关卡注册表（按 dir 缓存，避免每 1.3s
        # 重新解码模板）。
        self._quest_lock = threading.Lock()
        self._quest_dir = quest_dir
        self._quest_reg = None
        try:
            self.adb = adb or Adb(dry_run=True, workdir=os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "..", "runner",
                "out", "_gui_poll"))
        except Exception as e:  # adb 不可用时仍允许启动，轮询会在状态栏报错
            self.adb = None
            self._adberr = str(e)

    def set_quest(self, quest_dir):
        """切换关卡（GUI 线程调用）：注册表按需重载（下一拍生效）。"""
        with self._quest_lock:
            if quest_dir != self._quest_dir:
                self._quest_dir = quest_dir
                self._quest_reg = None

    def quest_registry(self):
        """当前关卡注册表（缓存；GUI 线程 set_quest 后下一次调用重载）。"""
        with self._quest_lock:
            qd = self._quest_dir
            if qd is None:
                return None
            if self._quest_reg is None:
                try:
                    import quest_emblem as _QE
                    self._quest_reg = _QE.load_registry(qd)
                except Exception as e:
                    self.state_error.emit("加载关卡注册表失败: %r" % e)
                    self._quest_reg = None
            return self._quest_reg

    def pause(self):
        self._pause.set()

    def resume(self):
        self._pause.clear()

    def stop(self):
        self._stop.set()

    def run(self):
        if self.adb is None:
            self.state_error.emit("adb 不可用: %s" % getattr(self, "_adberr", "?"))
            return
        tmp = os.path.join(self.adb.workdir, "_poll_gui.png")
        fail = 0
        while not self._stop.is_set():
            if self._pause.is_set():
                time.sleep(0.3)
                continue
            try:
                # C1（2026-09-07 第20轮）：轮询截图用短超时——窗口关闭时
                # StatePoller 阻塞在 screencap 的上限 = GUI 关闭等待上限。
                self.adb.screencap(tmp, timeout=8)
                img = pd.load_frame(tmp)
                phase, feat = pd.classify(img)
                try:
                    from enemy_presence import detect_enemies
                    enemies = detect_enemies(img)
                except Exception:
                    enemies = {1: True, 2: True, 3: True}
                st = {}
                for k, (x, y) in _SKILL_KEYS.items():
                    try:
                        st[k] = pd.skill_state(img, x, y, key=k)
                    except Exception:
                        st[k] = "?"
                npc = pd.np_cards(img)
                cards = []
                card_deco = []
                if phase == "card_select":
                    try:
                        from card_find import find_cards, deco_label  # noqa: E402
                        # 修 #12：传本关注册表（与运行器同判据）；未选关卡时 None
                        # → 退回 legacy（仅离线/无关卡场景）。
                        cards = find_cards(img, quest=self.quest_registry())
                        card_deco = [{"slot": c["slot"],
                                      "label": deco_label(c)}
                                     for c in cards if c["color"] != "none"]
                    except Exception:
                        cards = []
                self.state_changed.emit({
                    "phase": phase,
                    "attack_px": feat["attack_px"],
                    "bright_frac": feat["bright_frac"],
                    "card_buckets": feat["card_bucket_counts"],
                    "skill_states": st,
                    "np_cards": npc,
                    "enemies": enemies,
                    "card_colors": [{"slot": c["slot"], "color": c["color"],
                                      "conf": c["confidence"], "order": c["order"]}
                                    for c in cards],
                    "card_deco": card_deco,
                    "ts": time.time(),
                })
                fail = 0
            except Exception as e:
                fail += 1
                if fail == 1:
                    self.state_error.emit("轮询失败: %s" % e)
                if fail > 10:
                    self.state_error.emit("轮询连续失败 10 次，暂停")
                    self._pause.set()
                    fail = 0
            time.sleep(self.interval)


_SKILL_KEYS = {}


def _load_skill_keys():
    """九键坐标（S2-B3：keymap 里是 0~1 归一化，经 geom 还原成像素）。"""
    global _SKILL_KEYS
    kp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keymap.json")
    with open(kp, "r", encoding="utf-8-sig") as f:
        km = json.load(f)
    try:
        import geom
        km = geom.resolve_keymap(km)
    except Exception:                   # noqa: BLE001 - 换算层缺失则按旧口径
        pass
    _SKILL_KEYS = km.get("skill_keys") or {}


_load_skill_keys()

