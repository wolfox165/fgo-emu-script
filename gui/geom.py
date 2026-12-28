# -*- coding: utf-8 -*-
"""S2-B3：归一键位 + 设备档案（坐标的唯一换算层）。

## 为什么

`gui/keymap.json` 里的点击坐标一直是"1600x900 设备像素"写死的。它带来两个问题：

1. **换分辨率 = 全表重标**。哪怕同一台机器把模拟器调成 1280x720，150 多个坐标
   全部失效，而且失效得很安静（点空了不会报错，只会表现为"技能没放出来/卡没选上"）。
2. **数据与设备事实混在一起**。`keymap.json` 里既有"打哪个像素"，也有
   "设备现在多大"这种本不该由人肉维护的耦合。

B3 把坐标统一成 **0~1 归一化**（相对分辨率），运行时按 `device.json` 的当前分辨率
还原成像素。换算只发生在**这一个文件**里，调用方拿到的仍然是像素值（形状不变），
所以下游 30 多处 `km["attack"]["x"]` 一行都不用改。

## 设备档案 `gui/device.json`

```json
{
  "device_version": 1,
  "reference_resolution": [1600, 900],   // keymap 坐标的标定基准
  "resolution": [1600, 900],             // 当前游戏分辨率（换设备只改这里）
  "dpi": 240,
  "note": "..."
}
```

- `reference_resolution` 必须等于 `cv.json` 的 `resolution`（感知区域用同一套基准），
  `tests/test_geom.py` 会断言两者一致。
- `resolution` 改了以后：keymap 的归一化坐标自动按新分辨率还原；感知区域
  （cv.json）暂不缩放——那是 B4（模板按帧宽缩放）要做的下一块。

## 容错（很重要）

`keymap.json` 允许**新旧混排**：值全部 ≤1 视为归一化，>1 视为旧像素值
（按 `reference_resolution` 解释再缩放）。这样：

- 迁移是渐进/可回退的，手填一个 `1420` 不会变成"1420 × 1600"；
- 人类按老习惯填像素也不会炸（只是不再是推荐写法）。

## 哪些键是坐标

**显式声明**（`COORD_SCHEMA`），不靠"长得像坐标"去猜：

- 尺寸类（`resolution`、`np_slots.box`、`attack_box_tol`）**不是坐标**，不换算；
- `enemy_targets` 里 `note`/`default_target` 是字符串，跳过；
- 新增坐标键必须加进 schema，`tests/test_geom.py` 会扫 `keymap.json` 找"像坐标却
  没声明"的键（防漂移）。
"""
import copy
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEYMAP_PATH = os.path.join(ROOT, "gui", "keymap.json")
DEVICE_PATH = os.path.join(ROOT, "gui", "device.json")

#: 兜底设备档案（device.json 缺失/坏了时用；= 工程历史口径 1600x900）。
DEFAULT_DEVICE = {"device_version": 1,
                  "reference_resolution": [1600, 900],
                  "resolution": [1600, 900],
                  "dpi": 240}

#: 显式声明的坐标键（路径, 形状）。
#: pt=单个 (x,y)；pt_dict={"x","y",...其它字段保留}；pt_list=[(x,y)...]；
#: pt_map={name: (x,y)} / {name: 其它}（只转换像坐标的条目）。
COORD_SCHEMA = (
    ("attack", "pt_dict"),
    ("np_card", "pt_dict"),
    ("target", "pt_dict"),
    ("target_first", "pt_dict"),
    ("target_third", "pt_dict"),
    ("top_right", "pt_dict"),
    ("skill_keys", "pt_map"),
    # 2026-11-07 真机标定：御主技能（open=展开面板按钮，1/2/3=展开后三键）
    ("master_skills", "pt_map"),
    # 2026-11-08：「请选择对象」模态里三名己方从者的可点中心
    ("select_target.slots", "pt_map"),
    ("np_slots.slots", "pt_map"),
    ("card_slots_layout.cards", "pt_list"),
    ("card_slots_layout.badges", "pt_list"),
    ("enemy_targets", "pt_map"),
    # 2026-11-11 真机标定（S3-1 欠账补齐）：选卡界面「◀ 返回」按钮
    # （pt_dict：除 x/y 外还带 only_phase，其余字段原样保留）
    ("cancel", "pt_dict"),
    # 2026-11-11 真机标定：换人面板。master_skill 是技能号（不是坐标），
    # 所以只声明面板里真正的三组点：六张卡中心 / 「进行更替」/ 右上角 X。
    ("order_change.slots", "pt_map"),
    ("order_change.confirm", "pt"),
    ("order_change.close", "pt"),
    ("loop.bond_up_tap", "pt"),
    ("loop.overlay_probe_tap", "pt"),
    ("loop.repeat_start", "pt"),
    ("loop.team_start", "pt"),
    # 2026-11-07：地图上点关卡面板进助战（runner/ir_demo.py 用）
    ("loop.quest_panel_tap", "pt"),
    ("loop.support_refresh_btn", "pt"),
    ("loop.golden_apple", "pt"),
    ("loop.apple_confirm", "pt"),
    ("loop.refresh_confirm_tap", "pt"),
    ("loop.formation_restrict_close_tap", "pt"),
    ("loop.loot_next_tap", "pt"),
    ("loop.friend_request_end_tap", "pt"),
    ("loop.settlement_generic_taps", "pt_list"),
    ("loop.ap_items", "pt_map"),
)

