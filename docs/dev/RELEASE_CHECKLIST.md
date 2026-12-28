# 发行版发布验收清单（docs/dev/RELEASE_CHECKLIST.md）

> 每次出包照此逐项勾选；**任一项 FAIL 即不得交付**。
> 本次记录：**2026-09-19 凌晨 · v1.27.1 · 出包成功 + 真机验证通过**
> 产物：`package/dist/Emu-Script-v1.27.1-portable.exe`（118.2 MB）
> SHA256：`dea5ddb9d0043ebf2535ee5b1dee7000fbb2b19131aa28c6da5224726d95b4ca`
> 构建：HEAD `c610a6fe` · PyInstaller 6.22.3 · PySide6 6.11.2 · opencv 4.7.0.72 · numpy 1.24.4

> **最近一次：2026-12-14 · v2.1.5**（`<app-dir>\Emu-Script-v2.1.5-portable.exe`，
> 127,812,671 B / 121.9 MB，SHA256 `3ad1f3cacb96460c2d3b7901ef5075cd1815bc30df08a88f53843a9d44bf26f0`）
> · HEAD `310a05d`（tag `v2.1.5`）· 离线全量 **1266 全绿（skip=1）** · 冒烟 **PASS**
>   （cold_start 3.94s，`BOOT ok`，无顶层异常，PE 子系统 2）
> · `accept_exe.py` **6/6 PASS**（L13 无控制台 / L11 保留用户数据 / L12 修复缺锚点 /
>   L10 缺项拒绝启动 / L14 零源码改动）
> · 资产清单 **408 文件**（新增 `anchors/order_change_title.png`；包内 `cv.json` 已含
>   `order_change` 元素，region `[0.26875,0.194444,0.7375,0.266667]`，阈值 0.70）
> · 本节以下勾选记录仍然停留在 v1.27.1，**不要当成 v2.1.5 的验收证据**。

> 上一版：2026-12-10 · v2.1.2（`Emu-Script-v2.1.2-portable.exe`，127,763,848 B / 121.8 MB，
> SHA256 `7c8ea26a56b552a5ee87240c9c0b588b0e547a6d39d22a5ebb9f29ad4bd73d01`）

## 0. 前置（源树）

- [x] `git status --short` 只显示 `package/`（未跟踪）与 `docs/dev/RELEASE_PORTABLE_EXE_PLAN_V2.md`
      → **工程本体零改动**（另有一处 `quests/狂冠海叔/plan.json` 为用户侧改动，非本次）
- [x] 打包前跑离线测试：**239 通过 / skip=1**（baseline 报告存 `build_reports/baseline_*.json`）

## 1. 出包

- [ ] 打包**前**记基线：`py -3.10 package\record_baseline.py`
      （★必须在本步之前完成所以源码改动；L14 的语义是"**打包过程**没改源码"，
       基线过期会把正常改源码报成 L14 假 FAIL，见 record_baseline.py docstring）
- [x] `package\build_exe.bat` 退出码 0
- [x] `package\dist\Emu-Script-v1.27.1-portable.exe` 存在
- [x] `package\dist\SHA256.txt` 与 exe 实际哈希一致（已核对）
- [x] `package\build_reports\build_*.json` 已生成（体积/哈希/HEAD/依赖）

## 2. 机器判定（自动化）· `package\smoke_exe.py`

- [x] **PASS**
  - [x] `pe_subsystem == 2`（GUI 子系统 = 无控制台窗口）
  - [x] `boot_ok_in_log == true`（bootstrap.log 出现 `BOOT ok`）
  - [x] `bootstrap_error_logs == []`（无顶层异常）
  - [x] `cold_start_s ≈ 3.0–3.3s`（单文件解包，符合预期）

## 2.5 数据落盘验收（A2，2026-09-21 新增）· `<exe> --selftest-import`

背景：2026-09-21 报障"exe 版导入 record 报 FileNotFoundError(2)"。根因是
`entry.patch_paths` 的 `wrap1` 只映射第一个位置参数，`os.replace/os.rename/
shutil.copy*` 的目的地仍指向 `_MEIPASS`——**运行时新建的关卡**在包里没有对应
目录即抛错；**包内已有的关卡**则文件被搬进临时目录、退出即静默丢数据。
L1–L14 全绿也漏掉了它（都是围绕 seed 出来的老关卡，从不触发原子写路径），
故补这条**专用验收**（纯数据路径、无 GUI、无模拟器，几秒完成）：

