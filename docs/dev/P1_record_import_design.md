# P1 设计：multi-record 导入器（runner/import_record.py）

> 日期：2026-09-01　状态：设计评审（v2：状态机改为"角色游程切分"，修复右上收拢误删问题）
> 上游约束：本文件只做"把 .record 变为确定性固定段"，**不做语义/不做 when/expect/不做通用执行器**。

## 1. 目标 / 非目标

目标：
1. 输入 1..N 个 .record 文件（含 mergedRecords 单文件多段），输出统一"段库"JSON。
2. 自动剥离"选卡区点击"（随机部分），只保留固定手势（技能/目标弹窗/右上/攻击）。
3. 在"攻击"处切段：每段 = 一段固定操作（段尾=攻击 → exit=card_select）。
4. 产出人可读预览，供人工确认段边界与可疑手势。

非目标（明确排除）：
- 不生成 when/expect/name 语义标注（这些由编排层 plan.sequence 显式声明）。
- 不识别"这是哪个技能"；技能身份由 .record 本身 + 用户命名段名（如 T1_技能_攻击）承担。
- 不处理段内失败重试（重试=技能二次释放，由 P4 段玩家负责"停手"）。

## 2. 输入格式（已实测）

- 顶层：`{"operations":[...], "recordInfo":{...}}`，或 `{"mergedRecords":[<record>...], "recordInfo":...}`。
- `operations` 元素：
  - `ImeClipboard`：剪贴板（本项目忽略并计数）。
  - `PutMultiTouch`：`timing(ms) + points[{id,x,y,state}]`；x/y 为**虚拟坐标 ÷12 = 1600x900 设备坐标**。
  - 手势合成：同 id 的 state=1（按下/移动）→ state=0（抬起）为一个手势；state=1 连续多点=移动轨迹；
    `points=[]` 为帧同步（忽略）。
- `recordInfo`：resolutionWidth/Height（可能为 0 → 回退 1600x900）、createTime（时间仅记录，
  accelerateTimes **不使用**——回放节奏由 P4 决定，导入层不吃加速）。
- mergedRecords 子记录：各部 timing 从 0 重新开始，需叠加前部偏移。

## 3. 输出 schema（record_store）

```json
{
  "record_store_version": 1,
  "source": "学姐杀狐2T月光",
  "source_files": ["example/学姐杀狐2T月光.record"],
  "res": [1600, 900],
  "scale": 12,
  "segments": [
    {"name": "S1", "entry_hint": "command", "exit_hint": "card_select",
     "has_attack": true, "start_ms": 0, "end_ms": 25427,
     "gestures": [
       {"t_ms": 0,    "type": "tap", "x": 1007, "y": 731},
       {"t_ms": 2000, "type": "tap", "x": 1464, "y": 742}
     ]}
  ],
  "dropped_cards": 8,
  "card_windows_ms": [[25427, 29600]],
  "tail": [{"t_ms": 30000, "type": "tap", "x": 1103, "y": 602, "why": "fixed_run_without_attack"}],
  "suspicious": [{"t_ms": 13685, "x": 388, "y": 533, "why": "unknown_region"}]
}
```

