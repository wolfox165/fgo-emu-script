# 交接（历史）：2026-11-09 晚上从这里开始

> ⚠️ **已被 `HANDOFF_20261112_next_session.md` 取代**（11-11 收工时写的）。
> 本文保留为过程记录：§11–§19 记录了 11-08 → 11-11 的逐段进展与现场教训。

> **一句话**：`quests/大空洞/plan.ir.json` 的 **IR 验收跑已经通过并封板**
> （`rc=0` + 回放 `mismatch=0`）。**今晚不用再碰真机**，直接进 **S3-4（声明式 DSL）**。
> 想复跑真机就照 §2 的自检单走；今天踩过的坑与修法在 §3/§4，别重复踩。
>
> **★ 21:50 追加：S3-4a 的第一刀已经落盘**（编译器 + schema 草案 + 大空洞一份迁移 + 15 项测试，
> 测试总数 **569** 全绿）。**下一步是审 schema**，见 §10。S3-4a **不需要真机**。
>
> 本文取代 `HANDOFF_20261108_next_session.md` 作为"明天先读这个"——
> 那份降为**历史记录**（§9–§11 是今天 11 次真机跑的逐次记录，查旧账时看它）。

---

## 1. 三句话现状

1. **S1 / S2 / S3-1 / S3-3 / S4-D1 全部完成**，今天又把 S3-1 的执行器缺口补齐
   （两步式出卡、技能选对象、御主面板判据、职阶页签坐标），并**跑通一场干净的 IR 验收**。
2. 测试 **569 项全绿**（skip=1）；分支 `refactor/v2`，HEAD **`cbabd74`** 已推 NAS `backup`。
3. **下一项 = S3-4 声明式 DSL**（解析器 + 迁移器，不碰执行层；IR 已定稳）。
   备选三项见 §5，都是今天真机暴露出来的"运维面"欠账。

---

## 2. 想再跑真机时的开跑前自检（30 秒，省一次 7 AP）

```bash
cd "<repo>"

<platform-tools>/adb.exe devices            # 期望 emulator-5554
py -3.10 -X utf8 runner/templates.py               # 期望 3 个 ✓
py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"   # 期望 Ran 569 ... OK (skipped=1)
py -3.10 -X utf8 runner/ir_demo.py                 # 预演
```

**手动确认（必须）**：
- 画面停在**冬木·大空洞地图**，且**大空洞面板已展开**（AP7 那张卡）。
  ★`quest_panel_tap` 的语义是"点**已展开的**面板"；面板没开时会选中地图上附近的
  另一个节点（实测会把「宅邸残迹」AP3 的面板点开）。面板没展开就用
  `--live --compare --node 455,420`（先点节点再点面板；节点位置随地图滚动变，点之前看一眼）。
- 队伍是 **队伍伍**：夏洛特(魔术师80) / **奥伯龙(助战)** / 娄希(狂战士90)。
- 助战参照 `quests/大空洞/support_ref.json` 是否还有效 → 直接跑就会知道；
  失效时它会停在助战（**0 AP**）并给出可操作提示。

真跑：

```bash
py -3.10 -X utf8 runner/ir_demo.py --live --compare
# 判定：rc=0（reason=card_terminal_result）+ "回放 N 帧，mismatch=0"
```

---

## 3. 今天修掉的五个真机坑（现象 → 根因 → 现在怎么判）

| # | 现象 | 根因 | 现在的判据 | 落在哪 |
|---|---|---|---|---|
| 1 | 出卡时点空、弹出「宝具详细」、卡一张没出 | 新 UI 是**两步**：command 扇形待机 → 点「攻击」→ 5 张平铺。旧流程拿扇形帧读手牌（"5 张卡全 1.00"其实是立绘） | 读手牌前**复检相位**，是 command 就先补点 `keymap.attack` | `plan_runner._cardsel_phase` |
| 2 | 每页都刷「礼装不符 → 请重存参照」（差点把好参照重存到错行） | 礼装门排在名字门**之前**，而头像粗筛只有 0.30，异从者都能过 | 礼装提示只对**名字门已过**的行发出 | `battle_loop._scan_support_page` |
| 3 | "先切职阶页签"从来没生效过，扫了三轮全在错的页 | 页签节距 75→**84px**，最左多出滚动箭头槽位 → 旧表整排左偏一格（`extra=815` 点中的是 EX 按钮） | 重标定 + 体检工具：`runner/calib_support_tabs.py`（点一次比前后两帧） | `keymap.support_class_tabs` |
| 4 | 「御主技能面板未确认展开」×2 后停手 | 判据要求三格平均亮度都 ≥120；**有技能在 CD 时图标变暗**（实测第 3 格 95） | 改成"数格子"：三格里 **≥2 格**亮块占比 ≥0.40；且**重试前先复检**（面板是 toggle） | `plan_runner._master_panel_open` |
| 5 | 技能点完弹「请选择对象」，之后永远等不到 command | 计划里没有 `target`；模态悬着 → 下一个原子等 90s 才报含糊的 `other` | `_resolve_skill_target`：判据命中才点从者槽；**没写 target 却弹了 → `select_target_unexpected` 立刻停** | `plan_runner` + `phase_detect.select_target_score` |

