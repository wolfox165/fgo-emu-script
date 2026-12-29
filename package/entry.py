# -*- coding: utf-8 -*-
"""Emu-Script 单 exe 发行版 · 引导入口（package/entry.py）。

★ 本文件是**新增的打包入口**，不属于工程源码：不改动 `gui/`、`runner/` 任何既有文件。

职责（按 RELEASE_PORTABLE_EXE_PLAN_V2 §2）：
  1. 解析两个根：
       BUNDLE = sys._MEIPASS（只读快照：源码 + 默认模板/关卡）
       HOME   = exe 所在目录（可写；不可写 → %LOCALAPPDATA%\\Emu-Script）
  2. sys.path 只放包内三条（根/runner/gui），并删掉指向 exe 目录的 sys.path[0]
     → 保证"源码只从包内来"（版本冻结语义：用户在 exe 旁放 .py 也不生效）。
  3. 指纹式 seed：把 BUNDLE 的默认数据补齐到 HOME；**用户改过的文件永不覆盖**。
  4. 路径映射：把落到 BUNDLE 的**数据路径**改写到 HOME（白名单 6 条前缀）；
     源码目录不映射（不影响 import）。
  5. stdout/stderr 接管到 bootstrap.log（--noconsole 下 sys.stdout 为 None）。
  6. 启动自检断言：关键模板 / keymap 关键键 / adb / 数据根可写 → 失败**拒绝启动**。
     （依据 LESSONS §47：通用兜底若因模板缺失而静默退化，可能"主动做错事"，
       例如把『是否发送好友申请?』点成『申请好友』——故必须拒绝启动而不是降级。）
  7. 单实例：防两个进程同时向游戏注入点击。
  8. 顶层异常 → traceback 落盘 + 弹窗指路。
最后：`from app2 import main; main()`。
"""
import hashlib
import json
import os
import socket
import sys
import time
import traceback

# ---------------------------------------------------------------- 0. 环境判定
FROZEN = bool(getattr(sys, "frozen", False))
#: 工程源码/默认数据的只读根
BUNDLE = (getattr(sys, "_MEIPASS", None)
          or os.path.dirname(os.path.abspath(__file__))) if FROZEN else \
         os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#: 本文件的"包内"目录（package/）；非冻结时=工程根/package
_HERE = os.path.dirname(os.path.abspath(__file__))
#: 可写数据根：exe 所在目录（开发/未冻结时=工程根，行为与现状一致）
_HOME_CANDIDATE = (os.path.dirname(os.path.abspath(sys.executable)) if FROZEN
                   else os.path.dirname(_HERE))
HOME = _HOME_CANDIDATE
#: 数据根是否发生了降级（不可写 → %LOCALAPPDATA%）
HOME_FALLBACK = False

#: seed 数据的**布局版本**，不是程序版本 —— 它只在 `data/.seed.json` 里留个印记，
#: 不参与任何覆盖判断（seed 逐文件比 SHA256，`migrate_config` 逐键比存在性）。
#: ★原注释写"与 VERSION 同步（构建期校验）"是**错的**：全仓库没有任何地方校验它，
#:   v1.27.3→v1.28.4 三次升版也都没动过它。只有 `SEED_DIRS` 布局变了才该改这个值。
SEED_VERSION = "1.27.3"
#: ★2026-11-14：`skills` 是**工程根下的顶层模板目录**（`runner/templates.py`
#:   里 `DEFAULT_DIRS = ("skills",)`），DSL 里 `turns[].skills` 引用的名字全从这里找。
#:   之前漏了它 → 打包态任何带模板的 DSL 都编译失败（`dsl_unknown_skill`）。
SEED_DIRS = ("quests", "skills", "anchors", "gui", "example")
#: 数据路径的映射前缀（只映射"数据"，绝不映射源码目录）
#: ★2026-11-16 加入 `data`（坑 #46）：墓碑文件是 `quests/../data/deleted_quests.json`，
#:   `..` 一步走出了 `quests` 前缀，于是 `data` 不在名单里时 **不会映射** →
#:   打包态墓碑被写进 `_MEIPASS/data/`，进程退出即随临时目录消失。
#:   用户现场（v2.0.5，15:24:33）：GUI 删了「大空洞」，归档正常落在
#:   `HOME/archive/quest-deleted/大空洞-20261116_152433`，可 `HOME/data/` 里
#:   没有 `deleted_quests.json` → 下次启动 seed 又把 13 个文件补回来。
#:   为什么 `archive` 没踩到：它是**独立前缀**（`quests/../archive` 的 top 段仍是
#:   `archive`，在名单里）；`data` 同理，之前只是漏登记。
MAP_PREFIXES = ("quests", "skills", "runner", "work", "archive", "anchors",
                "gui", "data")
#: runner 下只有 out 是数据目录；其余是源码
RUNNER_DATA_SUBDIR = "out"
#: 单实例锁端口（可用 EMU_SINGLETON_PORT 覆盖：自动化冒烟要与真实实例并存）
SINGLETON_PORT = int(os.environ.get("EMU_SINGLETON_PORT") or 51_234)

_log_fh = None
_lock_sock = None
#: 原始 os.path.abspath（patch_paths 之后内部计算必须用它，否则自递归）
_real_abspath = os.path.abspath
#: 重入守卫：_map_path 执行期间禁止再次进入映射
#  （stdlib 的 ntpath.relpath/abspath 等内部会调用全局 os.path.abspath，
#    若不设守卫就会被我们自己的映射函数递归触发 → RecursionError）
_in_map = False
#: patch 期间算好的归一化前缀与长度（避免每次调用重算、也避免调用被 patch 的函数）
_PRE = {}
_REQUIRED_TEMPLATES = (
    "anchors/attack_disc.png",
    "anchors/victory_screen.png",
    "anchors/defeat_screen.png",
    "anchors/result_banner.png",
    "anchors/ap_recover.png",
    "anchors/ap_name_gold.png",
    "anchors/ap_name_silver.png",
    "anchors/ap_name_copper.png",
    "anchors/ap_name_bronze.png",
    "anchors/loot_page_title.png",
    "anchors/formation_restrict_title.png",
    "anchors/sort_dialog_title.png",
    "anchors/friend_request_title.png",
    "anchors/bond_up_banner.png",
    "anchors/bond_up_title.png",
    "anchors/loop_repeat_btn.png",
    "anchors/refresh_confirm_btn.png",
    "anchors/support_refresh_btn.png",
    "anchors/target_dialog.png",
    "anchors/status_popup.png",
    "gui/keymap.json",
    "gui/card_refs/chaldea/codes.json",
)
_REQUIRED_KEYMAP_KEYS = (
    ("loop", "settlement_generic_taps"),
    ("loop", "friend_request_end_tap"),
    ("loop", "loot_next_tap"),
    ("loop", "formation_restrict_close_tap"),
    ("loop", "repeat_start"),
    ("loop", "team_start"),
)


def _ts():
    return time.strftime("%Y%m%d_%H%M%S")


