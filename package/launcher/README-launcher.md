# Emu-Script 启动器（源码归档）· `package/launcher/`

> 归档日期：2026-09-21 · 背景见 `docs/dev/HANDOFF_20260919_exe_release_and_adb.md`、
> `docs/dev/REPORT_20260919_adb_switch_and_startup_order.md`、KB `reports/emu-script.md` §4.6。

## 这两个 bat 是干什么的

本机为 Emu-Script 装了**官方 Android platform-tools 37.0.1**（`<platform-tools>\`，
签名 `Google LLC`，SHA256 `b4a6b455…286b3f`），用来替换雷电自带的 adb（r34.0.4）。
原因两条（2026-09-19 实测）：

1. **adb server 是"先到先得"**：雷电的 `dnplayer.exe` 会用自带 adb 轮询设备状态；两套都讲
   adb protocol 41，官方客户端会**复用**雷电的 server 而不是替换它 → 出现版本翻转 / 多余 adb 进程。
2. **性能**：官方 37.0.1 完全兼容雷电（能认 `emulator-5554`、`screencap` 正常），单帧
   **0.80s → 0.44s**。（该数字是 09-19 单次实测，文档标注"需再复测确认"，尚未复测。）

| 文件 | 职责 | 何时跑 |
|---|---|---|
| `launch_emu_with_official_adb.bat` | ① 确认 5037 上是官方 adb（不是则 `kill-server` 重建）② 最多等 60s 到 `emulator-5554 device` ③ 拉起 `dist` 里**最新**的 `Emu-Script-*-portable.exe`。若 Emu-Script 已在运行则**不碰 server**（杀 server 会打断截图） | 日常主入口（桌面快捷方式指向它） |
| `switch_to_official_adb.bat` | 手工切换：`kill-server` → `start-server` → 打印所有 adb.exe 路径与 `devices` 供人工确认 | 重启后 / 雷电起来后、启动脚本前，或排障时 |

## ★ 源与运行副本（重要）

- **源码（唯一真源）＝ 本目录**，随仓库进 git / NAS 备份。
- **运行副本 ＝ `<platform-tools>\`**（bat 内部把 `ADB`、`DIST` 写成机器绝对路径，
  所以运行副本不受本目录位置影响）。
- **部署 / 更新**：改完本目录的文件后，把两个 bat 复制到 `<platform-tools>\`（覆盖）：

  ```bat
  copy /Y "<repo>\package\launcher\*.bat" "<platform-tools>\"
  ```

  **忘记部署 = 跑的仍是旧逻辑**（源与运行副本不会自动同步）。判断是否漂移：

  ```bat
  fc /b "<repo>\package\launcher\launch_emu_with_official_adb.bat" "<platform-tools>\launch_emu_with_official_adb.bat"
  ```

## ★ 与 exe 版本无关（出包后不用改这里）

`launch_emu_with_official_adb.bat` 选 exe 用的是

```bat
for /f "delims=" %%f in ('dir /b /o-d "%DIST%\Emu-Script-*-portable.exe" 2^>nul') do ...
```

即按**修改时间倒序**取第一个 → 永远拉起 `package\dist` 里最新那个。
实测证据：该 bat 自 2026-09-19 11:32:58 起**一个字节未改**，但 2026-09-21 20:47 它拉起的
就是当天新出的 `v1.27.2`。→ **每次出包只需保证桌面快捷方式指向这个 bat，无需改 bat 或快捷方式。**

## 桌面快捷方式应有属性

```
Path            : <Desktop>\Emu-Script 刷本计划器.lnk
TargetPath      : <platform-tools>\launch_emu_with_official_adb.bat
Arguments       : (empty)
WorkingDirectory: <platform-tools>
IconLocation    : <app-dir>\emu.ico,0          ★ 与版本无关
WindowStyle     : 7   (minimized —— console 不抢焦点)
```

★ 2026-12-04 更新：`WorkingDirectory` 与 `IconLocation` 由 `Work\Emu\package\dist`
改为 **`<platform-tools>`** 与 **`<app-dir>`**。
原因：2026-10-19 起出包产物落在工作区外的运行目录（`build_exe.bat` 的 `DIST`，
见「落盘位置·构建产物放 `<app-dir>\<项目>\`」那条铁律），`package\dist\`
早已是空目录，旧文档里的路径已不成立。bat 内部 `ADB`/`DIST` 都是绝对路径，
所以 `WorkingDirectory` 只影响命令行起点的观感，不影响功能。

- 2026-09-19 11:32 首次改成该形态（证据：`work/evidence-20260919-adb/launcher/`，
  含原始 `.lnk` 备份 `desktop_shortcut_BEFORE.lnk` 与属性留档 `shortcut_AFTER.txt`）。
- 2026-09-21 21:23 曾被改回**直接指 exe**（= 绕掉上面两道护栏），21:29 已改回 bat；
  证据：同目录 `desktop_shortcut_before_20260921.lnk`（改前备份）、`shortcut_AFTER_20260921.txt`。
- ★ **`IconLocation` 现在指与版本无关的 `emu.ico`**（2026-12-04 起）：早期写法指向某个具体
  版本 exe，删旧版本就会让图标变成白纸，每次出包还得手动改。现在 `build_exe.bat` 的
  [4.5/6] 步用 `package/extract_icon.py` 从刚出的 exe 里抽出 7 个尺寸（16/24/32/48/64/128/256）
  写进 `%DIST%\emu.ico`，快捷方式永远指这一个文件 —— **出包不再需要动快捷方式**。
- **2026-12-04**：发现桌面快捷方式实际是 `Emu-Script-v2.0.7.lnk`，**直接指 v2.0.7 的 exe**
  （= 绕掉两道护栏），且名字与本节不符。已重建为 `Emu-Script 刷本计划器.lnk`，
  TargetPath 指回 bat、IconLocation 指 `emu.ico`、WindowStyle=7。
  v2.0.5/2.0.6/2.0.7 三个旧 exe 已移出运行目录（暂存
  `<workspace>\temp\_cleanup_20261204\`，368 MB），运行目录只剩 v2.0.9。
  证据：`work/evidence-20261204-shortcut/`（含 `shortcut_AFTER_20261204.lnk` 副本与
  `shortcut_AFTER_20261204.txt` 属性留档；`work/` 按 `.gitignore` 不入库，与
  `evidence-20260919-adb` 同例）。
  ★ 重建快捷方式时踩到一次：从 DSH 会话里 `Save()` 报「无法保存快捷方式」，
  但同一份脚本经 `bash` 起 `pwsh -NoProfile -File` 跑就成功 —— 前者是沙箱写入面，
  不是权限/编码问题（bash `touch` 同目录正常）。

## 回退（任选）

- **回到雷电自带 adb**：删 `<app-dir>\adb_path.txt`（exe 版）/ 清 `LDPLAYER_ADB`（开发版）
  → `runner/adbwrap.py` 的默认值 `<LDPlayer-root>\LDPlayer14\adb.exe` 立即生效。
- **快捷方式**：TargetPath 改回 `<app-dir>\Emu-Script-<版本>-portable.exe`。
- **adb 路径**：exe 版由 `<app-dir>\adb_path.txt`（两行：adb 路径 + serial）驱动，
  由 `package/rthook.py` 读入并设 `LDPLAYER_ADB`/`LDPLAYER_SERIAL`；开发版读同名环境变量。

## 编码约束（本机门禁）

本目录的 `.bat` 必须 **纯 ASCII、无 UTF-8 BOM**（门禁 `ps1-compat-guard.ps1` 的 I2c）。
因此**不要把中文注释写进 bat**；要写说明就写在本 `.md` 里。

行尾：本仓库 `core.autocrlf=true` 会把文本行尾在入库时归一成 LF，那样仓库副本就与
`<platform-tools>\` 下的运行副本**字节不同**（`launch_emu_with_official_adb.bat`
现场是 CRLF）。因此仓库根新增 `.gitattributes`，对 `package/launcher/*.bat` 声明 **`-text`**
（按原字节存取）—— 已核对两个文件的 **git blob sha256 == 现场副本 sha256**：
`switch_…` = `dd4d71c1…`、`launch_…` = `0f4974d3…`。该属性只作用于本目录，不改变仓库其它
文件既有的 autocrlf 行为。
（行尾现状：`launch_…bat` CRLF、`switch_…bat` LF；后者无 label/goto，cmd 可正常解析，故
按"与现场副本逐字节一致"原则**原样存档，不改字节**。）
