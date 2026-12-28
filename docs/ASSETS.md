# 素材说明（ASSETS）

本仓库**只包含**作品/关卡的可分享配置（如 `cv.json`、`skills/*.json`、`gui/keymap.json`、
`gui/device.json`）与源码、文档；**不包含**任何由游戏画面生成的图像与标定参照图。
这样做是为了避免分发游戏画面衍生素材及个人游玩记录。

## 缺失素材时会发生什么

- 纯逻辑测试（脚本编译、DSL 校验、动作计划、路径映射、状态机等）可以正常运行。
- 依赖真实画面/模板的测试与功能，在素材缺失时：
  - 测试用例会自动 `skip`（不会假绿）；
  - 运行时根据模块不同，会在启动预检或执行阶段报错/停手（例如模板缺失时
    相位识别、选卡、选敌、助战匹配等无法确认，工具不会猜测性点击）。

## 需要你自己准备的素材

| 目录 / 文件 | 用途 | 获取方式 |
|---|---|---|
| `anchors/*.png` | 界面锚点模板（AP 界面、纹章、结算、页标题、按钮等） | 从自己的 1600×900 游戏截图中裁切对应 UI 区域 |
| `anchors/templates/` | 附加模板 | 同上 |
| `gui/card_refs/`（`chaldea/` 等） | 从者/礼装/纹章图标参照 | 由你自己的截图或合法的第三方数据生成，**不要提交回本仓库** |
| `gui/enemy_refs/enemy_*.png` | 敌方立绘参照 | 自己的游戏截图 |
| `gui/support_templates/` | 助战列表模板（礼装、名字条、头像） | 自己的游戏截图 |
| `quests/<关卡名>/` 内的图像/`support_ref.json`/`team_slot_*.png`/`record_store/` | 关卡专属地图、助战参照、队伍截图、录像段库 | 用 GUI 录制/标定，或由自己的 `record` 文件导入 |
| `tests/fixtures/**` | 测试用真实画面帧、关卡夹具 | 自己的游戏截图/录制；文件名需保留既有测试引用的名字（见 `tests/` 中引用） |

> 注意：`quests/` 目录**整体未随仓库分发**（其中包含关卡专属图片与内嵌 base64 裁图）。
> 仓库只保留 `skills/*.json` 这类纯动作/技能模板。首次使用请在 GUI 中新建关卡与标定，
> 或自行准备后放入 `quests/`。

## 标定要点

1. 模拟器分辨率固定为 **1600×900**，坐标与阈值全部按此分辨率设定。
2. 参考 `docs/DSL_V1_SCHEMA.md`、`docs/EMBLEM_CALIBRATION.md`、
   `docs/EMBLEM_CALIBRATION_GUIDE.md` 与 `docs/THRESHOLDS.md`。
3. GUI 中的标定/截图功能会生成对应素材；不要把自己采集的素材提交到公开仓库。
4. 建议先用只读 / dry-run 方式核对识别结果，再开启自动执行。

## 贡献者注意

- 提交前不要把自己生成的 `anchors/`、`quests/`、`gui/card_refs/`、`gui/enemy_refs/`、
  `gui/support_templates/`、`tests/fixtures/` 中的图片、录屏、个人路径或账号信息带入 PR。
- 仓库提供的 `.gitignore` 默认忽略 `data/`、`temp/`、`work/`、`runner/out/`、`package/dist/`
  等运行产物；如需新增忽略项请同步 `package/publish_scan.py` 的排除规则。
