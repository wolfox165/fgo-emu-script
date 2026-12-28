# 声明式 DSL v1 — 草案（待审）

> 状态：**已接执行层并跑过真机**（2026-11-13：`大空洞` 的 `plan.ir.json` 真机 3 面全通，
> `rc=0`）。8 关 legacy `plan.json` 已全部迁到 `battle.dsl.json`。
> **2026-12-03 更新**：`大空洞` 与 `娄希三宝具` 两关已删除，原始数据移入
> `tests/fixtures/quests/<关名>/`（保留原名）；本文中凡写 `quests/大空洞/...` 的路径，
> 今天对应 `tests/fixtures/quests/大空洞/...`。当前主力关卡是 `quests/通用三面/`。
> **2026-12-04 更新**：`gui/quest_config.py::create_quest()` 默认直接建 DSL
> （`battle.dsl.json` + `plan.ir.json`，不写 legacy `plan.json`），新关一建出来
> 就是 DSL 关、技能/模板编辑器立即可用；`duplicate_quest` / `rename_quest` 会同步
> DSL 里的 `quest` 名并重编译 IR。
> **2026-12-04（第 32 轮）再加两条**：「模板…→新建」可选存到本关 `<关卡>/skills/`
> （此前 GUI 只认全局）；出卡槽对话框新增「宝具位」列（自动/np1/np2/np3），
> 槽里的 `np` 字段从此可编辑（此前只能手改 JSON），用于按 3-2-1 顺序放宝具。
> **2026-12-04（v2.1.1）**：动作编辑器（`ActionDialog`）改右侧参数时，左侧表格的
> 「动作 / 说明」两列即时刷新（此前要切行或点 OK 才更新，连插多条动作时会全部
> 显示成打开时的旧文字）。桥梁是 `_on_value_changed()` → `_commit()` →
> `_refresh_row_text()`，只重写那一行、不重建表格。
> 代码：`runner/dsl.py`（编译器）、`tests/test_dsl.py`、`runner/plan_equivalence.py`（迁移尺子）。
> 样例：`tests/fixtures/quests/大空洞/battle.dsl.json`（S3-4a 的第一份）。**2026-11-13 收尾：9 关 legacy `plan.json` 已全部迁完**，每关一份 `battle.dsl.json` + 生成的 `plan.ir.json`，技能段走该关自己的 `skills/` 模板（由 `record_to_atoms --fold` 从同一段录像提出）。
> 目标：**编译产物逐原子等于今天真机跑通的那份 `plan.ir.json`**（已用测试钉死）。

---

## 1. 它解决什么

今天写一关是**按原子写**：

```json
{"op": "include", "template": "t1_luoxi_skill1"},
{"op": "pick", "turn": 1, "attack": true,
 "slots": [{"role": "np", "missing": "any"}, {"role": "any", "missing": "any"}, {"role": "any", "missing": "any"}]}
```

按回合写应该是这样（DSL）：

```json
{"dsl_version": 1, "quest": "通用三面", "record_store": "record_store",
 "loop": {"count": 1, "interval_s": 12, "apple": "gold"},
 "turns": [
   {"turn": 1, "skills": ["t1_luoxi_skill1"],
    "cards": {"attack": true,
              "slots": [{"role": "np", "on_shortfall": ["any"]},
                        {"role": "any", "on_shortfall": ["any"]},
                        {"role": "any", "on_shortfall": ["any"]}]}}
 ]}
```

**编译层不动执行层**：`dsl.py` 只把 DSL 翻成 IR，`plan_runner` 照旧跑 ⇒
正确性可以用**离线等价性测试**证明，不需要真机、不花 AP。

---

## 2. 语法（v1 全量）

### 顶层

| 字段 | 必填 | 类型 | 说明 |
|---|---|---|---|
| `dsl_version` | ✅ | int | 必须是 `1`；不认识的版本**拒绝**而不猜 |
| `quest` | ✅ | str | 关卡名（与目录名一致） |
| `turns` | ✅ | array | 回合数组，非空 |
| `record_store` | ⬜ | str | 录像段库目录名（透传到 IR） |
| `loop` | ⬜ | object | `{count, interval_s, apple}`，apple ∈ gold/silver/bronze/copper/none |
| `note` | ⬜ | str | 给人看的说明（不参与编译） |

