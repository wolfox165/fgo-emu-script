# -*- coding: utf-8 -*-
"""雷电模拟器 adb 封装（路线 A 执行器基座）。

设计要点（来自本会话验证结论与《工作机制备忘》）：
- 所有子进程 stdout/stderr 一律重定向到文件，绝不用 PIPE 捕获
  （原因：沙箱环境禁止命名管道，PIPE 会 EPERM；文件重定向是已验证可行路径。
  注：2026-08-29 DSH 迁移 Git Bash + sandboxBypass 后 shell 进程已不受限，
  PIPE 理论可行，但保留文件重定向以兼容沙箱策略回退，勿改动）。
- 所有坐标采用游戏帧 1600x900 像素（与 .record 坐标 ÷12 一致）。
- dry_run 模式下，所有注入类操作（tap/swipe/key）只记日志、绝不执行，
  保证只读验证阶段对游戏零影响。
"""
import os
import subprocess
import threading
import time

# adb/serial 支持环境变量覆盖（换机器/换模拟器免改码）。
# 未设置 LDPLAYER_ADB 时按常见雷电安装目录探测；再找不到就回退到 PATH 上的
# "adb"（由调用方在失败时给出明确提示）。
LDPLAYER_DIRS = ("LDPlayer14", "LDPlayer9")


def find_default_adb():
    """返回默认 adb 路径：LDPLAYER_ADB 环境变量 > 常见雷电安装目录 > "adb"。"""
    env = os.environ.get("LDPLAYER_ADB")
    if env:
        return env
    candidates = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        drive = "%s:\\" % letter
        if not os.path.isdir(drive):
            continue
        for ver in LDPLAYER_DIRS:
            candidates.append(os.path.join(drive, "leidian", ver, "adb.exe"))
    for c in candidates:
        if os.path.isfile(c):
            return c
    return "adb"


DEFAULT_ADB = find_default_adb()
DEFAULT_SERIAL = os.environ.get("LDPLAYER_SERIAL", "emulator-5554")

#: PNG 结尾标记（8 字节）——判定"截屏是否写完整"。
_PNG_TAIL = b"IEND" + bytes([0xae]) + b"B" + bytes([0x60]) + bytes([0x82])


class AdbError(RuntimeError):
    pass


