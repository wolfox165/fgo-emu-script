# -*- coding: utf-8 -*-
"""PyInstaller runtime hook：修正冻结模块的"源码目录布局"，使工程的
`__file__` 相对路径推导与开发态**逐字节一致**。

★背景（2026-09-18 实测）
  PyInstaller 把 `gui/`、`runner/` 下的模块**摊平**成顶层模块（PYZ 内无包结构），
  冻结后 `bridge.__file__ == <_MEIPASS>\\bridge.py`。而工程源码的路径推导按
  "目录深度"写：

      gui/bridge.py        : join(dirname(abspath(__file__)), "keymap.json")
                             → 开发态 <工程>/gui/keymap.json ✅
                             → 冻结态 <_MEIPASS>/keymap.json ❌（少一层 gui/，启动即崩）
      gui/quest_config.py  : ROOT = dirname(dirname(abspath(__file__)))
                             → 冻结态变成 <_MEIPASS>（应为 <工程根>）
      runner/plan_runner.py: RUN_OUT = join(dirname(abspath(__file__)), "out")
                             → 冻结态变成 <_MEIPASS>/out ❌（应为 .../runner/out）

★为什么不用"包装 PyInstaller 加载器"（本次走过的弯路，留作教训）
  实测包装 `PyiFrozenLoader.exec_module` 之后，**该包装从不被调用**
  （诊断钩子落盘证明 `seen=[]`）——PyInstaller 6 的这条导入路径并不经过它。
  且 `import PyInstaller.loader.*` 会拉起 `PyInstaller.compat`，它在运行期要求
  `pywin32-ctypes`（PyInstaller 注明"仅构建 wheel 时需要"），漏了会让 exe
  启动即 SystemExit（连 bootstrap.log 都没有）。

★本实现（不依赖 PyInstaller 内部机制，结果可验证）
  在**入口导入工程之前**，按构建期清单 `package/modules.json`：

    1) `import <模块>`      —— 得到模块对象（触发其首次执行）
    2) 修正 `__file__` / `__spec__.origin` 为 `<BUNDLE>/<gui|runner>/<name>.py`
    3) `exec(模块字节码, 模块.__dict__)` **重新执行模块代码**

  于是模块级常量（ROOT / RUN_OUT / keymap 路径…）按修正后的 `__file__` 重算；
  随后 entry.py 再 `import app2` 时命中 `sys.modules` 缓存，不会二次执行。
  这些模块顶层只做"定义常量/函数/类"，重复执行是幂等的。
"""
import os
import sys

_STATE = {"fixed": [], "failed": []}
#: 包内根（供 _dep_order 读源码用）
BUNDLE_REF = ""


def _log(msg):
    """钩子日志：写 stderr + **落盘**（发行版无控制台，启动期问题只能靠落盘定位）。"""
    try:
        if sys.stderr is not None:
            sys.stderr.write("[rthook_filepaths] %s\n" % msg)
    except Exception:
        pass
    try:
        if getattr(sys, "frozen", False):
            import time
            base = os.path.dirname(os.path.abspath(sys.executable))
            outdir = os.path.join(base, "runner", "out")
            os.makedirs(outdir, exist_ok=True)
            with open(os.path.join(outdir, "rthook.log"), "a",
                      encoding="utf-8") as f:
                f.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
    except Exception:
        pass


def _load_module_map(bundle):
    for cand in (os.path.join(bundle, "package", "modules.json"),
                 os.path.join(bundle, "modules.json")):
        try:
            import json
            with open(cand, "r", encoding="utf-8") as f:
                return json.load(f).get("modules") or {}
        except Exception:
            continue
    return {}


def _fix_one(name, sub, bundle):
    """导入 → 修正 __file__ → 重新执行模块代码。返回 'ok' 或失败原因。"""
    import importlib
    try:
        mod = importlib.import_module(name)
    except BaseException as e:                       # noqa: BLE001
        return "import failed: %r" % (e,)
    src = os.path.join(bundle, sub, name + ".py")
    try:
        mod.__file__ = src
        spec = getattr(mod, "__spec__", None)
        if spec is not None:
            spec.origin = src
    except Exception as e:
        return "set __file__ failed: %r" % (e,)
    try:
        bc = None
        loader = getattr(mod, "__loader__", None)
        if loader is not None and hasattr(loader, "get_code"):
            try:
                bc = loader.get_code(name)
            except Exception:
                bc = None
        if bc is None:
            import importlib.util as _u
            sp = _u.find_spec(name)
            if sp is not None and sp.loader is not None:
                bc = sp.loader.get_code(name)
        if bc is None:
            return "no bytecode"
        exec(bc, mod.__dict__)                       # noqa: S102
        return "ok"
    except BaseException as e:                       # noqa: BLE001
        return "re-exec failed: %r" % (e,)


def _dep_order(mmap):
    """按"被依赖者优先"排序：import 某模块会级联执行它的依赖，故必须先修依赖。

    做法：对每个候选模块读 `<BUNDLE>/<sub>/<name>.py` 源码，正则收集它 import 的
    候选模块，做拓扑排序（环/缺失依赖时退化为原顺序，不阻塞启动）。
    """
    import re
    try:
        deps = {n: set() for n in mmap}
        pat = re.compile(r"^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import|"
                         r"import\s+([A-Za-z_][\w.]*))", re.M)
        for name, sub in mmap.items():
            p = os.path.join(BUNDLE_REF, sub, name + ".py")
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    src = f.read()
            except Exception:
                continue
            for m in pat.finditer(src):
                dep = (m.group(1) or m.group(2) or "").split(".")[0]
                if dep in mmap and dep != name:
                    deps[name].add(dep)
        order, seen = [], set()

        def visit(n, stack):
            if n in seen or n in stack:
                return
            stack.add(n)
            for d in sorted(deps.get(n, ())):
                visit(d, stack)
            stack.discard(n)
            seen.add(n)
            order.append(n)

        for n in sorted(mmap):
            visit(n, set())
        return order or sorted(mmap)
    except Exception:
        return sorted(mmap)


def main():
    if not getattr(sys, "frozen", False):
        return "skip: not frozen"
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        return "skip: no _MEIPASS"
    global BUNDLE_REF
    BUNDLE_REF = bundle
    mmap = _load_module_map(bundle)
    if not mmap:
        return "skip: modules.json not found"
    for name in _dep_order(mmap):
        res = _fix_one(name, mmap[name], bundle)
        if res == "ok":
            _STATE["fixed"].append(name)
        else:
            _STATE["failed"].append("%s: %s" % (name, res))
    return ("fixed=%d/%d failed=%d"
            % (len(_STATE["fixed"]), len(mmap), len(_STATE["failed"])))


try:
    _STATE["result"] = main()
    _log("%s | fixed=%s" % (_STATE["result"], _STATE["fixed"]))
    if _STATE["failed"]:
        _log("failed detail: %s" % _STATE["failed"])
except BaseException as e:                           # noqa: BLE001
    _log("hook raised: %r" % (e,))
