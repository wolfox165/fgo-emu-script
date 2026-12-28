# 贡献指南（CONTRIBUTING）

感谢你愿意改进 FGO Emu Script。

## 开发环境

- Windows 10/11 x64，**Python 3.10**（`py -3.10 -X utf8`）。
- 安装依赖：`py -3.10 -m pip install -r requirements-dev.txt`
- 运行测试：`py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"`
  （素材缺失时相关用例会 skip，属预期）。

## 提交前检查

1. 确保没有把任何**游戏画面素材**（截图、裁切模板、参照图、`tests/fixtures` 图片、
   `anchors/`、`gui/card_refs/`、`quests/` 等）加入提交。
2. 确保没有加入**个人隐私信息**：账号/引继码、内网 IP/NAS 地址、本机用户名路径、
   邮箱、设备序列号等。运行 `py -3.10 -X utf8 package\publish_scan.py` 自查。
3. 修改 `.bat`/`.cmd` 时保持纯 ASCII + `chcp 65001`，不要引入需要本机特路径的硬编码。
4. 涉及界面/点击逻辑的改动，请说明是否在真机验证过，以及失败的兜底行为；
   安全铁律（失败只选撤退、绝不用令咒/圣晶石、AP 只按所选举果实、非好友不发好友申请、
   未知界面停手）不得被破坏。
5. 新增测试尽量不依赖真实素材；必须依赖时请让它在素材缺失时显式 skip。

## Issue / PR

- Bug 反馈请使用 issue 模板，说明版本（`runner/version.py`）、模拟器与分辨率、
  复现步骤、期望与实际结果、相关日志（请先脱敏）。
- PR 请保持改动聚焦，附上测试结果（通过 / 跳过数量）。

## 许可

贡献的代码默认以 MIT 许可证发布。
