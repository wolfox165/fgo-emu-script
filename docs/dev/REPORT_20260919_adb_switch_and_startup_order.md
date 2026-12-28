# 报告：adb 升级到官方 37.0.1 + 消除启动期 server 争抢（任务 1 + 1b）

> 执行时间：2026-09-19 01:17–01:45（承接 `HANDOFF_20260919_exe_release_and_adb.md`）
> 执行者：DSH 会话（用户外出 6–8h，先自审后按推荐方案执行）
> 结论：**任务 1 完成、任务 1b 完成**；离线回归 239 全绿、L10–L14 全 PASS、冒烟 PASS、真机 live PASS。
> 两处与交接文档记载**不一致**的实测事实已单列（§5 性能、§6 rc=6），勿沿用旧结论。

---

## 一、任务 1：adb 换成官方最新版

### 1.1 安装（不含任何工程代码改动）

| 项 | 值 |
|---|---|
| 安装位置 | `<platform-tools>\`（新建，整包解压，`AdbWinApi.dll` 等同目录文件齐全） |
| 来源 | 官方 platform-tools 包（`Pkg.Revision = 37.0.1`，见该目录 `source.properties`） |
| `adb.exe` SHA256 | `b4a6b455702684652cccf7b46258b29e653538904359a58fd4931cf3ef286b3f`（8,273,560 B） |
| 数字签名 | `Valid`，`CN=Google LLC …`（DigiCert Trusted G4 Code Signing RSA4096 SHA384 2021 CA1） |
| `adb version` | `Android Debug Bridge version 1.0.41 / Version 37.0.1-15733141` |
| 被替换的旧版 | `<LDPlayer-root>\LDPlayer14\adb.exe`（LDPlayer9 同）、SHA256 `705ddc21…bca183`、`Version 34.0.4-10411341` |

### 1.2 配置（两层，互为兜底）

1. **exe 版**：新建 `package/dist/adb_path.txt`
   ```
   <platform-tools>\adb.exe
   emulator-5554
   ```
   （`package/rthook.py` 在入口脚本前读取，写入 `LDPLAYER_ADB` / `LDPLAYER_SERIAL`；该目录整体不入 git。）
2. **开发版**：`setx LDPLAYER_ADB "<platform-tools>\adb.exe"`（已落 `HKCU\Environment`）。

> ⚠️ **环境变量生效范围**：`setx` 只影响**之后新启动**的进程。承载本会话的 DSH 服务进程早于 `setx`，
> 所以**本会话内** `bash`/`python` 仍看不到该变量。实测：本会话 `LDPLAYER_ADB` 为空、`adbwrap.DEFAULT_ADB`
> 回落到雷电 adb；显式 `export LDPLAYER_ADB=…` 后一切正常。**从资源管理器/新终端启动的开发运行会拿到新值**
> （Explorer 会处理 `WM_SETTINGCHANGE`）。若某次开发运行拿不到，用 `adb_path.txt` 同一路径显式赋值即可。

### 1.3 切换动作与结果

```
1) taskkill /PID 10492 /F          # 见 §二：5038 上的“多余 server”，确认是本工程 temp 里的残留
2) <platform-tools>\adb.exe kill-server      # 干掉 5037 上雷电 34.0.4 的 server
3) <platform-tools>\adb.exe start-server
4) adb devices -l
```
- `devices`：`emulator-5554  device  product:2311DRK48C model:2311DRK48C device:graceltexx`
- 切换后**全机只有一个** `adb.exe`（server），可执行路径 = `<platform-tools>\adb.exe`，持续监听 `127.0.0.1:5037`。
- 截帧可用：`screencap` 输出 `PNG 1600x900 8-bit/color RGBA`，画面内容与几何正确（已用真实画面逐帧目视核对）。

### 1.4 验证（全部通过）

| 验证 | 命令 | 结果 |
|---|---|---|
| 离线全量测试 | `py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"` | **239 OK, skipped=1**（与基线一致） |
| 冒烟 | `py -3.10 package/smoke_exe.py …-portable.exe --keep-alive 25` | **PASS**：`pe_subsystem=2`、`no_console=True`、`cold_start=3.04s`、`boot_ok=True`、无 bootstrap 错误 |
| 离线验收 | `py -3.10 package/accept_exe.py <temp>\…exe --home <temp>` | **L10–L14 全 PASS**（`baseline_start cold=2.61s`、`L14 不一致=无`） |
| exe 启动自检 | `dist/runner/out/selfcheck_*.json` | `"adb": "<platform-tools>\\adb.exe"`, `adb_exists: true`, `ok: true` |
| 真机 live | `<exe> --selftest-live --quest 狂冠海叔 --timeout 840` | **PASS**（`ok=true`、`save_ref=ok`、`BOOT/support_scan/team_start/inject_tap` 全 True、无误点好友申请） |
| 注入链路实证 | `adb_procs.log`（350ms 轮询 9 分钟） | 采样到 **1938 次官方路径** adb 客户端；server PID **恒定 18032**，无重启/无版本翻转 |

