# 交接：2026-11-12 晚上从这里开始

> **一句话**：S3-1 的欠账**全部结清**（九个原子全可执行，两个需要坐标的都已真机标定并端到端验证）；
> DSL 的五个语义动作、逃生口收口、S3-4b 的**有序兜底链**也都做完了。
> **测试 618 全绿**，分支 `refactor/v2`，HEAD **`97fa8e8`**，已推 NAS `backup`。
>
> 本文取代 `HANDOFF_20261109_next_session.md` 作为"明天先读这个"——
> 那份降为历史记录（§1–§19 是 11-08 → 11-11 的逐段过程，查旧账时看它）。

---

## 1. 三句话现状

1. **九个动作原子全部可执行**：`macro` / `pick` / 技能 / `select_enemy` / `wait_phase` /
   `cancel` / `order_change` / `reread_hand` / `include`。**没有任何 `runnable=False` 的原子**。
2. **DSL 已经收口**：`skills` 只收模板名、`actions` 逃生口**空表**、
   五个语义动作（`cancel`/`wait`/`swap`/`select_enemy`/`reread`）各有字段且顺序固定。
3. **S3-4b 做完前半**：`missing` 支持有序兜底链（多档 `on_shortfall`）；
   **后半（面边界判据）未做，必须真机**。

---

## 2. 今晚（11-11）的七件事

| commit | 内容 |
|---|---|
| `a7bd7a1` | DSL 语义层边界落地（`skills` 拒内联原子、`actions` 只放逃生口 + note、槽补 `token`/`id`、槽数 5→3）+ 五个冠位关 Ⅶ 快照 |
| `b0afd71` | 五个动作语义化（`cancel`/`wait`/`swap`/`select_enemy`/`reread`），**逃生口收口成空表** |
| `87b92ff` | 三个执行器补齐（`play_cancel`/`play_order_change`/`play_reread_hand`）+ 开跑前原子预检 |
| `ba80738` | 换人面板真机标定（6 槽 + confirm + close）+ 标定工具 `calib_order_change.py` |
| `b4a38de` | `cancel` 真机标定（选卡「返回」）+ `play_cancel` 的 `only_phase` 语义 |
| `bc71f4e` | **换人端到端真机验证通过**（1↔4 真的换人成功） |
| `97fa8e8` | S3-4b 前半：`missing` 支持有序兜底链（多档 `on_shortfall`） |

---

## 3. 手里的关键资产（别重复劳动）

### 3.1 真机标定（`gui/keymap.json`）

```json
"cancel":       {"x": 1500, "y": 854, "only_phase": "card_select"}   // 选卡右下「◀ 返回」
"order_change": {"master_skill": 3,
                 "slots": {"1":[171,433],"2":[421,433],"3":[671,433],
                           "4":[921,433],"5":[1171,433],"6":[1421,433]},
                 "confirm": [795, 785], "close": [1529, 176]}
```

两者都**已真机验证**（cancel：进选卡→返回→回 command；order_change：真的把 1 号位换掉了）。

### 3.2 关卡静态数据（`quests/<关>/waves.json`）

| 关 | quest id | 面数 | 合计 HP |
|---|---|---|---|
| 大空洞 | 93000008 | 3 | 51,668（第 3 面 25,416） |
| 剑冠武藏 | 94145407 | 1 | 3,153,860 |
| 枪冠借两宝红宝具 | 94146807 | 1 | 3,531,284 |
| 狂冠海叔 | 94146507 | 1 | 3,600,806 |
| 骑冠诺亚 | 94149807 | 1 | 2,713,490 |
| 杀冠亚兹拉尔 | 94150507 | 1 | 2,050,356 |

**五个冠位关都是最高档 Ⅶ**（用户口径）；两套编号（xx07 / xx37）内容完全一致。
数据由 `runner/quest_data.py --from-chaldea`（免费关）或 `--from-atlas-quest`（活动/冠位）生成。

### 3.3 别删的东西

- **封板副本**：`tests/fixtures/ir_大空洞_20261108_frozen.json`（钉 sha256）——
  等价性测试只认它。**改了它就等于改标准答案**。
- **quest 索引**：`temp/atlas-data/quest_index.json`（15,996 条，3.2 MB，不进仓）+
  `nice_war.json`（24.7 MB）。重建方式：遍历 `wars[].spots[].quests`。
  **注意 `wars[].quests` 恒为空**，别在那里找。

---

## 4. 已经拍死的规则（不要再讨论）

1. `default_shortfall` **不加**（字段名预留；将来若加，缺省值只能是 `stop`）。
2. `wave` 层**暂不加**；`turn` 号全局递增、仅用于显示/排序。
3. 其余 8 关**等全部完成之后再迁**，不批量。
4. `battle.dsl.json` 是**唯一入口**；`plan.ir.json` 是生成物；`plan.json` 是旧格式原件。
5. 逃生口只放"语义层还没有写法"的原子——**现在是空表**。`skills` 只收模板名。
   `macro` **不给 DSL 字段**：8 关迁移时用 `record_to_atoms.py` 把录像段提成 `skills/` 模板。
