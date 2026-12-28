# 打包说明（BUILD）

本项目验证过 Python 3.10。打包会生成单文件 exe（PyInstaller），产物目录在源码之外。

## 前置条件

1. Windows 10/11 x64，Python 3.10（`py -3.10 -X utf8`）。
2. 安装运行与打包依赖：

   ```bat
   py -3.10 -m pip install -r requirements-dev.txt
   ```

3. 准备素材：打包会把 `anchors/`、`quests/`、`skills/` 等作为种子数据带入或引用
   （具体清单见 `package/emu_portable.spec` / `package/gen_manifest.py`）。公开仓库
   默认不含游戏素材，请先按 [ASSETS.md](ASSETS.md) 自备。

## 步骤

1. 在仓库根目录确认版本号：`runner/version.py` 中的 `VERSION` 为唯一来源。
2. 记录测试基线（可选但推荐）：

   ```bat
   py -3.10 -X utf8 package\record_baseline.py
   ```

3. 执行构建：

   ```bat
   package\build_exe.bat
   ```

   - 产物默认输出到 `%LOCALAPPDATA%\Emu-Script\app`（可用环境变量 `EMU_DIST` 覆盖）。
   - 脚本会先生成图标、版本资源与 `assets_manifest.json`，再调用 PyInstaller。
4. 冒烟与验收（在仓库根目录）：

   ```bat
   py -3.10 -X utf8 package\smoke_exe.py
   py -3.10 -X utf8 package\accept_exe.py
   ```

5. 打包产物目录中会生成 `Emu-Script-<版本>-portable.exe` 与运行数据。

## 公开发布注意

- 不要把含游戏素材的 exe 或 `package/dist/` 提交/发布到公开仓库；本仓库首版只发布源码。
- 提交前运行 `py -3.10 -X utf8 package\publish_scan.py`，确认隐私/素材扫描通过。
- 打包后检查 `package/build_reports/`、日志与报告中不包含个人路径或内网地址。

## 启动器说明

- `package/launcher/*.bat` 为可选启动器：优先读取环境变量 `ADB`，否则使用 PATH 上的 `adb`；
  `DIST` 默认是脚本所在目录，可用环境变量覆盖。详见 `package/launcher/README-launcher.md`。
- 启动器沿用旧工作流中的「固定官方 adb server」思路，但不是必需组件；日常可直接运行 exe。
