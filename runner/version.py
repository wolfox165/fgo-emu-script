# -*- coding: utf-8 -*-
"""工程版本（2026-11-15 v2.0.0）。

版本号 = <主>.<轮次>.<补丁>：轮次见 docs/dev/LESSONS_20260901.md 编号；
轮次内的追加修订递增补丁号。
★2026-11-15 起主版本 = 2：那天起**改技能/选敌/换人/取消/等待/重读不再需要手写 JSON**
  （所有可释放动作都有 UI 编辑入口），这是一次用户可见的能力边界变化，按语义
  版本该升主版本号，而不是继续在 1.x 里加补丁号。

v1.26.0（2026-09-14）= 第二十六轮收口。
v1.26.0 = 第二十六轮·骑冠诺亚宝具位金色假阳性 → 出卡卡死修复
  （用户 2026-09-14："当前关卡骑冠诺亚执行脚本时，有时会在第二次或者第三次或者
   第四次出卡阶段因为凑不够三张卡而中断，但是出卡策略都有 any 保底"）：
  根因（★真实帧复现）：`np_slots_at` 旧判据 `gold≥gold_min(800)` **单条成立即判
    宝具就绪**；本关 np1 固定框被常驻金色 UI（敌方名牌职阶金星 + 血条充能雪佛龙）
    占据，金像素 542~1063 随状态浮动、真 np1 卡反而低到 465（完全重叠）→ 假就绪 →
    第 3 下点在金色 UI 上=空点 → 实际只选到 2 张 → 游戏停在选卡 → rc=6
    `still_card_select`。`missing=any` 保底不生效的原因：保底只在 pick **没有目标**
    时触发，假阳性给了"错目标"，于是绕过保底（保底对"错目标"无效）。
  修复（P0）：
    ① np_slots_at 判据改为 `pale≥pale_min(6000)`（权威正向证据：真卡 ≥6996 /
       假阳性 ≤1068）**或** `gold≥gold_min 且 pale≥pale_corr_min(3000)`（金色必须
       配 pale 正向辅证）——新增 keymap/quest 键 `pale_corr_min`；
    ② 骑冠诺亚 quest.json gold_min 800→2000 + 显式 pale_min/pale_corr_min；
    ③ plan_runner "宝具就绪"日志补打 pale；`still_card_select` 失败时打印每个点击
       目标的图像证据与本次宝具位检测（旧日志只有"金"，真假卡长得一样）。
  防御（P1）：
    ④ 出卡后 20s 仍停在选卡 → **一次有界纠正**：np 视为未就绪、stop/skip 放宽为
       any，重解析纯手牌，只补点首遍没点过的槽（最多 2 张），每补一张轮询，离开即
       继续；只点手牌、不碰 BACK 与资源；keymap `card_retry_on_stuck` 可关。
    ⑤ 保底乐观点击标 `confidence=low` + `optimistic=true`，可用 `pick.optimistic=false`
       关闭（P1-2）。
    ⑥ 兜底"有候选但全被后续 badge 独占"标 `reason=fallback_exhausted` +
       `exhausted/exclusive`，不再复用 pick 的 reason（P1-3）。
    ⑦ `quest_config` 全链路透传 `pale_min/pale_corr_min`（旧实现只带 gold_min，
       新建/复制关卡会静默丢 pale 通道配置）（P1-4）。
  证据/回归（P2）：真实失败帧（loop_20260914_211510/battle_02，np1 金1063/pale1068）
    np1 框原位像素入库 `tests/fixtures/cardsel_noah_np1_falsepos.png`；反向守护测试
    证明"撤掉 pale 辅证即复现假阳性"；真宝具卡帧（cardsel_noah_b03_ok / b09_fail）
    不回归；离线测试 **224 → 232 全绿**（skip=1）。
  依据：`docs/dev/REVIEW_20260914.md` + `docs/dev/LESSONS_20260901.md` §46。
  真机验证（2026-09-14，用户执行）：骑冠诺亚连打 **9/9 场 rc=0**，`still_card_select` 未复现、
  纠正路径未被触发（`runner/out/gui_log_20260914_221121.txt`）；日志双通道证据可见
  （例 `宝具就绪: np1(515,245,金1017,pale18237)`），其中战斗 3 完整跑到 T4（np+any+any）正常。
  判定：修复成功（假阳性带的拒绝由真实失败帧单测持续守护）。
上一轮 v1.25.1（2026-09-13）= 第 25 轮追加：AP 四档果实真机标定、段库权威来源统一到
  LDPlayer14（provenance）、出卡无效列灰锁、emblem 角色删除并迁移到 badge；
  v1.25.0 = 第 25 轮主体：四角度复审 22 项 + 结算期额外画面通用处置 + AP 道具可选。
引用：GUI（app2 标题/启动日志）、BattleLoop 启动日志、plan_runner --version。
"""
# v1.27.1（2026-09-19，第 27 轮内补丁）：版本栏显式标注**适配分辨率 1600x900**
#   （用户需求）——全部坐标/阈值/模板按该分辨率标定，换分辨率必须重标定；
#   同时给出单文件绿色发行版（package/，见 docs/dev/RELEASE_PORTABLE_EXE_PLAN_V2.md）。
# v1.27.2（2026-09-21，第 27 轮内补丁 2）两个用户报障：
#   ① exe 版「导入 record」/「新建关卡」报 FileNotFoundError(2,'系统找不到指定的路径。')
#      —— entry.patch_paths 的 wrap1 只映射第一个位置参数，os.replace/os.rename/
#      shutil.copy* 的目的地仍指向 _MEIPASS（运行时新建的关卡目录在包里不存在即
#      抛错；包内已有的关卡则文件被搬进临时目录、退出即静默丢数据）。改 wrap2
#      双参数映射 + 端到端回归测试；同时把绕过映射的 ndarray.tofile（纹章 PNG）
#      改成 open() 写字节。
#   ② 助战「匹配上了却点错人」（原版 + exe 版都有）——旧判据 IoU≥0.55 单条放行，
#      落在错人分布（0.55~0.67）内部；改名字窗 + 二维位移搜索 + AND 双门
#      （IoU≥0.82 且 CC≥0.86 且领先次高≥0.15）。同人跨样式 0.742→0.915/0.951，
#      错人上限 0.650/0.768；参照可指定行并落盘到关卡目录；OCR 文本确认作为
#      可选开关（默认 off，实测两引擎短名均会读错，见 gui/support_ocr.py）。
# v1.27.3（2026-09-21，第 27 轮内补丁 3）：**日志显示口径 = 落盘口径**。
#   用户实跑 v1.27.2 后反馈：日志里出现
#     `已保存: …\_MEI0000523c2\quests\剑冠武藏\plan.json`
#     `已删除关卡 test → …\_MEI…\archive\quest-deleted\test-…`
#   这类看着像"数据被丢进临时目录"的行——实测文件其实好好落在 exe 同目录（归档
#   完整存在于 `package/dist/archive/quest-deleted/`）。根因＝exe 版工程常量按
#   `<_MEIPASS>` 算出、落盘由 entry.patch_paths 映射，而日志直接打原串。
#   v1.27.2 那个真实 bug 正是因为这种显示口径而极难靠肉眼发现，故本轮统一：
#     · `gui/quest_config.display_path()` 镜像 `entry._map_path()`（含白名单前缀与
#       "runner 下只有 out/ 是数据"的例外），日志一律经它显示；
#     · `tests/test_path_display.py` 把两处实现**逐字节**钉在一起（分叉即红）；
#     · `entry.resolve_home()` 发布 `EMU_HOME_DIR`（HOME 可能降级到
#       %LOCALAPPDATA%\Emu-Script，不能靠 dirname(sys.executable) 猜）。
#   纯显示层改动，不影响任何落盘/点击行为。
# v1.28.0（2026-11-14，第 28 轮）：**GUI 支持 DSL**。把"按回合写的声明式计划"
#   （`<关卡>/battle.dsl.json`）接进现有 app2.py：
#     · 数据层 `gui/dsl_model.py`（读/写/校验/编译 IR，原子写回）、
#       编辑层 `gui/dsl_edit.py`（不依赖 Qt，可无头测）；
#     · 控件：加回合 / 技能… / 出卡槽… / 兜底链… / 校验 DSL / 编译 IR / 保存；
#     · `on_run` 改成"先存盘再编译内存对象"，跑的就是用户眼前看到的那一份；
#     · 有 DSL 的关卡走新路径，没有 DSL 的老关卡行为完全不变。
#   同时收口 S3-4b：面边界判据（纯 CV 读"战斗场次 N/M"）接进执行器，
#   9 关 legacy plan.json 全迁到 battle.dsl.json（尺子：10 关 0 关不一致）。
#   真机验收（2026-11-14 19:13，B 级）：GUI 点「播放(实跑)」→ 自动选助战 →
#   队伍闸门 → 开战 → 12 个原子 → rc=0，3 面全清；探针计划同时验掉了
#   多档兜底链（命中 any_red 后没有多点第 2 档）。
# v1.28.1（2026-11-14 夜）：**连打链路真机跑通**。修掉两个只在真机上才现形的
#   结构性 bug（都拿真机截图才定住，不是靠读代码猜出来的）：
#     · 连续出击流程**没有队伍确认页**（弹窗原话"在助战选择之后，使用前次关卡的
#       编队，继续开始战斗"）。旧 `_team_start` 无条件拿三格立绘比指纹，拿到的是
#       战斗画面 → 分数恒为负 → 每次二连打都自己拦下（run5/run8 rc=6）。新增
#       `_wait_team_or_battle()` 先判"战斗相位 vs 队伍页"，战斗相位就跳过守卫。
#     · `Adb` 的工作目录在运行目录底下（`<outdir>/_adb_loop`），而 `_prune_runs`
#       会 `rmtree` 旧运行目录 → 跑到一半 `open(outfile,"wb")` 抛
#       `FileNotFoundError(2, 'No such file or directory')`（run6 rc=99）。`_run`
#       现在每次调用前补建目录；`screencap` 也放宽成"PNG 尾部完整即接受"
#       （真机见过 rc=143 但 1.9MB 整帧写完）。
#   真机验收（2026-11-14 20:30，B 级）：`--loops 2` → 循环完成 2 次战斗、两场 rc=0，
#   结算 → 连续出击 → 重新选助战 → 直接开战整条链第一次走完。
# v1.28.2（2026-11-14 夜）：发行版新增**无界面实跑** `--run <关卡>`。不起 Qt，
#   直接把 battle.dsl.json 编译成 IR 交给 BattleLoop.run()。两个用途：① 打包态能
#   验「真跑」（GUI 里点播放要人点，exe 验收点不到）；② 可挂计划任务做无人值守。
#   前置条件与 GUI 完全一致（人先站到助战选择界面），fail-closed 语义不变。
# v2.0.0（2026-11-15，第 29 轮）：**所有可释放动作 UI 可编辑** + 助战列表按行距滚动。
#   这两件都是用户当天点名的："下一步就是要在界面上把所有可释放动作都做到 UI 编辑化，
#   否则手写 json 太硬核了"（01:07）、"每次下拉的最佳距离最好是正好两个名字栏的宽度"
#   （12:17）。从这一版起，**不再需要手写 JSON 才能改技能/选敌/换人/取消/等待/重读**。
#
#   ① 动作 UI 编辑化（新增 `gui/dsl_templates.py` + 三个对话框）
#      · 数据层 `gui/dsl_templates.py`（纯逻辑，不依赖 Qt）：把模板当**文件**增删改，
#        并回答"它被哪些关卡/模板引用"。`save()` 按原文件写法写回（探 \r\n vs \n
#        与末尾换行），新建用 LF + 末尾换行、缩进沿用 `dsl_model.INDENT = 1`
#        —— 否则"打开→保存"会在 git 里造出整文件 diff。
#      · `ActionDialog`：表格化编辑一个模板的 `atoms`，每行一个动作，`op` 下拉
#        （从者技能/御主技能/换人/选敌/取消弹窗/等待画面/重读手牌/引用其它模板），
#        参数区按 op 联动重建（servant/skill/target 1–3、from/to 1–6、index 1–3、
#        phases 复选、template 下拉）。上移/下移/删除/插入。
#      · `TemplateDialog`：模板 CRUD + 实时显示「被哪些关卡引用」。
#        **重命名与删除前先查引用，有引用一律拒绝** —— 引用方不会跟着改名，
#        静默改名等于把别人的关卡改坏。要换名走"另存为 + 改引用方 + 删旧的"。
#      · `TurnActionsDialog`：回合级五个语义字段（cancel/wait/swap/select_enemy/reread）
#        的编辑入口。写回时守三条防假 diff 的约定：false 就删键不写 false、
#        单相位保留字符串写法、None 删键。
#      · 状态行加「本回合 N 个动作」，且**语义 / 技能原子 / 出卡分开计数** ——
#        一个技能模板会展开 1–N 个原子（`t2_oberon_burst_chain` 是 4 步），
#        合成一个数会骗人。
#      · `root`（模板根）贯通到 validate/save/compile：此前界面显示走 `_tpl_root()`、
#        校验却用模块级 `ROOT`，生产里恰好相同，但"看到的就是校验过的"并不成立。
#
#   ② 助战列表滚动：拖动量按行距校准（用户原话"正好两个名字栏的宽度"）
#      · keymap：`support_scroll_down/up` 由 330px 改 **500px**（= 2×`ROW_GAP` 250），
#        新增 `support_scroll_ms = 3000`。B 级实测：旧值 330px/300ms **每步重叠 0 行**
#        （一次跨 2 行以上，中间行被整段跳过）；500px/3000ms 前 6 步**每步重叠 1 行**，
#        位移 501~510px（2.01~2.04 行）。2000/2400ms 都不连续，只有 3000ms 稳定。
#        ★2026-11-18 更正并改值：上面那句"惯性不可控"只在旧的 330px/300ms 快拖下
#        成立（惯性没走完位移就交给系统估算）。3000ms 固定时长下逐档标定，位移与
#        拖动量近 1:1 且稳定（500→503~508、495→495~498、490→492、480→484、
#        470→473，恒有 +3~8px 正偏差）⇒ 500px 其实**每步多走 ~5px 且误差累积**
#        （12 步 60px），把顶行推进页头，用户 2026-11-18 报的"第一栏上面被遮住、
#        第一栏和第三栏都无法识别"就是它。现改为 495px（`SUP_SCROLL_LEAD_PX`，
#        keymap schema 6）：8 步首行 y0 = 245,248,248,249,248,246,245,248 全完整，
#        20 步不漂。换时长仍须重新标定。
#      · 新增 `_grid_top_y0()`：`_row_bands` 从 `SUP_SCAN_TOP(220)` 起扫，滑落点不可能
#        总落在行距整数倍上，于是顶行常被截成 `(220, y1)`，`_name_banner_crop` 拿
#        `220+12..220+52` 裁到的是**行中段**而不是名字条 → 分数暴跌（实测同一行
#        0.431→0.967）。现在用 `bands[1][0] - ROW_GAP` 反推真实 y0，**只用于裁剪/
#        打分/点击位**，行带返回值不变 —— 起扫点绝不能下移：43 个 fixture 帧里
#        19 帧行带会变，其中 `quest_panel_live.png` 会从 `[]` 变成 `[(157,297)]`，
#        地图面板将被误判成助战列表。
#      · `save_support_ref` 同口径修 y0：否则用户"保存第一行"存下来的名字窗
#        其实是行中段，之后永远匹配不上。
#
#   ③ 修掉一个真 bug：礼装槽被屏幕边缘截断
#      · `_ce_crops` 采集时撞上屏幕边界（底行，grand 三段 `y0+166..y0+220` 越界）会
#        静默截断 → 截断模板(49 行)去配完整礼装(56 行) 只有 0.772 < 0.85 门限，
#        于是**保存底行当参照后永远命中不了**。现在越界槽一律记 None（扫描侧
#        `want is None` 本就弃权），`_scan_support_page` 改成按可见部分比对。
#        宁可少校验一个槽，也不要拿被污染的模板把正确的人拒掉。
#
#   验收（B 级，本机真机实跑）：`弓冠借提妈` 连打 **2 轮 rc=0**。第 2 轮助战
#   `samuimi` 在**第 4 页第 2 行**，靠新的 500px/3000ms 连续 3 次滚动 + 网格补顶行
#   （日志 `顶行行带被截断（行带 y0=220）→ 按行距 250 反推真实 y0=216`）才翻出来
#   —— 这正是旧值会漏掉的那个人。两场战斗里 C15 的 `_terminal_confirmed` 都正常
#   生效（`终态 result 结构未命中（strict_result：疑似演出白屏）→ 不作为终态`）。
#   离线测试 **974 → 1130**（+156，零减少）。
# v2.0.1（2026-11-15 晚，第 29 轮补丁）：把 2.0.0 上线后当天盘出来的四个小 bug 清掉，
#   并把 exe 补到 2.0（v1.28.4 之后第一个带动作编辑 + 新滚动的安装包）。
#   四个 bug 里 **B 是真正会咬人的那个**，其余三条是"看得见的噪音/误导"：
#
#   A. 职阶兜底循环失败后页签停在错的地方（`gui/battle_loop.py::_support_select`）
#      现场（2026-11-15 弓冠）：扫完 10 个页签停在 **mixed**，之后所有离线扫描都在
#      错的职阶页上跑（`all` 页签甚至显示"没有符合设定条件的对象"），白查半小时。
#      修：退出前若试过 >1 个页签，复位到关卡 `support_profile.json` 要求的那个，
#      并打一行 `遍历了 N 个职阶页签 → 复位到关卡要求的页签 XXX`。
#
#   B. 礼装槽比对两条路径口径不一致（`gui/battle_loop.py::_ce_score_visible`）
#      早上只把**按名字选**（`_scan_support_page`）改成"按可见部分比"，
#      **按从者选**（`_scan_by_servant`）仍走裸 `_ce_score` —— 画面底部行的礼装槽
#      被 `_crop_box` 静默截断后 `big.shape[0] < want.shape[0]` → 返回 0.0 →
#      被当成"礼装不符" → **拒掉正确的人**。大空洞正是 `mode=servant`，所以这条
#      正好命中当天跑的那一关（现场日志：`礼装不符 [(1, 0.332)]`）。
#      修：抽出 `_ce_score_visible(img, y0, box, want) -> (分数|None, 是否参与)`，
#      两条路径共用；可见高度 <8px 才弃权。测试里先断言旧路径返回 0.0，
#      再断言新路径 >0.5 —— 这条 bug 以后不能再回来。
#
#   C. GUI 退出时 `QThread: Destroyed while thread is still running`
#      `closeEvent` 只覆盖"用户关窗"；`app.quit()`/异常退出时线程还在跑，
#      进程销毁 QThread 就打印告警。修：`MainWindow.shutdown()` 接
#      `QApplication.aboutToQuit`，停线程 + **有界**等待（默认 3s，
#      adb 阻塞在 screencap 上限 8s，等不到就返回，宁可留告警也不卡死退出）。
#
#   D. 按从者选助战的礼装提示文案（`pick_servant_row`）
#      原来把 `[(1, 0.332)]` 原样 % 出来，读起来像"1 号行 0.332 分"。改成
#      `礼装不符（槽1=0.332）（require_ce=False → 仍可用）`。
#
#   另：`出卡阶段遇终态（result）` 在**最后一个原子**时不再说"剩余序列跳过"
#   （`runner/plan_runner.py`）—— 那是正常收尾，不是又被截断。
#   离线测试 **1130 → 1138**（+8，零减少）。exe 验收：见 `package/build_reports/`。
# v2.0.2（2026-11-15 夜）：**「同一套礼装」这个开关终于能真正生效**。
#   起因（用户 2026-11-15 20:54）：连跑 3 次大空洞的日志次次都写
#   `助战匹配（按从者）：行1 从者分=1.000 头像=0.848 礼装=0.199`，用户问
#   「礼装三次都是 0.19 是代表三次的奥伯龙都不是同一个礼装？」
#   查下来：**0.19 是真的"礼装不同"**（参照是 11-14 存的「摸你傻」那位奥伯龙，
#   现在列表里是「本堂绚乃」，`mode="servant"` 只认从者不认人，换人照样命中），
#   但更要命的是**这个开关根本存不下来**——`save_support_ref()` 的 payload 里
#   写死 `"require_ce": False`，没有任何参数能覆盖它。于是无论怎么存参照，
#   `mode="servant"` 下礼装永远进不了 AND 门（只有 `--by name` 那条路无条件校验）。
#   改动：
#     · `save_support_ref(..., require_ce=False)`：写进内存参照 + `support_ref.json`
#     · `set_support_ref_require_ce(quest_dir, on)`：**只改写标志位、不动任何模板**
#       （改一个布尔值不该被迫再截一次图；参照里的礼装/名字/头像 base64 原样保留）
#     · `support_ref_require_ce(quest_dir)`：读回标志（无参照/读不出来 → None）
#     · CLI `runner/save_support_ref.py --require-ce`
#     · GUI「保存参照行…」旁新增复选框「礼装必须一致」，切关时自动同步成该关现状
#       （`_supp_ce_sync` 守卫，避免同步动作本身触发一次写盘）
#   真机验收（B 级 2026-11-15 21:01，`--run 大空洞 --loops 1`）：
#     用当前那一行重存（`mode=servant, require_ce=True`）→ 自检 `(1,245,1.0,1.0,1.0)`；
#     把行1 礼装区换成旧参照那张 → `从者对上但礼装不符（行1）→ 不点击` → None；
#     真跑 `助战匹配（按从者）：行1 从者分=1.000 头像=0.988 礼装=1.000`，rc=0。
#   离线测试 **1138 → 1142**（+4：存档 / 默认值 / 改标不动模板 / 未存参照报错）。
# 2.0.3（2026-11-15 21:20）：**打包态的"改值"配置迁移**。
#   问题（用户 m04340 追问"还有哪些依赖旧版本"时查出）：v2.0.0 把
#   `support_scroll_down/up` 从 330px 改成 500px，但 `entry.migrate_config()`
#   的 `_merge_missing` **只补缺失键、绝不覆盖已有值** —— 于是 HOME 侧永远停在
#   330px，而同版本又把 swipe 时长写成 3000ms。两者组合（慢拖 330px）几乎不滚动，
#   **比修之前更糟，且日志一切正常**（只有真的需要翻很多页时才暴露）。
#   修法：新增 `entry.migrate_scroll_calibration()` + 包内 keymap 加 `support_scroll_schema=5`
#   标记：没改过坐标（仍等于旧默认值）→ 换成新值；用户自己标定过 → 保留并只写 schema；
#   已经是 v5 → 完全不碰文件；改前一律备份 `keymap.json.bak-<时间戳>`。
#   离线测试 **1142 → 1151**（+9，`tests/test_entry_scroll_migration.py`）。
# 2.0.4（2026-11-15 21:50）：**删掉两个失效关卡，legacy 回退链在数据层归零**。
#   用户 m04526「既然 Ex2 关卡配置还是依赖老版本的话，那把它和终龙娘删掉就行了吧？」→ 确认直接删。
#   · `quests/终龙娘90++借杀狐/`：仓库 + HOME 两侧各 11 个文件 / 193K，
#     fold 模板 3 份（zl_s1 / zl_s1b / zl_s2）→ `fold_audit` 17 → **14 份**，
#     等价性 10 关 → **9 关**，`assets_manifest.json` 416 → **405** 个文件。
#   · HOME 侧 `ex2水所长冠借奥伯龙/`（4 项 / 152K，只在 HOME、不进 git）—— 它是
#     **唯一只有 plan.json 的关卡**，删掉后 `dsl_model.load_for_run()` 的
#     legacy 回退链**没有任何使用者**（代码保留，见 §9 未验证边界）。
#   注意：`entry.seed_data()` **从不删除 HOME 文件**（只补/修不删），所以这两次删除
#   是真正的移除，后续启动也不会被 seed 复活。
#   离线测试 **1151 全绿**（`test_actions` 9→8 关、`test_fold_audit` 11→8 份、
#   `test_plan_equivalence` 9→8 关 legacy 迁移对象）。
# 2.0.5（2026-11-16）：**删除变成真的删除（墓碑）** + 关卡/模板快照备份到 NAS。
#   起因（用户 m04919）：「为什么会删掉的每次重启还会回来？那我之后怎么清理关卡？
#   在工具里删掉一次不够还要手动再去删除一次文件？」
#
#   ① 墓碑（`gui/quest_config.py` + `package/entry.py`）
#     根因：`delete_quest()` 只把目录 `shutil.move` 进 `archive/quest-deleted/`，
#     **没有留下任何"这个关卡是用户删的"的记录**；而 `entry.seed_data()` 只认
#     "HOME 里有没有这个文件"，没有就从包内写回。于是**包内自带的关卡删了必复活**
#     （用户实测：删掉的 `大空洞` 启动后又回来了，而归档里那份还在）。
#     只有"从来不在包里"的关卡（自己新建的）才删得掉 —— 这不是设计，是缺一半。
#     修法：删除时写墓碑 `data/deleted_quests.json`
#     （`<quests>/../data/`，打包态经 `_map_path` 落到 exe 旁）：
#        `{"version":1,"quests":{"大空洞":{"deleted_utc":…,"archive_path":…}}}`
#     `seed_data()` 遍历包内文件时按 `_quest_of_rel()` 认出关卡名，命中墓碑就整关跳过，
#     日志追加「，跳过已删关卡 N 个文件」。
#     **墓碑必须用真实 HOME 绝对路径读**：seed 跑在 `patch_paths()` 之前
#     （`entry.py:752` vs `:777`），走映射会读不到。
#     GUI 新增「恢复」按钮 → `restore_quest()` 搬回归档并清墓碑（无墓碑 / 目标已存在 /
#     归档被挪走三种情况明确报错且不清墓碑 —— 猜错会搬回错的关卡）。
#     墓碑损坏/形状不对/缺失一律当空表：**宁可退化成旧行为，也不要一个都不 seed**。
#
#   ② `quests/弓冠借提妈/` 进仓库（用户 m04980「1带，包括弓冠」）
#     此前按"只存在于 HOME"处理，导致这关既没有版本历史、也不在任何备份里。
#     现在仓库侧与 HOME 侧同内容（14 个文件），打包会带上。
#     连带计数：`fold_audit` 8 → **10** 份模板（ag_t1_skills / ag_t2_master1），
#     带 legacy `plan.json` 的关卡 8 → **9**。
#
#   ③ `runner/backup_quests.py`：关卡/模板快照 → NAS
#     用户 m04980「3，路径在nas的emu项目下面就行」→ 默认
#     `<nas-backup-dir>/Emu-Script-quests-<ts>.zip`。
#     一次打包两侧：`repo/quests`、`home/quests`、两侧 `skills`、四个标定配置
#     （keymap/loop_support/device/cv）+ `MANIFEST.txt`（各关文件数、大小、来源路径）。
#     为什么 HOME 侧也要：**最贵的是真机标定产物**（support_ref 的助战模板、
#     team_profile+槽位图、quest.json 的 np_template、record_store 段库），
#     这些只长在 exe 旁，仓库里那份只是"某次打包时的快照"。
#     安全约束：只读源只写目标、先写 `.part` 再 `os.replace`、`testzip()` 校验、
#     目标不可写直接退出码 2（不静默跳过）。
#     首次真实快照（B 级 2026-11-16 07:54）：**252 个文件 / 4.0 MB**，
#     `testzip()` 通过，HOME 侧 8 关、仓库侧 9 关（HOME 缺用户先删掉的 `大空洞`）。
#   离线测试 **1151 → 1180**（+29：`tests/test_quest_tombstone.py` 19 +
#   `tests/test_backup_quests.py` 10）。
# 2.0.6（2026-11-16）：**羁绊面板第三种样式**（弓冠关现场）→ 补模板通道。
#   起因：用户 m07391「弓提妈跑了几次，没问题」，但
#   `runner/out/gui_log_20261116_152422.txt` 15:24-15:57 那轮 6 场里**第 6 场 rc=6**：
#     15:55:24 羁绊等级提升面板（点击任意处继续）→ 点击 (800,450)
#     15:57:56 等待 ('command',) 超时；最后阶段=other
#     15:57:56 [reason] card_stop → rc=6（出卡停止）
#   现场帧 `loop_20261116_152452/battle_06/_poll_seq_11.png`：**战斗其实打赢了**，
#   画面是「结果」页上压着一张全屏金色「牵绊等级提升」大字横幅
#   （提亚马特 牵绊 LV.5→6、圣晶石 3 个、从者币 ×5）+「请点击游戏界面」。
#   根因：这是 bond_up 的**第三种长相**（前两种：月光关金色横幅 / 诺亚关黑面板
#   标题带）。旧两模板对该帧只有 **0.5456** 与更低（阈值 0.60）⇒ `classify` 判
#   `other` ⇒ 演出后 `_wait(command)` 一直等不到 command ⇒ 190s 后
#   `after_cards_timeout` 停循环。15:55:24 那一拍侥幸判对、点了一下，面板没消失，
#   之后每拍都是 `other`，再没有第二下。
#   修法：
#     ① 新模板 `anchors/bond_up_banner2.png`（该帧文字带 (600,95)-(1560,305)，
#        只取「牵绊等级提升」六个大字、避开两侧从者立绘）+ 区域
#        `bond_up_banner2_region = (300,60,1600,320)`；
#     ② `_bond_up_score()` 改成遍历 `_BOND_UP_CHANNELS` 三通道取最大
#        （顺带把原来写在 docstring 之上的 `cfg = _cfg_for(...)` 挪正 —— 那段
#        说明此前根本不算 docstring）；
#     ③ `cv.json` 的 `bond_up` 加第三个 element（`banner_big`），
#        `docs/THRESHOLDS.md` 用 `runner/threshold_ledger.py --write` 重生成。
#   分离度（B 级，201 帧 = 三个 `loop_*` 帧包全部 battle 帧）：本样式面板帧
#   **13 帧全 1.000**，其余 188 帧最高 **0.166**（第二名 select_target 0.166）
#   ⇒ 沿用 `bond_up_tpl_score = 0.60`，余量 0.43，不调阈值。
#   测试：`tests/fixtures/bond_up_archer_live.png` + `test_archer_bond_frame_
#   classified_bond_up`，分离度测试补正例/负例 ⇒ 全量 **1180 → 1181**。
#   ⚠️ 未实机复验：多从者同时羁绊升级会连出多张面板，需下一次同场景确认。
#
# v2.0.7（2026-11-18，第 29 轮补丁 7）= 用户报「助战往下拉的距离似乎不是正好两格，
#   而是比两格稍微多一点，导致在拉到助战栏超过一半的时候第一栏的上面就已经被遮住
#   了，导致第一栏和第三栏都无法正确识别」。★B 级真机复现 + 全量量化：
#   ① **下拉超滑且有累积误差**（这一条就是用户说的"比两格多一点"）。
#      `input swipe` 3000ms 下位移与拖动像素近 1:1，但恒有 **+3~8px 正偏差**：
#      拖动 500 → 位移 503~508；495 → 495~498；490 → 492；480 → 484；470 → 473。
#      连滑 12 步实测位移 −501~−508（均值 **−505.0 = 2.02 行**，ROW_GAP=250），
#      12 步累积 **60px**；首行真实 y0 从 245 一路漂到 185（8 步漂 40px）。
#      新增常量 `SUP_SCROLL_LEAD_PX = 495`，keymap `support_scroll_down` 改
#      `[1100,780,1100,285]`、`support_scroll_up` 改 `[1100,285,1100,780]`
#      （互为逆操作），`support_scroll_schema` 5 → 6，`package/entry.py` 相应
#      新增 v5→v6 迁移（判据含 v4/v5 两组旧默认值，用户自标定的坐标仍不动）。
#      实测：495 下连滑 8 步首行 y0 = 245,248,248,249,248,246,245,248 全「完整」，
#      20 步仍在 245~252 不漂；真机 14 步 y0 极差仅 **6px**。
#      ★更正 v5 note 与 v2.0.0 说明里的旧结论「拖动像素数不是可控变量、刻意不用
#      拖动量去凑位移」——那句只在旧的 330px/300ms 快拖下成立，3000ms 下可标定。
#   ② **名字窗上半截被页头盖住**（"第一栏上面被遮住"的直接机制）。页头是绝对
#      坐标固定的覆盖层，底边实测 y≈221（逐行差 y=120..216 >15、y=220 是 20.6、
#      y≥224 骤降到 4~5）；列表却可停在任意相位，顶行 y0<232 时
#      `SUP_NAME_DY=(12,52)` 的窗上半截被页头像素替换，`_name_score` 从 0.98
#      **断崖掉到 0.000**。新增 `_name_head_cut(img,y0,kind)` +
#      `_name_banner_crop(..., cut=)`，参照侧同步切同样行数（同
#      `_ce_score_visible` 的 `want[:vis]` 范式），`SUP_NAME_CUT_MIN_H=12`
#      兜住"裁完太薄"的极端帧（`support_live2.png` cut=35 只剩 5px → 退回整窗）。
#      实测：原窗 0.000~0.666 的 7 对跨页帧全部救回 **0.905~0.969**，全过双门
#      0.82/0.86；cut=0 的帧两法**逐位相同**（零回归）。OCR 复核处也同步按页头裁
#      （否则 `support_ocr=on` 时残缺名字会把正确命中否决）。
#   ③ **底栏（第三栏）整行丢失**（"第三栏无法识别"）。稳定相位下屏底行带恒为
#      139~142px，正骑在 `ROW_MIN_H=140` 上抖：`fixchk_495_20` 21 帧里**丢 14 帧**、
#      `fixchk_495` 9 帧里丢 5 帧。`ROW_MIN_H` 140 → **120** 后两组各丢 **0 帧**；
#      用 120 重算 44 个 fixture 的 `_is_support_screen`（含 AP 弹窗/战利品守门）
#      **变化 0 帧**。降到 100 会多出 3 帧噪声（`quest_panel_live.png` 冒出
#      `(785,887)`），故取 120。
#   ④ **礼装采集被画面底部固定条污染**。实测相邻帧同 y 逐行差：**y≥888 恒为
#      0.00~0.1**（y=884 差 12~23、y=886 差 5~10）⇒ 画面 `[888,900)` 是与列表
#      内容无关的固定覆盖条。底行 y0=737 的 grand 槽2 绝对区间 843..899，含
#      **11 行**固定条，模板分只有 **0.359**；裁到 888 后 **0.851** 过门
#      （`ce_slot2.png` 目视：右侧 1/4 是青色半透明横条，与礼装立绘完全不同）。
#      新增 `SUP_BOTTOM_SAFE = 888`，`_ce_crops` 的完整性判据改用
#      `min(img.shape[0], SUP_BOTTOM_SAFE)`；**只改参照采集侧**（目标侧砍到 888
#      实测变化 0 条）。跨页基准里 `礼装 #2 差一点点` 的 3 对全部转正
#      （0.757→0.966、0.801→0.963、0.847→0.930）。
#   ⑤ **`_row_kind` 小窗漏判不再直接杀行**。`SUP_CE_LABEL_REGION=(270,4,395,50)`
#      在某些帧里根本没盖住礼装标签，分数只有 0.068~0.374（命中时是 0.88~0.99，
#      中间几乎是空的）；而 `_scan_support_page` 见 kind 与参照不一致就
#      `continue`，**单独就能把整行打死**。改为：按参照口径重算一次名字窗，
#      过双门才采纳并继续（日志「以参照口径继续（`_row_kind` 小窗漏判）」），
#      否则才打原来的「布局不同，跳过」。
#   验证：端到端跨页基准（40 对真实帧，源帧底行存参照 → 扫下一帧）
#     **15/40 (38%) → 37/40 (92%)**；剩余 3 个不是本轮 bug（两对是"同一御主名
#     的两个不同助战槽"、一对是那帧列表刷新参照行已不在本页）。
#     离线全量 `-X utf8 -m unittest discover -s tests` ⇒ **1182 全绿（skip=1）**。
#   真机终验：LDPlayer14 / emulator-5554 / 1600x900，改后代码 + 改后 keymap，
#     22 次上滑回顶后连滑 14 步：首行 y0 = 248,249,248,248,249,249,248,248,249,
#     246,245,245,245,243（极差 **6px**，旧值 60px）、**每页 3 栏齐全 14/14**、
#     **跨页命中 14/14**（IoU 0.829~1.000）。
#   ⚠️ 未验证边界：495 只在 `support_scroll_ms=3000` 下成立（惯性与时长绑定），
#     换时长必须重标定；`support_live2` 那种 cut=35 只剩 5px 的帧走"退回整窗"
#     兜底后仍认不出（疑为列表刷新瞬态）。
#   测试：`test_drag_is_exactly_two_row_gaps` → `test_drag_is_exactly_two_rows`
#     （断言改为 `SUP_SCROLL_LEAD_PX`，并显式断言它 ≠ 2×ROW_GAP）；
#     `test_entry_scroll_migration` 增 `test_v5_default_coords_are_replaced`
#     （装过 v2.0.6 的用户坐标必须被 495 覆盖）⇒ 全量 **1181 → 1182**。
#
#   附带修复（同日发现，坑 #46）：**墓碑写不进 HOME**。
#   v2.0.5 打包态 GUI 删「大空洞」→ 归档正常（`HOME/archive/quest-deleted/
#   大空洞-20261116_152433`），但 `HOME/data/` 里没有 `deleted_quests.json`，
#   于是下次启动 seed 又把 13 个文件补回来 —— 用户看到的是"墓碑做了却还复活"。
#   根因：墓碑路径 `<quests>/../data/deleted_quests.json` 里 `..` 之后 top 段
#   变成 `data`，而 `entry.MAP_PREFIXES` 没有 `data` ⇒ 冻结态不映射 ⇒
#   写进 `_MEIPASS/data/`，退出即随临时目录消失（`archive` 自己是前缀所以没事）。
#   修法：`MAP_PREFIXES` 加 `"data"`；`tests/test_path_map.py` 冻结态子进程
#   新增场景 E（删关卡 → 墓碑必须落 HOME/data、BUNDLE 侧不得出现），
#   并保留反向对照 —— 去掉 `data` 前缀该场景立刻红。
#
# v2.0.8（2026-12-03，第 30 轮）= 用户报「操作到第二面就不动了」，同时裁定
#   删掉 `大空洞`（其助战切职阶操作不可见不可编辑，无法通用）与 `娄希三宝具`
#   （即这条停手现象的发生现场），改用一个关 `通用三面` 顶替。
#   ① **面边界判据放宽到「上两步之内出现过 pick」**（根因修复）。
#      `PlanRunner._wave_diverged(ev, prev_op, prev2_op)` 原来只看紧邻上一步：
#      `if ev == "next": return prev_op != "pick"`。真机上换面读数会**晚到一拍**
#      —— 出卡那步（`pick`）点完，HUD 还显示旧面；等到下一个原子（技能）之前
#      才读到 `next`。此时 `prev_op` 已是 `use_servant_skill` 而不是 `pick`，
#      被判成分歧 ⇒ `rc=2 wave_boundary_unexpected` 停手。
#      B 级证据：`runner/out/gui_log_20261124_073459.txt` 第 438-440 行
#      （09:14:38，`娄希三宝具`，面号 1/3→2/3，上一步 `use_servant_skill`、
#      上两步 `pick`）；同日志第 384-386 行（09:07:44）是同一模式的另一例。
#      全目录 79 个 `gui_log_*.txt` 里 `wave_boundary_unexpected` 只出现这 2 次，
#      都在 `娄希三宝具`。`back` 仍一律停；`next` 时若上两步都不是 `pick`，
#      说明确实跳过了整回合的技能，照样停（fail-closed 不放松）。
#      测试：`tests/test_wave_observe.py` 新增
#      `test_next_within_two_steps_of_pick_is_normal`（真值表）+
#      `test_late_next_one_step_after_pick_does_not_stop`（`run()` 级复现真机
#      时间线，旧代码下必红 —— 已用临时回退旧判据验证过）+
#      `test_two_steps_past_pick_still_stops`（放宽的边界，再往后一格必须停）+
#      `test_judge_receives_the_previous_two_ops`（AST 守卫：`_wave_diverged`
#      必须收到第三个实参，否则放宽那一半等于没接线）⇒ 全量 **1182 → 1186**。
#   ② **删除 `quests/大空洞` 与 `quests/娄希三宝具`**（Work 树与 HOME 运行目录
#      两边都删），走 `gui/quest_config.py::delete_quest()` 归档 + 写墓碑
#      `data/deleted_quests.json`，否则 `package/entry.py::seed_data()` 下次
#      启动会把它们补回来（坑 #46 的正面用法）。归档留在
#      `archive/quest-deleted/{大空洞,娄希三宝具}-20261203_225644`（HOME 侧
#      `-20261203_225738`）。
#   ③ **新建 `quests/通用三面`**：3 回合 / 3 面，技能段仍走全局
#      `t1_luoxi_skill1` / `t2_oberon_burst_chain` / `t3_char_lotte_finish`，
#      出卡第 1 槽 np3+skip、后两槽 any。**故意不写 `support_profile.json` /
#      `team_profile.json`** —— 前者会触发「助战界面切职阶页签」（用户指出的
#      不可见且不可编辑的固定操作），后者会做队伍指纹比对；缺文件时
#      `battle_loop._support_profile()` 返回 `{}` 不切页签，`team_guard`
#      返回 `no_profile` 直接放行。
#   ④ 关卡夹具化：`quests/大空洞` + `quests/娄希三宝具` 原样复制到
#      `tests/fixtures/quests/` 下（**保留原名** —— `gui/dsl_templates.py::
#      references()` 的标签是 `"关卡 <目录名>"`，改名会让引用面板断言失真），
#      15 个测试文件改指夹具；`runner/ir_demo.py` 与 `runner/record_to_atoms.py`
#      的默认关卡改指 `通用三面`。
#   ⑤ 计数更新：`test_all_legacy_quests_are_migrated` 9 → 8 关；
#      `test_fold_generated_templates_are_the_majority` manual 6 → 3、
#      `manual_quests` → `{"通用三面"}`；`test_all_migrated` 的下限 2 → 1。
#      `package/assets_manifest.json` 重算（420 → 407 文件）。
#   ⚠️ 未验证边界：`通用三面` 从未真机实跑过（只做过 dry 预演 + 等价性比对 +
#      全量离线测试）；面边界放宽也只在单测里复现过真机时序，没在真机上重跑
#      那一次 09:14 的场景。
#
# v2.0.9（2026-12-04，第 31 轮）= 用户 m01213：「新建关卡依然无法新建和编辑
#   技能及御主技能释放环节？似乎还是只能靠导入 record 文件来实现。」
#   根因不是"没有编辑器"，而是**新关根本不是 DSL 关**：
#     `gui/quest_config.py::create_quest()` 只写 legacy `plan.json`；
#     `gui/app2.py` 用 `DM.has_dsl()` 决定按钮组 ⇒ `dsl_mode=False` ⇒
#     「技能…/出卡槽…/回合动作…/模板…/动作编辑…」**全灰**。而 legacy 的
#     `sequence` 只有 `record` 与 `cards` 两种步骤（`gui/strategy.py`），
#     从者技能与御主技能**没有位置可写** —— 于是"导入 record"成了唯一出路。
#     `gui/dsl_model.py::skeleton()` 早就有，但生产代码零调用。
#   修法（不新增编辑器 UI，把已有链路接通）：
#     ① `create_quest(..., with_dsl=WITH_DSL_DEFAULT)`（默认 True）→ 调
#        `write_dsl_skeleton()` 写 `battle.dsl.json`（1 回合 / 3 槽兜底）+
#        编译 `plan.ir.json`，**不写** legacy `plan.json`（两者并存会被
#        `plan_equivalence` 当迁移对象比，而骨架不是任何旧计划的翻译）。
#        `with_dsl=False` 保留老行为给测试/外部脚本。
#     ② `duplicate_quest()`：目标关是否建 DSL **跟源关一致**（legacy 源复制
#        出来不许凭空多一份 DSL）；`rewrite` 集合加 `battle.dsl.json`
#        （旧实现原样复制，副本的 `quest` 字段仍是源关名 —— 已实测）。
#     ③ `rename_quest()` 同样同步 DSL 的 `quest` 名，两步都经 `_rename_in_dsl()`
#        重新编译 `plan.ir.json`（IR 里也有 `quest`，不重编译会对不上）。
#     ④ `gui/app2.py::on_quest_new()` 的提示语改成指向「模板…」+「技能…」，
#        不再教用户去导入 record。
#   用户视角的落点：技能 = `skills/<名>.json` 模板里的 `use_servant_skill` /
#     `use_master_skill` 原子，入口是「模板…」(建/改) + 回合的「技能…」(挂)；
#     御主技能没有独立的回合级按钮，它就是模板里的一个原子（`ALLOWED_OPS` 含
#     `use_master_skill`）。导入 record 从此是"可选素材来源"而非唯一出路。
#   测试：`test_quest_config` +6（DSL 建关 / legacy 开关 / 可编译 / 副本同步 /
#     legacy 副本不带 DSL / 改名同步）；`test_gui_dsl_wiring` +2（新关即
#     dsl_mode 且按钮全开、新关能建模板并挂 `use_master_skill`）；
#     `test_path_map` 场景 A 断言从 `plan.json` 改为
#     `battle.dsl.json` + `plan.ir.json`（冻结态必须落 HOME）⇒ 全量
#     **1186 → 1193**。
#   ⚠️ 未验证边界：新增的 `with_dsl` 分支只在离线单测里验证过。
#   ★ 出包时补一处（2026-12-04 12:41）：`package/entry.py::_selftest_import()`
#     原断言 `(QC.PROFILE_NAME, "plan.json")`，而 v2.0.9 起新关不再写
#     legacy `plan.json` ⇒ 打包后 `--selftest-import` 报
#     `SELFTEST-IMPORT FAIL ... quest_plan.json: False
#      err=RuntimeError('新建关卡的 plan.json 没落到 HOME')`（第一次出包实测）。
#     改成 `(QC.PROFILE_NAME, DM.DSL_NAME, DM.IR_NAME)`（经 `QC._dsl_model()`
#     取常量名，避免下次改名再漏一处）；`docs/dev/RELEASE_CHECKLIST.md` §2.5
#     的 checks 清单同步从 `quest_plan.json` 改成
#     `quest_battle.dsl.json` / `quest_plan.ir.json`。
#     重出包后 `--selftest-import` 实测 PASS，checks 全 true：
#     `quest_profile.json / quest_battle.dsl.json / quest_plan.ir.json /
#      store_in_home / store_not_in_bundle / segments_parsed /
#      emblem_png_in_home`。冒烟 PASS（cold_start 3.46s, subsystem=2）、
#     `accept_exe.py` L10-L14 全 PASS。全量测试仍 1193 OK (skipped=1)。
#   ⚠️ 仍未验证：`通用三面` 真机实跑、面边界放宽的真机回归。
#
# v2.1.0（2026-12-04，第 32 轮）= 用户 m02359 两条使用问题：
#   「新增的技能skill集合似乎只能默认全局，找不到能限定在当前关卡的选项」
#   「出卡规则那里，np卡似乎无法选择从者位，比如说当前三位从者np都满了，
#     我想按321的顺序来释放宝具，在选项里做不到」
#   ① 模板只能建到全局 —— `gui/app2.py::TemplateDialog.on_new()` 把
#     `scope="global"` 写死、只弹一个输入框（旧文案还写着「取消 → 什么都不做」），
#     GUI 里**没有任何**建关卡级模板的入口。底层 `dsl_templates.create(
#     scope="quest")` / `_dir_for()` 一直是支持的，仓库里已有 7 个关卡带自己的
#     `skills/` —— 纯属入口漏了。
#     修法：先弹「存到哪一层」（全局 / 本关，本关项带关卡名），再弹名字（并显示
#     将要存到哪里）；没有选中关卡时退化为只能建全局并提示。`new_template()`
#     的 `scope` 参数本来就通着，不用改。
#   ② DSL 出卡槽选不了宝具位 —— `gui/app2.py::DslCardsDialog` 表格只有 4 列，
#     源码里明写「本对话框没有『宝具位』列」，`slots()` 对 role=np 只是**原样
#     保留**旧的 np 值。而 legacy `PicksDialog` 有第 5 列下拉（自动/np1/np2/np3），
#     执行器 `strategy.resolve` 早就读 `pick["np"]`（指定未就绪时回退首个就绪位
#     并标 `回退:`，全未就绪时按 `np_positions` 乐观点击），仓库里 7 个关的
#     `battle.dsl.json` 也都在用 `"np": "np3"`。纯属 DSL 编辑界面漏了一列。
#     修法：加第 5 列「宝具位」= 自动(None)/np1/np2/np3，跟着 `role_columns`
#     矩阵灰锁（非 np 角色不可用、值保留）；「自动」= 不写 np 键，
#     保证「打开→不改→确定」逐字节不变（坑表 #11 防假 diff）。
#     三行全 np 按 3-2-1 排 → IR 里 `slots` 顺序即执行顺序（已实测）。
#   测试：`test_gui_dsl_wiring` +5（宝具位可编辑 / 3-2-1 排列 / 非 np 角色灰锁 /
#     自动不写键 / 原有保留与清键两条仍绿）；`test_gui_action_editor` +4
#     （建本关模板 / 仍可建全局 / 第一问取消不弹第二问 / 无选中关卡退化全局）。
#   ⚠️ 未验证边界：两个对话框改动都只在离屏 Qt 单测里验证过，没在真机/真窗口上
#     点过；「宝具位」列的语义仍是"首个就绪位/指定位"，若游戏内三个宝具卡的
#     实际位置与 `keymap.np_slots.slots`（np1=0.32/np2=0.50/np3=0.69 屏宽）有
#     偏移，指定位会落空 —— 保底乐观点击能兜住"点空无操作"，但选不到卡。
#
# v2.1.1（2026-12-04）：**动作编辑器：改参数时左边的「说明」列立刻跟着变**
#   （用户 2026-12-04：「修改右边的键参数值，左边的说明不会即时更新，就导致如果
#     一次新增若干技能动作，在保存之前，它显示都是从者1动作1」，附截图：模板
#     `cast_skill2` 七条动作，说明列六条都是「从者 1 技 1」）。
#   根因（A 级读码）：`gui/app2.py::ActionDialog` 的 `_commit()` 只在选行变化
#     (`_on_select`)、插入、删除、移动、点 OK 时才跑；右侧参数控件**没有接任何
#     信号**。于是编辑中的值停在控件里、`self._atoms` 仍是打开时的旧值，表格
#     「说明」列渲染的是 `T.describe_atom(self._atoms[i])` —— 一直显示旧文字。
#     不是渲染 bug，是"值根本没写回去"。
#   修法：`_build_form()` 给每个控件按类型接一个能拿到数值的信号
#     （QSpinBox/QDoubleSpinBox→`valueChanged`、QComboBox→`currentTextChanged`、
#     QListWidget→`itemChanged`、QLineEdit→`textChanged`），连到
#     `_on_value_changed()`：`_commit()` → `_refresh_row_text(_cur)` → `_refresh_hint()`。
#     **`_refresh_row_text()` 只改那一行的第 1、2 两格，不重建表格**——
#     `_reload()` 会清空重填，选中行与焦点都会被挪走，正在输入的数字框会失焦。
#     信号顺序有讲究：QSpinBox 同时有 `valueChanged` 与 `textChanged`，必须取前者
#     才拿得到数值（取后者拿到的是光标/文本事件，`_commit()` 里 `w.value()` 仍能
#     读，但会多触发一轮且在输入中间态误提交）。
#   ★ 第一版按"属性名探测"（`for sig in (...) if hasattr(w, sig)`）写的，实测漏了
#     相位多选：`QListWidget` **同时**有 `currentTextChanged`（选中项变化）与
#     `itemChanged`（勾选状态变化），探测会先撞上前者 → 勾相位时 atoms 变了但
#     说明列不动（自己验证时抓到，非用户报障）。已改成**按控件类型显式分派**：
#     `QSpinBox/QDoubleSpinBox→valueChanged`、`QListWidget→itemChanged`、
#     `QComboBox→currentTextChanged`（可编辑的另接 `editTextChanged`）、
#     `QLineEdit→textChanged`。
#   测试：`tests/test_gui_action_editor.py::TestActionDialogWidgets` +6（改参数
#     说明列即时变 / 换 op 后动作列同步 / 即时刷新不移动选中行 / 连插四条各留
#     各的文字 / 文本字段改后立刻进 atoms / **相位勾选即时刷新且能取消**）。
#     全量 1201 → **1207 全绿**。另手工验过：打开三个真实全局模板不改任何东西，
#     `atoms()` 与盘上逐键相等（防假 diff，坑表 #11）。
#   ⚠️ 未验证边界：只在离屏 Qt 单测与脚本验证，没在真窗口里用鼠标点过。

