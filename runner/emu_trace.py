# -*- coding: utf-8 -*-
"""S1-A4：结构化 trace（JSONL）。

## 目标

把"一次运行发生了什么"变成**机器可读**的逐事件流，而不是只有给人看的
中文日志。这样三件事才成立：

1. **定位**：出问题时按 code/phase 过滤，不用肉眼翻几百行日志。
2. **回放**：同一份 trace 可以在无 adb 的环境下重放决策（S1-A7 的基础）。
3. **对比**：影子模式下新旧引擎的 trace 直接 diff（S1-A8 的基础）。

## 行格式

每行一个 JSON 对象，公共字段 + 事件自有字段：

```json
{"ts": 1793964583899, "kind": "step", "seq": 1, "step": "record",
 "quest": "骑冠诺亚", "live": true}
{"ts": 1793964590123, "kind": "fail", "code": "card_stop", "rc": 6,
 "summary": "出卡停止：card_select（现场已存档）", "phase": "card_select",
 "detail": {"reason": "still_card_select"}}
```

- `ts`：epoch 毫秒（与帧文件 mtime 可对齐）。
- `kind`：事件类型（run_start / step / fail / run_end …）。
- 其余字段由调用方给，**不做 schema 校验**（观测层不该因为字段不合规而失败）。

## 硬约束

- **绝不抛异常**。trace 是观测层，坏了只能是"少了一条记录"，不能把战斗
  搞停。写失败时降级为 NullTrace，并在日志里说一次。
- **不许事后补记**。事件必须在决策点当时写；事后根据结果反推会制造
  "当时看见了"的假象（本项目 §46(d) 的教训）。
- **一次决策一条**，不做批量攒写（崩溃时最后一条必须还在盘上，所以 flush）。

## 为什么不复用 logging

`logging` 的默认输出是给人看的自由文本，解析成本高；本项目已有
`log_cb` 走 GUI 日志面板。trace 与它是**并列**的两条通道，互不替代：
人看日志，机器看 trace。
"""

import json
import os
import time


class NullTrace:
    """什么都不做。用于禁用/测试/写盘失败后的降级。"""

    enabled = False

    def emit(self, kind, **fields):  # noqa: D102 - 刻意 no-op
        return None

    def close(self):
        return None


class JsonlTrace:
    """逐行 JSON 的事件流写入器。"""

    enabled = True

    def __init__(self, path):
        self.path = path
        self._fh = None
        self.count = 0
        self.error = None
        try:
            d = os.path.dirname(path)
            if d:
                os.makedirs(d, exist_ok=True)
            # utf-8（非 sig）：trace 是我们自己产的，不需要 BOM；
            # 行分隔符用 \n（Windows 上也用 \n，避免 parse 端要处理 \r）。
            self._fh = open(path, "w", encoding="utf-8", newline="\n")
        except OSError as e:
            # 写不进去就降级——但要把原因留下，否则"没有 trace"会被误读成
            # "这一轮没发生任何事"。
            self.enabled = False
            self.error = "打开 trace 失败: %s" % e

    def emit(self, kind, **fields):
        """写一条事件。任何异常都被吞掉并降级。"""
        if not self.enabled or self._fh is None:
            return None
        rec = {"ts": int(time.time() * 1000), "kind": kind}
        rec.update(fields)
        try:
            self._fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._fh.flush()      # 崩溃时最后一条必须在盘上
            self.count += 1
        except Exception as e:    # noqa: BLE001 - 观测层不许中断主流程
            self.enabled = False
            self.error = "写 trace 失败: %s" % e
        return None

    def close(self):
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:     # noqa: BLE001
                pass
            self._fh = None

    def __del__(self):
        # 兜底：调用方忘了 close 时也别泄漏句柄（异常路径/测试用）。
        self.close()


def open_trace(path=None):
    """建一个 trace；path 为空或建不起来都返回 NullTrace（绝不抛）。"""
    if not path:
        return NullTrace()
    return JsonlTrace(path)


def read_trace(path):
    """读回 trace（测试/回放用）。坏行跳过，不抛。"""
    out = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return out