**两个"选对象"判据的实测数据**（都在 `cv.json` + `docs/THRESHOLDS.md` 台账里）：

- `select_target_score`：标题带模板 `anchors/select_target_title.png`（实采 555,213–772,262），
  区域 (520,190)-(800,278)，阈值 **0.70**。**模态帧 1.000 / 86 张其它帧 ≤0.412**。
  （区域必须收窄：放宽到 (450,180)-(900,300) 时「宝具详细」弹窗能打到 0.585。）
- 御主面板：`MASTER_PANEL_FRAC_MIN=0.40 / SLOT_NEED=2 / BOX_HALF=20`。

---

## 4. 「选对象」事实表（改计划要照着抄）

队伍槽位：**1=夏洛特（魔术师） / 2=奥伯龙（助战） / 3=娄希（狂战士）**
技能键按**先发槽位**分段：`a-c=槽1 / d-f=槽2 / g-i=槽3`（`keymap.skills_slots`）。

| 技能原子 | 是否需要选目标 | 目标 |
|---|---|---|
| `use_master_skill{skill:3}`（t2） | 需要 | **娄希（槽3）** |
| `use_servant_skill{1,3}`（t3，夏洛特技3） | 需要 | **娄希（槽3）** |
| `use_servant_skill{2,2}`（t3，奥伯龙技2） | 需要 | **娄希（槽3）** |
| `use_servant_skill{2,1}`（t3，奥伯龙技1） | 不需要 | — |
| `use_master_skill{skill:1}`（t3） | **实测不需要**（判据 0.336<0.70 放行） | 模板里留了 `target:3`，判据不过就自动放行，不影响 |

写法（模板里）：

```json
{ "op": "use_master_skill", "skill": 3, "target": 3,
  "note": "为什么是这个目标（必须写）" }
```

**校验规则**：`tests/test_record_to_atoms.py::_compare_allowing_human_fields` 允许手补
`note`/`target`，但**模板顶层 note 必须提到 target**，否则测试红（防静默改模板）。
`actions.py` 也校验 `target` 只能是 1–3。

坐标：`keymap.select_target.slots` = 1=(340,420) / 2=(690,420) / **3=(1180,420)**（像素，实测）。

---

## 5. 未完成清单（按优先级，明天挑一个开）

1. **S3-4 声明式 DSL**（首选；IR 已定稳，`SCHEMA_VERSION=1`）：
   解析器 + 9 份现存计划的迁移器，**不碰执行层**。入口 `docs/dev/REFACTOR_PLAN_VS_MASH_20261106.md` §3-C。
2. **助战候选清单**（今天两次参照失效都是靠截图肉眼挑的）：
   `_support_select` 找不到参照时，把可见行（名字横幅图/头像/等级/礼装分）落盘 + 打日志，
   人一眼挑。临时脚本已归档：`work/evidence-20261108/diag_scan.py`（可参考其打分逻辑）。
3. **手牌"假绿"结构校验**：`find_cards` 在立绘/扇形上照样吐 "5 张全 1.00"。
   建议卡槽 ROI 加一条结构证据（卡框边缘/卡面主色占比），不满足就 `hand_unreadable` 停手。
4. **`record_to_atoms` 的"模态期点击不得翻译成技能"守卫**：今天又遇到同族问题
   （夏洛特技3 的模态在录像里也是悬着的；`(1250,556)` 那条白名单就是它留下的痕迹）。
5. **S3-2（换卡事务）** 仍按用户裁定**暂缓**；`order_change` / `cancel` / `reread_hand`
   三个原子仍未接执行器（`runnable=False`，跑到会 `unsupported_atom` 点名）。

---

## 6. 环境与铁律（照旧，压缩版）

- **Python 3.10 only**：`py -3.10 -X utf8 ...`（系统 `python` 是 3.14，会出 8 个假失败）。
- 模拟器 LDPlayer `emulator-5554`、**1600x900**；adb `<platform-tools>/adb.exe`。
- **绝不消耗圣晶石**（复活/回 AP）；金苹果可用。今天全程没碰圣晶石（584 未动）。
- **fail-closed**：判不准就不点、不猜；新失败路径先在 `runner/reasons.py` 登记 code。
- 每个阶段更新交接文档（这条是项目铁律）。
- 测试数**只能增不能减**（减了说明删了守卫）。

---

## 7. 证据在哪

