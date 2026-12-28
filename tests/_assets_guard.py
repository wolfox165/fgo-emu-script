# -*- coding: utf-8 -*-
"""Open-source tree guard: skip whole test modules when shipped-excluded assets are missing."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def require_assets(*relpaths):
    """Raise unittest.SkipTest when any required asset directory/file is missing.

    Called at test-module import time so unittest records the module as skipped
    instead of failing on FileNotFoundError. See docs/ASSETS.md for how to
    prepare the private assets locally.
    """
    missing = []
    for rel in relpaths:
        if not os.path.exists(os.path.join(ROOT, rel)):
            missing.append(rel)
    if missing:
        raise unittest.SkipTest(
            "缺少素材/夹具（不入库，按 docs/ASSETS.md 自采）：" + ", ".join(missing)
        )