### 回合（`turns[i]`）

| 字段 | 必填 | 说明 |
|---|---|---|
| `turn` | ⬜ | ≥1 的整数；同一份 DSL 内不许重复。省略时该回合的 `pick` 不带 turn（由执行器顺推） |
| `skills` | ⬜ | 数组，元素**只能是模板名**（编译成 `include`）。★ **不收内联原子**（2026-11-08 拍板；以前能写，是把语义层绕空的第一个口子）。模板查找顺序 = **全局 `skills/` 先、本关 `<关卡>/skills/` 后**；2026-12-04 起 GUI「模板…→新建」可以先选存到哪一层（本关的只给这一关用） |
| `actions` | ⬜ | 数组，**逃生口**：只放"语义层还没有写法"的原子。**2026-11-11 起为空表**——五个动作都有了字段（见下表），所以现在写任何原子都报 `dsl_escape_hatch_closed` 并指出该用哪个字段。保留这个键是给将来真正新的原子用的 |
| `cards` | ⬜ | 出卡（下表） |
| `cancel` | ⬜ | `true` = 先关掉当前弹窗 / 退出选卡 |
| `wait` | ⬜ | 等画面：相位名或数组（`command` / `card_select` / `target_select` / `popup` / `result` / `defeat` / `bond_up` / `overlay` / `ready` / `used`） |
| `swap` | ⬜ | 换人 `{from, to}`，**1–6**（1–3 前排，4–6 后排），`from ≠ to` |
| `select_enemy` | ⬜ | 指定本回合攻击目标，**1–3**（敌人从左到右；真机已验证）。★ **index 是"活着的第几个"，不是槽号**：敌人死后血条不重排（2 敌 = 槽 1+3），执行器先读血条再按序号落点；要选的第几个超过场上活敌数报 `select_enemy_no_target`。选中自检读的是**「目标」标记**（立绘胸口、红/蓝两色取并集），不是职阶徽章描边。★ **command 与 card_select 两个相位都能用**（2026-12-10 真机）：选卡界面里点血条同样换目标，只是该相位整屏被压暗到约 0.68 倍，标记检测走**两级门限**（严格读不到才退到 `marker_*_v_loose`）——这条不修的话选卡界面里会一直报 `select_enemy_not_selected` |
| `reread` | ⬜ | `true` = 出卡前重读手牌 |
| `note` | ⬜ | 说明 |

`skills` / `actions` / `cards` **至少要有一个**，或者写了上面五个语义动作之一，
否则该回合没意义（报 `dsl_bad_turn`）。

**一个回合内的展开顺序是固定的**（照着读就像照着打）：

```
cancel → wait → swap → skills → select_enemy → reread → cards
```

不提供"把这五个插到别处"的写法——要插到别处就拆成独立回合（一个回合可以只有
`swap`，不一定出卡）。

**可执行性（2026-11-11 更新）**：九个原子**全部接了执行器**。区别只在"缺不缺标定"：

| 字段 | 执行器 | 备注 |
|---|---|---|
| `select_enemy` / `wait` | ✅ | 已有，真机验证过 |
| `reread` | ✅ | 仅限选卡相位（别处读到的手牌一定是错的，直接拒） |
| `cancel` | ✅ **已真机标定**（2026-11-11，仅选卡界面） | `keymap.cancel = {x, y, only_phase}`；`only_phase` 之外**明确不点**（日志会写），缺坐标则在开跑前报 `cancel_uncalibrated` |
| `swap` | ✅ **已真机标定**（2026-11-11） | `keymap.order_change = {slots{1..6}, confirm, close}`；缺 `confirm` 同样报 uncalibrated（只点两名从者不按「进行更替」= 什么都没发生）。★**开面板不归 swap 管**（2026-12-13）：面板可能来自换人服技能、从者技能或场地效果，所以 `master_skill` 键已从 keymap 删除，打开面板请写前置原子 `use_master_skill{skill:3}`；面板不在屏时 `order_change` 报 `order_change_panel_not_open` 且一个槽位都不点 |

标定缺失**不会跑到一半才炸**：`plan_runner._preflight_atoms` 在开打前就检查，
一下都不点（免得先花掉一管 AP 再在第一个原子停下）。

