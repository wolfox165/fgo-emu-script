# 交接：2026-11-14 从这里开始（11-15 17:00 更新，v2.0.0）

> **一句话**：11-15 把「所有可释放动作 UI 可编辑」做完了，**从这一版起改技能/
> 选敌/换人/取消/等待/重读不用再手写 JSON**（§4.10）；同一天还按用户现场指出的
> 问题把**助战列表下拉改成按行距校准**（330px/300ms 每步重叠 0 行 → 500px/3000ms
> 每步重叠 1 行），顺带修掉两个真 bug（§4.11）。11-16 又补上**墓碑与 NAS 快照**
> （§11-16 小节）。**测试 1180 全绿**，
> 分支 `refactor/v2`，HEAD 见 `git log -1`。
>
> **接下来**：其余 6 关的 DSL 真机首跑（§5 入口 C），先跑最便宜的
> `月光学姐杀狐2T`（无 `waves.json`、回合少、`loop.count=9`）。

> ⚠ **2026-12-29 更新（v2.1.13）**：**助战参照判定统一为唯一流程（schema v3）**。
> 用户要求「把整个助战参照判定流程全部统一更新到只有一个最新的」。
> 去掉 name/servant 双轨与 require_ce 开关：名字横幅 + 头像 + 从者名条 + 礼装
> 全部 AND；`save_support_ref` 无 mode/require_ce 参数、缺模板拒绝保存；
> 落盘 `version=3`；`load_support_ref` 只认 v3，失败原因写入
> `support_ref_error()`，选助战与开始前检查中止并报原因。GUI 去掉礼装开关、
> 日志统一打分；CLI 去掉 `--by/--require-ce`。`月光学姐杀狐2T` 参照升 v3；
> 其余关卡旧参照缺从者名条，运行时中止并提示重存（旧参照不回填）。
> 离线测试通过；⚠ 真机未验（E）。
>
> ⚠ **2026-12-29 更新（v2.1.12）**：**修助战错选（杀狐→烟雾镜）**。
> 现场 `gui_log_20261229_092530.txt`：好友名「饿时知道吃饭」同名挂杀狐/烟雾镜两行，
> name 模式名对（IoU/CC 0.967/0.930）但头像 0.325 擦过 0.30 门 → 误点烟雾镜。
> 头像门标定不能抬高（硬负 0.648 > 硬正 0.610）。改法：
> ① `save_support_ref` 任何 mode 都存「从者名条」；
> ② name 模式扫描时若有该模板就做 AND 门（`_servant_score` + `SUP_SERVANT_TH=0.70`，
>    同从者 0.862~0.954 / 异从者 ≤0.484），旧参照无模板跳过（零回归）；
> ③ `月光学姐杀狐2T` 运行目录与仓库 seed 的 `support_ref.json` 改 `mode="servant"`。
> 离线测试通过；⚠ 真机未验（E）。

> ⚠ **2026-12-29 更新（v2.1.11）**：**助战选择滑动由「一次两栏」改为「一次一栏」**。
> 用户反馈一次滑两栏时窗口不是正好三栏会错过正确助战（相邻两帧无整行重叠 →
> 中间行被跳过）。`battle_loop.SUP_SCROLL_LEAD_PX` 495→247（≈1×ROW_GAP，按 v6
> 实测曲线外推的 **D 级**值，本次无真机连接未实测），`support_scroll_down/up` →
> `[1100,780,1100,533]` / `[1100,533,1100,780]`，`support_scroll_schema` 6→7；
> `support_max_scrolls` 40→80（旧默认由迁移自动升，自定义值保留）。
> 离线全量 **1291 绿（skip=2）**，冒烟 PASS（cold_start≈5.0s）/ 验收 6/6 PASS；
> 打包态启动日志已见 `滚动标定迁移（v7）：… → 533` + 备份（B）。
> ⚠ 真机单行位移未实测（E）——若偏差大只改 keymap 两坐标（保持互逆）即可，不必改代码。

> ⚠ **2026-12-04 更新（v2.1.1）**：**动作编辑器改参数时「说明」列即时刷新**。
> 用户报「修改右边的键参数值，左边的说明不会即时更新，就导致如果一次新增若干
> 技能动作，在保存之前，它显示都是从者1动作1」（截图里 `cast_skill2` 七条动作
> 六条写着「从者 1 技 1」）。根因不是渲染：`ActionDialog._commit()` 只在选行、
> 插入、删除、移动、点 OK 时跑，右侧控件**没接任何信号**，改的值停在控件里
> 没写回 `self._atoms`。现在每个控件按类型接 `valueChanged` /
> `currentTextChanged` / `itemChanged` / `textChanged` 到 `_on_value_changed()`，
> 它 `_commit()` 后只重写那一行的第 1、2 两格（**不重建表格**——会挪走选中行
> 和输入焦点）。全量 **1207 全绿（skip=1）**。
> ⚠ 未验证：只在离屏 Qt 单测里验过，没在真窗口用鼠标点过。

> ⚠ **2026-12-04 更新（v2.1.0）**：**两个对话框补齐**。
> ① 「模板…→新建」此前把 `scope="global"` 写死、只弹一个输入框，GUI 里没有建
>    **关卡级模板**的入口（底层 `dsl_templates.create(scope="quest")` 一直支持，
>    已有 7 个关卡带自己的 `skills/`）。现在先问「存到哪一层」（全局 / 本关，带
>    关卡名）再问名字；没选中关卡时退化为只能建全局。
> ② DSL 版出卡槽对话框 `DslCardsDialog` 此前只有 4 列，源码里明写「本对话框没有
>    『宝具位』列」，role=np 只是原样保留旧值 —— 用户想让三位满 NP 的从者按
>    3-2-1 顺序放宝具时无路可走。现在加第 5 列「自动/np1/np2/np3」，跟
>    `role_columns` 矩阵灰锁；「自动」= 不写 `np` 键（防假 diff）。
>    执行器 `strategy.resolve` 早就读 `pick["np"]`，无需改动。
> 离线全量 **1201 全绿（skip=2）**。
> ⚠ 未验证：两处只在离屏 Qt 单测里验过，**没在真窗口点过**；指定位依赖
> `keymap.np_slots.slots`（np1=0.32 / np2=0.50 / np3=0.69 屏宽）与游戏内实际位置一致。

> ⚠ **2026-12-04 更新（v2.0.9）**：**新建关卡现在直接是 DSL 关**。
> 用户报「新建关卡依然无法新建和编辑技能及御主技能释放环节？似乎还是只能靠导入
> record 文件来实现」。根因：`gui/quest_config.py::create_quest()` 只写 legacy
> `plan.json`，而 `gui/app2.py` 用 `DM.has_dsl()` 决定按钮组 ⇒ 新关 `dsl_mode=False`
> ⇒「技能…/出卡槽…/回合动作…/模板…/动作编辑…」全灰；legacy 的 `sequence` 只有
> `record` 与 `cards` 两步，从者技能/御主技能没有落笔之处。
> 现在 `create_quest(..., with_dsl=True)`（默认）写 `battle.dsl.json`（1 回合 / 3 槽
> 兜底）+ `plan.ir.json`，不写 `plan.json`；`duplicate_quest` / `rename_quest` 也
> 会同步 DSL 里的 `quest` 名并重编译 IR。技能入口是「模板…」+ 回合的「技能…」，
> **御主技能是模板里的 `use_master_skill` 原子，没有独立的回合级按钮**。
> 离线全量 **1193 全绿（skip=1）**。

> ⚠ **2026-12-03 更新（v2.0.8，本文以下内容按当时事实保留）**：
> ① **`quests/大空洞` 与 `quests/娄希三宝具` 已删除**（走 `delete_quest` 归档 +
>    墓碑 `data/deleted_quests.json`，归档在 `archive/quest-deleted/…-20261203_225644`）。
>    两关的原样数据搬到了 `tests/fixtures/quests/<关名>/` 当测试夹具，所以下文所有
>    `quests/大空洞/...`、`quests/娄希三宝具/...` 路径现在指夹具目录。
> ② 现在的主力关是 **`quests/通用三面`**：就是下文说的"333 常规开局"那套配置的
>    新落盘位置，3 回合 / 3 面、np 槽锁 `np3`+`skip`、`loop.count=3`/`apple:gold`。
>    **不再带 `support_profile.json` / `team_profile.json`** —— 助战切职阶那套是不可见
>    不可编辑的固定操作，换卡池就不通用；缺文件时自动跳过页签切换与队伍指纹。
> ③ **面边界判据放宽到「上两步之内出现过 `pick`」**：真机上换面读数会晚到一拍，
>    原来只看紧邻上一步的写法会把正常的过面判成分歧、`rc=2` 停下（就是"到第二面
>    就不动了"）。证据是 `runner/out/gui_log_20261124_073459.txt` 第 438-440 行。
> ④ 离线全量 **1186 全绿（skip=1）**；`通用三面` **还没真机跑过**，下次开工第一件事
>    就是拿它真机跑一轮。
>
> 11-14 的三件大事仍然有效：**GUI 支持 DSL**、**GUI「播放(实跑)」链路真机跑通**
> （含连打、从地图一键开跑、按从者选助战）、**打包态 exe 真机跑通**；
> 11-15 凌晨修掉「出卡后单帧判 result 当战斗结束」（§4.8）并把 `弓冠借提妈`
> 折成 DSL（§4.9），当天下午的 DSL 通道真机 2 轮 rc=0 也一并验了。
>
> ⚠ **2026-12-13 更新（v2.1.5）**：**`order_change` 职责收窄——只管换人面板里的点击，不管开面板**。
> 用户报「先点御主技能3、再接换人3-4，流程跑不通会中断」（`quests/剑冠武藏/skills/wz_jg_s1.json`）。
>
> 根因（B 级，真机 trace + 真帧复现）：模板第 4 原子 `use_master_skill{skill:3}` 点完，
> **换人面板已经开着**；第 5 原子 `play_order_change` 却**无条件**再调 `play_master_skill`，
> 后者第一件事就是 `_tap(master_skills.open)`。御主技能展开按钮是 **toggle**，面板开着
> 再点 = **把面板点关**；随后它要等 `("command",)` 相位，而换人面板在 `classify()` 里落
> **other**（`gui/keymap.json` 的 `_note` 早就写了这句）⇒ 30s 超时 → `master_panel_not_open`
> → 中断。`quests/枪冠借两宝红宝具/skills/qg_s1.json` 第 3/4 原子同病。
>
> 修法（用户拍板"只做执行器层，不改感知层、不改 DSL"）：
> ① 开面板前先用新增的 `phase_detect.order_change_score()` 判面板在不在屏，**已在就跳过**
>    `play_master_skill`；② 点完 master skill 后把裸 `sleep(1.0)` 换成**有界等待**面板出现，
>    超时给新失败码 `order_change_panel_not_open`（已登记 `reasons.py` + `plan_runner.run`
>    分发白名单，否则会塌成 `tap_not_effective`）；③ `order_change` **不再要求** keymap 里有
>    `master_skill`，老 keymap 的残留字段被忽略；④ 确认后的收尾复检**只记证据、不判失败**
>    ——换人动画/网络抖动都可能让面板多留一会儿，为它加中断路径等于把刚修掉的「误中断」
>    换个位置再犯一次。
>
> 新判据（B 级）：从真机帧裁的 `anchors/order_change_title.png`（34×686，只含标题文字带），
> 区域 R=(430,175,1180,240) 打分——62 张正样本**全 ≥0.939**，682 张真负样本**最高 0.452**
> （`tests/fixtures/support_frame_0908_ref.png`），阈值 `order_change_tpl_score=0.70`。
>
> **顺带修掉提取器同链路缺陷**（`runner/record_to_atoms.py`）：`master_skills.open`=(1508,372)
> 与 `master_skills["3"]`=(1370,382) 只差 **138.4px**，而 `skill_key_tol` 默认 **140** ⇒ 两个
> 容差圈**互相重叠**。旧实现"先判 open 再判技能"，于是面板已开时**点准**技能 3 会被判成
> "又点了一次展开按钮"，整段提取失败（`atoms=[]` + 两条 unmapped）。真机录像 S2 之所以没
> 暴露，只因那次点偏了 26px（(1352,397)，离 open 158.9 > 140）——**不是判据对，是运气好**。
> 改成"**最近的那个说了算**"（`_nearest` 一次取全部候选，含 open）。
> ★ **不要**图省事让"技能键优先"：那样在 open 上连点两下会被翻成 `use_master_skill{skill:3}`
> ——凭空造一个没录进去的原子，比拒提更糟。面板已开时命中 open = 把面板点关，录制里没有
> 对应原子 ⇒ 仍然**拒提**。
>
> 测试：新增 `tests/test_order_change.py`（20 条），含
> `test_full_chain_taps_match_real_trace`——用御主技能面板帧 + 换人面板帧把原子 4/5 **整条链**
> 跑一遍，断言点击序列与真机标定 trace **逐点相同**：
> `(1508,372) master:open → (1370,382) master:3 → (671,433) swap:3 → (921,433) swap:4 → (795,785) swap:confirm`。
> `tests/test_record_to_atoms.py` 加 `TestMasterOpenVsSkill3Ambiguity`（6 条），含"几何重叠这个
> 前提还在不在"的自检与"连点展开不许造原子"的反向守护。全量 **1266 全绿（skip=1）**。
> ⚠ **未验证边界**：改完**没有真机复跑** `wz_jg_s1`（跑一次耗一管 AP，待用户决定何时跑）；
> 「从者技能开面板」这条路径**没有样本**——本次只是解除了对御主技能的绑定，理论上现在能走，
> 但没实测过；换人后的阵容变化对后续原子的影响（技能 CD / 目标是否还成立）属于关卡数据层面，
> 不在本次执行器改动的覆盖范围内。

> ⚠ **2026-12-10 更新（v2.1.4）**：**选中标记改两级门限，修 card_select 相位选敌恒失败**。
> 真机暴露：在**选卡界面**里 `play_select_enemy` 点完读不到选中框，三次重试后报
> `select_enemy_not_selected` —— 用户在选卡界面根本切不了目标。此前 327 帧语料全是
> command 相位，所以这个盲区一直没暴露。
>
> 根因（B 级，同一枚「目标」标记两相位对比）：
> `command` 相位 V 峰值 **254** / S≈213 / area 1891；`card_select` 相位 V 峰值 **179** /
> S≈213（**不变**）/ area 596。选卡界面整屏压暗约 0.68 倍，标记在 `marker_blue_v=130`
> 下被切成碎片（h66..76 / area 516..599），被 `marker_min_h=78` 挡掉 ⇒ `selected_slots()` 恒读空。
>
> 修法：`selected_slots()` 先按严格门限读，**读不到才**退到第二级 `marker_*_v_loose=80`
> 再读一次（`info["selected_level"]` 记 `strict`/`loose` 便于排障）。
> ★ **不要**直接把 `marker_blue_v` 本身调低：738 帧全库扫描下，单套放宽 V 会让 7 张
> 非战斗帧（结算水晶、弹窗红框）冒出来。★ **不要**同时降 S：S 两相位都是 213，
> 降 S 会让背景连成大片、**10 张原本读对的帧反而读空**。串联后实测：8 张误报帧全空、
> 7 张真值帧全对。全量 **1240 全绿（skip=1）**；真机 card_select 下 index 1/2/3/1
> 逐个选，**四个目标全部第 1 次成功**。
>
> ✅ **2026-12-10 21:42 真机终验（B 级，用户实跑）**：用户原话「测试成功了，在术冠关卡中
> 切换敌人正确。脚本完成了关卡。」证据目录 `runner/out/loop_20261210_213842/battle_01/trace.jsonl`
> （53 条）：`select_enemy_bars` → `alive=2`（槽 2 已死，全 0）；`select_enemy` →
> `index=1 slot=1 x=194 y=52 where="bar" attempt=1 tap_ok=true`；
> `select_enemy_verify` → `selected=[1] popup=false`（自检读到了）；
> 第二次进 `select_enemy` 记 `already: true`（判「已选中」跳过重复点击，行为正确）；
> `end` → `code="card_terminal_result" rc=0 waves_seen=[1]`。
> **关键**：这次走的是 `level=strict`（command 相位，没触发宽松档）⇒ 两级门限
> **没有引入回退**，严格档在真机正常战斗里照样工作。
> ⚠ 仍未验证：1 敌 / 2 敌 / Boss 遮标记的真机场面；`card_select` 下的宽松档只有
> 探针样本（真机正式战斗尚未在该相位触发过 loose）。

