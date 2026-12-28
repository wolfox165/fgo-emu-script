# -*- coding: utf-8 -*-
"""calibrate_emblems：本关纹章标定（P2 v3：无纹章参照 + token）。

流程：
  1) 扫描：py -3.10 -X utf8 gui/calibrate_emblems.py --frame work/xxx.png --quest 关名
     生成 samples/slot<N>_<color>.png + candidates.json（含 legacy 建议名，仅提示）。
  2) 贴标（人工）：编辑 candidates.json 的 "mark" 字段，或 --fill：
       "1=A:二天道乐之刀,2=none,3=B:风神之子"
     mark 取值：none = 无纹章（每色第 1 个的裁剪作为该色参照）；
               A / B / C… = 有纹章，token 为该字母（可选 :名字 仅显示用）。
  3) 应用：--apply candidates.json [--fill ...]
     生成 emblems/<color>_<token>.png + noem/<color>_ref.png + emblems.json。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runner"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from phase_detect import load_frame  # noqa: E402
import quest_emblem as QE  # noqa: E402
import card_find as CF  # noqa: E402

QUEST_ROOT = os.path.join(ROOT, "quests")
LEGACY_DIR = os.path.join(ROOT, "gui", "card_refs")
KEYMAP = os.path.join(ROOT, "gui", "keymap.json")


def _badges(quest_dir=None):
    """徽章锚点：关卡级 quest.json（2026-09-05）优先 → keymap 默认。"""
    if quest_dir:
        try:
            import quest_config as QC
            qc = QC.load_quest_config(quest_dir)
            lay = qc.get("layout") or {}
            if len(lay.get("badges") or []) == 5:
                return [(int(p[0]), int(p[1])) for p in lay["badges"]]
        except Exception:
            pass
    with open(KEYMAP, "r", encoding="utf-8-sig") as f:
        km = json.load(f)
    lay = km.get("card_slots_layout") or {}
    return [(int(p[0]), int(p[1])) for p in lay["badges"]]


def scan_frame(frame_path, quest_dir, legacy_dir=LEGACY_DIR):
    img = load_frame(frame_path)
    cards = CF.find_cards(img)
    badges = _badges(quest_dir)
    slots = []
    for c in cards:
        slot = c["slot"]
        bx, by = badges[slot - 1]
        win = QE.crop_badge(img, bx, by)
        rel = os.path.join("samples", "slot%d_%s.png" % (slot, c["color"]))
        abs_p = os.path.join(quest_dir, rel)
        os.makedirs(os.path.dirname(abs_p), exist_ok=True)
        import cv2
        ok, buf = cv2.imencode(".png", win)
        # ★2026-09-21 A3：不用 buf.tofile()——它绕过 exe 版路径映射（见
        # runner/quest_emblem.py `_write_png` 的说明），会把样本 PNG 写进
        # _MEIPASS 或直接报错。
        with open(abs_p, "wb") as f:
            f.write(buf.tobytes())
        sug = QE.suggest_from_legacy(img, bx, by, legacy_dir)
        slots.append({
            "slot": slot, "color": c["color"], "file": rel,
            "suggested_name": sug["name"] if sug else "",
            "suggested_score": sug["score"] if sug else 0.0,
            "mark": "",
        })
    cand = {"source": os.path.basename(frame_path), "quest": None,
            "slots": slots}
    with open(os.path.join(quest_dir, "candidates.json"), "w",
              encoding="utf-8") as f:
        json.dump(cand, f, ensure_ascii=False, indent=2)
    return cand

def apply_fill(cand, fills):
    """fills: "slot=mark[,slot=mark...]"；mark=none | A | A:名字。"""
    for kv in fills.split(","):
        kv = kv.strip()
        if not kv:
            continue
        s, _, mark = kv.partition("=")
        slot = int(s.strip())
        for it in cand["slots"]:
            if it["slot"] == slot:
                it["mark"] = mark.strip()
    return cand


def apply_candidates(quest_dir, cand_path, fills=None):
    with open(cand_path, "r", encoding="utf-8-sig") as f:
        cand = json.load(f)
    if fills:
        apply_fill(cand, fills)
    quest = os.path.basename(os.path.abspath(quest_dir))
    emblems = []
    noem = []
    used_noem = set()
    token_used = {}      # color -> set(token)
    for it in cand["slots"]:
        mark = (it.get("mark") or "").strip()
        if not mark:
            continue
        color = it["color"]
        if color == "none":
            raise ValueError("slot%d 颜色未知，无法建档" % it["slot"])
        sample = os.path.join(quest_dir, it["file"])
        if not os.path.exists(sample):
            raise IOError("样本不存在: %s" % sample)
        img = load_frame(sample)
        if mark.lower() == "none":
            if color not in used_noem:
                used_noem.add(color)
                rel = QE.save_no_emblem_ref(quest_dir, color, img, 0, 0,
                                            window=(0, 0, img.shape[1],
                                                    img.shape[0]))
                noem.append({"color": color, "file": rel})
            continue
        token, _, name = mark.partition(":")
        token = token.strip().upper()
        name = (name or "").strip()
        if not token or not token.isalpha() or len(token) > 1:
            raise ValueError("slot%d token 非法: %r（应为 A/B/C…）" % (it["slot"],
                                                                     token))
        ts = token_used.setdefault(color, set())
        if token in ts:
            raise ValueError("颜色 %s 的 token 重复: %s" % (color, token))
        ts.add(token)
        rel = QE.save_template(quest_dir, "%s_%s" % (color, token), img, 0, 0,
                               window=(0, 0, img.shape[1], img.shape[0]))
        emblems.append({"id": token, "token": token, "color": color,
                        "name": name, "name3": name[:3] if name else "",
                        "file": rel})
    emblems.sort(key=lambda e: (e["color"], e["token"]))
    reg = {
        "quest": quest,
        "geometry": {"badge": list(QE.WINDOW),
                     "badges_abs": _badges(quest_dir)},
        "threshold": {"top1": 0.80, "margin": 0.05,
                      "badge_on_max": 0.42, "badge_off_min": 0.50,
                      "scales": [0.90, 0.95, 1.0, 1.05, 1.10]},
        "no_emblem_refs": noem,
        "emblems": emblems,
    }
    QE.save_registry(quest_dir, reg)
    return reg


def main():
    ap = argparse.ArgumentParser(description="本关纹章标定（P2 v3）")
    ap.add_argument("--frame", help="选卡帧 PNG（扫描阶段）")
    ap.add_argument("--quest", default=None, help="quest 名（目录名）")
    ap.add_argument("--out", default=None, help="quest 目录（默认 quests/<quest>）")
    ap.add_argument("--apply", default=None, help="candidates.json 路径（应用阶段）")
    ap.add_argument("--fill", default=None,
                    help='贴标 "1=A:二天道乐之刀,2=none,3=B:风神之子"')
    args = ap.parse_args()
    if args.out:
        quest_dir = args.out
    elif args.quest:
        quest_dir = os.path.join(QUEST_ROOT, args.quest)
    else:
        ap.error("需要 --quest 或 --out")
    if args.apply:
        reg = apply_candidates(quest_dir, args.apply, args.fill)
        print("applied: emblems=%d no_emblem_refs=%d -> %s"
              % (len(reg["emblems"]), len(reg["no_emblem_refs"]),
                 os.path.join(quest_dir, "emblems.json")))
        for e in reg["emblems"]:
            print("  %s %-4s %s" % (e["token"], e["color"], e["name"] or "—"))
        for r in reg["no_emblem_refs"]:
            print("  [noem] %s %s" % (r["color"], r["file"]))
        return
    if not args.frame:
        ap.error("扫描阶段需要 --frame")
    cand = scan_frame(args.frame, quest_dir)
    print("scanned %d slots -> %s" % (len(cand["slots"]),
                                      os.path.join(quest_dir, "candidates.json")))
    for it in cand["slots"]:
        sug = ("  提示:%s(%.2f)" % (it["suggested_name"], it["suggested_score"])
               if it["suggested_name"] else "  —")
        print("slot%d %-5s %s%s" % (it["slot"], it["color"], it["file"], sug))
    print("下一步：candidates.json 的 mark 填 none / A / B…（可 :名字），"
          "然后 --apply candidates.json")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