`--selftest-dry` 本次返回 **rc=2（拒绝启动）**，原因是**前置画面不符**：脚本在开战前检查中把当前画面
**正确识别为「助战选择」**，而 dry 要求「command/选择关卡」界面。这本身是**新 adb 判图正确**的旁证，
不是回归（live 反而正需要助战选择界面，故先跑 live）。

---

## 二、任务 1b：消除启动期 adb server 争抢

### 2.1 取证：**“两个 adb.exe”之谜已破案 —— 是本工程自己留下的**

| PID | 命令行 | 可执行路径 | 判定 |
|---|---|---|---|
| 9208 | `adb -L tcp:5037 fork-server server` | `<LDPlayer-root>\LDPlayer14\adb.exe` | 唯一正常 server（雷电 34.0.4） |
| 10492 | `adb -L tcp:5038 fork-server server` | **`<workspace>\temp\adb_compare\pt_latest\platform-tools\adb.exe`** | **上一次对比测试残留的第二个 server**（监听 5038，与 5037 不冲突但也无用），已 `taskkill` |

→ 交接文档里“存在多余/残留 adb 进程的可能”**已核实**：不是雷电拉起来的，是本工程 temp 副本。
**教训**：用临时目录里的 adb 副本做对比测试后，必须 `kill-server` 或 `taskkill`；否则它会长期占着 5038 与一个进程位。

### 2.2 谁还在调用雷电自带的 adb？（被动观测 6 分钟，本工具全程空闲）

```
01:33:57.151  16320  <LDPlayer-root>\LDPlayer14\adb.exe
              parent=11000(dnplayer.exe)   argv: -s emulator-5554 get-state
```
- 6 分钟内**只有 1 次**旧 adb 调用，父进程是 **雷电自己的前端 `dnplayer.exe`**（周期性探测设备状态）。
- 本工程代码已无任何旧 adb 路径（除 `adbwrap.py:20` / `entry.py:436` 的**兜底默认值**，均被配置覆盖）。
- 运行期的 6 次旧 adb 客户端调用同样全部来自 `dnplayer.exe` 轮询。

**关键结论（为什么不必“消灭”它）**：新旧 adb 的**协议版本同为 1.0.41（41）**，客户端不做“构建号”比对，
所以 34.0.4 客户端**不会顶掉** 37.0.1 的 server —— 实测 9 分钟里 server PID 始终是 18032，零翻转。
因此“server 争抢”在本机的真实来源是**旧版客户端 + 残留 server**，而不是雷电前端；前者已消除、后者已清掉。

### 2.3 启动顺序（第 1 条）现状：**结构上已经满足**

- `HKCU/HKLM …\Run`、`启动` 文件夹、`schtasks` 中**都没有** Emu-Script 的自启项（README 也承诺“不开机自启”）。
- 即“**先启动雷电 → 实例进桌面 → 再点脚本**”是当前唯一路径，无需加延时。
- 若将来要做自启：必须做成“**先探测设备可用（`get-state` 连续 N 次为 device）再跑**”，不要用固定延时。