| 内容 | 位置 |
|---|---|
| **验收跑证据（62 帧 + trace）** | `work/live_20261108_ir_acceptance/` |
| 今天的现场帧 / 三个历史助战参照备份 / 诊断脚本 | `work/evidence-20261108/` |
| 今天全过程（11 次真机跑逐次记录，§9–§11） | `docs/dev/HANDOFF_20261108_next_session.md` |
| 新增真机夹具（回归用） | `tests/fixtures/`：`cardsel_fan_20261108.png`、`select_target_modal_20261108.png`、`master_panel_closed_20261108.png`、`master_panel_open_20261108.png` |
| 阈值台账（**改 `cv.json` 必须重生成**） | `docs/THRESHOLDS.md` ← `runner/threshold_ledger.py --write` |

---

## 8. 明天开口第一句可以这么说

> "接着 S3-4 走：先出一版 DSL 的 schema 草案（`wave` / `turn` / `on_shortfall`）和
> 9 份现存计划的迁移映射表，给我审；审完再落解析器。真机今晚先不动。"

---

## 9. 今天（11-08 14:40 → 21:18）时间线

| 时间 | 发生了什么 |
|---|---|
| 14:40 | 读交接文档、开跑前自检（测试 526 绿、模板 3 个、设备在线） |
| 14:53 | 第 1 跑：卡在助战 → 查出**页签坐标过期**、**礼装提示误诊**两个真 bug |
| 15:03 | 参照重存（摸鱼ing）；修页签表 + 礼装提示；新增 `calib_support_tabs.py` |
| 15:20 | 第 4 跑：进关全通，卡在**出卡**（扇形待机被当成平铺）→ 修两步式出卡 |
| 16:09 / 16:34 | 第 5/6 跑：出卡修复验证通过；撞上**同技能连点**伪造原子 → 转换器加 `SKILL_DUP_MS` |
| 18:48 | 第 7 跑：助战好友下线（0 AP） |
| 18:53 | 第 8 跑：队伍指纹红（换好友，0 AP）→ 重存 |
| 18:54 | 第 9 跑：8 个原子过，卡在**夏洛特技3 选对象** |
| 20:24 | 第 10 跑：11/12，卡在**御主面板判据**（CD 图标变暗）→ 判据重写 |
| 21:09 | 第 11 跑：**12 原子全过 → rc=0 + 回放 mismatch=0** ★ |
| 21:18 | 修掉 `--compare` 的胶水 bug（`replay.main(argv)` 签名错），测试 554 绿，提交推送 |

> 11 次真机跑里**只有最后一次花了 AP**（7 AP），其余 10 次全部 fail-closed、零消耗。

---

## 10. S3-4a 已经做了哪一半（21:50 状态）

> 一句话：**编译器写完了、schema 草案写完了、大空洞一份迁完并用测试钉死。
> 现在卡在"等你审 schema"这一步，不是卡在代码。**

| 产物 | 位置 | 说明 |
|---|---|---|
| 编译器 | `runner/dsl.py` | DSL → IR，约 200 行。**只翻译，不碰执行层**；复用 `actions.py` 的错误码体系 |
| schema 草案（要你拍板） | `docs/DSL_V1_SCHEMA.md` | 全量字段表 / 编译映射表 / 错误码 / **§7 有 5 个待拍板问题** / §4 明确"这一版故意不做什么" |
| 第一份迁移 | `quests/大空洞/battle.dsl.json` | 3 个回合 × (skills 模板 + 出卡)，编译出 6 个原子 |
| 等价性测试 | `tests/test_dsl.py` | **15 项全绿**，核心两条：编译产物 == `plan.ir.json`（6 原子）；两边各展开后 == **12 原子**（正是 11-08 真机跑的那 12 个） |

**为什么要审 schema 而不是直接铺开**：`docs/DSL_V1_SCHEMA.md` §7 那 5 条
（`default_shortfall` 要不要 / `wave` 层要不要现在加 / 其余 8 关何时迁 /
三份计划文件并存期谁权威 / `actions` 逃生口留不留）一旦定错，
全量迁移和测试都要返工。**建议先只读那份文档，不用读代码**。

**已知边界（写在文档 §4）**：
- 多档 `on_shortfall`（有序兜底链）→ 报 `dsl_on_shortfall_pending`，那是 S3-4b；
- 不引入 `wave` 层（今天的数据里没有对应物）；
- 不新增执行能力（`order_change`/`cancel`/`reread_hand` 仍是 S3-1 的欠账）。

测试基线更新：554 → **569**（+15）。

---

## 11. 11-08 夜里（22:00 之后）追加的：5 条拍板 + 关卡静态数据

> **一句话**：DSL 的 5 个待拍板问题全部拍完并写进 schema；顺手把"关卡有几面、每面多少血"
> 做成了离线快照，开跑前就能拦住"计划少写一回合"。**真机没碰，一个 AP 没花。**

### 五条决议（详见 `docs/DSL_V1_SCHEMA.md` §7）

