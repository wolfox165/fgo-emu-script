# -*- coding: utf-8 -*-
"""support_ocr：助战"御主名"的**可选** OCR 精确确认（B2，2026-09-21）。

背景
    用户问："名字这一块是截图匹配的吗？还是转了 ocr？相似度起码要到 95% 以上。"
    答复：v4 之前**是纯截图匹配**（名字窗二值掩码 IoU / CCOEFF），工程内没有任何
    OCR。v4 把"同人跨样式"从 0.742 抬到 0.915 IoU / 0.951 CC（加二维位移搜索），
    错人上限只有 0.650/0.768 —— 即"≥90% 才能命中"这件事已经用图像做到；
    但**图像分数永远不是"文本相等"**，故本模块提供可选的 OCR 文本确认。

★为什么默认关闭（实测，不是猜测）
    本机可用的两条引擎在**本项目这种短名 + 彩色描边字**上都不够可靠：
      1) Windows.Media.Ocr（系统自带，zh-Hans-CN，零依赖零模型）
         实测（tests/fixtures 助战帧，名字窗 ×2 放大，raw / 二值化 / 灰度预处理）：
           水银 → ''       绾红绫 → ''       虾仁炒面 → ''
           超级无敌我爱你 → '超 级 无 敌 我 岩 你 ！'（错字）
         短名几乎全部返回空 → 不可用。
      2) RapidOCR（PP-OCR onnx，需 onnxruntime + 模型，装完 ≈ +60~80MB 进 exe）
         实测：虾仁炒面 ✓ / 超级无敌我爱你 ✓（长名准）；但
           水银 → '水铂'（错字）、 单字名/部分行 → 空或乱码
         若把它当"精确确认"，会把**真好友判成陌生人**（假阴性 → 流程停下），
         更危险的是两个不同短名可能被 OCR 读成同一个串（假阳性 → 又点错人）。

    因此：默认 `keymap.loop.support_ocr` 未开 → `confirm()` 恒返回 None，
    匹配行为与 v4 图像判据**完全一致**（零回归）；开启后也**只作否决**：
      · 只在图像判据已经命中时调用（每页最多一次，不拖慢遍历）；
      · 任一侧读不出文本 / 读出多段 → 返回 None（不否决，交回图像判据）；
      · 只有"两侧都读出且归一化后不相等"才返回 False（否决该行）。
    这样 OCR 永远不会**新增**一个点击，只可能收紧。
"""
import os
import re
import sys
import unicodedata

sys_path = os.path.dirname(os.path.abspath(__file__))

#: 已探测结果缓存：(engine_name_or_None, 说明)
_STATUS = [None, None]
_IMPORT_ERR = {"winsdk": None, "rapidocr": None}

#: 规范化时剔除的符号（UI 里御主名会带 ♥ ★ 等装饰；OCR 可能把它读成标点）
_STRIP_RE = re.compile(r"[\s\u3000·・.,，。！!?？~～♥♡★☆◆◇■□▲△○●※＊*\-_—–:：;；'\"“”‘’()（）\[\]【】<>《》|/\\]+")


def normalize(text):
    """御主名归一化：全角→半角、去空白与装饰符号、大小写统一。

    只用于"两个串是否同一个名字"的判定，不写回界面。
    """
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", str(text))
    s = _STRIP_RE.sub("", s)
    return s.strip().lower()


def _try_winsdk():
    try:
        from winsdk.windows.globalization import Language          # noqa: F401
        from winsdk.windows.media.ocr import OcrEngine             # noqa: F401
    except Exception as e:                                          # noqa: BLE001
        _IMPORT_ERR["winsdk"] = repr(e)
        return None
    try:
        from winsdk.windows.media.ocr import OcrEngine
        from winsdk.windows.globalization import Language
        for tag in ("zh-Hans-CN", "ja", "en-US"):
            if OcrEngine.try_create_from_language(Language(tag)) is not None:
                return "winsdk-ocr(%s)" % tag
    except Exception as e:                                          # noqa: BLE001
        _IMPORT_ERR["winsdk"] = repr(e)
    return None


def _try_rapidocr():
    try:
        import rapidocr_onnxruntime                                   # noqa: F401
    except Exception as e:                                          # noqa: BLE001
        _IMPORT_ERR["rapidocr"] = repr(e)
        return None
    return "rapidocr-onnxruntime"


def engine_status():
    """返回 (engine_name 或 None, 说明文本)。结果缓存（探测含 import，别每帧调）。"""
    if _STATUS[0] is not None:
        return _STATUS[0], _STATUS[1]
    name = _try_winsdk() or _try_rapidocr()
    if name:
        _STATUS[0], _STATUS[1] = name, "已发现 OCR 引擎：%s" % name
    else:
        _STATUS[0], _STATUS[1] = "", (
            "未发现可用的 OCR 引擎（winsdk: %s；rapidocr: %s）"
            % (_IMPORT_ERR["winsdk"] or "-", _IMPORT_ERR["rapidocr"] or "-"))
    return _STATUS[0], _STATUS[1]