> ⚠ **2026-12-10 更新（v2.1.3）**：**选中标记判据加尺寸上界**。v2.1.2 的形状过滤只有
> 下限（`area>=700 & h>=70 & w<=90`），非战斗帧上的红块（立绘 `w67 h131`、砖墙
> `w73 h116`、剧情脸侧 `w47 h104`）也被读成「有敌人被选中」—— 全帧 327 张里 **11 张误报**。
> 假阳性有实际危害：`play_select_enemy` 点前判「已选中」会**静默跳过点击**、点后会**假成功**。
> 现加两条：① 尺寸**双侧有界** `marker_min_w=44 / marker_max_w=64 / marker_min_h=78 /
> marker_max_h=118`（真标记实测 w51..55 / h82..100）；② 底端填充率 `marker_bot_frac=0.30`
> （菱形下端收尖 0.077..0.208，立绘红块齐边 0.664）。**不能收紧 `marker_dx_max`** ——
> 标记随立绘漂移，真帧 `now3.png` 在 cx=459（dx=87），收紧会把真帧砍掉。
> 效果：报出 83 → 31，11 个已知误报全清、9 张真值帧 0 错；新增
> `test_false_positive_frames_stay_empty`。全量 **1225 全绿（skip=1）**。
> ⚠ 仍未验证：1 敌 / 2 敌 / Boss 遮标记的真机场面。

> ⚠ **2026-12-10 更新（v2.1.2）**：**选敌自检换判据：读「目标」标记，不再读职阶徽章描边**。
> 用户最初报的是「选敌到第二面就不动了」，v2.0.8 把「血条槽位 ≠ 敌人序号」拆开
> （`runner/enemy_bars.py::detect`），但**选中自检**那一半还是错的：用职阶徽章的
> 亮蓝描边判「这个敌人选中了没有」，两处硬伤 —— Saber/Caster 徽章本身就是蓝青色
> 星芒（未选中也满蓝 ⇒ 读成选中），且窗口按血条中心开（`badge_dx=-129`）而标记
> 画在立绘胸口（cy≈237）。现改为在 `marker_roi=(95,150,700,400)` 里取**红∪蓝**
> 掩码（标记有红/蓝两种配色，只认一色漏一半帧）→ 闭运算 → 连通域形状过滤
> （`area>=700 & h>=70 & w<=90`）→ 簇心 x 就近归槽（锚点 **151/359/546**，
> **不是**血条中心 193/505/818）。21 张现场帧全对；真机 3 敌场按 index 2→2→3→1
> 逐个选，读回全中；「点已选中 → 弹窗」也在真机复现过，所以 `plan_runner.py:2125`
> 那个「已选中就不点」的挡板是必需的。离线全量 **1225 全绿（skip=1）**；
> 出包 `Emu-Script-v2.1.2-portable.exe`（121.8 MB，冒烟 PASS）。
> ⚠ 未验证：**没在 1 敌 / 2 敌（槽 1+3）/ Boss 造型遮住标记**的场面跑过端到端。

> 本文取代 `HANDOFF_20261113_next_session.md` 作为"明天先读这个"。

---

## 1. 三句话现状

1. **九个动作原子全部可执行**，DSL 已收口（11-12 的结论，未变）。
2. **S3-4b 全部完成**：面边界判据（纯 CV 读「战斗场次 N/M」，不引入 OCR）接进执行器，
   策略 = 「只在分歧时 fail-closed 停下」；**9 关 legacy `plan.json` 全部迁到
   `battle.dsl.json`**，尺子跑出 9 关 0 关不一致、0 段 unverified。
   真机跑通一场 3 面全过的战斗（`rc=0`）。
3. **GUI 支持 DSL 已全部做完，并且真机跑通了**（11-14 19:13 那次）：用户在 GUI 里
   点「播放(实跑)」→ 自动选助战 → 队伍闸门通过 → 开战 → 12 个原子跑完 → `rc=0`。
   这一跑同时把**多档兜底链**（`badge ZZZ` 必掉第 1 档）在真机上验掉了，
   trace 事后用 `runner/shortfall_audit.py` 反算：回合 1 命中 `fallback_any_red`，
   没有多点第 2 档。
4. **连打（循环 2 次）也真机跑通了**（11-14 20:30）：`循环完成：2 次战斗`，两场
   都 `rc=0`。这条路走过 3 次失败才通（run5/run6/run8），失败原因都是**只在真机
   上才现形**的结构性 bug，已修（见 §4.3 与 §6 坑 25/26）。
5. **打包态（exe）也真机跑通了**（11-14 21:05）：`Emu-Script-v1.28.2-portable.exe
   --run 大空洞 --loops 2` → `循环完成：2 次战斗`、`run_cli.json {"loops":2,
   "live":true,"rc":0}`。这条路同样走过一次真机失败（`dsl_unknown_skill`），
   根因是**打包清单漏了模板目录**、**清单有两份手工重复的**、**keymap 被当用户
   数据永久冻结**三个独立问题，全在 §4.6。
6. **「从地图一键开跑」+「按从者选助战」都真机跑通了**（11-14 22:05）：游戏停在
   地图（关卡面板展开）时在 GUI 点「播放(实跑)」→ 程序自己认出「自由关卡」徽章
   → 代点面板进助战页 → **按从者**（不认好友名）选中奥伯龙 → 队伍闸门 →
   开战 → 连打 2 场 → `循环完成：2 次战斗`。这一跑同时把「好友掉出列表就挂」
   这个老毛病验证修好了（见 §4.7、§5 入口 F）。

7. **执行器修掉一个"静悄悄提前结束"的 bug**（11-15 00:56，§4.8）：`play_cards`
   的"确认离开选卡界面"循环里，单帧判 `result` 就直接 `return True`，
   **没过结构复核**。冠位戴冠战的宝具演出/亮金背景让 `classify` 落 `result`
   （实测 `bright_frac=0.608`、`victory=0.140`、`banner=0.112`，阈值 0.75/0.6）
   ⇒ 第 2 回合出卡后 2 秒就 `rc=0 战斗提前结束`，而 boss 还剩 164 万血。
   修完同一关同一计划两个回合都走完、最后是真结算。回归守卫 5 项。
8. **`弓冠借提妈` 折成 DSL**（11-15 01:03，§4.9）：这关原来只存在于 exe 侧、
   走 legacy `plan.json`（两段 `macro` 回放）。折成 2 个模板（9 原子 / 1 原子）+
   2 个出卡回合，fold 复核逐原子相等（9/9、1/1），并补了 `waves.json`（1 面）。
   它是**最后一个还靠录像回放的计划**，现在仓库内外的关卡走同一条通道了。
9. **v2.0.0（11-15）：改技能/选敌/换人/取消/等待/重读不再需要手写 JSON**（§5 入口 0
   已完成，§4.10）。新增 `gui/dsl_templates.py` + 三个对话框
   （`ActionDialog` / `TemplateDialog` / `TurnActionsDialog`）与三个按钮；
   模板 CRUD 会显示"被哪些关卡引用"，改名/删除遇引用一律拒绝。
10. **助战列表滚动按行距校准**（11-15，§4.11）：keymap 的 330px/300ms 改
    **500px/3000ms**（= 2×`ROW_GAP`），并新增 `_grid_top_y0()` 补回被
   `SUP_SCAN_TOP=220` 截断的顶行。**这是"助战明明在列表里却扫不到"的真正原因**：
   旧值每步重叠 0 行（一次跨 2 行以上，中间行被整段跳过），且落点不对齐行距时
   顶行会被裁成"行中段"去比名字（实测同一行分数 0.431→0.967）。
   同轮还修了"底行礼装槽被屏幕边缘截断 → 存底行参照后永远命中不了"这个真 bug。
   真机验收：`弓冠借提妈` 连打 **2 轮 rc=0**，第 2 轮的助战在第 4 页第 2 行，
   全靠新滚动参数才翻出来。
---

## 2. 最近的 commit（11-13 夜 ~ 11-14 凌晨）

| commit | 内容 |
|---|---|
| `0d7b45c` | 文档收尾：S3-4b 全部完成（面边界 + 9 关迁移） |
| `02e0b15` | 面边界分歧判据的**真机旁证**：那一场的 `trace.jsonl` 入库并重放 |
| `dd47fe2` | 兜底链的**执行器级**离线替身：命中第 1 档后必须只点 3 张 |
| `f0d903b` | 清掉三处已过期的「`on_shortfall` 只支持单档」说明 |
| `ec46a1a` | 把尺子的**「弱证明」边界**写进代码与交接文档 |
| `7fda252` | 入口 C 的探针计划备好（`temp/_probe_chain/`，不入库） |
| `44e7788` | v1.28.0：GUI 支持 DSL + 修 spec 的空 DEST_DIR（`cv.json` 导致构建必失败）+ README 改指本文档 |
| `992f742` | 修 rc=99 真因：`_prune_runs` 删掉了 `Adb` 工作目录 → `open()` 抛无文件名的 FNF（打栈 + 补建 + 放宽 rc=143 判据） |
| `be91bd5` | 兜底链事后复核工具 `runner/shortfall_audit.py` + 16 项测试 |
| `fe38469` | `runner/save_support_ref.py`：存/验助战参照一行命令 + 5 项测试 |
| `a349eba` | 连打链路真机跑通（连续出击无队伍确认页 / adb 工作目录被清）v1.28.1 |
| `9735f2a` | v1.28.2：打包态跑不起来的三个根因（`skills` 没进包 / 清单手工重复 / keymap 被冻结）+ 发行版 `--run` 无界面实跑 |
| `75a23d9` | **GUI 的 DSL 数据层**（`gui/dsl_model.py` + `tests/test_dsl_model.py`，43 项） |
| `33f967f` | 坑表 #10：`LoopThread` 的判据放宽到 `atoms`（IR）+ 4 项形状测试 |
| `0e99d17` | **GUI 接 DSL 控件**（`gui/dsl_edit.py` + `app2.py` 接线 + 21 项接线测试） |
| `396b30e` | **fold 的独立复核**（`runner/fold_audit.py` + 10 项测试，17/17 复现） |
| `219b23c` | **C15**：出卡后单帧判 `result` 不再当战斗结束（过 `_terminal_confirmed`，soft 终态留到循环后再双静止复核）+ 5 项回归（fixture = 那张真机帧） |
| `73f5ee3` | v1.28.4 发版（同上修复进包）+ 文档 §4.8/坑 37 |
| `a4f82a0` | 文档 §4.9：`弓冠借提妈` 折成 DSL（fold 9/9 + 1/1、补 `waves.json`） |
| `42a869c` | **真点按钮冒烟**（`tests/test_gui_dsl_buttons.py` 17 项：信号连接 + 对话框两条分支） |
| `7c31602` | 修 `on_run` 的顺序 bug：先存再编译内存里的 DSL，不要回头读磁盘 |
| `1a2320a` | 坑表补 16/17/18（on_run 顺序 / Qt 基类初始化 / 测试不许指向真关卡） |
| `be91bd5` | **兜底链的事后复核工具** `runner/shortfall_audit.py`（16 项测试） |
| `598613d` | **真机跑通 GUI 播放链路**，并修掉它暴露的三个问题（见下） |
| `509c011` | 大空洞的助战/队伍参照按 11-14 真机现状重存 |

`598613d` 里那三个问题（真机才暴露的）：

1. `_preflight_battle_start` 只认内存态助战参照 ⇒ GUI 重启后磁盘有 `support_ref.json`
   也被拦（"需重新保存"），9-21 那条「存过就不用再存」被整段抵消；
2. 队伍指纹把**助战位（槽位 2）**钉死了 ⇒ 换助战必然判不一致 ⇒ 逼用户无脑重存，
   守卫白设。现在 `team_guard.py --ignore 2` 能排除；
3. GUI 写盘用 `indent=2`、仓库里全是 `indent=1` ⇒ 点一次保存/播放，整份文件因缩进
   重写，`git diff` 变几百行格式噪声。现在共用 `INDENT = 1`，并有字节级回归。

更早的十二个（11-13 白天）见 `HANDOFF_20261113_next_session.md` §2。

---

## 3. GUI 支持 DSL（**已做完**，保留下来当设计说明）

### 3.1 为什么做

`gui/app2.py`（1310 行，PySide6）**只认 `plan.json` 旧格式**：
`grep -n "dsl\|on_shortfall" gui/app2.py` → **0 命中**。而 DSL 重构之后
`battle.dsl.json` 是**唯一入口**（`plan.ir.json` 是生成物，`plan.json` 是旧格式原件）。
现在用 GUI 打开一个已迁移的关，它读的是 `plan.json`，看到的是旧计划；
改完保存会写 `plan.json`，**与 DSL 完全脱节**——这就是必须补的窟窿。

### 3.2 已经做完的第一步（`gui/dsl_model.py`，约 430 行）

不依赖 Qt，可无头单测。API 一览：

| 类别 | 函数 |
|---|---|
| 读写 | `load` / `save`（原子写、`_` 开头的运行时键不落盘）/ `has_dsl` / `has_legacy` / `legacy_plan` |
| 新建 | `skeleton(quest, record_store, turns)` / `new_turn(turn)` / `new_slot(role, missing)` |
| 校验编译 | `validate`（**不抛**，返回消息列表）/ `compile_ir` / `write_ir`（先校验，失败**不写**）/ `load_for_run`（DSL 优先、回落 legacy，返回 `(plan, source)`） |
| 模板 | `template_names(quest_dir)`（全局 `skills/` + 本关 `skills/`）/ `template_atoms(name, quest_dir)` |
| 兜底链 | `slot_chain` / `set_slot_chain` / `parse_chain`（容错中英文逗号顿号空格）/ `chain_text` |
| 展示 | `describe_slot` / `describe_turn` / `stats` / `summary_line` |

常量：`DSL_NAME="battle.dsl.json"`、`IR_NAME="plan.ir.json"`、`LEGACY_NAME="plan.json"`、
`DEFAULT_SLOT`、`DEFAULT_LOOP`、`DEFAULT_CARDS`、`ACTION_KEYS`、`SEMANTIC_KEYS`。

### 3.3 写测试时发现并修掉的一个真问题

`set_slot_chain` 原先一律把单档归成 `missing: "any"`，但已入库的 9 关里
`missing:"any"` 与 `on_shortfall:["any"]` **两种写法都有**（编译结果相同）。
若一律归一，用户"打开关卡 → 什么都不改 → 保存"就会看到莫名其妙的 diff。
现在**记住槽位原来的写法**，单档时照写回去（`prefer_array = "on_shortfall" in slot`）。
测试 `test_save_without_edits_is_a_noop` 对 9 关逐关钉死这一点。

### 3.4 控件接线（**已完成**，`0e99d17`）

下面是最初定的六步，实际就按这个顺序做的，每步一个可单独验的改动：

1. **只读预览**：选中关卡时，若 `dsl_model.has_dsl(quest_dir)`，左侧树改成渲染
   DSL 的回合（`describe_turn` / `describe_slot` 已有现成文案），日志打
   `summary_line`。此步**不改任何写盘行为**，风险最低。
2. **校验 / 编译按钮**：加「校验 DSL」「编译 IR」两个按钮，分别调
   `validate`（把消息逐条打日志）与 `write_ir`（失败不写，打印 `e.code`）。
3. **出卡槽编辑器**：现有 `PicksDialog`（3 行 × 5 列）改造或新增一个 DSL 版，
   `缺失时` 那列从单值下拉改成**链输入框**（`chain_text` 预填、`parse_chain` 解析、
   `set_slot_chain` 写回），并实时显示「第 1 档 → 第 2 档 → …」。
4. **技能编辑**：回合的 `skills` 是**模板名数组**（下拉用 `template_names`），
   顺序即执行顺序；旁边显示模板原子数（`template_atoms`）帮用户确认选对了。
5. **保存**：`dsl_model.save`（原子写）；保存前先 `validate`，非法就弹确认框
   "这份 DSL 编译不过，仍要保存吗"——**允许保存半成品**（用户可能在分步编辑），
   但必须让他知道。
6. **运行**：`on_run` 改成用 `dsl_model.load_for_run(quest_dir)` 拿计划，
   传给 `LoopThread`（它只要求 `isinstance(dict) and "sequence" in ...`——
   ⚠️ **这是个坑，见下**）。

### 3.5 ⚠️ 那个坑已经修了（`33f967f`）：`LoopThread` 原先只吃 legacy 形状

`gui/battle_loop.py:820`：

```python
if isinstance(self.clickset, dict) and "sequence" in self.clickset:
    ex = PlanRunner(self.clickset, self.quest_dir, ...)
else:
    self._log("旧点击集(无 sequence)已退役：请使用带 sequence 的计划")
    return 2
```

IR 的键是 `atoms`（不是 `sequence`），所以**直接喂 IR 会被判"无 sequence"**。
`PlanRunner` 自己两种都吃（`ACT.plan_from_dict` 既能吃 `schema_version`+`atoms`
又能吃 `plan_version:1`+`sequence`），所以修法在 `battle_loop` 这一层。

**已修（`33f967f`）**：新增 `is_runnable_plan(plan)`（`gui/battle_loop.py:721`），
`return "sequence" in plan or "atoms" in plan`，`_battle_once` 改用它；
else 分支文案改成「计划形状无法识别（既无 sequence 也无 atoms）」。
4 项形状测试在 `tests/test_battle_loop.py::TestRunnablePlanShape`，
其中 `test_helper_matches_actions_dispatch` 同时断言 `A.plan_from_dict`
也吃两种形状——两条判据必须同口径。

