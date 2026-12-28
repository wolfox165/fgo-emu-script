# Emu-Script v2 重构想法草案（待审核）

> 日期：2026-10-18 · 状态：**草案 v0.1，只提方案，未改任何代码** · 审核人：你
> 依据：`Work\Emu` 现行代码（v1.27.3，核心 Python ≈ 9000 行 / 离线 264 项测试）、
> `KnowledgeBase\projects\emu-script.md`、现场帧实测、以及 FGA / FGO-py / MaaFgo 源码。
> 目标：**效果不变**的前提下，把"大量写死"的流程换成可配置、可解释、可回退的架构，
> 并落地两个新能力：① 缺卡时先换卡（御主/从者技能）再出卡；② 同色卡按从者区分。

---

## 0. 一页结论

三条主线，一条方法论：

1. **录放回放 → 声明式战斗意图 + 运行时求解**
   技能不再是"第 1.8 秒点 (590,720)"，而是"对 2 号从者放 1 技能，条件是第 1 面且技能可用"；
   出卡不再是"固定 3 个 pick"，而是"这一回合我要什么（宝具/蓝卡/某从者的卡/连锁），
   由求解器从 5 张里选 3 张并排序"。
2. **卡色 + 纹章 → 卡身份**
   卡面聚类（同从者，零标定）→ 从者归属（模板自动采集）→ 语义属性（克制/抵抗、暴击星、
   封印/眩晕、助战标记、宝具）。这是"不同从者同色卡可区分"的正解，且顺带解锁 brave chain。
3. **绝对坐标 + 每关一份参数 → 设备档案 + 锚点自定位 + 配置继承**
   常量不消灭，但收敛到一处、由标定产出、带来源与回归测试。
4. **方法论：新架构 + 旧资产，绞杀式替换**
   重写"决策与执行"，保留"已验证的判据、现场帧、结算/助战/AP 流程、打包与测试基建"。
   不做大爆炸重写（会丢掉 27 轮踩出来的边界）。

两个需求的落点：

- **换卡**：新增"手牌操作事务"——取消选卡 → 御主/从者技能 → 重新攻击 → 重读手牌 → 再决策；
  带预算、失败分类、不可用降级。
- **卡区分**：先做零标定聚类就能解决"同色不同从者"；从者归属做成一次性队伍预设或
  战前自动采集（FGA 做法），把"红1/红2"变成"红-美狄亚 / 红-尼莫"。

> 旁证：MASH（Rust + Tauri + Python sidecar，31★，MIT，2026-10 仍在更新）已经把这条路走通——
> 归一化坐标、资产库卡面归属、三卡规则、场景 `m/n`、fallback 注册表、故障注入。
> 说明下面的架构选型不是纸上谈兵，详见 §6。

---

## 1. 现状核查（先对齐事实，不带评价）

### 1.1 规模与基线（2026-10-18 实测）

| 项 | 数值 |
|---|---|
| 核心代码 | `gui/battle_loop.py` 2098 行、`gui/app2.py` 1310、`runner/plan_runner.py` 1175、`runner/import_record.py` 669、`runner/phase_detect.py` 636、`gui/strategy.py` 426、`runner/card_find.py` 379 … 合计 ≈ 8984 行 |
| 离线测试 | **264 项通过 / skip=1，107 秒**（`python -m unittest discover -s tests`） |
| 关卡 | 5 个：剑冠武藏、狂冠海叔、娄希三宝具、骑冠诺亚、月光学姐杀狐2T |
| 关卡配置 | 4 份 `quest.json`，**几何/宝具位逐字相同**（复制粘贴）；月光关没有 `quest.json`（走 keymap 回退） |
| 全局参数 | `gui/keymap.json` 30 个顶层键，其中 `loop` 一个键下 55 个子键（助战/AP/结算/超时） |
| 现场帧 | `tests/fixtures` 35 张；`work/` 证据库另有大量现场帧（gitignore） |

### 1.2 四类"写死"（这是重构的正题）

| 类型 | 典型例子 | 位置 | 现在为什么必须写死 | 重构后应归到 |
|---|---|---|---|---|
| **几何** | 技能九键 a–i、5 个卡槽中心、5 个徽章锚点、np1–np3、3 个敌人点、结算通用序列、AP 果实行、助战行带 | `keymap.json`、`quest.json`、`phase_detect.py`、`battle_loop.py` | FGO UI 固定、坐标只信实测 | 设备档案 + 锚点自定位 + 关卡 profile（只存 diff） |
| **流程** | plan 只有 `record` / `cards` 两类步骤；一回合 = 1 段录像 + 1 行出卡；出卡必须恰好 3 个 pick；`missing` 只有 7 种；BACK 每场最多 1 次；overlay 试探只有 30/60/90s 三个点 | `strategy.py`、`plan_runner.py` | 上一代模型只能理解"顺序 + 固定动作" | 战斗脚本 DSL（条件/动作/期望）+ 动作原子库 |
| **判据** | 阶段阈值（bright/卡桶/攻击盘/模板分）、宝具位 gold/pale、助战 IoU/CC/头像、AP 名称带 0.85、纹章 0.80/0.42/0.50 | `phase_detect.py`、`card_find.py`、`quest_emblem.py`、`battle_loop.py` | 每条都在现场帧上分离过 | 统一的"判据对象"：值 + 样本 + 来源 + 回归 |
| **时间** | 段首/段尾 30/40s、出卡 20s、静置 3s/12s、离开选卡 20s、终态 300s、试探 30/60/90s | `plan_runner.py` | 动画时长不可预测，只能靠经验值 | 事件等待为主、超时只为兜底（见 D8） |

**评价**：这些常量大多带现场证据注释（例如 np 的 gold/pale 双通道、好友申请的"绝不点 (1389,798)"），
**这是资产，不是债**。真正的问题是：散落在 3 个 JSON + 5 个 Python 文件里、每关复制、
改一个要人工回归、没有机器可读的来源。重构要做的是"收敛 + 可标定 + 可回退"，不是把常量清零。

### 1.3 两个新需求的根因（为什么现在做不到）

**① 缺卡只能出卡，不能换卡**

- `strategy.resolve()` 是**纯匹配函数**：输入手牌 + picks，输出 3 个目标；它没有"动作"概念，
  也没有"重试/换牌"的语义。
- `plan_runner.play_cards()` 只有一条路：等 command → 点攻击 → 读手牌 → resolve → 点 3 张。
  缺卡时只有 `missing` 的三种结局：`stop`、`skip`（点不满 3 张 = 卡死）、`any_*`（同色兜底）。
- `plan.json` 的 schema 没有 `if/else`、没有循环、没有"失败后做什么"。
- 因此"用御主技能/从者技能换卡"在当前架构里**没有可插入的位置**——不是没写，是无处可写。

**② 不同从者的同色卡无法区分**

