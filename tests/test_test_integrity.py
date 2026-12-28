# -*- coding: utf-8 -*-
"""测试完整性守卫（2026-09-07 · 第 20 轮；对照 KB 教训 #10"测试全绿≠测试没被截断"）。

规则：
1. 每个 `def test_*` 必须直接位于继承 unittest.TestCase 的类内（模块级/函数内嵌套
   = unittest 收集不到）；
2. `def test_*` 不得嵌套在另一个函数内（A1 事件：test_np_optimistic_click_when_detection_miss
   曾嵌在 mk_seg_quest() 的 return 之后——从未运行，'保底定案'行为无回归测试）；
3. 每个 Test* 类（TestCase 子类）至少一个 test_ 方法（防"类只剩 setUp"式截断）；
4. 任何位于函数体内的类若有 test_ 方法 → 该类不可被收集，报错。

运行：`py -3.10 -X utf8 -m unittest tests.test_test_integrity -v`
"""
import ast
import os
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))


def _base_names(classdef):
    out = []
    for b in classdef.bases:
        if isinstance(b, ast.Name):
            out.append(b.id)
        elif isinstance(b, ast.Attribute):
            out.append(b.attr)
    return out


def _subclass_of_testcase(bases):
    return any(b == "TestCase" or b.endswith("TestCase") for b in bases)


def analyze(path):
    """返回问题列表（空 = 通过）。"""
    with open(path, encoding="utf-8-sig") as f:
        src = f.read()
    tree = ast.parse(src, filename=path)
    problems = []
    seen_classes = []

    class Visitor(ast.NodeVisitor):
        # stack 项: ("module"|"class"|"func", node)
        def __init__(self):
            self.stack = [("module", None)]

        def visit_ClassDef(self, node):
            parent = self.stack[-1][0]
            bases = _base_names(node)
            is_tc = _subclass_of_testcase(bases)
            self.stack.append(("class", node))
            if parent == "func":
                # 函数体内定义的类不会被 unittest 收集
                tests = [m.name for m in node.body
                         if isinstance(m, ast.FunctionDef)
                         and m.name.startswith("test_")]
                if tests:
                    problems.append(
                        "%s:%d 类 %s 定义在函数体内（unittest 不收集，含测试 %s）"
                        % (os.path.basename(path), node.lineno, node.name,
                           ", ".join(tests)))
            self.generic_visit(node)
            self.stack.pop()
            seen_classes.append((node, is_tc, parent))

        def visit_FunctionDef(self, node):
            is_test = node.name.startswith("test_")
            if is_test:
                parent_kind, _ = self.stack[-1]
                if parent_kind != "class":
                    problems.append(
                        "%s:%d %s(): def test_* 必须在 TestCase 类内（当前在 %s）"
                        % (os.path.basename(path), node.lineno, node.name,
                           parent_kind))
            self.stack.append(("func", node))
            self.generic_visit(node)
            self.stack.pop()

    Visitor().visit(tree)

    for node, is_tc, parent in seen_classes:
        if not is_tc:
            continue
        tests = [m.name for m in node.body
                 if isinstance(m, ast.FunctionDef)
                 and m.name.startswith("test_")]
        if not tests:
            problems.append(
                "%s:%d 类 %s 是 TestCase 子类但无 test_ 方法（可能被截断）"
                % (os.path.basename(path), node.lineno, node.name))
    return problems


class TestTestIntegrity(unittest.TestCase):
    def test_all_test_files_collectable(self):
        problems = []
        for fn in sorted(os.listdir(TESTS_DIR)):
            if not fn.startswith("test_") or not fn.endswith(".py"):
                continue
            if fn == "test_test_integrity.py":
                continue
            problems.extend(analyze(os.path.join(TESTS_DIR, fn)))
        self.assertEqual(problems, [],
                         "测试结构问题:\n  " + "\n  ".join(problems))


if __name__ == "__main__":
    unittest.main(verbosity=2)
