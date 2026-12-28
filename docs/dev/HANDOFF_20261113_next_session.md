# 交接：2026-11-14 从这里开始

> **一句话**：**S3-4b 全部做完了**。① 面边界判据用纯 CV 读出「战斗场次 N/M」
> （**没有引入 OCR**）并接进执行器，策略由用户拍板为「只在分歧时 fail-closed 停下」，
> **真机跑通一场 3 面全过的战斗**（`rc=0`，三次面边界全中）；② **9 关 legacy
> `plan.json` 全部迁到 `battle.dsl.json`**，每关的技能段由 `record_to_atoms --fold`
> 从同一段录像自动提出（折叠前 32 个 unmapped 手势，折叠后全为 0）。
> 顺手修了三个真 bug：`classify()` 的 `target_select` 曾用错模板（死分支）、
> `--record-frames` 相对路径被二次拼接、`geom` 里 `cancel`/`order_change` 九键漏在
> `COORD_SCHEMA` 外。
> **测试 722 全绿**，分支 `refactor/v2`，HEAD 见 `git log -1`。
>
> 本文取代 `HANDOFF_20261112_next_session.md` 作为"明天先读这个"。

---

## 1. 三句话现状

1. **九个动作原子全部可执行**，DSL 已收口（同 11-12 的结论，未变）。
2. **S3-4b 后半做完了**：`runner/hud_wave.py` 能纯 CV 读出右上「战斗场次 N/M」，
   `PlanRunner._observe_wave()` 每个 step 边界采样一次并落 `wave` 事件；
   **处置策略已落盘**（见下条）。
3. **面边界策略 = 「只在分歧时 fail-closed 停下」**（用户 2026-11-13 拍板，已实现）：
   正常路径（上个回合出完卡的 `pick` 之后读到 `next`）**完全不管**；
   只有「本回合还没出卡，面却已经换了」和 `back` 才停（新 reason
   `wave_boundary_unexpected`，`rc=2`），不盲点。**这条路径只在离线测试里验证过，
   真机从未触发过**（幸福路径本来就不该触发）。
4. **9 关迁移全部完成**（同一天夜里）：`runner/record_to_atoms.py` 加了 `--fold`
   （消费 `import_record` 早就打在每条手势上的 `promo` 标签），7 关的 32 个
   unmapped 手势全部折叠成 `target` / `order_change`；尺子
   `runner/plan_equivalence.py` 跟着开 fold，10 关跑出 **0 关不一致、0 段 unverified**。

---

## 2. 今天（2026-11-13）的十二个 commit

| commit | 内容 |
|---|---|
| `e4d6eb6` | 修基线回归：`cancel`/`order_change` 九键补进 `COORD_SCHEMA` 并归一化（618 恢复全绿） |
| `d5e61f2` | 修 `classify()` 的 `target_select` 判据（**曾用错模板 = 死分支**），换 52×194 纯文字带 + region 改 `(520,190,900,278)` |
| `fa11242` | 重生成构建期清单（原清单 343 个文件，实际 383，过期严重） |
| `e1374a0` | **S3-4b 后半第一步**：`runner/hud_wave.py`，把「战斗场次 N/M」做成离线可读的 CV 判据 |
| `2eb7a0e` | **S3-4b 后半第二步**：接进执行器（`_observe_wave`，只观测不判定） |
| `a10c534` | 修 `--record-frames` 路径二次拼接 + 真机 3 面帧包入库当回归 |
| `bb885d5` | **S3-4b 后半第三步**：面边界策略落盘（`_wave_diverged` + `wave_boundary_unexpected`），687 全绿 |
| `f45adfb` | **迁移尺子**：`runner/plan_equivalence.py`（两层比对）+ 18 项测试，705 全绿 |
| `286e2d1` | 迁移第 2 关：娄希三宝具（含复制 `record_ignore.json`），708 全绿 |
| `6cf4ca8` | **提取器消费 `promo`**：目标点击折成上一个技能的 `target`、换人两击折成 `order_change`，11 项新测试，719 全绿 |
| `7295cef` | **迁移收尾：剩下 7 关全部迁完**（10 个新模板 + 7 份 DSL + 7 份 IR），722 全绿 |
| `67c0ed2` | 重生成构建期清单（412 个文件） |