#: 明确**不是**坐标的敏感键（尺寸/容差/版本号），供漂移测试对照。
NOT_COORDS = ("resolution", "attack_box_tol", "np_slots.box", "_note",
              "np_slots.gold_min", "np_slots.pale_min",
              "np_slots.pale_corr_min")

_CACHE = {}


# ---------------------------------------------------------------- 设备档案

def load_device(path=None, force=False):
    """读设备档案（缓存）；缺失/坏了 → DEFAULT_DEVICE（绝不抛）。"""
    path = path or DEVICE_PATH
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return dict(DEFAULT_DEVICE)
    hit = _CACHE.get(path)
    if hit is not None and not force and hit[0] == key:
        return hit[1]
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        ref = raw.get("reference_resolution") or DEFAULT_DEVICE[
            "reference_resolution"]
        res = raw.get("resolution") or ref
        dev = {"reference_resolution": (int(ref[0]), int(ref[1])),
               "resolution": (int(res[0]), int(res[1])),
               "dpi": raw.get("dpi"),
               "device_version": raw.get("device_version"),
               "note": raw.get("note")}
    except Exception:          # noqa: BLE001 - 设备档案坏了只能退回默认
        dev = dict(DEFAULT_DEVICE)
    _CACHE[path] = (key, dev)
    return dev


def ref_res(device=None):
    return tuple((device or load_device())["reference_resolution"])


def res(device=None):
    return tuple((device or load_device())["resolution"])


# ---------------------------------------------------------------- 换算

def _is_frac(v):
    return abs(float(v)) <= 1.0


def to_px_pt(value, resolution=None, reference=None):
    """一个点 → 像素 (x, y)。容错：≤1 视为归一化，>1 视为旧像素值。"""
    resolution = resolution or res()
    reference = reference or ref_res()
    x, y = float(value[0]), float(value[1])
    if _is_frac(x) and _is_frac(y):
        return (int(round(x * resolution[0])), int(round(y * resolution[1])))
    # 旧像素：先按基准分辨率归一化，再按当前分辨率还原（同分辨率=原值）
    return (int(round(x * resolution[0] / float(reference[0]))),
            int(round(y * resolution[1] / float(reference[1]))))


def to_frac_pt(value, reference=None):
    """一个点（像素）→ 归一化 (x, y)，保留 6 位（1600x900 可精确往返）。"""
    reference = reference or ref_res()
    return (round(float(value[0]) / reference[0], 6),
            round(float(value[1]) / reference[1], 6))


def _looks_like_pt(v):
    return (isinstance(v, (list, tuple)) and len(v) == 2
            and all(isinstance(i, (int, float)) and not isinstance(i, bool)
                    for i in v))


def resolve_value(kind, value, resolution=None, reference=None):
    """按形状把声明过的坐标值换成像素（形状不对 → 原样返回，绝不抛）。"""
    try:
        if kind == "pt":
            return (to_px_pt(value, resolution, reference)
                    if _looks_like_pt(value) else value)
        if kind == "pt_dict":
            if not isinstance(value, dict) or not _looks_like_pt(
                    [value.get("x"), value.get("y")]):
                return value
            out = dict(value)
            out["x"], out["y"] = to_px_pt((value["x"], value["y"]),
                                         resolution, reference)
            return out
        if kind == "pt_list":
            if not isinstance(value, list):
                return value
            return [to_px_pt(v, resolution, reference) if _looks_like_pt(v)
                    else v for v in value]
        if kind == "pt_map":
            if not isinstance(value, dict):
                return value
            return {k: (to_px_pt(v, resolution, reference)
                        if _looks_like_pt(v) else v)
                    for k, v in value.items()}
    except Exception:          # noqa: BLE001 - 一个坏条目不该炸整张表
        return value
    return value


def _get_path(d, path):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None, None
        cur = cur[part]
    return cur, path.rsplit(".", 1)[-1]


def _set_path(d, path, value):
    parts = path.split(".")
    cur = d
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = value


