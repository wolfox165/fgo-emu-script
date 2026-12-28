# -*- coding: utf-8 -*-
"""打包清单一致性：`emu_portable.spec` 与 `gen_manifest.py` 的 DATA_DIRS 必须相等。

为什么值得一条测试（2026-11-14 事故）：
    这两份"数据白名单"是**手工重复**的。`skills/`（工程根模板目录）当时只加在了
    spec 上，`gen_manifest.py` 没加 → `assets_manifest.json` 里没有 skills 条目 →
    `entry.seed_data()` 只认 manifest → exe 旁永远不出现 `skills/` →
    **打包态任何带模板的 DSL 都报 `dsl_unknown_skill`**，而源码态完全正常。

    这条测试不保证"内容对"，只保证"两边一样"——但只要两边一样，就再不会出现
    "包里有、清单里没有"这种半吊子状态。
"""
import ast
import io
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _literal(path, name):
    """从源文件里取出 `NAME = <字面量>` 的值（不 import，避免副作用）。"""
    with io.open(path, encoding="utf-8") as f:
        src = f.read()
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == name:
                    return ast.literal_eval(node.value)
    raise AssertionError("%s 里没有 %s" % (path, name))


class TestDataDirListsMatch(unittest.TestCase):
    def test_spec_and_manifest_lists_are_identical(self):
        spec = _literal(os.path.join(ROOT, "package", "emu_portable.spec"),
                        "DATA_DIRS")
        man = _literal(os.path.join(ROOT, "package", "gen_manifest.py"),
                       "DATA_DIRS")
        self.assertEqual(sorted(spec), sorted(man),
                         "emu_portable.spec 与 gen_manifest.py 的 DATA_DIRS 不一致："
                         "spec=多 %s / manifest=多 %s"
                         % (sorted(set(spec) - set(man)),
                            sorted(set(man) - set(spec))))

    def test_skills_dir_is_listed_on_both_sides(self):
        for path in (os.path.join(ROOT, "package", "emu_portable.spec"),
                     os.path.join(ROOT, "package", "gen_manifest.py")):
            dirs = _literal(path, "DATA_DIRS")
            self.assertIn("skills", dirs,
                          "%s 的 DATA_DIRS 少了 skills —— DSL 模板会全找不到"
                          % os.path.basename(path))

    def test_seed_dirs_include_skills(self):
        sys_dirs = _literal(os.path.join(ROOT, "package", "entry.py"),
                            "SEED_DIRS")
        self.assertIn("skills", sys_dirs)
        pre = _literal(os.path.join(ROOT, "package", "entry.py"),
                       "MAP_PREFIXES")
        self.assertIn("skills", pre,
                      "skills 不在 MAP_PREFIXES 里 → 冻结态按 BUNDLE 解析时映射不到 HOME")


if __name__ == "__main__":
    unittest.main()