---

## 3. 今晚这一场真机（B 级证据，第一次 3 面全过）

命令：

```bash
py -3.10 -X utf8 runner/plan_runner.py --plan quests/大空洞/plan.ir.json \
  --outdir temp/_live_run2 \
  --record-frames "<repo>/temp/_live_run2/frames" --live
```

结果：`rc=0` / `card_terminal_result` / `12/12 步` / `27 次点击` / **AP 7**。

**面边界三次全中**：

```json
{"num":1,"den":3,"event":"first","num_score":1.0,   "den_score":0.8741,"frame":"f0006","tag":"before:pick"}
{"num":2,"den":3,"event":"next", "num_score":0.9851,"den_score":0.8741,"frame":"f0065","tag":"before:use_servant_skill"}
{"num":3,"den":3,"event":"next", "num_score":1.0,   "den_score":0.8741,"frame":"f0152","tag":"before:use_servant_skill"}
```

`end` 事件带 `waves_seen: [1,2,3]`。

**`target_select` 新判据三次全中**：日志「检测到「请选择对象」（模板分=1.000）→ 点从者槽 3」
「已关闭（1.000 → 0.115）」×2；序列 4 御主技「未见「请选择对象」（0.193 < 0.70）→ 不需要选目标」。
旧模板在这一帧上是 0.726——离阈值只有 0.026。

**回放**：`temp/_live_run2/frames` 64 帧 → `replay.py` mismatch=0。

---

## 4. 手里的关键资产（别重复劳动）

### 4.1 HUD 读取器（`runner/hud_wave.py`，今天新写）

- 纯 CV，**不用 OCR**：二值化（`gray > 200`）→ 列投影切「分子 / 斜杠 / 分母」三段 →
  letterbox 到 24×24 → `TM_CCOEFF_NORMED` 对 72×24 字形表（`anchors/hud_wave_digits.png`）打分。
- 判据：`score >= 0.70` **且** `margin >= 0.25`（最优-次优；「2 vs 3」互打 0.48，
  只看 score 会乱选）。
- ROI `(1080, 8, 1200, 58)`，基准 1600×900，按帧尺寸缩放。
- `work/**` 全量：**read=107 / rejected=206 / 0 低置信 / 0 例 num>den**。
  被拒的全是没战斗 HUD 的画面（选卡/结算/羁绊/弹窗/桌面），是期望的 fail-closed。
- **分辨率边界**：`sx > 1.0` 时先把 ROI 用 `INTER_AREA` 缩回基准尺寸再二值化
  （不缩的话 1920 会掉到 0.644、2560 掉到 0.605）。缩小方向有两处贴边
  （1280 的「1」= 0.688、1440 的「3」= 0.683），**决定不修**——按「未知 ≠ 否定」，
  读不出就重拍一帧，绝不靠调低阈值换"能读"。
- API：`read_wave(img, cfg=None, info=None)`（失败返回 None + `info["why"]`）、
  `same` / `advanced`、`class WaveTracker`（`observe_reading` / `observe`，
  事件 `first/same/next/back/unknown`）。

### 4.2 黄金帧包（今天新增，`tests/fixtures/frames_大空洞_20261113_3waves/`）

10 张代表帧 / 2.8MB（原包 64 帧 / 15MB）。**第一份含真实 `next` 面边界的入库帧包**。
`pack_meta.json` 记了来源命令与挑帧理由。

⚠️ **这一包里没有 `target_select`**：真跑时那个模态只在 `_resolve_skill_target` 的临时
截图里出现过（事后被覆盖），录进帧包的采样没撞上。那条判据由
`tests/fixtures/select_target_modal_20261108.png` + `skill_use_dialog_20261107.jpg` 覆盖。

### 4.3 既有真机标定（未变）