- [x] `<exe> --selftest-import` 退出码 0、日志 `SELFTEST-IMPORT PASS`
      ★ 实测坑（2026-12-14）：默认端口 51234 被在跑的实例占住会 FATAL 退出，
      用 `EMU_SINGLETON_PORT=51299 <exe> --selftest-import` 可绕开，**不要杀用户的实例**
- [x] 报告 `<HOME>\runner\out\selftest_import.json` 中
      `checks.quest_profile.json / quest_battle.dsl.json / quest_plan.ir.json /
      store_in_home / store_not_in_bundle / segments_parsed` 全为 true
      （`store_not_in_bundle` 是关键：证明段库没有写进 `_MEIPASS`）
      ★ v2.0.9 起 `create_quest()` 默认建 DSL 骨架，不再写 legacy `plan.json`，
      故断言从 `quest_plan.json` 改为 `quest_battle.dsl.json` + `quest_plan.ir.json`
      （用例名里的 `.` 会原样出现在 key 里，见 `entry.py` 的
      `res["checks"]["quest_%s" % rel]`）
- [x] 自检用完自动删除临时关卡 `_selftest_import_*`（加 `--keep` 可保留排查）

## 2.7 启动链（桌面快捷方式 → 官方 adb 启动器）· 2026-09-21 新增

