# -*- coding: utf-8 -*-
"""quest_config：关卡配置管理（2026-09-05；S2-B2 起改成"只存 diff"）。

背景（用户反馈）：GUI 只有两个固定关卡配置（U奥尔加玛丽 / 月光学姐杀狐2T），
新增关卡需手工删脚本重建。本模块提供：
- 每关 `quests/<name>/profile.json`：**只存与全局默认的差**（布局几何 / 宝具位 /
  np_template / 备注）；缺失时整份回退全局 `gui/keymap.json` 默认值。
- 兼容旧格式 `quest.json`：存在时照旧按"全量覆盖 keymap"读（只读，不再写）。
  `profile.json` 优先于 `quest.json`（两者同时存在时以后者为准并告警）。
- 关卡管理：新建 / 复制模板 / 重命名 / 删除（删除先移到 archive，不硬删）。

## 为什么改成 diff（S2-B2，2026-11-07）

2026-11-07 清点 7 个关卡：其中 **5 个 quest.json 与 keymap 默认值逐字节相同**
（纯复制品），另外 2 个各只有一处真实差异（娄希：np_template；诺亚：gold_min
2000）。全量副本的代价不是磁盘而是**改错地方**：调一次全局卡槽几何，7 个关卡
会继续用各自的旧副本，看起来"改了没生效"。

现在：`save_quest_config` 只写差异键；`load_quest_config` = keymap 默认 ⊕ profile。

profile.json schema（**只写需要的键**）:
  {
    "quest": "关名",
    "layout": {"cards": [[x,y]x5]},            // 只有与 keymap 不同的才写
    "np_slots": {"gold_min": 2000},            // 同上；slots/box 通常继承
    "np_template": {"slots": {"np3": "np3_tpl.png"}, "pad": 150, "min_score": 0.5},
    "note": "备注"
  }
  2026-09-14（P1-4）：`pale_min`/`pale_corr_min` 全链路透传——旧实现只带
  gold_min，新建/复制关卡会静默丢掉 pale 通道配置（骑冠诺亚假阳性修复所依赖）。
"""
import json
import os
import re
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEST_ROOT = os.path.join(ROOT, "quests")
KEYMAP = os.path.join(ROOT, "gui", "keymap.json")
#: 新格式（S2-B2）：只存与 keymap 默认的差异
PROFILE_NAME = "profile.json"
#: 旧格式（只读兼容）：全量快照，加载时整体覆盖 keymap 默认
QUEST_NAME = "quest.json"

#: 仅供日志显示：白名单前缀。★必须与 package/entry.py 的 MAP_PREFIXES 一致——
#  `tests/test_path_display.py` 会把 display_path() 与 entry._map_path() 的
#  结果**逐字节**钉在一起（任何一侧改了而另一侧没改，测试立刻红）。
_DISPLAY_PREFIXES = ("quests", "runner", "work", "archive", "anchors", "gui")


def display_path(p):
    """把数据路径显示成**实际落盘位置**（只影响日志文案，不做任何 IO）。

    背景（2026-09-21，用户实跑时暴露的"连带"问题）：
      exe 版工程常量是按 `<_MEIPASS>/…`（PyInstaller 临时解包目录）算出来的，
      真正落盘时由 `package/entry.py` 的 patch_paths 映射到 exe 同目录。旧日志
      直接打原串，于是出现
        `已保存: …\\_MEI0000523c2\\quests\\剑冠武藏\\plan.json`
        `已删除关卡 test → …\\_MEI…\\archive\\quest-deleted\\test-…`
        `已写入 …\\_MEI…\\quests\\剑冠武藏\\support_ref.json`
      这类**看着像"数据被丢进临时目录"**的行 —— 本轮那个真实 bug（路径映射只映射
      第一个参数）因此极难被肉眼发现：实测文件其实好好地落在 exe 旁边。现在日志
      口径与落盘口径统一，再出问题一眼就能看出来。

    实现刻意**镜像** `entry._map_path`（含 runner 下只有 out/ 是数据的例外），
    因此返回串与 entry 实际使用的路径逐字节相同；开发态（未冻结）恒等返回。
    """
    try:
        if not getattr(sys, "frozen", False) or not p or not isinstance(p, str):
            return p
        bundle = getattr(sys, "_MEIPASS", None)
        if not bundle:
            return p
        # HOME 由 entry.resolve_home() 发布（exe 同目录不可写时会降级到
        # %LOCALAPPDATA%\Emu-Script，故此值不能靠 dirname(sys.executable) 猜）
        home = os.environ.get("EMU_HOME_DIR") or \
            os.path.dirname(os.path.abspath(sys.executable))
        nb = os.path.normcase(os.path.normpath(bundle))
        nh = os.path.normcase(os.path.normpath(home))
        np_ = os.path.normcase(os.path.normpath(p))
        if not np_.startswith(nb):
            return p
        rest = np_[len(nb):].lstrip("\\/")
        if not rest:
            return p
        parts = rest.split(os.sep)
        top = parts[0].lower()
        if top == "runner":
            if len(parts) < 2 or parts[1].lower() != "out":
                return p                      # runner 下除 out/ 外是源码
        elif top not in _DISPLAY_PREFIXES:
            return p
        return nh + os.sep + rest
    except Exception:                         # noqa: BLE001 —— 显示绝不能影响主流程
        return p