**段库来源字段（2026-09-13 新增，用户需求 4）**：段库 JSON 额外记录源 `.record` 的出处指纹，
用于回答"这个段库来自哪份录制、是不是最新"（权威来源＝模拟器目录
`<LDPlayer-root>\LDPlayer14\vms\operationRecords\`；工程 `example/` 只是快照）：

| 字段 | 含义 |
|---|---|
| `source_path` | 源 `.record` 绝对路径 |
| `source_mtime` | 源文件 mtime（epoch 秒） |
| `source_size` | 源文件字节数 |
| `source_sha256_16` | 源文件 sha256 前 16 位（与 ld14 现文件比对即可判断是否最新） |

`<stem>_preview.txt` 首行打印该来源行；GUI 选中 record 步骤时"出处"行显示同一信息。
旧段库（2026-09-13 之前导入）无这些字段 → GUI 显示"旧段库（无 source_path 记录）"。

- `segments[].gestures`：type ∈ tap/dbltap/swipe/long_press；t_ms=相对段首。
- `dropped_cards`：被剥离的选卡区点击数（>0 属预期；纯固定段=0 为理想态）。
- `tail`：**不含攻击的固定游程逐一列出**（疑似结算/场外流程点击），默认不进 segments；
  场外流程由 battle_loop 自身的结算点击负责，不在段库里重复。
- `suspicious`：规则无法归类的点击（y 480~500 之间、屏幕中部 x 1050..1300 边缘等），必须人工看一眼。

## 4. 手势角色表（顺序无关，按坐标判定；1600x900）

| 角色 | 规则 | 性质 |
|---|---|---|
| ATK | x >= 1300 且 y >= 650 | 固定 · 段尾判据 |
| BAR | y >= 650 且 x < 1300 | 固定（技能条） |
| ENEMY | 60 <= x <= 1400 且 y <= 235 | 固定（敌人标签/目标切换带，2026-09-09；点击=切换攻击目标） |
| TOPR | x >= 1050 且 y <= 330 | 固定（右上收拢——**发生在选卡界面内**，仍属固定） |
| MASTER | x >= 1050 且 340 <= y < 470 | 固定（御主技能面板顶排；实测 (1499,391)/(1235,393)） |
| DLG | x >= 1050 且 470 <= y < 560 | 固定（目标弹窗项 y≈498~519；用户确认 (1193,502)=C技能目标弹窗、(1156,519)=御主技目标弹窗） |
| CARD | 60 <= x <= 1560 且 500 <= y <= 690 | 随机（剥离） |
| AMBIG(→UNKNOWN) | 60..1560 且 690 <= y <= 720 | 可疑（skill c(313,716) 与卡面最下沿重叠；技能键经 match_skill_key 提升回段） |
| UNKNOWN | 其余 | 可疑 |

关键点：
- 判定顺序：ATK(先) → TOPR → DLG → **CARD → BAR** → UNKNOWN。CARD 必须先于 BAR（2026-09-13 第25轮：CARD 左界 280→60——卡1 中心 x=180/卡面 85..275 与
keymap 权威几何一致，旧左界把"点卡1"判成 BAR 并保留进段 → 回放期在选卡界面多点一次卡）——
  实测卡点击 y 543..622，而技能键 y 715..739；若 BAR 先判会把 y>=650 的卡点击误当技能。
- 攻击键与技能条同 y 带，用 x>=1300 分离（实测技能条 x<=1110、攻击键 x>=1398）。
- 目标弹窗(≈y498)与选卡带(y>=500)只差 2px，因此 DLG 刀口设在 y<500，**并保守只接受 x>=1050**
  （弹窗项 x=528/808/1088 中仅 1088 落在该列；左中项会被判 UNKNOWN，宁可让人看，不误剥）。
- TOPR 在选卡界面内点击（录到"右上收拢"）属于**固定**，必须保留；不能因"在攻击之后"就丢弃。
- 手势类型判定（沿用已验证规则）：同 id down→up 合成；dur>500 且 path<25 → long_press；
  path>=30 → swipe；否则 tap；相邻同点(<18px, <800ms)双 tap 合并为 dbltap。判定发生在角色分类**之前**。
- UNKNOWN 的加分提示：若 x∈[240,1480] 且 y∈[340,500)（宝具卡金色区/卡面上沿），`why` 附注
  `maybe_np_card`，GUI 预览支持一键转为 CARD（人确认后）；不自动转（防止吞掉左中目标弹窗项）。
- **已知语义边界**：宝具卡通常点击卡面下部（y≈600）→ 正常落 CARD 带；若录到点金色区(y≈350)，
  按上一条提示人工转 CARD 或直接忽略——绝不静默保留在固定段里。
- **御主技能弹窗（换人服等，2026-09-05 诺亚关）**：御主技能3（前后排换人）点击后弹出
  前后排选择框，两次选择点击实测落 (689,440)/(920,439)——y≈440 出"从者选择"弹窗区下缘
  450、x920 出右缘 900，且距技能点击 3.59s/5.54s 超 3.5s 窗口 → 旧判定两击全进 suspicious
  被吞 → 换人弹窗永不关闭 → 流程卡死。提升规则 **MASTER_SWAP_PICK**：落点 (280..1480,
  340..650) 且上一固定手势为 MASTER 且间隔 ≤6s → 提升为固定段手势（promo=swap_pick）；
  与"从者选择"popup_pick 判定并列、互不冲突（见 §6 判据表）。

- **敌人标签/目标切换带（ENEMY，2026-09-09 骑冠诺亚 merged 现场）**：点击敌人名牌
  切换攻击目标——(301,47)/(725,51) 均被旧 UNKNOWN 吞进 suspicious（段回放缺目标
  切换→打错目标）。规则：x 60..1400 且 y <= 235（刀口避开 np 卡 y238..252 与右侧
  战斗菜单/令咒 x>=1410）→ 固定保留进段（promo=enemy_target）；**选卡窗口内**
  （攻击后 ≤8s）与 TOPR np 卡同规则删除——目标切换只在 command 阶段有意义
  （出卡后攻击目标已锁定）。判定须先于 TOPR：敌 3 名牌 x1027..1335 原落 TOPR
  域（行为同样保留，仅标注从 generic 变为 [切换目标]）。

## 5. 切段/剥离算法：角色游程切分（run-based splitting）

```
0. 前置：按 §4 类型判定合成手势并合并 dblclick（合并后再做角色分类，否则双连点会破坏游程）。
1. 把手势流按"角色类"切分（相邻同类合并，忽略 points=[] 与 ImeClipboard）：
   - FIX 运行 = 连续 ATK/BAR/TOPR/ENEMY/DLG 的任意组合；
   - CARD 运行 = 连续 CARD；
   - UNK 运行 = 连续 UNKNOWN。
