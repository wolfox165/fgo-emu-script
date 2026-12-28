# -*- coding: utf-8 -*-
"""存/验一张「助战参照」（`<quest>/support_ref.json`）。

**为什么要有这个脚本**：好友列表按「登录顺序」排、随时间翻动，参照失效是常态。
以前失效只能开 GUI 点「保存参照行…」，或者在 python 里手搓
`BL.save_support_ref(img, ...)`（还要记得先 `load_support_ref`、把
`support_cfg`/`km` 置好，否则自检抛 AttributeError）。这条命令把它压成一行。

用法（**游戏停在助战选择界面、列表已滚到目标行所属页的顶部**）：

    py -3.10 -X utf8 runner/save_support_ref.py --quest quests/大空洞 --row 1
    py -3.10 -X utf8 runner/save_support_ref.py --quest quests/大空洞 --row 1 --png temp/_live/s.png
    py -3.10 -X utf8 runner/save_support_ref.py --quest quests/大空洞 --check --png temp/_live/s.png

⚠️ 点职阶页签**不会**把列表滚回顶部（滚动位置按页签记忆）。存参照前先手动滚到顶，
否则「第 1 行」指的是当前滚动位置的第一行，脚本下次从头扫就跟不上。

退出码：0=存好/验过 / 1=自检没命中（存的图和当时屏幕对不上）/ 2=用法或数据问题。
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

import battle_loop as BL       # noqa: E402
import phase_detect as pd      # noqa: E402


def _log(msg):
    print(msg)


def _bare_loop():
    """一个只够调 `_scan_support_page` / `_row_bands` 的壳。

    这两处只看 `self.support_cfg`、`self.km` 和 `self.log_cb`（跳过某行时会
    打一行原因），走不到 adb / 线程，所以不构造完整 BattleLoop（那会起 poller、
    连 adb）。日志直接接到 stdout ——「为什么这行没匹配上」正是重存时最想看的。
    """
    bl = BL.BattleLoop.__new__(BL.BattleLoop)
    bl.support_cfg = None
    bl.km = {}
    bl.log_cb = _log
    return bl


def _frame(path, serial):
    """取一帧：给了 `--png` 就读文件，否则当场 adb 截一张。"""
    if path:
        if not os.path.exists(path):
            raise IOError("截图不存在：%s" % path)
        return pd.load_frame(path)
    import adbwrap
    adb = adbwrap.Adb(serial=serial, dry_run=False, log=lambda m: None)
    tmp = os.path.join(ROOT, "temp", "_support_ref_shot.png")
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    adb.screencap(tmp)
    _log("已截图 → %s" % os.path.relpath(tmp, ROOT))
    return pd.load_frame(tmp)


def _selfcheck(quest_dir, img):
    """存完/验时都用同一判据：参照能不能在**这张图**上认回原来的行。"""
    bl = _bare_loop()
    if not BL.load_support_ref(quest_dir):       # 返回 bool，参照填进模块内存
        return None
    ref = BL.get_support_ref()
    if ref is None:
        return None
    return bl._scan_support_page(img, ref)


def _fmt_hit(got):
    """把 `_scan_support_page` 的返回值写成一行人读文本。"""
    if not got or got[0] is None:
        return "未命中"
    parts = ["第 %s 行" % got[0], "y=%s" % got[1]]
    for v in got[2:]:
        if isinstance(v, (int, float)):
            parts.append("%.3f" % v)
    return "命中 " + " ".join(parts)


def main(argv=None):
    ap = argparse.ArgumentParser(description="存/验助战参照（support_ref.json）")
    ap.add_argument("--quest", required=True, help="关卡目录（如 quests/大空洞）")
    ap.add_argument("--row", type=int, default=1,
                    help="目标在屏幕上的第几行（1..3，默认 1）")
    ap.add_argument("--label", default="", help="人读标签；默认自动写「第N行」")
    ap.add_argument("--png", default=None,
                    help="用这张截图（默认当场 adb 截屏）")
    ap.add_argument("--check", action="store_true",
                    help="只校验不写盘（读现有 support_ref.json）")
    ap.add_argument("--serial", default=None)
    ap.add_argument("--by", choices=("name", "servant"), default="name",
                    help="选取依据：name=认好友名（旧行为，好友掉出列表就失效）；"
                         "servant=认从者（只要列表里还有任意一位带该从者的好友就能跑，"
                         "与登录顺序无关）")
    ap.add_argument("--require-ce", action="store_true",
                    dest="require_ce",
                    help="礼装也算判定项（AND）：只有同一个人的同一套配置才放行。"
                         "默认关闭（礼装分只记录、不拦）；--by servant 时建议打开，"
                         "否则换个人也照样命中")
    args = ap.parse_args(argv)

    quest_dir = args.quest if os.path.isabs(args.quest) else os.path.join(
        ROOT, args.quest)
    if not os.path.isdir(quest_dir):
        _log("关卡目录不存在：%s" % quest_dir)
        return 2

    try:
        img = _frame(args.png, args.serial)
    except Exception as e:                       # noqa: BLE001
        _log("取帧失败：%s" % e)
        return 2
    if img is None:
        _log("取帧失败：读不出图")
        return 2

    bl = _bare_loop()
    bands = bl._row_bands(img)
    _log("当前屏幕行带：%s" % (bands,))
    if not 1 <= args.row <= len(bands):
        _log("--row %d 超出当前屏幕的 %d 行" % (args.row, len(bands)))
        return 2

    if args.check:
        got = _selfcheck(quest_dir, img)
        if got is None:
            if not os.path.exists(os.path.join(quest_dir, BL.SUPPORT_REF_JSON)):
                _log("没有 support_ref.json → 无从校验")
                return 2
            _log("校验：未命中（参照存在，但这张图上认不出来）")
            return 1
        _mode = (BL.get_support_ref() or {}).get("mode") or "name"
        _log("校验：%s（模式=%s）" % (_fmt_hit(got), _mode))
        # 按从者选时命中的可以是任意一位好友的行，不强求行号相同
        if got[0] is None:
            return 1
        return 0 if (_mode == "servant" or got[0] == args.row) else 1

    label = args.label or ("第%d行" % args.row)
    try:
        ok, msg = BL.save_support_ref(img, label=label, row=args.row,
                                      quest_dir=quest_dir,
                                      mode=(args.by or "name"),
                                      require_ce=bool(args.require_ce))
    except Exception as e:                       # noqa: BLE001
        _log("保存失败：%s" % e)
        return 2
    _log("%s %s" % ("已保存" if ok else "未保存", msg))
    if not ok:
        return 1

    got = _selfcheck(quest_dir, img)
    if got is None or got[0] is None:
        _log("自检：存完之后在那张图上认不回来 → 存了也没用，请重存（行号选对了吗？）")
        return 1
    _mode = (BL.get_support_ref() or {}).get("mode") or "name"
    _log("自检：%s（模式=%s）" % (_fmt_hit(got), _mode))
    if _mode == "name" and got[0] != args.row:
        _log("★自检命中了别的行（第%d行 ≠ 存的行%d）：名字判据在这张图上有歧义，"
             "换一行或改用 --by servant" % (got[0], args.row))
        return 1
    if (args.by or "name") == "servant":
        _log("提示：参照认「这一行的从者名条（+礼装）」——任何一位好友挂着同一个"
             "从者都能命中，与登录顺序/好友是否在线无关。")
    else:
        _log("提示：参照只认「这一行的名字横幅 + 头像」。好友换助战或掉出列表就要重存"
             "（要抗过期请用 --by servant）。")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
