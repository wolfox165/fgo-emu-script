# -*- coding: utf-8 -*-
"""S1-A5：单帧快照（一次决策一张图）+ A7 的帧包（frame pack）底座。

## 要解决的问题

旧实现里"一次决策"会**多次**截图：段内逐手势验证一张、出卡检测一张、宝具位
检测再一张……每张之间隔着 200~800ms，识别器看到的其实是**不同时刻的画面**。
后果是"日志里 np3 就绪、实际点的却是空位"这类无法复现的错位——因为你没法
证明它们看的是同一帧。

A5 把口径钉死：**一次决策 = 一个 `Frame`**（`frame_id` / `ts` / 指纹 hash），
所有识别器（`card_find`、`np_slots_at`、`classify`）只读这一帧；
trace 里每个决策事件都带 `frame` 字段，事后能精确指认"它当时看的是哪张图"。

## 指纹（hash）怎么算

整帧 4.3MB，直接 sha1 每次决策要 ~10ms。这里用**稀疏采样指纹**：
`sha1(img[::16, ::16])`（1600x900 → 100x57）。它不用于防篡改，只用于
"这两条记录是不是同一帧 / 这段回放有没有换帧"，采样足够。

## 帧包（frame pack）

A7 的回放需要"图 + 当时的判断"配对落盘。`FrameRecorder` 写：

```
<pack>/frames.jsonl    每行 {frame_id, file, ts, sha1, w, h, phase, reason, ...}
<pack>/f0001_hand.jpg  帧图（JPEG 85 ≈250KB；PNG 会 2MB，回放不需要无损）
```

只记**决策帧**（出卡检测/宝具位/段手势验证/阶段切换），不记每次轮询——
否则一局 5 分钟就是 400 帧 100MB。
"""

import json
import os
import time


def fingerprint(img):
    """稀疏采样指纹（16px 步长）；取不到图返回空串。"""
    try:
        sub = img[::16, ::16]
        import hashlib
        return hashlib.sha1(sub.tobytes()).hexdigest()[:16]
    except Exception:      # noqa: BLE001 - 指纹只是辅助信息
        return ""


class Frame:
    """一次决策所用的**唯一**那一帧。"""

    __slots__ = ("id", "ts", "img", "sha1", "path", "tag")

    def __init__(self, img, ts=None, path=None, tag="", seq=0):
        self.img = img
        self.ts = float(ts if ts is not None else time.time())
        self.path = path
        self.tag = tag
        self.id = int(seq)
        self.sha1 = fingerprint(img)

    @property
    def frame_id(self):
        return "f%04d" % self.id

    @property
    def shape(self):
        try:
            return tuple(self.img.shape)
        except Exception:      # noqa: BLE001
            return ()

    def info(self):
        """写进 trace 的紧凑描述（不确定的字段一律给，不省略成假 0）。"""
        return {"frame": self.frame_id, "frame_sha": self.sha1,
                "frame_ts": int(self.ts * 1000)}

    def __repr__(self):
        return "<Frame %s %s %s>" % (self.frame_id, self.sha1, self.shape)


def make_frame(img, ts=None, path=None, tag="", seq=0):
    """img 为 None 时返回 None（调用方按"截图失败"处理，不伪造空帧）。"""
    if img is None:
        return None
    return Frame(img, ts=ts, path=path, tag=tag, seq=seq)


class FrameRecorder:
    """帧包写入器（A7 回放素材）。

    - 只记**决策帧**（由调用方决定何时 record）；
    - 图用 JPEG（cv2 编码；没有 cv2/编码失败时退回"复制原 PNG"）；
    - 任何异常都吞掉（观测层不许把战斗搞停）。
    """

    def __init__(self, root, jpeg_quality=85, max_frames=400):
        self.root = root
        self.jpeg_quality = int(jpeg_quality)
        self.max_frames = int(max_frames)
        self.count = 0
        self.skipped = 0
        self.error = None
        self.entries = []
        self.path = os.path.join(root, "frames.jsonl")
        self._fh = None
        try:
            os.makedirs(root, exist_ok=True)
            self._fh = open(self.path, "w", encoding="utf-8", newline="\n")
        except OSError as e:
            self.error = "打开帧包失败: %s" % e
            self._fh = None

    @property
    def enabled(self):
        return self._fh is not None

    def record(self, frame, phase=None, reason="", **extra):
        """记一帧；返回写出的文件名（跳过时返回 None）。绝不抛。"""
        if frame is None or self._fh is None:
            return None
        if self.count >= self.max_frames:
            self.skipped += 1
            return None
        try:
            fn = "%s_%s.jpg" % (frame.frame_id,
                                _safe(reason or frame.tag or "frame"))
            dst = os.path.join(self.root, fn)
            if not _write_jpeg(frame.img, dst, self.jpeg_quality):
                # 退回"原路径复制"（_snap 已经把 PNG 落在 outdir 里）
                import shutil
                if not frame.path or not os.path.exists(frame.path):
                    self.skipped += 1
                    return None
                fn = "%s_%s.png" % (frame.frame_id,
                                    _safe(reason or frame.tag or "frame"))
                dst = os.path.join(self.root, fn)
                shutil.copyfile(frame.path, dst)
            rec = {"frame_id": frame.frame_id, "file": fn,
                   "ts": int(frame.ts * 1000), "sha1": frame.sha1,
                   "w": frame.shape[1] if len(frame.shape) == 3 else 0,
                   "h": frame.shape[0] if len(frame.shape) == 3 else 0,
                   "phase": phase, "reason": reason}
            rec.update(extra)
            self._fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._fh.flush()
            self.count += 1
            self.entries.append(rec)
            return fn
        except Exception as e:     # noqa: BLE001 - 观测层不许中断
            self.error = "写帧包失败: %s" % e
            return None

    def close(self):
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:      # noqa: BLE001
                pass
            self._fh = None

    def __del__(self):
        self.close()


def _safe(name):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in str(name))[:40]


def _write_jpeg(img, dst, quality):
    try:
        import cv2
        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY),
                                             int(quality)])
        if not ok:
            return False
        with open(dst, "wb") as f:
            f.write(buf.tobytes())
        return True
    except Exception:      # noqa: BLE001
        return False


class FramePack:
    """帧包读取器（replay 用）。坏行/缺图一律跳过，不抛。"""

    def __init__(self, root):
        self.root = root
        self.path = os.path.join(root, "frames.jsonl")
        self.entries = []
        self.skipped = 0
        self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        self.skipped += 1
                        continue
                    p = os.path.join(self.root, rec.get("file") or "")
                    if not rec.get("file") or not os.path.exists(p):
                        self.skipped += 1
                        continue
                    rec["_path"] = p
                    self.entries.append(rec)
        except OSError:
            pass

    def __len__(self):
        return len(self.entries)

    def load(self, idx):
        """读第 idx 帧（numpy BGR 或 None）。"""
        try:
            import phase_detect as pd
            return pd.load_frame(self.entries[idx]["_path"])
        except Exception:      # noqa: BLE001
            return None