2. FIX 运行 → 候选段：
   - 含 ATK  → battle segment：name=S{n}，exit_hint="card_select"，has_attack=true；
   - 不含 ATK → 移入 tail（why="fixed_run_without_attack"，疑似场外/结算流程）。
3. CARD 运行 → dropped_cards += 长度；card_windows_ms 记录其时间区间。
4. UNKNOWN 手势（含歧义带、窗口外卡区点击）→ **不打断游程**，只进 suspicious 供人工核对；
   例外：若落在 keymap 技能九键 ±28px 内且 y>=560（技能条/歧义带），**提升为 BAR**（promo=skill_key）
   入当前段——实测 (880,720)≈g、(325,712)≈c、(893,713)≈g 均为技能键，留在 suspicious 会导致技能漏放。
5. 段名恢复：导入同源文件第二次时，如段数/gesture 数一致，可带 --rename S1 T1_技能_攻击 持久化命名。
```

为什么不用"攻击后 8 秒"窗口：8s 规则把选卡界面内的 TOPR 一并吞掉（例：5宝记录 t=27619 右上点击在
攻击后 2.2s，属固定动作）；游程切分天然把 TOPR 留在 FIX 运行里。混序边界情形（CARD 夹在 FIX 中间）
会把孤立的 TOPR 单独成"无攻击固定游程"进 tail——GUI 预览（P5）支持把它拖回相邻段，CLI 只负责给
准确清单。

两个补充规则（2026-09-01 实现时实测录入）：
1. **可剥离选卡点击必须落在"窗口"内**：上一固定游程含 ATK 且点击距该 ATK <= 8s；否则进 suspicious
   （why=card_outside_window）——防"技能之间误点到卡区"被静默剥离（5宝记录 t=21193 即此类）。
2. **结束仍无 ATK 的游程 → tail**（首段 why=pre_first_attack_fixed_run，后续
   why=fixed_run_without_attack）。注意 UNKNOWN/窗口外卡点击已不打断游程，因此
   完整录制（含地图/助战点击）的开头会并入首个段（段内含 ATK 即成段）；建议正式使用
   仍按"每回合 [技能..攻击]"剪切录制，完整体验以段首 command 阶段校验兜底。
3. **无 ATK 的 record 完全合法**（用户只录技能、等待出卡交给工具）：此时 segments 为空、全部技能在
   tail；编排层对这类 record 配 **cards 步骤带 needs_attack=true**（进 command 后由工具点攻击键进入
   选卡，随后出卡）——与 P3 计划 schema 的契约。

## 6. 时间语义

- 展平 mergedRecords 时给子记录 base_ms 偏移（前部累计）；手势 timing = 子记录 timing + base_ms。
- 输出 t_ms = 手势绝对 timing - 段首 timing（段内相对）。
- 段内保留原始 gap（可推导：t_ms 差），P4 段玩家选择"按录制节奏"或"最小间隙钳制"回放。

## 7. 人工确认（本设计唯一的人工环节）

- `--preview` 输出控制台预览：每段手势表 + dropped/tail/suspicious 统计。
- GUI（P5 计划编辑器）导入后展示：段列表（可改名/合并/拆分/拖动）、suspicious 高亮、裁剪图预览；
  确认后才写入 plan.sequence。
- 策略：suspicious 未处理时，运行前 GUI 必须显式确认"仍继续"（CLI 模式提供 --force 才能跳过）。

## 8. CLI / API

```
py -3.10 -X utf8 runner\import_record.py "a.record" "b.record" -o quests/月光学姐杀狐/record_store --preview
py -3.10 -X utf8 runner\import_record.py --help
```
- 输出：`<quests>/record_store/<stem>.json`（每源文件一个）+ `<stem>_preview.txt`。
- API：`import_record_file(path) -> dict`；`import_many(paths) -> {"sources":[...]}`；纯函数可测。

## 9. 测试计划（tests/test_import_record.py）

1. 合成单文件：技能×4 → 攻击 → 卡×3 → 技能 → 攻击 → 卡×3 → 结算点击×2：
   断言 2 段、dropped=6、tail 含 2 个无攻击游程、段内手势与坐标正确。
2. 合成 mergedRecords（2 子记录）：断言偏移正确、段合并正确。
3. dblclick 合并（<18px 且 <800ms 两次 tap → 1 个 dbltap）。
4. 分辨率缺失 → 回退 1600x900；scale=12。
5. 真文件 example/5宝水摩根杀狐不换人.record：断言不崩溃、dropped>0、存在 ≥2 段且均有 has_attack、
   tail 含 1 个"fixed_run_without_attack"游程（该记录末尾有结算段）、preview 可生成。
6. 真文件 example/学姐杀狐2T月光.record（把 <LDPlayer-root> 原文件复制进 example/ 作为固定 fixture）：
   断言不崩溃、suspicious 非空（该记录存在 y 480~500 区间点击，属预期）、segments 结构完整。
7. 规则示例：明确断言 (1130,499)=DLG（固定）、(325,712)=CARD（剥离）、(1464,742)=ATK、(1007,731)=BAR、
   (180,660)=CARD（2026-09-13 起）、(180,700)=UNKNOWN/ambig_card_bar、攻击后窗口外卡点击关闭游程（不跨回合并段）。

## 10. 验收标准

- 上述 7 条测试全绿（纯离线，无模拟器）。
- 任意 .record 输入不抛异常；输出 JSON 可 json.load 二次读取。
- preview 文本 80 列内可读；每段手势数、dropped、tail、suspicious 一目了然。
- 设计约束检查：输出中无 when/expect/语义 name 字段（段名仅 S1/S2 或人工改名）。