---

## 4. 真机状态（11-14 19:20）

### 4.1 已完成：GUI「播放(实跑)」第一次真机跑通（B 级，本机实跑）

命令（驱动脚本 `temp/_gui_live/drive.py` 不入库：真起 `app2.MainWindow`，
选「大空洞」→ `on_run(True)`，桩掉 `QMessageBox.question`）：

```bash
py -3.10 -X utf8 temp/_gui_live/drive.py --quest 大空洞 --loops 1 --interval 12
```

结果 **`rc=0` · `=== BattleLoop 结束：循环完成：1 次战斗 ===`**，结算页
`战斗场次 3/3 · 回合数 3回合 · 还剩0名`。日志里值得留意的几行：

```
开始前检查：助战参照已从关卡目录载入[第1行·奥伯龙(镡庚)]
助战职阶:extra tap(790,155)
助战匹配：行1(y=245) 名字IoU=1.000 名字CC=1.000 头像=0.989 → 点击(700,325)
队伍指纹：队伍指纹一致（1=0.964, 3=1.000）（忽略槽位 2）
开始任务 tap(1450,810)
运行计划来源：battle.dsl.json（即时编译）
include 已展开 → 12 个原子（含模板来源见 trace）
```

⇒ 一次跑通了「自动进关 + 计划执行 + 结算」整条链路，且走的是 **GUI 的
`on_run` → `LoopThread`** 那条路（不是 CLI 的 `ir_demo`）。

### 4.2 已完成：多档兜底链的真机证据

那一跑用的探针计划（`temp/_probe_chain/plan.ir.json`）第 1 回合第 2 槽是
`{"role":"badge","token":"ZZZ","color":"red","on_shortfall":["any_red","any"]}`，
`ZZZ` 纹章不存在 ⇒ **必掉第 1 档**。

真机 trace（`temp/_live_chain_5/trace.jsonl`）事后用
`py -3.10 -X utf8 runner/shortfall_audit.py --trace ... --plan ...` 反算：

```
回合 1：np:np3(np:np3/high)  card:2(fallback_any_red/low)  card:1(any/high)
回合 3 个，逐项对齐 3/3，兜底命中 1 处
```

**`card:2` 就是 any_red 那一档命中的槽位；只有 3 次点击，没有多点第 2 档。**

### 4.3 已完成：**连打（循环 2 次）真机第一次跑通**（B 级，11-14 20:30）

```bash
py -3.10 -X utf8 temp/_gui_live/drive.py --quest 大空洞 --loops 2 --interval 12
```

结果 **`rc=0` · `=== BattleLoop 结束：循环完成：2 次战斗 ===`**，两场都是
`战斗 N 结束 rc=0 (出卡阶段遇终态（result…）)`。这是**「连续出击」这条链**第一次
在真机上走完（run5 / run6 / run8 三次都断在这里）：

```
战斗 1 结束 rc=0 → 结算流程：额外画面/未知面板 → 通用处置 (1389,798)（变化 0.402）
                → 战利品/额外掉落页 → 点『下一步』(1389,798)（变化 0.649）
                → 检测到连续出击弹窗 → 连续出击 tap(1042,723)
                → 等待助战列表加载 8s → 助战职阶:extra tap(790,155)
                → 助战匹配：行1(y=245) 名字IoU=1.000 名字CC=1.000 头像=1.000 → 点击(700,325)
                → **已直接进入战斗（连续出击流程，游戏跳过队伍确认页）→ 跳过队伍指纹与『开始任务』**
                → 循环间隔 12s → 战斗 2/2 开始
```

那个「跳过队伍确认页」是这一轮的**核心修复**，见 §6 坑 25：连续出击时游戏选完
助战**直接进战斗**，压根不给队伍确认页；旧代码照样拿三格立绘去比指纹，拿到的是
战斗画面 → 分数恒为负 → 每次二连打都被自己拦下（rc=6）。

### 4.4 两次失败但**值得记下来**的跑（都 fail-closed，AP 未扣）

1. **19:06 第 1 跑**：参照好友「墨鱼不是摸鱼」已从列表消失 ⇒ 扫完 10 个职阶页签
   + 刷新 3 轮，`助战目标未找到（…未盲点）→ 停止（人工接管）`。
   **没盲点第一行、没扣 AP。**
2. **19:1x 第 2 跑**：助战匹配成功（IoU/CC 1.000），随后被队伍指纹拦住
   `槽位2=0.419<0.85` —— 槽位 2 就是助战位。由此加了 `--ignore 2`。

这两次的价值：**前置闸门在真机上确实拦得住，且拦下时不花 AP。**

### 4.5 当前模拟器状态

- `emulator-5554` 在线，1600x900，停在**地图（大空洞面板已展开，AP 7）**，
  这是"点一下就能进助战页"的最省事状态（`--run` / GUI 播放的前提）。
- **AP 30/150**（11-14 22:27 读数，游戏停在地图、大空洞面板展开）。
- 大空洞的 `support_ref.json` 现在是 **`mode="servant"`**（按从者：奥伯龙），
  **不再指向某一位好友**；`team_profile.json` 忽略槽位 2。
- ⚠️ 助战好友列表按「登录顺序」排、随时间翻动。**按从者选之后这件事不再致命**
  （只要列表里还有任意一位挂该从者的好友就能选中，11-14 22:00 实测换行/换好友
  都仍能选）；一位都没有时仍会 fail-closed 停下。
- ⚠️ `<app-dir>`（exe 旁 HOME）里的 `gui/keymap.json` 已在
  11-14 20:56 被 `migrate_config()` 补齐 33 项、并备份成
  `keymap.json.bak-20261114_205654`。**别再手工改那份**——要改改仓库的。

---

### 4.6 已完成：**打包态（exe）真机跑通**——以及它暴露的三个打包根因（B 级，11-14 21:05）

命令（exe 旁，人已站在助战选择界面）：

```
./Emu-Script-v1.28.2-portable.exe --run 大空洞 --loops 2 --interval 12
```

结果逐行（`<app-dir>\runner\out\bootstrap.log`）：

```
RUN 关卡=大空洞 模式=LIVE 循环=2 次 × 12s AP道具=copper
配置迁移：gui/keymap.json 补齐 33 项（…）；原文件备份为 keymap.json.bak-20261114_205654
配置迁移完成：共补齐 33 项缺失配置
开始前检查：助战参照已从关卡目录载入[selftest]（<app-dir>\quests\大空洞）
助战匹配：行1(y=245) 名字IoU=1.000 名字CC=1.000 头像=0.994 → 点击(700,325)
检测到「请选择对象」（模板分=1.000）→ 点从者槽 3          ← 迁移前这里 rc=6
战斗 1 结束 rc=0 (出卡阶段遇终态（result，战斗提前结束，剩余序列跳过）)
结算流程：检测到连续出击弹窗 → 连续出击 tap(1042,723)
助战匹配：行1(y=245) … 头像=0.992 → 点击(700,325)
已直接进入战斗（连续出击流程，游戏跳过队伍确认页）→ 跳过队伍指纹与『开始任务』
战斗 2 结束 rc=0
=== BattleLoop 结束：循环完成：2 次战斗 ===
RUN 结束 rc=0 循环完成：2 次战斗
```

`runner/out/run_cli.json` = `{"quest":"大空洞","loops":2,"live":true,"rc":0,
"summary":"循环完成：2 次战斗"}`。

**三个根因（互相独立，缺一个还是跑不起来）**：

1. **模板目录 `skills/` 根本没进包。** `runner/templates.py:46`
   `DEFAULT_DIRS = ("skills",)`，DSL 的 `turns[].skills` 全从**工程根** `skills/`
   找（现 3 个 json）。而 `package/emu_portable.spec` 与 `package/gen_manifest.py`
   的 `DATA_DIRS` 都没列它，`entry.py` 的 `SEED_DIRS` / `MAP_PREFIXES` 也没有
   ⇒ 冻结态永远报 `[dsl_unknown_skill] turns[0].skills[0] 引用了不存在的模板
   't1_luoxi_skill1'（skills/ 下没有）`。
2. **数据白名单是手工重复的两份。** `assets_manifest.json` 由 `gen_manifest.py`
   生成，而 `entry.seed_data()` **只认 manifest** ⇒ 只在 spec 加 `skills` 时，
   seed 仍报「补齐/修复 0 个文件，保留既有 412 个」。现在两边都加，并由
   `tests/test_package_lists.py` 断言两份清单**完全相等**。
3. **`gui/keymap.json` 这种"程序配置"被当成用户数据永久冻结。**
   `seed_data()` 的语义是"已存在且哈希≠包内 → 用户改过 → 永不覆盖"，于是 exe 旁
   的 keymap 停在 **30 个顶层键**（仓库 57 个），缺 `master_skills` /
   `select_target` / `order_change` / `support_class_tabs` / `forbidden_zones` /
   `tap_verify_*` 等 27+ 个 ⇒ 真机直接
   `御主技能坐标未标定（keymap.master_skills 缺 open/3）→ 不点` / `rc=6`。
   新增 `migrate_config()`：对 `CONFIG_MERGE_FILES` 递归**只补缺失键、不改已有值**，
   改动前备份 `<名>.bak-<时间戳>`，逐条打日志。

**新功能（顺带落地的产品能力）**：发行版无界面实跑

```
Emu-Script.exe --run <关卡> [--loops N] [--interval S] [--apple X] [--dry]
```

不起 Qt（`gui/dsl_model.py` 是纯数据层、不 import PySide6），直接
`battle.dsl.json` → IR → `BattleLoop.run()`，结果写 `runner/out/run_cli.json`。
两个用途：① 打包态能验"真跑"（GUI 里点播放要人点，验收点不到）；
② 可挂计划任务做无人值守。前置条件与 GUI 完全一致（人先站到助战选择界面）。

**守卫**：`selfcheck()` 增一条——`HOME/skills` 下 0 个模板就**拒绝启动**。
"能启动但一跑就废"的包是最坏情况，必须开跑前暴露。

---

### 4.7 已完成：**从地图一键开跑 + 按从者选助战**（B 级，11-14 22:05）

用户 11-14 21:41 提的原话：「从地图一键开跑需要确定助战吧？现在能区分从者和
助战礼装了？否则隔超过一个小时的跑必然助战过期会对不上导致流程中止。」

两件事一起做：

1. **按从者选**（不用再钉某一位好友）。`support_ref.json` v3 带 `mode="servant"`，
   判据 = 行内「从者」文字条（`x=370..670`、相对行顶 `dy=120..164`、±20px 纵向
   移位搜索）CCOEFF ≥ 0.70。实测同从者异好友 0.862~1.000、异从者 0.226~0.484。
   礼装（`ce`）变成可选 AND 门。
2. **从地图一键开跑**。`_preflight_battle_start` 加地图分支：认出「自由关卡」徽章
   （`anchors/quest_panel_badge.png`，实测地图帧 0.997~1.000 / 其他界面 ≤0.292）
   → 点一次 `keymap.loop.quest_panel_tap` → 重走前置检查。**只代点一次**，
   点完还是地图就停（面板没展开 / 换关挪位 = 人工接管）。

真机日志（`temp/_gui_live/run10.log`，`runner/out/loop_20261114_220548`）：

```
开始前检查：助战参照已从关卡目录载入[奥伯龙(按从者·真机)]
开始前检查：在地图（关卡面板）→ 点关卡面板进助战选择
关卡面板 tap(900,220)
开始前检查：助战选择界面 → 自动 选助战→开始任务
助战要求职阶=extra → 先切页签
按从者选助战：行1 从者分=1.000（候选 2 行）
助战匹配（按从者）：行1(y=245) 从者分=1.000 头像=0.989 礼装=1.000 → 点击(700,325)
队伍指纹：队伍指纹一致（1=0.976, 3=0.999）（忽略槽位 2）
开始任务 tap(1450,810)
…
战斗 1 结束 rc=0 → 连续出击 tap(1042,723)
已直接进入战斗（连续出击流程，游戏跳过队伍确认页）
战斗 2 结束 rc=0 → === 循环完成：2 次战斗 ===
```

即：**游戏停在地图，点一次播放，连打两场**，中间没人碰。AP 45 → 31。

**打包态也验了**（22:22，`Emu-Script-v1.28.3-portable.exe`，SHA256
`61fed38e4f4c06c78b27ac5bd558fa72a25fc43971f4245dde6c7623d1ec7e6a`，122.1 MB）：

```
seed 完成：补齐/修复 1 个文件，保留既有 415 个        ← 新加的 quest_panel_badge.png
开始前检查：在地图（关卡面板）→ 点关卡面板进助战选择
按从者选助战：行1 从者分=1.000（候选 2 行）
队伍指纹：队伍指纹一致（1=0.975, 3=0.998）（忽略槽位 2）
战斗 1 结束 rc=0 → RUN 结束 rc=0 循环完成：1 次战斗
```

另外 `--dry` 在打包态也给对了指引（`当前在地图（关卡面板）；演练(dry)不注入点击…`），
说明**新模板确实进了包**（否则会退化成"当前画面=other"）。

### 4.8 已完成：**弓冠借提妈 的"第一回合就结束"定位与修复**（B 级，11-15 00:56）

用户 11-14 22:26 报：「弓冠在关卡里已经有了啊？你看一下，不过不知道是不是录制转译
有问题，第一回合执行完它就结束了」。

这关**只在 exe 侧**：`<app-dir>/quests/弓冠借提妈/`（仓库里没有；
HOME 侧还多一关 `ex2水所长冠借奥伯龙`）。结构是老的 `plan.json`：2 个回合 =
`record(4)/S1` + 出卡 T1 → `record(5)/S1` + 出卡 T2；**没有 `battle.dsl.json`、
没有 `waves.json`**（所以"出卡回合数 vs 面数"这个体检对它不生效——
`ir_demo.preflight_quest_data` 缺 `waves.json` 时直接放行）。

录制本身是干净的（`dropped_cards=0`、`warnings=[]`、`suspicious=[]`）。真机复现
（`temp/_live_archer.log`，冠位戴冠战·弓兵**无消耗**）：

```
=== 序列 3/4: macro ===  段 S1 手势回放完成（3 个）
=== 序列 4/4: pick ===   出卡解析: np1(np:np1); 1(color:red); 4(color:red)
出卡完成：3 张；等待演出
rc=0 出卡阶段遇终态（result，战斗提前结束，剩余序列跳过）
```

而**战斗还在打**：boss 血 `1,643,002`、仍 `1/1 面`。真因是 `play_cards` 的
"确认离开选卡界面"循环里 `if ph4 in ("result","defeat"): return True, ph4`
**没过 `_terminal_confirmed`**——冠位战的宝具演出/亮金背景让 `classify` 落
`result`（该帧 `bright_frac=0.608`、`victory=0.140`、`banner=0.112`，阈值 0.75/0.6）。

修完同一关同一计划（`temp/_live_archer2.log`）：

```
出卡后单帧判 result 但结构未命中（疑似演出白屏/亮色背景）→ 不作为终态，继续等离开选卡界面
演出开始（已离开选卡界面）
=== 序列 3/4: macro ===   ← 第 2 回合照常执行
…
羁绊等级提升面板（点击任意处继续）→ 点击 (800,450)
rc=0 出卡阶段遇终态（result，战斗提前结束，剩余序列跳过）   ← 这次是真结算
```

回归守卫 `tests/test_cards_terminal_needs_structure.py`（5 项，fixture 用那张真机帧
`tests/fixtures/bright_false_result_20261115.png`）：该帧确实被判 result、结构分确实
低于阈值、strict 复核必须拒绝、宽松路径仍放行、源码里那个循环不许再出现"单帧 return"。

### 4.9 已完成：**弓冠借提妈 折成 DSL**（A 级静态 + 打包态冒烟，11-15 01:03）

`battle.dsl.json` + 关卡内 `skills/` 两个模板（写在 **HOME 侧**
`<app-dir>/quests/弓冠借提妈/`，因为这一关仓库里没有）：

| 模板 | 原子数 | 来源 |
|---|---|---|
| `ag_t1_skills` | 9 | 录制(4)/S1 折叠：从者2 技1/2/3 → 从者3 技1/2/3 → 从者1 技1/3 → 御主技2 |
| `ag_t2_master1` | 1 | 录制(5)/S1 折叠：御主技1 |

- 出卡槽照抄 legacy：T1 `np2 / np3 / green`，T2 `np1 / red / red`，缺牌 `on_shortfall: ["any"]`。
- **fold 复核通过**：`fold_audit.audit_quest()` → 两个模板 `kind=fold`、`ok=True`、
  `mine=9/shipped=9`、`mine=1/shipped=1`（严格逐原子相等，不是骨架比）。