1. `default_shortfall` **不加**（字段名预留；将来若加，缺省值只能是 `stop`）；
2. `wave` 层**暂不加**——数据问题已查明（见下），但执行层的"面边界"判据属 S3-4b；
3. 其余 8 关**等全部完成之后再迁**，不批量；
4. **`battle.dsl.json` 是唯一入口**，`plan.ir.json` 降为生成物；封板副本在
   `tests/fixtures/ir_大空洞_20261108_frozen.json`（钉 sha256），等价性测试只对它比
   ⇒ 一次 `dsl.py --write` 不再能把"标准答案"换成编译器自己的输出；
5. `actions` 逃生口**只放尚未实现的原子**（`select_enemy`/`order_change`/`wait_phase`/
   `reread_hand`/`cancel`）且必须写 `note`；**`skills` 只收模板名**；
   **`macro` 不给 DSL 字段** —— 8 关迁移时用 `record_to_atoms.py` 把录像段提成模板。
   （※ 第 5 条目前只写进文档，**代码还没改**：`skills` 内联原子仍能过编译。）

### 关卡静态数据（新增）

| 产物 | 说明 |
|---|---|
| `runner/quest_data.py` | `quests/<关>/waves.json` 快照的读写/校验 + **计划体检**；`--from-chaldea` 生成 |
| `quests/大空洞/waves.json` | id 93000008 / 7 AP / 3 面 / 51668 HP（第 3 面 25416 HP，与 11-08 真机一致） |
| `runner/ir_demo.py::preflight_quest_data` | **预演也走**：出卡回合 < 面数 → `rc=6`，明说"先别花 AP" |
| `tests/test_quest_data.py` | 11 项：少一回合必红 / 多回合放行 / 没快照不拦路 / 来源版本必填 |

测试 **569 → 582**（dsl +2、quest_data +11）。提交 `24b2100` / `9da799b`。

### 数据源现状（下次别再查一遍）

- Chaldea 的数据包**只收免费关卡**（343 关 = 341 free + 2 event），**升级 App 不会多出冠位/活动**；
- `data-cn.chaldea.center` 与 `data.chaldea.center` **字节完全相同** ⇒ 不存在独立国服关卡包；
- 国服只体现在**译名**上：`mappingPatch.json`（日→中）、`wiki.wars.json`（活动战中文标题）；
- 活动/冠位关卡的 HP 只有单关接口有：`/nice/JP/quest/<id>/1`（**带 `/1`**，约 50 KB/关）；
  不带 `/1` 没有 stages。全量包 24.7 MB，本机连 Atlas 17 KB/s（VPN 无效），暂不做。

### 还没做的（下次的入口）

1. **代码落地第 5 条**：`skills` 拒内联原子、`actions` 只收 `runnable=False` 且强制 `note`；
2. 补齐 `skills` 槽白名单缺失的 `token`/`id`（`role=badge` 现在**永远编译不过**，
   月光学姐杀狐2T 有 4 个这样的槽 ⇒ 那关迁不过来）；顺手把 `emblem`/`optimistic`
   从文档里删掉（IR 不认）、槽数上限 5 → 3（与 IR 对齐，现在报错码是 `dsl_compile_invalid`，甩锅编译器）；
3. 关卡 id 对账：等用户下回 `nice_war.json`（24.7 MB）后抽"关卡名 → quest id"，
   再对冠位/活动关卡按需单关取 HP；
4. S3-4b（多档 `on_shortfall` 真·兜底链 + 面边界判据）——**要真机，7 AP/次**。

---

## 12. 11-08 23:20 追加：关卡 id 对账（数据包已拿到）

