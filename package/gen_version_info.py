# -*- coding: utf-8 -*-
"""生成 PyInstaller 版本资源文件（package/gen_version_info.py，构建期调用）。

★为什么不是手写的 `version=xxx.py`：PyInstaller 用 **`eval(text)`** 读取该文件
（`versioninfo.load_version_info_from_text_file`），因此文件内容必须是**单个表达式**，
不能出现 import/赋值/注释以外的语句——否则报
"Failed to deserialize VSVersionInfo from text-based representation!"（本次实测踩坑）。

本脚本从 `runner/version.py`（单一来源）读版本号，生成
`package/_version_info_gen.py`（纯表达式），再由 spec 的 EXE(version=...) 引用。
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "_version_info_gen.py")
#: 纯文本版本号（供 build_exe.bat 用 `for /f` 读取，避免 cmd/Python 引号嵌套陷阱）
VER_TXT = os.path.join(HERE, "_version.txt")

_ns = {}
with open(os.path.join(ROOT, "runner", "version.py"), "r", encoding="utf-8") as f:
    exec(compile(f.read(), "version.py", "exec"), _ns)           # noqa: S102

VERSION = _ns["VERSION"]
VERSION_NAME = _ns.get("VERSION_NAME", "")
VERSION_DATE = _ns.get("VERSION_DATE", "")
_m = re.match(r"(\d+)\.(\d+)\.(\d+)", VERSION)
_v = tuple(int(x) for x in _m.groups()) if _m else (0, 0, 0)

TEMPLATE = '''# 本文件由 package/gen_version_info.py 生成，请勿手工编辑。
# 版本号单一来源：runner/version.py（v%(VERSION)s）
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=%(VT)s,
    prodvers=%(VT)s,
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404b0',
        [StringStruct('CompanyName', 'Emu-Script (personal tool)'),
         StringStruct('FileDescription', 'Emu-Script %(VERSION)s 单文件绿色发行版'),
         StringStruct('FileVersion', '%(VERSION)s'),
         StringStruct('InternalName', 'Emu-Script'),
         StringStruct('LegalCopyright', 'Personal use only; game assets belong to their owners.'),
         StringStruct('OriginalFilename', 'Emu-Script-v%(VERSION)s-portable.exe'),
         StringStruct('ProductName', 'Emu-Script FGO 刷本计划器'),
         StringStruct('ProductVersion', '%(VERSION)s'),
         StringStruct('Comments', '%(VNAME)s (%(VDATE)s)')])
    ]),
    VarFileInfo([VarStruct('Translation', [0x0804, 1200])])
  ]
)
'''


def main():
    text = TEMPLATE % {"VERSION": VERSION, "VT": repr(_v + (0,)),
                       "VNAME": VERSION_NAME, "VDATE": VERSION_DATE}
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(text)
    with open(VER_TXT, "w", encoding="ascii") as f:
        f.write(VERSION + "\n")
    print("version info -> %s (v%s)" % (OUT, VERSION))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