# 注：旧常量 ARCHIVE 已于 2026-09-13 删除（delete_quest 按传入 root 推导归档目录，
# 模块级常量会把测试/其它 root 的文件归档进真工程目录——2026-09-05 已修，此处收尾）。

# quest.json 中禁止的空格/非法字符（Windows + GUI 显示一致性）
_NAME_RE = re.compile(r'^[^\s\\/:*?"<>|]+$')


def _atomic_json_write(path, obj):
    """C4（2026-09-07 第20轮）：JSON 原子写（tmp + os.replace）——防崩溃/
    断电时截断配置文件；同一卷内 os.replace 是原子的。"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_keymap_defaults():
    """全局 keymap.json → 关卡默认配置（layout + np_slots）。

    S2-B3：keymap 里坐标是 0~1 归一化，这里经 geom 解析成**像素**后
    再落到关卡默认值；否则关卡级布局会拿到 0.1125 这种分数。
    """
    import geom
    km = geom.load_keymap(KEYMAP)
    lay = km.get("card_slots_layout") or {}
    npc = km.get("np_slots") or {}
    return {
        "layout": {
            "cards": lay.get("cards") or [],
            "badges": lay.get("badges") or [],
        },
        "np_slots": {
            "slots": npc.get("slots") or {},
            "box": npc.get("box") or [90, 110],
            "gold_min": npc.get("gold_min") or 300,
            # 2026-09-14（P1-4）：pale 通道配置一并透传，别再丢
            "pale_min": npc.get("pale_min") or 6000,
            "pale_corr_min": npc.get("pale_corr_min") or 3000,
        },
    }


def quest_path(name, root=QUEST_ROOT):
    return os.path.join(root, name)


def list_quests(root=QUEST_ROOT):
    if not os.path.isdir(root):
        return []
    return sorted(d for d in os.listdir(root)
                  if os.path.isdir(os.path.join(root, d)))


def active_config_file(quest_dir):
    """当前生效的关卡配置文件（profile.json 优先；都没有 → None）。"""
    for name in (PROFILE_NAME, QUEST_NAME):
        p = os.path.join(quest_dir, name)
        if os.path.exists(p):
            return p
    return None


def load_quest_config(quest_dir):
    """关卡配置 = keymap 默认 ⊕ profile.json（旧格式 quest.json 亦然）。

    quest_dir 不存在 / 两个文件都没有 → 纯 keymap 默认。
    结果里的 `_source` 记录用了哪个文件（诊断用；save 不会写回）。
    """
    base = load_keymap_defaults()
    p = active_config_file(quest_dir) if quest_dir else None
    base["_source"] = os.path.basename(p) if p else None
    if p:
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
        if cfg.get("np_template") and isinstance(cfg["np_template"], dict):
            # 2026-11-07（B2）：np_template 也走单一入口。旧实现是 plan_runner
            # 自己再读一遍 quest.json，于是"关卡配置"有两个入口、两套解析。
            base["np_template"] = cfg["np_template"]
        lay = cfg.get("layout") or {}
        if isinstance(lay.get("cards"), list) and len(lay["cards"]) == 5:
            base["layout"]["cards"] = lay["cards"]
        if isinstance(lay.get("badges"), list) and len(lay["badges"]) == 5:
            base["layout"]["badges"] = lay["badges"]
        npc = cfg.get("np_slots") or {}
        if isinstance(npc.get("slots"), dict) and npc["slots"]:
            base["np_slots"]["slots"] = npc["slots"]
        if isinstance(npc.get("box"), list) and len(npc["box"]) == 2:
            base["np_slots"]["box"] = npc["box"]
        if npc.get("gold_min"):
            base["np_slots"]["gold_min"] = int(npc["gold_min"])
        # P1-4（2026-09-14）：pale_min / pale_corr_min 透传（旧实现只认 gold_min，
        # 新建/复制关卡会把 np 检测的 pale 通道配置丢掉）。
        if npc.get("pale_min"):
            base["np_slots"]["pale_min"] = int(npc["pale_min"])
        if npc.get("pale_corr_min"):
            base["np_slots"]["pale_corr_min"] = int(npc["pale_corr_min"])
        if cfg.get("note"):
            base["note"] = cfg["note"]
    return base


def diff_payload(cfg, defaults=None):
    """配置 → **只含差异**的 profile.json 内容（S2-B2 的核心）。"""
    defaults = defaults or load_keymap_defaults()
    out = {"quest": cfg.get("quest") or ""}
    lay = {}
    for k, v in (cfg.get("layout") or {}).items():
        if defaults["layout"].get(k) != v:
            lay[k] = v
    if lay:
        out["layout"] = lay
    npc = {}
    for k, v in (cfg.get("np_slots") or {}).items():
        if defaults["np_slots"].get(k) != v:
            npc[k] = v
    if npc:
        out["np_slots"] = npc
    if cfg.get("np_template"):
        out["np_template"] = cfg["np_template"]
    if cfg.get("note"):
        out["note"] = cfg["note"]
    return out


def save_quest_config(quest_dir, cfg, drop_legacy=True):
    """写 profile.json（**只写与 keymap 默认不同的键**）。

    `drop_legacy=True`：写完删掉旧的 quest.json——它此时只是同一份配置的全量
    副本，留着会让"改哪份生效"再次变糊（B2 的起因）。返回写出的 dict。
    """
    os.makedirs(quest_dir, exist_ok=True)
    out = diff_payload(cfg)
    # quest 名以目录名为准（cfg 里的 quest 字段可能是旧名）
    out["quest"] = os.path.basename(os.path.abspath(quest_dir))
    _atomic_json_write(os.path.join(quest_dir, PROFILE_NAME), out)
    legacy = os.path.join(quest_dir, QUEST_NAME)
    if drop_legacy and os.path.exists(legacy):
        try:
            os.remove(legacy)
        except OSError:
            pass
    return out


def default_plan(name):
    """**legacy** 新关默认计划骨架（与 app2.on_quest_selected 生成的一致）。

    2026-12-04 起只给 `with_dsl=False` 用：新关默认直接建 DSL，
    不再写 `plan.json`（legacy 与 DSL 同时存在会触发 `plan_equivalence`
    的等价性比对，而新关没有可比的旧计划）。
    """
    return {"plan_version": 1, "quest": name,
            "record_store": "record_store", "sequence": [],
            "loop": {"count": 3, "interval_s": 12}}


#: 新建关卡是否直接建 `battle.dsl.json`（2026-12-04，用户要求）。
#:
#: 背景：旧实现只写 legacy `plan.json`，而 `gui/app2.py::_sync_dsl_buttons()`
#: 用 `DM.has_dsl()` 决定按钮组——于是新建出来的关卡 `dsl_mode=False`，
#: 「技能…/出卡槽…/回合动作…/模板…」**全是灰的**，用户唯一的出路是
#: 「导入 record」，因为 legacy 的 `sequence` 只有 `record` 与 `cards` 两种步骤，
#: 从者技能与御主技能**根本没有位置可写**。
#: 打开这个开关后：新关一建出来就是 DSL 模式，技能走 `skills/` 模板
#: （`use_servant_skill` / `use_master_skill` 都在模板里编辑），
#: 导入 record 从"唯一出路"退回"可选素材来源"。
WITH_DSL_DEFAULT = True


def _dsl_model():
    """延迟 import `gui/dsl_model.py`。

    它自己要插 `ROOT/runner` 的 sys.path，且 import 链会拉到 `dsl`/`templates`；
    放在函数里能保证 `quest_config` 的单测（不装 numpy/cv2）也能只测纯逻辑。
    """
    gp = os.path.join(ROOT, "gui")
    if gp not in sys.path:
        sys.path.insert(0, gp)
    import dsl_model
    return dsl_model


def write_dsl_skeleton(qd, name, note=""):
    """在 `qd` 里写最小可编译的 `battle.dsl.json` + `plan.ir.json`。

    返回 DSL dict。失败抛异常（调用方自己决定是回退还是报错）——
    **不静默降级**：新建关卡少了 DSL 会退回"按钮全灰"的老坑。
    """
    DM = _dsl_model()
    d = DM.skeleton(name, turns=1)
    if note:
        d["note"] = note
    DM.save(qd, d)
    DM.write_ir(qd, d)
    return d


def _rename_in_dsl(qd, new_name):
    """把 `<qd>/battle.dsl.json` 的 `quest` 改名并重编译 `plan.ir.json`。

    返回 True/False。**不抛**：改名/复制的主体动作已经成功了，不该因为
    DSL 里那个展示用的名字而让调用方以为整体失败。
    """
    dsl_p = os.path.join(qd, _dsl_model().DSL_NAME)
    if not os.path.exists(dsl_p):
        return False
    try:
        DM = _dsl_model()
        d = DM.load(qd)
        if d is None:
            return False
        d["quest"] = new_name
        DM.save(qd, d)
        DM.write_ir(qd, d)
        return True
    except Exception:                     # noqa: BLE001 —— 改名不该被 IR 拖死
        return False


def create_quest(name, root=QUEST_ROOT, note="", with_dsl=WITH_DSL_DEFAULT):
    """新建关卡目录：profile.json（默认几何）+ record_store/ + 计划骨架。

    `with_dsl=True`（默认）：写 `battle.dsl.json` + `plan.ir.json`，**不写**
    legacy `plan.json` —— 新关即为 DSL 关卡，GUI 的技能/模板/回合动作编辑器
    立即可用（见 `WITH_DSL_DEFAULT` 的说明）。
    `with_dsl=False`：老行为，只写 legacy `plan.json`（给测试与外部脚本用）。

    命名校验（禁空格/非法字符/已存在）。返回 quest_dir。
    """
    name = (name or "").strip()
    if not name:
        raise ValueError("关卡名不能为空")
    if not _NAME_RE.match(name):
        raise ValueError("关卡名含非法字符（禁空格与 \\/:*?\"<>|）：%r" % name)
    if name in ("archive", "temp", "work"):
        raise ValueError("保留名不可用：%r" % name)
    qd = quest_path(name, root)
    if os.path.exists(qd):
        raise ValueError("关卡已存在：%s" % name)
    os.makedirs(os.path.join(qd, "record_store"), exist_ok=True)
    # 新关默认 = 全部继承 keymap（profile.json 里只剩 quest 名 + 可选备注）
    save_quest_config(qd, {"note": note})
    if with_dsl:
        write_dsl_skeleton(qd, name, note=note)
    else:
        _atomic_json_write(os.path.join(qd, "plan.json"), default_plan(name))
    return qd


def rename_quest(old, new, root=QUEST_ROOT):
    old = (old or "").strip()
    new = (new or "").strip()
    if not _NAME_RE.match(new):
        raise ValueError("新名含非法字符（禁空格与 \\/:*?\"<>|）：%r" % new)
    src, dst = quest_path(old, root), quest_path(new, root)
    if not os.path.isdir(src):
        raise ValueError("关卡不存在：%s" % old)
    if os.path.exists(dst):
        raise ValueError("目标已存在：%s" % new)
    os.rename(src, dst)
    # 同步计划与注册表内的 quest 名
    p = os.path.join(dst, "plan.json")
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                plan = json.load(f)
            plan["quest"] = new
            _atomic_json_write(p, plan)
        except Exception:
            pass
    e = os.path.join(dst, "emblems.json")
    if os.path.exists(e):
        try:
            with open(e, "r", encoding="utf-8-sig") as f:
                reg = json.load(f)
            reg["quest"] = new
            _atomic_json_write(e, reg)
        except Exception:
            pass
    # C11：同步 candidates.json 的 quest 字段（标定候选与关卡一致）
    cj = os.path.join(dst, "candidates.json")
    if os.path.exists(cj):
        try:
            with open(cj, "r", encoding="utf-8-sig") as f:
                cand = json.load(f)
            cand["quest"] = new
            _atomic_json_write(cj, cand)
        except Exception:
            pass
    # 2026-12-04：DSL 关卡的 `quest` 名也要跟着改，并重编译 IR
    # （旧实现只改 plan.json/emblems.json/candidates.json，DSL 关卡改名后
    #  `battle.dsl.json` 里还是旧名，`plan.ir.json` 也跟着过期）。
    _rename_in_dsl(dst, new)
    return dst


def duplicate_quest(src, dst_new, root=QUEST_ROOT, copy_records=False):
    """复制关卡模板（2026-09-13 修 #15）：复制**除记录以外的全部关卡级资源**
    ——quest.json（关卡几何/宝具位/np_template）、np 模板 PNG、emblems/noem/
    samples、candidates.json、emblems.json、plan.json；record_store 默认不复制
    （避免把旧关记录误带），copy_records=True 才带。

    背景（审查）：旧实现显式跳过 `quest.json`（注释"已由 create_quest 写默认"），
    但 quest.json 正是"本关布局/宝具位/np 模板"的载体——复制关卡即静默丢失关卡
    几何（与 docstring/GUI 提示"复制当前关卡为模板"矛盾）；娄希关的 np3_tpl.png
    也不在旧复制清单里。现在改为"白名单外一律复制"，新增关卡级资源自动跟随。"""
    src_dir = quest_path(src, root)
    if not os.path.isdir(src_dir):
        raise ValueError("关卡不存在：%s" % src)
    # 2026-12-04：目标关是否建 DSL 骨架，要跟**源关**一致。
    #   · 源关是 DSL 关 → 复制后仍是 DSL（骨架随即被源文件覆盖，但至少
    #     中途不会出现"有 profile 没计划"的空壳）；
    #   · 源关是 legacy 关 → 复制出来必须还是 legacy，不能凭空多一份
    #     `battle.dsl.json`（`plan_equivalence` 会把它当迁移对象去比对，
    #     而那份骨架根本不是源计划的忠实翻译）。
    dsl_name = _dsl_model().DSL_NAME
    src_has_dsl = os.path.exists(os.path.join(src_dir, dsl_name))
    dst_dir = create_quest(dst_new, root,
                           note="复制自 %s" % src,
                           with_dsl=src_has_dsl)
    # 先复制的键（需重写 quest 名）：plan.json / emblems.json / candidates.json
    # 2026-12-04 追加 `battle.dsl.json`：DSL 里也有 `quest` 字段，旧实现原样
    # 复制导致副本的 `battle.dsl.json` 仍写着源关名（已实测）。
    # `plan.ir.json` 不进这个集合——它由 `_rename_in_dsl()` 末尾重编译生成。
    rewrite = {"plan.json", "emblems.json", "candidates.json", dsl_name}
    for item in sorted(os.listdir(src_dir)):
        sp = os.path.join(src_dir, item)
        if item == "record_store" and not copy_records:
            continue
        if item in rewrite:
            continue        # 下面统一复制并改写 quest 字段
        dst = os.path.join(dst_dir, item)
        if os.path.isdir(sp):
            shutil.copytree(sp, dst, dirs_exist_ok=True)
        elif os.path.isfile(sp):
            shutil.copy2(sp, dst)
    # 复制需改写的三个文件（不存在则保持 create_quest 的默认）
    for item in sorted(rewrite):
        sp = os.path.join(src_dir, item)
        if os.path.isfile(sp):
            shutil.copy2(sp, os.path.join(dst_dir, item))
    # 同步注册表里的 quest 名
    e = os.path.join(dst_dir, "emblems.json")
    if os.path.exists(e):
        try:
            with open(e, "r", encoding="utf-8-sig") as f:
                reg = json.load(f)
            reg["quest"] = dst_new
            _atomic_json_write(e, reg)
        except Exception:
            pass
    # C11：同步 candidates.json 的 quest 字段
    cj = os.path.join(dst_dir, "candidates.json")
    if os.path.exists(cj):
        try:
            with open(cj, "r", encoding="utf-8-sig") as f:
                cand = json.load(f)
            cand["quest"] = dst_new
            _atomic_json_write(cj, cand)
        except Exception:
            pass
    # 同步计划 quest 字段
    p = os.path.join(dst_dir, "plan.json")
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                plan = json.load(f)
            plan["quest"] = dst_new
            _atomic_json_write(p, plan)
        except Exception:
            pass
    # 2026-12-04：DSL 副本的 `quest` 改名 + 重编译 IR
    _rename_in_dsl(dst_dir, dst_new)
    return dst_dir


#: 墓碑（2026-11-16）：删过的关卡记一笔，`package/entry.py::seed_data()` 看到就
#: **不再从包内补回**。没有它的话，包内自带的关卡"删了下次启动必然回来"——用户
#: 2026-11-16 实测确认过这个缺陷（`大空洞` 删除后被 seed 复活）。
#: 位置与 archive 同级：`<root>/../data/deleted_quests.json`（打包态即 exe 旁
#: `data/deleted_quests.json`），和 `.seed.json` 放在一起。
DELETED_NAME = "deleted_quests.json"


def deleted_file(root=QUEST_ROOT):
    """墓碑文件路径。root 可传（测试用临时根，保证互不干扰）。"""
    return os.path.normpath(os.path.join(root, "..", "data", DELETED_NAME))


def load_deleted(root=QUEST_ROOT):
    """读墓碑；文件不存在/损坏/形状不对都当空表。

    故意不抛异常：墓碑只是"别补回来"的提示，坏了最多退化成旧行为，
    绝不该让程序起不来。
    """
    try:
        with open(deleted_file(root), "r", encoding="utf-8") as f:
            rec = json.load(f)
    except Exception:
        return {"version": 1, "quests": {}}
    q = rec.get("quests") if isinstance(rec, dict) else None
    return {"version": 1, "quests": q if isinstance(q, dict) else {}}


def _save_deleted(rec, root=QUEST_ROOT):
    p = deleted_file(root)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _atomic_json_write(p, rec)


def deleted_names(root=QUEST_ROOT):
    """已删关卡名（排序），给 GUI 的「恢复已删关卡」用。"""
    return sorted(load_deleted(root)["quests"])


def is_deleted(name, root=QUEST_ROOT):
    return name in load_deleted(root)["quests"]


def mark_deleted(name, archive=None, root=QUEST_ROOT):
    """登记墓碑。`archive`=归档目录（可恢复），None 表示硬删、不可恢复。"""
    rec = load_deleted(root)
    rec["quests"][name] = {
        "deleted_utc": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "archive_path": archive,
    }
    _save_deleted(rec, root)
    return rec["quests"][name]


def unmark_deleted(name, root=QUEST_ROOT):
    """清墓碑（恢复成功后调用）。返回是否真的删掉了一条。"""
    rec = load_deleted(root)
    if name not in rec["quests"]:
        return False
    del rec["quests"][name]
    _save_deleted(rec, root)
    return True


def restore_quest(name, root=QUEST_ROOT):
    """把已删关卡从归档搬回来并清墓碑。返回落点目录。

    只认墓碑里记的 `archive_path`：如果归档被手动挪走了，就明确报错，
    不猜、不扫全盘（猜错会把别的关卡的副本搬进来）。
    """
    ent = load_deleted(root)["quests"].get(name)
    if not ent:
        raise ValueError("没有「%s」的删除记录" % name)
    dst = quest_path(name, root)
    if os.path.exists(dst):
        raise ValueError("关卡「%s」已经存在，先改名再恢复" % name)
    src = ent.get("archive_path")
    if not src or not os.path.isdir(src):
        raise ValueError("归档目录不在了：%s" % (src or "（墓碑里没记）"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    unmark_deleted(name, root)
    return dst


def delete_quest(name, root=QUEST_ROOT, to_archive=True):
    """删除关卡：默认移入归档目录（可恢复），不硬删。返回归档路径。

    归档目录 = <root>/../archive/quest-deleted（root=quests 时即工程
    archive/quest-deleted；测试根隔离，2026-09-05 修复：旧版用模块级
    ARCHIVE 常量，测试/其他 root 会把文件归档进真工程目录）。

    ★2026-11-16：删除**同时写墓碑**（见 `mark_deleted`）。少了这一步，
    包内自带的关卡下次启动会被 `seed_data()` 从包内补回来。
    """
    qd = quest_path(name, root)
    if not os.path.isdir(qd):
        raise ValueError("关卡不存在：%s" % name)
    if to_archive:
        ts = time.strftime("%Y%m%d_%H%M%S")
        arch_root = os.path.normpath(os.path.join(root, "..", "archive",
                                                  "quest-deleted"))
        dst = os.path.join(arch_root, "%s-%s" % (name, ts))
        os.makedirs(arch_root, exist_ok=True)
        shutil.move(qd, dst)
        mark_deleted(name, dst, root)
        return dst
    shutil.rmtree(qd, ignore_errors=True)
    mark_deleted(name, None, root)
    return None


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("quests:", list_quests())