用户把 Atlas 的 `nice_war.json`（24,756,588 B）放到 `<workspace>\temp\atlas-data\`。
**它不含 quest 列表在 `wars[].quests`（那里永远是空），但在 `wars[].spots[].quests` 里**
—— 15,996 条 `{id, name, type, consume}`。这是把"中文目录名"接到"关卡 id"的钥匙。

### 五个冠位关的 war id（实测）

| 我们的目录 | 职阶 | war id | 该战的关卡 | 备注 |
|---|---|---|---|---|
| 剑冠武藏 | セイバー | 8396 | 16 关 | 94145401–407（Ⅰ–Ⅶ）+ 94145431–437 两套 + 解放戦 94145400 / 認定戦 94145410 |
| 枪冠借两宝红宝具 | ランサー | 8399 | 16 关 | 941468xx 同构 |
| 狂冠海叔 | バーサーカー | 8398 | 16 关 | 941465xx 同构 |
| 骑冠诺亚 | ライダー | 8404 | 16 关 | 941498xx 同构 |
| 杀冠亚兹拉尔 | アサシン | 8405 | 16 关 | 941505xx 同构 |

⚠️ **剑冠武藏的 Ⅰ–Ⅶ 全部是同一只 boss**：「空位・宮本武蔵」，**都只有 1 面**，
HP 从 352,130（Ⅰ）逐级到 3,153,860（Ⅶ）；認定戦 94145410 是 4 只武藏、合计 2,824,695。
⇒ **靠敌人名分不出是哪一档**，只能靠 HP / 你确认在刷的档位（或计划里的回合数反推）。

### 由这条数据得到的两个结论

1. **冠位关是"1 面单挑大血牛"**，所以"回合数 ≥ 面数"的体检对它们几乎无效
   （任何计划都 ≥1 回合）。对这类关卡真正有用的判据是**总 HP vs 队伍单回合输出**，
   不是面数。体检规则保持现状即可，但别指望它拦冠位关的错。
2. **`spots[].quests` 是唯一的关卡名→id 索引**；`wars[].quests` 恒为空（实测 249 个 war 全空）。
   索引 3.2 MB，放 `temp/atlas-data/quest_index.json`，不进仓；重建方式：
   读 `nice_war.json` → 遍历 `wars[].spots[].quests[]`。

### 还没定位的两关（明天）

| 目录 | 为什么没定位 | 怎么定位 |
|---|---|---|
| 终龙娘90++借杀狐 | 索引里搜「龍娘」「ハロウィン」「90++」都没有对应周回本 | 按活动名/开放时间对，或你报一下关卡面板上的名字 |
| 娄希三宝具 | 索引里搜「ロウヒ」0 命中（Louhi 的日文写法待确认） | 同上 |

### 明天从哪开始（按顺序）

1. 用 war id 把 5 个冠位关需要的**那一档**定下来（你说档位最快；否则按 HP 反推）；
   然后 `curl /nice/JP/quest/<id>/1`（52 KB/关，本机 ~3 秒）→ `waves.json`；
2. 定位剩下两关；
3. 然后才是 S3-4a 的代码收尾（`skills` 拒内联原子 / `actions` 只收未实现原子 + note /
   槽白名单补 `token`/`id`）与 8 关迁移（按决议：等全部完成再迁）。

---

## 13. 11-11 晚上：冠位 Ⅶ 快照齐了；DSL 语义层边界落地

### 13.1 五个冠位关全部按最高档 Ⅶ（用户口径）

| 目录 | quest id | 面数 | 合计 HP | boss |
|---|---|---|---|---|
| 剑冠武藏 | 94145407 | 1 | 3,153,860 | 空位・宮本武蔵 |
| 枪冠借两宝红宝具 | 94146807 | 1 | 3,531,284 | ヴァジュラ・マーヤー×2 + インドラ・マガヴァーン |
| 狂冠海叔 | 94146507 | 1 | 3,600,806 | ヘラクレス・イーコール |
| 骑冠诺亚 | 94149807 | 1 | 2,713,490 | ノア・ゾーハル + 取り巻き 5 只 |
| 杀冠亚兹拉尔 | 94150507 | 1 | 2,050,356 | アズライール |

- 两套编号（`94145407` 与 `94145437`）**内容完全一致**（HP/敌人/AP 全同），取前者即可；
- `waves.json` 由新增的 `quest_data.py --from-atlas-quest` 从 Atlas 单关 JSON 生成
  （Chaldea 数据包没有活动关卡，这条路是唯一来源）；
- **体检对它们几乎无效**：都是单面，任何计划都 ≥1 回合。它们该看的是
  "总 HP vs 队伍单回合输出"，不是面数。**别把体检通过当成"这关打得过"。**

### 13.2 两关的处置（用户口径，2026-11-11）

- **终龙娘90++借杀狐**：活动关卡，已刷完 → **不管**；活动过期后**要删掉这个目录**
  （记在这里，免得回头忘了它还占着一个 quests/ 条目）。
- **娄希三宝具**：不是某一关，而是**通用解**（绝大多数 333 关卡都能用）→ **不该有
  `waves.json`**（有反而把它钉死在某一关上）。已加测试：`test_generic_quest_has_no_snapshot`。

### 13.3 DSL 语义层边界：从文档落到代码

`runner/dsl.py` 四改 + 两条新错误码：

| 规则 | 错误码 |
|---|---|
| `skills` 只收模板名（内联原子移除） | `dsl_bad_skills` |
| `actions` 只放 `ESCAPE_HATCH_OPS`（`select_enemy`/`wait_phase`/`order_change`/`cancel`/`reread_hand`），其余（`macro`/`pick`/技能/`include`）拒绝 | `dsl_escape_hatch_closed` |
| 逃生口原子必须写 `note` | `dsl_escape_hatch_no_note` |
| 槽白名单补 `token`/`id`（`role=badge` 以前永远编译不过）；删 `emblem`/`optimistic`（IR 不认） | `dsl_unknown_field` |
| 槽数 5 → 3（与 IR 对齐，以前 4/5 槽报 `dsl_compile_invalid`，把锅甩给编译器） | `dsl_bad_cards` |

**重要修正**：`select_enemy` / `wait_phase` **执行器其实早就实现了**
（`plan_runner.play_select_enemy` / `play_wait_phase` 且已接入分发）；真正
`runnable=False` 的只有 `cancel` / `order_change` / `reread_hand`。
所以逃生口判据从"执行器未实现"改成"**DSL 语义层还没有写法**"——目的不变，
也不会把这两个有执行能力、只是语法层缺位的原子堵死。五个都补上字段后，
`ESCAPE_HATCH_OPS` 应当是空表。

测试：`test_dsl.py` 17 → 24 项（新增 `TestSemanticLayerBoundary` 7 项），
`test_quest_data.py` 11 → 15 项。

---

## 14. 11-11 深夜：五个动作语义化，逃生口收口

### 14.1 新字段（`turns[i]` 级，2026-11-11）

| 字段 | 写法 | 编译成 | 执行器 |
|---|---|---|---|
| `cancel` | `true` | `{"op":"cancel"}` | ❌ 未接（跑到 `unsupported_atom`） |
| `wait` | `"command"` 或 `["command","card_select"]` | `wait_phase{phases}` | ✅ 已有 |
| `swap` | `{"from":1,"to":4}`（1–6，前后排；`from≠to`） | `order_change{from,to}` | ❌ 未接 |
| `select_enemy` | `1`–`3` | `select_enemy{index}` | ✅ 已有（真机验证 2026-11-07） |
| `reread` | `true` | `reread_hand` | ❌ 未接 |

**回合内展开顺序固定**（写进文档也写进代码注释）：

```
cancel → wait → swap → skills → select_enemy → reread → cards
```

不提供"把这五个插到别处"的写法——要插别处就拆成独立回合（一个回合可以只有 `swap`，
不一定出卡；"空回合"的判据已相应放宽）。

### 14.2 逃生口收口

`ESCAPE_HATCH_OPS` 变成**空表**。`actions` 现在写任何原子都报
`dsl_escape_hatch_closed`，并**直接指路**："请改用 turn.select_enemy: 1–3"。
"必须写 note"的机制**仍在**（有测试 `test_note_rule_still_armed_for_future_ops`
临时塞回一个 op 来钉它），留给将来真正新的原子用。

### 14.3 验证方式（离线，零 AP）

- `test_turn_verbs_compile_in_documented_order`：五个全写 → 原子顺序逐一对上；
- `wait` 相位名写错（`commnad`）→ `dsl_bad_turn`（fail-closed，不猜）；
- `swap` 越界/`from==to`、`select_enemy` 越界、`cancel` 写成字符串 → 全部 `dsl_bad_turn`；
- 只有 `swap` 的回合 → 合法，编译出 `order_change` + 后面回合的 `pick`。

`tests/test_dsl.py` 24 → **32** 项。

### 14.4 下一步（挑一个）

1. **8 关迁移**（按决议：等全部完成再迁）——现在 DSL 侧已经收口，可以开始；
   每关用 `record_to_atoms.py` 把录像段提成 `skills/` 模板，DSL 里只写模板名；
2. **S3-4b**：多档 `on_shortfall` 真·兜底链 + 面边界判据——**要真机，7 AP/次**；
3. `cancel`/`order_change`/`reread_hand` 的**执行器实现**（S3-1 欠账），做完这五个动作就全部可执行。

---

## 15. 11-11 22:10：S3-1 欠账补齐，九个原子全部可执行

### 15.1 三个新执行器（`runner/plan_runner.py`）

| 原子 | 实现 | 缺标定时的行为 |
|---|---|---|
| `reread_hand` | 选卡相位重新读手牌 → `self.last_hand` + 日志/trace（**不点任何东西**） | 非选卡相位 → `reread_not_in_card_select`（别处读到的手牌一定是错的） |
| `cancel` | 按 `keymap.cancel` 点一下；**当前没有弹窗/选卡时算空操作，不点** | `cancel_uncalibrated`；点了相位没动 → `cancel_ineffective` |
| `order_change` | 御主技能（`keymap.order_change.master_skill`，默认换人服技 3）→ 前后排选择框 → 点 `slots[from]` → `slots[to]` | `order_change_uncalibrated`；`from/to` 非整数 → `order_change_bad_index` |

`actions.OPS` 里三个 `runnable` 全部翻成 **True**。

### 15.2 新增：开跑前原子预检

`plan_runner._preflight_atoms(seq)`：在**开打前**扫一遍计划，`cancel` 缺
`keymap.cancel`、`order_change` 缺 `master_skill`/`slots` 就立刻停（`*_uncalibrated`），
**一下都不点**。理由：先花掉一管 AP 再在第一个原子停下，是最差的结果。

`runner/reasons.py` 新登记 5 个 code：`cancel_uncalibrated` / `cancel_ineffective` /
`order_change_uncalibrated` / `order_change_bad_index` / `reread_not_in_card_select`。

### 15.3 还没做的：真机标定

代码就位、缺 **两处坐标**（都在 `gui/keymap.json`，已留 `_cancel_note` /
`_order_change_note` 说明）：

```json
"cancel": {"x": ?, "y": ?},
"order_change": {"master_skill": 3,
                 "slots": {"1": [?,?], "2": [?,?], "3": [?,?],
                           "4": [?,?], "5": [?,?], "6": [?,?]}}