- `card_find.find_cards()` 每槽输出：`color`（HSV 色字）+ `crest/emblem`（卡面固定窗口小分类器，
  每关 2~4 个模板）+ `order`（同色出现次序）。
- `resolve()` 里 `role=color` 取的是**第一个匹配槽**（slot 升序 = 从左到右）；
  `role=badge` 依赖每关人工标定的纹章模板；没有纹章/没标定的卡就只能按位置。
- 代码里**没有"这张卡属于哪个从者"的概念**。所以"红卡"只能表达为"任意红卡"或"红-A/红-B"，
  不能表达为"美狄亚的红卡"。

**现场帧实测（今天做的，作为可行性证据）**

在 `tests/fixtures/cardsel_noah_b03_ok.png` 上取卡面中段 ROI（y 500–640，半宽 80，±6px 位移搜索）：

| 卡对 | 画面内容 | 灰度 NCC |
|---|---|---|
| 卡 1 ↔ 卡 3 | 同一从者（美狄亚） | **0.842** |
| 卡 2 ↔ 卡 5 | 同一从者（尼莫） | **0.996** |
| 其余 8 对 | 不同从者 | **≤ 0.398** |

同一帧还能看到：卡 4 右上角有绿色 **「+ 助战」** 标记；卡 2/5 有红色 **「克制」**、卡 4 有蓝色 **「抵抗」**；
每张卡左上角有 **暴击星百分比**（20% / 100% / 30% …）。这些现在都没被用上。

另一张 `cardsel_noah_b09_fail.png` 里，**4 张卡面与同一从者一致**（相似度 0.85–0.98），
超过常规"每个从者 3 张"的上限。无论原因是特殊关卡还是采集异常，都说明：
**卡面聚类必须带规则校验和降级，不能只信相似度。**

### 1.4 可复用资产（重构时不要推倒）

| 资产 | 为什么保留 |
|---|---|
| `phase_detect.py` 的特征/阈值 + `tests/fixtures` 现场帧 | 27 轮调出来的分离度，重写等于重踩 |
| `card_find.py` 的 HSV 色字分类 | 色卡识别本身稳（5/5 命中），问题只在"身份" |
| `quest_emblem.py` 的纹章小分类器 | 作为身份判据之一保留（tie-breaker） |
| `battle_loop.py` 的结算/助战/AP 流程（≈1100 行，699–1771） | 好友申请、编制限制、AP 四档、战利品页…边界最密 |
| `adbwrap.py`、`package/entry.py` 路径映射、`accept_exe.py` | 打包/设备通道已验证，与架构无关 |
| 264 项测试 + FakeAdb + 帧夹具 | 重构的安全网，先扩再改 |
| Chaldea 资产管线（纹章库 230 枚 + `build_chaldea_lib.py`） | 同一套管线可扩成**卡面资产库**（MASH 的 `card_servant_{ascension}.png` 同型），比战前采集省交互 |
| GUI 的交互形态（计划树/标定/助战参照） | 用户已经会用；换的是数据模型，不是操作习惯 |

---

## 2. 重构原则与边界

### 2.1 效果等价基线（必须逐条保持）

| # | 行为 | 现状实现 | v2 要求 |
|---|---|---|---|
| 1 | 进关 → 助战筛选（名字+头像，滚动/刷新/排序弹窗） | `battle_loop._support_select` | 行为不变，识别器可替换 |
| 2 | AP 回复弹窗 + 四档果实 + 不点圣晶石 | `_handle_ap_dialog` | 不变，且预算表里圣晶石恒为 0 |
| 3 | 编制限制弹窗 / 好友申请弹窗 / 战利品页 / 羁绊提升 / 未知面板 | `_settlement_*` | 不变，"绝不点申请好友"变成不变量测试 |
| 4 | 结算期 BACK 每场最多 1 次、仅模态面板 | `_finish_result_flow` | 不变 |
| 5 | 连续出击 / 单场关闭 | `_repeat_dialog` | 不变 |
| 6 | 失败 → 撤退；绝不令咒/圣晶石 | `_battle_once` | 不变，执行层不提供入口 |
| 7 | 未知静止界面 → 停止保留现场 | 多处 | 不变，且要有明确 reason |
| 8 | 出卡恰好 3 击（宝具位也算） | `play_cards` | 不变，加"选中态"逐击验证 |
| 9 | 宝具位 np1–np3（gold + pale 双通道） | `np_slots_at` | 判据保留，参数进 profile |
| 10 | record 段回放（技能/选敌/攻击） | `play_segment` | 保留为 `macro` 动作，且可自动语义化 |
| 11 | 关卡管理（新建/复制/改名/删除归档） | `quest_config` | 不变，数据模型升级 + 迁移 |
| 12 | 单文件绿色 exe + 数据落 exe 同目录 | `package/entry.py` | 不变，加 schema 版本与迁移 |
| 13 | dry 演练 / live 实跑 / 失败截图存档 | `plan_runner --live` | 不变，dry 升级为"帧回放" |
| 14 | 264 项离线测试 | `tests/` | 不减少；新增测试只增不减 |

### 2.2 安全铁律（不可协商，写进执行层而非文档）

1. 战斗失败永远选「撤退」，绝不令咒、绝不圣晶石。
2. 非好友结算界面只点左下「结束」，**绝不点右下「申请好友」**（与通用推进键同键区）。
3. BACK 只在 card_select / popup / 结算模态面板；报酬页绝不发。
4. AP 只按档位点果实，**不存在**自动用圣晶石的路径。
5. 未知静止界面 → 停止一切操作，保留现场等人工。
6. 只走视觉 + adb 注入；不碰内存、不抓包、不改游戏文件。
7. 每次"资源消耗"（洗牌、令咒、果实、石头）必须在预算表里，默认 0 的永不自动花。

### 2.3 设计原则

1. **新架构、旧资产**：架构层干净重写；阈值/帧/流程作为"资产"迁移，不重造。
2. **数据与代码分离**：每关只允许数据文件（profile + battle script），**禁止每关 Python**；
   加一条 lint（`quests/*/**.py` 出现即失败）。
3. **单帧决策**：一次决策只取一张截图，所有识别基于同一帧（避免"手牌帧和 np 帧不是同一刻"）。
4. **决策可解释**：每个动作输出 `trace`（候选、分数、拒绝原因、证据路径），日志可机读。
5. **常量三件套**：每个阈值/坐标有 `default` + `provenance`（哪张帧/哪天）+ `regression`（哪条测试）。
6. **fail-closed + 有界自愈**：不确定就停/降级，自愈次数有上限，绝不做"猜着点"。
7. **影子先行、按关切换、随时回退**：新引擎先只观察不注入，对比通过再按关启用。
8. **不引入重依赖**：MaaFramework 只借概念，不引入 C++/DLL 运行时；OCR 只做可选增强。
9. **对模型友好**：引擎只写一次，后续需求用数据表达；每份数据都有 schema、示例、校验和回放测试——
   后续模型改的是 20 行 YAML，不是 2000 行 `battle_loop.py`。