### 出卡（`turns[i].cards`）

| 字段 | 必填 | 说明 |
|---|---|---|
| `slots` | ✅ | 1–3 个槽，**顺序即点击顺序**（IR 的 `pick` 只允许 1–3；手牌 5 张但一回合只点 3 张） |
| `attack` | ⬜ | 出完卡后是否点攻击（透传） |
| `needs_attack` | ⬜ | 是否先点攻击进选卡（透传；新 UI 的"两步式"就靠它） |
| `turn` | ⬜ | 覆盖外层 turn |
| `note` | ⬜ | 说明 |

槽（`slots[j]`）：

| 字段 | 说明 |
|---|---|
| `role` | `np` / `color` / `badge` / `any` / `no_badge`（与 `strategy` 的角色对齐） |
| `on_shortfall` | 数组：**单档**（`["any"]`）或**有序兜底链**（`["any_red","any","skip"]`，S3-4b 2026-11-11 起）。编译成 IR 的 `missing`：单档=字符串、多档=数组 |
| `missing` | 旧写法（与 `on_shortfall` 二选一，同时写会报错） |
| `color` / `token` / `id` | 透传到 IR（`token`/`id` 是 `role=badge` 的必需件；`emblem`/`optimistic` **不是 IR 字段**，写了报 `dsl_unknown_field`） |
| `np` | 宝具位：`np1` / `np2` / `np3`（= 战斗界面从左到右第 1/2/3 位从者）。**只在 `role=np` 时有意义**。不写 = 自动（第一个就绪位）。2026-12-04 起 GUI 出卡槽对话框有「宝具位」列可直接选，用于「三位从者 np 都满了、要按 3-2-1 顺序放宝具」这类打法（数组顺序 = 出卡顺序） |

**默认值策略（重要）**：槽里既没写 `on_shortfall` 也没写 `missing` 时，
编译器**不补默认值**，由执行器用 `stop`（fail-closed：缺卡就停、不猜）。
想要"随便点"必须显式写 `["any"]`——`大空洞` 那份样例就是这么写的。

---

## 3. 编译映射表（DSL → IR）

| DSL | IR 原子 |
|---|---|
| `skills: ["t1_luoxi_skill1"]` | `{"op":"include","template":"t1_luoxi_skill1"}`（加载期展开成真实原子） |
| `actions: [...]` | 原样透传（只限逃生口那 5 个 op，且带 `note`） |
| `cancel: true` | `{"op":"cancel"}` |
| `wait: "command"` / `wait: [...]` | `{"op":"wait_phase","phases":[...]}` |
| `swap: {from:1,to:4}` | `{"op":"order_change","from":1,"to":4}` |
| `select_enemy: 2` | `{"op":"select_enemy","index":2}` |
| `reread: true` | `{"op":"reread_hand"}` |
| `cards: {...}` | `{"op":"pick", turn, attack?, needs_attack?, slots:[...]}` |
| `slots[j].on_shortfall`（1 档） | `slots[j].missing` = 该档字符串 |
| `slots[j].on_shortfall`（多档） | `slots[j].missing` = 该数组（有序链） |

顺序：一个回合内按 `skills` → `actions` → `cards` 展开（这也是今天的阅读顺序）。

---

## 4. 这一版**故意不做**的事

| 不做 | 为什么 |
|---|---|
| **`wave` 层** | 今天 9 份计划里没有任何 wave 数据结构（wave 隐含在录像段里）。凭空加一层只会得到 `wave: 1` 的装饰。等真有"按面写"的需求再加。 |
| ~~多档 `on_shortfall`~~ | **2026-11-11 已做**（S3-4b 前半）：`strategy.resolve` 按顺序试各档，第一个点得到的档胜出；链尾 `skip`/`stop` 决定全试完之后怎么办；链尾没有终态标记则按 `stop`（fail-closed）。 |
| 新执行器能力（`order_change`/`cancel`/`reread_hand`） | 那是 S3-1 的欠账（`runnable=False`），DSL 只是语法层，不能凭空造出执行能力。 |
| "把语义动作插到回合中任意位置" | 五个动作的展开顺序固定（`cancel→wait→swap→skills→select_enemy→reread→cards`）。要插在别处就拆成独立回合——多一层排序语法会把"读起来就是打法"这件事毁掉。 |

