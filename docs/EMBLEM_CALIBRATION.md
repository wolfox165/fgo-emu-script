# 纹章标定说明（本关小分类器 P2 v3/v4）

> 位置：`gui/calibrate_emblems.py`（标定工具）＋ `runner/quest_emblem.py`（运行时分类器）
> 设计：`docs/dev/P2_quest_emblem_design.md`　相关单测：`tests/test_quest_emblem.py`
> 本文档日期：2026-09-05（按当前实现版本 v4：核心窗口 + 浮动定位回退）

## 1. 为什么需要纹章标定

同一从者的多张同色指令卡（如午前学姐的两张红卡）**卡面完全相同**，单靠
"色字"（力击=红/迅击=绿/技击=蓝）无法区分哪张是哪张。卡右上角的**指令纹章
（Empress Command Code）徽章**是唯一身份标识——比如"红卡 A 枚=沙海的海市蜃楼、
红卡 B 枚=天之女主人"。计划意图"出红A、不出红B"必须靠徽章区分。

早期方案是"230 枚通用纹章库识别"（Chaldea 图标库 + 模板/蒙版匹配），实测不可行：

- 库图标是白底独立渲染，屏幕徽章是金框内嵌、带发光/描边的游戏渲染——
  **不同源模板不可比**（同名图标 TM_CCOEFF 仅 0.018，屏幕同源模板 1.000）；
- 于是降级为**每关 2~4 类小分类器**：模板必须从**本关屏幕帧**采样，一次性标定。

## 2. 总体原理（一句话版）

**标定 = 给本关的每张指令卡贴一个"身份标签"；运行时 = 逐槽看一眼徽章，说出
它是 A / B / 无纹章 / 不认识。**

两个独立环节：

```
标定（每关一次，1 帧选卡画面）
  candidates.json（扫描 → 人工贴标）→ emblems.json（注册表）+ 模板 PNG
运行时（每回合出卡时）
  find_cards(帧, quest=注册表) → 逐槽：色字判颜色 → 徽章判身份 → resolve 出卡
```

## 3. 标定流程（三步）

前提：先进入本关**一回合选卡界面**（5 张卡齐全、画面静止）抓一帧，
例如 `work/w1_cardsel.png`（1600x900 screencap）。

### 第 1 步：扫描 `scan`

命令行：

```bat
py -3.10 -X utf8 gui\calibrate_emblems.py --frame work\w1_cardsel.png --quest 月光学姐杀狐2T
```

做的事情（`scan_frame`）：

1. `card_find.find_cards(img)` 按**关卡级槽位**（`quests/<关>/quest.json` 的
   `layout.cards/badges`，缺失回退 `keymap.json card_slots_layout`，再回退内置
   `SLOTS`）切出 5 个卡槽，槽心 `x=180+N*320, y=660`；
2. 每个槽做**色字判定**：槽内文字带 `(-95,650)-(95,810)` 的 HSV 色相主占
   （红/绿/蓝/`none`，`_hue_dominant`；固定带判 none 时的 620/680 邻近带兜底）；
3. 按**徽章锚点** `x=255+N*320, y=515` 裁剪 100x140 徽章窗口
   （`WINDOW=(-48,-80,52,60)` 相对锚点），存为 `samples/slot<N>_<颜色>.png`；
4. 与 legacy 库（`gui/card_refs/emblems.json`）做相似度建议（**仅提示**，
   `suggested_name/score`，top≥0.90 且 margin≥0.05 才给出）；
5. 写 `quests/<关>/candidates.json`（每槽：slot/color/file/建议/mark=空）。

产物：`samples/*.png`（5 张裁剪）+ `candidates.json`。

### 第 2 步：贴标（人工，工具不猜）

`candidates.json` 的 `mark` 字段（或 GUI 表格第 5 列）：

| mark 取值 | 含义 |
|---|---|
| `none` | 该槽**无纹章**（每色第一个标 none 的槽会作为该色的"无纹章参照"） |
| `A` / `B` / `C`… | 该槽**有纹章**，token 为该字母（同色内 token 唯一） |
| `A:二天道乐之刀` | token 同上，`:` 后名字仅用于 GUI 展示（可省略） |

命令行快捷贴标（省去手工编辑 JSON，**mark 只填 none / A / B…，槽位以
扫描结果为准**）：

```bat
py -3.10 -X utf8 gui\calibrate_emblems.py --quest 月光学姐杀狐2T --fill "1=A:沙海,2=none,3=B:天之女主人,4=A:花之魔术师,5=none" --apply quests\月光学姐杀狐2T\candidates.json
```