`gui/keymap.json`：`cancel = {x,y,only_phase:"card_select"}`、
`order_change`（`master_skill:3` + 6 槽 + confirm + close）、`select_target.slots`
（1/2/3 = `(340,420)`/`(690,420)`/`(1180,420)`）。
**坐标一律归一化**（`gui/geom.py` 的 `COORD_SCHEMA`；今天补的九键就在这里）。

### 4.4 别删的东西

- `tests/fixtures/ir_大空洞_20261108_frozen.json`（钉 sha256，改不了）
- `anchors/target_dialog.png`（**内容是错的**——Buff 详情弹窗而不是「请选择对象」——
  但 `package/entry.py:84` 与 `docs/dev/LESSONS_20260901.md:116` 都引用它，别删）
- `quests/大空洞/record_ignore.json`（白名单是**按关卡目录**读的，
  `娄希三宝具` 目录没有这份文件，所以那边同一个点仍会报 unmapped）

---

## 5. 明天从哪开始（按性价比排序）

> **2026-11-13 收工时的状态**：入口 A（面边界策略）与入口 B（8 关迁移）**都做完了**，
> 离线部分没有剩下的活。真正还没做的只有下面这几件，**全部要真机**：
> ① 入口 C 多档兜底链（没跑过）；② 面边界分歧路径（没触发过，建议搭车）；
> ③ 7 关新 DSL 的首跑（挑一关便宜的）；④ 入口 D 的 y 值顺手校（可选）。

### 入口 A：面边界策略（**已定案并落盘，只剩真机旁证**）

用户 2026-11-13 拍板：**只在分歧时 fail-closed 停下**。已实现：

- `PlanRunner._wave_diverged(ev, prev_op)`（静态方法，8 行，真值表见 docstring）；
- `run()` 主循环里 `prev_op = seq[i-2].get("op")`，把 `_observe_wave()` 的返回值
  **只喂给这个判据**（AST 守卫钉死不许喂别处）；
- 分歧 → `_end("wave_boundary_unexpected", ...)`，`rc=2`，`trace` 带 `seq`/`step`/
  `prev_op`/`wave`；
- `runner/reasons.py` 登记了新 code，hint 告诉现场怎么离线查
  （`runner/quest_data.py --plan`）。

**为什么不选另外两种**：①「读到 next 就跳过剩余原子」在已验证的计划结构下是**空操作**
（三个 `next` 全在 `pick` 之后，那个位置的"剩余原子"就是下一面的技能，跳过反而错）；
②「插等待」解决的是演出时长问题，而 `play_cards` 自己已经等到下一面 command 稳定
（`AFTER_CARDS_TIMEOUT=180` + 静置 12s + 复检），再等是重复劳动。

**剩下的**：这条路径**真机从没触发过**（幸福路径本来就不触发）。要拿到真机旁证，
只能构造一次"计划故意少一个回合"的场景——那是**故意浪费 7 AP**，建议等有别的
真机任务（比如入口 C）时搭车做，别单独花。

### 入口 B：8 关迁移（**✅ 已全部做完，2026-11-13 夜里**）

⚠️ 交接文档原来的说法**不成立**：`dsl.compile_to_ir()` 得到 6 个原子（3 个 `include` +
3 个 `pick`），legacy `plan.json` 也是 6 个（3 个 `macro` + 3 个 `pick`），但
`templates.expand` **不展开 `macro`**（不在 `ALLOWED_OPS` 里），而 `include` 展开成模板里的
**显式技能原子**（t1=1 / t2=4 / t3=4 = 12 个）。所以两边**字面永不相等**。

实测反证（大空洞逐段对照 `record_to_atoms.extract_segment` 与 `skills/` 模板）：

| 段 | legacy 提取（无 target） | `skills/` 模板（有 target） |
|---|---|---|
| S1 | `[{3,1}]` | `t1_luoxi_skill1` 完全相同 ✅ |
| S2 | `[{3,3}]` + 御主技3 + `{1,1}` + `{1,2}` | 同序，但**御主技3 多 `target:3`** |
| S3 | `[{1,3}]` + `{2,1}` + `{2,2}` + 御主技1 | 同序，但**三条多 `target:3`** |

