# 交接文档：单 exe 发行版 + adb 升级（2026-09-19 存档）

> **本文件用途**：上一个对话接近上限，用新对话继续时**先读这一份**，即可无缝接手。
> 工程位置：`<workspace>\work\Emu`（git 分支 `main`，远端 `backup` = NAS）
> 写档时的状态：**v1.27.1 已出包、已提交并推送 NAS**（工程 `60581ee`）
> **2026-09-19 凌晨更新**：① 换官方最新 platform-tools —— **已完成**；② 方案 C（调整雷电启动顺序 /
> 消除 server 争抢）—— **已完成**。证据、回退、2–3 天观测判据见
> `docs/dev/REPORT_20260919_adb_switch_and_startup_order.md`。
> **下次先做**：本文档 §二 的**任务 2 剩余验收**（L8 关卡管理 / L9 纹章标定 / L15 好友申请，需你在游戏内配合）。

---

## 一、当前状态（已完成的，不要重做）

| 项 | 状态 |
|---|---|
| 版本 | **v1.27.1**（第 27 轮补丁） |
| git | 本地 = 远端 = **`bcaf13e`**（已推 NAS `backup/main`） |
| 交付物 | `package\dist\Emu-Script-v1.27.1-portable.exe`（118.2 MB，无控制台） |
| SHA256 | `dea5ddb9d0043ebf2535ee5b1dee7000fbb2b19131aa28c6da5224726d95b4ca` |
| 工程外备份 | `<workspace>\temp\_cleanup_20260919\`（exe + SHA256.txt） |
| 桌面快捷方式 | `<Desktop>\Emu-Script 刷本计划器.lnk` → 指向上面那个 exe |
| 离线测试 | 239 通过 / skip=1 |
| 冒烟 | PASS：无控制台（PE 子系统=2）、`BOOT ok`、冷启 2.8–3.3s、零错误 |
| 验收 L10–L14 | 全 PASS（详见 `package\RELEASE_CHECKLIST.md`） |
| 真机 live | 狂冠海叔**连播 2 轮 rc=0**（助战匹配→开始任务→段 S1 15 手势→选卡→出卡→结算→连续出击→羁绊面板） |
| 焦点抢占修复 | ✅ 已修并实测（可见控制台窗口 **8 → 1**） |
| 分辨率提示 | ✅ 已加（4 处显示，含 exe） |
| **adb** | ✅ **已换官方 platform-tools 37.0.1** → `<platform-tools>\`（签名 Google LLC、SHA256 `b4a6b455…6b3f`）；雷电自带 34.0.4 仅作回退 |
| **启动期 server 争抢（方案 C）** | ✅ 已治理：残留的 5038 server（本工程 temp 副本）已清除、全机单一官方 server、无任何自启项（"先开雷电再点脚本"结构上已满足） |
| 本轮验证 | 239 单测全绿 / 冒烟 PASS（冷启 3.04s）/ L10–L14 全 PASS / **真机 live PASS**（`ok=true`） |

### 本轮修掉的两个关键问题（别重复排查）

1. **焦点抢占（用户报告"adb 窗口不断弹前、独占 Windows"）**
   - 根因：`runner/adbwrap.py:54` 的 `subprocess.call` 无窗口抑制；打包版是 GUI 子系统（无控制台），
     而 `adb.exe` 是控制台程序 → Windows 为**每个** adb 子进程新建控制台窗口并置前；
     开发版是 `python.exe`（有控制台），子进程**附着**，故无此现象。
   - 修法：`package/rthook_subprocess.py` 包装 `subprocess.Popen`，统一加 `CREATE_NO_WINDOW`
     + `STARTUPINFO(SW_HIDE)`；仅当父进程无控制台时启用；`EMU_SUBPROCESS_HIDE_WINDOW=0` 可关。
   - 实测：修复前 20s 内 8 个可见控制台窗口（7 个 adb），修复后 1 个（仅用户原有 PowerShell）。

2. **打包版启动即崩（`keymap.json` 路径错）**
   - 根因：PyInstaller 把 `gui/`、`runner/` 模块**摊平**到包根 → `bridge.__file__` 少一层目录 →
     导入期读 `<_MEIPASS>/keymap.json`。
   - 修法：构建期清单 `package/modules.json` + `package/rthook_filepaths.py`（导入后修正 `__file__`
     并**按依赖序重执行**模块代码）+ 包根放一份 `keymap.json` 兼容副本。

---

## 二、下次要做的事（按优先顺序）

> **2026-09-19 用户追加裁定**：**任务 1（换官方 adb）与任务 1b（方案 C：调整雷电启动顺序 /
> 消除 adb server 争抢）不冲突，两个一起做** —— 合并为一次"adb 稳定性治理"。

> **✅ 已于 2026-09-19 01:17–01:45 执行完毕**（任务 1 + 1b 一次做完）。结果、原始证据、回退步骤、
> 后续观测判据见 `docs/dev/REPORT_20260919_adb_switch_and_startup_order.md`。**下面 ①② 两节保留作为操作留档，不要重做。**
>
> **两处旧结论已实测修正（勿沿用）**：
> 1. 单帧耗时**没有** 0.80s→0.44s 的加速 —— 同条件 A/B 复测：旧 677ms / 新 701ms（同为 ≈0.68–0.72s，
>    差异在噪声内）。机理解释：`screencap -p` 的 PNG 编码在**设备侧 adbd**，PC 端换 adb 版本不可能提速 45%。
>    **换版价值 = 摆脱 `0xC0000409`，不是提速。**
> 2. live 末段 `rc=6` **不是 adb 问题** —— 现场留帧＝游戏「请点击游戏界面」+ 概念礼装掉落画面
>    （战斗 2 回合 1 清场后进入结算，脚本在等下一回合 `command` 阶段而 `after_cards_timeout`）。
>
> **遗留一项**：本次 live 判定 PASS（`ok=true`，注入/助战/开始任务全通、未误点好友申请），
> 但"整场连播到 `rc=0`"未拿到（止于上述掉落界面）。要补 `rc=0`：把游戏点回关卡选择界面后重跑同一条命令。
> **另注**：本次结束时游戏**停在掉落界面**（点一下即可继续），未替你点击。

### ✅ 任务 1（已完成 2026-09-19）：把 adb 换成官方最新版（用户已拍板"就按 1 来做"）

**背景结论（已取证，勿重复调查）**：
- 雷电自带的 adb **就是 Google 官方 r34.0.4 原版**（数字签名 Google LLC、与官方 zip 内
  `adb.exe` **SHA256 相同** `705ddc21…a183`），LDPlayer9/14 也是同一二进制；
- 它在 Win10 上偶发 `0xC0000409`（`STATUS_STACK_BUFFER_OVERRUN`，`ucrtbase.dll`，偏移
  `0x0009eddb`），历史几乎每天 07:00–07:45 一次；**官方 change-log 未点名修复该项**；
- 脚本已容忍它（`exec-out` 不抛错 → 偶发丢一帧，不点错）；
- **实测最新官方 37.0.1 完全兼容**：能识别 `emulator-5554`、`screencap` 成功，
  且单帧耗时 **0.80s → 0.44s**（同一帧同机，需再复测确认）。

**执行步骤**：
1. 已下载（在 `<workspace>\temp\adb_compare\`）：
   - `latest.zip`（官方最新，内含 `platform-tools/adb.exe` = 37.0.1）
   - `platform-tools_r34.0.4-windows.zip`（用于留证/对照）
2. 解压官方最新版到固定位置：**`<platform-tools>\`**（新建；保持 AdbWinApi.dll 等同目录文件齐全）
3. 配置（**不改工程代码**）：
   - **exe 版**：在 `package\dist\` 下新建 `adb_path.txt`，第一行写
     `<platform-tools>\adb.exe`（第二行可选 serial：`emulator-5554`）；
   - **开发版**：设环境变量 `LDPLAYER_ADB=<platform-tools>\adb.exe`
     （`runner/adbwrap.py:20` 读取）。
4. `adb kill-server` 一次（切换 server 版本），再 `adb devices` 确认 `emulator-5554 device`。
5. **验证**：
   - 开发版 `python -m unittest discover -s tests -p "test_*.py"`（239 全绿）
   - exe 版：`package\smoke_exe.py` + `package\accept_exe.py`（L10–L14 全 PASS）
   - 真机：`--selftest-live --quest 狂冠海叔`（默认跑完整场；详 §四 命令）
6. **回退**：删掉 `adb_path.txt` / 取消环境变量 → 立即回到雷电自带 adb。

### ✅ 任务 1b（已完成，与任务 1 一起做）：**方案 C——调整雷电启动顺序 / 消除 server 争抢**

> 用户 2026-09-19 追加裁定：**C 与换 adb 不冲突，两个一起处理**。
> 依据：`adb.exe` 的那个 `0xC0000409` 崩溃几乎每天 **07:00–07:45** 一次 —— 集中在
> **每天开机/雷电启动、adb server 初始化**的窗口，而不是"每帧截图"期间（否则一天会有
> 成百上千次）。所以除了换新 adb，还要**减少启动期对 adb server 的争抢**。

**本机勘察实测（2026-09-19）**：

| 项 | 发现 |
|---|---|
| 常驻服务 | **`LDPlayerSvr`**（显示名 `LeiDian`），`AUTO_START`，**运行中**，二进制＝**`<LDPlayer-root>\LDPlayer9\ldplayerservice.exe`**（注意：服务来自 **LDPlayer9**） |
| 实例配置 | `<LDPlayer-root>\LDPlayer14\vms\config\leidian0.config` 中 **`basicSettings.adbDebug = 1`**（该实例开了 adb 调试） |
| 两套雷电共存 | 本机同时装 **LDPlayer9 与 LDPlayer14**（adb 二进制相同）；当时进程：`ldplayerservice.exe`(3896)、`Ld9BoxSVC.exe`(7940)、`Ld9BoxHeadless.exe`(13396)、`dnplayer.exe`(11000)、`VBoxNetDHCP/NAT` |
| 当前 server | **只有一个** `adb.exe` 在 `127.0.0.1:5037` LISTENING（pid 9208，路径＝LDPlayer14 的 adb）；但仍见到**两个 adb.exe 进程**（9208 与 10492）→ 存在"多余/残留 adb 进程"的可能，值得在切换时顺手核清 |

**C 的具体动作（与任务 1 一起执行，按顺序）**：

1. **先让雷电起稳，再让脚本接管**（最快见效）：
   - 开机后**先启动雷电**，等实例完全进桌面（`adb devices` 能稳定列出 `emulator-5554 device`）**再点脚本**；
   - 若脚本要开机自启，给它**加≥60s 延时**（或做成"先探测设备、可用再跑"）。
2. **消除 server 争抢**：
   - 脚本起来后**只用一个 adb 版本**管理 server：切到官方版后执行一次
     `<platform-tools>\adb.exe kill-server && adb start-server`，
     并**避免混用**雷电自带 adb 与官方 adb 同时动 server；
   - 顺手确认没有多余 adb 进程：`tasklist | findstr adb.exe`（预期只有 1 个 server；
     另 1 个若长期存在，可 `taskkill /IM adb.exe /F` 后由下一次调用自动重建）。
3. **可选：关掉不用的那套雷电**（若 LDPlayer9 实际不用）：
   - `LDPlayerSvr` 服务来自 LDPlayer9，若卸载/停用它，可减少"多套雷电各自拉 adb"的竞争；
   - 但要**先确认没有实例依赖它**（停服务后 `adb devices` 仍能列出设备）。
4. **验证（与任务 1 共用一次实跑）**：跑一轮 live，观察 2–3 天 WER 里
   `adb.exe` 的 `0xC0000409` 是否还出现（事件查看器 → Windows 日志 → 应用程序，
   或直接用 `Get-WinEvent -FilterHashtable @{LogName='Application'; Id=1000}` 过滤 adb.exe）。
5. **回退**：C 不改任何工程文件、只调整启动顺序与进程；出问题按原样（先开雷电再点脚本）即可。

> 注：C 是"降低启动期竞争"，**不能单独保证**消除崩溃；与任务 1（换新 adb）叠加才最有效。

### 任务 2：剩余验收项（需用户在场配合）

| 项 | 需要的前置条件 |
|---|---|
| **L8 关卡管理闭环** | 无（GUI 内操作：新建→存计划→重启→复制→删除，确认 `archive/quest-deleted/` 可恢复） |
| **L9 纹章标定闭环** | 把游戏停在**选卡界面**（抓帧→填 5 槽→应用→出卡行下拉出现新 token→dry 解析正确） |
| **L15 好友申请界面** | 用**非好友**助战跑一场（上次那轮助战恰是好友，故未触发；判定逻辑已修正为只认处置专用日志行） |

### 任务 3：清理（用户说"测试目录先留着"）→ ✅ 2026-09-21 已清理

**2026-09-21 21:36 用户确认清理**（本节原为"先留着"，现已执行）：

| 目录 | 处置 | 说明 |
|---|---|---|
| `temp\emu_ab_test` (295M) | **已删** | 里面是 `before/`+`after/` 两份 **v1.27.1 exe 副本**（各 ~124MB）+ 各自 seed 数据；焦点抢占 A/B 的两份证据文本已另存（见下） |
| `temp\emu_fix` (148M) | **已删** | 一份 v1.27.1 exe 副本 + seed 数据 |
| `temp\emu_verify` (4K) | **已删** | 空目录 |
| `temp\emu_ship2` | 早已不存在 | — |
| `temp\_cleanup_20260919` (119M) | **仍在**，待确认 | 一份 v1.27.1 exe 副本 + `SHA256.txt`（与 `package\dist\` 原件重复） |
| `temp\adb_compare` (57M) | **建议保留** | **官方 adb 的安装源**：`latest.zip`（含 platform-tools 37.0.1）、`latest_adb.exe`、`platform-tools_r34.0.4-windows*.zip`（雷电自带版，留证/对照用）→ 离线重装/回退 adb 的唯一材料 |

- 证据另存：`temp\_cleanup_20260921\emu-ab-test-evidence\{before,after}_windows.txt`（870B，
  焦点抢占 A/B 的可见窗口计数；原始大目录已删）。
- **清理时注意（仍在效）：删之前先 `adb kill-server`** —— adb 会占住它曾作为 cwd 的目录，
  导致"Device or resource busy"删不掉（09-19 踩过，2026-09-21 复用该步骤零报错）。
  删完 `adb start-server` 即可恢复（实测 `emulator-5554 device` 正常）。

---

## 三、必须知道的坑（踩过的，别再踩）

| # | 坑 | 处理 |
|---|---|---|
| 1 | `.bat` 只能用 **ASCII**（cmd 用 GBK 读，中文注释会打乱语法） | `build_exe.bat` 已纯 ASCII；中文写进 `.md` |
| 2 | PowerShell 5.1 用 ANSI 读无 BOM 的 `.ps1` → 中文乱码报错 | **要么加 UTF-8 BOM，要么脚本纯 ASCII + 用 `[char]0x…` 拼中文** |
| 3 | 用 `python -c "…"` 时**不能出现嵌套双引号**（cmd 不解 `''x''`） | 用 `for /f` 读 `package/_version.txt` 取版本号 |
| 4 | 测试前后**必须清同名 exe 进程**，否则撞单实例锁 → 假失败（`cold_start=None`） | `accept_exe.py` 已内置 `kill_all_exe()`；手工测试也要先杀 |
| 5 | **模态弹框**（自检失败）会挂在桌面，`taskkill` 后可能残留 | 手工关掉或用 `EnumWindows` 发 `WM_CLOSE` |
| 6 | `sys.addaudithook` 在**冻结应用里被禁用**，不能用作导入钩子 | 用 `rthook_filepaths.py` 的"导入后重执行"方案 |
| 7 | `import PyInstaller.loader.*` 会拉起 `PyInstaller.compat` → 运行期要 `win32ctypes` | 导入时临时置 `_PYINSTALLER_SETUP=1` |
| 8 | PyInstaller 数据项 **DEST_DIR 必须是相对路径**；版本资源文件必须是**单个表达式**（`eval` 读取） | 见 `emu_portable.spec` / `gen_version_info.py` |
| 9 | `rm -rf` 报 "Device or resource busy"：目录被某进程当 cwd（常是 adb） | `adb kill-server` 后再删；或先换 cwd |
| 10 | 单实例端口冲突：`EMU_SINGLETON_PORT` 可覆盖（自动化测试用） | — |

---

## 四、关键命令速查

```bat
REM adb（2026-09-19 起全机只用官方 37.0.1；只此一个 server）
REM ★ 已自动化：桌面快捷方式 → launch_emu_with_official_adb.bat（切官方 server → 等设备 → 拉起最新 exe）
REM   日常只需“先开雷电、进桌面，再双击图标”；下面的命令用于手工/排障
REM ★★ 2026-09-21：两个 bat 的**源码已入仓** —— package\launcher\（含 README-launcher.md：
REM    源↔运行副本关系、部署命令、快捷方式应有属性、回退）。运行副本仍在
REM    <platform-tools>\ 下；改了仓内源码记得复制过去，否则跑的仍是旧逻辑。
REM    另：bat 与 exe 版本无关（按 mtime 取最新 exe），出包后不必改 bat/快捷方式。
<platform-tools>\launch_emu_with_official_adb.bat
<platform-tools>\switch_to_official_adb.bat   REM 备用手工切换（不启动脚本）
<platform-tools>\adb.exe devices
<platform-tools>\adb.exe kill-server && <platform-tools>\adb.exe start-server
tasklist | findstr adb.exe