GUI 方式（app2.py「纹章标定…」按钮）：先选一帧选卡画面 PNG（默认 `work/`）→
自动扫描 → 表格填第 5 列（`none` / `A` / `A:名字`）→ OK → 自动应用并刷新注册表。

### 第 3 步：应用 `apply`

`apply_candidates` 生成并用 `QE.save_registry` 写：

```
quests/<关>/
  emblems/<color>_<token>.png     有纹章模板（裁剪即模板，零重采样）
  noem/<color>_ref.png            无纹章参照（每色一张）
  emblems.json                    注册表（schema 见下）
```

> 注意：模板文件恒为 100x140（与运行时窗口完全同几何），不存在
> "跨关模板大于窗口"的问题。

## 4. 注册表 `emblems.json` 字段说明

```jsonc
{
  "quest": "月光学姐杀狐2T",
  "geometry": {
    "badge": [-48, -80, 52, 60],              // 徽章窗口相对锚点（与 card_find 同几何）
    "badges_abs": [[255,515], [575,515], ...], // 5 个徽章绝对锚点（本关实测）
    "core": [32, 8, 96, 120]                   // 可选：核心窗口覆盖（默认 CORE_WINDOW）
  },
  "threshold": {
    "top1": 0.80,          // 第1层：最高模板分 ≥ 此值
    "margin": 0.05,        // 第1层：top1 - top2 ≥ 此值（歧义拒绝）
    "badge_on_max": 0.42,  // 第0层闸门：无纹章参照分 ≤ 此值 ⇒ 有纹章
    "badge_off_min": 0.50, // 第0层闸门：无纹章参照分 ≥ 此值 ⇒ 无纹章
    "scales": [0.90, 0.95, 1.0, 1.05, 1.10]   // 多尺度（渲染抖动 ±10% 容差）
  },
  "no_emblem_refs": [{"color": "blue", "file": "noem/blue_ref.png"},
                     {"color": "green", "file": "noem/green_ref.png"}],
  "emblems": [
    {"id": "A", "token": "A", "color": "red", "name": "沙海的海市蜃楼",
     "name3": "沙海的", "file": "emblems/red_A.png"},
    {"id": "B", "token": "B", "color": "red", "name": "天之女主人(待确认)",
     "name3": "天之女", "file": "emblems/red_B.png"}
  ]
}
```

要点：

- **token 按颜色空间独立**（红 A 与蓝 A 互不冲突）；`id` = `token`（策略引用用）；
- `name3` = 名字前 3 字（GUI 下拉展示）；名字可后补，运行时不影响判定；
- **只有"同色多纹章"的颜色才需要模板**（本关红色 2 枚 → red_A/red_B；
  蓝/绿各 1 张无纹章卡 → 只需 noem 参照，零模板）；
- `geometry.badges_abs` 直存，防 keymap 变更导致历史关卡失效（运行时优先）。

## 5. 运行时分类器怎么判定（`classify_badge`）

输入：帧 + 徽章锚点 (bx,by) + 颜色 + 注册表。输出：
`{emblem_id(token|None), name, name3, score, margin, has_emblem(None/True/False), gate}`。

### 第 0 层：无纹章闸门（每色 1 张参照，先筛掉"没纹章"的卡）

- 用该色无纹章参照，在锚点 `±(90,110)` 大窗内、5 档尺度滑动匹配 → `gate` 分；
- **实测分离**：无纹章同色卡 `0.565~0.748` vs 有纹章卡 `0.308~0.391`，间隙干净；
- 判定：
  - `gate ≥ 0.50` ⇒ 无纹章（直接返回，不碰模板，零开销）；
  - `gate ≤ 0.42` ⇒ 有纹章，进第 1 层；
  - `0.42~0.50` ⇒ 不确定：有模板→交第 1 层复核；无模板→**保守判无纹章**。

### 第 1 层：token 区分（仅同色多纹章才有模板）

- 对同色每枚模板做同样的锚点大窗多尺度匹配 → 各得一分；
- `top1 ≥ 0.80 且 top1 - top2 ≥ 0.05` ⇒ 采信 token；否则**如实报告最强分**
  （不吞 0.0，供诊断）；`has_emblem` 按闸门结果保留。

### 核心窗口（v4，2026-09-05）

模板 100x140 内含**边缘 UI**（左侧橙色暴击星标、顶部充能文字、底部金盾），
卡面浮动/叠加时会把整窗匹配分压到 0.678（真命中）~0.912，与 0.80 阈值交叉
→ 09-04 实机：红 A 未识别 → 只出 2 张卡。修复：匹配一律用**立绘主体子窗**
`CORE_WINDOW=(32,8,96,120)`（相对窗口），实测分离：真命中 `0.844~0.987`、
异模板 ≤0.61、无纹章参照闸门 0.850~0.912 vs 有纹章 0.351~0.382。
非 100x140 的旧模板原样返回（不切核心）。