```

标定窗口 = 一场战斗内（换人面板只在战斗里出现）。**AP 是开战时就扣的**，
所以这件事要么顺路在一场计划跑里做，要么单独开一场（1 次战斗的 AP）。
⚠️ 别用圣晶石。

### 15.4 测试

`tests/test_plan_runner.py` 新增 `TestNewSmallExecutors`（8 项）：
- 重读手牌**零点击**、非选卡相位拒绝且不留半份读数；
- cancel 无标定零点击 / 没有可取消的东西时空操作 / 点了没反应报 ineffective；
- order_change 无标定零点击、非整数 index 报 bad_index；
- 预检拦截时 `adb.taps == []`（这条是"不许白点"的硬保证）。

---

## 16. 11-11 22:30：换人面板**真机标定完成**

用户带换人服开了一场大空洞（wave1，3 只 3763 HP 的龙牙兵，与快照一致），
在 command 相位现场标定。工具：`runner/calib_order_change.py`（新增，可复跑）。

### 16.1 标定结果（已写进 `gui/keymap.json` 的 `order_change`）

| 键 | 值（1600x900 像素） |
|---|---|
| `master_skill` | 3（换人服技 3） |
| `slots` 1–3（首发） | (171,433) / (421,433) / (671,433) |
| `slots` 4–6（支援） | (921,433) / (1171,433) / (1421,433) |
| `confirm`（进行更替） | (795,785) |
| `close`（右上 ×） | (1529,176) |

### 16.2 现场验证到哪一步

- **打开链路**：御主技能 (1508,372) → 技 3 (1370,382) → 面板弹出 ✅；
- **槽位**：点 (921,433)（娄希/支援）与 (421,433)（奥伯龙/首发）后，
  「进行更替」按钮由灰变亮 ⇒ 两组各被选中 ✅；
- **关闭**：点 (1529,176) → 面板关闭、相位回到 `command`、**阵容未变** ✅
  （全程没按「进行更替」，所以没有真的换人）。

### 16.3 三个必须记住的现场事实

1. **换人面板的相位是 `other`**，不是 `popup` —— 拿 popup 判据去等它一定超时；
2. **卡片被选中时没有持久的视觉高亮**：点下去只有 0.25s 的按压闪光，
   1s 后画面与原来逐像素相同。判据只能是**「进行更替」按钮的亮/灰**；
3. 面板里点卡片后若什么都不做就关掉，**技能仍在 CD**（技能在点下去那一刻就消费了）。

### 16.4 没验证的（诚实记录）

- **「进行更替」没按过**：按了就是真换人，会改动用户正在刷的队伍。
  坐标是量出来的（按钮 bbox x 590..1010 / y 745..825 → 中心 795,785），
  但**端到端（swap 真的生效）尚未实测**。要验得专门开一场允许换人的战斗。

### 16.5 代码增强

`play_order_change`：确认键没点成时 → 先按 `keymap.order_change.close` 关掉面板再报错。
否则面板挂着，后续点击全打在它上面（历史事故同款）。

### 16.6 还剩 `cancel` 未标定

`cancel`（关弹窗/退出选卡）仍缺 `keymap.cancel`。标定窗口同样是战斗内：
点「攻击」进选卡（**不提交**）→ 找左下/返回按钮 → 点它退回 command 即完成一次
自证式标定。**风险**：进选卡后若点错成攻击就真的出牌了，所以要先确认按钮位置。

---

## 17. 11-11 22:35：`cancel` 也标定完了（同一场战斗）

同一场大空洞（wave1，未出牌、未换人），趁在 command 相位把 `cancel` 做掉。

### 17.1 结果（写进 `gui/keymap.json` 的 `cancel`）

| 键 | 值 |
|---|---|
| `x, y` | **(1500, 854)** —— 选卡界面右下角「◀ 返回」（bbox x1431..1570 / y835..874） |
| `only_phase` | `card_select` —— **标定范围只到选卡界面** |

### 17.2 自证式验证（这就是 cancel 的标准验法）

1. command → 点「攻击」(1420,770) → 相位变 `card_select`（**这一步不提交出牌**）；
2. 点「返回」(1500,854) → 相位回到 `command`；
3. 全程敌方 3 只 3763 HP 未变、梅芙 NP 仍 100%、没有出过一张卡 ⇒ 只进出了选卡。

### 17.3 由此定的运行规则

`play_cancel` 新增 `only_phase` 语义：**坐标只在标定过的相位成立**。当前只标了
选卡界面，所以在弹窗/target_select 等相位上 `cancel` 会**明确不点**（日志写一句），
而不是拿"选卡的返回键"去点别的弹窗。将来标了弹窗的关闭键，再加一份坐标即可
（`cancel` 可以改成 `by_phase: {card_select: [x,y], popup: [x,y]}`）。

### 17.4 现在两个标定件都齐了

| 原子 | 标定 | 验证程度 |
|---|---|---|
| `cancel` | ✅ (1500,854) + only_phase | **端到端验过**（进选卡→返回→回 command） |
| `order_change` | ✅ 6 槽 + confirm + close | 打开/选人/关闭验过；**confirm 未按过**（怕改动正在刷的队伍） |

---

## 18. 11-11 22:50：换人**端到端真机验证通过** ✅

用户又开了一场大空洞（wave1，3×3763 HP），队伍：夏洛特(1) / 奥伯龙(2,助战) / 娄希(3,狂战 NP120%)。

### 18.1 怎么验的（跑的是真代码，不是手点坐标）

用一条只有 `order_change` 原子的 IR 计划，走 `PlanRunner.run()` 全链路：

```python
plan = {"schema_version": 1, "quest": "大空洞",
        "atoms": [{"op": "order_change", "from": 1, "to": 4}]}