REM 出包（会重生成图标/版本资源/资产清单，走 ASCII 中转目录）
package\build_exe.bat

REM 冒烟（无控制台 / BOOT ok / 冷启 / 零错误）
py -3.10 package\smoke_exe.py package\dist\Emu-Script-v1.27.1-portable.exe --keep-alive 25

REM 离线验收 L10–L14（在临时目录跑，避免污染正式数据）
py -3.10 package\accept_exe.py <临时目录>\Emu-Script-v1.27.1-portable.exe --home <临时目录>

REM 构建前记基线（L14 语义：证明"打包没改源码"）
py -3.10 package\record_baseline.py

REM 发行版内 dry 演练（不注入；**需要游戏停在「command/选择关卡」界面**，
REM   停在「助战选择」会 rc=2 拒绝启动——这是判图正确的表现，不是故障）
<exe> --selftest-dry

REM 发行版内真机 live（默认跑完整场；--quest 指定关卡）
REM   ★ 需要游戏停在「助战选择」界面（它要从当前帧存"助战第一行"参照）
<exe> --selftest-live --quest 狂冠海叔 --timeout 840
REM  可加 --wait-settle --settle-wait 300（战斗后继续等结算，用于抓好友申请界面）

REM 离线全量测试
py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"
```

---

## 五、关键文件地图

| 路径 | 作用 |
|---|---|
| `package/entry.py` | 引导入口：双根（BUNDLE/HOME）、指纹 seed、路径映射、启动自检、单实例、`--selftest-*` |
| `package/rthook_filepaths.py` | 还原模块 `__file__` 为源码布局（含依赖序重执行） |
| `package/rthook_subprocess.py` | **焦点修复**：子进程统一 `CREATE_NO_WINDOW` |
| `package/rthook.py` | UTF-8 模式、读 `adb_path.txt` → `LDPLAYER_ADB` |
| `package/emu_portable.spec` | onefile、`console=False`、数据白名单/排除、PE 版本资源 |
| `package/build_exe.bat` | 一键出包（纯 ASCII） |
| `package/smoke_exe.py` / `accept_exe.py` | 机器判定冒烟 / L10–L14 验收 |
| `docs/dev/RELEASE_CHECKLIST.md` | 发布验收记录（含焦点问题取证与 8→1 数据） |
| `docs/dev/README-发行版.md` | 给用户的使用说明（含分辨率、不弹窗说明） |
| `docs/dev/RELEASE_PORTABLE_EXE_PLAN_V2.md` | 打包方案（六阶段时序清单、验收 L1–L15） |
| `runner/version.py` | 版本号 + `RESOLUTION`/`RESOLUTION_NOTE` 单一来源 |
| `package/dist/adb_path.txt` | **exe 版 adb 指向**（不入 git；当前 = `<platform-tools>\adb.exe` + `emulator-5554`） |
| `docs/dev/REPORT_20260919_adb_switch_and_startup_order.md` | **任务 1+1b 证据报告**：换版流程、A/B 性能修正、rc=6 归因、`adb.exe` 崩溃观测判据、回退、**日常启动有无变化** |
| `docs/dev/LESSONS_20260901.md` §48 | 本轮**经验教训入库**（进程路径取证 / adb 协议版本共存 / A-B 性能 / setx 生效边界 / rc 前置检查 / 可选优化的停手判据） |
| `<platform-tools>\launch_emu_with_official_adb.bat` | **默认入口**（桌面快捷方式已指向它）：切官方 server → 等 `emulator-5554` → 拉起 dist 里最新 exe；三场景+端到端已实测 |
| `<platform-tools>\switch_to_official_adb.bat` | 备用手工切换（只切 server、不启动脚本）；纯 ASCII |
| `work/evidence-20260919-adb/` | 本轮**原始证据归档**（`work/` 不入 git；含 `README.md` 索引与 server 复用实验） |

---

## 六、环境事实（本机）

- Python：`py -3.10`；PySide6 6.11.2、opencv 4.7.0.72、numpy 1.24.4；PyInstaller 6.22.3
- 模拟器：雷电 LDPlayer14（实例 index 0，**1600x900**），serial `emulator-5554`
- **adb（2026-09-19 起）= 官方 platform-tools 37.0.1**：`<platform-tools>\adb.exe`
  （SHA256 `b4a6b455702684652cccf7b46258b29e653538904359a58fd4931cf3ef286b3f`，签名 `Valid / Google LLC`）。
  雷电自带 `<LDPlayer-root>\LDPlayer14\adb.exe`（LDPlayer9 同二进制；34.0.4，`705ddc21…a183`）仍在磁盘上，
  但只被雷电前端 `dnplayer.exe` 用于 `get-state` 轮询；**两者 adb 协议版本同为 41，不会互相顶掉 server**
  （实测 9 分钟 server PID 恒定、零翻转）。回退方式见证据报告 §三。
- adb 配置：**exe 版**读 `package/dist/adb_path.txt`；**开发版**读用户环境变量 `LDPLAYER_ADB`（已 `setx`）。
  注意 `setx` 只对**之后新启动**的进程生效——老的终端/长驻宿主进程里 `LDPLAYER_ADB` 可能仍为空，
  此时 `adbwrap.DEFAULT_ADB` 会回落到雷电路径（显式赋值即可）。
- 注意：**模拟器要用 `ldconsole.exe launch --index 0` 启动**（`<LDPlayer-root>\LDPlayer14\ldconsole.exe`）
- **多开（多实例）现状（2026-09-19 实测）**：本机**两套雷电并存**；实例 N → adb 端口 `5555+2N`
  → 串号 `emulator-(5554+2N)`。当前在跑：雷电14 实例0（**脚本用这台**，1600x900，`emulator-5554`）
  + 雷电9 实例1（`emulator-5556`，540x960，ADB 调试已由用户打开）。
  ① **多开不会夺走官方 server**（实测：新实例启动/启用 ADB/实例重启全程，5037 owner 不变、零 kill/start）；
  ② 每个实例要**各自**开「ADB 调试」（`basicSettings.adbDebug`，只能 GUI 改 + 重启实例），否则不进 `adb devices`；
  ③ 厂商警告的 5555 冲突只发生在**同号实例**（雷电9 实例0 + 雷电14 实例0 同时开）；
  ④ 多设备下 adb 必须 `-s`（本工程一直带），脚本仍只操作 `emulator-5554`；
  ⑤ 想让脚本换实例：改 `package/dist/adb_path.txt` 第 2 行 **且**把该实例分辨率改成 1600x900。
- 本机既有不稳因素（与本项目无关）：内核驱动 `RTCore64.sys`（MSI Afterburner）嫌疑的
  `0xD1` 蓝屏 1 次（2026-09-18）；内存诊断**尚未跑**（用户暂缓）