### 浮动定位回退（`locate_badge`，2026-09-04）

徽章随卡面浮动（实测 y 偏移 -74..+17 / x -49..+8），固定锚点窗口**可能正好
切掉徽章**（差 1px 整窗全空，score 0.000 → 纹章漏检 → 少点一张）。于是：

1. `find_cards` 直接分类未命中 → 在该卡上方 `(bx±200, by-110..by+70)` 用
   核心子窗模板滑窗定位（锚点按核心偏移换算回 100x140 窗口锚点）；
2. 定位后再按定位点重分类；仍无 token → 若定位分 ≥0.72 直接采信定位
   （核心窗分数带比整窗高 ≥0.16，0.72 与无纹章参照分离带 0.35 间隔安全）。

## 6. 下游怎么消费（出卡链）

```
PlanRunner.play_cards
  → find_cards(img, quest=QE.load_registry(quest_dir))     // 逐槽分类
  → build_hand(cards)                                       // strategy.py
  → resolve(hand, picks, np_ready, np_positions)            // 逐条 picks 解析
```

角色（`picks[].role`）与判据：

| role | 判据 |
|---|---|
| `badge` / `emblem` | `emblem_id == token` 且 `color == 指定` 且 `has_emblem is not False` |
| `badge_any` | 该色卡 `has_emblem is True`（任一枚有纹章卡） |
| `no_badge` | 该色卡 `has_emblem is False`（无纹章卡） |
| `color` / `any` / `np` | 与纹章无关 |

- `emblem/badge` **必须显式填 color**（缺省歧义会点错卡，校验强制报错）；
- picks 引用的 token 必须在**本关 emblems.json** 存在（校验：`策略停止`）；
- 铁律：**一场出卡恰好 3 次点击**（np 位算一次）；缺卡走 `missing` 规则，
  `skip` → 不点 & 停止（fewer_than_3），宁可停不错点。

## 7. 阈值什么时候要动 / 什么时候重新标定

| 现象 | 处置 |
|---|---|
| 日志里同槽 `score/margin` 反复卡在 0.68~0.79（命中但不过阈值） | 核心窗口已经兜住；仍低→检查该槽徽章是否被技能按钮/组队栏挂件遮挡（重抓一帧干净选卡画面） |
| 无纹章闸门 `gate` 落在 0.42~0.50 灰色带的大片卡 | 无纹章参照可能取自一张"亮度/悬浮徽章"卡——重新标定时选**卡面最素**的槽做 none 参照 |
| 换 UI 版本后全槽分数系统性下降 | 渲染变了，模板失效——**重新标定**（一帧即可） |
| 某色新增第 2 枚纹章（卡面变化） | 该色补一次扫描 → 贴标 → apply（其余颜色文件不动） |
| 关卡卡面几何变化（活动改卡位） | 重标 `layout.cards/badges`（quest.json / keymap）后重标定 |

## 8. 验证与排查

```bat
REM 1) 单测（真实帧 w1_cardsel.png 闭环：扫描→贴标→apply→分类器复认）
py -3.10 -X utf8 -m unittest tests.test_quest_emblem -v

REM 2) 帧级画像：逐槽颜色/纹章/分数
py -3.10 -X utf8 runner\card_find.py --profile <选卡帧.png>

REM 3) 运行日志（plan_runner 出卡行）
手牌: s1:red-A(0.93) s2:blue-False(0.71) ...   ← token(分数)；False=无纹章（gate 命中）
宝具就绪: np3(1102,238) ...
```

常见坑对照（详见 `docs/dev/LESSONS_20260901.md` §28/§29）：模板窗口必须**贴着实体裁**
（窗口含边缘 UI 会分数漂移交叉）；固定窗口是死区（徽章浮动 → 用定位）；
`TM_CCOEFF_NORMED` 对平坦模板/空白区返回 NaN（→ 统一 `_nan0` 转 0.0，
防"NaN 与阈值比较恒 False 静默未命中"）。

## 9. 与 legacy 路径的关系（过渡期，P5 归档）

`find_cards(img, quest=None)` 不传注册表时走旧路径：`gui/card_refs/emblems.json`
已知模板 + **会话内自动登记**（未识别且与同回合其它卡不相似 → 自动命名 C/D/E…，
仅当次进程有效）+ Chaldea 库自动命名（`emblem_match`，仅提示）。新关卡一律用
注册表路径（`quest=`），legacy 仅保留作过渡，不用于正式计划。