- **补了 `waves.json`**（1 面 / 1 敌 / 吉尔伽美什 2,200,189 血；`consume_ap: 0`，
  `source.kind="manual"` + `fetched_utc`，现场观测值）。体检结果只有一条 info：
  `有 2 个出卡回合，关卡 1 面（多出的回合要有一面打两回合的理由）`——**不是 error**
  （`check_plan` 只在 `n_picks < n_waves` 时报错）。
- 打包态冒烟（`--dry --run 弓冠借提妈`）：`include 已展开 → 12 个原子` ⇒ exe 确实走了
  DSL 通道（9+1 个技能原子 + 2 个 pick = 12）。dry 不注入点击，画面对着结算页
  所以跑出 `rc=2`，属预期，不是回归。

**为什么值得做**：折完之后这关和其余 9 关同一条通道（DSL → 原子），
`fold_audit` / `plan_equivalence` / `shortfall_audit` 这些尺子都能覆盖到它；
之前它是唯一还靠 `macro` 回放录像的计划。

另一个真机事实（22:00 单独验的，没花 AP）：手动把助战列表滚一屏，让原来第 1 行
那位好友不在第 1 行 → 仍 `行1 从者分=0.931（候选 2 行）→ True`。

### 4.10 已完成：**所有可释放动作 UI 可编辑**（v2.0.0 的 A 半，B 级）

用户 11-15 01:07：「下一步就是要在界面上把所有可释放动作都做到 UI 编辑化，
否则手写 json 太硬核了」。**从这一版起不用手写 JSON 了。**

| 文件 | 变化 | 作用 |
|---|---|---|
| `gui/dsl_templates.py` | **新建 606 行** | 把模板当**文件**增删改 + 查引用（纯逻辑，无 Qt） |
| `gui/dsl_edit.py` | +191 行 | 回合级五个语义动作的读写层（`turn_actions` / `apply_turn_actions` / `actions_line` …） |
| `gui/app2.py` | +871 行 | `ActionDialog` / `TemplateDialog` / `TurnActionsDialog` + 三个按钮 |
| `tests/test_dsl_templates.py` | **新建 635 行 / 72 项** | 纯逻辑，无 Qt |
| `tests/test_gui_action_editor.py` | **新建 863 行 / 57 项** | 照 `_WindowMixin` 范式 |

**七种 op 都能编**：从者技能（servant/skill/target）、御主技能（skill/target）、
换人（from/to 1–6）、选敌（index 1–3）、取消弹窗、等待画面（phases 复选）、
重读手牌，外加「引用其它模板」（include）。

**模板 CRUD 的两条安全约定**（写进 `TemplateDialog` docstring）：
1. **重命名/删除前先查引用，有引用一律拒绝**——引用方不会跟着改名，静默改名
   等于把别人的关卡改坏。要换名走"另存为 + 改引用方 + 删旧的"。
2. **`save()` 按原文件写法写回**（探 `\r\n` vs `\n` 与末尾换行）。库里的模板是
   混合的：工程根 `skills/t1_luoxi_skill1.json` 是 LF 且**无**末尾换行，
   `quests/*/skills/*.json` 是 CRLF 且**有**末尾换行。不按原样写回，"打开→保存"
   就会在 git 里造出整文件 diff（同坑 11 的假 diff 家族）。

**三个"不许静默改数据"的修复**（`ActionDialog._build_form`/`_commit`）：
- 超范围整数：`QSpinBox.setValue(9)` 会被静默夹到 3 → 现在临时放宽 range 如实显示，
  交给校验原样报错（"打开就没收证据"是最坏的一种友好）。
- 缺必填字段：原来会给个占位 1，保存时写进去把真报错**消掉**了 → 现在记住占位值，
  **不动就不写盘**。
- 非法相位名：原来只列 `E.PHASES`，文件里写 `["cmd"]` 打开就消失 → 现在补进列表
  并标 tooltip「不是合法相位名（提交时会被校验拦住）」。

**`root`（模板根）贯通到 validate/save/compile**：此前界面显示走 `_tpl_root()`、
校验却用模块级 `ROOT`。生产里两者恰好相同，但"看到的就是校验过的"并不成立。
现在 `E.tree_rows` / `E.detail_text` / `E.actions_line` / `E.save` / `E.ir_sync_note` /
`DM.validate` / `DM.write_ir` 全部接 `root=`。因果验证（B 级）：临时根只放
`quests/大空洞` 不放 `skills/` 时，校验立刻报
`[dsl_unknown_skill] turns[0].skills[0] 引用了不存在的模板 't1_luoxi_skill1'`，
`_save_dsl()` 返回 False **且不写盘**。

**错误码原样显示**（B 级实测 `ActionDialog` 的 hint 文本）：
```
atoms[0]: op=use_servant_skill 缺少必填字段 skill
atoms[0]: servant 必须是 1–3
atoms[0]: phases[0]='cmd' 不是合法相位（允许：bond_up/card_select/command/…）
atoms[0]: 模板里不允许 op='pick'（只放技能类动作）
模板缺少非空 atoms（至少要有一个动作）
```

**状态行**：`T1：7 个动作（语义 4 / 技能原子 2 / 出卡 1）`。三类**分开计数**是故意的
——一个技能模板会展开 1–N 个原子（`t2_oberon_burst_chain` 是 4 步），合成一个数会骗人。

**端到端（B 级，tempdir 工程根）**：建模板 → 编 7 个 op → 写进 T1 → 校验 → 保存 →
编译 IR，得到 `['cancel','wait_phase','order_change','include','include',
'select_enemy','reread_hand','pick','include','pick','include','pick']`，与
`compile_to_ir` 的文档顺序一致；状态行从 `IR: 过期：…（磁盘 6 / 编译 12）` 转 `IR: 同步`。

### 4.11 已完成：**助战列表按行距滚动 + 补回被截断的顶行**（v2.0.0 的 B 半，B 级）

用户 11-15 12:17 的原话：「每次下拉的最佳距离最好是正好两个名字栏的宽度，这样不会
导致某个助战栏有一半被遮挡导致无法判断。现在可能下拉长度超过了两个名字栏的宽度，
我看着上次的助战被划过去了没有选中」。**用户判断完全正确，而且这只是两个 bug 之一。**

**证据（B 级，同一页面连滑 8 步，用"上一帧每行名字条在下一帧找同 kind 行、
CC≥0.80 算同一行"统计重叠行数）**：

| 参数 | 每步重叠行数 | 结论 |
|---|---|---|
| **330px / 300ms**（旧 keymap 值） | 步 1–8 全 **0** | 一次跨 2 行以上，**中间行整段被跳过** |
| **500px / 3000ms**（新值） | 步 1–6 **1**，步 7–8 因顶行落到 220 以上而失效 | 正好跨 2 行、每页留 1 行搭桥 |
| 500px / 2000ms | 只有步 1、步 8 是 1 | 不连续 |
| 500px / 2400ms | 只有步 1、步 2 是 1 | 不连续 |

位移实测 **501~510px = 2.01~2.04 行**（`input swipe` 的惯性由系统 VelocityTracker
决定，**拖动像素数本身不是可控变量**：同一组坐标 330px 快拖实测 461px 位移、
慢拖只有 94px）。所以刻意**不再试图用滑动量去凑位移**，只钉一组实测稳定的参数，
并把时长做成 keymap 可配：`support_scroll_ms = 3000`。

**第二个 bug：顶行被扫描起点截断。** `_row_bands` 从 `SUP_SCAN_TOP(220)` 起扫，
而落点不可能总落在行距（250）整数倍上 ⇒ 顶行常被截成 `(220, y1)`，
`_name_banner_crop` 就用 `220+12..220+52` 去裁——**裁到的是行中段，不是名字条**。
用 `bands[1][0] - ROW_GAP` 反推真实 y0 后重裁，同一行分数：

```
帧    band y0  用 band y0     用 grid y0    grid 值
s05   220      0.431/0.389  → 0.967/0.948   213
s06   220      0.722/0.607  → 0.926/0.880   215
s07   220      0.299/0.204  → 0.952/0.913   210
s08   220      0.072/0.034  → 0.521/0.285   207
s09   220      0.258/0.180  → 0.498/0.302   201
```
（`s01`–`s04` 未被截断，两种口径完全相同 —— 说明修法只在需要时动手。）

**为什么不直接把起扫点下移到 100**（试过，43 个 fixture 帧）：19 帧行带会变，
最危险的是 `tests/fixtures/quest_panel_live.png` 从 `[]` 变成 `[(157,297)]`
⇒ `_is_support_screen` 会把"地图+关卡面板"误判成助战列表。
所以 `_row_bands` **一个字符都没改**（`tests/test_support_grand.py:234` 还在打桩依赖
它的返回值），网格修正只作用于裁剪/打分/点击位。

**第三个 bug（顺手修的）：礼装槽被屏幕边缘截断。** `_crop_box` 用
`yb=min(h, y0+dy2)` 静默截断，底行 grand 三段 `y0+166..y0+220` 在 900 高的屏上
会出界 ⇒ 截断模板(49 行)去配完整礼装(56 行) 只有 **0.772 < 0.85** 门限 ⇒
**保存底行当参照后永远命中不了**（日志原文 `行1 礼装不符（#2=0.772 < 0.85）`）。
现在越界槽一律记 None（扫描侧 `want is None` 本就弃权），扫描侧改成按可见部分比对。
防回归：涂掉槽 2 后仍必须拒（AND 门没被削弱）。

**真机验收（B 级，v2.0.0 前最后一次真跑）**：`弓冠借提妈` 连打 **2 轮 rc=0**。
第 2 轮的助战 `samuimi` 在**第 4 页第 2 行**：
```
16:13:11  本页未匹配：全部行头像分 < 0.30（第 1 页没有）
16:13:14  列表下滑两行（拖动 500px / 3000ms）
16:13:17  行3 是普通行、参照是冠位行 → 跳过（第 2 页没有）
16:13:20  列表下滑两行（拖动 500px / 3000ms）
16:13:23  行1 是普通行、参照是冠位行 → 跳过（第 3 页没有）
16:13:26  列表下滑两行（拖动 500px / 3000ms）
16:13:28  顶行行带被截断（行带 y0=220）→ 按行距 250 反推真实 y0=216
16:13:28  助战匹配：行2(y=466) 名字IoU=1.000 名字CC=1.000 头像=0.999 → 点击(700,546)
```
**旧参数会跳过这个人。** 之前 13:44 那次"第 2 轮找不到助战"也不是用户猜的
"一小时过期"——是**扫描漏行**。

---

## 5. 接下来从哪开始（按性价比排序）

### 入口 0（✅ **已完成**，v2.0.0）：把所有可释放动作做成 **UI 可编辑**

用户 11-15 01:07 的原话：「下一步就是要在界面上把所有可释放动作都做到 UI 编辑化，
否则手写 json 太硬核了」。这是**当前唯一的开发主线**，其余入口都排在它后面。

> **11-15 结项：这一节的 5 条已全部落地并真机验收（v2.0.0）**，详细证据在 §4.10。
> 一句话概括：`gui/dsl_templates.py` 新建、`gui/dsl_edit.py` 加回合语义动作层、
> `gui/app2.py` 加 `ActionDialog` / `TemplateDialog` / `TurnActionsDialog` 三个对话框
> 与 `verb_btn`/`action_btn`/`tpl_btn` 三个按钮。离线测试 **974 → 1130 全绿**
> （+156，零减少），端到端在 tempdir 里跑通「建模板 → 编 7 个动作 → 写进回合 →
> 校验 → 保存 → 编译 IR」。
> **仍未做的**：真人鼠标在真实显示器上点一遍（离屏只覆盖逻辑与构造，`exec()` 模态
> 与 `QInputDialog` 输入框在离屏下会阻塞，那两处靠打补丁绕过去验的）。
> 详见文末「未验证边界」。

**现状（A 级，读码）**

- 执行器早就全声明式了：`runner/actions.py` 的 `OPS` 9 个原子 + `include` 全部
  `runnable=True`（`use_servant_skill` / `use_master_skill` / `select_enemy` /
  `order_change` / `cancel` / `wait_phase` / `reread_hand` / `pick` / `macro`）。
- 仓库 9 关的 `plan.ir.json` **只有 `include` + `pick`**，一个 `macro` 都没有；
  技能全在 `skills/*.json` 里，形态是 `{"op":"use_servant_skill","servant":3,"skill":1}`。
- **但 UI 只到"挑模板"这一层**：左按钮行只有「加回合 / 技能… / 出卡槽… / 兜底链…」；
  `gui/dsl_edit.py:_turn_items()` 会把 `cancel → wait → swap → skills → select_enemy
  → reread → cards` 按序摆进树里**显示**，但 `swap` / `select_enemy` / `wait` /
  `cancel` / `reread` 这五个**没有编辑入口**；`skills` 只能从模板列表里多选。

**已拍板（用户 2026-11-15 01:13）：只做方案 ①，DSL 语法一个字不改。**

> 原话：「可以，这是正确的思路，完全没看出来 2 的好处在哪里，1 是格式化的编写」。

方案 ②（回合内联原子）**已否决**，理由留档，省得下次再翻出来讨论：

- 模板本来就装得下**任意动作、任意顺序**——`runner/templates.py:45` 的
  `ALLOWED_OPS = ("use_servant_skill", "use_master_skill", "order_change",
  "select_enemy", "cancel", "wait_phase", "reread_hand", "include")`，
  连嵌套 `include` 都允许。所谓"内联才能交错"不成立。
- 回合级字段顺序固定 `cancel → wait → swap → skills → select_enemy → reread → cards`，
  `pick`（出卡）永远最后 —— 但出卡就是回合结束，出卡后再放技能在 FGO 里不存在。
- 内联唯一的收益是"少造一个文件"，代价是**断掉来源链**：`runner/fold_audit.py`
  的 `_pairs()` 靠 `turns[].skills` 里的**模板名**反查"这份模板是从哪段录像折出来的"。
  内联原子没有名字 ⇒ 既没有录像可配，也不进 fold 复核，等于静默变成无人校验的动作。

**方案 ① 的最小可用清单**

1. `gui/dsl_edit.py` 新增 `ActionDialog`：表格化编辑一个模板的 `atoms`，每行 =
   一个动作；`op` 下拉（从者技能 / 御主技能 / 选敌 / 换人 / 取消 / 等待 / 重读），
   按 `op` 联动显示必填参数（`servant 1–3`、`skill 1–3`、`target 1–3`、
   `from/to 1–6`、`index 1–3`、`phases`）。上移/下移/删除/插入。
2. 模板 CRUD：新建 / 重命名 / 删除 `skills/<名>.json`。**必须显示"被哪些关卡引用"**——
   模板是全局的（工程根 `skills/` + 各关 `skills/`），改一个会影响所有引用方。
   **「另存为新模板」是必备入口**（一键复制再改），否则每加一套打法就得手写 json——
   这正是用户要避免的"硬核"。功能上等价于内联，但保留来源链。
3. 回合级五个字段的编辑入口（`swap` / `select_enemy` / `wait` / `cancel` / `reread`）：
   小对话框即可，写回 `turns[i]` 的对应键。
4. 校验即时化：保存前跑 `runner/dsl.py` 的 `validate()`，错误码（`dsl_unknown_skill` /
   `dsl_bad_skills` / `dsl_escape_hatch_closed` …）原样显示在状态行。
5. 状态行加"本回合 N 个动作"，别让"树里 3 行"和"实际 9 个原子"再对不上。

**测试怎么写（照老坑走）**

- 新文件 `tests/test_gui_action_editor.py`，装配沿用 `tests/test_gui_dsl_buttons.py`
  的 `_WindowMixin` + `class X(_WindowMixin, unittest.TestCase)`：
  必须显式 `QMainWindow.__init__(w)`（坑 17），`quest_dir` **必须 copytree 到临时
  目录**（坑 18，一次探测就把真关卡写坏过）。
- 每个 op 一条"填表 → 保存 → 读回 json 逐键相等"；再加一条"非法组合被拦"（例如
  `use_servant_skill` 缺 `skill`）。
- 现有 26 项按钮测试（`tests/test_gui_dsl_buttons.py`）要继续跑绿——`SkillsDialog`
  很可能被替换，替换时把它的两条分支测试一起改掉。

**别顺手做的事**：不要为了"UI 好写"去改 DSL 的存储格式（方案 ②）——那会牵动
`fold_audit` 的配对逻辑与 9 关的等价性基线，属于另一轮。


### 入口 A：GUI 控件接线（**已完成**，`0e99d17`）

原计划见上面 §3.4 / §3.5，六步都做完了。**剩下的是"人真点一遍"**：
`tests/test_gui_dsl_wiring.py` 只覆盖方法级调用，真实鼠标路径、对话框
`exec()` 分支、运行期禁用/恢复都没走过。跑一次 `py -3.10 -X utf8 gui/app2.py`，
选一个 DSL 关卡，把六个按钮各点一次即可（不花 AP，不用开游戏）。

### 入口 B：真机验多档兜底链 —— **已完成**（11-14 19:13）

