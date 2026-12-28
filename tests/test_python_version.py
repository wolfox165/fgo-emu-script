# -*- coding: utf-8 -*-
"""S1-A1：测试入口守卫（防"用错解释器跑出假红/假绿"）。

## 为什么需要它

本机 `python` 是 **3.14**，而工程的运行/测试口径是 **`py -3.10 -X utf8`**。
用 3.14 跑全量会出现 **8 项纯编码差异造成的失败**——它们看起来像回归，
实际是解释器差异。2026-11 就因此浪费过排查时间：先怀疑代码、后怀疑数据，
最后才发现是解释器。

## 做法（两条断言，都写死在本文件里）

1. **解释器版本**：必须是 3.10（工程已验证版本）。别的版本直接红，并在失败
   信息里给出正确命令——**宁可入口红，也不要 294 项里混 8 项假红**。
2. **UTF-8 模式**：Windows 下必须带 `-X utf8`（中文日志/断言依赖它；不带会
   在读写 GBK 时炸在别处，错误信息还指不到根因）。

## 已知的口径变化

- 2026-09-21：Python 3.10 是唯一验证版本（opencv 4.7 / numpy / Pillow / PySide6）。
- 若将来升级到 3.11/3.12：改 `EXPECTED` 与 README 的命令行，**两处一起改**，
  本文件有断言把 README 和这里钉在一起（`README_TEST_CMD`）。
"""
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 唯一验证过的解释器版本（py -3.10）。改这里必须同时改 README 的运行命令。
EXPECTED = (3, 10)

#: README 里必须出现的那条测试命令（逐字，含 -X utf8）。
README_TEST_CMD = ('py -3.10 -X utf8 -m unittest discover -s tests '
                   '-p "test_*.py"')


class TestPythonVersion(unittest.TestCase):
    """入口守卫：跑错解释器就红，别让它变成"8 项假回归"。"""

    def test_interpreter_is_supported(self):
        got = sys.version_info[:2]
        self.assertEqual(
            got, EXPECTED,
            "本工程只在 Python %d.%d 上验证过（本机 python 默认是 3.14，"
            "跑全量会出现 8 项纯编码差异的假失败）。\n"
            "请用：%s" % (EXPECTED[0], EXPECTED[1], README_TEST_CMD))

    def test_utf8_mode_enabled(self):
        """Windows 上必须带 -X utf8：否则中文日志/文件读写在 GBK 路径上炸。"""
        if os.name != "nt":
            self.skipTest("非 Windows：默认 UTF-8，无需 -X utf8")
        self.assertEqual(
            int(getattr(sys.flags, "utf8_mode", 0)), 1,
            "没有启用 UTF-8 模式（缺 -X utf8）→ 中文输出/文件读写会走 GBK。\n"
            "请用：%s" % README_TEST_CMD)


class TestReadmeCommand(unittest.TestCase):
    """README 的运行命令必须与本守卫的口径一致（防止改了代码忘了改文档）。"""

    def test_readme_has_guarded_test_command(self):
        path = os.path.join(ROOT, "README.md")
        self.assertTrue(os.path.exists(path), "README.md 不见了")
        with open(path, "r", encoding="utf-8-sig") as f:
            text = f.read()
        norm = re.sub(r"[ \t]+", " ", text)
        self.assertIn(README_TEST_CMD, norm,
                      "README 的离线测试命令与守卫口径不一致（应为：%s）"
                      % README_TEST_CMD)

    def test_readme_warns_against_default_python(self):
        """README 必须写明"本机 python 是 3.14、跑测试要用 py -3.10"这件事。

        只写命令不写原因，下一个人还是会顺手 `python -m unittest` 然后被
        8 项假红带走半小时。
        """
        with open(os.path.join(ROOT, "README.md"), "r",
                  encoding="utf-8-sig") as f:
            text = f.read()
        self.assertTrue(("3.14" in text and "py -3.10" in text),
                        "README 未写明解释器口径（需要同时出现 3.14 与 py -3.10）")


if __name__ == "__main__":
    unittest.main(verbosity=2)
