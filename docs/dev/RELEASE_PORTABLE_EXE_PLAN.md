# 绿色免安装单 exe 发行版 · 打包方案（已存档，未执行）

> **状态：方案存档，尚未实施**。2026-09-17 评审定稿。
> 触发需求（用户）："项目本体不做改动，只是发行一个单 exe 的打包版本，这个版本不需要有
> 测试和修改版本的能力，是固定当前版本的脚本执行能力。日志快照什么的都放 exe 同目录。"
> 追加追问（用户）："这个方案下脚本工具的新建关卡等功能是否能正常使用？还有纹章标定功能
> 是否也能正常使用？" → 见 §6 逐条复核（结论：均可用）。
> **本文件只登记方案，不代表已开工**；实施须用户另行下达指令。

## 0. 一句话方案

用 PyInstaller 以**只读方式**打包当前 `Work\Emu`（源码零改动），产出**单个无控制台 exe**；
exe 旁自动落出 `quests\ runner\out\ work\ anchors\ gui\` 等数据目录，日志/快照/关卡数据与开发版
同构，工具能力（新建关卡、纹章标定、导入录制、计划编辑）保持可用。

## 1. 冻结基线（2026-09-17 实测，供将来施工比对）

| 项 | 值 |
|---|---|
| 工程 | `<workspace>\work\Emu` |
| 版本 | **v1.26.0**（`runner\version.py`），第 26 轮 |
| git HEAD | `2659235` — 第26轮验证：真机连打 9/9 场 rc=0（2026-09-14） |
| 离线测试 | **232 通过 / 1 skip**，88s（`py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"`，工作目录工程根） |
| Python 环境 | Python **3.10.6**、opencv-python **4.7.0**、numpy **1.24.4**、PySide6 **6.11.2**（shiboken6 6.11.2） |
| 模拟器 | `emulator-5554 device`（**在线**，可做 live 验收） |
| 活跃代码 | 13 模块 / 7407 行：`app2.py 1251`、`battle_loop.py 1685`、`plan_runner.py 1173`、`import_record.py 660`、`phase_detect.py 636`、`strategy.py 426`、`card_find.py 379`、`quest_emblem.py 359`、`quest_config.py 286`、`icons.py 182`、`bridge.py 163`、`emblem_match.py 133`、`enemy_presence.py 74` |
| 磁盘 | 工程树约 **3.9GB**：`runner\out` 1.7G、`*.zip` 快照 3.2G（另计）、`work\` 152M、`tests\` 52M（含 fixtures 51M）、`temp\` 44M、`archive\` 34M、`example\` 11M、`anchors\` 9.1M、`gui\` 7.4M（含 `card_refs\chaldea` 6.3M）、`quests\` 813K、`docs\` 240K |
| 打包支持现状 | **零**：全库 0 处 `sys._MEIPASS`/`frozen`；**48 处** `os.path.abspath(__file__)` 相对资源定位 |
| 联网 | 构建期 pip 可用（已实测下载 `pyinstaller-6.22.3-py3-none-win_amd64.whl` 成功）；**运行期不联网**（仅 `build_chaldea_lib.py` 构建期下载纹章图标） |
| 依赖实测量 | `cv2.pyd` 72.3MB + `opencv_videoio_ffmpeg470_64.dll` 26.2MB；`site-packages\PySide6` 641MB（含 WebEngine/Quick/Designer/translations/doc） |

## 2. 硬约束（用户口径）

| # | 约束 | 落实方式 |
|---|---|---|
| C1 | **工程本体零改动** | PyInstaller 只读引用 `runner\`、`gui\`（`pathex`）；不修改、不新增、不删除工程内任何既有文件；所有新增物集中在**新增**目录 `Emu\package\` |
| C2 | 只发行**单 exe** | `--onefile --noconsole`，产物 `Emu-Script-v1.26.0-portable.exe` |
| C3 | **不需要测试能力** | 不打包 `tests\`（52MB，含 51MB fixtures）、`docs\`、构建/基准脚本 |
| C4 | **不需要改版本的能力** | 版本号打包期从 `runner\version.py` 读出并冻结进 exe 版本资源与文件名；exe 内是只读快照 |
| C5 | **日志/快照放 exe 同目录** | 运行期把工程根下的写路径统一重定向到 `<exe目录>\`（见 §5） |

## 3. 架构与"零改动"原理

```
构建期（只读工程）                        运行期（单 exe）
┌──────────────────────────────┐        ┌───────────────────────────────────────┐
│ Work\Emu\ (只读源)            │        │ Emu-Script-v1.26.0-portable.exe        │
│  runner\*.py  gui\*.py        │        │  ├ 解包 → %TEMP%\_MEIxxxx (只读)        │
│  anchors\ gui\card_refs\...   │──打包─▶│  │   anchors\ gui\ runner\ 同级还原      │
│  quests\ gui\keymap.json      │        │  ├ runtime hook：数据路径重写 + 首启解包 │
└──────────────────────────────┘        │  └ 启动 gui\app2.py:main()              │
                                        └──────────────────┬────────────────────┘
                                                           │ 读写
                                        ┌──────────────────▼────────────────────┐
                                        │ <exe目录>\                             │
                                        │   quests\  runner\out\  work\           │
                                        │   anchors\ gui\ archive\                │
                                        └───────────────────────────────────────┘