⇒ **DSL 不是录像的机械翻译，它含人工语义修正（补 target）**。尺子只能定成：
① `macro` 段覆盖集合相同；② `cards` 的 turn/slots 逐项相同；
③ **允许 DSL 侧多 `target`，不允许少、不允许顺序变**。

**上面这些分析最后都落地了**（同一个夜里）：

1. **`record_to_atoms.py --fold`**：消费 `import_record` 早就打在每条手势上的 `promo`
   标签，把「请选择对象」点击折成上一个技能的 `target`、把换人面板两击折成
   `order_change`。折叠前 7 关共 **32 个 unmapped**，折叠后**每一段都是 0**。
   - 判定**只看 x**：三簇中心 413 / 803 / 1163 vs 槽位 x 340 / 690 / 1180，
     25 次点击零错配；`y` 完全不参与（`select_target.slots` 的 y=420 与实测
     y=471..522 差 ~100px，比 y 必错）。
   - **换人判定必须先于御主技能判定**：实测换人第一击 `(1437,418)` 离
     `master_skills.open` 只有 85px，否则会被当成"又点了一次展开按钮"。
   - **`promo == "enemy_target"` 一律不折叠**：给敌人选目标也落在 y=498 那一行，
     和立绘带重叠，只能靠 `promo` 排除。
   - `fold` 默认 **False**，老行为逐字节不变（既有 21 项测试照绿）。
2. **尺子开 fold**：`compare_tier2` 用 `extract_segment(..., fold=True)`，
   否则尺子会拿一套比今天弱的口径去判今天的迁移。
3. **7 关各写一份 `battle.dsl.json` + 生成 `plan.ir.json`**，技能段走**关卡自己的**
   `skills/` 模板（`--fold` 直接从同一段录像提出，不是手抄）：
   `剑冠武藏` wz_jg_s1(15) / `月光学姐杀狐2T` yg_t1(10)+yg_t2(3) /
   `杀冠亚兹拉尔-借杀狐` sgj_s1(8)+sgj_s2(2) / `枪冠借两宝红宝具` qg_s1(14) /
   `狂冠海叔` kg_s1(10) / `终龙娘90++借杀狐` zl_s1(6)+zl_s2(2)+zl_s1b(5) /
   `骑冠诺亚` qgnoah_s1(7)。
   **为什么只有第 1 个回合带技能**：各关录像里只有 1 个攻击手势（剑冠 81859 /
   诺亚 42162 / 枪冠 75020 / 狂冠 54839），一段录像只对应一个回合，其余回合是
   纯出卡回合——这与 legacy 完全一致。
4. 结果：`runner/plan_equivalence.py "quests/*"` → **10 关，0 关不一致，
   0 段 unverified**；`unsupported_ops` 全空（每个原子都可执行）。

### 入口 C：真机验多档兜底链（1 次真机，可与 A 合并）

只验一件最危险的事：**点了第 1 档之后不要再点第 2 档**。
做法：3 回合计划，第 1 回合给「第 1 档必空」的链（`on_shortfall: ["any_red","any"]`，
手里没红卡）。

**探针计划已经备好了**（`temp/_probe_chain/`，不入库、不改 `quests/`）：
它从 `quests/大空洞/battle.dsl.json` 复制一份，只把**第 1 回合第 2 槽**改成
`{"role":"badge","token":"ZZZ","color":"red","on_shortfall":["any_red","any"]}`。
`token:"ZZZ"` 这个纹章不存在 ⇒ role 永远命中不了 ⇒ **必然走兜底链**，先 `any_red`
再 `any`。这样兜底链在真机上真的跑一次，而打法完全不变（仍是 NP + 2 张卡）。

跑法（AP 7，与 大空洞 同关）：

