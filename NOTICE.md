# 第三方组件与素材声明（NOTICE）

本仓库（FGO Emu Script）的源码以 MIT 许可证发布（见 `LICENSE`）。
运行时依赖以下第三方组件，它们各自遵循其原始许可证：

| 组件 | 用途 | 许可证 |
|---|---|---|
| PySide6（Qt for Python） | 图形界面 | LGPLv3（Qt 公司） |
| OpenCV（opencv-python） | 图像匹配 / 画面识别 | Apache License 2.0 |
| NumPy | 数值计算 | BSD 3-Clause |
| PyInstaller（仅打包时需要） | 生成单文件可执行程序 | GPL-2.0（含 bootloader 例外条款） |

## 关于游戏素材

《Fate/Grand Order》（FGO）及其全部游戏画面、角色立绘、图标、UI 元素的版权归
游戏运营方及其关联公司所有。本仓库**不分发**任何游戏截图、游戏 UI 裁切模板、
助战/队伍参照图或由游戏画面衍生的图像素材（包括但不限于 `anchors/`、
`tests/fixtures/`、`quests/` 内的图像与内嵌图片、`gui/` 下的参照图目录）。

仓库中的 `cv.json`、`skills/*.json`、`gui/keymap.json` 等是**坐标与参数配置**，
不是游戏素材。用户如需运行图像识别，需要自行从自己的游戏画面中采集/标定素材，
详见 `docs/ASSETS.md`。

第三方工具 **Chaldea** 的从者图标等数据同样未随本仓库分发；如有使用，请遵守
Chaldea 项目自身的许可与素材来源规定。

## 免责声明

本项目是非官方的第三方辅助工具，与游戏运营方（Aniplex / TYPE-MOON / 国服运营方等）
无任何关联，也未获其授权或认可。本项目仅供学习交流与个人辅助使用；使用者应自行
遵守所在地区法律、游戏用户协议与相关条款，并自行承担使用风险。