10. **unknown ≠ negative**：识别不到就是"未知"，不能当"不满足/未就绪"（MASH 宝具文档的明确规则）。
11. **不跨信号兜底**：亮度、数字、卡面各自有明确判据，不互相"救活"——否则假阳性会被另一通道洗白。
12. **每条 fallback 都有移除条件**：登记 primary / fallback / 移除条件，primary 稳定后删除 fallback
    （MASH `docs/fallbacks.md` 的做法，直接抄）。
13. **模板缺失 ≠ 未匹配**：模板缺失/损坏立即停止识别与点击，**绝不降级到坐标兜底**；
    分数不可计算时记 `null/UNKNOWN`，不压成 0（0 会被误读成"确实没匹配上"）。
    注：现有 `_nan0` 把 NaN 压成 0.0，v2 改为 UNKNOWN + 告警，并保留"未匹配"与"无法计算"两种语义。

### 2.4 明确不做（防止范围膨胀）

- 不做内存读取/协议抓包/改游戏文件（维持视觉 + 注入路线）。
- 不做多开/多账号并发（先单实例）。
- 不做"自动加好友/自动用圣晶石/自动令咒"（铁律）。
- 不把 MaaFramework 作为运行时依赖；不引入需要常驻服务的架构。
- 不追求"完全无脚本的 AI 自动战斗"作为主链路（可作为 P2 可选实验）。

---

## 3. 目标架构

```
                        ┌──────────────────────────────┐
                        │  GUI：脚本编辑器 / 标定台 / 监视 │
                        └───────────────┬──────────────┘
                                        │
┌─────────────┐   ┌─────────────┐   ┌───▼──────────┐   ┌──────────────┐
│ 设备与几何   │   │ 感知         │   │ 世界模型      │   │ 决策          │
│ device      │──▶│ capture     │──▶│ BattleState  │──▶│ BattleScript │
│ anchors     │   │ phase       │   │ (单帧快照)    │   │ CardSolver   │
│ layout      │   │ hand/lineup │   │              │   │ HandFixer    │
└─────────────┘   │ skills/enemy│   └──────┬───────┘   │ SafetyPolicy │
                  └─────────────┘          │           └──────┬───────┘
                                           │                  │
                                  ┌────────▼──────────────────▼────────┐
                                  │ 执行 Executor：动作原子 + 事务 + 验证  │
                                  │（tap/技能/换人/攻击/出卡/取消/等待）   │
                                  └────────┬───────────────────────────┘
                                           │
                                  ┌────────▼─────────────┐
                                  │ adb / 模拟器（既有）   │
                                  └──────────────────────┘

横向：观测（JSONL trace + 帧包 + 回放器）· 标定（正负样本 + 阈值扫描）· 回归（黄金样本）
```

| 层 | 模块（建议） | 职责 | 关键接口 |
|---|---|---|---|
| 设备/几何 | `emu2/geometry` | 设备档案、归一化坐标、锚点自定位、关卡布局继承 | `DeviceProfile.resolve(x,y)`、`Anchors.locate(img)` |
| 感知 | `emu2/perception` | 截图、阶段、手牌、场上从者、技能可用、敌人 | `snapshot() -> Frame`、`read_hand(frame) -> Hand` |
| 世界模型 | `emu2/world` | 回合/波次/位次/资源/历史；只被"确定事件"更新 | `BattleState`（不可变快照 + `apply(event)`） |
| 决策 | `emu2/policy` | 脚本解析、卡牌求解、手牌兜底、安全策略 | `decide(state) -> Decision` |
| 执行 | `emu2/exec` | 动作原子、事务、验证、失败分类 | `run(action) -> ActionReport` |
| 编排 | `emu2/app` | 战斗 FSM + 局外 FSM（结算/助战/AP/连续出击） | `BattleRuntime`、`OutOfBattleRuntime` |
| 工具 | `emu2/tools` | 标定、回放、报告、迁移 | `calibrate`、`replay`、`migrate` |
| GUI | `emu2/gui`（复用 PySide6） | 脚本编辑、标定、监视 | 与 policy 同一套 schema |

三个"硬契约"：

1. **Decision = {trace, candidates, chosen, why}**；每个候选带分数和被拒原因。
2. **ActionReport = {ok, reason, observed_phase, evidence}**；`reason` 是枚举，不是自由文本。
3. **一次决策一张图**：`Frame` 带 `ts/frame_id/hash`；所有识别器只读这一帧。

### 3.1 三条候选路线（为什么选 B）

| 路线 | 做法 | 优点 | 缺点 | 结论 |
|---|---|---|---|---|
| **A. 补丁式** | 在现有 `plan.json` 上增加 `if missing` / `shuffle` 步骤，保留固定 picks | 改动最小、见效快 | 仍是"每关一套硬编码"；条件组合爆炸；GUI/测试越来越难 | 不采纳（只能救急） |
| **B. 声明式 + 运行时求解**（推荐） | DSL + 动作原子 + 卡牌求解 + 手牌兜底链 | 效果可等价、可解释、可测试；新关零代码；老关可迁移 | 要先建基座；有迁移成本 | **采纳** |
| **C. 规划器/自动战斗** | 只给目标与约束，引擎自己搜动作序列 | 最灵活 | 不可预测、难复现、难验收，与"效果相同"冲突 | 作为 P2 可选模式，不做主链路 |

> B 的关键不是"多写一个配置文件"，而是把**决策**从**执行**里拆出来：
> 今天 `play_cards()` 同时负责"看牌、选牌、点击、等动画"，v2 里这四件事分属感知/策略/执行/编排，
> 才能做到"同一套引擎，换一份脚本就是另一关"。

---

## 4. 想法清单（逐条审核；P0=地基，P1=本期，P2=后续）

### A. 工程与流程