```bash
py -3.10 -X utf8 runner/dsl.py temp/_probe_chain/battle.dsl.json \
  --write temp/_probe_chain/plan.ir.json          # 已生成，改了就重跑
py -3.10 -X utf8 runner/plan_runner.py --plan temp/_probe_chain/plan.ir.json \
  --quest quests/大空洞 --outdir temp/_live_chain \
  --record-frames "<repo>/temp/_live_chain/frames" --live
```

看什么：日志里第 1 回合的「出卡解析」必须是 `2(fallback_any_red)`（第 1 档胜出）；
如果看到 `2(fallback_any)` 说明手里一张红卡都没有（那就换个关卡或者先确认手牌），
而**只要出现 4 次点击就是 bug**（多档链重复点）。离线替身已钉死这两点
（`tests/test_plan_runner.py::TestCardPlayer::test_chain_stops_after_first_hit` /
`test_chain_falls_through_to_second_tier`），真机这一次只是补 B 级旁证。

**顺带能搭车的两件**：① 面边界分歧路径（把计划的回合数改少一个再跑，代价是这场
必然失败，只为了看 `wave_boundary_unexpected` 真的会停）；② 7 关新 DSL 首跑
（挑 `月光学姐杀狐2T`，它没有 waves.json、回合数少、AP 便宜）。

### 入口 D：`select_target.slots` 的 y 偏高（真机，可选，**已不阻塞任何事**）

原来以为它会挡住迁移，结果**没有**：`_resolve_skill_target` 用的是
`select_target.slots`（y=420），而录像里的实际点击在 y≈470–520。两者差 ~100px，
但真机 2026-11-13 两次「请选择对象」都点中了（日志「点从者槽 3」→「已关闭
1.000 → 0.115」）——说明 y=420 那一行**也在立绘上**，只是偏上。

所以这条从"迁移前置"降级成"下次真机顺手校一下"：如果要重标，就照
`cancel`/`order_change` 的做法加进 `gui/geom.py` 的 `COORD_SCHEMA` 并归一化，
别直接写像素（2026-11-13 那次基线回归就是这么来的）。

---

## 6. 今天踩的坑（明天的你会想提前知道）

| # | 坑 | 现在怎么办 |
|---|---|---|
| 1 | **`--record-frames` 的相对路径不再拼 outdir**（修 #16） | 想放 outdir 里就写全路径；`frames` 会落到当前目录 |
| 2 | **`PlanRunner.__init__` 会对 outdir 做 `unique_dir()`**（同秒冲突改名 `_2`） | 任何"基于 outdir 拼路径"的逻辑都必须放在 `__init__` 之后 |
| 3 | **`cv2.resize` 放大帧会把细笔画拉粗**（「1」只有 7px 宽） | HUD 的 ROI 在 `sx > 1.0` 时先缩回基准尺寸 |
| 4 | **`json.dump` 重写 `cv.json` 会把整份手写风格打散**（diff 从 +15 变 +96/-25） | 改 `cv.json` 一律用文本编辑插入，别整体 dump |
| 5 | **`record_to_atoms.extract_segment` 的返回不是 2 元组** | 写尺子前先 `inspect.signature` 或读源码，别照猜解包 |
| 6 | **御主服装不对会让 `master:3` 变成换人面板**（不是加 buff） | 跑之前确认穿的是配套服装；换人面板相位是 `other` |
| 7 | **帧包的采样撞不上 `target_select` 模态**（它只存在几百毫秒） | 要给那条判据留证据，得在 `_resolve_skill_target` 里显式存图，或单独抓帧 |
| 8 | 探针计划别走 `PlanRunner.run()`（会白等 result 相位 90s×3） | 直接调 `runner.play_xxx(atom)` |
| 9 | **`live=True` 的 `run()` 跑完序列会去等 300s 结算** | 只验控制流的离线测试用 `live=False`（dry，走 `dry_done` 直接返回） |

---

## 7. 环境与铁律（照旧，压缩版）