证据见 §4.2：`ZZZ` 纹章不存在 ⇒ 必掉 `any_red`，真机 trace 反算出
`card:2(fallback_any_red/low)`，一共 3 次点击、**没有多点第 2 档**。
反算工具已入库：`runner/shortfall_audit.py`（16 项测试）；
以后每跑一场都能用 `--require-fallback` 断言"这一场确实命中过兜底"。

### 入口 C：其余 6 关的新 DSL 真机首跑（**最该做的下一步**）

大空洞已跑通（§4.1）。原列 8 关，`终龙娘90++借杀狐` 因活动结束出列，**剩 6 关**有 DSL 但**一次真机都没跑过**：

```
剑冠武藏 / 娄希三宝具 / 杀冠亚兹拉尔-借杀狐 /
枪冠借两宝红宝具 / 狂冠海叔 / 骑冠诺亚
```

其中 **`娄希三宝具` / `狂冠海叔` / `骑冠诺亚` 没有 `support_ref.json`**，
先存参照再跑。

> **⚠️ `终龙娘90++借杀狐` 已删除（2026-11-15 21:45 用户确认：限时活动关卡已结束，配置失效）**。
> 早先的口径是「活动过期后要删掉这个目录」（`HANDOFF_20261109:311`、`HANDOFF_20261112:102`）；
> 仓库**没有任何"关卡停用"机制**（`quest_config` 里没有 retired/disabled 字段），
> 所以留着它只会以一个"能编译、进不去战斗"的空壳混在列表里。当天连同 HOME 侧副本
> 一并删除（11 个文件 / 193K，`git rm -r` + 目录移除），`assets_manifest.json` 由
> 416 → **405** 个文件。
>
> **同一时刻删掉了 HOME 侧的 `ex2水所长冠借奥伯龙`**（只在 HOME、不进 git，4 项 / 152K）。
> 意义：从这一刻起**没有任何关卡只有 `plan.json`** —— `gui/dsl_model.py::load_for_run()`
> 的 legacy 回退链在数据层已经零使用者（代码仍在，见 §9「未验证边界」）。

> **11-15 注**：`弓冠借提妈`（第 11 关，只在 HOME 侧）当天下午真机跑了 **2 轮 rc=0**，
> 但它不在仓库里，所以不算上面 6 关的进度。跑法可复用：
> `temp/_live_archer3/run.py`（源码直跑，`quest_dir` 指临时工程根，模板从
> `<tmp>/skills` 找 —— `PlanRunner` 的 include 展开根是 `dirname(dirname(quest_dir))`）。

> **11-15 20:04 注：`quests/大空洞/` 的配置不是「大空洞专用」，它是
> `娄希三宝具` 队的通用 333 开局配置**（用户 11-15 20:11 更正）。目录名只是当初
> 落盘的位置——`quests/大空洞/battle.dsl.json` 里 `quest` 字段写着 `大空洞` 但语义
> 是"333 常规开局副本"那一类。
>
> **v2.0.1 真机结果（B 级）**：`Emu-Script-v2.0.1-portable.exe --run 大空洞 --loops 1`
> → `rc=0`、战后「战斗场次 3/3 · 敌方单位 还剩0名 · 回合数 3回合」。助战走
> `mode="servant"`（`label='奥伯龙(按从者·真机)'`，未重存）：`助战职阶:extra tap(790,155)`
> → `按从者选助战：行1 从者分=1.000 头像=0.847 礼装=0.199（require_ce=False → 仍可用）`
> → `队伍指纹一致（1=0.964, 3=1.000）`。三次面边界（1/3、2/3、3/3）都没触发分歧停止。
>
> **接着连跑 3 次（20:15:23 → 20:30:10，`--loops 3`）也全绿**：`RUN 结束 rc=0
> 循环完成：3 次战斗`，单场耗时 4m09s / 4m12s / 4m15s。三次「连续出击 → 助战列表 →
> 按从者匹配」都在**没有重存参照**的情况下命中（从者分 1.000 / 1.000 / 1.000，
> 头像 0.848 / 0.849 / 0.847，礼装 0.199 / 0.199 / 0.192 —— 都低于 0.85 但因
> `require_ce=False` 放行）。⇒ **`mode="servant"` 在连打链路里是稳定的**。
>
> ⚠️ **口径提醒**：`大空洞`（quest_id 93000008）实际面数是 **3-3-1**（前两面各 3 敌、
> 第三面 1 个影从者），严格说不算标准 333。所以这次验的是"3 面流程 + 三回合技能
> + 出卡"整条链路，**不等于**在真正的 333 副本上验过。
>
> 两份配置的真实差异（`quests/娄希三宝具/battle.dsl.json` 才是"真刷"参数）：
>
> | | `quests/大空洞/` | `quests/娄希三宝具/` |
> |---|---|---|
> | 模板 | t1/t2/t3（同一套） | t1/t2/t3（同一套） |
> | `loop` | `count:1` / `apple:copper` | `count:3` / `apple:gold` |
> | 出卡第 1 槽 | `role:np`，缺了 `["any"]` | `role:np` **锁 `np3`**，缺了 `["skip"]` |
> | 附带 | `support_profile.json`（EX/伪阶）、`team_profile.json` + 三张指纹 | `profile.json` + `np3_tpl.png`（金背景 np3 模板兜底） |
>
> ⇒ **`娄希三宝具` 那关本身仍算未跑**（`loop.count=3`、np 槽锁 np3 这两条这次没验）。

⚠️ 这 8 关的等价性仍是**弱证明**（模板用同一个 `fold=True` 从同一段录像生成），
用 `runner/fold_audit.py` 收紧过一半（**16/16 复现**、0 差异、余量最紧 0.32；
原 17/17，`终龙娘` 删除后少 3 份），
但**"录像里那一下本来就该点那个从者"只能靠真机证**。折错与选择本身错，
离线永远分不开。

### 入口 D：面边界分歧路径的真机旁证（建议搭车，别单独花 AP）

要构造"计划故意少一个回合"的场景，代价是这一场必然失败。

### 入口 E：`select_target.slots` 的 y 值顺手校（可选，**已不阻塞任何事**）

`y=420` 真机也点中了（日志「点从者槽 3」→「已关闭 1.000 → 0.115」），
只是比录像实际点击（y≈470–520）偏上 ~100px。下次顺手校即可。

### 入口 F：助战参照过期怎么办 —— **已改用「按从者选」（2026-11-14）**

**结论先说**：钉住"某一位好友的那一行"这件事本身就是错的。好友列表按
「登录顺序」排、随时间翻动，实测同一天里同一份参照失效两次，每次都
fail-closed 停在人工接管（AP 未扣，但流程必然中断）。用户 11-14 21:41 明确
点出这条：「隔超过一个小时的跑必然助战过期」。

现在参照可以按**从者**选，不再认好友名：

```bash
py -3.10 -X utf8 runner/save_support_ref.py --quest quests/大空洞 --row 1 --by servant
```

只要列表里还有**任意一位**好友挂着同一个从者就能命中，与登录顺序、好友是否
在线无关。礼装默认只作否决（`require_ce=False`），好友把礼装满破/换一张也不会
因此拒跑；要"同一套配置"才把它当硬门。

判据为什么是「从者名条」而不是立绘或名字（B 级实测，2026-11-14）：

| 判据 | 同从者·异好友 | 异从者·同一御主 |
|---|---|---|
| 御主名横幅 IoU/CC | 0.18 / 0.15 | **1.00 / 1.00** ← 只认好友，换人就废 |
| **从者名条 CCOEFF** | **0.862 ~ 0.954** | 0.226 ~ 0.484 |
| 立绘 CCOEFF | 0.64 ~ 0.82 | -0.20 |

立绘不能当主键：2026-09-21 标定过——同从者换灵基后立绘分掉到 0.61，而异从者
硬负样本能到 0.648，两者重叠。文字条没有这个问题（异从者上限 0.484）。
阈值取 `SUP_SERVANT_TH = 0.70`（两侧各留 0.16/0.22）。
窗口 `SUP_SERVANT_X = (370, 670)`、`SUP_SERVANT_DY = (120, 164)`，是网格搜出来的。
截断行（列表底部半截，实测 h=142 vs 完整 223）整行排除（`SUP_ATTR_MIN_H = 200`）。

旧行为仍在（`--by name`，不传就是它），旧参照文件（无 `mode` 字段）一行都不用改。

> **11-15 补一条重要的更正**：当天 13:44 那次「第 2 轮找不到助战」被归因成
> "一小时过期"，**其实不是**——离线把整页扫了一遍（20 帧 / 17 页）也找不到那位
> 好友，但真正的原因是**扫描漏行**：旧的 330px/300ms 每步重叠 0 行，一次跨 2 行
> 以上，中间那行整段被跳过；而且落点不对齐行距时顶行会被裁成"行中段"去比名字。
> 改成 500px/3000ms + `_grid_top_y0` 之后，同一个场景里那位好友在**第 4 页第 2 行**
> 被正常翻出来了（§4.11）。
> **所以"参照失效"这类现象要先排除扫描漏行，再怀疑登录顺序翻动。**

#### 11-15 21:05：把「同一套礼装」真正生效了（v2.0.1 之后的小补）

**起因**：连跑 3 次大空洞，日志每次都写 `助战匹配（按从者）：行1 从者分=1.000
头像=0.848 礼装=0.199`。用户问「礼装三次都是 0.19 是代表三次的奥伯龙都不是
同一个礼装？」

**查下来发现两件事**：

1. **0.19 是真的"礼装不同"**（不是测量坏了）。把参照里存的礼装模板和命中行
   的礼装裁下来并排比，是两张完全不同的卡面。原因是参照存在 11-14 21:55，
   当时那一行的御主名是「摸你傻」；现在列表里这位奥伯龙是「本堂绚乃」。
   `mode="servant"` **只认从者、不认人**，所以换个人也照样命中——礼装自然不同。
2. **更要命的是这个开关根本存不下来**：`save_support_ref()` 的 payload 里
   写死了 `"require_ce": False`，没有参数能覆盖它。也就是说**无论怎么存参照，
   礼装永远进不了 AND 门**（`mode="servant"` 走 `pick_servant_row`，只读这个标志）。
   名字模式（`--by name`）是另一条路，那边本来**无条件**校验礼装。

**改法（三处，全部有测试）**：

| 位置 | 改动 |
|---|---|
| `gui/battle_loop.py::save_support_ref` | 新增尾参 `require_ce=False`，写进内存参照 + `support_ref.json` |
| `gui/battle_loop.py::set_support_ref_require_ce(quest_dir, on)` | **只改写已落盘参照的标志位，不动任何模板**（用户改一个布尔值不该被迫再截一次图）|
| `gui/battle_loop.py::support_ref_require_ce(quest_dir)` | 读回该标志（没有参照/读不出来 → `None`）|
| `runner/save_support_ref.py` | 新增 `--require-ce` |
| `gui/app2.py` | 「保存参照行…」旁边加复选框「礼装必须一致」；切关时自动同步成该关现状（`_supp_ce_sync` 守卫防回写）|

**真机验收（B 级，2026-11-15 21:00）**：

```
用当前那一行重存：save_support_ref(img, row=1, mode="servant", require_ce=True)
  → 已保存助战参照[奥伯龙(礼装锁定)]；ce_png=[(62,182,3)]
自检：   按从者选助战：行1 从者分=1.000 → 命中 (1, 245, 1.0, 1.0, 1.0)
负样本： 把行1 的礼装区域换成旧参照那张 → 从者对上但礼装不符（行1）→ 不点击 → None
真跑：   --run 大空洞 --loops 1
        助战匹配（按从者）：行1 从者分=1.000 头像=0.988 **礼装=1.000** → 点击(700,325)
```

**口径**：现在有两种模式，别再混：

- `require_ce=False`（默认，历史行为）：礼装分**只记录**。按从者选时换个人也会中，
  日志里 `礼装=0.199` 属于正常记录，**不代表出错**。
- `require_ce=True`：礼装进 AND 门，**只有同一个人的同一套配置才放行**。
  代价是好友换了礼装/把礼装满破就会拒——那时重新点一次「保存参照行…」即可。

#### 11-15 21:30：打包态的「改值」配置迁移（v2.0.3）

**起因**：用户问「整体修改和发包都完成了吗、还有哪些依赖旧版本」。顺着这句
去核 HOME 侧配置，发现**助战滚动的修复在打包态根本没生效**：

```
HOME  gui/keymap.json →  support_scroll_down = [1100, 610, 1100, 280]   ← 330px
仓库  gui/keymap.json →  support_scroll_down = [1100, 780, 1100, 280]   ← 500px
HOME                      support_scroll_ms = 3000                       ← 新键，补上了
```

**根因**：`package/entry.py::migrate_config()` 的 `_merge_missing` **只补缺失的键、
绝不覆盖已有值**。这个策略本身是对的（坐标可能被用户重新标定过），但
`support_scroll_down/up` 这次是**同一批键换了取值**，于是：

- 坐标永远停在 330px；
- 而 v2.0.0 同时把 swipe 时长写成 3000ms；
- 两者组合 =「慢拖 330px」，实测几乎不滚动（330px/800ms 只走 94px，3000ms 更慢）；
- **日志一切正常**，只有真的需要翻很多页时才暴露 ⇒ 比修之前更糟。

**改法**：给"改取值"这类迁移单独一支一次性迁移。

| 位置 | 改动 |
|---|---|
| `gui/keymap.json` | 新增 `support_scroll_schema: 5` 作为标记 |
| `package/entry.py::migrate_scroll_calibration()` | 坐标**仍等于旧默认值** → 换成包内新值；**被改过** → 保留并只写 schema；已经是 v5 且坐标不是旧值 → 完全不碰文件；改前备份 `keymap.json.bak-<时间戳>` |
| `package/entry.py` 启动序列 | 在 `migrate_config()` **之后**调用，各自 try/except 不阻断启动 |

**踩到的第二个坑（二次修）**：`migrate_config()` 先跑，它把包内的
`support_scroll_schema=5` 当"缺失的新键"直接补进 HOME ⇒ schema 说已升级、
坐标却还是 330px（21:28 实测踩到，迁移函数直接 return 了）。所以判据改成
**看坐标本身**：`still_old = (down == 旧默认 and up == 旧默认)`，`schema>=5 且 not still_old`
才判"已完成"。

**真机/实机验收（B 级，2026-11-15 21:28）**：

```
迁移前 HOME:  down=[1100,610,1100,280]  schema=(无)
迁移日志:     滚动标定迁移（v5）：support_scroll_down [1100, 610, 1100, 280] → [1100, 780, 1100, 280]；
              support_scroll_up [1100, 280, 1100, 610] → [1100, 280, 1100, 780]；
              原文件备份为 keymap.json.bak-20261115_212825
迁移后 HOME:  down=[1100,780,1100,280]  up=[1100,280,1100,780]  ms=3000  schema=5
```

**测试**：`tests/test_entry_scroll_migration.py` 9 项（没改过→换值 / 改过→保留 /
schema 假填→仍要按坐标判 / 已升级→不碰文件 / 留备份 / 其它 loop 键不动 /
文件缺失不抛 / 包内 keymap 必须带 schema）。

---

#### 11-16 07:50：删除关卡留墓碑（v2.0.5）+ 关卡快照备份到 NAS

**起因（用户 m04919）**：用户在工具里删掉 `大空洞` 和空的 `杀冠亚兹拉尔`，
重启后**又都回来了**，于是问：

> 「为什么删掉的每次重启还会回来？那我之后怎么清理关卡？在工具里删掉一次不够
> 还要手动再去删除一次文件？」

判断完全正确，这不是"设计如此"，是**只做了一半**。

**根因（A 级读码）**：

| 环节 | 现状 | 结果 |
|---|---|---|
| `gui/quest_config.py:382 delete_quest()` | 只 `shutil.move` 到 `archive/quest-deleted/<名字>-<时间戳>` | 归档存在，但**没有任何"用户删过"的记录** |
| `package/entry.py:400 seed_data()` | 遍历包内清单，`dst` 不存在就写回 | 包内自带的关卡 ⇒ **删一次补一次** |

⇒ 只有"从来不在包里"的关卡（自己新建的）才删得掉。用户实测的两次归档
（`大空洞-20261116_002025`、`杀冠亚兹拉尔-20261116_002035`）都在，
**文件没丢，是"删"这个意图丢了**。

**改法：墓碑文件。** 删除时把"这关是用户删的"写下来，seed 时照单跳过。

| 位置 | 改动 |
|---|---|
| `gui/quest_config.py` | 新增 `deleted_file/load_deleted/_save_deleted/deleted_names/is_deleted/mark_deleted/unmark_deleted/restore_quest`；`delete_quest()` 在 `shutil.move` 之后 `mark_deleted(name, dst)`（硬删分支记 `archive=None`） |
| 墓碑位置 | `<quests>/../data/deleted_quests.json`（仓库根或 HOME 根下的 `data/`） |
| `package/entry.py` | 新增 `_deleted_quest_names()` / `_quest_of_rel()`；`seed_data()` 命中墓碑的关卡**整关跳过**，日志追加「，跳过已删关卡 N 个文件」 |
| GUI | `quest_del_btn` 旁新增「恢复」按钮 → `on_quest_restore()`：列出墓碑 → `restore_quest()` 搬回归档并清墓碑 |