### 2.4 第 3 条（关掉不用的那套雷电）：**建议不做**，理由如下

| 证据 | 说明 |
|---|---|
| `LDPlayerSvr`（显示名 `LeiDian`，`<LDPlayer-root>\LDPlayer9\ldplayerservice.exe`，`AUTO_START`，RUNNING） | **没有任何子进程**；不在“运行实例 → adb”的调用链上 |
| 正在跑的实例 | VM 配置文件 = `<LDPlayer-root>\LDPlayer14\vms\leidian0\leidian.vbox`（**雷电14** 的实例），由 `C:\Program Files\ldplayer9box\Ld9BoxHeadless.exe`（父 `Ld9BoxSVC.exe`）承载 |
| 停服务的前置 | 需要管理员权限（当前会话 `NOT_ADMIN`），且**无法证明**停掉后实例管理/adb 不受影响 |
| 收益 | 观测证据表明它并未在拉 adb → 收益≈0，风险>0 |

→ 按交接文档“**先确认没有实例依赖它**”的要求，本机**未能确认可安全停用**，故**不动服务**。

### 2.5 落地后的“adb 稳定性治理”标准操作（写进交接文档）

```bat
REM ① 先启动雷电，等实例进桌面
<LDPlayer-root>\LDPlayer14\ldconsole.exe launch --index 0
REM ② 确认设备在线（稳定列出 device）
<platform-tools>\adb.exe devices
REM ③ 只用官方版管理 server：一次性切换，之后全机不再动 server
<platform-tools>\adb.exe kill-server
<platform-tools>\adb.exe start-server
REM ④ 核查只有一个 server（预期 1 个；多余的一律 taskkill /IM adb.exe /F 后由下次调用自动重建）
tasklist | findstr adb.exe
```

### 2.6 日常启动：**顺序不变**，但多一个"可选推荐的一步"

**结论（给用户的答案）**：

| 事项 | 是否变化 |
|---|---|
| 启动顺序（先开雷电 → 等实例进桌面 → 再点脚本） | **不变**（结构上本来就满足，无自启项、无需加延时） |
| 点脚本前后的手工操作 | **不变**（adb 路径已写死在 `adb_path.txt` / 环境变量里，脚本自己找） |
| 手动敲 adb 命令时用什么 | **变了**：用 `<platform-tools>\adb.exe`（别再用雷电目录里那个） |
| 重启电脑后的动作 | ~~新增一步（可选）~~ → **已自动化，无需你操作**（见下面"二·补"：桌面快捷方式已改为启动器） |

**为什么"重启后"这一步是推荐的（实验证据）**：adb 的 server 归属是**先到先得**。
两者协议版本同为 `1.0.41(41)`，客户端只比对协议版本、不看构建号，所以：

```
1) 官方 kill-server 清场
2) 用雷电自带 34.0.4 起 server（模拟重启后 dnplayer.exe 先到）  → server = <LDPlayer-root>\LDPlayer14\adb.exe
3) 官方 37.0.1 客户端 devices 调用                             → server 仍是雷电的（复用，不顶替）
4) 恢复生产态：官方 kill-server + start-server                  → server = <platform-tools>\adb.exe
```
原始记录：`work/evidence-20260919-adb/server_reuse_test.txt`。

**软性解释**：不做这一步**不会报错**（协议兼容、功能正常），只是 server 进程又变回雷电那版二进制，
等于把"换掉会崩的 adb"这件事只做了一半。做了这一步才是"客户端 + server 全是官方版"。
**注意**：脚本运行中不要跑这个 bat（会打断截图）。

**"不改习惯"的替代方案**（本轮**未做**，需要你点头再动）：把桌面快捷方式指向一个
"先切 server 再启动 exe"的 bat，或做成登录时自启。前者零额外操作、后者与 README 的
"不开机自启"承诺冲突，故都留给你决定。