---

## 5. 错误码（都带可操作信息）

| code | 触发 |
|---|---|
| `dsl_bad_version` | `dsl_version` 不是 1 |
| `dsl_bad_quest` / `dsl_bad_json` / `dsl_bad_root` / `dsl_unreadable` | 文件/根结构问题 |
| `dsl_empty` | `turns` 为空 |
| `dsl_unknown_field` | 有不认识的键（防拼错静默失效；`_` 开头的注释键豁免） |
| `dsl_bad_loop` / `dsl_bad_turn` / `dsl_bad_cards` / `dsl_bad_skills` / `dsl_bad_actions` | 结构或取值非法 |
| `dsl_unknown_skill` | 引用了 `skills/` 下不存在的模板 |
| `dsl_escape_hatch_closed` | `actions` 里写了已经有语义层写法的原子（`macro`/`pick`/技能/`include`） |
| `dsl_escape_hatch_no_note` | `actions` 里的逃生口原子没写 `note` |
| ~~`dsl_on_shortfall_pending`~~ | **已废弃**（2026-11-11 多档可用）；链里有非法档报 `dsl_bad_cards` |
| `dsl_compile_invalid` | 编译产物没过 IR 校验（编译器自己的 bug，理论上不该出现） |

---

## 6. 已完成的验证

`tests/test_dsl.py`（17 项，全绿）：

- **`test_compiled_equals_frozen_ir`**：编译产物逐原子 == **封板副本**
  `tests/fixtures/ir_大空洞_20261108_frozen.json`（6 个原子）——2026-11-08 真机验收跑
  （rc=0 + 回放 mismatch=0）用的就是这一份；
- **`test_frozen_fixture_is_immutable`**：封板副本钉 sha256，被改就红（标准答案不许动）；
- **`test_expanded_equals_frozen_expansion`**：两边各跑 `templates.expand` 后仍逐原子相等
  （12 个原子 = 11-08 验收跑真机实际执行的那 12 个）；
- **`test_shipped_ir_in_sync_with_dsl`**：`tests/fixtures/quests/大空洞/plan.ir.json` 是**生成物**，
  原子必须与 DSL 编译结果一致（防手改的看门狗，不是封板证明）；
- 守门 13 项：版本/空计划/未知模板/未知键/重复 turn/空回合/非法 role/非法 apple/
  `missing` 与 `on_shortfall` 冲突/多档编译成数组/单档仍编译成字符串/链里非法档与空数组被拒/
  仓库里所有 `*.dsl.json` 都能编译。

**为什么要那份封板副本**：等价性测试原本直接比运行期关卡的 `plan.ir.json`，而
`dsl.py --write` 正好能覆盖它 —— 一次误用就把"标准答案"换成编译器自己的输出，
测试变成"dsl == dsl"，永远绿但什么都没守住。现在标准答案是不可变的复印件。

---

## 7. 5 件事的决议（2026-11-08 拍板）

| # | 问题 | 决议 |
|---|---|---|
| 1 | `default_shortfall` | **不加**。字段名在本文档预留；将来若加，缺省值只能是 `stop`，且必须由"字段是否存在"开关，不许改已有文件的语义。 |
| 2 | `wave` 层 | **不加**（理由见 §4）。但见 §9：wave 数据已查明可离线取得，"以后能不能加"不再取决于数据。 |
| 3 | 其余 8 关 | **等全部完成之后再迁**，不批量迁。 |
| 4 | 三份文件谁权威 | **`battle.dsl.json` 唯一入口**；`plan.ir.json` 降为生成物（`dsl.py --write` 可覆盖）；`plan.json` 保留为旧格式原件。封板副本在 `tests/fixtures/`，见 §6。 |
| 5 | `actions` 逃生口 | **已收口（2026-11-11）**：五个动作全部有了语义层字段（`cancel` / `wait` / `swap` / `select_enemy` / `reread`），因此 `ESCAPE_HATCH_OPS` 变成**空表**；`actions` 现在写任何原子都报 `dsl_escape_hatch_closed` 并指路到对应字段。`skills` **只收模板名**。逃生口的"必须写 note"机制仍在（有测试钉着），留给将来真正新的原子。 |

