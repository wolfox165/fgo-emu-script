# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 规格：Emu-Script 单文件绿色发行版（package/emu_portable.spec）。

设计约束（见 docs/RELEASE_PORTABLE_EXE_PLAN_V2.md）：
  · 只读引用工程源码，**不修改** gui/ runner/ 下任何既有文件；
  · onefile 单文件 + console=False（无控制台）；
  · 数据按原目录层级打进包（BUNDLE 侧），运行时由 package/entry.py 把数据读写
    重定向到 exe 同目录（HOME 侧）；
  · 版本号来自 runner/version.py（单一来源，禁止在本文件里硬编码）。

用法：py -3.10 -m PyInstaller --noconfirm --clean package\emu_portable.spec
"""
import os
import re

SPEC = os.path.abspath(SPECPATH)                     # noqa: F821 (PyInstaller 注入)
PKG = SPEC                                           # = .../Emu/package
ROOT = os.path.dirname(PKG)                          # = .../Emu
ENTRY = os.path.join(PKG, "entry.py")

# ---------------------------------------------------------------- 版本号（单一来源）
_ns = {}
with open(os.path.join(ROOT, "runner", "version.py"), "r", encoding="utf-8") as _f:
    exec(compile(_f.read(), "version.py", "exec"), _ns)          # noqa: S102
_VERSION = _ns["VERSION"]

# ---------------------------------------------------------------- 数据白名单
DATA_DIRS = [
    "gui/card_refs",          # Chaldea 纹章库（230 枚图标 + codes/cn_names）
    "gui/support_templates",
    "gui/enemy_refs",
    "anchors",                # 判据模板（含 friend_request_title 等）
    "quests",                 # 4 关计划/段库/标定（首启 seed 到 exe 旁）
    "skills",                 # ★工程根模板目录：DSL turns[].skills 的解析库
                              #   （runner/templates.py DEFAULT_DIRS=("skills",)）
                              #   2026-11-14 之前没打进包 → 打包态一律 dsl_unknown_skill
    "example",                # .record 快照（导入演示）
]
DATA_FILES = ["gui/keymap.json", "gui/loop_support.json",
              # S2-B1：画面库（数据驱动的感知层）。缺失时 PhaseConfig 退回代码
              # 兜底（行为不变），所以它**不进**启动自检的必需清单。
              "cv.json",
              # S2-B3：设备档案（分辨率/DPI）。缺失时 geom 退回 1600x900。
              "gui/device.json",
              "package/assets_manifest.json", "package/modules.json"]
# ★兼容副本（不改工程源码）：PyInstaller 把 gui/、runner/ 的模块**摊平**到包根，
#   于是模块 `__file__` = <_MEIPASS>\bridge.py，而 bridge.py 在**导入期**就执行
#   `join(dirname(abspath(__file__)), "keymap.json")` → <_MEIPASS>\keymap.json。
#   故在包根再放一份 keymap.json，让"首次执行"直接命中（否则 exe 启动即崩，
#   且崩在 entry.py 之前）。作用域极窄：AST 全量扫描确认全工程仅此一处
#   导入期读盘（另一处是 phase_detect 的 __main__ 演示块，不参与导入）。
DATA_COMPAT = [("gui/keymap.json", ".")]

datas = []
for rel in DATA_DIRS:
    src = os.path.join(ROOT, rel)
    if not os.path.isdir(src):
        continue
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        keep = [f for f in filenames if not f.endswith(".pyc")]
        if not keep:
            continue
        sub = os.path.relpath(dirpath, src)
        # ★DEST_DIR 必须是**相对路径**（PyInstaller 硬性要求；绝对路径会报
        #   "DEST_DIR must be a relative path"），相对包根还原原目录层级。
        dest = rel if sub == "." else os.path.join(rel, sub)
        datas.append((dirpath, dest))
for rel in DATA_FILES:
    p = os.path.join(ROOT, rel)
    if os.path.exists(p):
        # ★DEST_DIR 空串不被 PyInstaller 接受（"to collect files into
        #   application's top-level directory, use '.'"）。仓库根上的
        #   `cv.json` 的 dirname 正好是 ""，2026-11-14 复现构建直接失败。
        datas.append((p, os.path.dirname(rel) or "."))
for rel, dest in DATA_COMPAT:
    p = os.path.join(ROOT, rel)
    if os.path.exists(p):
        datas.append((p, dest))

# ---------------------------------------------------------------- 本地模块
# 工程模块用"平铺 import"（from strategy import ... / import phase_detect ...），
# 且 gui/ 与 runner/ 会互相导入（card_find → gui.quest_emblem 等），故显式加入
# hiddenimports。float_probe 为只读内存探针、不进发行包。
hidden = []
for rel in ("gui", "runner"):
    d = os.path.join(ROOT, rel)
    if not os.path.isdir(d):
        continue
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".py") and fn not in ("float_probe.py", "__init__.py"):
            hidden.append(fn[:-3])
# ★运行期动态 import（静态分析抓不到），缺一个就启动即崩：
#   · secrets —— numpy.random.mtrand 的 .pyx 在初始化时 import secrets
#     （2026-09-18 实测：漏了它 → ModuleNotFoundError，exe 起不来）
#   · pkg_resources —— 部分库用其做版本探测
#   · PIL/ImageQt —— 当前零引用，但 cv2/PySide6 生态偶发探测；保留在排除表外即可
hidden += ["secrets", "pkg_resources", "encodings.idna", "encodings.utf_8_sig"]

# 排除（保守取向：只排除"确定不用且体积大"的；发行版要长期稳定跑实机，
#       宁可多几 MB，也不要因缺模块在跑局中途崩——2026-09-18 因 secrets 缺席
#       导致 exe 起不来，即"过度排除"的教训）
excludes = [
    # 未使用的 Qt 模块（PySide6 安装态 641MB，实际只用 Core/Gui/Widgets）
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQuick3D",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DAnimation",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtSensors",
    "PySide6.QtSerialPort", "PySide6.QtBluetooth", "PySide6.QtNfc",
    "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech", "PySide6.QtWebChannel",
    "PySide6.QtWebSockets", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
    "PySide6.QtStateMachine", "PySide6.QtUiTools",
    # 与工程无关的重型库
    "matplotlib", "scipy", "pandas", "tkinter", "IPython", "jupyter",
]

a = Analysis(                                                   # noqa: F821
    [ENTRY],
    pathex=[PKG, ROOT, os.path.join(ROOT, "gui"), os.path.join(ROOT, "runner")],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[os.path.join(PKG, "rthook.py"),
                   os.path.join(PKG, "rthook_subprocess.py"),
                   os.path.join(PKG, "rthook_filepaths.py")],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)                                               # noqa: F821

exe = EXE(                                                      # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Emu-Script-v%s-portable" % _VERSION,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                       # 不用 UPX：降低杀软误报（见方案 §5 S3）
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,                   # ★无控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(PKG, "emu_icon.png"),
    version=os.path.join(PKG, "_version_info_gen.py"),
)
