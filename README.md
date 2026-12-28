# FGO Emu Script

面向 Windows 的《Fate/Grand Order》（FGO）**模拟器视觉脚本工具**：在雷电模拟器里
通过 ADB 截取游戏画面，用 OpenCV 做画面识别与模板匹配，再按「关卡计划 / DSL
脚本」自动完成战斗与日常点击。

> 非官方项目，与游戏运营方无任何关联。仅供学习与个人辅助使用，请遵守当地法律与
> 游戏用户协议。完整说明见 [NOTICE.md](NOTICE.md)。

## 功能一览

- **图形界面（PySide6）**：关卡管理、队伍/助战配置、回合计划编辑、技能与出卡策略编辑。
- **DSL 脚本**：按回合声明式描述技能释放、选敌、出卡、换人等动作，支持 GUI 编辑与导入/导出。
- **视觉识别**：基于 OpenCV 的模板匹配与像素统计，识别界面相位、技能/宝具就绪、选卡、选敌、
  助战列表等。
- **ADB 控制**：雷电模拟器 + ADB（截图、点击、滑动），支持 dry-run 只读模式。
- **可复现测试**：纯逻辑测试无需游戏素材即可运行；涉及真实画面的测试在素材缺失时自动跳过。

## 能力边界（请先阅读）

- 仅面向 **Windows 10/11 x64**，游戏画面固定为 **1600×900**（所有坐标与阈值按该分辨率标定，
  换分辨率需要重新标定）。
- 雷电模拟器为唯一验证过的模拟器。ADB 路径可用环境变量 `LDPLAYER_ADB` 指定，
  未指定时自动查找常见雷电安装目录（`LDPlayer14` / `LDPlayer9`），找不到再回退到 PATH 上的 `adb`。
- 依赖画面模板与素材，本仓库**不包含游戏画面衍生素材**（详见 [docs/ASSETS.md](docs/ASSETS.md)），
  首次使用需自行采集/标定。
- 不提供按从者身份区分同色指令卡的能力；出卡策略基于卡片颜色/位置等可见特征。
- 不保证弱网/卡顿/特殊活动界面下的表现；遇到未知界面会停手并保留现场日志。

## 系统要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10 / 11 x64 |
| Python（源码运行） | **Python 3.10**（`py -3.10`），并启用 `-X utf8` |
| 模拟器 | 雷电模拟器（LDPlayer 14 或 9），分辨率 1600×900 |
| ADB | 可用 `LDPLAYER_ADB` 指定，或放在常见雷电目录 / PATH |
| 显示 | 正常桌面环境（GUI 需要） |

## 快速开始（源码运行）

1. 安装 **Python 3.10**（安装时勾选 `py` 启动器），确认 `py -3.10 -V` 可用。
2. 获取本仓库源码（克隆或下载 zip 解压）。
3. 安装依赖：

   ```bat
   py -3.10 -m pip install -r requirements.txt
   ```

4. 准备素材（首次使用必须）：本仓库不含游戏画面素材。请按
   [docs/ASSETS.md](docs/ASSETS.md) 的说明采集/标定 `anchors/`、`tests/fixtures/`
   等素材，或在 GUI 中按提示完成标定。
5. 启动界面：

   ```bat
   gui\run_gui.bat
   ```

   或直接运行：

   ```bat
   py -3.10 -X utf8 gui\app2.py
   ```

6. 在 GUI 中配置 ADB 设备、队伍/助战、关卡回合计划，建议先用只读/dry-run 模式核对识别结果。

> 注意：本机 `python` 可能是 Python 3.14（其他机器也可能是 3.12/3.13），**请始终用
> `py -3.10 -X utf8`** 运行；换解释器可能因编码差异导致看似回归的失败。

## 安全铁律

本工具在游戏里自动点击，可能消耗游戏资源。我们坚持以下规则：

1. **失败只选撤退**，绝不使用令咒/圣晶石等稀有资源。
2. **AP 只按用户所选举果实**恢复，不自动切换果实类型。
3. 助战列表中出现非好友时，若给出「是否发送好友申请」提示，**只点「结束/取消」**，绝不发送好友申请。
4. 遇到未知界面或无法确认的相位时**停手并保留现场**，不做猜测性点击。

使用前请自行确认脚本与策略，不要在有重要资源消耗风险的场景下无人看管运行。

## 运行测试

离线逻辑测试（无需游戏素材，涉及真实画面的用例会自动跳过）：

```bat
py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"
```

- 必须使用 **Python 3.10 + `-X utf8`**。本机 `python` 默认可能是 **3.14**，直接用它会因编码差异出现假失败。
- 素材相关的测试需要先按 [docs/ASSETS.md](docs/ASSETS.md) 准备 `tests/fixtures/` 等数据；
  未准备时这些用例会显式 `skip`，不是静默通过。
- 公开仓库无素材基线（2026-12-28）：`Ran 187 tests ... OK (skipped=48)`；
  缺少素材的测试模块会整体跳过（原因写明缺 `tests/fixtures/`、`anchors/`、`quests/`、`work/`、`example/` 等，自采方式见 [docs/ASSETS.md](docs/ASSETS.md)）。
  补齐素材后全量约 1267 项可达（其中仍含少量需真机 adb/现场帧的用例）。

## 打包可执行文件（可选）

打包流程与素材前置见 [docs/BUILD.md](docs/BUILD.md)。注意：首版仓库**不提供**内含
游戏素材的 exe；如需自行打包，请先准备好素材并用 `build_exe.bat` 构建到运行目录
（默认 `%LOCALAPPDATA%\Emu-Script\app`，可用 `EMU_DIST` 覆盖）。

## 文档导航

- [docs/ASSETS.md](docs/ASSETS.md) — 素材缺失说明与自采/标定指南
- [docs/BUILD.md](docs/BUILD.md) — 打包与发布步骤
- [docs/DSL_V1_SCHEMA.md](docs/DSL_V1_SCHEMA.md) — DSL 脚本结构
- [docs/EMBLEM_CALIBRATION.md](docs/EMBLEM_CALIBRATION.md) — 纹章标定说明
- [docs/THRESHOLDS.md](docs/THRESHOLDS.md) — 阈值说明
- [docs/CHANGELOG.md](docs/CHANGELOG.md) — 版本变更摘要
- `docs/dev/` — 开发过程记录（已脱敏，仅供查阅历史背景）

## 已知限制

- 仅验证过雷电模拟器 + 1600×900；其他模拟器/分辨率未验证。
- 不随库分发游戏素材与预标定参照图，需要用户自行采集。
- 仅验证过 Python 3.10；更高版本未验证。
- 首版不提供预编译 exe（避免传播游戏素材），需要自行打包。

## 贡献

欢迎提交 issue 与 pull request，请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。
安全问题请按 [SECURITY.md](SECURITY.md) 私下报告。

## 许可

代码以 MIT 许可证发布，见 [LICENSE](LICENSE)；第三方组件与素材声明见 [NOTICE.md](NOTICE.md)。
