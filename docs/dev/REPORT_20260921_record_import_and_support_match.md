# REPORT 2026-09-21 · exe 导入 record 失败 + 助战"匹配上了却点错人"

版本：**v1.27.2**（第 27 轮内补丁 2）

两个用户报障，均已定位、复现、修复、离线验证完毕；**真机 live 一轮待用户执行**。

---

## 一、Bug 1：exe 版「导入 record」报 `FileNotFoundError(2, '系统找不到指定的路径。')`

### 1.1 现象与证据

| 时间 | 来源 | 内容 |
|---|---|---|
| 13:39:47 | `package/dist/runner/out/_crash_main_20260921_133947.log` | 新建关卡时 `quest_config.py:43 _atomic_json_write → entry.py:263 inner`，`WinError 3`：`dist\quests\剑冠武藏\quest.json.tmp` → `...\_MEI000030382\quests\剑冠武藏\quest.json` |
| 13:56:07 / 13:57:06 / 18:51:25 | `gui_log_20260921_*.txt` | 同一关卡三次「导入失败: FileNotFoundError(2, '系统找不到指定的路径。')」 |
| 现场残留 | `package/dist/quests/剑冠武藏/` | `quest.json.tmp`（899B，与开发版 `quest.json` **哈希相同**）+ `record_store/剑冠剑r五宝.json.tmp`（2792B，= 已成功序列化的段库） |

残留物形态本身就是结论：**tmp 写成功、`os.replace` 失败**。

### 1.2 根因

`package/entry.py` 的路径映射把 `BUNDLE(_MEIPASS) → HOME(exe 同目录)` 的改写做成了
"包一层"的 `wrap1()`，而 **`wrap1` 只映射第一个位置参数**：

```python
def wrap1(fn):
    def inner(path, *a, **kw):
        return fn(_map_path(path), *a, **kw)   # ← 只有第 1 个参数被映射
```

它同时被用来包 **双路径参数** 的 API：`os.rename`、`os.replace`、
`shutil.copy/copy2/copyfile/copytree/move`。于是

```
os.replace(HOME\...x.json.tmp,  <_MEIPASS>\quests\<关卡>\...x.json)
             ↑ 已映射               ↑ 未映射
```