**两个必须记住的实现细节**：

1. **墓碑要用真实 HOME 绝对路径读**：`seed_data()` 跑在 `patch_paths()`
   **之前**（`entry.py:752` vs `:777`），走 `_map_path()` 会读不到。
2. **墓碑坏了不能变哑巴**：`load_deleted()` 对"不存在 / JSON 损坏 / 形状不对"
   一律返回空表 —— 宁可退化成旧行为（补回来），也不要一关都不 seed。
   `restore_quest()` 的三种失败（无墓碑 / 目标已存在 / 归档被挪走）都明确报错
   **且不清墓碑**：猜错会把别人的关卡搬回来。

**验收（B 级）**：

```
tests/test_quest_tombstone.py ... 19 tests OK
seed 日志：seed 完成：补齐/修复 0 个文件，保留既有 0 个，跳过已删关卡 1 个文件（seed_version=1.27.3）
```

**打包态（v2.0.5 exe）真跑一遍墓碑**——离线测试只证明逻辑，frozen 下
`_map_path` / `HOME` 是另一套，必须实跑（B 级 2026-11-16 08:08）：

```
① 删掉 HOME 里 狂冠海叔/waves.json，并写墓碑 data/deleted_quests.json
   → seed 完成：补齐/修复 0 个文件，保留既有 412 个，跳过已删关卡 7 个文件
   （那个 waves.json **没有**被补回来）
② 删掉墓碑，再启动
   → seed 完成：补齐/修复 1 个文件，保留既有 418 个
   → waves.json 回来，sha256 与删除前一致：84da29f7…adb70
```

⇒ "删了不回来 / 清墓碑就回来"这条在**打包态**成立，不是只在单测里成立。

⚠️ **墓碑是 2.0.5 才有的**：用户在这之前删掉的 `大空洞` 没有墓碑记录，
所以 2.0.5 首次启动把它从包内补回来了（日志：`补齐/修复 13 个文件`）——
这不是 bug，是"历史删除没有留痕"。要它继续消失，写一条墓碑即可：

```bash
py -3.10 -X utf8 -c "import sys; sys.path[:0]=['gui']; import quest_config as QC; QC.mark_deleted('大空洞')"     # HOME 下执行；或者在 GUI 里再删一次（这次会留墓碑）
```

**顺带两件**：

- `quests/弓冠借提妈/` **进仓库**（用户 m04980「1带，包括弓冠」）—— 此前"只存在
  HOME、不进仓库"的规矩作废。仓库侧与 HOME 侧同内容 14 个文件；
  连带 `fold_audit` 8 → 10 份模板、带 legacy `plan.json` 的关卡 8 → 9。
- `runner/backup_quests.py`：**关卡/模板快照 → NAS**（用户 m04980「路径在 nas 的
  emu 项目下面就行」），默认 `<nas-backup-dir>/Emu-Script-quests-<ts>.zip`。
  一次打两侧（`repo/quests` + `home/quests` + 两侧 `skills` + 四个标定配置 +
  `MANIFEST.txt`）。**为什么 HOME 侧也要**：最贵的是真机标定产物
  （`support_ref.json` 的助战模板、`team_profile`+槽位图、`quest.json` 的
  `np_template`、`record_store` 段库），这些只长在 exe 旁，仓库里那份只是
  "某次打包时的快照"。
  安全约束：只读源只写目标、先写 `.part` 再 `os.replace`、`testzip()` 校验、
  目标不可写返回码 2（不静默跳过）。

```
首次真实快照（B 级 2026-11-16 07:54）：252 个文件 / 4.0 MB，testzip 通过
  home/quests 8 关（用户先删掉的 大空洞 不在）
  repo/quests 9 关
```

用法：`py -3.10 -X utf8 runner/backup_quests.py [--dry-run] [--keep 10] [--dest …]`。

**没有做（有意）**：备份**不会自动跑**。定时备份属于计划任务，等用户明确要求再做；
现在是一次人工命令 + `--keep` 剪枝。

---

#### 11-16 23:10：羁绊面板的**第三种**样式（弓冠关，C16）

用户说「弓提妈跑了几次，没问题」，但日志里**有一场是真失败的**：
`runner/out/gui_log_20261116_152422.txt` 15:24–15:57 那轮 6 场里 5 场 rc=0，
**第 6 场 rc=6**：

```
15:53:26  出卡 np2+np3+green-k（第 1 回合）
15:54:49  出卡 np1+red+red（第 2 回合）
15:55:24  羁绊等级提升面板（点击任意处继续）→ 点击 (800,450)
15:57:56  等待 ('command',) 超时；最后阶段=other
15:57:56  [reason] card_stop → rc=6（出卡停止）
```

现场帧 `loop_20261116_152452/battle_06/_poll_seq_11.png`：**战斗其实打赢了**，
画面是「结果」页上压着一张全屏金色「牵绊等级提升」大字横幅（提亚马特 牵绊
LV.5→6、圣晶石 3 个、从者币 ×5），底部「请点击游戏界面」。

**根因**：这是 bond_up 的**第三种样式**（前两种是月光关金色横幅、诺亚关黑面板
标题带）。旧的两个模板对这一帧分别只有 **0.5456** 和更低（阈值 0.60）⇒ `classify`
判 `other` ⇒ 演出后 `_wait(command)` 一直等不到 command ⇒ 190s 后
`after_cards_timeout`。注意 15:55:24 **确实点了一次**（那一拍侥幸判对过），
但面板没消失、后续每拍都判 `other`，于是再也没有第二下。

**修法**：加第三通道 `anchors/bond_up_banner2.png`（该帧文字带 `(600,95)-(1560,305)`，
只取六个大字、避开两侧立绘）+ `bond_up_banner2_region = (300,60,1600,320)`，
`_bond_up_score()` 改成遍历 `_BOND_UP_CHANNELS` 三通道取最大。

**分离度（B 级，201 帧 = 三个 `loop_*` 帧包全部 battle 帧）**：

```
本样式面板帧 13 帧 …… 全部 1.000
其余 188 帧最高 ……… 0.166（第二名 select_target 0.166）
⇒ 沿用 bond_up_tpl_score = 0.60，余量 0.43
```

回归：`tests/fixtures/bond_up_archer_live.png`（该帧）+ 新测试
`test_archer_bond_frame_classified_bond_up`；分离度测试的三个正例、五个负例全绿。
`cv.json` 的 `bond_up` 加了第三个 element（`banner_big`），
`docs/THRESHOLDS.md` 已用 `runner/threshold_ledger.py --write` 重生成。

⚠️ **没有实机复验**：这次是"离线帧能判对"，不等于"下一次多从者同时羁绊升级
时能连点掉多张面板"。真正验证要等下一次同场景（≥3 个从者同时升羁绊）。

---

#### 11-16 23:36：墓碑写不进去 —— `data` 没在映射前缀里（v2.0.6 附带修复）

v2.0.5 发出去以后，用户 15:24:33 用 GUI 删了「大空洞」。第二天（23:33）v2.0.6 首次启动
却报 `seed 完成：补齐/修复 14 个文件，保留既有 406 个` —— **13 个是 `quests/大空洞/*`**，
关卡又回来了。查证：

- `HOME/archive/quest-deleted/大空洞-20261116_152433` 确实存在（删除动作本身成功）；
- `HOME/data/` 里**只有 `.seed.json`**，没有 `deleted_quests.json`；
- 日志第 2 行是 `就绪：Emu-Script v2.0.5` ⇒ 是带墓碑代码的那一版删的。

根因（坑 #46）：墓碑路径经 `os.path.normpath(os.path.join(root, "..", "data", …))`
算出来是 `<HOME>/data/deleted_quests.json`，但在**冻结态**里 `QC.QUEST_ROOT` 是
`<_MEIPASS>/quests`，`..` 一步之后 top 段变成 `data`；而 `entry.MAP_PREFIXES` 只有
`quests/skills/runner/work/archive/anchors/gui` ⇒ `data` 不映射 ⇒ 文件写进
`_MEIPASS/data/`，进程退出随临时目录一起消失。`archive` 之所以没事，是因为它自己
就是前缀（`quests/../archive` 的 top 段仍是 `archive`）。

修法：`MAP_PREFIXES` 加 `"data"`。回归放在 `tests/test_path_map.py` 的**冻结态子进程**
里新增场景 E（删关卡 → 墓碑必须落 `HOME/data`、BUNDLE 侧不得出现、`archive_path` 要有），
并保留反向对照：把 `data` 从前缀里去掉，该场景立刻红
（`CHILD_FAIL: 墓碑没落到 HOME/data：…\dist\data\deleted_quests.json`）。

打包态佐证（B 级）：v2.0.6 启动日志的映射行变成
`（前缀 quests,skills,runner,work,archive,anchors,gui,data）`。
**未做的验证**：没有再用 GUI 真删一次复验（要靠人点）；该确认留给下一次删除动作。


#### 11-18 21:48：助战下拉"比两格多一点" —— 四件事叠在一起（v2.0.7）

用户报（m00001 原话）：

> 「今天在emu脚本工具发现一个小bug，助战往下拉的距离，似乎不是正好两格，而是比
> 两格稍微多一点，这导致在拉到助战栏超过一半的时候，第一栏的上面就已经被遮住了，
> 导致，第一栏和第三栏都无法正确识别。你跑一下实机截图看看。」

判断方向完全正确：确实是"比两格多一点"，而且是**累积**的。但顺着实机复现摸下去，
"第一栏认不出"和"第三栏认不出"是**两个不同的 bug**，再加两处连带伤害。

**① 下拉超滑（用户报的那一条）**

`input swipe` 在 `support_scroll_ms=3000` 下，位移与拖动像素**近 1:1 但恒有 +3~8px
正偏差**。逐档标定（每轮回顶再单步，B 级）：

| 拖动像素 | 实测位移 |
|---|---|
| 500 | 503~508 |
| 495 | 495~498 |
| 490 | 492 |
| 480 | 484 |
| 470 | 473 |

连滑 12 步实测 −501~−508，均值 **−505.0 = 2.020 行**（`ROW_GAP=250`）⇒ 12 步累积
**60px**，首行真实 y0 从 245 一路漂到 185。`ROW_GAP` 的注释其实早就写着"实测 500px
拖动 = 504~508px 位移 = 2.02 行"——**bug 写在注释里，只是没人把它和门槛联系起来**。

修法：新增 `SUP_SCROLL_LEAD_PX = 495`；keymap `support_scroll_down`
`[1100,780,1100,285]`、`support_scroll_up` `[1100,285,1100,780]`（**互为逆操作**，
初版把 up 写成 `[1100,280,1100,775]` 被 `test_up_is_down_reversed` 当场抓住）、
`support_scroll_schema` 5→6；`package/entry.py` 加 v5→v6 迁移，`still_old` 判据
扩成 `_SCROLL_OLD_SETS`（v4 + v5 两组旧默认值），用户自标定的坐标仍不动。

实测 495：8 步首行 y0 = 245,248,248,249,248,246,245,248 全「完整」；20 步仍在
245~252 不漂；真机 14 步极差 **6px**（旧值 60px）。

**测量方法上的坑（值得记）**：行几何以 `ROW_GAP=250` 严格周期重复，所以"整帧相位
相关""1D 投影互相关""整条行带模板匹配"**都只能给出模 250 的余数**（实测 6~8px），
或直接命中错行（周期性 0.99 假匹配）。必须用「同一行的名字文字块 + 候选峰逐个复核」
才能拿到真实位移。

**② 名字窗上半截被页头盖住（"第一栏上面被遮住"的直接机制）**

页头（顶栏图标 + 职阶/情报按钮 + 「从新到旧」排序条）是**绝对坐标固定**的覆盖层，
底边用相邻帧「同 y 逐行差」实测在 **y≈221**（y=120..216 全 >15、y=220 是 20.6、
y≥224 骤降到 4~5）。列表却可以停在任意相位 ⇒ 顶行 y0<232 时 `SUP_NAME_DY=(12,52)`
的窗上半截被页头像素替换，`_name_score` 从 0.98 **断崖掉到 0.000**。

修法：新增 `_name_head_cut(img,y0,kind)` + `_name_banner_crop(..., cut=)`，**参照侧
同步切同样行数**（同 `_ce_score_visible` 的 `want[:vis]` 范式）；`SUP_NAME_CUT_MIN_H=12`
兜住"裁完太薄"（`support_live2.png` cut=35 只剩 5px → 退回整窗）。OCR 复核处也同步
裁，否则 `support_ocr=on` 时残缺名字会把**正确**命中否决。

实测：原窗 0.000~0.666 的 7 对跨页帧全部救回 **0.905~0.969**（全过双门 0.82/0.86）；
cut=0 的帧两法**逐位相同**（零回归）。阈值定档：20 会挡掉 `sweep` 最后两帧
（cut 21/23）→ 降到 12；页头底边用现成 `SUP_SCAN_TOP=220` 就够（222/224 只多
0.02~0.03，无一对"因 220 掉门而不因 222 掉门"），**不新增常量**。

**③ 底栏整行丢失（"第三栏无法识别"）—— 和滚动完全无关**

稳定相位下屏底那条行带恒为 **139~142px**，正骑在 `ROW_MIN_H=140` 上抖：
`fixchk_495_20` 21 帧里**丢 14 帧**、`fixchk_495` 9 帧里丢 5 帧。140→120 后两组
各丢 **0 帧**；用 120 重算 44 个 fixture 的 `_is_support_screen`（含 AP 弹窗/战利品
守门）**变化 0 帧**。降到 100 会多 3 帧噪声（`quest_panel_live.png` 冒出 `(785,887)`）。

**④ 礼装采集被画面底部固定条污染**

相邻帧同 y 逐行差：**y≥888 恒为 0.00~0.1**（y=884 差 12~23、y=886 差 5~10）
⇒ 画面 `[888,900)` 是与列表内容**无关**的固定覆盖条。底行 y0=737 的 grand 槽2
绝对区间 843..899，含 **11 行**固定条，模板分只有 **0.359**；裁到 888 后 **0.851**
过门（`ce_slot2.png` 目视：右侧 1/4 是青色半透明横条，与礼装立绘完全不同）。
新增 `SUP_BOTTOM_SAFE = 888`，`_ce_crops` 完整性判据改用 `min(shape[0], SUP_BOTTOM_SAFE)`。
**只改参照采集侧**：目标侧砍到 888 实测变化 0 条（反向对照）。
跨页基准里「礼装 #2 差一点点」的 3 对全部转正（0.757→0.966、0.801→0.963、0.847→0.930）。

**⑤ `_row_kind` 小窗漏判不再直接杀行**

`SUP_CE_LABEL_REGION=(270,4,395,50)` 在某些帧里根本没盖住礼装标签，分数只有
**0.068~0.374**；而命中时是 **0.88~0.99**，中间几乎是空的（不是"卡门限抖"，是
"那里什么都没有"）。而 `_scan_support_page` 见 kind 与参照不一致就 `continue`，
**单独就能把整行打死**。改为按参照口径重算一次名字窗，过双门才采纳并继续
（日志「以参照口径继续（`_row_kind` 小窗漏判）」），否则才打原来的「布局不同，跳过」。

**验证**

- 端到端跨页基准（40 对真实帧，源帧底行存参照 → 扫下一帧）：**15/40 (38%) →
  37/40 (92%)**。剩余 3 个**不是本轮 bug**：两对是"同一御主名的两个不同助战槽"
  （`p10.png` 第 2/3 行名字窗**逐像素完全相同**，`np.array_equal=True, maxdiff=0`
  ——真实世界里同名好友可以有多个助战槽，纯名字判据必然打满，只能靠从者/礼装区分），
  一对是那帧列表刷新、参照行已不在本页（基准期望本身失效）。
- 离线全量：`py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"`
  ⇒ **1182 全绿（skip=1）**。★不加 `-X utf8` 会有 2 个与本次无关的失败
  （`test_python_version.test_utf8_mode_enabled`、`test_path_map.test_regression_actually_catches_the_bug`）。
- 真机终验（LDPlayer14 / emulator-5554 / 1600x900，改后代码 + 改后 keymap，
  22 次上滑回顶后连滑）：首行 y0 = 248,249,248,248,249,249,248,248,249,246,245,245,
  245,243（极差 **6px**）、**每页 3 栏齐全 14/14**、**跨页命中 14/14**
  （IoU 0.829~1.000）。
- 打包态 v2.0.7 启动（B 级）：`滚动标定迁移（v6）：support_scroll_down
  [1100, 780, 1100, 280] → [1100, 780, 1100, 285]` + `.bak-20261118_214840`，
  日志 `就绪：Emu-Script v2.0.7`，`BOOT ok → 进入 GUI`。