6. 一回合内展开顺序**固定**：`cancel → wait → swap → skills → select_enemy → reread → cards`。
7. 兜底链语义：逐档尝试、第一个点得到的胜出；链尾 `skip`/`stop` 决定全试完的处置；
   链尾没有终态标记 → `stop`（fail-closed）。

---

## 5. 明天从哪开始（三个入口，按性价比排序）

### 入口 A：8 关迁移（纯离线，零风险）

DSL 侧已收口，可以开始了。步骤：

1. 每关先跑 `record_to_atoms.py` 把录像段提成 `skills/<模板名>.json`；
2. 写 `quests/<关>/battle.dsl.json`（只写模板名 + cards）；
3. 加一条**通用等价性测试**：任意 `quests/<Q>/` 若同时有 `battle.dsl.json` 与 `plan.json`，
   则 `dsl.compile_to_ir(...)` 的产物必须逐原子等于 `actions.plan_from_dict(legacy)` 再
   `templates.expand` 的结果——**先造尺子再迁**，每关迁移就是 10 分钟机械活。

⚠️ 坑：`月光学姐杀狐2T` 有 4 个 `role=badge` 槽（需要 `token`，DSL 已支持）；
`终龙娘90++借杀狐` 是**活动关、已刷完、活动过期后要删目录**；
`娄希三宝具` 是**通用解**（对绝大多数 333 关卡），**不该有 `waves.json`**（有测试钉着）。

### 入口 B：S3-4b 后半 —— 面边界判据（**要真机，7 AP/次**）

判断"还在这一面 / 已进下一面"。可用信号（按可靠性排）：

1. 右上「战斗场次 N/3」——最直接，但要 OCR；
2. 「敌方单位 还剩 N 名」；
3. 敌方血条/立绘数量（CV，最省，但要新判据 + 阈值台账）。

**先把判据做成离线的**（拿 `work/` 里的现场帧当夹具），再上真机；真机每次 7 AP，别瞎试。

### 入口 C：真机验多档兜底链（1 次真机，可和 B 并到同一场）

离线已被 `TestFallbackChain` 钉死逻辑，真机只需验一件最危险的事：
**点了第 1 档之后不要再点第 2 档**（多出一张卡 = 出卡数错 = 停在选卡）。

做法建议：3 回合的计划，第 1 回合故意给一个"第 1 档必空"的链
（例如 `on_shortfall: ["any_red", "any"]`，而手里没有红卡）。

---

## 6. 今天踩的坑（明天的你会想提前知道）

| # | 坑 | 现在怎么办 |
|---|---|---|
| 1 | **探针计划别走 `PlanRunner.run()`**：原子跑完后它还会等 `result` 相位，白等 90s×3，`rc=2 settle_timeout` 看着像失败 | 标定/探针直接调 `runner.play_xxx(atom)` |
| 2 | **换人面板的相位是 `other`**，不是 `popup` | 别拿 popup 判据等它 |
| 3 | **卡片选中没有持久高亮**：按下只有 0.25s 闪光，1s 后逐像素相同 | 判据只能是「进行更替」按钮的亮/灰 |
| 4 | **点卡片就消费换人服技能 CD**，即使最后按 × 取消 | 标定前想清楚这一场要不要留技能 |
| 5 | `strategy.resolve` 顶部原来把"不认识的 missing"一律改成 `stop`，**数组会被静默降级** | 已删（`_normalize_chain` 接管），别再加回来 |
| 6 | 单测别依赖"本机恰好没标定"这种**环境状态** | `km.pop("keymap键", None)` 显式制造"缺标定" |

---

## 7. 环境与铁律（照旧，压缩版）

- **Python 3.10 only**：`py -3.10 -X utf8 ...`（系统 `python` 是 3.14）。
- 模拟器 LDPlayer `emulator-5554`、**1600x900**；adb `<platform-tools>/adb.exe`。
- **绝不消耗圣晶石**；金苹果可用。每次真机战斗 **AP 在开战时扣**（大空洞 7 AP，冠位 40 AP）。
- **fail-closed**：判不准就不点、不猜；新失败路径先在 `runner/reasons.py` 登记 code。
- **测试数只能增不能减**；改 `cv.json` 必须重生成 `docs/THRESHOLDS.md`。
- 每个阶段更新交接文档（项目铁律）。
- 开跑前自检：

```bash
cd "<repo>"
<platform-tools>/adb.exe devices
py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"   # 期望 618 全绿
```

---

## 8. 开口第一句可以这么说

> "接着 S3-4b 后半走：先拿 `work/` 里的现场帧把'面边界判据'做成离线的（战斗场次 N/3 或
> 敌方剩余数量），做成再上真机。顺带把 8 关迁移的尺子（通用等价性测试）先补上。
> 真机今晚先不动。"