```

**零改动成立的原因**：全库资源定位都是 `os.path.dirname(os.path.abspath(__file__))` 相对推导；
onefile 按**原目录层级**解包到 `sys._MEIPASS`，冻结模块的 `__file__` 也指向该处，因此
`_MEIPASS\anchors`、`_MEIPASS\gui\card_refs`、`_MEIPASS\gui\keymap.json` **自然命中，无需 shim**。

**唯一需要处理的**：写路径（`_MEIPASS` 只读且每次运行重建）。手段 = PyInstaller **runtime hook**
（打包期独立文件），做法为**前缀白名单重写**：当 `os.path.join` 结果落在
`_MEIPASS\<白名单前缀>\...` 时改写为 `<exe目录>\<同前缀>\...`，其余路径（尤其 `sys.path` 用的
源码目录）**一律不动**，避免影响 import。

> 为什么不是"只重写写操作"：`新建关卡 → 保存计划 → 立即读回`、`标定建档 → 立即重新加载注册表`
> 这类操作**先写后读同一路径**，写与读必须映射到同一目标，否则读到包内旧内容。故采用统一映射。

## 4. 交付物清单（全部新增，均在工程源码树之外）

| 路径 | 作用 |
|---|---|
| `Emu\package\emu_portable.spec` | PyInstaller 规格：入口 `gui\app2.py`、`console=False`、数据集白名单、模块排除、版本资源、图标 |
| `Emu\package\rthook_emu.py` | 运行期钩子：① 数据路径前缀重写 ② 首启解包种子数据 ③ `stdout/stderr` 兜底（`--noconsole` 下为 `None`，防 `print()` 抛 `AttributeError`）④ 崩溃 traceback 落盘到 exe 旁 ⑤ 数据根可写性探测与降级 |
| `Emu\package\build_exe.bat` | 一条命令出包：依赖校验 → 清理 → 构建 → 打印体积/SHA256（构建中转用 ASCII 路径，见 §8 R2） |
| `Emu\docs\dev\README-发行版.md` | 使用说明：双击即用 / 首启生成哪些目录 / 日志位置 / 如何改 `keymap.json` / 如何换 adb 路径 |
| 产物 | `Emu\package\dist\Emu-Script-v1.26.0-portable.exe` + `SHA256.txt` |

## 5. 运行期重定向规则（最终版）

| 工程根下前缀 | 冻结后统一落到 | 是否随包内置（首启解包） |
|---|---|---|
| `quests\` | `<exe目录>\quests\` | ✅ 内置 4 关（含 `record_store\`）作种子，约 813KB |
| `runner\out\` | `<exe目录>\runner\out\` | ❌ 运行期生成（日志/快照/轮询帧/`_adb`） |
| `work\` | `<exe目录>\work\` | ❌ 运行期生成（标定抓帧） |
| `archive\`（含 `quest-deleted\`） | `<exe目录>\archive\` | ❌ 运行期生成（删除关卡归档） |
| `anchors\` | `<exe目录>\anchors\` | ✅ 内置 24 个模板，约 9.1MB（标定会重裁写入） |
| `gui\` | `<exe目录>\gui\` | ✅ 内置 `keymap.json` + `card_refs\`（6.3MB）+ `loop_support.json` + `support_templates\` + `enemy_refs\` |
| 其余（源码、`docs`、`tests`、`example`） | 只读 `_MEIPASS` | 源码进 PYZ；`example\` 视决策（§10-3） |

- **首启解包量**：约 16MB（quests + anchors + gui 资源），一次性，预计 0.3–1s。
- **可写性降级**：`<exe目录>` 不可写（如放在 `Program Files`）→ 自动回退
  `%LOCALAPPDATA%\Emu-Script\`，并在 GUI 日志首行提示实际数据根。
- **保持不变的既有行为**：`DEFAULT_ADB = <LDPlayer-root>\LDPlayer14\adb.exe`（`LDPLAYER_ADB` 环境变量
  仍可覆盖）；`.record` 权威来源仍为用户自行导航到 `<LDPlayer-root>\...\operationRecords`。

## 6. 工具功能可用性逐条复核（回应"新建关卡 / 纹章标定能否用"）

**结论：均可用。** 原因：这些功能只依赖"有一个可写的工程根"，而该根就是 exe 所在目录（§5）。

### 6.1 已实测的完整写路径清单（活跃代码，非归档）

| 写目标 | 触发功能 | 代码位置 |
|---|---|---|
| `<ROOT>\quests\<关>\quest.json` | 新建/复制关卡 | `gui\quest_config.py` `save_quest_config` / `create_quest` |
| `<ROOT>\quests\<关>\plan.json` | 保存计划 / 新建关卡 | `gui\strategy.py` `save_plan`；`quest_config._atomic_json_write` |
| `<ROOT>\quests\<关>\record_store\` | 导入 `.record` | `runner\import_record.py`（`*_preview.txt`、段库 JSON） |
| `<ROOT>\quests\<关>\samples\slot<N>_<色>.png` | 纹章标定·扫描 | `gui\calibrate_emblems.py scan_frame`（`cv2.imencode().tofile`） |
| `<ROOT>\quests\<关>\candidates.json` | 纹章标定·扫描 | 同上 |
| `<ROOT>\quests\<关>\emblems\<色>_<token>.png` | 纹章标定·应用 | `runner\quest_emblem.py`（`buf.tofile`） |
| `<ROOT>\quests\<关>\noem\<色>_ref.png` | 纹章标定·应用 | 同上 |
| `<ROOT>\quests\<关>\emblems.json` | 纹章标定·应用 / 复制关卡改写 | `quest_emblem.save_registry`；`quest_config.duplicate_quest` |
| `<ROOT>\archive\quest-deleted\<名>-<ts>\` | 删除关卡（可恢复） | `quest_config.delete_quest`（`shutil.move`） |
| `<ROOT>\runner\out\gui_log_*.txt` | 启动即写日志 | `gui\app2.py:_setup_logging` |
| `<ROOT>\runner\out\_crash_*.log` | 崩溃落盘 | `app2._install_crash_hooks` |
| `<ROOT>\runner\out\_gui_support\support_frame.png` | 保存助战参照（抓帧） | `app2.on_capture_support` |
| `<ROOT>\runner\out\loop_*\`、`plan_*\`、`calib_settlement_*\` | 运行产物 / 标定输出 | `battle_loop`、`plan_runner`、`calib_settlement` |
| `<ROOT>\runner\out\_gui_poll\` | 状态轮询抓帧 | `gui\bridge.py` |
| `<ROOT>\runner\out\_adb\` | adb 子进程临时文件 | `runner\adbwrap.py` |
| `<ROOT>\work\<关>_cardsel_<ts>.png` | 纹章标定·抓取当前画面 | `app2._pick_calib_frame` |
| `<ROOT>\anchors\<名称带>.png` | 结算期标定重裁模板 | `gui\calib_settlement.py` |
| `<ROOT>\gui\keymap.json` | **无任何代码写入**（见 6.3） | — |
| `<ROOT>\gui\loop_support.json` + `support_templates\` | **dead code**（见 6.4） | `battle_loop.capture_support_templates`（无调用点） |

### 6.2 逐功能判定

| 功能 | 判定 | 说明 |
|---|---|---|
| 新建关卡 | ✅ 可用 | `create_quest` 只写 `quests\`；默认几何**只读** `gui\keymap.json`（包内可读） |
| 复制关卡 | ✅ 可用 | `create_quest` + `shutil.copytree/copy2`（白名单外一律复制，含 `quest.json`、`np3_tpl.png`），并改写 `emblems.json`/`candidates.json`/`plan.json` 的 quest 字段 |
| 重命名 / 删除关卡 | ✅ 可用 | 删除移入 `<exe目录>\archive\quest-deleted\`，可手动恢复 |
| 计划编辑 / 保存 | ✅ 可用 | 写 `quests\<关>\plan.json`；段库经 `load_record_segment` 按 `quest_dir + record_store` 相对解析 |
| 纹章标定·扫描 | ✅ 可用 | 写 `samples\` + `candidates.json`；徽章锚点优先 `quest.json`，否则只读回退 `gui\keymap.json` |
| 纹章标定·应用 | ✅ 可用 | 写 `emblems\` + `noem\` + `emblems.json`，随后 `QE.load_registry` 立即重载 → 出卡行 token 立即可选、运行即用 |
| `.record` 导入 | ✅ 可用 | 写 `quests\<关>\record_store\`（含出处指纹与 `_preview.txt`） |
| 保存助战参照 | ✅ 可用（**无需写盘**） | `battle_loop.save_support_ref` 写内存 `_SUPPORT_REF`（"程序退出即清除"），与冻结环境无关 |
| `calib_settlement` / `calib_enemies` | ✅ 可用 | 写 `<exe目录>\runner\out\calib_*\` 与 `<exe目录>\anchors\`；其"把读数填进 keymap"本就是**人工编辑文件**（代码只打印提示，从不写 keymap） |

### 6.3 `keymap.json` 专项说明

全库对 `gui\keymap.json` **只有读**：`gui\battle_loop.py:303`（`load_keymap`）、`gui\bridge.py:156`、
`gui\calibrate_emblems.py:29`、`gui\quest_config.py:29`、`runner\card_find.py:140`、
`runner\import_record.py:32`、`runner\phase_detect.py:471`、`runner\plan_runner.py:98`。无写入点。
→ 发行版调参方式 = 编辑 `<exe目录>\gui\keymap.json`（首启已解包一份到该处，程序优先读它），
行为与开发版一致，**无功能损失**。

### 6.4 dead code 澄清（不影响发行版）

`battle_loop.capture_support_templates`（写 `loop_support.json` + `support_templates\*.png`）与
`support_template_crops` 实测**无任何调用点**；GUI 走的是内存参照 `save_support_ref`。
`runner\float_probe.py`（只读内存探针）不进默认链路，不进发行包。

### 6.5 两个真实边界（设计取舍，非缺陷）

1. exe 内源码是**冻结快照**：改 `<exe目录>` 里的 `.py` **不生效**；生效的只有数据
   （`quests\` / `work\` / `anchors\` / `gui\keymap.json`）。符合"不需要修改版本的能力"的要求。
2. 换机器的 adb 路径仍需 `LDPLAYER_ADB` 环境变量（既有行为，不改源码；可选增强见 §10-4）。

## 7. 打包内容与体积

### 7.1 白名单（进包）

| 项 | 内容 | 体积 |
|---|---|---|
| 源码 | `gui\*.py`（除 `__pycache__`）+ `runner\*.py`（除 `float_probe.py`，可选） | <400KB |
| `anchors\` | 24 个模板 PNG（`templates\s12_r1_attack_1_0.png` 为历史遗留、无引用，可不带） | 9.1MB |
| `gui\card_refs\` | Chaldea 纹章库 230 枚 + `codes.json`/`cn_names.json`/`emblems.json` | 6.3MB |
| `gui\` 配置 | `keymap.json`、`loop_support.json`、`support_templates\`、`enemy_refs\` | ~240KB |
| `quests\` | 4 关：狂冠海叔 / 娄希三宝具 / 骑冠诺亚 / 月光学姐杀狐2T（含 `record_store\`） | 813KB |
| `example\` | `.record` 快照 | 11MB（**待决策**，§10-3） |

### 7.2 排除（不进包）

`archive\`(34M)、`work\`(152M)、`temp\`(44M)、`tests\`(52M)、`docs\`(240K)、`*.zip`(3.2G)、
`runner\out\`(1.7G)、`__pycache__\`、`build_chaldea_lib.py`、`benchmark_emblem_lib.py`、
`runner\float_probe.py`、`temp\commandCodes.json`（仅构建脚本用）。

### 7.3 Python 侧裁剪与体积预估

- 排除 `QtWebEngine*`/`QtQuick*`/`Qt3D*`/`QtMultimedia*`/`translations`/`doc`/`Designer` 相关；
- 评估排除 `opencv_videoio_ffmpeg470_64.dll`（26MB，项目只用 `imdecode/matchTemplate/resize/cvtColor/threshold/形态学`，不涉视频 IO）——**须实测验证**；
- 不用 UPX（降低误报）；
- **预估单 exe ≈ 150–220MB**（未实建，本方案最大不确定数值，施工时以实测为准）。

## 8. 风险与对策

| # | 风险 | 等级 | 对策 |
|---|---|---|---|
| R1 | 48 处 `__file__` 在冻结下的行为需实证 | 中 | 先出**最小冒烟 exe**验证各关键路径，再出正式包 |
| R2 | **中文路径** `<workspace>\work\Emu` 参与构建；PyInstaller 对中文 `--distpath` 偶报错 | 中 | 构建脚本用**纯 ASCII 中转目录**（如 `%TEMP%\emu_build`）出包后拷回；仍不行则退到"英文路径镜像构建" |
| R3 | `cv2`/PySide6 的 DLL 在 onefile 解包后加载失败 | 中 | 实建冒烟；必要时改 `--onedir` + 7z SFX（仍交付单文件） |
| R4 | 杀软/Defender 误报 onefile | 中 | 加图标 + 版本资源 + 不用 UPX；交付附 SHA256；被拦则改 onedir+SFX |
| R5 | onefile 冷启 2–4s（每次解包） | 低 | 可接受；嫌慢→ onedir + SFX |
| R6 | `--noconsole` 下 `sys.stdout is None`，个别 `print()` 崩 | 低 | hook 内把 `stdout/stderr` 接到日志文件（同时获得启动期日志） |
| R7 | runtime hook 前缀重写是本方案唯一"魔法" | **中** | P2 冒烟 exe 专测两条闭环（§9 L8/L9）后才出正式包 |
| R8 | exe 与工程版本漂移 | 低 | 构建脚本读 `runner\version.py` 写入 exe 版本资源与文件名；文档记录构建 commit |

## 9. 验收标准

| 层 | 项 | 判定 |
|---|---|---|
| L1 启动 | 双击 exe，**无任何控制台窗口**，GUI 正常出现，标题含 `v1.26.0` | 目视 |
| L2 资源 | 4 个关卡出现在列表；模板/纹章库/助战参照加载无异常 | GUI 无错误日志 |
| L3 写盘 | `<exe目录>\runner\out\gui_log_*.txt` 生成；`<exe目录>\quests\` 已解包 4 关 | 文件存在 |
| L4 无注入 | **dry 演练**全流程走通（零点击） | 日志出现 `[DRY]` |
| L5 真机 | 至少 1 轮 `--live`（骑冠诺亚或月光）跑通 rc=0 | 日志 + 实况 |
| L6 工具 | 导入 1 份 `.record` + 保存助战参照 + 计划保存/校验 | 产物落在 exe 目录 |
| L7 安全 | 失败走「撤退」、无令咒/圣晶石路径、AP 仍模板守门 | **源码零改动 = 逐字节继承**，另加静态核对 |
| **L8 关卡管理闭环** | exe 内：新建 `_测试关` → 存计划 → **重启 exe** → 复制为 `_测试关2` → 删除 `_测试关2` | ①`<exe目录>\quests\_测试关\` 有 `quest.json`+`plan.json`+`record_store\` ②重启后仍在 ③删除后出现在 `<exe目录>\archive\quest-deleted\_测试关2-<ts>\` |
| **L9 纹章标定闭环** | exe 内：游戏停在选卡界面 → 「纹章标定」→ 抓帧 → 填 5 槽 → 应用 → 出卡行下拉选新 token → dry 演练 | ①`samples\`/`emblems\`/`noem\`/`candidates.json`/`emblems.json` 全生成 ②下拉出现新 token ③演练日志正确解析该 token（无"未知纹章"告警） |

## 10. 待用户决策（施工前必须确认）

| # | 问题 | 备选 | 建议 |
|---|---|---|---|
| 1 | exe 落地目录 | `Emu\package\dist\`（新增 `package\` 目录，不动既有文件） | 推荐 |
| 2 | 数据根策略 | 探测式：`<exe目录>` 优先，只读时回退 `%LOCALAPPDATA%\Emu-Script\` | 推荐 |
| 3 | `example\*.record`（11MB）是否随包 | 留=保留"导入演示"；不留=更小 | 建议留 |
| 4 | 换机 adb 路径 | (a) 仅环境变量（零改动）；(b) hook 额外读 exe 旁 `adb_path.txt`（仍零源码改动） | 建议 (b)，更绿色 |

## 11. 实施顺序（本次不执行）

| 阶段 | 内容 | 产出 | 预估 |
|---|---|---|---|
| P1 | 装 PyInstaller（6.22.3 已可下载）+ 写 `spec`/`rthook`/`build_exe.bat` | 构建脚本就绪 | 40min |
| P2 | **最小冒烟 exe**：验证 `_MEIPASS`/`__file__`/前缀重写/无窗口 | 冒烟报告（R1/R7 结清） | 40min |
| P3 | 正式出包（白名单 + 排除 + 版本资源 + 图标 + SHA256） | `Emu-Script-v1.26.0-portable.exe` | 30min |
| P4 | L1–L4、L6 验收 | 验收记录 | 1h |
| P5 | L5 真机 live（模拟器在线即可做） | 实跑日志 | 30min |
| P6 | L7 静态核对 + L8/L9 专项验收 + 交付（exe/SHA256/`README-发行版.md`/构建溯源） | 交付包 | 1h |
| P7 | 交付后核对 `git status`（预期仅新增 `package\`，既有文件零改动） | 零改动证明 | 10min |

## 12. 明确不做

- 不重构/精简工程源码（用户口径：项目本体不做改动）；
- 不迁 `archive\`/`work\`/`temp\`/快照 zip（属"项目本体瘦身"，本次不做）；
- 不删改 `tests\`（测试能力仅"不进发行包"，源码与测试保持原样）；
- 不改任何安全铁律相关逻辑（源码零改动即自动继承）。

## 13. 溯源

- 评审会话：2026-09-17（DSH）；实测命令与结论见 §1 各行。
- 本方案产生过程中的两次修订：① 初版只映射 `runner\out`/`work`/`quests` 三处；
  ② 经"新建关卡/纹章标定可用性"复核后，把重定向前缀扩为 6 处并确立"读写同映射"规则（§5）。
- 参考：`docs\LESSONS_20260901.md`（逐轮经验）、`docs\REVIEW_20260913.md`、`docs\REVIEW_20260914.md`、
  `README.md`（目录结构与铁律）。