背景：本机只用官方 platform-tools 37.0.1 的 adb（`<platform-tools>\`），
由 `package\launcher\` 下两个 bat 负责"切官方 server → 等设备 → 拉起最新 exe"。

- [ ] 出包**后**确认桌面快捷方式仍指向启动器（不是直接指 exe）：
      `Target = <platform-tools>\launch_emu_with_official_adb.bat`、`WindowStyle = 7`
      （直接指 exe 会绕掉"确认 5037 上是官方 adb"与"最多等 60s 设备就绪"两道护栏）
- [x] ~~顺手把快捷方式 `IconLocation` 指到**本次新出的** `Emu-Script-<版本>-portable.exe,0`~~
      **2026-12-04 起不再需要**：`build_exe.bat` 的 [4.5/6] 步会用 `package/extract_icon.py`
      从刚出的 exe 抽出 7 个尺寸写进 `%DIST%\emu.ico`，快捷方式固定指
      `<app-dir>\emu.ico,0` —— 出包不改快捷方式，删旧 exe 也不会白纸。
- [ ] 若本轮改过 `package\launcher\` 下的 bat：**复制到 `<platform-tools>\`**
      （源↔运行副本不会自动同步；`fc /b` 可判漂移），详见 `package\launcher\README-launcher.md`
- [ ] **不需要**因为换版本而改 bat —— 它按 mtime 取 `dist` 里最新的
      `Emu-Script-*-portable.exe`（实测：bat 自 09-19 未改过，20:47 拉起的是当天新的 v1.27.2）

## 3. 离线验收（L1–L4 / L6 / L10–L14）· `package\accept_exe.py`

- [x] **L13** 无控制台（PE 子系统 = 2）
- [x] **baseline** 正常启动，冷启 ≈3.0s
- [x] **L11** seed 不覆盖用户数据（改 `quests/骑冠诺亚/plan.json` 后重启，改动保留）
- [x] **L12** 指纹补种（删 `anchors/attack_disc.png` 后重启，自动补齐）
- [x] **L10** 禁止区退化拦截（`EMU_SKIP_SEED=1` + 删 `anchors/friend_request_title.png`
      → **未进入 GUI**、自检 `ok=false` 且命中该缺项）
- [x] **L14** 零源码改动（6 个安全相关文件 SHA256 与 baseline 一致）
- [x] **L1** 双击无控制台、GUI 出现、标题含 `v1.27.1`（冒烟 + 自检脚本均证实）
- [x] **L2** 关卡列表含 4 关（狂冠海叔 / 娄希三宝具 / 骑冠诺亚 / 月光学姐杀狐2T）；
      `--selftest-dry` 实测 `quests=4`，纹章库/模板加载无报错
- [x] **L3** `<exe目录>\runner\out\gui_log_*.txt` 生成；`quests\` 已解包（339 文件）
- [x] **L6（部分）** 计划保存/载入经 `--selftest-dry` 实测通过
- [ ] **L4** dry 演练完整走通（**待游戏处于战斗/选卡界面**）

## 4. 真机验收（需模拟器在线）

- [x] **L5（真机验证通过，含完整结算链路）** 冻结 exe 实跑两场并到结算：
      - 单场（狂冠海叔，助战界面起手）：`助战匹配 名字=1.00/头像=0.99 → 点(700,346)` →
        `开始任务` → `已进入战斗(command)` → `段 S1` 15 手势逐条 `[验证] 已生效` →
        `段 S1 退出确认：card_select` → 手牌 5 张全 `1.00` 识别 →
        `出卡解析 np2+np3+blue` → 出卡 3 张 → `战斗 1 结束 rc=0`；
      - **连播 2 轮**（狂冠海叔）：战斗1 `rc=0` → **结算链路**（未知面板→通用处置→
        战利品页『下一步』→ **检测到连续出击弹窗** → `连续出击 tap(1042,723)`）→
        重新匹配助战（行2 名字=0.81/头像=0.81）→ 战斗2 `rc=0` →
        **羁绊等级提升面板**也正确处理（点 (800,450)）→ `循环完成：2 次战斗`；
      - 全程 **0 次截图失败 / 0 异常**（`grep` 计数为 0）。
      - 证据：`<home>/runner/out/gui_log_*.txt` + `selftest_live.json`
- [ ] **L15** 好友申请界面闭环——**本轮未能触发**：该轮助战**恰好是好友**（好友不会弹
      "是否发送好友申请?"）→ 界面未出现（原始日志确认：全文仅**启动横幅版本说明**里
      含"好友申请"字样，无处置行）。**行为正确**（未误点任何申请键）。留待遇到非好友助战时验证。
- [ ] **L8** 关卡管理闭环（新建 → 存计划 → 重启 → 复制 → 删除并可在 archive 恢复）
- [ ] **L9** 纹章标定闭环（需游戏停在选卡界面：抓帧 → 填 5 槽 → 应用 → dry 解析正确）

### 本轮 live 暴露的 rc=2 归因（2026-09-18，已用数据核对，**不是打包问题**）

| 核对项 | 结果 |
|---|---|
| 段库 `狂冠水C.json` | 与开发版**哈希一致** → 导入脚本无误 |
| `gui/keymap.json` | 与开发版**哈希一致** |
| `plan.json` 的 `sequence` | 与开发版**一致**（仅 loop.count 被 live 自检 30→1） |
| exe 实际注入的 15 个坐标 | 与段库记录**逐一相同**（103,732 → 1416,756） |
| 失败点 | `段 S1 退出校验超时：期望 card_select，最后阶段=command`（段尾攻击未触发选卡） |

**归因** = **起手画面状态不匹配**，而非数据/代码差异：
- 工程代码与数据在冻结 exe 中与开发版逐字节一致（L14 哈希对照 + 上述比对）；
- 开发版流程由人工把游戏摆到正确界面后才运行；`--selftest-live` 是"不管当前画面直接注入
  固定段"，且本轮**连续两轮 run 打断了同一场战斗**，起手相位已漂移；
- 因此该 rc=2 不能作为发行版缺陷结论，需在"从助战界面重新开一场"的干净状态下复验。

**待复验**：把游戏放回助战界面 → 用 `--selftest-live`（或常规 GUI live）跑同一关，
确认 `段 S1` → `card_select` → 出卡 → 结算一路通过。

> §4 未完成项需用户在场配合（把游戏停在对应界面 / 授权注入点击）。

## 4.5 ★ 焦点抢占问题（用户 2026-09-19 报告）——已定位并修复、已实测验证

**现象（用户报告）**：exe 运行期不断弹出 adb 窗口并强制置前，导致 Windows 其它窗口
全部失去活跃、几乎无法同时做别的事。

**根因（代码 + 句柄双重取证）**：
- 工程唯一的注入点 `runner/adbwrap.py:54` 用 `subprocess.call([adb.exe, ...])` 截图，
  **未设置**任何窗口抑制（全工程 `creationflags`/`STARTUPINFO` 出现次数 = 0）；
- 打包 exe 为 **GUI 子系统**（无控制台），而 `adb.exe` 是控制台程序 → Windows 为
  **每个** adb 子进程新建控制台窗口 → 新窗口被系统置前 → 抢焦点；
- 开发版无此现象：`python.exe` 本身是控制台程序，子进程**附着**已有控制台，不新建窗口。

**实测证据（可见控制台窗口枚举，2026-09-19）**：

| 版本 | 20 秒内可见 `ConsoleWindowClass` 窗口 |
|---|---|
| 修复前 | **8 个**（7 个标题为 `<LDPlayer-root>\LDPlayer14db.exe`） |
| 修复后 | **1 个**（仅用户原有的 Windows PowerShell） |

**修复**：新增 `package/rthook_subprocess.py` —— 包装 `subprocess.Popen`，对子进程统一加
`CREATE_NO_WINDOW`（0x08000000）+ `STARTUPINFO(SW_HIDE)`；**不改工程源码**。
仅当"父进程确实没有控制台"时启用（开发态行为零变化）；`EMU_SUBPROCESS_HIDE_WINDOW=0` 可关。

**回归**：修复后冒烟 PASS（无控制台/`BOOT ok`/冷启 3.2s/零错误）+ 验收 L10–L14 全 PASS，
截图/注入链路功能未受影响（GUI 轮询持续截图无失败）。

## 4.6 ★ adb 换官方 37.0.1 + 启动期 server 治理（2026-09-19 凌晨）——已完成、全部 PASS

**目标**：摆脱雷电自带 adb（官方 r34.0.4 原版）在本机偶发的 `0xC0000409`（`ucrtbase.dll`、
偏移 `0x0009eddb`；升级前 30 天 29 起，几乎全在 07:00–07:45），并消除启动期 adb server 争抢。

| 项 | 结果 |
|---|---|
| 新 adb | `<platform-tools>\adb.exe` = 官方 **37.0.1**（`Pkg.Revision=37.0.1`），签名 `Valid / Google LLC`，SHA256 `b4a6b455…6b3f` |
| 配置（**不动工程代码**） | exe 版：`package/dist/adb_path.txt`；开发版：`setx LDPLAYER_ADB`（已落 `HKCU\Environment`） |
| 全机 server | **单一**，可执行路径＝官方；9 分钟轮询中 server PID 恒定、零版本翻转（旧客户端因协议版本同为 41 不会顶掉它） |
| 残留进程 | 5038 上的“多余 adb”查明＝**本工程 temp 副本自身遗留**，已清除；被动观测 6 分钟仅雷电前端 `dnplayer.exe` 调用过自带 adb（`get-state`） |
| 启动顺序 | 三个自启位置（`Run`×2 / `启动` 文件夹 / `schtasks`）**均无**本工具自启项 → “先开雷电、进桌面、再点脚本”结构上已满足 |
| 服务建议 | `LDPlayerSvr`（来自 LDPlayer9）**不动**：无子进程、不在 adb 调用链、停用需管理员且收益≈0 |
| 离线测试 | `Ran 239 tests … OK (skipped=1)` |
| 冒烟 | PASS：`pe_subsystem=2`、`no_console=True`、`cold_start=3.04s`、`boot_ok=True`、零 bootstrap 错误 |
| 离线验收 | L10–L14 **全 PASS**（`baseline_start cold=2.61s`、L14 `不一致=无`） |
| exe 启动自检 | `selfcheck_*.json`：`adb=<platform-tools>\adb.exe`、`adb_exists=true`、`ok=true` |
| 真机 live | **PASS**：`ok=true`、`save_ref=ok`、`BOOT/support_scan/team_start/inject_tap` 全 True、`friend_req_wrong=False` |

**两处旧记载修正（详见 `docs/dev/REPORT_20260919_adb_switch_and_startup_order.md`）**：

1. **无提速**：同条件 A/B（各 `kill-server`→`start-server`→预热→15 帧）旧 **677.1ms** / 新 **700.7ms**，
   差异在噪声内；`screencap -p` 的 PNG 编码在**设备侧 adbd**，PC 端换版不可能 0.80→0.44。
2. **`rc=6` 非 adb 问题**：live 第 2 场回合 1 清场 → 游戏进掉落界面（留帧＝「请点击游戏界面」+ 概念礼装
   「卡吕冬的皮毛」）→ 脚本等下一回合 `command` 阶段而 `after_cards_timeout`。
   **遗留**：整场连播到 `rc=0` 未拿到（需游戏回到关卡选择界面后重跑；彼时游戏停在掉落界面，未代为点击）。

## 5. 本次已验证的"发行版真实跑通"证据

| 证据 | 内容 |
|---|---|
| `build_reports/smoke_*.json` | 无控制台、BOOT ok、冷启 3.0–3.3s、零错误 |
| `build_reports/accept_*.json` | L10–L14 全 PASS |
| `<home>/runner/out/selftest_dry.json` | 冻结 exe 内：`quests=4`、选关成功、BattleLoop 启动、**截图读写全部成功**（写入 `runner/out/loop_*/...`），随后按开战前检查正确停手（当时游戏在模拟器主页 `phase=other`） |
| `<home>/runner/out/rthook.log` | `fixed=18/18`（模块 `__file__` 布局修正全部生效） |
| `<home>/runner/out/selftest_live.json` | **2026-09-19 真机 live**：`ok=true`、`save_ref=ok`、`quest=狂冠海叔`、`inject_tap=true`、`friend_req_wrong=false`（`rc=6` 归因见 §4.6） |

## 6. 交付物

- [x] `Emu-Script-v1.27.1-portable.exe`
- [x] `SHA256.txt`
- [x] `README-发行版.md`
- [x] `RELEASE_CHECKLIST.md`（本文件）
- [x] `build_reports\build_*.json` + `smoke_*.json` + `accept_*.json`
- [ ] 上一版 exe 保留（回滚点）——**本版为首次成功出包，暂无上一版**
- [x] 交付 exe 备份到工程外：`<workspace>\temp\_cleanup_20260919\`（exe + SHA256.txt；含**焦点修复**版）
- [x] **`package/dist/*.exe` 不入 git**（118MB 二进制，避免仓库膨胀；构建链 + 报告已入库）

## 7. 回滚

- 新版异常 → 直接换回上一版 exe 即可（数据目录向后兼容：seed 只增补、不删用户数据）；
- 若需连数据一起回滚，先备份 `quests\`、`work\`、`gui\keymap.json` 再操作。

## 8. 排障用逃生阀（文档化）

| 环境变量 / 文件 | 作用 | 何时用 |
|---|---|---|
| `LDPLAYER_ADB` / `LDPLAYER_SERIAL` | 指定 adb 路径 / 设备序列号 | 换模拟器安装位置 |
| `<exe目录>\adb_path.txt` | 同上（对 exe 生效；两行＝路径 + 可选 serial） | **本机当前用它指向官方 `<platform-tools>\adb.exe`** |
| `EMU_SINGLETON_PORT` | 覆盖单实例锁端口 | 自动化测试与真实实例并存 |
| `EMU_SKIP_SEED=1` | 跳过"包内数据补齐" | 仅验收/排障（验证缺文件时的拒绝启动行为） |

**adb 回退（30 秒）**：删 `package\dist\adb_path.txt`（或改回 `<LDPlayer-root>\LDPlayer14\adb.exe`）+
`setx LDPLAYER_ADB "<LDPlayer-root>\LDPlayer14\adb.exe"` → 下次启动即回雷电自带 adb。

**本机默认入口（2026-09-19 起）**：桌面快捷方式 `Emu-Script 刷本计划器.lnk` 已指向
`<platform-tools>\launch_emu_with_official_adb.bat` —— 双击即"切官方 server（必要时）→
等 `emulator-5554` 就绪（≤60s）→ 拉起 dist 里最新 exe"，脚本运行中时绝不碰 adb；
日志 `dist\runner\out\launcher.log`。回退：把快捷方式 Target 改回 exe 本身
（原 .lnk 备份见 `work/evidence-20260919-adb/launcher/desktop_shortcut_BEFORE.lnk`）。

**多开（多实例）注意（2026-09-19 实测）**：实例 N → adb 端口 `5555+2N` → 串号 `emulator-(5554+2N)`。
每个实例要**各自**开「ADB 调试」（否则不进 `adb devices`）；同号实例（雷电9 实例0 + 雷电14 实例0）
会互抢 5555；多设备下 adb 必须带 `-s`（本工程 `adbwrap` 一直带，故多开下仍只操作 `emulator-5554`）。
**多开不会夺走官方 adb server**（实测：新实例启动 / 启用 ADB / 实例重启全程 5037 owner 不变）。
详见 `docs/dev/REPORT_20260919_adb_switch_and_startup_order.md` §七。

## 9. 验收用命令

```bat
REM 冒烟（无控制台 / 冷启 / BOOT ok）
py -3.10 package\smoke_exe.py package\dist\Emu-Script-v1.27.1-portable.exe --keep-alive 25

REM 离线验收 L10–L14（在临时目录里跑，避免污染正式数据）
py -3.10 package\accept_exe.py <某临时目录>\Emu-Script-v1.27.1-portable.exe --home <某临时目录>

REM 发行版内自检式 dry 演练（冻结 exe 自己跑 GUI + 选关 + 演练，结果写 selftest_dry.json）
<exe> --selftest-dry
```
