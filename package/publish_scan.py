# -*- coding: utf-8 -*-
"""发布前只读门禁：扫描隐私信息、游戏素材与超大文件。

用法：
    py -3.10 -X utf8 package/publish_scan.py [根目录]

退出码：0 = 通过；1 = 有命中（列出明细）；2 = 用法错误。
只读，不修改任何文件。
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# 允许保留的二进制（应用自有图标，不是游戏素材）
ALLOWED_BINARY = {
    "package/emu_icon.png",
}

# 本门禁自身包含用于检测的正则字面量，跳过对其做隐私匹配
SELF_FILES = {
    "package/publish_scan.py",
}

# 允许出现作者公开账号名的文件（MIT 版权行）
ALLOWED_IDENTITY_FILES = {
    "LICENSE",
}

# 不允许出现在公开仓库里的目录/文件（相对根目录）
EXCLUDED_PREFIXES = (
    "anchors/", "quests/", "archive/", "example/", "data/", "temp/", "work/",
    "runner/out/", "package/dist/", "package/build_reports/",
    "gui/card_refs/", "gui/enemy_refs/", "gui/support_templates/",
    "tests/fixtures/", "tests/_tmp/",
)
EXCLUDED_SUFFIXES = (
    ".zip", ".7z", ".rar", ".record", ".rpa", ".exe", ".dll", ".so", ".pyd",
    ".log", ".bak", ".part", ".sqlite", ".db",
)
BINARY_EXTS = (
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".ico", ".mp4", ".avi",
    ".mov", ".webm", ".jpg", ".db",
)

# 隐私/个人标识正则（命中即视为需要清洗）
PRIVACY_PATTERNS = [
    ("个人账号名", re.compile(r"wolfox", re.I)),
    ("本机用户名", re.compile(r"Users[\\/]wolfo", re.I)),
    ("工作区绝对路径", re.compile(r"[A-Za-z]:[\\/]+tools[\\/]+(?:dsh|apps|platform-tools)", re.I)),
    ("内网地址", re.compile(r"\b(?:192\.168\.|10\.\d+\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.)")),
    ("NAS 主机名", re.compile(r"foxv", re.I)),
    ("NAS 登录名", re.compile(r"admin@", re.I)),
    ("本机邮箱", re.compile(r"@(?:local|localhost)\b", re.I)),
    ("雷电默认根", re.compile(r"[A-Za-z]:[\\/]+leidian", re.I)),
]

# 允许的占位符文本（出现在这些文本中时不计命中）
ALLOW_MARKERS = ("<nas-user>@<nas-host>", "example.invalid", "example.com")

MAX_TEXT_BYTES = 1024 * 1024  # 文本文件超过 1MB 提示；二进制文件直接拦截


def iter_files(root):
    # 若已是 git 仓库，只扫描“会被提交的文件”（tracked + untracked 且未忽略），
    # 避免把 .gitignore 忽略的测试产物/运行日志误报成发布内容。
    if os.path.isdir(os.path.join(root, ".git")):
        try:
            import subprocess
            out = subprocess.run(
                ["git", "-C", root, "ls-files", "-z", "--cached", "--others",
                 "--exclude-standard"],
                capture_output=True, check=True,
            ).stdout.decode("utf-8", errors="replace")
            rels = [r for r in out.split("\0") if r]
            for rel in sorted(rels):
                ap = os.path.join(root, rel)
                if os.path.isfile(ap):
                    yield ap, rel.replace(os.sep, "/")
            return
        except Exception:
            pass  # 回退到目录遍历
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in (".git", "__pycache__")]
        for fn in sorted(filenames):
            ap = os.path.join(dirpath, fn)
            rel = os.path.relpath(ap, root).replace(os.sep, "/")
            yield ap, rel


def scan(root):
    hits = []       # (rel, reason)
    warnings = []
    for ap, rel in iter_files(root):
        lower = rel.lower()
        excluded_hit = False
        for pre in EXCLUDED_PREFIXES:
            if lower.startswith(pre.lower()):
                hits.append((rel, "不应发布的目录/素材: %s" % pre))
                excluded_hit = True
                break
        if excluded_hit:
            continue
        for suf in EXCLUDED_SUFFIXES:
            if lower.endswith(suf):
                hits.append((rel, "不应发布的文件类型: %s" % suf))
                excluded_hit = True
                break
        if excluded_hit:
            continue
        size = os.path.getsize(ap)
        ext = os.path.splitext(lower)[1]
        if ext in BINARY_EXTS:
            if rel not in ALLOWED_BINARY:
                hits.append((rel, "二进制/图片文件（素材？） %d 字节" % size))
            continue
        if size > MAX_TEXT_BYTES:
            hits.append((rel, "文本文件超过 1MB（%d 字节）" % size))
        if rel in SELF_FILES or rel in ALLOWED_IDENTITY_FILES:
            continue
        try:
            with open(ap, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(m in line for m in ALLOW_MARKERS):
                # 含允许占位符的行仍继续检查其它模式
                pass
            for name, rx in PRIVACY_PATTERNS:
                m = rx.search(line)
                if m:
                    hits.append((rel, "第 %d 行疑似「%s」: %s" % (lineno, name, m.group(0))))
    return hits, warnings


def main(argv):
    root = os.path.abspath(argv[1]) if len(argv) > 1 else ROOT
    if not os.path.isdir(root):
        print("目录不存在：%s" % root)
        return 2
    hits, warnings = scan(root)
    print("publish_scan 根目录：%s" % root)
    if hits:
        print("发现 %d 处需要处理：" % len(hits))
        for rel, reason in hits:
            print("  - %s：%s" % (rel, reason))
        return 1
    print("PASS：未发现隐私信息、被排除素材目录或超大文件（%d 个警告）。"
          % len(warnings))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