| ID | 想法 | 做法要点 | 借鉴 | 优先级 | 风险/备注 |
|---|---|---|---|---|---|
| A1 | 冻结 legacy 基线 | 把 v1.27.3 打成 tag/目录快照，exe 与 264 测试留档；新代码不得改 legacy 行为 | 通用 | P0 | 低 |
| A2 | 绞杀式接入 | 新引擎 `emu2/` 与 `runner/` 并存；按关开关 `engine: v2`；不通过一键切回 | 绞杀者模式 | P0 | 中：需要双跑期 |
| A3 | schema 版本 + 迁移器 | 所有 JSON 加 `schema_version`；`migrate.py` 旧 plan/quest/keymap → 新格式 | DB 迁移 | P0 | 中：迁移要可逆 |
| A4 | 单帧快照 | 一回合一张图，识别全在同一帧；帧号/时间戳写 trace | FGA `useSameSnapIn` | P0 | 低 |
| A5 | 失败分类学 | 把 rc=6 拆成 `skill_unavailable` / `hand_short` / `card_identity_unknown` / `no_progress` 等 20+ reason，每类有处置 | FGA `ExitReason` | P0 | 低，收益大 |
| A6 | 结构化决策日志 | JSONL：候选/分数/拒绝原因/帧路径；另出人读摘要；**证据用决策时那一帧，不重新截图替代**；无效分数记 `null` | FGA `ScriptLog`；MASH `recognition_diagnostics` | P0 | 低 |
| A7 | 帧序列回放 harness | `replay.py --frames <dir> --script <json>`，无 adb 重放感知+决策，与黄金结果 diff | 游戏引擎 replay | P0 | 中：需要帧包规范 |
| A8 | 影子模式 | 新引擎只读帧、只输出决策不注入；与旧引擎逐回合对比（目标槽/点击点/阶段） | 灰度发布 | P0 | 低 |
| A9 | fallback 注册表 | 每条兼容路径登记 primary / fallback / 移除条件；primary 稳定即删 fallback，防"兜底永久化" | MASH `docs/fallbacks.md` | P0 | 低，治理收益大 |

### B. 几何与标定

| ID | 想法 | 做法要点 | 借鉴 | 优先级 | 风险/备注 |
|---|---|---|---|---|---|
| B1 | 设备档案 + 归一化坐标 | `device.json`（分辨率/DPI/缩放/安全区）；逻辑坐标 0–1，渲染时换算 | MaaFgo `coords.py`（1280×720） | P1 | 中：先做变换层，实测后置 |
| B2 | 锚点自定位 | 用攻击圆盘、底部技能条、卡槽外框、返回键做锚，动态求 offset；替代绝对坐标 | FGA `locations` 相对中心 | P1 | 中：锚点必须稳定 |
| B3 | 配置继承 | 全局 `ui.json` + 关卡 `profile.json` 只存 diff；删掉 4 份重复 `quest.json` | CSS cascade | P0 | 低 |
| B4 | 标定向导 | 采集→裁剪→正负样本→阈值扫描→写 profile（带 provenance） | 现有 `calibrate_emblems` 升级 | P1 | 中：交互工作量 |
| B5 | 阈值治理 | 每阈值 `{value, samples, date, owner, test}`；回归越界即红 | 数据契约 | P1 | 低 |
| B6 | 多分辨率 | 先做坐标变换接口；1280×720 / 1920×1080 实测后置 | FGA `isWide`/`gameServer` | P2 | 中：要重标定 |
| B7 | ROI + 掩膜模板 | 卡面模板必须带掩膜（排除暴击星%、克制/抵抗、助战、纹章），并做 ±8px 位移搜索 | FGA 模板/匹配窗口 | P1 | 低：现场帧已验证需要 |

### C. 感知

| ID | 想法 | 做法要点 | 借鉴 | 优先级 | 风险/备注 |
|---|---|---|---|---|---|
| C1 | 阶段分类升级 | 置信度 + 新场景：`skill_menu` / `master_menu` / `order_change` / `confirm_dialog` / `enemy_turn` / `wave_transition`；未知 → fail-closed | MaaFgo `Scene` + confidence | P1 | 中：新场景要先采帧 |
| C2 | 手牌语义化 | 每槽输出：type(Q/A/B)、affinity(克制/抵抗)、crit%、sealed、stun、selected、support、np；**5 槽完整性门**（任一槽 suit 缺失先重试，不带着缺口决策）；色卡类型可用"区域主色余弦"补充 HSV 色字 | FGA `CardParser`；MASH `_find_command_cards`/`_classify_suit_in_slot`；FGO-py `getCardResist` | P1 | 中：模板法，先采帧 |
| C3 | 卡面聚类（T1） | 卡面中段 ROI + 位移 NCC，聚出"同从者"分组；规则校验（≤3/从者，异常标 `suspect`）；**零标定** | FGO-py `getCardGroup` | P1 | 低：现场帧 0.84/1.00 vs ≤0.40 |
| C4 | 从者归属（T2） | **资产库优先**：`assets/{servantId}/card_servant_{ascension}.png` + alpha mask 模板匹配；助战图标区分自持/助战；无资产时退回战前采集（FGA 法） | MASH `_identify_servant_in_slot`；FGA `initFaceCard` | P1 | 中：多灵基模板要齐 |
| C5 | 位次跟踪 | field slot ↔ team slot；换人、退场、后排登场、双份同从者 | FGA `deployed`/`orderChanged` | P1 | 中：双份同从者需助战标记 |
| C6 | 技能可用性 | CD 数字/灰化/未解锁；目标数弹窗（1/2/3/全体）；确认弹窗；使用后 CD 倒计时跟踪 | FGA `confirmSkillUse`；FGO-py `countDown` | P1 | 中：图标状态要采帧 |
| C7 | 敌人状态 | 数量/存活/目标标记/血条比例（OCR 可选） | FGO-py `getEnemyHp` | P1 | 中 |
| C8 | NP/HP/暴击星 OCR | 仅作显示/诊断，默认不进主决策（除非"NP<100 才放技能"） | FGA/FGO-py | P2 | 中：误读风险 |
| C9 | 身份置信度与降级 | `identity_confidence`；低置信 → 纹章 → 槽序，并告警；**绝不静默猜** | — | P1 | 低 |
| C10 | 界面识别统一 | 现在散在 `battle_loop` 的 6 个 `_is_*` + `_settlement_state` → 统一 `Screen` 枚举 + 识别器注册表 | MaaFgo perception | P1 | 中：改动面大但收益高 |
| C11 | 场景号 `m/n` | 读 HUD 场次数字（模板 + NMS + 间隙切分）；**只允许 +1 推进**，识别失败不推进、不重复执行技能 | MASH `battle-scene-detection.md` | P2 | 中：数字模板要按区服裁 |
| C12 | 宝具就绪多模式 | 三模式：宝具卡 / 底部条端帽亮度 / 攻击前百位数字；**≥3 次采样取中位**；`unknown` 不算 `not ready`；三模式**不互相兜底** | MASH `np-readiness-detection.md` | P1 | 低：直接治 gold/pale 假阳性 |

### D. 决策与执行