**判据修正（2026-11-11 核对代码后）**：原写的是"只放执行器尚未实现的原子"，但实测
`select_enemy` / `wait_phase` **执行器早已实现**（`plan_runner.play_select_enemy` /
`play_wait_phase`，且已接入分发），真正 `runnable=False` 的只有
`cancel` / `order_change` / `reread_hand`。所以判据改成"**DSL 语义层还没有写法**"——
目的不变（不让语义层被绕空），也不会把这两个已经有执行能力、只是语法层缺位的原子堵死。
将来它们（以及剩下三个）各自补上字段后，从 `ESCAPE_HATCH_OPS` 里删掉即可；**最终应当是空表**。

**`note` 的判据是"风险标记"而不是"仪式"**：给 `macro`/`pick`/技能原子这类正常表达收税，
只会训练出 `"note": "-"`；真正该被看见的是"借还没实现的能力"。

**遗留（2026-11-13 已解决）**：其余 8 关迁移时，录像段怎么办？答案就是**不给 `macro`
开 DSL 字段**——用 `runner/record_to_atoms.py --fold` 把每段录像提成该关自己的
`skills/<名>.json` 模板（7 关共 10 个模板），DSL 里只写模板名。这样"逃生口只放未实现的
能力"这条规则才不被 `macro` 撑破。`--fold` 是那一天新加的能力：消费 `import_record`
早就打在每条手势上的 `promo` 标签，把「请选择对象」点击折成上一个技能的 `target`、
把换人面板两击折成 `order_change`（折叠前 7 关共 32 个 unmapped 手势，折叠后全为 0）。

---

## 8. S3-4b 进度

| 部分 | 状态 |
|---|---|
| **有序兜底链** | ✅ **已做（2026-11-11，离线全测）**：`missing` 接受数组；`strategy.resolve` 逐档尝试、第一个点得到的胜出；链尾 `skip`/`stop` 决定全试完的处置；无终态标记 → `stop`。单档仍是字符串，既有 IR **逐字节不变**（封板副本测试照绿） |
| 每档之间"重读手牌 → 再判" | ⏳ 未做：需要卡片事务（S3-2）才有意义（手牌在选卡期不会变） |
| **面边界判据**（`require → 档1 → … → 最优` 里的"这一面清完没有"） | ✅ **已做（2026-11-13，离线 + 真机）**：`runner/hud_wave.py` 纯 CV 读右上「战斗场次 N/M」（**不引入 OCR**）；`PlanRunner._observe_wave()` 每步采样；处置策略 = **只在分歧时 fail-closed 停下**（`wave_boundary_unexpected`）。真机 3 面全通，三次面边界全中 |

**真机验证建议（仍未做）**：链式兜底在离线已被 `tests/test_strategy.py::TestFallbackChain` 钉死
（6 项：第一档胜出/第一档空落第二档/全空看链尾/无终态默认 stop/链里有 any_np/单档不变），
真机这一次只需验"**点了第 1 档之后不再点第 2 档**"（多档最怕的是重复点）。
建议做成一段 3 回合的计划，第 1 回合故意给一个"第 1 档必空"的链。
---

## 9. wave 数据可行性（2026-11-08 夜里查证，未落代码）

**用途**（都不需要真机）：① 计划回合数 vs 关卡实际面数（少写一回合，加载时就红）；
② 每面总血量（判断一张宝具够不够清面）；③ 每面 1 只还是 3 只（单体宝具 or 光炮）；
④ 每面敌职阶（决定谁上、礼装、御主技能）；⑤ 掉落率（`dropData`）。

**实测结论**