def resolve_keymap(km, resolution=None, reference=None):
    """keymap → **像素版** keymap（返回深拷贝，不改入参）。

    只转换 `COORD_SCHEMA` 里声明过的键；其它键（阈值/开关/备注）原样保留。
    """
    if not isinstance(km, dict):
        return {}
    resolution = resolution or res()
    reference = reference or ref_res()
    out = copy.deepcopy(km)
    for path, kind in COORD_SCHEMA:
        value, _leaf = _get_path(out, path)
        if value is None:
            continue
        _set_path(out, path, resolve_value(kind, value, resolution, reference))
    return out


def normalize_keymap(km, reference=None):
    """keymap（像素）→ 归一化版（迁移工具用；已归一化的值保持不变）。"""
    reference = reference or ref_res()
    out = copy.deepcopy(km)
    for path, kind in COORD_SCHEMA:
        value, _leaf = _get_path(out, path)
        if value is None:
            continue
        _set_path(out, path, _normalize_value(kind, value, reference))
    return out


def _normalize_value(kind, value, reference):
    def one(v):
        if not _looks_like_pt(v):
            return v
        if _is_frac(v[0]) and _is_frac(v[1]):
            return list(v)
        return list(to_frac_pt(v, reference))

    try:
        if kind == "pt":
            return one(value)
        if kind == "pt_dict":
            if not isinstance(value, dict):
                return value
            out = dict(value)
            pt = one([value.get("x"), value.get("y")])
            if _looks_like_pt(pt):
                out["x"], out["y"] = pt
            return out
        if kind == "pt_list":
            return [one(v) for v in value] if isinstance(value, list) else value
        if kind == "pt_map":
            return ({k: one(v) for k, v in value.items()}
                    if isinstance(value, dict) else value)
    except Exception:          # noqa: BLE001
        return value
    return value


# ---------------------------------------------------------------- 载入

def load_keymap(path=None, resolution=None):
    """读 keymap 并**解析成像素**（全工程唯一入口）。

    读失败 → {}（调用方各自兜底）。这里不抛：GUI 启动链与本函数绑定，
    一个坏 JSON 不该让程序起不来。
    """
    path = path or KEYMAP_PATH
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            km = json.load(f)
    except (OSError, ValueError):
        return {}
    return resolve_keymap(km, resolution=resolution)


def coord_paths():
    """已声明的坐标路径（测试/文档用）。"""
    return tuple(p for p, _k in COORD_SCHEMA)


def main(argv=None):
    """`python geom.py --normalize [--apply]`：把 keymap 的坐标改成 0~1。

    默认 dry-run：只打印"哪些键会变、变成什么"，不落盘。
    迁移后会用 `resolve_keymap()` 复算一遍，**逐键断言与迁移前的像素值完全一致**
    ——迁移只该改"存在形式"，不该改"生效值"，不一致就中止且不写。
    """
    import argparse
    import sys
    ap = argparse.ArgumentParser(description="keymap 坐标归一化")
    ap.add_argument("--normalize", action="store_true", help="生成归一化版本")
    ap.add_argument("--apply", action="store_true", help="真写（默认 dry-run）")
    ap.add_argument("--path", default=KEYMAP_PATH)
    args = ap.parse_args(argv)
    if not args.normalize:
        print("用法：python geom.py --normalize [--apply]")
        return 2
    with open(args.path, "r", encoding="utf-8-sig") as f:
        raw = json.load(f)
    before = resolve_keymap(raw)              # 迁移前：解析成像素
    after_raw = normalize_keymap(raw)         # 归一化版本
    after = resolve_keymap(after_raw)         # 迁移后：再解析成像素
    diffs = []
    for path, _kind in COORD_SCHEMA:
        v0, _ = _get_path(before, path)
        v1, _ = _get_path(after, path)
        if v0 != v1:
            diffs.append((path, v0, v1))
    changed = []
    for path, _kind in COORD_SCHEMA:
        a, _ = _get_path(raw, path)
        b, _ = _get_path(after_raw, path)
        if a != b:
            changed.append(path)
    print("坐标键 %d 个；需要改写的 %d 个：%s"
          % (len(COORD_SCHEMA), len(changed), ", ".join(changed)))
    if diffs:
        print("✗ 迁移前后像素值不一致（拒绝写）：")
        for path, v0, v1 in diffs[:10]:
            print("   %-32s %r -> %r" % (path, v0, v1))
        return 1
    print("✓ 迁移前后像素值逐键一致（%d 个坐标键全对）" % len(COORD_SCHEMA))
    if not args.apply:
        print("[dry-run] 加 --apply 真写")
        return 0
    with open(args.path, "w", encoding="utf-8", newline=chr(13) + chr(10)) as f:
        json.dump(after_raw, f, ensure_ascii=False, indent=2)
    print("已写入 %s" % args.path)
    return 0


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