---

## 二·补 已按用户要求做成自动化（2026-09-19 11:3x，已实测）

**用户 2026-09-19 追加**："如果你希望连那一步都省掉（桌面快捷方式改为'先切 server 再启动 exe'）
……如果是的话，做掉吧。" → **已实现并三次实测通过。**

### 交付物

| 文件 | 作用 |
|---|---|
| `<platform-tools>\launch_emu_with_official_adb.bat` | **一键启动器**：① 只在"adb 归属非官方"时 `kill-server` → `start-server`；② 等 `emulator-5554` 上线（最多 60s）；③ 启动 `dist` 里**最新的** `Emu-Script-*-portable.exe`（按修改时间倒序取，版本升级后无需改脚本） |
| 桌面快捷方式 `Emu-Script 刷本计划器.lnk`（已改） | Target = 上面那个 bat；图标仍取 exe；`WindowStyle=7`（**最小化**，控制台不抢焦点）；WorkingDirectory 仍是 `dist` |

改后属性与核对记录：`work/evidence-20260919-adb/launcher/shortcut_AFTER.txt`；
原 .lnk 备份：`.../launcher/desktop_shortcut_BEFORE.lnk`（回退只需把 Target 改回 exe）。

### 安全性设计（三条护栏）

1. **脚本已在运行时，启动器绝不碰 adb**（`tasklist` 命中 `Emu-Script` 即退出）——
   避免"第二次点击把正在截图的 server 杀掉"。实测：server PID 保持不变。
2. **只在必要时才 kill-server**：先查所有 `adb.exe` 进程的 `Path`，全部属于
   `<platform-tools>\*` 就跳过 kill（`adb start-server` 本身是幂等的）。
3. **外部命令全部走绝对路径**（`%SystemRoot%\System32\{find,findstr,ping,tasklist}.exe`）——
   ★实测踩坑：本机 PATH 里有 Git-Bash/MSYS，`find` 会解析成 **MSYS find**，
   于是"已在运行"这道护栏**静默失效**（fail open）。这类 bat 绝不能用裸命令名。

### 三场景实测（均通过）

| 场景 | 预置状态 | 期望 | 实测 |
|---|---|---|---|
| 1 抢回 server | 雷电自带 34.0.4 占着 5037 | 切官方 + 启动 exe | ✅ 2.9s：`non-official adb … kill-server` → server=`platform-tools\adb.exe` → 启动 exe |
| 2 脚本在跑 | exe 运行中 | **不动 adb**、立即退出 | ✅ server PID 前后一致（20680），日志 `already running - exit without touching adb` |
| 3 冷启动 | 无任何 adb 进程 | 起官方 server + 启动 exe | ✅ `no kill needed` → `start-server` → 设备 online → 启动 exe |
| 4 端到端 | 雷电抢 server + 直接**双击快捷方式** | 全链路 | ✅ 经 .lnk 触发：server 11028(雷电) → 18352(官方)，exe 启动 |

日志：`dist\runner\out\launcher.log`（启动器每次运行追加时间戳；已 `chcp 65001` 保证 UTF-8 可读）；
测试留档 `work/evidence-20260919-adb/launcher/launcher_test.log`。

### 这样一来，"日常操作"变成

- **双击桌面图标** → 启动器自动：切官方 server → 等模拟器就绪 → 拉起 Emu-Script。
- 顺序仍是"**先开雷电、等进桌面，再双击图标**"（启动器会把"没进桌面"也兜住：最多等 60s，
  超时则照样拉起 GUI 并写警告日志，由程序自己的开战前检查拦停）。
- 手工 `switch_to_official_adb.bat` 仍保留，作为"只想切 server、不想启动脚本"的备用。

### 仍未做（需你点头）