| ID | 想法 | 做法要点 | 借鉴 | 优先级 | 风险/备注 |
|---|---|---|---|---|---|
| D1 | 世界模型 | `BattleState{run, battle, wave, turn, phase, servants, hand, master, spells, enemies, budgets, history}`；只在确定事件上更新 | FGA `BattleState`/MaaFgo | P0 | 中 |
| D2 | 战斗脚本 DSL | 波次/回合/步骤（`when`/`do`/`expect`）；YAML 或 JSON；见 §5 示例 | 声明式 pipeline | P1 | 中：要设计得够简单 |
| D3 | 动作原子 | `use_servant_skill` / `use_master_skill` / `use_command_spell` / `order_change` / `select_enemy` / `attack` / `pick` / `cancel` / `wait_phase` / `macro` | FGA `AutoSkillCommand` | P1 | 中 |
| D4 | 卡牌求解器 | 需求（require）+ 评分（score）+ 枚举 3 组合（≤120）+ 顺序（首卡/连锁）+ 确定性 tie-break；升级形态：**三槽规则**（owner/kind/color/sameColor/colorSetBAQ/include/exclude，槽序即点击序） | MASH `grand/rules.rs`；FGO-py 排列评分；FGA `CardPriority` | P1 | 中：规则表要 GUI 可编 |
| D5 | 手牌兜底链 | `require → on_shortfall(有序动作) → 重读 → 再判 → 最优/停止`；每回合限次 | FGA `ShuffleChecker` | P1 | 中：需求 A 核心 |
| D6 | 换卡动作族 | **不做专用"洗牌"动作**：通用 `use_master_skill(N)` / `use_servant_skill` + `reread_hand`，由策略组合出洗牌（魔术协会制服）、从者洗牌（尺呆/希耶尔/岸波白野）、锁牌（水BB）、变色（呆毛/杜尔迦/草十郎）、换人 | MASH `Action::Equipment`；FGA `shuffleCards()` | P1 | 中：见 §5.1 |
| D7 | 资源预算 | 洗牌 1/回合、N/场；令咒/圣晶石 **0**（执行层无入口）；果实沿用；每次消耗写 trace | MaaFgo `StrategyProfile` | P1 | 低 |
| D8 | 自愈与恢复 | 有界重试；"已选卡"逐击验证；技能失败重试=0；卡死证据包 | 现有 `_retry_missing_cards` 升级 | P1 | 低 |
| D9 | record 宏兼容 | 旧段作为 `macro` 动作；用 `import_record.region_role` 把手势转成"技能 a/攻击/选敌"语义 | 现有 `import_record` | P1 | 中：转换器要保守 |
| D10 | 计划迁移 | 旧 plan → 新 DSL 机械转换（record→macro、cards→require/picks、turn/needs_attack 保留） | — | P1 | 中 |
| D11 | 连锁/顺序 | brave chain（同从者 3 卡）、色链、首卡加成、宝具顺序（cardsBeforeNP） | FGA `ApplyBraveChains`；FGO-py 评分 | P2 | 低 |
| D12 | 波次/多面 | wave 感知、每波脚本、跨波 NP 规划 | FGA `StageTracker` | P2 | 高：收益也高 |
| D13 | 牌库计数（可选） | 记录已出/已用卡，推算剩余牌库，避免"指望下一回合有某色卡"的盲规划；洗牌/变色/希耶尔类技能会重置，需事件修正 | FGO-py `getCardGroup` 的延伸 | P2 | 中：发牌规则要验证 |
| D14 | 提交防重与恢复 | 已提交 3 张后进入 `AwaitingAttackResolution`，禁止重复提交；仍停留 Attack 超 5s → 回 Battle 复核再重进；"无法使用宝具"弹窗 → 关闭、不计已选、补足 3 张 | MASH `battle-automation.md` | P1 | 低：直接解决"静默卡死" |

### E. GUI 与工具

| ID | 想法 | 做法要点 | 借鉴 | 优先级 | 风险/备注 |
|---|---|---|---|---|---|
| E1 | 脚本编辑器 | 条件/技能/目标/手牌策略/兜底链；实时校验（3 击、缺失卡、目标存在） | FGA 配置界面 | P1 | 高：工作量大 |
| E2 | 标定工作台 | 卡面聚类预览、从者头像采集、阈值扫描、负样本库 | FGA `SupportImageMaker` | P1 | 高 |
| E3 | 运行监视/回放 | 实时 BattleState、决策 trace、帧回放 | MaaDebugger | P1 | 中 |
| E4 | 队伍/助战预设 | 从者身份（`memberId` 稳定键，非 `servantId`）、技能、宝具、助战条件（名字/宝具/技能/追加技能/礼装/满破/星图） | MASH `team-member-identity.md`、`support/requirements.rs` | P2 | 中 |
| E5 | 数据迁移 UI | 旧关卡一键升级 + 差异预览 | — | P2 | 低 |

### F. 验证与发布

| ID | 想法 | 做法要点 | 借鉴 | 优先级 | 风险/备注 |
|---|---|---|---|---|---|
| F1 | 回归语料库 | 把 `work/` 证据帧按场景/关卡/版本编目，标注卡身份；目标 ≥200 帧 | 现有 fixtures | P0 | 中：标注要时间 |
| F2 | 不变量测试 | 恰好 3 击 / 绝不用令咒 / 绝不点申请好友 / 绝不 4 击 / BACK 限制 / 未知停止 | 现有安全注释 | P0 | 低 |
| F3 | 影子对比 | 同帧下新旧决策差异报告（目标槽/点击点/阶段） | 灰度 | P0 | 中 |
| F4 | 真机验收 | 沿用 L10–L15；新增 L16 换卡、L17 卡身份、L18 新关卡零代码 | 现有 `RELEASE_CHECKLIST` | P1 | 中 |
| F5 | 回退 | legacy 引擎 + 旧 exe + profile 备份；一键切回 | — | P0 | 低 |
| F6 | 故障注入 | 故意漏点第 3 张卡、注入"无法使用宝具"弹窗、遮挡 np 条，验证恢复路径确实生效 | MASH `fault_injection.rs` | P1 | 低：比"等现场复现"快 |
| F7 | 诊断包导出 | 一键 ZIP：配置/模板/环境/匹配结果/帧/脱敏日志/校验清单；后端限额、二次确认删除 | MASH `recognition_diagnostics` | P2 | 低：排障效率 |

---

## 5. 两个需求的具体设计

### 5.1 需求 A：缺卡 → 先换卡，再出卡

**目标语义**（写成 DSL 大概是这样）：

```yaml
- turn: 1
  do:
    - use_servant_skill: {slot: 1, skill: 2, target: self}
    - use_servant_skill: {slot: 2, skill: 1, target: servant:1}
    - attack: true
  hand:
    require: [{type: arts, count: 2}, {np: any}]
    on_shortfall:
      - try: master_shuffle          # 魔术协会制服「指令卡重组」
        when: {master_skill_ready: 3, budget: shuffle >= 1}
        then: [reread_hand]
      - try: servant_shuffle         # 尺呆/希耶尔/岸波白野
        when: {servant_on_field: [1,2,3], skill_ready: true, budget: shuffle >= 1}
        then: [reread_hand]
      - try: pick_best               # 仍不满足 → 最优可用 3 张（可关）
        when: {policy: allow_best_effort}
      - else: stop                   # 默认：安全停止
```

**执行时序（事务化）**：