PR.PlanRunner(plan, "quests/大空洞", live=True, ...).run()
```

日志（成功部分）：

```
=== 序列 1/1: order_change ===
command 连续 4 拍确认（回合结束/敌方行动演出已结束）
换人：1 → 4 已点并确认（效果由后续原子的相位判据兜底）
```

**画面证据**：`work/calib_swap_live/01_before.png`（夏洛特在 1 号位）→
`02_while_running.png`（**梅芙在 1 号位**，夏洛特下场）。面板自动关闭，相位回 `command`。

### 18.2 一个"看起来像失败"的 rc=2

`rc=2 / reason=settle_timeout`：全部原子跑完之后，`run()` 会等 `result` 相位
（正常计划最后一定有出卡出手，等结算是合理的）。**单独跑一条换人原子时没有结算可等**，
于是 90s×3 后超时。⇒ **这不是换人失败**，是探针计划的收尾语义不对。

**教训（写给下次标定）**：标定/探针别走 `run()`，直接调 `runner.play_xxx(atom)`；
否则每次白等 4–5 分钟。

### 18.3 现在的状态

- `order_change` / `cancel` 两个标定件**都已真机验证**；
- 五个语义动作（wait / select_enemy / reread / cancel / swap）全部可执行；
- 换人服技能 3 在本场已进 CD；测试把 1 号位换成了梅芙（用户知情）。

---

## 19. 11-11 23:0x：S3-4b 前半 —— 有序兜底链（离线完成）

### 19.1 做了什么

`missing` 从"单档字符串"扩展到"**字符串或有序数组**"，三处一起改：

| 层 | 改动 |
|---|---|
| DSL（`runner/dsl.py`） | `on_shortfall` 接受多档；**单档仍编译成字符串**（既有 IR 逐字节不变，封板副本测试照绿），多档编译成数组。链里非法档/空数组 → `dsl_bad_cards` |
| IR（`runner/actions.py`） | 无需改：`missing` 本就原样透传 |
| 解析（`gui/strategy.py`） | 新增 `_normalize_chain` / `_try_tier`；`resolve` 逐档尝试，第一个点得到的档胜出；链尾 `skip`/`stop` 决定全试完的处置；**链尾没有终态标记 → `stop`**（fail-closed）。单档=一元链，27 项老测试全绿 |

顺手修掉一个真 bug：`resolve` 顶部原来有 `if missing not in VALID_MISSING: missing = "stop"`，
**数组会被判非法而静默降级成 stop**——不删掉它，多档永远不会生效（第一版就踩了）。

校验（`validate_plan_levels`）也扩到链：空数组报错、链里非法档报错、
`color` 与任一 `any_<异色>` 档矛盾报错、`skip` 警告按**链尾**判。

### 19.2 语义（写死，别改）

```
role 精确匹配 → 档 1 → 档 2 → … → 链尾
```

- 任一档点到 → 记 `confidence=low` + `reason=fallback_<档名>`，不再往下试；
- 全试完 → 链尾是 `skip` 就跳过（`rule=skip`），否则停手（`rule=stop`）；
- 链尾没有 `stop`/`skip`（例如 `["any_red","any"]`）→ 兜底按 `stop`；
- `exhausted`（有候选但都被后续独占卡预定）单独标记，不混进"漏检"。

### 19.3 测试

`tests/test_strategy.py` 新增 `TestFallbackChain`（6 项）；`tests/test_dsl.py` 把
"多档必须拒绝"改成"多档编译成数组"，并新增"单档仍是字符串"的回归。

### 19.4 还没做的两半（下次入口）

1. **面边界判据**：判断"还在这一面/已进下一面"。要用敌方剩余数量/血条，属执行层
   + 新 CV 判据 ⇒ **必须真机**（7 AP/次）。这是 S3-4b 的真难点，兜底链只是前半。
2. **真机验链**：离线已钉死逻辑，真机只需验"**点了第 1 档就不再点第 2 档**"——
   多档最怕的是重复点（多出一张卡 = 出卡数错 = 停在选卡）。