**未验证边界**

- **495 只在 `support_scroll_ms=3000` 下成立**。惯性与时长绑定，换时长必须重标定。
  （旧文档第 38 条「拖动像素数不是可控变量」只在 330px/300ms 快拖下成立，
  已在 `runner/version.py`、`_drag_support_rail` docstring 与 keymap note 三处更正。）
- `support_live2.png` 那种 cut=35、只剩 5px 的帧走"退回整窗"兜底后**仍认不出**，
  疑为列表刷新瞬态，未单独处理。
- 真机终验只滑了 **14 步**（一页 3 栏），**没跑满一整轮 `_support_select`**
  （含"到底判据 → 刷新 → 回顶重扫"那条路径）。这条留给下一次实跑。
- 测试文件 `test_support_scroll_grid.py` 的 `if __name__ == "__main__": unittest.main()`
  还在文件中间（`:326` 附近，后面两个类跑不到）——**必须用 `-m unittest`**，
  这个坑本次又踩了一次。

#### 附：仍然按名字的旧流程（只在需要"就借那一个人"时用）

好友列表按「登录顺序」排、随时间翻动，参照随时可能失效。失效的表现是
`助战目标未找到（遍历 10 个职阶页签 + 刷新 3 轮，未盲点）→ 停止（人工接管）`，
**此时 AP 未扣**。做法：

1. 把游戏停在**助战选择**界面，切到对应职阶页签（大空洞是 EX/`身披角色者`）；
2. `py -3.10 -X utf8 runner/save_support_ref.py --quest quests/大空洞 --row 1`
   （或 GUI 的「保存参照行…」）。脚本当场 adb 截一张、存盘、再用同一张图
   自检，末尾会打 `自检：命中 第 1 行 y=245 1.000 0.990 1.000`；
   `--check` 只验不写，`--png PATH` 用现成截图；
3. 想确认"现在这份还能不能用"：加 `--check`。返回 1 = 参照认不回指定的行。

⚠️ 存参照时**先把列表滚到顶部**：点页签不会重置滚动位置（按页签记忆），
否则"第 1 行"指的是当前滚动位置的第一行，脚本下次从头扫就跟不上。

---

## 6. 坑表（明天的你会想提前知道）

| # | 坑 |
|---|---|
| 1 | `--record-frames` 相对路径**按 cwd 解析**，不拼 `--outdir`（`a10c534` 修的） |
| 2 | `PlanRunner.__init__` 会对 `outdir` 做 `unique_dir()`，同秒冲突改名 `_2` |
| 3 | `cv2.resize` 放大帧会把细笔画拉粗（HUD 的「1」只有 7px 宽）→ `sx>1.0` 时先缩回基准 |
| 4 | `json.dump` 重写 `cv.json` 会打散手写风格（+15 变 +96/-25）→ 用文本编辑插入 |
| 5 | `record_to_atoms.extract_segment` 返回 **3 元组** `(atoms, info, segment)` |
| 6 | 御主服装不对会让 `master:3` 变换人面板（相位 `other`），**这一场会白花 7 AP** |
| 7 | 帧包采样撞不上 `target_select`（只存在几百毫秒） |
| 8 | 探针计划别走 `PlanRunner.run()`（会白等 result 90s×3） |
| 9 | `live=True` 的 `run()` 跑完序列会去等 300s 结算 → 只验控制流的离线测试用 `live=False` |
| 10 | **`LoopThread` 只吃 `"sequence"`，IR 的键是 `"atoms"`** → 见 §3.5，接 GUI 前必须先改 |
| 11 | `set_slot_chain` 单档要**保留原写法**，否则"打开→不改→保存"产生假 diff |
| 12 | DSL 的 `note` 里别写中文引号 `"`（JSON 里要转义），用 `「」` |
| 13 | 复核 fold 时**配对不能按文件名排序**：`终龙娘90++借杀狐` 的 `zl_s1b` 字母序排在 `zl_s2` 前，真实配对要查 `battle.dsl.json` 的 `turns[].skills` |
| 14 | 独立复核 fold 必须**也做同技能连点合并**（`SKILL_DUP_MS`），否则原子序号整体错位，看着像 4 处差异其实全是自己的错 |
| 15 | 余量判据要**逐点**比（每点自己的 `gap` vs 自己的 `prev_gap`），拿全局 max 比全局 min 会假红 |
| 16 | `on_run` 里**先存再编译内存对象**，不要 `run_plan()` 回头读磁盘：用户选「保存半成品」后，磁盘上是坏的、内存里是好的，读磁盘必失败 |
| 17 | GUI 测试里装配窗口必须**显式 `QMainWindow.__init__(w)`**：只用 `__new__` 跳过 `MainWindow.__init__`（它起 poller）可以，但子对象 `QDialog(parent=w)` 会抛 libshiboken 基类未初始化 |
| 18 | 写 GUI 测试**绝不**让 `w.quest_dir` 指向仓库里的关卡：一次探测就把 `quests/大空洞/battle.dsl.json` 写成了 `dsl_version=99`（已 `git checkout` 复原）。一律先 `copytree` 到临时目录 |
| 19 | **助战好友列表按「登录顺序」排、随时间翻动**，参照随时失效（11-14 一天内失效两次）。失效时脚本 fail-closed 停在人工接管、**不盲点、不扣 AP**；重存用 `runner/save_support_ref.py` |
| 20 | 点职阶页签**不会**把列表滚回顶部（滚动位置按页签记忆）。存参照前必须手动滚到顶，否则"第 1 行"是滚动位置的第一行，脚本下次从头扫就对不上 |
| 21 | **队伍指纹别把助战位（槽位 2）钉死**：换一个助战必然判不一致，用户只会无脑重存。用 `team_guard.py --ignore 2`；助战该由 `support_ref.json` 去认 |
| 22 | GUI 写盘缩进必须与仓库一致（`INDENT = 1`）。用 2 的话点一次保存/播放就整文件重写，`git diff` 变几百行格式噪声，真改动（`loop.apple`）被埋掉 |
| 23 | `_scan_support_page` 会跳过「冠位行 ↔ 普通行」布局不符的行并打日志；自检壳必须给 `log_cb`，否则 `AttributeError: 'BattleLoop' object has no attribute 'log_cb'` |
| 24 | 打包 spec 的 `DATA_FILES` 用 `os.path.dirname(rel)` 当 DEST_DIR：仓库**根上**的文件（`cv.json`）得到空串，PyInstaller 6.22.3 直接 `ERROR: Invalid (SRC, DEST_DIR) tuple` 导致构建必失败。改成 `os.path.dirname(rel) or "."` |
| 25 | **连续出击流程没有队伍确认页**：弹窗原话「在助战选择之后，使用前次关卡的编队，继续开始战斗」，选完助战直接 loading 进战斗。旧 `_team_start` 无条件拿"队伍确认页三格立绘"去比指纹，拿到的是战斗画面 → 三格 NCC 恒为负 → **每次二连打都拒绝开战**（run5/run8，rc=6）。修法：`_wait_team_or_battle()` 先判"战斗相位 vs 队伍页"，战斗相位就跳过守卫与『开始任务』 |
| 26 | `runner/out/**` 是**自己会删自己的**：`_prune_runs` 按 `PRUNE_KEEP_RUNS=15` / 1.5GB 对 `^(plan|loop|verify|smoke|battle|_gui)_\d{8}_\d{6}` 目录 `shutil.rmtree`。而 `Adb` 的工作目录就在运行目录底下（`<outdir>/_adb_loop`）→ 跑到一半目录被删，`open(outfile,"wb")` 抛 `FileNotFoundError(2, 'No such file or directory')`（rc=99，run6）。`%r` 不带文件名，现场完全看不出路径。`Adb._run` 现在每次调用前补建目录 |
| 27 | 真机跑 GUI 会**改仓库文件**：`on_run` → `_save_dsl()` 把 `loop.count` 写成 GUI 里的值（跑 2 连就把仓库写成 `count: 2`），导致 `test_dsl*` / `test_plan_equivalence` 一批失败。**跑前记下、跑后 `git checkout --`** |
| 28 | adb `screencap` 会以 `rc=143`（被信号收掉）返回但**PNG 是完整的**（实测 len=1,919,798）。旧判据 `rc != 0` 直接判失败，每跑一段白等一个轮询周期。现在改判"数据以 PNG IEND 结尾即接受" |
| 29 | **打包只打 `quests/` 不够**：DSL 模板在**工程根 `skills/`**（`runner/templates.py` 的 `DEFAULT_DIRS`），不在关卡目录下。`skills` 必须同时出现在 `emu_portable.spec` 的 `DATA_DIRS`、`gen_manifest.py` 的 `DATA_DIRS`、`entry.py` 的 `SEED_DIRS` 与 `MAP_PREFIXES` **四处**，少一处就是"exe 能启动、一跑就 `dsl_unknown_skill`" |
| 30 | **数据白名单有两份手工重复的**（spec 与 gen_manifest），而 `seed_data()` 只认 `assets_manifest.json`。只改 spec 不改 gen_manifest = 包里有、清单里没有、exe 旁永远不出现。`tests/test_package_lists.py` 现在断言两份**完全相等** |
| 31 | **`seed_data()` 会永久冻结程序配置**：判据是"已存在且哈希≠包内 → 用户改过 → 不覆盖"，于是 `gui/keymap.json` 停在首 seed 版本（30 键 vs 仓库 57 键）→ 缺 `master_skills` 时御主技能直接 `rc=6`，缺 `select_target` 时换人/选敌全废。程序配置走 `migrate_config()`（只补缺失键 + 备份），别指望 seed |

---
| 32 | 打包时若上一次的 exe 还在跑，`build_exe.bat` 复制产物会报 `The process cannot access the file because it is being used by another process.` → `*** BUILD FAILED ***`。先 `taskkill //F //IM Emu-Script-v1.28.2-portable.exe` 再构建 |
| 33 | **别把"某一位好友"当助战参照的主键**：列表按登录顺序排、随时翻动，实测一天失效两次。改用「从者名条」做键（`--by servant`），礼装作可选 AND 门。立绘不能当主键（同从者换灵基 0.61 与硬负样本 0.648 重叠） |
| 34 | 按属性选行时必须**排除截断行**：列表底部半截行（h=142，完整行 223）名条/立绘都不全，分数被拉低到 0.12 —— 但它是"看起来分数低"，不是"人不对"，混进候选会让失败原因变得无法解释 |
| 35 | **「从者」这一行在行内的纵向位置不固定**：有御主留言的行比没留言的低约 17px（实测 0.104 → 位移搜索 0.939）。凡是按"行顶 + 固定 dy"取行内文字的判据都要带纵向位移搜索——御主名横幅早就有（`_name_score`），从者名条一开始漏了 |
| 36 | **测试里用 `__new__` 造 `BattleLoop` 壳时必须给 `support_cfg`**：`_row_bands` 会读它，缺了抛 `AttributeError`，而 `_is_support_screen` 又把 `_row_bands` 包在 `except Exception: bands=[]` 里 ⇒ **静默变成"不是助战页"**，测出来的失败点离真因很远（2026-11-14 踩了一次，以为签名不匹配，实际是壳缺字段） |
| 37 | **出卡后的"终态"必须过结构复核，不能单帧说了算**：弓冠戴冠战的宝具演出/亮金背景会让 `classify` 落 `result`（实测该帧 `bright_frac=0.608`、`victory=0.140`、`banner=0.112`，阈值 0.75/0.6 全不中）。`play_cards` 的"确认离开选卡界面"循环里原来写着 `if ph4 in ("result","defeat"): return True, ph4`，**没过 `_terminal_confirmed`** ⇒ 第 2 回合出卡后 2 秒就 `rc=0 战斗提前结束`（boss 还剩 164 万血），用户看到的是"第一回合执行完就结束了"。修法 C15：strict 结构复核先过，没命中记 `soft_term` 继续等，循环结束再用宽松双静止兜底（白色报酬页没结构，这条老路径必须留） |
| 38 | **助战下拉距离必须按行距校准，否则中间行整段被跳过**（11-15 用户现场指出）。旧的 `[1100,610,1100,280]`（330px/300ms）实测**每步重叠 0 行**——一次跨 2 行以上，扫描器只能看到隔行的行。改 `[1100,780,1100,280]`（500px = `2 × ROW_GAP`）+ `support_scroll_ms = 3000`，实测前 6 步**每步重叠 1 行**、位移 501~510px。**`input swipe` 的位移由系统 VelocityTracker 决定，拖动像素数不是可控变量**（同一组坐标快拖 461px / 慢拖 94px），别再试图用滑动量凑位移 |
| 39 | **`_row_bands` 的 220 起扫会截断顶行，且不能下移**。落点不可能总在行距（250）整数倍上 ⇒ 顶行常被截成 `(220, y1)`，`_name_banner_crop` 拿 `220+12..220+52` 裁到的是**行中段**，分数暴跌（实测同一行 0.431→0.967）。用 `bands[1][0] - ROW_GAP` 反推真实 y0（`_grid_top_y0`），**只用于裁剪/打分/点击位**，`_row_bands` 的返回值一个字符都别动——下移到 100 会让 `quest_panel_live.png` 从 `[]` 变成 `[(157,297)]`，地图面板将被误判成助战列表 |
| 40 | **`_crop_box` 撞到屏幕边界会静默截断模板**：底行 grand 三段 `y0+166..y0+220` 在 900 高的屏上出界 ⇒ 截断模板(49 行)配完整礼装(56 行) 只有 0.772 < 0.85 门限 ⇒ **存底行当参照后永远命中不了**。采集侧越界一律记 None（扫描侧 `want is None` 本就弃权），别拿被污染的模板去拒人 |
| 41 | **`ActionDialog` 里有三处"友好的静默改数据"，全都必须禁**：`QSpinBox.setValue(9)` 被夹到 3（等于打开就没收证据）、缺必填字段给占位 1（保存时把真报错消掉）、`QListWidget` 只列合法相位（文件里写 `["cmd"]` 打开就消失，真错要到真机 `wait_phase_timeout` 才暴露）。规矩：**编辑器的职责是如实显示与拦阻，不是替用户治好** |
| 42 | **模板文件是混合行尾的**：工程根 `skills/t1_luoxi_skill1.json` 是 LF 且**无**末尾换行，`quests/*/skills/*.json` 是 CRLF 且**有**末尾换行。`dsl_templates.save()` 必须按原文件写法写回，否则"打开→保存"就在 git 里造出整文件 diff（坑 22 的同族） |
| 43 | **`migrate_config()` 只补键、不改值 —— 所以"改取值"的配置永远到不了 HOME**。v2.0.0 把 `support_scroll_down/up` 从 330px 改成 500px（同一批键换值），`_merge_missing` 必然跳过（它只填 `dst` 里**没有**的键），于是 HOME 一直用 330px；而同版本把 swipe 时长写成 3000ms ⇒ 打包态变成「慢拖 330px」，**几乎不滚动、日志一切正常**，比修之前更糟。规矩：凡是要改**已有键的取值**，必须单独写一支带 schema 标记的一次性迁移（`entry.migrate_scroll_calibration()` + 包内 `support_scroll_schema: 5`），并且**判据要能区分"用户自己标定过"**（坐标等于旧默认值才覆盖，否则保留并只写 schema） |
| 44 | **发行包 ≠ 仓库："包里带什么"和"用户删了什么"是两套状态，而 seed 只认前者**。`seed_data()` 的判据是"HOME 里有没有这个文件"，于是**包内自带的关卡删一次补一次**（用户实测：删掉的 `大空洞` 重启又回来了，`archive/quest-deleted/` 里那份归档还在）。修法是给删除动作留**墓碑**（`data/deleted_quests.json`），seed 时整关跳过。连带教训：① 墓碑必须在 `patch_paths()` **之前**用真实 HOME 路径读（seed 早于映射）；② 墓碑损坏要**退化成旧行为**而不是一关都不补；③ `restore_quest()` 只认墓碑里记的 `archive_path`，**别扫全盘找同名目录**（会搬回错的关卡） |
| 45 | **同一个 UI 面板会有第三种长相，模板阈值只能靠"多采一版"兜住**。羁绊等级提升面板已知三样式：月光关金色横幅（0.071 vs 无面板）、诺亚关黑面板标题带（0.292 失效→补标题带）、弓冠关"金色大字压在结果页上"（旧两模板 0.5456 < 0.60 → 判 `other` → `after_cards_timeout` rc=6 停循环，而战斗其实打赢了）。**别急着调低阈值**：真正的判据是"再采一版模板，然后拿**成批帧**测分离度"（这次 201 帧：正例 13 帧全 1.000、负例最高 0.166）。另外 `_bond_up_score` 的 `cfg = _cfg_for(img, cfg)` 原来写在 docstring 上面，等于那段说明**根本不是 docstring**——改多通道时顺手挪正 |
| 46 | **`quests/../data` 这一步会走出映射前缀**：墓碑路径是 `normpath(<quests>/../data/deleted_quests.json)`，`..` 之后 top 段变成 `data`，而 `entry.MAP_PREFIXES` 里没有 `data` ⇒ 冻结态不映射 ⇒ **墓碑被写进 `_MEIPASS/data/`，退出即随临时目录消失**。现场（v2.0.5，15:24:33）GUI 删「大空洞」：归档正常落在 `HOME/archive/quest-deleted/大空洞-20261116_152433`（`archive` 在名单里所以没事），可 `HOME/data/` 里没有墓碑 → 下一次启动 seed 又把 13 个文件补回来，用户看到的就是"墓碑明明做了却还是复活"。修法：`MAP_PREFIXES` 加 `data`；回归挂在 `tests/test_path_map.py` 的冻结态子进程里（场景 E：删关卡 → 墓碑必须落 HOME/data、且 BUNDLE 侧不得出现），并保留那条**反向对照**（去掉 `data` 前缀即变红） |