```
CARD_SELECT ──读手牌(S0)──▶ 判定 require
   │ 满足 ─────────────────────────────▶ 选 3 张 → 攻击
   │ 不满足
   ▼
CANCEL（BACK 或界面「返回」）──▶ 验证 COMMAND（无选中卡）
   ▼
CAST（御主技能菜单 → 洗牌技能 → 确认弹窗/动画）
   ▼
验证 COMMAND ──▶ ATTACK ──▶ 等待 CARD_SELECT ──▶ 读手牌(S1) ──▶ 再判
   │
   └─ 失败分支：技能灰/已用/CD/无目标/画面无变化 → 记 `skill_unavailable`，走下一项兜底
```

**关键规则**（建议写死为不变量）：

1. 洗牌前必须"无选中卡"——有选中就先取消；取消失败即停止。
2. 每回合最多 1 次换卡；每场最多 N 次（默认 1，按角色配置）；同一动作失败后不重试。
3. 洗牌后必须重读手牌；手牌哈希与 S0 相同 → 判定"技能未生效"，不再重复。
4. 洗牌不消耗圣晶石/令咒；若用令咒充 NP，必须是显式开启的独立动作（默认关闭）。
5. 希耶尔这类"禁掉其他人发牌、只发自己 5 张"的技能会让手牌分布变成 5 张同从者，
   求解器必须支持任意分布，不能假设"3+2"。
6. 换卡后仍不满足：默认 `stop`（保留现状的"宁缺毋滥"），可选 `pick_best`（日志告警）。

**FGO 事实核对**（避免设计出不存在的能力）：

- 御主洗牌 = 魔术礼装 **魔术协会制服** 的「指令卡重组 / コマンドシャッフル」，冷却 15→13 回合，
  另有「灵子转让」20% NP 充能。FGA 的实现是**固定点第 3 个御主技能**（`Skill.Master.C`）——
  这正是"槽位必须可配置"的反面教材，我们要做成 `mystic_code.shuffle_slot`。
- 从者洗牌：尺呆（禁指定从者发牌后重发）、希耶尔（禁其他人发牌、发自己 5 张）、
  岸波白野（消耗 10% NP 重洗，满级 0 CD）；水 BB 是**锁牌 3 回合**，不是洗牌；
  呆毛/杜尔迦/草十郎是**变色**，不是洗牌。这些语义不同，动作族要分开建模。
- 令咒**没有换卡效果**（只有回血/充 NP/复活），所以"令咒换卡"不成立；不要把它混进 D6。
- **MASH 的做法更通用**：它不建"洗牌"动作，而是通用的 `equipment(skill_3)` + 重读手牌，
  "换卡"只是策略层对"手牌会变"的期望。我们照此实现——动作原子只提供"用御主技能 N"，
  "换卡"是策略组合（取消 → 用技能 → 攻击 → 重读），这样洗牌/换人/变色/充 NP 全部复用同一条路径。

**验收**：骑冠诺亚连续 3 场，构造"缺指定卡"的手牌（或挑一个天然缺卡的回合），
观察：取消 → 洗牌 → 重进选卡 → 新牌满足 → 出卡成功；全程无第 4 击、无资源误用；
失败时 reason 明确、现场帧留存。

### 5.2 需求 B：增加卡的区分度

**三级身份（建议按这个顺序做，先解决 80% 问题）**：

| 级别 | 能力 | 做法 | 需要标定 | 现场证据 | 优先级 |
|---|---|---|---|---|---|
| T1 | **同从者分组**（不认名字） | 卡面中段 ROI + 位移 NCC 聚类；规则校验 | 否 | 同 0.842/0.996，异 ≤0.398 | P1 |
| T2 | **归属到具体从者/位次** | **资产库模板匹配**：`assets/{servantId}/card_servant_{ascension}.png`（整卡面 + alpha）→ 裁上段 → 缩放到槽宽 0.9 → 带 mask 的 NCC；助战图标去重；无资产时战前采集兜底 | 一次性建库 | MASH 生产验证（阈值 0.5，二次 fallback） | P1 |
| T3 | **语义属性** | 克制/抵抗、暴击星%、封印、眩晕、选中、助战、宝具 | 模板采集 | 现场帧已见 | P1 |

**T1 的最小实现**（可直接落地）：

1. 取卡面 ROI（避开顶部暴击星/克制标签、底部色字、右下纹章、右上助战）；
2. 灰度 + 归一化 + ±8px 位移搜索的 NCC；
3. 并查集聚类，阈值初值 0.75（现场：同 0.84+，异 ≤0.40）；
4. 规则校验：每从者 ≤3 张（异常标 `suspect`，不阻断）；
5. 输出 `owner_cluster`（A/B/C…）+ `identity_confidence`；GUI 显示"红-1/红-2"升级为"红-甲/红-乙"。

**T2 的做法（照抄 MASH，2026-10 已核对源码）**：

- **资产**：`assets/{servantId}/card_servant_<ascension>.png`（每个灵基一张，带 alpha）。运行时只取队伍
  6 人的 id，不必全库加载；资产由"下载/更新"流程维护（我们已有 Chaldea 纹章库管线，可复用）。
- **匹配**：卡槽归一化 → 卡面搜索框（MASH 的 `COMMAND_CARD_FACE_REGION` ≈ 槽内 x 0.211 / y 0.266 /
  w 0.578 / h 0.306，y 抖动 ±0.012）→ 模板裁上 50% → 缩放到槽宽 0.9 →
  `TM_CCOEFF_NORMED` + alpha mask → 阈值 **0.5**；失败再用"裁 0.2–0.5 / 槽宽 0.95"二次匹配。
- **自持/助战**：卡右上角助战图标模板单独匹配（`COMMAND_CARD_SUPPORT_ICON_REGION`），得到 `isSupport`；
  同一 `servantId` 的两张卡靠它区分。
- **未知**：连续三次识别失败 → 放宽到全队 6 人再试；仍失败 → 该卡 `owner=unknown`，**不参与 owner 条件**
  （MASH 规则：未知卡不能算"满足"，但可参与按位置补位）。
- **兜底**：没有资产的新从者 → 战前自动采集（FGA 法：详情 INFO 截 face card）；再不行 →
  降级到 T1 聚类 + 纹章 + 槽序。
- **优点**：战中零交互；**代价**：要维护卡面资产库（下载/版本/版权声明），并在灵基变化时补齐模板。

**必须处理的边界**（每条都来自现场帧或 MASH/FGA 代码）：

1. **同一从者两张（自持 + 助战）**：卡面一样，靠助战图标区分（现场帧卡 4 有绿色「+ 助战」）。
2. **4 张同从者**（b09 帧）：规则校验 + 降级，不能崩。
3. **同从者超限/覆盖层**：b09 帧 4 张同从者卡，两两 0.85–0.98——超过常规 3 张上限；
   阈值压低时异从者也可能被误并 → 规则校验 + 在标注集上标定阈值。
   眩晕/封印的覆盖层同样会把相似度整体抬高，先识别覆盖层再聚类（MASH 眩晕时直接跳过归属识别）。