- **开机自启**（登录即拉起雷电 + 脚本）：与 README"不开机自启"的承诺冲突，未做。
- 若希望启动器在设备 60s 内没上线时**自动拉起雷电**（`ldconsole.exe launch --index 0`）：
  这是行为变更（会在你没预期时启动模拟器），也未做，说一声即可加。

---

## 三、回退（30 秒）

1. exe 版：删除 `package/dist/adb_path.txt`（或改回雷电路径）→ 下次启动即回雷电 adb；
2. 开发版：`setx LDPLAYER_ADB "<LDPlayer-root>\LDPlayer14\adb.exe"` 或删除该变量；
3. `<platform-tools>\` 可整目录保留（不占服务、不写注册表、不影响雷电），必要时删。

## 四、后续观测（2–3 天，用于确认任务 1b 的收敛效果）

**基线（升级前 30 天，已取证）**：`Application` 日志 `Id=1000` 中 `adb.exe` 的
`0xC0000409`（`BEX`，模块 `ucrtbase.dll`，偏移 `0x0009eddb`）共 **29 起**，
时间几乎全落在 **07:00–07:45**（另有个别 21:37 / 22:42 / 11:27 / 19:06 / 12:51），
故障路径 **29 起中 28 起 = `<LDPlayer-root>\LDPlayer14\adb.exe`**（1 起 = LDPlayer9 同版），
最近一起 = 2026-09-18 22:42（上一次会话工作期间）。原始清单见
`work/evidence-20260919-adb/crash_baseline.txt`。

**切换后首次查询（2026-09-19 11:2x）**：当月 09-19 00:00 之后 **0 起**；近 14 小时内唯一一起仍是
09-18 22:42（早于切换）。⚠️ 但当日**机器未重启**（`LastBootUpTime` 09-18 22:51）、
**雷电也未重启**（`dnplayer.exe` 起于 09-19 01:05，早于切换）→ 本次 07:00–07:45 窗口**没有被真正考核**，
样本强度不足，仍需按下面判据复核 2–3 天（记录：`crash_since_change.txt`）。

**观测判据（关键：按“故障路径”区分归属）**：
```powershell
Get-WinEvent -FilterHashtable @{LogName='Application'; Id=1000; StartTime=(Get-Date).AddDays(-3)} |
  Where-Object { $_.Message -match 'adb\.exe' } |
  ForEach-Object { "{0}`t{1}" -f $_.TimeCreated, (($_.Message -split "`r?`n") | Where-Object { $_ -match 'Faulting application path' }) }