def log(msg):
    """启动期日志：写 bootstrap.log，并尽量回显（冻结且无控制台时不报错）。"""
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    if _log_fh is not None:
        try:
            _log_fh.write(line + "\n")
            _log_fh.flush()
        except Exception:
            pass
    try:
        if sys.stderr is not None:
            sys.stderr.write(line + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------- 1. 可写根
def _dir_writable(p):
    try:
        os.makedirs(p, exist_ok=True)
        probe = os.path.join(p, "_w_probe.tmp")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except Exception:
        return False


def resolve_home():
    """确定可写数据根；exe 同目录不可写时降级到 %LOCALAPPDATA%。"""
    global HOME, HOME_FALLBACK
    if not FROZEN:
        return HOME                     # 开发态：工程根（与现状一致）
    if _dir_writable(_HOME_CANDIDATE):
        HOME = _HOME_CANDIDATE
    else:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        HOME = os.path.join(base, "Emu-Script")
        HOME_FALLBACK = True
        os.makedirs(HOME, exist_ok=True)
    # 2026-09-21：把数据根发布给 GUI（gui/quest_config.display_path 用它把日志里的
    # `<_MEIPASS>/…` 还原成真实落盘位置）。走环境变量而非 import：exe 里 entry.py 是
    # `__main__`，GUI 侧 `import entry` 会 ModuleNotFoundError（它不在 sys.path 上）。
    # 与既有 LDPLAYER_ADB/LDPLAYER_SERIAL 的传递方式同源。
    os.environ["EMU_HOME_DIR"] = HOME
    return HOME


# ---------------------------------------------------------------- 2. 日志接管
def setup_io():
    """stdout/stderr → HOME/runner/out/bootstrap.log（--noconsole 下两者为 None）。"""
    global _log_fh
    outdir = os.path.join(HOME, "runner", "out")
    try:
        os.makedirs(outdir, exist_ok=True)
        _log_fh = open(os.path.join(outdir, "bootstrap.log"), "a", encoding="utf-8")
    except Exception:
        _log_fh = None
    # Windows GUI 子系统下 sys.stdout/stderr 可能为 None：换成文件对象，避免 print() 崩
    if sys.stdout is None or sys.stderr is None:
        sink = _log_fh
        if sink is None:
            try:
                sink = open(os.devnull, "w", encoding="utf-8")
            except Exception:
                sink = None
        if sink is not None:
            if sys.stdout is None:
                sys.stdout = sink
            if sys.stderr is None:
                sys.stderr = sink
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# ---------------------------------------------------------------- 3. 路径映射
def _norm_abs(p):
    return os.path.normcase(os.path.normpath(_real_abspath(p)))


def _map_path(path):
    """BUNDLE 数据路径 → HOME 数据路径；其余原样返回。

    只映射白名单前缀：
      quests / work / archive / anchors / gui            → HOME/<同名>
      runner/out（含 runner\\out\\...）                  → HOME/runner/out/...
      runner 的其余内容（源码）与任何相对路径           → 原样

    实现约束（★踩坑记录，2026-09-18）：
      · 本函数内部**不得**调用任何被 patch 的东西，也不得调用
        `os.path.relpath`（其内部会调用全局 `os.path.abspath`）——
        因此用"归一化绝对路径 + 字符串切片"求相对部分；
      · 全程由 `_in_map` 重入守卫保护，即使被 stdlib 间接回调也直接放行。
    """
    global _in_map
    if not path or _in_map or not _PRE:
        return path
    try:
        p = os.fspath(path)
    except TypeError:
        return path
    if not isinstance(p, str) or not os.path.isabs(p):
        return path
    _in_map = True
    try:
        np_ = os.path.normcase(os.path.normpath(p))
        nb, nh = _PRE["bundle"], _PRE["home"]
        if not np_.startswith(nb):
            return path
        rest = np_[len(nb):].lstrip("\\/")
        if not rest:
            return path
        parts = rest.split(os.sep)
        top = parts[0].lower()
        if top == "runner":
            if len(parts) >= 2 and parts[1].lower() == RUNNER_DATA_SUBDIR:
                return nh + os.sep + rest
            return path                      # runner/*.py 等源码：不映射
        if top in MAP_PREFIXES:
            return nh + os.sep + rest
        return path
    finally:
        _in_map = False


def _is_write_mode(mode):
    return any(c in mode for c in "wax+")


# --------------------------------------------------- 3.1 路径包装器（可单测）
# 提到模块级（2026-09-21 A2）：patch_paths 只在**冻结态**生效，单测拿不到包装器；
# 提出来后测试可直接用 `entry._PRE = {...}` + `entry.wrap2(fn)` 复现 exe 行为。
def wrap1(fn):
    """单路径参数包装（mkdir/stat/listdir/remove/rmtree/os.walk…）。"""
    def inner(path, *a, **kw):
        return fn(_map_path(path), *a, **kw)
    return inner


def wrap2(fn):
    """双路径参数包装（src, dst）——**两个位置参数都必须映射**。

    ★2026-09-21 修（Bug：exe 版「导入 record」/「新建关卡」报
      FileNotFoundError(2, '系统找不到指定的路径。')）：
      旧实现用 `wrap1` 去包 `os.rename` / `os.replace` 与
      `shutil.copy/copy2/copyfile/copytree/move`，而 wrap1 只映射**第一个**
      参数，目的地仍是 `<BUNDLE>/<...>`（PyInstaller 的 _MEIPASS 临时解包目录）：
        · 对"运行时新建的关卡"，该目录在安装包里并不存在 → `os.replace`
          抛 WinError 3（Python 映射为 errno 2）→ quest.json / plan.json /
          record_store 段库 JSON 全部写不下去。现场崩溃见
          `package/dist/runner/out/_crash_main_20260921_133947.log`
          （src=HOME\...json.tmp → dst=...\_MEI000030382\...json），
          残留物 `quests/剑冠武藏/quest.json.tmp`、
          `quests/剑冠武藏/record_store/剑冠剑r五宝.json.tmp`。
        · 对"包内已有的关卡"，目的地存在 → 替换会成功，但文件被搬进
          _MEIPASS，退出后随临时目录一起消失（**静默丢数据**：界面当下能用，
          重启后段库/配置不见了）。
    """
    def inner(src, dst, *a, **kw):
        return fn(_map_path(src), _map_path(dst), *a, **kw)
    return inner


def patch_paths():
    """在"导入工程模块之后"调用：把数据路径改写到 HOME。

    为什么放在导入之后：工程模块用 `os.path.dirname(os.path.abspath(__file__))`
    计算 sys.path 与模块级常量；若提前改写，sys.path 会指向 HOME（源码就从包外来了）。
    实测工程在**导入期零写盘**（Adb 仅在实例化时 makedirs），故此顺序安全。

    幂等：重复调用不会叠加包装。
    """
    global _PRE
    import builtins
    import shutil

    if _PRE:                                   # 已 patch 过
        return
    _PRE = {"bundle": _norm_abs(BUNDLE), "home": _norm_abs(HOME)}
    if not FROZEN:
        # 开发态（直接跑源码）：映射恒等 → 完全不动 os/shutil，
        # 保证开发态行为与现状**逐字节一致**（映射逻辑只在真发行版生效）。
        log("非冻结态 → 跳过路径映射（开发行为不变）")
        return
    real_abspath = _real_abspath

    def abspath(path):
        if _in_map:
            return real_abspath(path)
        return real_abspath(_map_path(path))

    os.path.abspath = abspath

    # 只包装"接收路径的叶子函数"；makedirs 内部走 mkdir（已包装），故不重复包装
    for name in ("mkdir", "stat", "lstat", "listdir", "scandir",
                 "remove", "unlink", "rmdir"):
        fn = getattr(os, name, None)
        if fn is not None:
            setattr(os, name, wrap1(fn))
    # src/dst 双参数：**两个都要映射**（2026-09-21 修；见 wrap2 docstring）
    for name in ("rename", "replace"):
        fn = getattr(os, name, None)
        if fn is not None:
            setattr(os, name, wrap2(fn))
    os.walk = wrap1(os.walk)

    real_open = builtins.open

    def open_(file, mode="r", *a, **kw):
        """数据路径统一映射到 HOME。

        ★踩坑（2026-09-18）：早期只映射**写模式**，结果"截图写到 HOME ✔、
        随后用同一路径**读**回时未映射 → 仍找 <_MEIPASS> → FileNotFoundError"
        （日志形如 `OPEN-FAIL mode=rb`）。读写必须走同一映射；
        若 HOME 侧确实没有（未 seed 到的东西），回退到包内只读副本。
        """
        mapped = _map_path(file) if isinstance(file, str) else file
        try:
            return real_open(mapped, mode, *a, **kw)
        except FileNotFoundError:
            if mapped != file:
                return real_open(file, mode, *a, **kw)     # 回退包内
            raise

    builtins.open = open_
    # src/dst 双参数（见 wrap2；copy/copy2/copyfile 的参数名就是 src/dst，
    # copytree(src, dst, dirs_exist_ok=…)、move(src, dst) 同构）；rmtree 单参数
    for name in ("copy", "copy2", "copyfile", "copytree", "move"):
        fn = getattr(shutil, name, None)
        if fn is not None:
            shutil.__dict__[name] = wrap2(fn)
    fn = getattr(shutil, "rmtree", None)
    if fn is not None:
        shutil.__dict__["rmtree"] = wrap1(fn)
    log("路径映射已启用：BUNDLE=%s → HOME=%s（前缀 %s）"
        % (BUNDLE, HOME, ",".join(MAP_PREFIXES)))


# ---------------------------------------------------------------- 4. seed
def _sha256_file(p, limit=None):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_bundle_manifest():
    """读构建期生成的包内清单（相对路径 → sha256）。缺失则返回 None（回退现算）。"""
    for cand in (os.path.join(BUNDLE, "package", "assets_manifest.json"),
                 os.path.join(BUNDLE, "assets_manifest.json")):
        try:
            with open(cand, "r", encoding="utf-8") as f:
                return json.load(f).get("files") or None
        except Exception:
            continue
    return None


def _iter_bundle_files():
    """包内数据文件（相对路径, 绝对路径）。

    ★口径必须落在 `_MEIPASS` 下**真实存在的资源文件**上：源码 .py 在 PYZ 归档里
    并非磁盘文件，故这里按清单（构建期生成）驱动，缺清单时按白名单目录现扫。
    """
    manifest = _load_bundle_manifest()
    if manifest:
        for rel in sorted(manifest):
            p = os.path.join(BUNDLE, rel.replace("/", os.sep))
            if os.path.isfile(p):
                yield rel, p
        return
    for d in SEED_DIRS:
        root = os.path.join(BUNDLE, d)
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [x for x in dirnames if x != "__pycache__"]
            for fn in filenames:
                if fn.endswith(".pyc"):
                    continue
                abs_p = os.path.join(dirpath, fn)
                yield os.path.relpath(abs_p, BUNDLE).replace("\\", "/"), abs_p


#: 关卡墓碑（2026-11-16）：用户在 GUI 里删过的关卡名，seed 时跳过。
#: 写在 `<HOME>/data/deleted_quests.json`（与 `.seed.json` 同目录），由
#: `gui/quest_config.py::delete_quest()` 写入。读它的是启动期的 seed，
#: 那时 `patch_paths()` 还没跑，所以这里用**真实 HOME 绝对路径**，不要走映射。
DELETED_QUESTS = "data/deleted_quests.json"


def _deleted_quest_names():
    """已删关卡名集合。文件缺失/损坏一律当空集（退化到旧行为，不阻断启动）。"""
    try:
        with open(os.path.join(HOME, DELETED_QUESTS.replace("/", os.sep)),
                  "r", encoding="utf-8") as f:
            rec = json.load(f)
        q = rec.get("quests") if isinstance(rec, dict) else None
        return set(q) if isinstance(q, dict) else set()
    except Exception:
        return set()


def _quest_of_rel(rel):
    """`quests/<名>/...` → `<名>`；不是关卡内的文件返回 None。"""
    parts = rel.split("/")
    if len(parts) >= 3 and parts[0] == "quests":
        return parts[1]
    return None


def seed_data():
    """把包内默认数据补齐到 HOME（指纹式，永不覆盖用户改过的文件）。

    指纹来源优先用构建期清单（免去每次启动重算 ~27MB 的 SHA256）；
    未命中清单时对单文件现算。
    """
    manifest = _load_bundle_manifest() or {}
    seed_path = os.path.join(HOME, "data", ".seed.json")
    old = {}
    old_ver = None
    try:
        with open(seed_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
        old = rec.get("files") or {}
        old_ver = rec.get("seed_version")
    except Exception:
        pass
    files = {}
    added = kept = restored = skipped = 0
    # ★2026-11-16 墓碑：用户删过的关卡不再从包内补回。
    #   没有这一条，包内自带的关卡「删了下次启动必然复活」——用户实测确认。
    gone = _deleted_quest_names()
    for rel, src in _iter_bundle_files():
        qname = _quest_of_rel(rel)
        if qname and qname in gone:
            skipped += 1
            continue
        dst = os.path.join(HOME, rel.replace("/", os.sep))
        digest = manifest.get(rel) or _sha256_file(src)
        files[rel] = digest
        need_copy = True
        if os.path.exists(dst):
            # 目标已存在：只有"包内原始内容"才允许写回（缺失时补齐/损坏时修复）；
            # 用户改过的（哈希 ≠ 包内）一律保留 —— 绝不静默覆盖用户数据。
            try:
                if _sha256_file(dst) == digest:
                    kept += 1
                    need_copy = False          # 已是原始内容且完好
                else:
                    kept += 1
                    need_copy = False          # 用户版本：保留
            except Exception:
                need_copy = False
        if not need_copy:
            continue
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(src, "rb") as fi, open(dst, "wb") as fo:
                fo.write(fi.read())
            added += 1
            restored += 1
        except Exception as e:
            log("seed 失败 %s: %r" % (rel, e))
    try:
        os.makedirs(os.path.dirname(seed_path), exist_ok=True)
        with open(seed_path, "w", encoding="utf-8") as f:
            json.dump({"seed_version": SEED_VERSION,
                       "seeded_at": _ts(),
                       "previous_seed_version": old_ver,
                       "files": files}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log("seed 记录写入失败: %r" % e)
    log("seed 完成：补齐/修复 %d 个文件，保留既有 %d 个%s（seed_version=%s）"
        % (added, kept,
           "，跳过已删关卡 %d 个文件" % skipped if skipped else "",
           SEED_VERSION))


# ---------------------------------------------------------------- 5. 自检
def selfcheck():
    """启动自检：返回 (ok, problems, info)。失败必须拒绝启动（LESSON §47）。

    ★判据文件查 **HOME**（exe 旁）——那才是运行期真正读取并允许用户修改的位置；
    只查 BUNDLE 会漏掉"用户在 exe 旁删掉了禁止区模板"这种致命场景
    （例如删掉 anchors/friend_request_title.png → 结算会退化成通用兜底 → 误点
     『申请好友』）。seed_data 已保证 HOME 侧与包内一致（缺失即补齐）。
    """
    problems, info = [], {}
    for rel in _REQUIRED_TEMPLATES:
        p = os.path.join(HOME, rel.replace("/", os.sep))
        if not os.path.exists(p):
            problems.append("缺少判据文件：%s（exe 旁 %s）" % (rel, HOME))
    km_path = os.path.join(HOME, "gui", "keymap.json")
    if not os.path.exists(km_path):
        km_path = os.path.join(BUNDLE, "gui", "keymap.json")
    try:
        with open(km_path, "r", encoding="utf-8-sig") as f:
            km = json.load(f)
        for sec, key in _REQUIRED_KEYMAP_KEYS:
            if not (km.get(sec) or {}).get(key):
                problems.append("keymap 缺少键：%s.%s（%s）" % (sec, key, km_path))
        taps = (km.get("loop") or {}).get("settlement_generic_taps") or []
        info["settlement_generic_taps"] = taps
        info["friend_request_end_tap"] = (km.get("loop") or {}).get(
            "friend_request_end_tap")
    except Exception as e:
        problems.append("keymap 解析失败：%s（%r）" % (km_path, e))
    # ★2026-11-14：模板目录（工程根 skills/）。缺失时**任何带模板的 DSL 都编译
    #   不过**，而 GUI/CLI 都要等到"点播放 / --run"才报 dsl_unknown_skill ——
    #   那种"能启动但一跑就废"的包属最坏情况，故放进启动自检拒启动。
    _sk = os.path.join(HOME, "skills")
    try:
        _n_sk = len([x for x in os.listdir(_sk) if x.endswith(".json")])
    except OSError:
        _n_sk = 0
    info["skills_json"] = _n_sk
    if _n_sk <= 0:
        problems.append("缺少模板目录或有 0 个模板：%s（DSL 的 turns[].skills 全靠它）"
                        % _sk)
    # adb 路径优先级：环境变量 LDPLAYER_ADB > 常见雷电安装目录 > PATH 上的 "adb"
    adb = os.environ.get("LDPLAYER_ADB") or ""
    if not adb:
        for _letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            _drive = "%s:\\" % _letter
            if not os.path.isdir(_drive):
                continue
            for _ver in ("LDPlayer14", "LDPlayer9"):
                _c = os.path.join(_drive, "leidian", _ver, "adb.exe")
                if os.path.isfile(_c):
                    adb = _c
                    break
            if adb:
                break
    adb = adb or "adb"
    info["adb"] = adb
    info["adb_exists"] = os.path.exists(adb)
    if not info["adb_exists"]:
        problems.append("adb 不存在：%s（请在 exe 旁 adb_path.txt 或环境变量 "
                        "LDPLAYER_ADB 指定）" % adb)
    info["home"] = HOME
    info["home_fallback"] = HOME_FALLBACK
    info["bundle"] = BUNDLE
    info["frozen"] = FROZEN
    info["writable"] = _dir_writable(HOME)
    if not info["writable"]:
        problems.append("数据根不可写：%s" % HOME)
    return (not problems), problems, info


#: 需要"补齐缺失键"的**程序配置**文件（不是用户数据）。
#:   seed_data() 的语义是"已存在且内容不同 = 用户改过 → 永不覆盖"，这对
#:   quests/、anchors/ 是对的；但 gui/keymap.json 这类**程序配置**随之永远停在
#:   首次 seed 的那份 —— 2026-11-14 现场：打包态 keymap 只有 30 个顶层键，
#:   仓库 57 个，`master_skills` 整段缺失 → 御主技能原子直接
#:   `master_skill_not_calibrated`，GUI 的 DSL 功能一跑就废。
CONFIG_MERGE_FILES = ("gui/keymap.json", "gui/loop_support.json",
                      "gui/device.json", "cv.json")


def _merge_missing(dst, src, added, prefix=""):
    """把 src 里 dst **没有**的键补进 dst（递归）；只补不改，绝不覆盖用户值。"""
    if not isinstance(dst, dict) or not isinstance(src, dict):
        return
    for k, v in src.items():
        if k not in dst:
            dst[k] = v
            added.append(prefix + k)
        elif isinstance(dst[k], dict) and isinstance(v, dict):
            _merge_missing(dst[k], v, added, prefix + k + ".")


def migrate_config():
    """把包内**新增的配置键**补进 HOME 的旧配置文件（只增不改）。

    与 seed_data 的分工：seed 管"缺失就补、用户改过就保留"；本函数管
    "文件在、但新版本多了键"——那种情况 seed 永远补不上。
    每次真正改动前把原文件备份成 `<名>.bak-<时间戳>`，并逐条记日志。
    """
    total = 0
    for rel in CONFIG_MERGE_FILES:
        src = os.path.join(BUNDLE, rel.replace("/", os.sep))
        dst = os.path.join(HOME, rel.replace("/", os.sep))
        if not (os.path.isfile(src) and os.path.isfile(dst)):
            continue
        try:
            with open(src, "r", encoding="utf-8-sig") as f:
                new = json.load(f)
            with open(dst, "r", encoding="utf-8-sig") as f:
                cur = json.load(f)
        except Exception as e:
            log("配置迁移跳过 %s（读取失败 %r）" % (rel, e))
            continue
        added = []
        _merge_missing(cur, new, added)
        if not added:
            continue
        bak = "%s.bak-%s" % (dst, time.strftime("%Y%m%d_%H%M%S"))
        try:
            with open(dst, "rb") as fi, open(bak, "wb") as fo:
                fo.write(fi.read())
            with open(dst, "w", encoding="utf-8") as f:
                json.dump(cur, f, ensure_ascii=False, indent=1)
                f.write(chr(10))
        except Exception as e:
            log("配置迁移写入失败 %s：%r" % (rel, e))
            continue
        total += len(added)
        shown = "、".join(added[:8]) + ("…" if len(added) > 8 else "")
        log("配置迁移：%s 补齐 %d 项（%s）；原文件备份为 %s"
            % (rel, len(added), shown, os.path.basename(bak)))
    if total:
        log("配置迁移完成：共补齐 %d 项缺失配置" % total)
    return total


#: 历史默认拖动坐标，用于判断"用户有没有自己改过"。每升一版要**往下串一位**：
#: v4 = 330px（< v2.0.0）、v5 = 500px（v2.0.6）、v6 = 495px（2026-11-18 实测标定）、
#: v7 = 247px（2026-12-29，两行改一行，D 级外推值）。
_SCROLL_V4_DOWN = [1100, 610, 1100, 280]
_SCROLL_V4_UP = [1100, 280, 1100, 610]
_SCROLL_V5_DOWN = [1100, 780, 1100, 280]
_SCROLL_V5_UP = [1100, 280, 1100, 780]
_SCROLL_V6_DOWN = [1100, 780, 1100, 285]
_SCROLL_V6_UP = [1100, 285, 1100, 780]
_SCROLL_SCHEMA = 7

#: v7 把单次滑动从两行改一行后，单轮遍历默认上限由 40 次提到 80 次
#: （保持 v6 的 ~80 行覆盖范围）。HOME 里仍是旧默认值 40 就自动升级，
#: 其他值（用户自定义）保留不动。
_SCROLL_MAX_SCROLLS_OLD_DEFAULT = 40

#: 能识别的"旧默认值"→ 判据是"坐标仍等于其中任何一组"，就认为没被用户改过。
_SCROLL_OLD_SETS = (
    (_SCROLL_V4_DOWN, _SCROLL_V4_UP),
    (_SCROLL_V5_DOWN, _SCROLL_V5_UP),
    (_SCROLL_V6_DOWN, _SCROLL_V6_UP),
)


def migrate_scroll_calibration():
    """把助战滚动的**取值**升级到当前 schema（v7：两行 495px → 一行 247px），只做一次。

    为什么需要单独一个函数：`migrate_config()` 的 `_merge_missing` 只补**缺失的键**，
    从不覆盖已有值——这对坐标类配置是对的（用户可能重新标定过），但 `support_scroll_down`
    每次都是**同一批键换了取值**，于是 HOME 会永远停在老值上。

    规则（保守）：
      · HOME 的 `support_scroll_schema` 已 ≥ `_SCROLL_SCHEMA` 且坐标不是旧默认值 → 什么都不做；
      · HOME 的坐标**仍等于任一历史默认值** → 视为"没改过"，换成包内的新值并记日志；
      · HOME 的坐标**被改过**（不等于任何历史默认值）→ 保留用户值，只补 schema 与 ms，
        并明确记一条日志说明"保留你标定的坐标"。
    改文件前一律备份成 `keymap.json.bak-<时间戳>`。

    v6 的来历（B 级真机实测，2026-11-18）：v5 的 500px 是按"拖动量 = 2×ROW_GAP"
    推出来的，实测位移却是 505px（每步多 5px、误差累积，12 步 60px），把顶行推进
    页头 → 用户报"第一栏上面被遮住、第一栏和第三栏都无法识别"。495px 实测位移
    495~498px，8 步/20 步都不漂。

    v7 的来历（2026-12-29 用户反馈）：一次滑两行时，若可见窗口不是正好三栏，
    相邻两帧可能没有整行重叠 → 中间行跳过、错过正确助战。改为一次一行
    （247px，D 级外推，无真机实测）；同时把旧默认 support_max_scrolls=40 升到
    80（一行/次保持 ~80 行覆盖），用户自定义的坐标/上限值一律保留。
    """
    rel = "gui/keymap.json"
    src = os.path.join(BUNDLE, rel.replace("/", os.sep))
    dst = os.path.join(HOME, rel.replace("/", os.sep))
    if not (os.path.isfile(src) and os.path.isfile(dst)):
        return False
    try:
        with open(src, "r", encoding="utf-8-sig") as f:
            new = (json.load(f) or {}).get("loop") or {}
        with open(dst, "r", encoding="utf-8-sig") as f:
            cur_all = json.load(f)
    except Exception as e:
        log("滚动标定迁移跳过（读取失败）：%r" % (e,))
        return False
    cur = cur_all.get("loop")
    if not isinstance(cur, dict):
        return False
    try:
        have = int(cur.get("support_scroll_schema") or 0)
    except (TypeError, ValueError):
        have = 0
    down = list(cur.get("support_scroll_down") or [])
    up = list(cur.get("support_scroll_up") or [])
    max_scrolls_old = (cur.get("support_max_scrolls")
                       == _SCROLL_MAX_SCROLLS_OLD_DEFAULT)
    # ★不能只看 schema：`migrate_config()` 先跑，它会把包内的
    # `support_scroll_schema=5` 当成"缺失的新键"直接补进 HOME ——
    # 于是 schema 说"已升级"、坐标却还是 330px（2026-11-15 21:28 实测踩到）。
    # 真正的判据是**坐标本身**：还等于某个历史默认值 = 没升级过。
    still_old = any(down == d and up == u for d, u in _SCROLL_OLD_SETS)
    if have >= _SCROLL_SCHEMA and not still_old and not max_scrolls_old:
        return False
    changed = []
    if still_old:
        if new.get("support_scroll_down"):
            cur["support_scroll_down"] = list(new["support_scroll_down"])
            changed.append("support_scroll_down %s → %s"
                           % (down, cur["support_scroll_down"]))
        if new.get("support_scroll_up"):
            cur["support_scroll_up"] = list(new["support_scroll_up"])
            changed.append("support_scroll_up %s → %s"
                           % (up, cur["support_scroll_up"]))
    elif down or up:
        log("滚动标定迁移：坐标不是旧默认值（down=%s / up=%s）→ 判定为用户自标定，"
            "保留不动" % (down, up))
    if max_scrolls_old and new.get("support_max_scrolls"):
        cur["support_max_scrolls"] = new["support_max_scrolls"]
        changed.append("support_max_scrolls %s → %s"
                       % (_SCROLL_MAX_SCROLLS_OLD_DEFAULT,
                          cur["support_max_scrolls"]))
    if "support_scroll_ms" not in cur and new.get("support_scroll_ms"):
        cur["support_scroll_ms"] = new["support_scroll_ms"]
        changed.append("support_scroll_ms = %s" % cur["support_scroll_ms"])
    cur["support_scroll_schema"] = _SCROLL_SCHEMA
    bak = "%s.bak-%s" % (dst, time.strftime("%Y%m%d_%H%M%S"))
    try:
        with open(dst, "rb") as fi, open(bak, "wb") as fo:
            fo.write(fi.read())
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(cur_all, f, ensure_ascii=False, indent=1)
            f.write(chr(10))
    except Exception as e:
        log("滚动标定迁移写入失败：%r" % (e,))
        return False
    if changed:
        log("滚动标定迁移（v%d）：%s；原文件备份为 %s"
            % (_SCROLL_SCHEMA, "；".join(changed), os.path.basename(bak)))
    else:
        log("滚动标定迁移（v%d）：仅补 schema 标记；原文件备份为 %s"
            % (_SCROLL_SCHEMA, os.path.basename(bak)))
    return True


def _num_eq(a, b):
    """宽松数值比较：JSON 里 90 与 90.0 必须视为同一个值。"""
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return False


#: 各判据键的**历史默认值**。每升一版往对应列表里追加一位，不要删旧值 ——
#: 删掉就意味着"装过更老版本的用户"永远升不上来。
#:   v2.1.2 及以前：marker_max_w 只卡上界 90、marker_min_h 只卡下界 70
#:   （立绘 w96/h117、砖墙 w73/h116 都会漏进来 → 被当成"已选中"）
_MARKER_OLD_VALUES = {
    "marker_max_w": (90,),
    "marker_min_h": (70,),
}
_MARKER_SCHEMA = 1


def migrate_enemy_bars_thresholds():
    """把 cv.json 里 `enemy_bars` 的**目标标记尺寸判据**升级到当前 schema，只做一次。

    为什么需要单独一个函数：`marker_max_w` / `marker_min_h` 这两个键在 HOME 的
    cv.json 里**早就存在**（v2.1.2 就写进去了），而 `migrate_config()` 的
    `_merge_missing` 只补**缺失键**、绝不改已有值 —— 于是 v2.1.3 把上界从 90 收到
    64、下界从 70 抬到 78 这件事永远到不了 HOME。

    后果不是"判据没生效"这么轻：新 exe 装上去等于**没修**。2026-12-10 出包前实测，
    用部署侧生效配置重跑误报帧 `tests/fixtures/bright_false_result_20261115.png`
    与 `temp/_live/a4.png`，`selected_slots()` 依旧返回 `[1]`（仓库配置下是 `[]`），
    也就是 `select_enemy` 照样认为"已经选中了"、根本不切人。

    规则（保守，逐键独立判断，与 `migrate_scroll_calibration()` 同款）：
      · 某个键**仍等于它的历史默认值** → 视为没改过，换成包内新值；
      · 某个键**被改过**（不等于任何历史默认值）→ 保留用户值，只记日志；
      · schema 已够且没有任何键是旧默认值 → 什么都不做（不写文件）。

    判据必须是**数值本身**而不是 schema：`migrate_config()` 先跑，它会把包内的
    `_marker_schema` 当成"缺失的新键"直接补进 HOME —— 只看 schema 会假绿
    （`migrate_scroll_calibration()` 在 2026-11-15 21:28 正是这样踩过一次）。
    改文件前一律备份成 `cv.json.bak-<时间戳>`。
    """
    rel = "cv.json"
    src = os.path.join(BUNDLE, rel)
    dst = os.path.join(HOME, rel)
    if not (os.path.isfile(src) and os.path.isfile(dst)):
        return False
    try:
        with open(src, "r", encoding="utf-8-sig") as f:
            new = (json.load(f) or {}).get("enemy_bars") or {}
        with open(dst, "r", encoding="utf-8-sig") as f:
            cur_all = json.load(f)
    except Exception as e:
        log("标记判据迁移跳过（读取失败）：%r" % (e,))
        return False
    cur = cur_all.get("enemy_bars")
    if not isinstance(cur, dict):
        return False
    try:
        have = int(cur.get("_marker_schema") or 0)
    except (TypeError, ValueError):
        have = 0

    def _is_old(key):
        olds = _MARKER_OLD_VALUES.get(key)
        if not olds or key not in new:
            return False
        if not any(_num_eq(cur.get(key), v) for v in olds):
            return False
        return not _num_eq(cur.get(key), new[key])

    still_old = any(_is_old(k) for k in _MARKER_OLD_VALUES)
    if have >= _MARKER_SCHEMA and not still_old:
        return False

    changed = []
    kept = []
    for key in sorted(_MARKER_OLD_VALUES):
        if key not in new:
            continue
        if _is_old(key):
            changed.append("%s %s → %s" % (key, cur.get(key), new[key]))
            cur[key] = new[key]
        elif key in cur and not _num_eq(cur.get(key), new[key]):
            kept.append("%s=%s" % (key, cur.get(key)))
    cur["_marker_schema"] = _MARKER_SCHEMA

    bak = "%s.bak-%s" % (dst, time.strftime("%Y%m%d_%H%M%S"))
    try:
        with open(dst, "rb") as fi, open(bak, "wb") as fo:
            fo.write(fi.read())
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(cur_all, f, ensure_ascii=False, indent=1)
            f.write(chr(10))
    except Exception as e:
        log("标记判据迁移写入失败：%r" % (e,))
        return False
    if changed:
        log("标记判据迁移（v%d）：%s；原文件备份为 %s"
            % (_MARKER_SCHEMA, "；".join(changed), os.path.basename(bak)))
    else:
        log("标记判据迁移（v%d）：仅补 schema 标记；原文件备份为 %s"
            % (_MARKER_SCHEMA, os.path.basename(bak)))
    if kept:
        log("标记判据迁移：%s 不是旧默认值 → 判定为用户自调，保留不动"
            % "、".join(kept))
    return True


def write_reports(problems, info):
    outdir = os.path.join(HOME, "runner", "out")
    try:
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "selfcheck_%s.json" % _ts()), "w",
                  encoding="utf-8") as f:
            json.dump({"at": _ts(), "ok": not problems, "problems": problems,
                       "info": info,
                       "python": sys.version,
                       "utf8_mode": getattr(sys.flags, "utf8_mode", None),
                       "fs_encoding": sys.getfilesystemencoding()},
                      f, ensure_ascii=False, indent=2)
    except Exception as e:
        log("自检报告写入失败: %r" % e)


def fatal(title, message):
    """致命错误：落盘 + 弹窗（无 Qt 时仅落盘）。"""
    log("FATAL %s: %s" % (title, message))
    try:
        import tkinter  # noqa: F401   # 若可用，用最轻的弹窗；否则用 ctypes
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    except Exception:
        pass


# ---------------------------------------------------------------- 6. 单实例
def acquire_singleton():
    """绑定固定端口做单实例锁：防两个进程同时向游戏注入点击。

    失败时把**端口与真实错误**写进日志（Windows 上"绑定失败"可能是
    errno=10048 WSAEADDRINUSE，也可能是 10013 WSAEACCES/防火墙策略等——
    不落日志就只能看到"已有实例在运行"这句误导性文案）。
    """
    global _lock_sock
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", SINGLETON_PORT))
        s.listen(1)
        _lock_sock = s
        log("单实例锁已获取：127.0.0.1:%d" % SINGLETON_PORT)
        return True
    except OSError as e:
        log("单实例锁获取失败：port=%d errno=%s winerror=%s %r"
            % (SINGLETON_PORT, getattr(e, "errno", None),
               getattr(e, "winerror", None), e))
        try:
            s.close()
        except Exception:
            pass
        return False


# ---------------------------------------------------------------- 7. main
def main():
    resolve_home()
    setup_io()
    log("=== Emu-Script 发行版启动（frozen=%s）===" % FROZEN)
    log("BUNDLE=%s" % BUNDLE)
    log("HOME=%s%s" % (HOME, "（降级：exe 目录不可写）" if HOME_FALLBACK else ""))
    log("python=%s utf8_mode=%s fs=%s" % (sys.version.split()[0],
                                          getattr(sys.flags, "utf8_mode", None),
                                          sys.getfilesystemencoding()))

    # sys.path：只放包内（版本冻结语义）
    for p in (BUNDLE, os.path.join(BUNDLE, "runner"), os.path.join(BUNDLE, "gui")):
        if p not in sys.path:
            sys.path.insert(0, p)
    exe_dir = os.path.dirname(os.path.abspath(sys.executable)) if FROZEN else None
    if exe_dir:
        sys.path[:] = [p for p in sys.path
                       if _norm_abs(p) != _norm_abs(exe_dir)]
    sys.path[:] = [p for p in sys.path if p]      # 去掉 ''（=CWD）

    # seed 负责"把包内默认数据补齐到 HOME，且不覆盖用户改动"。
    # EMU_SKIP_SEED=1 仅供**验收/排障**：跳过补齐，从而能观察到"用户删掉判据文件后
    # 自检拒绝启动"这一安全行为（正常使用不要设置它）。
    if os.environ.get("EMU_SKIP_SEED") == "1":
        log("EMU_SKIP_SEED=1 → 跳过数据补齐（仅验收/排障用）")
    else:
        seed_data()
        # seed 补"缺文件"，migrate 补"老文件里缺的新键"（见 CONFIG_MERGE_FILES）
        try:
            migrate_config()
        except Exception as e:
            log("配置迁移异常（不阻断启动）：%r" % (e,))
        # 2026-11-15：**改值**的迁移。`_merge_missing` 只补键不改值，所以
        # keymap 里"330px→500px"这种**取值变化**永远到不了 HOME —— 打包态会
        # 一直用旧坐标拖动（而且是新时长 3000ms + 旧距离 330px，几乎不动）。
        try:
            migrate_scroll_calibration()
        except Exception as e:
            log("滚动标定迁移异常（不阻断启动）：%r" % (e,))
        # 2026-12-10：同样是**改值**的迁移。v2.1.3 把目标标记的尺寸上界 90→64、
        # 下界 70→78，而这两个键 HOME 里早就存在 ⇒ `_merge_missing` 补不到，
        # 新 exe 装上去等于没修（误报帧依旧被判"已选中"，选敌根本不切人）。
        try:
            migrate_enemy_bars_thresholds()
        except Exception as e:
            log("标记判据迁移异常（不阻断启动）：%r" % (e,))

    # 单实例（在导入 Qt 之前，避免两个实例同时初始化 GUI）
    if not acquire_singleton():
        fatal("Emu-Script", "已有 Emu-Script 实例在运行。\n"
                            "请先关闭已打开的窗口，避免两个进程同时操作游戏。")
        log("单实例锁被占用 → 退出")
        return 2

    # 路径映射必须在**导入工程之前**启用：工程有模块在导入期就访问数据文件
    # （bridge.py 在模块级读 gui/keymap.json → 不映射就会去找 <_MEIPASS>/keymap.json
    #  而崩）。映射只改写"数据路径"（白名单前缀，runner 下仅 out/），
    # 不含源码目录，故不影响 sys.path 与 import 解析。
    patch_paths()

    # 导入工程（此阶段模块 __file__ 由 rthook_filepaths 还原为源码布局）
    # A2（2026-09-21）：先跑"纯数据路径"的导入自检——它不起 Qt，专门验收
    # 「新建关卡 + 导入 record + 重读段库」是否真的落到 HOME（= 2026-09-21
    # 那个 FileNotFoundError 的现场）。放在 import app2 之前以避开 Qt 初始化。
    if "--selftest-import" in sys.argv:
        return _selftest_import()
    from app2 import main as app_main       # noqa: E402

    ok, problems, info = selfcheck()
    write_reports(problems, info)
    if not ok:
        fatal("Emu-Script 启动自检未通过",
              "启动自检发现 %d 个问题，已拒绝启动（防误点/退化）：\n\n%s\n\n"
              "详见：%s" % (len(problems),
                            "\n".join("· " + p for p in problems[:12]),
                            os.path.join(HOME, "runner", "out")))
        return 3
    log("自检通过：%s" % json.dumps(
        {k: info[k] for k in ("adb_exists", "writable", "home_fallback")},
        ensure_ascii=False))
    if "--selftest-dry" in sys.argv:
        # 发行版自检模式：冻结 exe 自己跑"载入关卡 → dry 演练"，结果写日志后退出。
        # 仅用于验收（不注入任何点击，不等人工操作）。
        return _selftest_dry(app_main)
    if "--run" in sys.argv:
        # 无界面实跑（2026-11-14 新增）：不建 Qt，直接把 battle.dsl.json 编译成
        # IR 交给 BattleLoop.run()。用途有二：
        #   ① 让**打包态**能验「真跑」——GUI 里点播放要人点，exe 验收时点不到；
        #   ② 给用户一个可挂计划任务的口子（`Emu-Script.exe --run 大空洞 --loops 5`）。
        # 前置条件与 GUI 一致：人要先站到助战选择界面（或战斗内），fail-closed。
        return _run_cli()
    if "--selftest-live" in sys.argv:
        # 发行版**真机**自检：自动存"助战第一行参照" → 跑 **1 轮** live → 报告。
        # 会真的向游戏注入点击（受限 live 验收），轮数固定为 1。
        return _selftest_live(app_main)
    log("BOOT ok → 进入 GUI")
    app_main()
    return 0


def _selftest_live(_app_main, quest=None, loops=2, timeout_s=300):
    """真机受限验收：自动存助战参照 → 跑 1 轮 live → 写报告。

    验证点：L5（一轮 live 能跑完）+ L15（好友申请界面只点『结束』）
    + 助战匹配/开始任务/注入点击在**冻结 exe**里可用。
    轮数写死 1，避免长循环；结果落 `runner/out/selftest_live.json`。
    """
    import json as _json
    from PySide6.QtCore import QTimer
    import app2 as _app2

    # 解析自检参数（用 QApplication(sys.argv[:1]) 会把 --quest 丢掉，故这里显式取）
    if "--quest" in sys.argv:
        quest = sys.argv[sys.argv.index("--quest") + 1]
    if "--timeout" in sys.argv:
        try:
            timeout_s = int(sys.argv[sys.argv.index("--timeout") + 1])
        except Exception:
            pass

    res = {"ok": False, "quest": quest, "save_ref": None, "rc": None,
           "marks": {}, "log_tail": ""}
    app = _app2.QApplication(sys.argv[:1])
    win = _app2.MainWindow()
    win.show()

    def marks(txt):
        return {"BOOT": "=== BattleLoop 开始" in txt,
                "support_scan": "助战" in txt,
                "team_start": "开始任务" in txt,
                # ★判据必须用"[验证] 手势#N ... 已生效"：它是"注入后回读画面"产生的，
                # 等价于"注入已发生且生效"。**不能**用 "tap("——助战点击/开始任务也会
                # 打 `... tap(x,y)`（2026-09-18 实测：用 tap( 会在开战前 3 秒误判收尾）。
                "inject_tap": ("[验证] 手势#" in txt and "已生效" in txt),
                # ★只认"处置该界面时的专用日志行"：`_handle_friend_request_dialog`
                # 会打 "结算流程：非好友助战『是否发送好友申请?』界面…" 与
                # "好友申请-结束 tap(412,767)"。2026-09-18 踩坑：曾用 ("好友申请" in txt)
                # 当判据 → 被**启动横幅版本说明**（"第27轮：非好友助战『是否发送好友
                # 申请?』界面处置…"）误命中 → 假 FAIL。
                "friend_req_seen": "非好友助战『是否发送好友申请?』界面" in txt,
                "friend_req_end": "好友申请-结束" in txt,
                # 误点判定：仅当该界面确实出现过，才看是否点过申请键 (1192,768)
                "friend_req_wrong": ("非好友助战『是否发送好友申请?』界面" in txt
                                     and "(1192,768)" in txt)}

    def finalize(win, app, reason):
        """收尾：记录判定、停止循环、关窗退出。"""
        try:
            txt = win.log_view.toPlainText()
            res["marks"] = marks(txt)
            res["log_tail"] = txt[-2500:]
            res["stop_reason"] = reason
            m = res["marks"]
            # 本轮 ok 判定 = 跑通"识别→注入"且**未误点『申请好友』**；
            # L15 未触发（助战恰好是好友）不算失败。
            res["ok"] = (m["BOOT"] and m["inject_tap"]
                         and not m["friend_req_wrong"])
            if m["friend_req_wrong"]:
                res["l15"] = "FAIL(误点申请好友)"
            elif m["friend_req_seen"] and m["friend_req_end"]:
                res["l15"] = "PASS(只点结束)"
            else:
                res["l15"] = "未触发（本轮助战为好友）"
        except Exception as e:
            res["error"] = repr(e)
        try:
            th = getattr(win, "loop_thread", None)
            if th is not None and th.isRunning():
                th.stop()
                res["stopped_loop"] = True
        except Exception:
            pass
        try:
            win.close()
        except Exception:
            pass
        app.quit()

    stop_after_tap = "--stop-after-tap" in sys.argv
    done_flag = {"v": False}
    settle_deadline = [0.0]
    settle_wait_s = 240
    for _i, _a in enumerate(sys.argv):
        if _a == "--settle-wait" and _i + 1 < len(sys.argv):
            try:
                settle_wait_s = int(sys.argv[_i + 1])
            except Exception:
                pass

    wait_settle = "--wait-settle" in sys.argv

    def after_settle():
        """战斗结束后再等一拍，让 `_settlement_and_repeat` 的结算流程跑起来
        （★好友申请界面出现在**结算之后**，只在"还有下一轮"时才会执行：
          轮数=1 时战斗结束即退出循环，永远验不到 L15 → 本自检用 loops=2）。"""
        txt = win.log_view.toPlainText()
        res["marks"] = marks(txt)
        res["log_tail"] = txt[-3000:]
        if res["marks"]["friend_req_end"] or res["marks"]["friend_req_wrong"]:
            finalize(win, app, "friend_request_seen")
            return
        if time.time() > settle_deadline[0]:
            finalize(win, app, "settle_wait_timeout")
            return
        QTimer.singleShot(800, after_settle)

    def on_done(rc, summary):
        """BattleLoop 自然结束 → 记结果；若开了 --wait-settle 则继续等结算画面。"""
        if done_flag["v"]:
            return
        done_flag["v"] = True
        res["rc"] = rc
        res["summary"] = summary
        if wait_settle:
            settle_deadline[0] = time.time() + float(settle_wait_s)
            QTimer.singleShot(800, after_settle)
            return
        finalize(win, app, "loop_done rc=%s" % rc)

    def watch(win, app, deadline):
        """看门狗：到点仍未结束则收尾。默认**不**在中途停止（要跑完整场才能验到出卡/结算）；
        只有显式 --stop-after-tap 时才"首个生效手势即收尾"（用于快速验证注入链路）。"""
        try:
            if time.time() > deadline:
                finalize(win, app, "timeout")
                return
            if stop_after_tap:
                txt = win.log_view.toPlainText()
                if "[验证] 手势#" in txt and "已生效" in txt:
                    finalize(win, app, "first_inject_tap")
                    return
            QTimer.singleShot(600, lambda: watch(win, app, deadline))
        except Exception as e:
            res["error"] = repr(e)
            finalize(win, app, "watch_error")

    def start_live():
        try:
            # 保存"助战第一行"参照（与 GUI 的「保存参照行…」同路径；B1 起落盘到
            # 所选关卡目录，便于下一次自检/运行直接复用）
            p = os.path.join(HOME, "runner", "out", "_gui_support", "support_frame.png")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            from adbwrap import Adb
            Adb(dry_run=True, workdir=os.path.join(HOME, "runner", "out",
                                                   "_gui_support")).screencap(p)
            import phase_detect as _pd
            import battle_loop as _bl
            ok_ref, msg = _bl.save_support_ref(_pd.load_frame(p),
                                               label="selftest", row=1,
                                               quest_dir=getattr(win, "quest_dir", None))
            res["save_ref"] = "ok" if ok_ref else msg
            if not ok_ref:
                win.close()
                app.quit()
                return
            # 弹窗打桩：on_run(live=True) 会弹【实跑确认】模态框，而模态框自带的
            # 事件循环会吃掉后续 QTimer → 先把 question 打桩成"是"，再调用。
            _orig_q = _app2.QMessageBox.question
            _app2.QMessageBox.question = staticmethod(
                lambda *a, **k: _app2.QMessageBox.Yes)
            try:
                win.on_run(live=True)
            finally:
                _app2.QMessageBox.question = _orig_q
            try:
                if win.loop_thread is not None:
                    win.loop_thread.done.connect(on_done)
            except Exception:
                pass
            deadline = time.time() + timeout_s
            QTimer.singleShot(600, lambda: watch(win, app, deadline))
        except Exception as e:
            res["error"] = repr(e)
            try:
                win.close()
            except Exception:
                pass
            app.quit()

    def pick():
        try:
            win.refresh_quests()
            cb = win.quest_cb
            names = [cb.itemText(i) for i in range(cb.count())]
            res["quests"] = names
            if quest:
                i = cb.findText(quest)
                if i >= 0:
                    cb.setCurrentIndex(i)
            elif names:
                cb.setCurrentIndex(0)
            res["quest"] = cb.currentText()
            # 轮数固定为 1（直接改计划，随 on_run→on_save_plan 落盘）
            try:
                if win.plan is not None:
                    win.plan.setdefault("loop", {})["count"] = int(loops)
                win.loops_sp.setValue(int(loops))
            except Exception:
                pass
            QTimer.singleShot(2500, start_live)
        except Exception as e:
            res["error"] = repr(e)
            app.quit()

    QTimer.singleShot(1500, pick)
    app.exec()
    outdir = os.path.join(HOME, "runner", "out")
    try:
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "selftest_live.json"), "w",
                  encoding="utf-8") as f:
            _json.dump(res, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    log("SELFTEST-LIVE %s quest=%s save_ref=%s marks=%s"
        % ("PASS" if res["ok"] else "FAIL", res.get("quest"),
           res.get("save_ref"), res.get("marks")))
    return 0 if res["ok"] else 5


def _raw_exists(p):
    """**绕过路径映射**的存在性探测（A2 自检用）。

    patch_paths 生效后 os.stat/os.path.exists/listdir 全被映射（BUNDLE 路径会被
    改写成 HOME 路径再查询），因此"文件到底落在 BUNDLE 还是 HOME"用 os.path
    根本判不出来——临时清空 _PRE 才是真相探针。
    """
    global _PRE
    saved = _PRE
    _PRE = {}
    try:
        return os.path.exists(p)
    finally:
        _PRE = saved


def _selftest_import(records=None, keep=False):
    """冻结 exe 内的「新建关卡 → 导入 record → 重读段库」自检（A2，2026-09-21）。

    这是 2026-09-21 报障（exe 版导入 .record 报
    `FileNotFoundError(2, '系统找不到指定的路径。')`）的**专用验收**：
    旧实现里 os.replace 的目的地仍指向 _MEIPASS —— 运行时新建的关卡目录在包里
    不存在 → 直接抛错；包内已有的关卡则文件被搬进临时目录、退出即随包消失
    （静默丢数据）。本自检必须确认 **JSON 真的落在 HOME 的关卡目录里**，
    而不是"当前进程读得到"就算过（映射会让两者读起来一样）。

    只走 import_record/quest_config（不 import Qt），可以在无 GUI、无模拟器的
    情况下几秒内跑完；用完即删临时关卡（`--keep` 可保留以便人工查看）。
    报告落 `<HOME>/runner/out/selftest_import.json`。返回进程退出码（0=PASS）。
    """
    import json as _json
    res = {"ok": False, "home": HOME, "bundle": BUNDLE, "records": [],
           "quest": None, "checks": {}, "error": None}
    try:
        import import_record as IR
        import quest_config as QC

        quest = "_selftest_import_%s" % time.strftime("%H%M%S")
        res["quest"] = quest
        qroot_bundle = os.path.join(BUNDLE, "quests")
        qdir_bundle = os.path.join(qroot_bundle, quest)
        qdir_home = os.path.join(HOME, "quests", quest)

        # 记录来源：显式参数 → 包内 example/ 的第一份 .record
        if not records:
            ex_dir = os.path.join(HOME, "example")
            if not os.path.isdir(ex_dir):
                ex_dir = os.path.join(BUNDLE, "example")
            cands = sorted(fn for fn in os.listdir(ex_dir)
                           if fn.lower().endswith(".record"))
            if not cands:
                raise RuntimeError("example/ 下没有 .record 可供自检：%s" % ex_dir)
            records = [os.path.join(ex_dir, cands[0])]
        res["records"] = list(records)

        # ① 新建关卡（现场 13:39 崩溃点：关卡配置/plan.json 的原子写）
        #   S2-B2 起关卡配置叫 profile.json（只存 diff）；用模块常量取名字，
        #   免得下次改名又漏一处。
        #   v2.0.9 起 create_quest 默认建 DSL 骨架（battle.dsl.json +
        #   plan.ir.json），不再写 legacy plan.json —— 断言跟着改，
        #   否则出包后 --selftest-import 会假 FAIL。
        QC.create_quest(quest, root=qroot_bundle)
        DM = QC._dsl_model()
        for rel in (QC.PROFILE_NAME, DM.DSL_NAME, DM.IR_NAME):
            p = os.path.join(qdir_home, rel)
            res["checks"]["quest_%s" % rel] = os.path.isfile(p)
            if not res["checks"]["quest_%s" % rel]:
                raise RuntimeError("新建关卡的 %s 没落到 HOME" % rel)

        # ② 导入 record（现场 18:51 失败点：段库 JSON 的 os.replace）
        rs_bundle = os.path.join(qdir_bundle, "record_store")
        IR.import_many(records, rs_bundle, preview=False)
        stem = os.path.splitext(os.path.basename(records[0]))[0]
        store_home = os.path.join(qdir_home, "record_store", stem + ".json")
        res["checks"]["store_in_home"] = os.path.isfile(store_home)
        if not res["checks"]["store_in_home"]:
            raise RuntimeError("段库 JSON 没落到 HOME：%s" % store_home)
        # 关键：BUNDLE 侧不得出现同名文件（旧实现会写进 _MEIPASS）
        res["checks"]["store_not_in_bundle"] = not _raw_exists(
            os.path.join(qdir_bundle, "record_store", stem + ".json"))
        if not res["checks"]["store_not_in_bundle"]:
            raise RuntimeError("段库被写进了 BUNDLE(_MEIPASS)：退出即丢")

        # ③ 重新从磁盘读回（模拟"下一次启动"）
        with open(store_home, "r", encoding="utf-8") as f:
            store = _json.load(f)
        n_seg = len(store.get("segments") or [])
        res["segments"] = n_seg
        res["checks"]["segments_parsed"] = n_seg > 0
        if n_seg <= 0:
            raise RuntimeError("段库解析出的战斗段为 0（record 内容与自检不匹配？）")

        # ④ 纹章模板 PNG（A3：ndarray.tofile 曾绕过映射）
        try:
            import numpy as _np
            import quest_emblem as QE
            img = _np.zeros((900, 1600, 3), dtype=_np.uint8)
            img[300:360, 200:280] = 200
            QE.save_template(qdir_bundle, "selftest", img, 240, 330)
            png = os.path.join(qdir_home, "emblems", "selftest.png")
            res["checks"]["emblem_png_in_home"] = os.path.isfile(png)
            if not res["checks"]["emblem_png_in_home"]:
                raise RuntimeError("纹章模板 PNG 没落到 HOME")
        except ImportError:
            res["checks"]["emblem_png_in_home"] = None      # 无 numpy 环境跳过

        res["ok"] = all(v for v in res["checks"].values() if v is not None)
    except Exception as e:                                  # noqa: BLE001
        import traceback
        res["error"] = repr(e)
        res["traceback"] = traceback.format_exc()
    finally:
        q = res.get("quest")
        if q and not keep:
            try:
                import shutil
                shutil.rmtree(os.path.join(BUNDLE, "quests", q),
                              ignore_errors=True)
            except Exception:
                pass
        outdir = os.path.join(HOME, "runner", "out")
        try:
            os.makedirs(outdir, exist_ok=True)
            with open(os.path.join(outdir, "selftest_import.json"), "w",
                      encoding="utf-8") as f:
                _json.dump(res, f, ensure_ascii=False, indent=2)
        except Exception as e:                              # noqa: BLE001
            log("导入自检报告写入失败: %r" % (e,))
    log("SELFTEST-IMPORT %s quest=%s records=%d segs=%s checks=%s%s"
        % ("PASS" if res["ok"] else "FAIL", res.get("quest"),
           len(res.get("records") or []), res.get("segments"),
           res.get("checks"), (" err=%s" % res["error"]) if res["error"] else ""))
    return 0 if res["ok"] else 6


def _arg_val(name, default=None):
    """取 `--name VALUE` 的值（不引入 argparse，保持与其它 selftest 开关同风格）。"""
    if name not in sys.argv:
        return default
    i = sys.argv.index(name)
    if i + 1 >= len(sys.argv):
        return default
    return sys.argv[i + 1]


def _run_cli():
    """`--run <关卡> [--loops N] [--interval S] [--apple X] [--dry]` 的实体。

    与 GUI「播放(实跑)」走**同一套**模块（battle_loop / dsl_model / phase_detect），
    区别只有：不起 Qt、日志直接进 stdout + bootstrap.log、退出码回给调用方。
    退出码：0=跑完；2/6=前置闸门拒绝（助战/队伍/画面不对）；99=运行期异常。
    """
    import json as _json
    import battle_loop as BL
    import dsl_model as DM
    import quest_config as QC

    quest = _arg_val("--run")
    if not quest:
        log("--run 需要关卡名：--run 大空洞")
        return 6
    quest_dir = os.path.join(HOME, "quests", quest)
    dsl_path = os.path.join(quest_dir, "battle.dsl.json")
    if not os.path.isfile(dsl_path):
        log("关卡没有 battle.dsl.json：%s" % dsl_path)
        return 6
    try:
        loops = int(_arg_val("--loops", "1"))
        interval_s = int(_arg_val("--interval", "12"))
    except ValueError:
        log("--loops/--interval 必须是整数")
        return 6
    apple = _arg_val("--apple")
    live = "--dry" not in sys.argv

    try:
        with open(dsl_path, "r", encoding="utf-8-sig") as f:
            dsl = _json.load(f)
        plan = DM.compile_ir(dsl, root=HOME)
    except Exception as e:
        log("DSL 编译失败：[%s] %s"
            % (getattr(e, "code", "?") or "?", e))
        return 6
    plan["_path"] = dsl_path
    outdir = os.path.join(HOME, "runner", "out",
                          "loop_%s" % time.strftime("%Y%m%d_%H%M%S"))
    log("RUN 关卡=%s 模式=%s 循环=%d 次 × %ds AP道具=%s"
        % (quest, "LIVE" if live else "dry", loops, interval_s,
           apple or (dsl.get("loop") or {}).get("apple")))
    log("输出=%s" % outdir)
    bl = BL.BattleLoop(plan, loops=loops, interval_s=interval_s, live=live,
                       outdir=outdir, log_cb=log, quest_dir=quest_dir,
                       apple=apple)
    rc, summary = bl.run()
    log("RUN 结束 rc=%s %s" % (rc, summary))
    outdir_report = os.path.join(HOME, "runner", "out")
    try:
        os.makedirs(outdir_report, exist_ok=True)
        with open(os.path.join(outdir_report, "run_cli.json"), "w",
                  encoding="utf-8") as f:
            _json.dump({"at": _ts(), "quest": quest, "loops": loops,
                        "live": live, "rc": rc, "summary": summary,
                        "outdir": outdir}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log("run_cli.json 写入失败: %r" % (e,))
    return 0 if rc == 0 else (99 if rc == 99 else 6)


def _selftest_dry(_app_main):
    """在冻结 exe 内执行端到端 dry 演练；返回进程退出码（0=成功）。

    验证链：关卡列表（seed 出来的 quests/）→ 选中一关 → 载入计划 → dry 演练
    （BattleLoop 只抓帧分类、绝不注入）→ 日志出现 [DRY]。
    """
    from PySide6.QtCore import QTimer
    import app2 as _app2

    result = {"ok": False, "quests": [], "quest": None, "dry": False}

    def finish(app, win):
        try:
            txt = win.log_view.toPlainText() if getattr(win, "log_view", None) else ""
            result["dry"] = "[DRY]" in txt
            result["log_tail"] = txt[-800:]
        except Exception:
            pass
        try:
            win.close()
        except Exception:
            pass
        app.quit()

    def run(app, win, quest):
        try:
            result["quest"] = quest
            win.on_run(live=False)
            QTimer.singleShot(25000, lambda: finish(app, win))
        except Exception as e:
            result["error"] = repr(e)
            finish(app, win)

    def pick(app, win):
        try:
            win.refresh_quests()
            cb = win.quest_cb
            names = [cb.itemText(i) for i in range(cb.count())]
            result["quests"] = names
            if not names:
                finish(app, win)
                return
            cb.setCurrentIndex(0)
            QTimer.singleShot(2000, lambda: run(app, win, cb.currentText()))
        except Exception as e:
            result["error"] = repr(e)
            finish(app, win)

    app = _app2.QApplication(sys.argv[:1])
    win = _app2.MainWindow()
    win.show()
    QTimer.singleShot(1500, lambda: pick(app, win))
    app.exec()
    ok = bool(result.get("dry")) and not result.get("error")
    result["ok"] = ok
    outdir = os.path.join(HOME, "runner", "out")
    try:
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "selftest_dry.json"), "w",
                  encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    log("SELFTEST-DRY %s quests=%d quest=%s dry=%s"
        % ("PASS" if ok else "FAIL", len(result.get("quests") or []),
           result.get("quest"), result.get("dry")))
    return 0 if ok else 4


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException:
        tb = traceback.format_exc()
        try:
            outdir = os.path.join(HOME, "runner", "out")
            os.makedirs(outdir, exist_ok=True)
            p = os.path.join(outdir, "bootstrap_error_%s.log" % _ts())
            with open(p, "w", encoding="utf-8") as f:
                f.write(tb)
            fatal("Emu-Script 启动失败",
                  "启动过程中发生异常，日志已保存到：\n%s\n\n%s"
                  % (p, tb.strip().splitlines()[-1] if tb else ""))
        except Exception:
            pass
        sys.exit(99)