4. **选中态**：点第 1 张后卡面会抬起/高亮，后续帧的卡面 ROI 会位移；用"选中"检测来确认每击。
5. **灵基再临/皮肤**：卡面变化 → 按 `ascension` 多模板匹配；匹配度骤降提示补资产。
6. **NP 卡**：不在 5 张手牌里，按 np1–np3 固定位；但换人/退场后部次映射会变，靠 C5 跟踪。

**验收**：标注 30 帧（覆盖 3 个关卡 + 助战 + 眩晕/封印 + 无纹章），
T1 分组准确率 100%（分组错 = 选错从者卡，必须零容忍）；
T2 归属准确率 ≥98%，未知率 ≤2%，未知时降级到纹章/槽序并告警。

---

## 6. 参考项目：借什么、不借什么

| 项目 | 事实 | 值得借 | 不借 |
|---|---|---|---|
| **[FGA](https://github.com/Fate-Grand-Automata/FGA)**（Kotlin/Android，2.4k★） | 生产级自动战斗；`Battle.kt`、`ShuffleChecker.kt`、`ServantTracker.kt`、`CardParser.kt`、`ApplyBraveChains.kt` | ① [洗牌流程](https://github.com/Fate-Grand-Automata/FGA/blob/master/scripts/src/main/java/io/github/fate_grand_automata/scripts/modules/Battle.kt)：取消选卡 → `Skill.Master.C` → 重新攻击 → 重读；② [卡面归属](https://github.com/Fate-Grand-Automata/FGA/blob/master/scripts/src/main/java/io/github/fate_grand_automata/scripts/modules/ServantTracker.kt)：详情页 INFO 采 face card 再匹配；③ 卡优先级 9 档（W/R × B/A/Q）按波次；④ NP 用法（cardsBeforeNP）；⑤ 退出原因枚举；⑥ 单帧 `useSameSnapIn`；⑦ 技能确认弹窗缓存 | Android/Compose 体系、`Skill.Master.C` 写死槽位、无桌面端 |
| **[FGO-py](https://github.com/hgjazhgj/FGO-py)**（Python，2.0k★） | `fgoDetect.py` / `fgoKernel.py`；国服实战 | ① [卡面聚类](https://github.com/hgjazhgj/FGO-py/blob/master/FGO-py/fgoDetect.py)：`getCardGroup` 用卡面小窗互比；② 卡面→从者：`getCardServant`；③ 三卡排列评分（首卡加成/色链/brave chain/克制/暴击/封印）；④ 技能调度（CD/阶段/目标数）；⑤ 换人记录 | 巨型单行函数、全局状态、无分层 |
| **[MaaFgo](https://github.com/xlxyvergil/MaaFgo)**（Python + MaaFramework，193★） | 分层 battle agent | ① 分层：perception / policy / decider / validator / executor / runtime / coords；② `BattleState` + confidence + `unknown_fields`；③ `StrategyProfile` 把令咒/圣晶石/AP 高风险开关默认关，且执行层不提供入口；④ Chaldea 数据转换；⑤ 1280×720 逻辑坐标 | MaaFramework 的 C++/DLL 依赖与 pipeline 体系 |
| **[MaaFramework](https://github.com/MaaXYZ/MaaFramework)**（C++，5k★） | 声明式 pipeline + 调试器 | 节点/识别/动作/next 的组织方式、ROI 相对坐标、可视化调试 | 直接采用（依赖重、语义不匹配） |
| **[FGO-Automata](https://github.com/Meowcolm024/FGO-Automata)**（Python，133★） | 早期脚本 + API | 少量识别代码 | 版本老、维护弱 |
| **[MASH](https://github.com/ZaiZheTingDun/mash-app)**（Rust + Tauri + Python sidecar，31★，MIT，2026-10 活跃） | Windows/macOS；ADB + scrcpy 视频流；Rust 管状态机与决策，Python `mash_cv` 管 OpenCV+OCR；[文档站](https://docs.mash.xiaotongx.com/)含战斗状态机/场景检测/宝具就绪/身份/fallback | ① 归一化坐标（`runner/coords.rs`，全部 0..1）；② 卡面归属用**资产库** `assets/{servantId}/card_servant_{ascension}.png` + alpha mask NCC（阈值 0.5，二次 fallback）；③ 助战图标区分自持/助战；④ `memberId` 稳定身份；⑤ 三卡规则（owner/kind/color/sameColor/colorSetBAQ/include/exclude）+ attackMode `normal`/`critical`/`advanced`；⑥ 场景 `m/n` **只 +1 推进**；⑦ 宝具三模式、`unknown≠not ready`、≥3 次采样取中位；⑧ fallback 注册表；⑨ 攻击提交防重 + 5s 恢复 + "无法使用宝具"弹窗；⑩ 故障注入 | Tauri/Rust/React 技术栈、`cv.py` 298KB 单文件、按职阶写死的冠位规则（除非做冠位战） |

> MASH 已核对（2026-10-18，docs + `runner/` + `sidecar/cv-code` 源码）：它不是"参考概念"，而是
> **同一条路线的生产实现**。其中三处建议直接照抄做法：**卡面资产库归属**（§5.2 T2）、
> **场景 `m/n` 只 +1 推进**（C11/D12）、**fallback 注册表**（A9）。

> 另：FGA 的 [issue #1514](https://github.com/Fate-Grand-Automata/FGA/issues/1514) 专门讨论
> "卡优先级 / 从者优先级怎么配"，说明这套语义在真实用户里已经稳定，值得直接抄概念。

---

## 7. 路线图（建议 3 个迭代，不做大爆炸）

| 阶段 | 内容 | 产出 | 验收 | 回退 |
|---|---|---|---|---|
| **P0 基座**（S/M） | legacy 冻结、`emu2/` 骨架、单帧快照、失败分类、JSONL trace、帧回放、不变量测试、配置继承、影子模式 | 新引擎能"看"能"想"不"动"；264 测试仍绿 | 影子跑 3 关 × 10 场，决策差异报告可读 | 删 `emu2/`，旧路径不动 |
| **P1 本期**（M/L） | 声明式 DSL + 动作原子 + 卡牌求解器 + 手牌兜底链 + 换卡动作族 + 卡身份 T1/T2 + **卡面资产库** + 资源预算 + 编辑器 MVP + 迁移器 | 两个新需求可用；旧 5 关可切 v2 | L16 换卡 / L17 卡身份 / 旧关 parity / 真机 20 场无回归 | 按关切回 legacy |
| **P2 扩展**（M/L） | 波次/连锁/顺序、自动战斗（无计划）、多分辨率、监视器、队伍/助战预设、掉落统计 | 体验与适用范围 | 新关卡零代码 30 分钟可跑 | 功能开关关闭 |
| **P3 可选** | OCR、通知、多实例、LLM 辅助写计划（只离线生成，不进主链路） | — | — | — |

> 说明：P0 的"影子模式"是关键——它让"重构不改效果"从口号变成可度量的差异报告。

---

## 8. 风险清单

| 风险 | 触发 | 缓解 |
|---|---|---|
| 视觉回归（UI 改版/皮肤/分辨率） | 游戏更新 | 设备档案 + 锚点自定位 + 帧语料回归；先跑影子 |
| 卡面被遮挡/变色/眩晕/封印 | 技能效果 | 多信号 + 置信度 + 规则校验 + 降级到纹章/槽序 |
| 同从者双份（自持+助战） | 助战 | 助战标记检测；识别不出就 `unknown`，不猜 |
| 洗牌技能不可用/CD/已用 | 账号/回合 | C6 预检 + `skill_unavailable` 分类 + 预算 |
| 洗牌后手牌分布异常（5 张同从者） | 希耶尔类技能 | 求解器支持任意分布；不看"3+2"假设 |
| 换人/退场/后排登场导致位次错 | 战斗 | C5 跟踪 + 每回合复核 |
| 目标数弹窗/确认弹窗 | 技能 | 通用弹窗识别 + 目标数推断 |
| 资源误用 | 洗牌/令咒/果实 | 预算表 + 执行层无圣晶石入口 + 不变量测试 |
| 重构期双引擎不一致 | 迁移 | 影子对比 + 黄金样本 + 按关切换 |
| 打包/路径回归 | exe | 保留 `entry` 映射 + `test_path_map` + exe 冒烟 |
| 性能（每回合多帧 OpenCV） | 低端机 | 单帧复用 + ROI + 模板缓存 |
| 合法/合规 | 自动化本身 | 维持"视觉 + 输入注入"路线，不碰内存/协议 |

---

## 9. 需要你拍板的问题（12 条）

| # | 问题 | 选项 | 我的建议 |
|---|---|---|---|
| Q1 | 重构范围 | A 全量重写（含 GUI/循环）· B 新引擎先行、循环/GUI 渐进 | **B**（风险与收益最平衡） |
| Q2 | 旧 record 段 | A 废弃 · B 保留为 `macro` 并自动语义化 | **B**（旧关零成本迁移） |
| Q3 | 脚本格式 | A JSON · B YAML · C GUI-only | **A 存储 + GUI 编辑，YAML 可选导入导出** |
| Q4 | 卡识别做到哪级 | A 只聚类 T1 · B T1+T2 资产库（MASH 法）· C T1+T2 战前采集（FGA 法） | **B**（资产库离线建，自动采集作兜底） |
| Q5 | 换卡范围 | A 只御主洗牌 · B +从者洗牌 · C +锁牌/变色/换人 | **B**（C 放 P2） |
| Q6 | 缺卡兜底默认 | A 停止（现状）· B 洗牌后仍缺→最优 3 张 · C 洗牌后仍缺→停止 | **C**（宁缺毋滥，保留现状裁定） |
| Q7 | 令咒/圣晶石 | A 永久禁止 · B 可选（默认关+每次确认）· C 允许充 NP | **A**（铁律不动） |
| Q8 | 自动战斗 | A 只做"计划+条件" · B 增加"无计划自动" | **A 先做，B 放 P2** |
| Q9 | 分辨率 | A 保持 1600×900 · B 先做变换层，实测另两档 | **B 接口先行、实测后置** |
| Q10 | 依赖 | A 纯 OpenCV · B +OCR · C +MaaFramework | **A**（OCR 只做可选增强） |
| Q11 | 迁移节奏 | A 一个大版本 · B 3 个迭代 | **B**（P0/P1/P2） |
| Q12 | 验收分工 | A 你跑真机 · B 我做影子+离线、你跑真机 | **B** |
| Q13 | MASH | 已核对（GitHub + 文档站），结论进 §6；无需再给链接 | — |
| Q14 | 纹章小分类器 | A 保留为主信号 · B 降为 tie-breaker | **B**（身份以卡面为主） |

---

## 10. 附录

### 10.1 现有文件 → 新模块映射（迁移时用）

| 现有 | 新位置 | 处理 |
|---|---|---|
| `runner/phase_detect.py` | `emu2/perception/phase.py` | 包装复用，阈值进 profile |
| `runner/card_find.py` | `emu2/perception/hand.py` | 保留 HSV，新增聚类/属性 |
| `runner/quest_emblem.py` | `emu2/perception/badge.py` | 降为 tie-breaker |
| `runner/plan_runner.py` | `emu2/exec` + `emu2/app/battle.py` | 拆分为执行器 + 编排 |
| `gui/strategy.py` | `emu2/policy` | resolve → solver + fallback |
| `gui/battle_loop.py` | `emu2/app/out_of_battle.py` | 先包一层，逐步内化 |
| `gui/quest_config.py` | `emu2/config/quest.py` | schema 升级 + 继承 |
| `gui/keymap.json` | `profiles/ui.json` + `device.json` | 迁移器 |
| `quests/*/plan.json` | `quests/*/battle.yaml` | 迁移器 |
| `package/entry.py` | 保留 | 只加 schema 迁移入口 |

### 10.2 术语

- **T1 聚类 / T2 归属 / T3 属性**：卡身份三级。
- **手牌兜底链（hand policy）**：缺卡时的有序动作序列。
- **事务（transaction）**：取消→施放→攻击→重读，要么全成要么回退到安全态。
- **影子模式**：新引擎只读不写，输出决策与旧引擎对比。

### 10.3 本次核查留下的证据

- `tests/fixtures/cardsel_noah_b03_ok.png`：同从者 0.842/0.996，异 ≤0.398；卡 4 有「+ 助战」。
- `tests/fixtures/cardsel_noah_b09_fail.png`：4 张卡面同从者（0.85–0.98），规则异常样本。
- 264 项测试、107 秒、skip=1（2026-10-18 实测）。
- 4 份 `quest.json` 几何逐字相同；月光关无 `quest.json`。
- MASH 源码核对（2026-10-18）：`docs/battle-scene-detection.md`、`docs/np-readiness-detection.md`、
  `docs/team-member-identity.md`、`docs/fallbacks.md`、`docs/state-machines/battle-automation.md`、
  `runner/state.rs`、`runner/coords.rs`、`runner/attack/conditions.rs`、
  `sidecar/cv-code/mash_cv/cv.py::_find_command_cards`。

---

> **审核方式**：直接在 §4 的 ID 上批"要/不要/改"，§9 的 Q1–Q14 选一个；
> 你批完我再出"实施清单"（含每步的验收与回退），不直接动代码。
