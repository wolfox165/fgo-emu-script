# -*- coding: utf-8 -*-
"""队伍指纹守卫（2026-11-07，S2 收口时暴露的需求）。

## 为什么

2026-11-07 收口跑的真实事故：助战列表默认停在**弓阶**，随手选了阿尔托莉雅；
三段手势**机械全部成功**，但第 3 面剩 25,416 血打不完——因为没有奥伯龙的充能。
闸门 1/2/3 保证的是"点对、不乱点"，**不保证这一场带的是不是计划里那三个人**。

## 做法（不碰 OCR）

在**队伍确认页**（点「开始任务」之前的那个界面）取三张"先发成员"槽位图当指纹：

```
quests/<关>/team_profile.json      {"version":1,"slots":{"1":"team_slot_1.png",...},
                                    "min_score":0.85,"note":"..."}
quests/<关>/team_slot_1..3.png     槽位裁剪（约 60KB/张）
```

每次进关前把当前队伍确认页的同样三块裁出来，与该关指纹做 NCC 比对：

- 全部 ≥ `min_score` → 放行；
- 任一格低于 → **拒绝开打**（`_team_start` 返回 False），日志里点名是哪一格、
  多少分，并提示"要么换回原队伍，要么重存指纹"；
- 没有指纹 → 放行（不阻塞老关卡），但日志提示"未保存队伍指纹"。

### 为什么不是 OCR / 不是认名字

- 工程实测（`gui/support_ocr.py` 头注释）：Windows OCR 对短名几乎全空
  （水银/绾红绫/虾仁炒面 → ''），RapidOCR 把"水银"读成"水铂"——**认名不可靠**；
- 而"同一个人是不是同一张立绘"用图像做得很稳：名字掩码 CC 同人 0.951 /
  异人 ≤0.768（`battle_loop.SUP_NAME_CC_TH=0.86`），头像门只做粗否决。
  槽位整块 NCC 更简单（同人 ≈0.99），且**不需要知道他是谁**。

### 边界

- 队伍确认页的这六格是固定 UI；坐标见 `SLOT_BOXES`（1600x900）。
- 只要"先发三人"不变就放行——换概念礼装、技能等级变化不影响（裁的是立绘区）。
- 首次使用：`py -3.10 -X utf8 runner/team_guard.py --quest quests/大空洞 \
  --capture <队伍确认页截图>`；也可在 GUI 里对当前帧调用 `capture()`。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

#: 先发成员三个槽位的裁剪框（1600x900，队伍确认页）。
#: 只取"立绘 + 职阶图标"带，避开等级/消耗值等会变的数字区。
SLOT_BOXES = {
    "1": (100, 240, 330, 690),
    "2": (390, 240, 600, 690),
    "3": (690, 240, 900, 690),
}
PROFILE_NAME = "team_profile.json"
MIN_SCORE_DEFAULT = 0.85


def _load_frame(path):
    import numpy as np
    import cv2
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise IOError("cannot read image: %s" % path)
    return img


def _ncc(a, b):
    """两图 NCC（尺寸不一致先缩到相同大小）；平坦/坏输入 → 0.0。"""
    import cv2
    try:
        if a is None or b is None or a.size == 0 or b.size == 0:
            return 0.0
        if a.shape != b.shape:
            b = cv2.resize(b, (a.shape[1], a.shape[0]))
        res = cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)
        v = float(res.max())
        return 0.0 if v != v else v
    except Exception:      # noqa: BLE001
        return 0.0


def profile_path(quest_dir):
    return os.path.join(quest_dir, PROFILE_NAME)


def load_profile(quest_dir):
    """读关卡队伍指纹；没有/坏了 → {}。"""
    try:
        with open(profile_path(quest_dir), "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _crop(img, box):
    x1, y1, x2, y2 = box
    h, w = img.shape[:2]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)
    return img[y1:y2, x1:x2]


def capture(img, quest_dir, note="", min_score=MIN_SCORE_DEFAULT, ignore=None):
    """把当前队伍确认页的三格存成指纹。返回写入的 profile dict。

    `ignore`：不参与校验的槽位号列表（字符串或整数均可）。典型是 **2 号位 =
    助战位**——换一个助战它必然变，钉进指纹等于"每换助战就要重存一次"，
    用户最后只会养成无脑重存的习惯，守卫本身也就白设了。助战该由
    `support_ref.json` 那套（名字横幅 IoU/CC + 头像门）去认，不是这里。
    """
    import cv2
    os.makedirs(quest_dir, exist_ok=True)
    skip = sorted({str(x) for x in (ignore or [])})
    slots = {}
    for k, box in SLOT_BOXES.items():
        if k in skip:
            continue
        sub = _crop(img, box)
        if sub.size == 0:
            raise ValueError("槽位 %s 裁剪为空（图片尺寸不对？）" % k)
        fn = "team_slot_%s.png" % k
        # ★ 不能用 cv2.imwrite：Windows 上它对**中文路径**静默返回 False
        #   （本工程关卡目录名全是中文），必须 imencode + 自己写文件。
        ok, buf = cv2.imencode(".png", sub)
        if not ok:
            raise IOError("槽位 %s 编码失败" % k)
        dst = os.path.join(quest_dir, fn)
        with open(dst, "wb") as f:
            f.write(buf.tobytes())
        # 写后自检：cv2 系列在 Windows 上对中文路径可能"写到了别处"（乱码名），
        # 表现为"看起来保存成功、实际目标路径不存在"。这里当场戳穿。
        if not os.path.exists(dst) or os.path.getsize(dst) <= 0:
            raise IOError("槽位 %s 落盘失败：%s（中文路径？）" % (k, dst))
        slots[k] = fn
    if not slots:
        raise ValueError("所有槽位都在 ignore 里，指纹等于没有")
    prof = {"version": 1, "slots": slots, "min_score": float(min_score),
            "note": note}
    if skip:
        prof["ignore"] = skip
    with open(profile_path(quest_dir), "w", encoding="utf-8", newline="\n") as f:
        json.dump(prof, f, ensure_ascii=False, indent=2)
    return prof


def check(img, quest_dir, min_score=None):
    """比对当前队伍确认页与该关指纹。

    返回 `(state, details)`：
      - `state=None`  ：没有指纹/读不到 → **不阻塞**（调用方放行）；
      - `state=True`  ：三格全部通过；
      - `state=False` ：至少一格不通过（details 里有每格分数与第一处失败）。
    """
    prof = load_profile(quest_dir)
    if not prof or not isinstance(prof.get("slots"), dict):
        return None, {"reason": "no_profile"}
    th = float(min_score or prof.get("min_score") or MIN_SCORE_DEFAULT)
    skip = {str(x) for x in (prof.get("ignore") or [])}
    details = {"min_score": th, "slots": {}, "failed": [],
               "ignored": sorted(skip)}
    for k, fn in prof["slots"].items():
        if str(k) in skip:          # 助战位这类"每次都会变"的槽位不参与比对
            continue
        box = SLOT_BOXES.get(str(k))
        p = os.path.join(quest_dir, fn)
        if box is None or not os.path.exists(p):
            details["failed"].append({"slot": k, "score": None,
                                      "why": "缺少槽位图/坐标"})
            continue
        try:
            tpl = _load_frame(p)
        except Exception as e:      # noqa: BLE001
            details["failed"].append({"slot": k, "score": None,
                                      "why": "读图失败: %r" % (e,)})
            continue
        sc = round(_ncc(_crop(img, box), tpl), 4)
        details["slots"][k] = sc
        if sc < th:
            details["failed"].append({"slot": k, "score": sc})
    return (not details["failed"]), details


def describe(state, details):
    """一行中文说明（日志用）。"""
    ign = details.get("ignored") or []
    tail = ("（忽略槽位 %s）" % ", ".join(ign)) if ign else ""
    if state is None:
        return "未保存队伍指纹 → 不校验（可用 team_guard.py --capture 存一份）"
    if state:
        return "队伍指纹一致（%s）%s" % (", ".join(
            "%s=%.3f" % (k, v) for k, v in sorted(details["slots"].items())),
            tail)
    parts = []
    for f in details["failed"]:
        if f.get("score") is None:
            parts.append("槽位%s 无法比对（%s）" % (f["slot"], f.get("why")))
        else:
            parts.append("槽位%s=%.3f<%.2f" % (f["slot"], f["score"],
                                              details["min_score"]))
    return "队伍与指纹不一致：" + "；".join(parts)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="队伍指纹（存/校验）")
    ap.add_argument("--quest", required=True, help="关卡目录（如 quests/大空洞）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--capture", metavar="PNG", help="从队伍确认页截图存指纹")
    g.add_argument("--check", metavar="PNG", help="用队伍确认页截图校验")
    ap.add_argument("--note", default="")
    ap.add_argument("--min-score", type=float, default=None)
    ap.add_argument("--ignore", default="",
                    help="不参与校验的槽位号，逗号分隔（助战位通常是 2）")
    args = ap.parse_args(argv)
    qd = args.quest if os.path.isabs(args.quest) else os.path.join(ROOT, args.quest)
    img = _load_frame(args.capture or args.check)
    ignore = [s.strip() for s in str(args.ignore or "").split(",") if s.strip()]
    if args.capture:
        prof = capture(img, qd, note=args.note,
                       min_score=args.min_score or MIN_SCORE_DEFAULT,
                       ignore=ignore)
        print("已保存队伍指纹 → %s（槽位 %s%s）"
              % (profile_path(qd), ", ".join(sorted(prof["slots"])),
                 ("；忽略 %s" % ", ".join(prof["ignore"]))
                 if prof.get("ignore") else ""))
        return 0
    state, details = check(img, qd, min_score=args.min_score)
    print(describe(state, details))
    for k, v in sorted(details.get("slots", {}).items()):
        print("  槽位%s = %.3f" % (k, v))
    return 0 if state in (True, None) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