- **运行时新建的关卡**：`<_MEIPASS>\quests\<关卡>\` 在安装包里不存在 →
  `WinError 3`（Python 映射为 `errno 2`）→ quest.json / plan.json / 段库 JSON 全写不下去。
- **包内已有的关卡**：目标目录存在 → 替换"成功"，但文件被搬进 `_MEIPASS`，
  **进程退出即随临时目录消失**（界面当下正常、重启后数据没了）。这条更隐蔽，用户此前
  可能遇到过"导入成功但重启后段库/配置不见了"。

修复前用与 `wrap1` 逐字相同的代码离线复现，报错字符串与 GUI 日志**逐字节一致**。

### 1.3 修复

| 项 | 改动 |
|---|---|
| A1 | `entry.py` 新增 `wrap2()`，`src`/`dst` 两个位置参数都过 `_map_path`；`os.rename/replace` 与 `shutil.copy/copy2/copyfile/copytree/move` 改用它（`rmtree` 保持 `wrap1`）。两个包装器提到模块级，便于单测 |
| A3 | `runner/quest_emblem.py:337-351`、`gui/calibrate_emblems.py:62` 的 `ndarray.tofile(fp)` 改为 `open(fp,"wb").write(buf.tobytes())`——`tofile` 既不经过 `open` 也不经过 `os.*`，**完全绕过映射**（且 ndarray 是 C 类型无法 monkeypatch），exe 里纹章模板 PNG 会写进 `_MEIPASS` 或直接报错 |
| A5 | `import_record.import_many` 把 `record_path/tmp_path/store_path` 挂到异常上；`app2._fmt_io_ctx` 打印三个路径 + errno/winerror（旧文案"请确认 .record 文件完整"归因方向完全错了——解析其实已成功）；四个关卡管理入口的 `except ValueError` 扩为 `(ValueError, OSError)`（否则异常直接冒到 exe 级 excepthook，界面只留一份 crash log） |
| A2 | 新增 `tests/test_path_map.py`（5 项：`wrap1`/`wrap2` 映射语义 + **子进程伪造 frozen** 跑真 `patch_paths()`，覆盖"新建关卡 / 导入 record / 既有关卡不得写进 BUNDLE / 纹章 PNG"四个场景）；新增 exe 级专用验收 `<exe> --selftest-import`（见 §四） |

### 1.4 验证

- `tests/test_path_map.py` 5/5 通过（含"BUNDLE 侧不得出现同名文件"的反向断言）。
  ★另有一条**反向对照** `test_regression_actually_catches_the_bug`：把 `wrap2` 换回
  `wrap1`（= 修复前行为）时，冻结态端到端用例**必须变红**。实测该模式下子进程精确复现
  现场报错形态：`quest_config.py:43 _atomic_json_write → entry.py wrap1 inner →
  FileNotFoundError [WinError 3] 系统找不到指定的路径。`（src=HOME tmp → dst=_MEIPASS）。
  没有这条，"回归测试"随时可能退化成"永远绿的摆设"。
- 旧的 3 条 v3 时代助战单测已改用 v4 真正生效的 `_name_score()` 口径（它们原先拿**已退役的
  零位移 `_text_iou`** 去比**新阈值**，属于"绿得偶然"）。
- 全量离线测试 **260 通过 / skip=1**（基线 239；本轮 +21）。
- exe 级：`--selftest-import` PASS（报告含 `store_not_in_bundle=true`）。

---

## 二、Bug 2：助战「匹配上了却点错人」（原版 + exe 版都有）

### 2.1 先回答用户的两个问题

**① 名字是截图匹配，不是 OCR。** 全工程无任何 OCR 依赖；做法是把第一行的**御主名文本条**
裁下来当模板，比对时算"二值墨迹掩码"的 IoU 与 CCOEFF（`_text_mask` / `_text_iou` /
`_tpl_score`）。OCR 只在 v1.27.2 作为**可选**确认器引入（默认关闭，见 §三）。

**② 阈值（旧 v3）：**

| 判据 | 参数 | 旧值 |
|---|---|---|
| 名字掩码 IoU（**主判据**） | `SUP_NAME_IOU_TH` | **0.55** |
| 名字掩码 CCOEFF（备选） | `SUP_NAME_CC_TH` | 0.85 |
| 次高优势（IoU / CC） | `..._MARGIN` | 0.12 / 0.08 |
| 头像否决门 | `SUP_PORT_MIN` | 0.30 |

两条名字判据是 **OR**——IoU ≥ 0.55 单独就能放行，远低于用户要求的"≥95%"。

### 2.2 现场复现

`runner/out/gui_log_20260921_135923.txt`（quest=剑冠武藏）：

```
[14:02:23] 已保存助战参照[第一行]
[14:02:36] 助战匹配：行1 名字=1.00 头像=1.00   ← 正确
[14:06:27] 助战匹配：行1 名字=0.59 头像=0.36   ← 点错人
[14:14:02] 助战匹配：行1 名字=0.69 头像=0.87   ← 同从者、不同好友，也点错
```

用两帧原图逐行复算，数值与日志完全吻合（行1 `IoU 0.592 / CC 0.610 / 头像 0.357`）。
把名字窗并排渲染后一目了然：

```
参照 = 「水银」   命中并点击 = 「绾红绫」   同页另两行 = 「虾仁炒面」「超级无语」
```

对全量证据帧（`tests/fixtures` + `runner/out` + `package/dist/runner/out`，50+ 行）打分：
**错人样本上限 `IoU 0.672 / CC 0.702`，而门槛 0.55 落在错人分布内部** → 误点是必然而非偶然。

### 2.3 根因（三条，缺一不可）

1. **OR 逻辑**：IoU 0.55 把判别力更强的 CC 分支旁路了（现场所有误点分数的 `名字=` 值都
   < 0.85，即全部来自 IoU 分支）。
2. **margin 在"只有一行过头像门"时形同虚设**：`second is None` 直接放行——正是误点现场
   （同页另两行头像分 0.054 / 0.010，全被 0.30 门滤掉）。
3. **两条判据都是零位移逐像素比较**：行带 y0 实测抖动 ±13px、字距/抗锯齿差异，使
   **同一个人跨样式只能到 0.742**，与错人上限 0.672 几乎重叠。

### 2.4 修复（v4）

| 项 | 内容 |
|---|---|
| 名字窗 | `(380,620)/h66` → **`(366,640)/h46`**：左界前移到名字真实起点，右界止于「等级」列之前（"最后登录"随时间变、等级会变，纳入模板会把"好友升级"变成拒信） |
| 对齐 | 新增 `_name_score()`：**二维位移搜索**（±8 x / ±4 y）取最大掩码 CC 与最大 IoU |
| 判据 | OR → **AND**：`IoU ≥ 0.82` **且** `CC ≥ 0.86`，且与次高行同时满足两条优势门（IoU 差 ≥ 0.15 **且** CC 差 ≥ 0.10）；唯一候选不再绕过绝对门槛 |
| 头像门 | **保持 0.30**——标定证明**抬不动**：硬负样本头像分 0.648 > 硬正样本 0.610 |
| 观测 | 命中日志同时打印 `名字IoU / 名字CC / 头像`；命中时落 `_support_match_rowN.png`（参照 vs 命中行并排复核图） |
| 参照 | 可指定行（GUI 新增「第 N 行」控件）；参照**落盘到关卡目录** `support_ref.json`，换关/重启自动载入（旧版内存参照"退出即清、换关即清"，用户每轮都要重点一次） |

### 2.5 标定数据（决定阈值的依据）

窗口 `(366,640)/h46` + `±8/±4` 位移，全部标注对实测：

| 样本 | 类型 | IoU | CC |
|---|---|---|---|
| P1 self-0902 | 正 | 1.000 | 1.000 |
| P2 self-0908 | 正 | 1.000 | 1.000 |
| **P3 跨样式**（诺亚浅条黑字 vs 深条白字+金符号） | 硬正 | **0.915** | **0.951** |
| 最差负样本（P3 同页异人行） | 负 | 0.650 | 0.768 |
| N1 刷新异列表 | 负 | 0.489 | 0.496 |
| N2 换页 0908 | 负 | 0.279 | 0.225 |
| N4 现场误点 | 负 | 0.548 | 0.602 |
| 真机页内三行两两（2026-09-21 实拍） | 负 | ≤0.481 | — |

阈值取 **IoU 0.82 / CC 0.86**（两条优势门 IoU 0.15 / CC 0.10）：IoU 余量 +0.265、
CC 余量 +0.182，落在正负之间偏"拒绝"侧（本着"宁可漏、不可错"）。**没有取 0.95** 的原因：
唯一已知的跨样式真样本是 0.915，0.95 会把它拒掉 → 退回 §36 的"反复刷新 rc=6"。

两条负向标定结论（都写进常量注释，防后人"顺手调参"）：

- **窗口不能收窄**：实测名字列的 x 起点在不同 UI 实例/时期间会漂移，收窄到 `(500,760)`
  会让 0908 正样本行的异人分数从 0.19 涨到 0.64。
- **位移半径不能放大**：±4/±8 结果一致，**±12 起**负样本被"搜索对齐"抬高到 0.742/0.841。

### 2.6 验证

- 现场误点帧（已固化为 `tests/fixtures/support_20260921_page_wrong.png`）现在**必须无匹配**：
  `test_scan_rejects_20260921_wrong_person_live`。
- 真机帧（`support_20260921_onscreen.png`，三行 = 单字「澡」/「咕哒子酱」/「阿撒托丝」）：
  参照第 r 行必须命中第 r 行（`test_live_page_picks_the_referenced_row`）。
- 跨样式硬正样本加强断言：命中分数必须 ≥ 门槛。
- 参照落盘/载入/越界行报错各一条。

---

## 三、B2（可选 OCR 确认器）：实测结论与默认关闭的理由

用户希望"名字最好是文本级精确匹配（95%+）"。已把 OCR 接成**可选确认器**
（`gui/support_ocr.py`，`keymap.loop.support_ocr`，默认 `off`），但**实测后默认不开**：

| 引擎 | 成本 | 实测（本项目名字：短名 + 彩色描边字） |
|---|---|---|
| Windows.Media.Ocr（系统自带 `zh-Hans-CN`） | 0 依赖 | 短名几乎全返回空；长名错字（`超级无敌我爱你` → `超 级 无 敌 我 岩 你 ！`）→ **不可用** |
| RapidOCR(PP-OCR onnx) | +onnxruntime+模型（实测裸装 310MB，按需钉版约 +60~80MB） | 长名准（`虾仁炒面` ✓、`超级无敌我爱你` ✓）；短名错：`水银`→`水铂`、真机 `咕哒子酱`→`咕哒子雪`、`阿撒托丝`→`撒址 2` |

**开启后只可能把真好友判成陌生人（流程停下），不会新增点击**（`confirm` 只返回
`None`/`True`/`False`，`False` 才否决，且只在图像判据已命中时调用，每页最多一次）。
反过来若拿它当"精确门"的默认值，会把 `水银` 这种真名永久拒掉。

> 语义澄清：**图像分数不是"文本相等"**。v4 已经把"同人 ≥0.915 / 错人 ≤0.650"做到位，
> 但"≥95%"这个数只有换成 OCR/文本比对才有意义——而现有两条引擎在本项目素材上都不够准。
> 如仍要上 OCR，建议：钉版只装 `onnxruntime + rapidocr-onnxruntime`（别裸装）、
> 先跑一套 20~30 帧的标注集验准确率、并把 `support_ocr` 保持默认 off、按关开启。

---

## 四、顺带发现并修掉的问题

1. **验收脚本自身的假失败（`accept_exe.py` / `smoke_exe.py`）**：`before = os.path.getsize(log)`
   是**字节数**，却用 `txt = f.read()`（按**字符**）后 `txt[before:]` 切片。中文 3 字节/字符
   → 切片恒为空 → "BOOT ok" 永远找不到 → `baseline_start` 报 `cold_start=None` 假 FAIL。
   触发条件是"**同一 HOME 第二次**跑验收"，全新 HOME 首跑看不出来，故此前一直潜伏。
   已抽出 `read_log_delta()`（按字节切再解码）并修掉三处调用。
2. **`--selftest-import` 新增**：L1–L14 全绿也漏掉了本轮这个 bug（都围绕 seed 出来的老关卡，
   从不触发原子写路径）。新自检是纯数据路径、不起 Qt、无模拟器，几秒完成，并明确断言
   **段库必须落在 HOME、且 BUNDLE 侧不得出现同名文件**；用完自动删临时关卡。

---

## 五、状态与待办

- [x] 两个 bug 定位 + 复现（含本机逐字节复现 + 现场帧固化 + 反向对照证明回归测试有效）
- [x] 修复 + 回归测试（全量 260 通过 / skip=1）
- [x] 重建 exe `Emu-Script-v1.27.2-portable.exe`（118.3MB，SHA256 `91a51b5a…48c64`）
      + 离线验收 L10–L14 全 PASS（全新 HOME 与同 HOME 复跑各一次）+ 冒烟 PASS
- [x] exe 级 `--selftest-import` PASS
- [x] **真机 live 验收（用户 2026-09-21 20:47–21:05 实跑，全部通过）**：
      逐条现场证据（均在 `package/dist/`，即 exe 同目录）= HOME 侧真实落盘：
      ① **新建关卡**：`quests/剑冠武藏/quest.json` 20:47:44 写入成功（修复前此步直接抛
         `WinError 3`，见 `_crash_main_20260921_133947.log`）；
      ② **导入 record**：`record_store/剑冠剑r五宝.json` + `_preview.txt` 20:48:33 写入成功
         —— 其 2792 字节内容正是修复前那份卡住的 `.tmp`，被 `os.replace` 正常 promote，
         **旧残留因此自然消失**；
      ③ **重启后数据仍在**：20:47 建的关卡/段库，在 21:02:33、21:03:14 两次重启后的会话里
         被正常读取并使用（21:03:47 改出卡行、21:03:49/21:04:07/21:04:38 保存计划）；
      ④ **删除关卡归档**：`archive/quest-deleted/test-20260921_210326/` 落在 HOME（含
         quest.json/plan.json/段库+预览），证明 `shutil.move` 的双参数映射同样生效；
      ⑤ **参照落盘**：21:04:32 `已保存助战参照[第1行]；已写入 …support_ref.json`；
      ⑥ **助战匹配（bug 2 判据）**：21:04:40 `助战匹配：行1(y=240) 名字IoU=1.000
         名字CC=1.000 头像=1.000 → 点击(700,320)` —— 新日志格式生效、点的是同一个人，
         随后 21:04:38 起的 LIVE 3 轮正常进入战斗/执行段 S1
         （日志 `package/dist/runner/out/gui_log_20260921_210315.txt`）。
- [x] **失败残留清理**：`package/dist` 侧真正残留只有 `quests/剑冠武藏/quest.json.tmp`
      （899B，13:39，内容与当前 `quest.json` 逐字节相同）→ 已移出 exe 数据根到
      `temp/_cleanup_20260921/emu-dist-leftover/`（按本机铁律先暂存观察，可随时真删）。
      `record_store` 那处 `.tmp` 已被②的重新导入自然消费，无需人工处理。
- [ ] 若后续出现"目标在列表里却整页未匹配"：把该轮 `runner/out/loop_*/_support_check.png`
      与 `_support_match_row*.png` 留档，作为新正样本加入标定集（阈值只按证据调，不按手感调）

### 未处理 / 已知边界

- ~~**GUI 日志打印的是"映射前"路径（可诊断性问题，未修）**~~ → **已在 v1.27.3 修复**，见 §六。
- 名字列 x 位置在不同 UI 实例间会漂移（实测 ≥100px），故名字窗保持较宽；若将来出现
  "名字被左侧共享 UI 干扰"的新样式，应按"抓帧→量测墨迹列→加标注对→重标定阈值"补。
- `package/dist` 目录下的失败残留在用户实跑验证后已按上节处理；开发树
  `quests/剑冠武藏/`（完整关卡）**未动**。

---

## 六、v1.27.3（同日追加）：日志显示口径 = 落盘口径

**触发**：用户跑完 v1.27.2 真机验收后反馈，日志里有
`已删除关卡 test → %USERPROFILE%\AppData\Local\Temp\_MEI0000523c2\archive\quest-deleted\test-20260921_210326`
这类行 —— **看着像数据被丢进临时目录**。

**核实**：文件其实**完整落在 exe 同目录**（`package/dist/archive/quest-deleted/test-20260921_210326/`
含 quest.json / plan.json / 段库+预览）。所以这不是数据丢失，而是**显示口径**问题：
exe 版工程常量按 `<_MEIPASS>` 算出，落盘时由 `entry.patch_paths()` 映射到 HOME，而日志直接打了原串。
**v1.27.2 那个真实 bug 之所以极难被肉眼发现，正是因为这种"日志说存到临时目录"的假象** —— 所以必须修。

**修法**（纯显示层，不碰任何落盘/点击行为）：

| 项 | 内容 |
|---|---|
| 解析器 | 新增 `gui/quest_config.display_path()`，**镜像** `entry._map_path()`（含白名单前缀与"runner 下只有 `out/` 是数据"的例外），返回串与 entry 实际使用的路径逐字节相同 |
| 数据根来源 | `entry.resolve_home()` 发布 `EMU_HOME_DIR` 环境变量 —— HOME 可能降级到 `%LOCALAPPDATA%\Emu-Script`，不能靠 `dirname(sys.executable)` 猜；且 exe 里 entry.py 是 `__main__`，GUI 侧 `import entry` 会 ModuleNotFoundError，故走环境变量（与既有 `LDPLAYER_ADB` 传递方式同源） |
| 6 处日志点 | `已保存: plan.json` / `已删除关卡 → dst` / `已抓取当前画面` / `启动LIVE…→ outdir`（app2）＋ `已写入 support_ref.json` / `已从关卡目录载入助战参照（路径）`（battle_loop）。复制/重命名只打关卡名，无需改 |
| 防分叉 | 新增 `tests/test_path_display.py`：把 `display_path()` 与 `entry._map_path()` 在 14 组路径上**逐字节**钉在一起（白名单/runner 源码/非白名单/非 BUNDLE/相对路径/空值），任一侧改规则另一侧没跟就红 |

**验证**：全量离线 **264 通过 / skip=1**；重建 `Emu-Script-v1.27.3-portable.exe`
（SHA256 `7b4f6cc5…c53e37`）；L10–L14 全 PASS ×2、冒烟 PASS、`--selftest-import` PASS；
并加一条**冻结态日志口径验证**：跑 `<exe> --selftest-dry` 后 `gui_log_*.txt` 里
`启动dry … → <HOME>\runner\out\loop_*` 已是真实路径、**全文不再出现 `_MEI`**。