# v2.1.2（2026-12-10）：**选敌自检换判据 —— 读「目标」标记，不再读职阶徽章描边**
#   （起因：用户 m07933/m08011/m08021 要「按最上方敌人血条选择敌人」，选完必须
#     能确认选中没有；旧自检在高概率布局上会误判）。
#   ① 旧判据（v2.1.1 里 `selected_slots` 用的）是「职阶徽章亮蓝描边」：
#      `blue = (B>150)&(B-R>60)&(G>90)`，窗口 `badge_dx=-129`。
#      **两处硬伤**（2026-12-10 标注图复核 + 21 帧全帧读数）：
#      (a) Saber/Caster 等职阶的徽章**本身就是蓝青色星芒**，未选中时蓝像素也远超
#          门限 → 把「没选中」读成「选中」；
#      (b) 窗口按**血条中心**开（dx=-129），而选中标记根本不在徽章/血条上。
#   ② 正确对象：被选中的敌人身上画**「目标」标记** —— 菱形双圈 + 中心「目标」
#      二字，位置在**立绘胸口**（实测簇心 x=151/359/546、cy≈237），血条在 y≈52。
#      标记**有红/蓝两种配色**（与职阶无关，同位置同尺寸）：
#      红簇 `(547,240,51~56,82~100,px 1732~2680)`、蓝簇 `(151..546,232..243,51~56,
#      97~100,px 1614~2453)`。**只用任一色都会漏一半帧**（只红漏 12 帧、只蓝漏 5 帧）。
#   ③ 新判据：`marker_roi=(95,150,700,400)` 内取红∪蓝掩码 → `MORPH_CLOSE 5x5`
#      → 连通域过滤 `area>=700 & h>=70 & w<=90` → 簇心 x 就近归槽
#      （`marker_cx`，|dx|<=110 才归）。21 张现场帧 + 5 个 fixture **全对**。
#   ④ 配置迁移：`cv.json` 的 `badge_dx/badge_y/badge_half/badge_min_px` 换成
#      `marker_roi / marker_cx / marker_dx_max / marker_red_* / marker_blue_* /
#      marker_min_area / marker_min_h / marker_max_w / marker_close`。
#      DEFAULTS 与 `load_config()` 的归一化同步改，旧键不再读取。
#   ⑤ 另确认（B 级，真机）：**点「已选中」的敌人会弹「状态变化详细」弹窗**，
#      `phase_detect.classify()` 认不出它（判成 command）——所以
#      `play_select_enemy` 点之前先读选中态、已选中就直接返回成功，
#      这条挡板现在依赖新判据，判据错了它就会白点一下并弹窗。
#   测试：`tests/test_enemy_bars.py::TestSelectedSlots` 的 FRAMES 扩到 8 项
#      （含红配色 `work/_live/now2.png`、`t1.png` 与两个必须读空的
#      `s0.png`（target_select）、`s3.png`（card_select））；
#      `test_no_badge_window_is_not_a_guess` → `test_marker_anchors_are_not_bar_centers`
#      （钉死「锚点 x 必须比血条中心小 20px 以上」）。
#   真机端到端（B 级，`temp/emu-probe/probe16.py`）：3 敌场按 index 2→2→3→1
#      逐个选，`selected_slots()` 每次都与预期一致；重复点同一槽被挡板跳过、
#      **未弹窗**；另有一次显式复点已选中槽 → 弹窗 True，BACK 关掉后选中不变。
#   ⚠️ 未验证边界：只在 **3 敌全活** 的场面验过；1 敌 / 2 敌（槽 1+3）以及
#      Boss 造型把标记遮住一半的帧没有真机复跑。标记锚点是**按 1600x900 固定
#      几何**写的，换分辨率或官方改版 UI 要重标 `marker_cx`。
#
# v2.1.3（2026-12-10）：**选中标记判据加尺寸上界，清掉立绘/徽章/砖墙上的假阳性**
#   （起因：v2.1.2 的 `selected_slots` 只卡下限 `area>=700 & h>=70 & w<=90`，
#     全帧扫描 327 张里有 11 张非战斗帧被读成「有目标选中」。这些假阳性有实际危害：
#     `play_select_enemy` 点前若判「已选中」会**静默跳过点击**、点后会**假成功**。）
#   ① 实测边界（B 级，9 张真值帧）：菱形标记 w=51..55 **h=82..100** px=1816..2685；
#      误报块则是 w=30..82、h=104..152 —— **宽度高度都要双侧有界**才分得开。
#      新门限 `marker_min_w=44 / marker_max_w=64 / marker_min_h=78 / marker_max_h=118`。
#   ② **不能收紧 `marker_dx_max`**：标记 x 会随立绘漂移，实测 `temp/_live_c/now3.png`
#      的真标记在 cx≈459（dx=87），收紧到 10 会把真帧砍掉（试过，已验证不可用）。
#   ③ 第二条判据 `marker_bot_frac=0.30`：菱形下端是**尖角**（最底 5 行填充率
#      真标记 0.077..0.208），而立绘/砖墙红块底部**齐边**（`overlay_dark_b04.png`=0.664）。
#      只有这一张需要它——尺寸窗放开后它 w47/h104 仍落在窗内。
#   ④ 效果：全帧 327 张，报出 83 → 31；11 个已知误报全清，9 张真值帧 0 错。
#      剩下的报出全是**真战斗帧**（`np_now.png` / `battle_command_live.png` /
#      `master_panel_*.png` 已目视确认带「目标」标记）。
#   ⑤ 配置同步：`cv.json` 的 `enemy_bars` 段同步加了 `marker_min_w/marker_max_h/
#      marker_bot_frac`（`load_config()` 把它们归一化，旧键继续兼容）。
#   ⑥ **配置迁移**（2026-12-10 18:50 补，出包前发现的真空档）：上面四个门限里
#      `marker_max_w`(90→64) 与 `marker_min_h`(70→78) 在 HOME 的 cv.json 里
#      **早就存在**，而 `package/entry.py` 的 `migrate_config()` 走
#      `_merge_missing()`「只补缺失键、绝不覆盖已有值」⇒ 新 exe 装上去生效值
#      仍是 90/70，**等于没修**。实测（B 级）：用部署侧生效配置重跑误报帧
#      `tests/fixtures/bright_false_result_20261115.png` 与 `temp/_live/a4.png`，
#      `selected_slots()` 依旧返回 `[1]`（仓库配置下是 `[]`）。
#      ⇒ 新增 `entry.migrate_enemy_bars_thresholds()`，仿
#      `migrate_scroll_calibration()` 的范式：`_marker_schema` 版本号 +
#      「数值仍等于历史默认值才覆盖」逐键判断（用户自调过的值保留）。
#      判据必须是**数值**而非 schema —— `migrate_config()` 先跑会把
#      `_marker_schema` 当新键补进 HOME，只看 schema 会假绿。
#      迁移后实测：误报帧 0 张仍误报，真值帧 `now3.png` 仍读 `[3]`。
#   测试：`TestSelectedSlots` 的尺寸断言改成读配置（不再写死 70/90），
#      新增 `test_false_positive_frames_stay_empty` 钉死 7 张误报帧必须读空；
#      新增 `tests/test_entry_marker_migration.py`（12 条）钉死迁移的三条行为。
#   ⚠️ 未验证边界：阈值是按 327 张**已有帧**调的，1 敌 / 2 敌 / Boss 遮标记的
#      真机场面仍未复跑；标记尺寸若因官方改版 UI 变化要重标这四个门限。
#
# v2.1.4（2026-12-10）：**选中标记改两级门限，修 card_select 相位选敌恒失败**
#   （起因：真机在**选卡界面**里点血条换目标，`play_select_enemy` 点完读不到选中框，
#     三次重试后报 `select_enemy_not_selected` —— 用户在选卡界面根本切不了目标。
#     此前 327 帧语料**全是 command 相位**，所以这个盲区从没暴露。）
#   ① 根因（B 级，同一枚「目标」标记两相位对比）：
#        command     相位 V 峰值 254 / S≈213 / area 1891
#        card_select 相位 V 峰值 179 / S≈213 / area  596   ← S 与几何尺寸**都不变**
#      选卡界面整屏压暗约 0.68 倍（全帧 V 中位 54.0 → 40.0），标记在
#      `marker_blue_v=130` 下被切成碎片（h66..76 / area 516..599），被
#      `marker_min_h=78` 挡掉 ⇒ `selected_slots()` 恒读空。
#   ② 修法：`selected_slots()` 先按严格门限读，**读不到才**退到第二级
#      `marker_blue_v_loose=80 / marker_red_v_loose=80` 再读一次
#      （`info["selected_level"]` 记 `strict`/`loose` 便于排障）。
#   ③ ★**不要**直接把 `marker_blue_v` 本身调低：738 帧全库扫描下，单套放宽 V 会让
#      7 张非战斗帧（结算水晶 `temp/_live/s10|s42|s61.png`、弹窗红框
#      `work/_live2/D_bar1.png`、`T_sprite470.png`）冒出来。
#   ④ ★**不要**同时降 S：S 两相位都是 213（早前误测「213→105」是取到了「目标」
#      白字区，白字 V=180/S=1）。降 S 会让背景连成大片，**10 张原本读对的帧反而读空**
#      （`temp/_archer_q3.png` 出现 w322/w605 巨块）。
#   ⑤ 串联后实测：8 张误报帧全空、7 张真值帧全对；真机 card_select 下
#      index 1/2/3/1 逐个选，**四个目标全部第 1 次成功**（4.5~4.8s）。
#   ⑥ 配置：`cv.json` 加 `marker_blue_v_loose` / `marker_red_v_loose` 两键。
#      部署侧**不需要**改迁移函数 —— `migrate_config()` 的 `_merge_missing()`
#      会递归补缺失键（`cv.json` 在 `CONFIG_MERGE_FILES` 里），且
#      `load_config()` 以 `DEFAULTS` 为基础，旧配置下自动取默认 80。
#   测试：`TestSelectedSlots.FRAMES` 加三张真机压暗帧（`cardsel_marker_slot1/2/3.png`），
#      新增 `test_two_tier_fallback_covers_dark_card_select`；全量 **1240 全绿（skip=1）**。
#   ⚠️ 未验证边界：card_select 下只有这一场三敌战斗的样本；1 敌 / 2 敌 / Boss 遮标记
#      的真机场面仍未复跑。
#
# v2.1.5（2026-12-13）：**`order_change` 职责收窄——只管换人面板里的点击，不管开面板**
#   （起因：用户报「先点御主技能 3、再接换人 3→4」跑不通，流程中断。
#     现场 `quests/剑冠武藏/skills/wz_jg_s1.json` 第 4/5 原子：
#       use_master_skill{skill:3} → order_change{from:3,to:4}）
#   ① 根因（B 级，真机 trace + 真帧）：御主礼装「换人服」那个技能**本身就是 toggle**。
#      第 4 个原子点完，前后排选择框已经在屏上；旧 `play_order_change` 却**无条件**
#      再 `play_master_skill` 一次 → 第二下 `master:open` 把面板点**关** →
#      随后 `play_master_skill` 里的 `_wait(("command",), 30s)` 在换人面板上永远
#      等不到 command（该面板相位归类是 `other`，bright 0.114 < `overlay_bright_min`
#      0.16）→ 30 秒后 `master_panel_not_open` → 计划中断。
#      同病：`quests/枪冠借两宝红宝具/skills/qg_s1.json` 第 3/4 原子。
#   ② 修法（用户 2026-12-13 拍板的口径）：**开面板不归 order_change 管**。
#      面板可能来自御主礼装「换人服」、从者技能、甚至场地/礼装效果——这些都写成
#      **前置原子**（它们只管按下去）。`order_change` 只做一件事：
#      **面板在屏 → 点 from → 点 to → 点「进行更替」**。
#      · `keymap.order_change.master_skill` 键**删除**（老 keymap 里残留的会被忽略）；
#      · 面板不在屏 → 新失败码 `order_change_panel_not_open` 停手，
#        **一个槽位都不点**（那两个坐标在战斗画面上是从者立绘，点中会弹「宝具详细」）；
#      · 点槽位前用新判据 `pd.order_change_score()` **确认面板真的在屏上**，
#        有界等待（`SWAP_PANEL_TIMEOUT_S=6.0` / 轮询 `SWAP_PANEL_POLL_S=0.35`）。
#      · 预检 `_preflight_atoms` 同步去掉 `master_skill` 必填项（slots/confirm 仍必填）。
#   ③ 新判据（B 级，真机帧实测）：模板 `anchors/order_change_title.png`（34x686，
#      纯文字带「请从首发成员和候补成员中，分别挑选1名想要交换的成员」，
#      从真面板帧 (470,188) 裁），区域 (430,175)-(1180,240)：
#        正样本 62 张面板帧**全部 ≥0.939**（多数 1.000）；
#        真负样本 682 张（work/ tests/ quests/ 全部 1600x900 帧）**最高 0.452**
#        （`tests/fixtures/support_frame_0908_ref.png`），第 2 名 0.392 ⇒ 阈值 0.70 余量 0.239。
#      ★该面板的相位归类是 `other`（bright 0.114），**不能**拿 popup 判据去等它。
#   ④ 配置：`cv.json` 的 `screens.popup.variants.default.elements` 加 `order_change`
#      元素（template/region/tpl_score 三键）；`phase_detect._REGION_ATTRS` 加
#      `order_change_region`（否则换分辨率不缩放）；`docs/THRESHOLDS.md` 由
#      `threshold_ledger.py --write` 同步。
#   ⑤ 收尾复检（确认键按下后拍一帧看面板是否消失）**只记证据、不判失败** ——
#      换人动画/网络抖动都可能让面板多留一会儿，为它加一条中断路径就等于把刚修掉的
#      「误中断」换个位置再犯一次。
#   ⑥ **顺带修掉提取器的同链路缺陷**（`runner/record_to_atoms.py`）：`master_skills.open`
#      =(1508,372) 与 `master_skills["3"]`=(1370,382) 只差 **138.4px**，而
#      `skill_key_tol` 默认 **140** ⇒ 两个容差圈**互相重叠**。旧实现"先判 open、
#      再判技能"，于是面板已开时**点准**技能 3 会被判成"又点了一次展开按钮"，
#      整段提取失败（atoms=[] + 两条 unmapped）。真机录像 S2 没暴露，只是因为那次
#      点偏了 26px（(1352,397)，离 open 158.9 > 140）——**不是判据对，是运气好**。
#      ⇒ 改成"最近的那个说了算"（`_nearest` 一次取全部候选，含 open）。
#      ★不能简单把"技能键优先"提前：那样在 open 上连点两下会被翻成
#      `use_master_skill{skill:3}` —— 凭空造一个没录进去的原子，比拒提更糟。
#      面板已开时命中 open = 把面板点关，录制里没有对应原子 → 仍然拒提。
#   测试：新增 `tests/test_order_change.py`（20 条），把"面板已在屏时恰好三下点击"
#      "面板不在屏时一个槽位都不点""即使面板不在屏也不许自己开面板（打桩成调用即
#       AssertionError）""缺 slots/confirm 仍 fail-closed""预检不再要求 master_skill"
#      "老 keymap 残留 master_skill 被忽略"逐条钉死；真面板/关闭帧入库
#      `tests/fixtures/order_change_{panel,closed}_20261111.png`。
#      另加 `test_full_chain_taps_match_real_trace`：用御主技能面板帧 + 换人面板帧
#      把原子4/5 **整条链**跑一遍，断言点击序列与真机标定 trace 逐点相同
#      `(1508,372) (1370,382) (671,433) (921,433) (795,785)`。
#      `tests/test_record_to_atoms.py` 加 `TestMasterOpenVsSkill3Ambiguity`（6 条），
#      含"几何重叠这个前提还在不在"的自检与"连点展开不许造原子"的反向守护。
#      全量 **1266 全绿（skip=1）**。
#   ⚠️ 未验证边界：改完**没有**真机复跑 wz_jg_s1（跑一次要一管 AP）。离线已验的是
#      "真面板帧 → 恰好三下点击""关闭帧 → 停手且零点击""面板帧不被闸门3 拦"
#      "原子4+5 串联的点击序列与真机标定 trace 逐点相同"。
#      真机上「从者技能开面板」这条路径没有样本（本次只删掉了对御主技能的绑定，
#      该路径理论上现在能走，但没实测过）。
#      `wz_jg_s1` 的 `from=3 → to=4` 里 3 是**前排**、4 是**后排**，符合面板语义；
#      但该关卡这次没跑，换人后的阵容变化对后续原子的影响（技能 CD/目标是否还成立）
#      未复核——那属于关卡数据层面，不是本次执行器改动能覆盖的。
#
# v2.1.6（2026-12-16）出卡解析 + 源码版画面库预检：
#   ① strategy.resolve 同一宝具位一轮只能用一次：role=np 自动=首个未占用就绪位
#      （np1→np2→np3）；指定 npX 未就绪或已被占用→回退首个未占用就绪位；any_np
#      兜底与乐观点击同样跳过已选。旧实现两行「np 自动 any」在 np1/np2 都就绪时
#      都解析成 np1 → 同坐标连点两次（FGO=反选）→ 只剩普通卡 → 卡死选卡 20s 后
#      纠正逻辑只补普通卡 → rc=6。真实现场：术冠借水摩根 T3，20261216_084709。
#      回归：tests/test_strategy.py 新增 6 条（两/三行自动分配、未就绪回退、
#      指定偏好被占用回退、不盲点已用位、any_np 兜底不复用）。
#   ② runner/cv.py 的 check_templates / preflight 相对模板路径改按工程根解析
#      （resolve_path），不再依赖进程 cwd。旧实现源码版从 gui/ 启动（run_gui.bat
#      不切目录）时误报「必需模板缺失 4 个」并拒跑。回归：tests/test_cv.py 新增
#      test_preflight_independent_of_cwd。
#   ⚠️ 未验证边界：单测全绿（B）；真机验证待本包
# v2.1.7（2026-12-16）出卡槽三栏兜底：
#   ① DslCardsDialog 把「缺失时（兜底链）」单行输入框改为三栏下拉（第2栏→第3栏→
#      第4栏保底），主选 + 三栏 = 最多 4 档；每栏可选 宝具/红卡/蓝卡/绿卡/任意卡
#      以及兼容旧计划的 停手/跳过/（不设）。旧单档链原样落在第2栏，旧多档链按顺序
#      铺到三栏，超出 3 档或非法 token 原样保留在链尾，打开→不改→保存不产生假 diff。
#      写回仍走 dsl_edit.apply_chain_text；执行器 strategy.resolve 本来就支持多档，
#      不改执行器语义。
#   ② 预览实时提示三色卡覆盖：主选(any/color)+三栏能保证命中的红/蓝/绿未全包时
#      标「⚠ 未覆盖：…」，全包标「✓ 三色卡全覆盖」。
#   ③ package/smoke_exe.py 冒烟清理改为 taskkill /F /T 杀进程树，防止解包进程
#      残留成单例导致下次冒烟报 already_running。
#   回归：test_gui_dsl_wiring 新增三栏往返/旧链兼容/覆盖提示；test_gui_dsl_buttons
#      适配新控件；test_dsl_model 修 pick 原子定位假设（术冠 T1 先展开技能模板）。
#   ⚠️ 未验证边界：逻辑级单测通过；三栏下拉的界面观感/交互未截图实点（E）。
# v2.1.8（2026-12-16）「兜底链…」按钮也改三栏下拉：
#   ① 主窗口「兜底链…」按钮（on_edit_chain）原先仍弹 QInputDialog 手填输入框；
#      改为 FallbackDialog：与「出卡槽…」同一套三栏下拉（第2/3/4栏），选项仅
#      宝具/红卡/蓝卡/绿卡/任意卡（兼容旧计划保留 停手/跳过/不设），不可手填；
#      旧超长/非法链原样保留在链尾，预览同样显示三色卡覆盖提示，取消不改计划。
#   ② 下拉与覆盖计算复用 app2.FALLBACK_CHOICES / card_color_coverage。
#   回归：test_gui_dsl_wiring 新增 3 条 FallbackDialog 测试；test_gui_dsl_buttons
#      两条按钮测试改 patch FallbackDialog。
#   ⚠️ 未验证边界：逻辑级单测 + 离屏渲染（下拉框不可编辑）；未真机手点（E）。
# v2.1.9（2026-12-16）出卡槽「宝具位」下拉归位：
#   ① DslCardsDialog 的「宝具位」np 下拉 setCellWidget 列号从 4 改回 3。
#      v2.1.7 加三栏兜底后列序为 角色0/纹章1/颜色2/宝具位3/第2栏4/第3栏5/第4栏6，
#      旧代码仍写列4 → 宝具位整列空白、第2栏位置被 np 下拉占用，被顶掉的控件
#      残影还会叠到首行角色格上（用户截图：np1 压在 np 上、第2/3行无宝具位可选）。
#   ② 宝具位选项本来就是 自动(不写 np 键)/np1/np2/np3，归位后三行各自独立可选。
#   回归：tests/test_gui_dsl_wiring.py 新增
#      test_table_widgets_sit_in_their_declared_columns（逐行校验 7 列控件归属、
#      宝具位选项内容、三行原样往返）。
#   ⚠️ 未验证边界：全量单测通过；界面位置由控件归属断言验证，未真机手点（E）。
# v2.1.10（2026-12-16）默认内置关卡更新为 2.1.9 运行目录调优后的版本：
#   ① 把 `<app-dir>\quests`（2.1.9 运行目录，用户真机调过的关卡）
#      同步进开发版 `quests/`：9 关（剑冠武藏 / 弓冠借提妈 / 月光学姐杀狐2T /
#      术冠借水摩根 / 杀冠亚兹拉尔-借杀狐 / 枪冠借两宝红宝具 / 狂冠海叔借水呆 /
#      通用三面 / 骑冠诺亚）的 battle.dsl.json / support_ref.json / quest.json /
#      关卡模板更新，重编译 plan.ir.json；「狂冠海叔」更名「狂冠海叔借水呆」
#      （旧目录删除，新增 quest.json / waves.json / support_ref.json）；
#      术冠借水摩根同时收进 19:26~19:28 的改动（apple silver、从者3技3 target 3）。
#   ② 迁移尺子的 3 项看门狗断言按用户裁定改为「IR 与 DSL 同步 + 不可复现/调优
#      清单钉成现状」：plan.json 只是迁移前旧原件，battle.dsl.json 才是唯一入口。
#      - tests/test_fold_audit.py：已知不可复现模板清单 2 条（剑冠 jgwz_s1 manual
#        15→9；骑冠 qgnoah_s1 fold 7→10）；fold 9 / manual 4（通用三面 ×3 + 剑冠）。
#      - tests/test_plan_equivalence.py：已知调优不等价 6 关钉成清单，其余仍须等价。
#   ③ 重新生成 package/assets_manifest.json（422 个资产，含新增关卡文件与新哈希）、
#      _version_info_gen.py、modules.json，出包 Emu-Script-v2.1.10-portable.exe。
#   ⚠️ 未验证边界：离线单测全绿 + 冒烟/验收 PASS（B）；2.1.10 包内新关卡未真机实跑
#      （E）。另：seed 的「不覆盖用户改过的文件」语义未改 —— 老 HOME 里被改过的
#      旧内置文件不会被 2.1.10 覆盖，只对全新 HOME / 缺失文件生效（A，读
#      package/entry.py::seed_data）。
# v2.1.11（2026-12-29）助战选择滑动由「一次两栏」改为「一次一栏」：
#   ① 用户反馈（「窗口不是正好三栏，有时会错过正确的助战」）：一次滑两行时，
#      若可见窗口不足三栏，相邻两帧可能没有整行重叠，中间行被整段跳过。
#      battle_loop.SUP_SCROLL_LEAD_PX 495→247（≈1×ROW_GAP），keymap
#      support_scroll_down [1100,780,1100,533] / up [1100,533,1100,780]，
#      support_scroll_schema 6→7；一次一行后，窗口露出 2 栏或 3 栏都至少重叠
#      1 整行，不会整行跳过。
#   ② support_max_scrolls 默认 40→80（一次一行，保持与 v6 两行/40 次同等覆盖）；
#      entry.migrate_scroll_calibration 升到 v7：旧默认 v6 坐标换成 v7、旧默认
#      上限 40 升到 80，用户自定义坐标/上限保留；改前备份 keymap.json.bak-*。
#   ③ 离线全量测试 1291 绿（skip=2）+ 冒烟/验收 PASS（B）；真机单行位移未实测
#      （E）——247px 是按 v6 实测曲线（3000ms 下拖动≈位移、+3~8px 偏差）外推的
#      D 级值；若真机偏差大，只改 keymap 两坐标（保持互逆）即可，不必改代码。
#   ④ 重新生成 package/assets_manifest.json / _version_info_gen.py / modules.json，
#      出包 Emu-Script-v2.1.11-portable.exe。
# v2.1.12（2026-12-29）助战错选根因修复（用户反馈「杀狐被选成烟雾镜」）：
#   ① 现场（09:38，gui_log_20261229_092530.txt）：好友名「饿时知道吃饭」在列表
#      里同名出现两次（一次挂杀狐、一次挂烟雾镜）。name 模式只比御主名+头像粗门
#      （0.30），错的那行名字 IoU/CC 0.967/0.930、头像 0.325 擦线过门 → 误点烟雾镜；
#      头像门已标定不能抬高（硬负 0.648 > 硬正 0.610，见 SUP_PORT_MIN 注释）。
#   ② save_support_ref 现在**任何 mode 都存「从者名条」**；_scan_support_page 在
#      name 模式若带该模板就做 AND 门（复用 _servant_score / SUP_SERVANT_TH=0.70，
#      同从者 0.862~0.954 / 异从者 ≤0.484）。旧参照无 servant_png → 跳过（零回归）。
#   ③ 月光学姐杀狐2T 参照改存 mode="servant"（从 09:33 保存帧行2 裁从者名条），
#      运行目录与仓库 seed 同步；GUI 保存仍写 name 模式但同样带从者名条门。
#   ④ 离线单测更新/新增（同名不同从者必须 fail-closed）；真机待验（E）。
# v2.1.13（2026-12-29）助战参照统一为唯一判定流程（schema v3，用户要求
#   「要把整个助战参照判定流程全部统一更新到只有一个最新的」）：
#   ① 去掉「按好友名 / 按从者」双轨与「礼装必须一致」开关——名字横幅
#      (IoU≥0.82 & CC≥0.86) + 头像(≥0.30 粗门) + 从者名条(≥0.70) + 礼装
#      (各槽≥0.85) 全部 AND，任何关卡同一口径。
#   ② save_support_ref 去掉 mode/require_ce 参数，四类模板缺一即拒绝保存；
#      support_ref.json 写 version=3（不再写 mode/require_ce/name_win）。
#   ③ load_support_ref 只接受 version=3 且四类模板齐备，否则返回 False 并把
#      具体原因写进 support_ref_error()；_support_select 与开始前检查遇到
#      不合规参照一律**中止并写明报错**（缺哪个模板/版本不符/解析失败）。
#      GUI 去掉「礼装必须一致」勾选框，日志统一打名字/头像/从者/礼装分数；
#      runner/save_support_ref.py 去掉 --by/--require-ce。
#   ④ 运行目录与仓库：月光学姐杀狐2T 参照升 v3（唯一带从者模板的旧参照）；
#      其余旧参照缺从者名条，保持原样，运行时中止并提示重存。
#   ⑤ 离线单测全量更新后全绿；真机待验（E）。
VERSION = "2.1.13"
VERSION_NAME = "第32轮补丁13：助战参照统一为唯一判定流程（v3，不合规中止并报错）"
VERSION_DATE = "2026-12-29"

# 适配分辨率（用户需求 2026-09-19）：本工具全部坐标/阈值/模板都按雷电模拟器
# **1600x900** 画面标定（adb 注入坐标同此坐标系）。若模拟器分辨率不是 1600x900，
# 所有点击坐标与判据区域都会失配 → 必须重标定。故在版本栏显式提示。
RESOLUTION = "1600x900"
RESOLUTION_NOTE = "适配分辨率 %s（改分辨率需重标定坐标与模板）" % RESOLUTION
VERSION_BANNER = ("v%s · 适配分辨率 %s · %s"
                  % (VERSION, RESOLUTION, VERSION_DATE))