```

- 出现 `Faulting application path: <platform-tools>\adb.exe` → **新 adb 也崩**，任务 1 未达预期，回来升级/回退；
- 只出现 `<LDPlayer-root>\LDPlayer14\adb.exe`（父进程多为 `dnplayer.exe` 轮询）→ 属**雷电自带 adb**，
  与本工程无关；脚本对这类崩溃本就容忍（`exec-out` 不抛错，最坏丢一帧）；
- 全无 → 最佳，说明换版 + 启动顺序治理生效。

## 五、⚠️ 与交接文档不一致的实测事实（性能）

交接文档记载“单帧耗时 0.80s → 0.44s（需再复测确认）”。**本次同条件 A/B 复测未复现该结论**：

| 组 | 条件 | N | 均值 | 最小/最大 |
|---|---|---|---|---|
| A（旧） | 雷电 34.0.4 客户端 + 其自带 server（独占 5037） | 15 | **677.1 ms** | 639 / 728 |
| B（新） | 官方 37.0.1 客户端 + 官方 server（独占 5037） | 15 | **700.7 ms** | 650 / 791 |
| B′（新，事后） | 官方 server 常态 | 15 | 688.8 ms | 649 / 777 |
| B″（开发版直连） | 官方 server 常态 | 5 | 716.9 ms | 642 / 781 |

方法：两组各自 `kill-server` → `start-server` → 预热 1 帧 → 连测 15 帧
（`adb -s emulator-5554 exec-out screencap -p`，同一画面状态、同机、背靠背），原始数据见
`work/evidence-20260919-adb/times_{old,new}.txt`（另见 `new_times.txt`）。

**结论：新旧 adb 的单帧耗时在噪声内相同（≈0.68–0.72s），不存在 0.44s 的加速。**
机理解释：`screencap -p` 的 **PNG 编码发生在设备侧 adbd**，PC 侧 adb 只负责转发，
换 PC 端 adb 版本不可能带来 45% 的降幅；0.44s 那次很可能是**不同画面内容/不同取帧方式**（如战前静态画面、
或 `shell` 而非 `exec-out`）造成的误读。**换版的价值在“摆脱 0xC0000409”，不在提速。**

## 六、⚠️ 真机 live 的 `rc=6` 归因（不是 adb 问题）

- 自检判定：`SELFTEST-LIVE PASS quest=狂冠海叔 save_ref=ok marks={BOOT,support_scan,team_start,inject_tap 全 True, friend_req_wrong=False}`，
  `res["rc"]=6`、`stop_reason=loop_done rc=6`、`l15=未触发（本轮助战为好友）`。
- 过程：连续打了 **战斗 1/2、战斗 2/2** 两场；战斗 2 的回合 1 出卡后敌方被清场 → 游戏进入**掉落界面**，
  脚本仍在等下一回合的 `command` 阶段，`after_cards_timeout` 超时收尾 → rc=6。
- 现场留帧（`runner/out/loop_20260919_012431/battle_02/_poll.png`）目视 = **「请点击游戏界面」+ 概念礼装「卡吕冬的皮毛」**
  的掉落画面，PNG 解码完全正常 → **证明是游戏流程走到结算，不是 adb 取帧失真**。
- 影响：`res["ok"]=True`、L5（注入链路跑通）与 L15（未误点好友申请）判定不受影响；
  但**“整场连播到 rc=0”这次没拿到**。要补 rc=0：把游戏点回关卡选择界面后重跑同一条命令（需人工介入，留给用户）。

## 七、多开（多实例）实测（2026-09-19 11:41–11:48，用户现场要求）

> 问题（用户）：「雷电的多开是实例吗？后开的会把 adb 又改回去吗？」
> 做法：高频监控（adb 进程**含命令行**、5037 归属、5554-5564 监听、`adb devices`），用户现场开第二个实例。

### 7.1 多开就是多实例（已确认）

- 每实例一份配置：`<LDPlayer-root>\LDPlayer14\vms\config\leidianN.config`（雷电9 侧有 `leidian0/leidian1`）；
- `ldconsole.exe` 的实例级命令：`add / copy --from / remove / rename / launch --index N / quit --index N`；
- 多开器本体：`dnplayer.exe` 旁的 `dnmultiplayer.exe`（`<LDPlayer-root>\ldmutiplayer\dnmultiplayerex.exe`）；
- 端口/串号规则（[雷电官方 ADB 文档](http://help.ldmnq.com/docs/lei-dian-mo-ni-qi-ADB-ming-ling-shi-yong-shuo-ming)）：
  实例 N → adb 端口 `5555+2N` → 串号 `emulator-(5554+2N)`。
  本机实测：雷电14 实例0 = 5555/`emulator-5554`（1600x900）；雷电9 实例1 = 5557/`emulator-5556`（540x960）。

### 7.2 「后开的会不会把 adb 抢回去」→ **不会**（实证）

| 观察项 | 结果 |
|---|---|
| 5037 owner | 全程 = **`18352 <platform-tools>\adb.exe`**（官方）；无 OWNER CHANGED、无 GONE |
| 有没有 `kill-server`/`start-server` | **一次都没有**（命令行级采样；期间只有雷电14 前端 `-s emulator-5554 get-state` 轮询） |
| 雷电9 实例1 启用 ADB 后 | 它执行 `"<LDPlayer-root>\LDPlayer9\adb.exe" connect emu:5556,5557` —— **经由我们的官方 server 生效**（连雷电自家客户端都被统一到官方 server） |
| 实例重启（11:46:23–11:46:45，整套 VM 换新 PID） | 官方 server 依旧不受影响 |
| adb.exe 崩溃 | **0 起** |

### 7.3 ⚠️「实例看不见」的真正原因：**该实例没开 ADB 调试**

- 现象：用户第二个实例已进 Android 桌面，但 `adb devices` 里没有它、5557 也不监听；
- 根因：`<LDPlayer-root>\LDPlayer9\vms\config\leidian1.config` → **`"basicSettings.adbDebug": 0`**
  ⇒ 该实例不开放 adb 端口（对比：雷电14 实例0 = 1）；
- 修法：**GUI**「设置中心 → 其他设置 → 开启 ADB 调试」（`ldconsole modify` **没有**这个参数）
  → 保存后**必须重启该实例** → 随即出现 `emulator-5556 device`（实测 11:46:45 生效）。
- 厂商文档另警告：**雷电9 与雷电14 的「实例0」同时运行会互抢 5555**，后启动者注册不上
  （本次开的是实例1，不同号，故未触发）。

### 7.4 对脚本的影响

- **脚本不受影响、也不会乱跑**：`runner/adbwrap.py` 永远拼 `[adb, "-s", serial]`，
  serial 钉死 `emulator-5554` = 实例0。双设备同时在列时实测：
  `adb -s emulator-5554 exec-out screencap -p` → 1600x900 正常；
  **不带 `-s`** 则 `error: more than one device/emulator`（本工程免疫）。
- 想让脚本改操作别的实例 = ① 改 `package/dist/adb_path.txt` 第 2 行为对应串号；
  ② **并把该实例分辨率设成 1600x900**（`ldconsole modify --index 1 --resolution 1600,900,240` + 重启），
  否则 keymap/锚点全部不适用（本次实例1 是 540x960）。

原始证据：`work/evidence-20260919-adb/multiopen/`（三份监控日志 + 三个采样脚本 + 双设备截帧 + README 时间线）。

## 八、本次产出的文件

| 路径 | 说明 |
|---|---|
| `<platform-tools>\` | 官方 platform-tools 37.0.1（新 adb 主目录） |
| `<platform-tools>\switch_to_official_adb.bat` | **一键把 server 切到官方版**（备用：只想切 server、不想启动脚本时用；纯 ASCII、已实测） |
| `<platform-tools>\launch_emu_with_official_adb.bat` | **默认入口**：切官方 server → 等设备 → 拉起最新 exe（桌面快捷方式已指向它；三条护栏见"二·补"） |
| `package/dist/adb_path.txt` | exe 版 adb 指向（不入 git） |
| `docs/dev/HANDOFF_20260919_exe_release_and_adb.md` | 交接文档（已按本报告更新：任务 1/1b 结项） |
| `docs/dev/LESSONS_20260901.md` §48 | **经验教训入库**（十条可复用方法论：进程路径取证 / 协议版本共存 / A-B 性能 / setx 生效边界 / rc 前置检查 / 可选优化的停手判据 / 启动链自动化 / bat 裸命令名陷阱 / 多开实例与 adb 调试） |
| `docs/dev/RELEASE_CHECKLIST.md` | 发布验收清单（已追加 §4.6 adb 换版验收） |
| `docs/dev/README-发行版.md` | 已更新 §三 adb 路径说明 |
| `work/evidence-20260919-adb/` | **原始证据归档**（按工程既有约定放 `work/`，不入 git）：`README.md` 索引 + 切换日志 / A-B 计时 / 30 天崩溃基线 / 进程轮询 / 被动观测 / **server 复用实验** / 两张关键帧 / live 与 selfcheck JSON / `launcher/`（启动器与快捷方式） / `multiopen/`（多开监控与双设备截帧） |
| `<workspace>\temp\adb_governance_20260919\` | 本次会话的过程目录（可清理；关键件已归档到上一条） |