- **Python 3.10 only**：`py -3.10 -X utf8 ...`（系统 `python` 是 3.14）。
- 模拟器 LDPlayer `emulator-5554`、**1600x900**；adb `<platform-tools>/adb.exe`。
  截图必须 `adb exec-out screencap -p > 文件`（该 ROM 不吃 `adb shell screencap -p`）。
- **绝不消耗圣晶石**；金苹果可用。**AP 在开战时扣**（大空洞 7 AP，冠位 40 AP）。
- **fail-closed**：判不准就不点、不猜；新失败路径先在 `runner/reasons.py` 登记 code。
- **测试数只能增不能减**（今天 618 → 648 → 662 → 676 → 687 → 705 → 708 → 719 → 722）；
  改 `cv.json` 必须重生成 `docs/THRESHOLDS.md`
  （`py -3.10 -X utf8 runner/threshold_ledger.py --write`）。
- **取证纪律**（AGENTS.md v1.2）：静态读码 = A 级，本机实跑 = B 级，**A 不能当 B 写**。
  今天面边界与 target_select 都是 B 级（真机三次全中）。
- 每个阶段更新交接文档。开跑前自检：

```bash
cd "<repo>"
<platform-tools>/adb.exe devices
py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"   # 期望 722 全绿
py -3.10 -X utf8 runner/plan_equivalence.py "quests/*"          # 期望 10 关 0 关不一致
```

---

## 8. 开口第一句可以这么说

> "S3-4b 全做完了：面边界判据（纯 CV，不引入 OCR）+ 9 关迁移（722 全绿，
> 尺子跑出 10 关 0 关不一致、0 段 unverified）。剩下来的都是要真机的活——
> 多档兜底链没跑过、面边界分歧路径没触发过、7 关新 DSL 一次都没真机跑过。
> 建议下一次真机挑一关便宜的（大空洞 7 AP）先把 7 关里的一关跑通，
> 顺便搭车验兜底链和面边界分歧路径。"

---

## 9. 未验证边界（照 AGENTS.md v1.2 的要求）

- **面边界分歧路径**：`_wave_diverged` 的三种判定（`next` 后非 `pick`、`back`）只在
  离线测试里验证过，**真机从未触发**——因为幸福路径本来就不该触发。要拿真机旁证
  只能故意构造"计划少一个回合"的场景（浪费 7 AP，建议搭车做）。
- **多档兜底链真机**：完全没跑过（逻辑有 `TestFallbackChain` 钉着）。
- **7 关新 DSL 的真机**：**一次都没跑过**。它们与 legacy 等价是 B 级（本机实跑尺子）
  结论，不是"打法一定对"的结论。只有 大空洞 真机跑过（`rc=0`，3 面全通）。
  ⚠️ 而且那 7 关的**第二层比对是弱证明**：技能模板是用 `--fold` 从同一段录像生成的，
  所以它证明「DSL 的技能序列 = 录像折出来的序列」（挡手抄错），但**不能**证明
  「fold 本身折对了」——若折叠把某一下归错槽位，模板会一起错、尺子照样判等价。
  强证明只有 大空洞/娄希三宝具 那两关（模板是 2026-11-08 真机跑通后手工定稿的）。
  这条已写进 `runner/plan_equivalence.py` 的模块 docstring。
- **`quest_data` 的回合数提示**：剑冠/枪冠/狂冠/诺亚 报「出卡回合数 > 面数」——
  这与 legacy `plan.json` 的情况**完全相同**（原本就是这样），不是迁移引入的。
- **`target_pick` 左带**：只有"和 `select_target.slots` 差 38–89px"这个观察，
  **没有真机标定**，也不知道那 26 个点里有多少是"选我方从者"、多少是别的。
- **`work/**` 389 帧的读数正确性**：只有 4 帧有 ground truth（全部正确），
  其余靠"序列单调 + 无 num>den"间接判断，**不是逐帧核对**。
- **助战参照**：`quests/大空洞/support_ref.json` 指向的奥伯龙今晚不在助战列表
  （程序遍历 10 个页签 + 刷新 3 轮后 fail-closed 停手，AP 未扣）。这一场是人工点的助战。