## 7. 环境与铁律（照旧，压缩版）

- **Python 3.10 only**：`py -3.10 -X utf8 ...`（系统 `python` 是 3.14）。
- 模拟器 LDPlayer `emulator-5554`、**1600x900**；adb `<platform-tools>/adb.exe`。
  截图必须 `adb exec-out screencap -p > 文件`（该 ROM 不吃 `adb shell screencap -p`）。
- **绝不消耗圣晶石**；金苹果可用。**AP 在开战时扣**（大空洞 7 AP，冠位 40 AP）。
- **fail-closed**：判不准就不点、不猜；新失败路径先在 `runner/reasons.py` 登记 code。
- **测试数只能增不能减**（618 → 648 → 662 → 676 → 687 → 705 → 708 → 719 → 722 → 726 → 769 → 861 → 878 → 887 → 920 → 939 → 942 → 961 → 969 → 974 → 1103 → 1130 → 1151 → **1180**）；
  改 `cv.json` 必须重生成 `docs/THRESHOLDS.md`
  （`py -3.10 -X utf8 runner/threshold_ledger.py --write`）。
- **取证纪律**（AGENTS.md v1.3）：静态读码 = A 级，本机实跑 = B 级，**A 不能当 B 写**；
  技术交付件要标级别，结尾要有「未验证边界」小节。
- 开跑前自检：

```bash
cd "<repo>"
<platform-tools>/adb.exe devices
py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"   # 期望 1180 全绿（约 4 分钟）
py -3.10 -X utf8 runner/plan_equivalence.py "quests/*"          # 期望 9 关 0 关不一致
py -3.10 -X utf8 runner/fold_audit.py --quiet                    # 期望 16/16 复现
py -3.10 -X utf8 -m unittest tests.test_dsl_model                # GUI 数据层 43 项
py -3.10 -X utf8 runner/save_support_ref.py --quest quests/大空洞 --row 1 --check --png <助战页截图>  # 参照还认不认得出
```

---

## 8. 开口第一句可以这么说

> "11-15 一天推完了两件大事，版本号升到 **v2.0.0**：
> ① **改技能/选敌/换人/取消/等待/重读不用再手写 JSON 了**——新增模板编辑器
> （`ActionDialog` 表格编七种动作）、模板管理（CRUD + 显示被哪些关卡引用 +
> 另存为）、回合级五字段编辑入口（`TurnActionsDialog`），状态行还会告诉你
> 本回合有几个动作（语义/技能原子/出卡分开算）。974 → **1130 全绿**。
> ② **助战列表下拉按行距校准**（用户现场指出的"下拉超过两个名字栏宽度、
> 某栏被半遮挡"）：330px/300ms 实测每步重叠 **0 行**（中间行整段被跳过），
> 改 500px/3000ms 后每步重叠 1 行；顺带修了两个真 bug——顶行被扫描起点截断
> 后裁到"行中段"（同一行名字分 0.431→0.967）、底行礼装槽被屏幕边缘截断
> （存底行参照后永远命中不了）。弓冠连打 **2 轮 rc=0**，第 2 轮的助战在第 4 页
> 第 2 行，正是旧参数会漏掉的那一个。
> **接下来**：其余 8 关的 DSL 真机首跑（§5 入口 C），先跑最便宜的
> `月光学姐杀狐2T`。"

---

## 9. 未验证边界（照 AGENTS.md v1.3 的要求）

> ★ 2026-11-15 更新：本轮两条主线的证据都在 §4.10 / §4.11。**仍然没验证的是**
> 「真人鼠标在真实显示器上点一遍」与「其余 8 关的 DSL 真机首跑」。
> 原先挂在「未验证」下的两条已解除：`弓冠借提妈` 的 DSL 通道真机跑了 2 轮
> （rc=0）、动作 UI 编辑化的代码与测试全部落地。

> ★ 2026-11-15 00:56 更新：新增一条 **C15 已修并真机复验**——
> 「出卡后单帧判 result 当战斗结束」（弓冠借提妈现场，§6 坑 37）。
> 修前：第 2 回合出卡后 2s 就 `rc=0 战斗提前结束`（boss 还剩 164 万血）；
> 修后同一关同一计划：`出卡后单帧判 result 但结构未命中（疑似演出白屏/亮色背景）
> → 不作为终态，继续等离开选卡界面` → 两个回合都走完 → 最后是真的结算
> （`羁绊等级提升面板` 出现）才 `rc=0 card_terminal_result`。

> ★ 2026-11-14 22:05 更新：昨天列的两条**最要紧的**都已消掉——
> 1. ~~按从者选助战没有真机跑过~~ → **已验两次**（21:56 只选不进战；22:05 与整条
>    开战链路一起验，跑了完整 2 连）。
> 2. ~~"从地图一键开跑"会被拒~~ → **已实现并真机跑通**（§4.7）。

**已经不再是"未验证"的**（2026-11-14 19:13 之后，降级/升级情况）：

- **GUI 的「播放(实跑)」链路**：**B 级，真机跑通一次**。GUI `on_run` → `LoopThread`
  → 助战匹配 → 队伍闸门 → 开战 → 12 原子 → `rc=0`（§4.1）。
- **多档兜底链**：**B 级，真机验过**（§4.2，`card:2(fallback_any_red/low)`，
  3 次点击没有多点第 2 档）。
- **连打（循环 2 次）**：**B 级，真机跑通一次**（§4.3，`循环完成：2 次战斗`）。
  结算 → 连续出击 → 重新选助战 → 直接开战这条链第一次走完；顺带证了
  「连续出击流程没有队伍确认页」这个真机事实（§6 坑 25）。
- **从地图一键开跑**：**B 级，真机跑通一次**（§4.7，22:05）。识别「自由关卡」徽章
  → 代点 `quest_panel_tap` → 助战页 → 连打 2 场 `rc=0`。**只代点一次**这条约束
  有离线测试覆盖（点完还是地图 → 停，不再点第二次），但真机上"面板没展开"这种
  情形没专门造过。
- **按从者选助战（整条链路）**：**B 级，真机跑通**（22:05 那次就是用它选的人，
  从地图一路打到第 2 场结束）。
- **按从者选助战**：**B 级，真机验过（2026-11-14 21:56，未花 AP）**。
  真机链路：`_support_select()` → 切 EX 页签 → `按从者选助战：行1 从者分=1.000
  （候选 2 行）` → `助战匹配（按从者）：行1 从者分=1.000 头像=0.991 礼装=1.000
  → 点击(700,325)` → `True`，落到队伍确认页。
  **抗过期也算验过**：手动把列表滚一屏（原先的第 1 行摸你傻已不在第 1 行），
  再跑一次 → `行1 从者分=0.931（候选 2 行）` → 仍然 `True`。即换行/换好友都还能选。
  **期间抓到一条真 bug**：有御主留言的行，「从者」比没留言的行低约 17px，
  固定窗下同一条「奥伯龙」只有 0.104 → 位移搜索（`SUP_SERVANT_SHIFT = 20`）后
  0.939。没有这条修正，"跨好友认人"会在最该生效的页面上失效。
- **按从者选助战（离线判据）**：判据本身有实测标定
  （同从者异好友 0.862~0.954 / 异从者 0.226~0.484），`tests/test_support_servant_mode.py`
  15 项全过，并用真实帧做了跨好友识别（s23 的 alossio 当模板 → 在 s22 上命中
  冲开位的奥伯龙 0.862）。**但真机一次都没跑过**：2026-11-14 21:46 准备验时发现
  FGO 进程已经没了（`pidof com.bilibili.fatego` 为空），模拟器前台换成别的应用。
  ⚠️ 11-15 的两次真跑用的都是 `mode="name"`（存好友名参照），**不是**按从者选。
- **打包态（exe）真机跑通**：**B 级，真机跑通一次**（§4.6，
  `--run 大空洞 --loops 2` → `rc=0`、`run_cli.json` 落盘 `{"loops":2,"rc":0}`）。
  这一跑同时证明了冻结态的路径映射、`skills` 模板加载、`migrate_config()`
  补齐的 `master_skills` 三项都能用。

**仍然没验证的**：

- **GUI 控件的真实鼠标键盘路径**：`tests/test_gui_dsl_buttons.py` 17 项真点
  `QPushButton.click()`（B 级），但真实鼠标事件、`app.exec()` 事件循环下的
  运行期禁用与恢复仍需人点一遍（§5 入口 A，不花 AP）。
- **其余 6 关的新 DSL 真机**：一次都没跑过（§5 入口 C）。等价性的弱证明那一半
  已用 `runner/fold_audit.py` 收紧（**16/16 复现**、0 差异、余量最紧 0.32），
  但"录像里那一下本来就该点那个从者"**只能靠真机证** —— 折错与选择本身错，
  离线永远分不开。
- **面边界分歧路径**：只在离线测试 + 真机 trace 重放里验证过，真机从未触发。
  ⚠️ 11-14 那两跑日志里出现过 `终态 result 结构未命中（strict_result：疑似演出白屏）
  → 继续等待演出结束`，说明 strict 判据在真机上会碰到白屏过渡；当时走了"继续等"
  那条分支，**没有误判成 result**，但这只是旁证，不是分歧路径的验证。
- **AP 果实档位的真机**：`apple=copper`（赤铜果实）**没有固定行坐标**，
  走"名称带模板 + 滚动定位"，定位不到就停止、绝不点圣晶石（`_ap_replenish`）。
  这条路径**离线只有代码级保证，真机没触发过**（AP 一直够用：39/150）。
- **`fold` 的正确性**：`runner/fold_audit.py` 证明的是「fold 的实现与参数没错、
  且对窗口参数不敏感」；**没有**证明「录像里那个 target 点击本来就是对的选择」。
- ✅ **已解除（11-15）**：`弓冠借提妈` 的 DSL 通道**真机跑过 2 轮（rc=0）**。
  用的是仓库源码直跑（`temp/_live_archer3/run.py`，`quest_dir` 指向临时工程根
  `<tmp>/quests/弓冠借提妈`、模板从 `<tmp>/skills` 找），日志里 `include 已展开 →
  12 个原子`、战斗 1 与战斗 2 都 `rc=0`，且**没有**再出现 `card_terminal_result`
  提前结束（C15 生效两次）。剩下没做的只是"打包态 exe 里跑这一关"。
- **动作 UI 编辑化**：代码已写完（`gui/dsl_templates.py` 新建 + `gui/dsl_edit.py`
  的 `verbs_on`/`turn_actions`/`apply_turn_actions`/`turn_action_count`/`actions_line` +
  `gui/app2.py` 的 `ActionDialog`/`TemplateDialog`/`TurnActionsDialog` 与
  `verb_btn`/`action_btn`/`tpl_btn` 三个按钮），**离屏端到端跑通（B 级）**：
  在 tempdir 工程根里建模板 → 编 7 个动作（七种 op 各一）→ 写进 T1 → 校验 →
  保存 DSL → 编译 IR，12 个原子的顺序与 `compile_to_ir` 的文档顺序一致。
  **真窗口也验过了（B 级）**：真 `MainWindow()`（不是 `__new__` 跳基类）在
  offscreen 下建起来、七个按钮全可用；点「回合动作…」写进 `cancel`/`wait`/
  `swap`/`select_enemy`、点「动作编辑…」改模板、`_set_running(True)` 禁用、
  `False` 恢复、保存都走通（日志见下）。
  ⚠️ **仍差一步**：以上是 `QT_QPA_PLATFORM=offscreen` 下的真窗口构造，
  **没有用真人鼠标在真实显示器上点**；`QInputDialog.getItem/getText` 这两个
  原生输入框在离屏下会阻塞，所以那两处仍靠打补丁（`_pick_template_path`
  被换掉）绕过去验。要彻底验就跑 `py -3.10 -X utf8 gui/app2.py` 手动点一遍
  （不花 AP、不用开游戏）。
- **`target_pick` 左带**：只有几何观察，没有真机标定。
- **`work/**` 389 帧的读数正确性**：只有 4 帧有 ground truth，其余靠序列单调性间接判断。
- **连打的稳定性**：11-15 跑过 1 次 2 连（`弓冠借提妈`，rc=0），11-14 跑过 1 次 2 连。
  **3 连以上、连打中途 AP 耗尽、连打中助战参照失效这三种情况都没跑过。**
  `_run_loop` 里"最后一场不做结算、停在 result 页"是设计（§6 坑 30），别当 bug 改掉。
- **助战列表滚动的泛化**：`495px/3000ms`（v2.0.7）是在本机 LDPlayer 1600x900 上
  标定的。`input swipe` 的惯性由系统 VelocityTracker 决定，**换设备/换模拟器版本/
  换时长都必须重标**。换的时候只改 `gui/keymap.json` 的 `support_scroll_down/up`
  与 `support_scroll_ms` 三处，判据是"每次下滑与上一页恰好重叠 1 行"。
  ★2026-12-29（v2.1.11）：已改为**一次一行** `247px/3000ms`（旧 495px 两行作废）；
  判据改为"相邻两页至少重叠 1 整行"（窗口只有 2 栏时也不能跳过整行）。247 是外推值，
  真机实测后如有偏差只改 keymap 两坐标。
  ★2026-11-18 更正：旧说法"拖动像素数不是可控变量"只在 330px/300ms 快拖下成立；
  3000ms 下位移与拖动像素**近 1:1**（恒有 +3~8px 正偏差），可以按实测反推。
  ★测量时必须用「同一行的名字文字块 + 候选峰逐个复核」，**不要用整帧/整带相关**
  ——行几何以 ROW_GAP=250 周期重复，那样只能得到模 250 的余数。
- ~~**助战列表最后一页**：步 7–8 起顶行 y0 落到 200 以下时，名字匹配会失效~~
  **已修（v2.0.7，2026-11-18）**：真实原因是页头把名字窗上半截盖住，不是
  `_grid_top_y0` 的修正条件。`_name_head_cut` + 两侧同 cut 后，cut=21/23 的帧
  也能拿 0.905~0.969 过门。见上面 11-18 那节。
- **`_wait_team_or_battle` 的 12s 上限**：真机只见过"连打时直接进战斗"和
  "首场进队伍确认页"两种，**没见**过"12s 内两不像"。那个 fail-closed 分支
  目前只有离线测试（`tests/test_team_page_or_battle.py`）覆盖。
- **打包态 GUI 里点「播放(实跑)」**：`--run` 无界面路径已真机跑通（§4.6），但
  **exe 里那个 GUI 窗口**点播放没走过完整一轮。`--selftest-live`（冻结态起
  GUI 自动跑）试过一次就卡住：bootstrap.log 停在 `自检通过`，模拟器一直停在助战
  页、无 `selftest_live.json`、进程还活着——疑似 `quest_cb.setCurrentIndex` 触发的
  模态框挡住了后续 `QTimer`。**这条路径目前不可靠，验证真跑请用 `--run`。**
- **`_prune_runs` 与 `Adb` 工作目录的交互**：只修了"目录被删就补建"，
  **没有**验证 1.5GB 上限压满时 `_prune_runs` 到底会不会删正在写的那个目录
  （真机现场 110 个运行目录，没到上限）。
- **打包产物（v1.28.1 exe）**：`<app-dir>/Emu-Script-v1.28.1-portable.exe`
  （122.1 MB，SHA256 `3769fadb36c793ac09975f25bab47f5b57fde801c81b619726b73dfa90948ff2`，
  报告 `package/build_reports/build_20261114_203712.json`）**启动到 GUI 已验（B 级）**：
  `rthook_filepaths fixed=46/46 failed=0`、`seed 完成：补齐/修复 0 个文件，保留既有 412 个`、
  `自检通过 {"adb_exists": true, "writable": true}`、`BOOT ok → 进入 GUI`，两条进程、
  窗口标题 `FGO 刷新计划器 — Emu-Script v1.28.1 · 适配 1600x900`。
  ⚠️ **exe 里点「播放(实跑)」没验过**——打包态走 `entry.py` 的路径映射
  （`BUNDLE → HOME`），与源码态不同；§4.1/§4.3 那两次 rc=0 都是源码态跑的。