class Adb:
    def __init__(self, adb=DEFAULT_ADB, serial=DEFAULT_SERIAL, dry_run=True,
                 workdir=None, log=None):
        self.adb = adb
        self.serial = serial
        self.dry_run = dry_run
        self.workdir = workdir or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "out", "_adb")
        os.makedirs(self.workdir, exist_ok=True)
        self.log = log or (lambda msg: print(msg))
        self._n = 0
        self._n_lock = threading.Lock()

    def _run(self, args, outfile=None, timeout=30):
        """执行 adb；stdout 写 outfile（None=写临时文件），stderr 写临时文件。
        返回 (returncode, stdout_bytes, stderr_text)。"""
        with self._n_lock:
            self._n += 1
            n = self._n
        # 2026-11-14：工作目录可能被清理工具删掉（runner/plan_runner.py 的
        # `_prune_runs` 会 rmtree 掉旧的 `loop_<时间戳>` 运行目录，而本封装
        # 的工作目录就挂在它下面）。目录没了以后 `open(outfile, "wb")` 抛
        # `FileNotFoundError(2, "No such file or directory")` —— 不带文件名，
        # 现场完全看不出是哪个路径，2026-11-14 19:45 那次真机 rc=99 就是它。
        # 每次调用前重建一次（幂等、开销可忽略），把"外部删目录"变成自愈。
        try:
            os.makedirs(self.workdir, exist_ok=True)
        except OSError:
            pass
        temp_out = outfile is None
        if temp_out:
            outfile = os.path.join(self.workdir, "_out_%d.bin" % n)
        else:
            # 调用方给的落盘目录（screencap 的 outdir）也可能被同一个清理工具删掉
            d = os.path.dirname(os.path.abspath(outfile))
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                pass
        errfile = os.path.join(self.workdir, "_err_%d.txt" % n)
        cmd = [self.adb, "-s", self.serial] + list(args)
        try:
            with open(outfile, "wb") as fo, open(errfile, "wb") as fe:
                rc = subprocess.call(cmd, stdout=fo, stderr=fe,
                                     timeout=timeout)
        except subprocess.TimeoutExpired as e:
            # B5（2026-09-05）：超时统一抛 AdbError（旧行为直接透传
            # TimeoutExpired，plan_runner 兜住但 emu_runner 不兜 —— 崩溃、
            # 日志不落盘、不归档。子进程已被 subprocess.call 杀掉，无孤儿）。
            # B13（2026-09-07）：超时路径也要清理临时 _out_*.bin（B12 只承诺
            # 保留 _err_*.txt 供排查；_out 是纯泄漏——超时高频时无限累积）。
            # 调用方指定的 outfile（screencap 目标）不删。
            if temp_out:
                try:
                    os.remove(outfile)
                except OSError:
                    pass
            raise AdbError("adb timeout after %ss: %r" % (timeout, args)) from e
        with open(outfile, "rb") as fo:
            out_bytes = fo.read()
        with open(errfile, "r", encoding="utf-8", errors="replace") as fe:
            err_text = fe.read()
        # B12：临时输出/错误文件用完即清（失败时保留 _err_N.txt 供排查；
        # 调用方指定的 outfile（screencap 目标）不删）。
        if temp_out:
            try:
                os.remove(outfile)
            except OSError:
                pass
        if rc == 0 and os.path.exists(errfile):
            try:
                os.remove(errfile)
            except OSError:
                pass
        if rc != 0 and args[0] not in ("exec-out",):
            raise AdbError("adb rc=%d args=%r err=%s" % (rc, args, err_text.strip()))
        return rc, out_bytes, err_text

    # ---------- 只读 ----------
    def screencap(self, path, timeout=20):
        """抓当前游戏帧到 path（二进制安全）。"""
        rc, data, err = self._run(["exec-out", "screencap", "-p"],
                                  outfile=path, timeout=timeout)
        # 2026-11-14：真机见过 `rc=143 len=1919798` —— adb 进程被信号收掉
        # （143 = 128+15），但 PNG **整帧写完了**。旧判据 `rc != 0` 一律当失败，
        # 于是每跑一段就冒一次"截图失败"，白等一个轮询周期。
        # 判据改成「字节数够 + PNG 尾标完整」：截断的图尾标必缺，仍按失败处理。
        if len(data) >= 100 and data.rstrip().endswith(_PNG_TAIL):
            return path
        if rc != 0 or len(data) < 100:
            raise AdbError("screencap failed rc=%d len=%d err=%s" % (rc, len(data), err.strip()))
        return path

    def shell(self, cmd):
        """执行 shell 命令，返回 stdout 文本。"""
        _, data, err = self._run(["shell"] + cmd.split())
        return data.decode("utf-8", errors="replace"), err

    # ---------- 注入（dry_run 下只记日志） ----------
    def _inject(self, name, args):
        if self.dry_run:
            self.log("[DRY] %s %s" % (name, " ".join(str(a) for a in args)))
            return
        self._run(["shell"] + args, timeout=15)

    def tap(self, x, y):
        self._inject("tap", ["input", "tap", str(int(x)), str(int(y))])

    def dbltap(self, x, y, gap_ms=120):
        """快速双击：单条 shell 命令内完成两击（避免两次 adb 进程启动
        把间隔拉长到 400ms+，破坏"快速双击"的手感与语义）。
        实测教训：两击有效间隔必须贴近记录值（用户习惯约 200ms）。"""
        cmd = ("input tap %d %d && sleep 0.%02d && input tap %d %d"
               % (int(x), int(y), max(1, gap_ms // 10), int(x), int(y)))
        self._inject("dbltap", [cmd])

    def swipe(self, x1, y1, x2, y2, ms=200):
        self._inject("swipe", ["input", "swipe", str(int(x1)), str(int(y1)),
                               str(int(x2)), str(int(y2)), str(int(ms))])

    def keyevent(self, code):
        self._inject("key", ["input", "keyevent", str(int(code))])

    def text(self, s):
        """文本注入（input text）：空格转 %s；仅允许 ASCII 安全字符集，
        其他字符（中文/特殊符号）抛错，避免 shell 注入与编码问题。"""
        allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
                      "0123456789._%@-")
        for ch in s:
            if ch != " " and ch not in allowed:
                raise AdbError("text() 不支持字符: %r（需剪贴板通道）" % ch)
        payload = s.replace(" ", "%s")
        self._inject("text", ["input", "text", payload])


def main():
    """自检：只读探测 adb 连接与分辨率。"""
    a = Adb(dry_run=True)
    out, err = a.shell("wm size")
    print("wm size:", out.strip() or err.strip())


if __name__ == "__main__":
    main()