def read_name(img):
    """对单张名字窗裁剪做 OCR，返回**单行文本**或 None（读不出/多段/异常）。"""
    name, _ = engine_status()
    if not name or img is None or getattr(img, "size", 0) == 0:
        return None
    try:
        import cv2
        import numpy as np
        up = cv2.resize(img, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        if name.startswith("winsdk"):
            return _read_winsdk(up)
        if name.startswith("rapidocr"):
            return _read_rapidocr(up)
    except Exception:                                               # noqa: BLE001
        return None
    return None


def _read_winsdk(bgr):
    import asyncio
    import os as _os
    import tempfile
    import cv2
    from winsdk.windows.globalization import Language
    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.media.ocr import OcrEngine
    from winsdk.windows.storage import FileAccessMode, StorageFile

    fd, p = tempfile.mkstemp(suffix=".png", prefix="emu_ocr_")
    _os.close(fd)
    try:
        ok, buf = cv2.imencode(".png", bgr)
        if not ok:
            return None
        with open(p, "wb") as f:
            f.write(buf.tobytes())
        for tag in ("zh-Hans-CN", "ja", "en-US"):
            eng = OcrEngine.try_create_from_language(Language(tag))
            if eng is None:
                continue
            text = asyncio.run(_winsdk_ocr(eng, p))
            if text:
                return _one_line(text)
        return None
    finally:
        try:
            _os.remove(p)
        except Exception:
            pass


async def _winsdk_ocr(eng, path):
    from winsdk.windows.graphics.imaging import BitmapDecoder
    from winsdk.windows.storage import FileAccessMode, StorageFile
    f = await StorageFile.get_file_from_path_async(path)
    s = await f.open_async(FileAccessMode.READ)
    dec = await BitmapDecoder.create_async(s)
    bmp = await dec.get_software_bitmap_async()
    res = await eng.recognize_async(bmp)
    return res.text or ""


def _read_rapidocr(bgr):
    import rapidocr_onnxruntime
    global _RAPID
    try:
        _RAPID
    except NameError:
        _RAPID = None
    if _RAPID is None:
        _RAPID = rapidocr_onnxruntime.RapidOCR()
    res, _elapse = _RAPID(bgr)
    if not res:
        return None
    return _one_line(" ".join(t[1] for t in res))


def _one_line(text):
    """OCR 结果可不可以当"这就是名字"用：必须非空且只有一行文本。"""
    text = (text or "").strip()
    if not text:
        return None
    if "\n" in text:
        return None                       # 多段 = 读到了额外 UI，不足为凭
    return text


def confirm(name_crop, ref_name_crop):
    """OCR 文本确认。返回 True / False / None。

    None = 不作判断（未启用、无引擎、任一侧读不出、两侧同为多段/空）——
           即"把决定权完全交回图像判据"，因此本函数**永远不会新增点击**。
    False = 两侧都读出了文本且归一化后**不相等** → 该行否决。
    True  = 两侧都读出且相等（仍不会绕过图像判据，调用方已经命中才会问到这里）。
    """
    if not enabled():
        return None
    a = read_name(name_crop)
    b = read_name(ref_name_crop)
    if a is None or b is None:
        return None
    # 多行/多段 = 读到了名字以外的 UI（等级、最后登录…），不足为凭。
    # 这里再挡一次（不依赖各引擎包装记得调 _one_line），因为 normalize 会把
    # 换行当空白吃掉——那种"两侧都是同一坨多行垃圾"的情形会造成假通过。
    if "\n" in a or "\n" in b:
        return None
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return None
    return na == nb


def enabled():
    """是否启用 OCR 确认：`keymap.loop.support_ocr` = "on"/true/1 才启用。

    默认关闭（原因见模块 docstring 的实测表）。keymap 读不到时按关闭处理。
    """
    try:
        km = _load_keymap_cached()
        v = (km.get("loop") or {}).get("support_ocr")
        if isinstance(v, bool):
            return v
        return str(v).strip().lower() in ("on", "true", "1", "yes", "开启")
    except Exception:                                               # noqa: BLE001
        return False


_KM = [None]


def _load_keymap_cached():
    if _KM[0] is None:
        import json
        with open(os.path.join(sys_path, "keymap.json"), "r",
                  encoding="utf-8-sig") as f:
            _KM[0] = json.load(f)
    return _KM[0]


def describe():
    """给 GUI/日志用的一行状态说明。"""
    name, why = engine_status()
    return ("OCR 确认：%s；开关 support_ocr=%s"
            % (name or "不可用", "on" if enabled() else "off")) + \
           ("" if name else "（%s）" % why)