| 来源 | 有什么 | 限制 |
|---|---|---|
| `C:/Tools/chaldea-2.5.23-windows/userdata/game/`（本机 Chaldea 数据包） | `questPhases.*.json`：**343 个关卡**的 `stages[]`，每面敌人名 / HP / `svt` id | **只有 free 关卡**（341 free + 2 event）。补：离线，已验证与 11-08 真机跑对得上（大空洞 `consume:7` + 3 面 + 第 3 面 25416 HP） |
| 同上 `questPhaseDetails.*.json` | **15137 个关卡**的 `{questId, phase, classIds}`：面数 + 每面敌职阶 | 含活动/冠位关卡，但**没有 HP/名字** |
| 同上 `entities.json` | `svt` id → 名字 / `classId` / 属性 / 特性 | 需自己把 `classId` 映射成职阶名 |
| 同上 `mappingPatch.json` / `wiki.wars.json` | 日文→中文（CN/TW/KR/NA）名称字典；47 个活动战中文标题（含「冠位戴冠战：Saber」= war 8396） | 用来解"目录是中文、数据是日文"的对账问题 |
| `https://data.chaldea.center`（数据包上游） | 今日 16:43 生成的清单，**与 10-07 那份同规模** | `data-cn.chaldea.center` 与日服端点**字节完全相同**（md5 一致）⇒ 不存在独立国服关卡包，**升级 App 也不会多出冠位/活动关卡** |
| `https://api.atlasacademy.io/nice/JP/quest/<id>` | 单关完整数据（含活动/冠位），大空洞 1.7 s 返回 | **没有列表端点**（`/quest/list` 404）；全量 `export/JP/nice_war.json` 24.7 MB，本机网速 180 s 只下到 3 MB ⇒ 只能按需单关取 |

**两个坑（写进将来生成器）**

1. **`phases` 不是面数**：月光採掘場 94137202 的 `phases` 是 `[1]`，但 `stages` 有 2 面。
   ⇒ 面数一律取 `len(stages)`。
2. **国服这条路只在"名字"上存在**：关卡数据国服=日服同一份字节，中文只体现在
   `mappingPatch` 的译名上。所以「国服数据」不等于「另一套关卡数据」。

**建议落地方式**（已落地，见下）：生成 `quests/<Q>/waves.json` 快照并提交进仓，
运行时只读快照；生成器校验 `version.json` 的 `utc`/`minApp`，不符就拒绝而非静默升级——
与 `support_ref.json` / 阈值台账同一套"快照 + 台账"习惯。缺口是活动/冠位关卡的 HP，
需要先解决 `quest id` 对账（目录中文名 → quest id），再按需单关取。

### 9.1 已落地（2026-11-08 夜）

| 产物 | 说明 |
|---|---|
| `runner/quest_data.py` | 快照读写 + 结构校验 + **计划体检**；`--from-chaldea` 从本机 Chaldea 生成 |
| `tests/fixtures/quests/大空洞/waves.json` | 第一份快照：id 93000008 / 7 AP / 3 面 / 51668 HP（第 3 面 25416 HP，与 11-08 真机一致） |
| `quests/{剑冠武藏,枪冠借两宝红宝具,狂冠海叔,骑冠诺亚,杀冠亚兹拉尔}/waves.json` | 五个冠位关**最高档 Ⅶ**（各 1 面大血牛，205 万–360 万 HP）；由 `--from-atlas-quest` 生成 |
| `tests/test_quest_data.py` | 11 项：快照内容、来源版本必填、"少一回合必红"、"多回合放行"、"没快照不拦路" |
| `runner/ir_demo.py::preflight_quest_data` | **预演也走**：计划回合数 < 面数 → `rc=6` 且明说"先别花 AP" |

体检规则有意保守：只把**出卡回合 < 面数**判错（必然打不完）；回合 > 面数是合法打法（一面两回合），只打印不拦。

**冠位关的体检局限**：五个冠位关都是**单面**，任何计划都 ≥1 回合 ⇒
"回合数 ≥ 面数"对它们永远放行。这类关卡该看的是"总 HP vs 队伍单回合输出"，
不是面数；**体检通过 ≠ 打得过**。

**顺序提醒**：即使数据齐了，DSL 的 `wave` 语法仍是最后一步。`turn` 已经能表达
"每回合不同技能/出卡"，`wave` 唯一新增的是"面"这个边界；而"面边界"的执行判据
（敌方还有几只 / 血条）是执行层能力，属 S3-4b，要先真机验。

**取 HP 的正确接口**（将来补活动/冠位关卡时用）：`/nice/JP/quest/<id>/1`
（**带 `/1`**，约 50 KB/关，含 `stages`）。不带 `/1` 的 `/quest/<id>` 只有关卡概要、
**没有 stages**——2026-11-08 实测，别踩。

