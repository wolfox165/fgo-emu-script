# 绿色免安装单 exe 发行版 · 打包方案 **v2（多角度改进版）**

> **状态：方案（未执行）**。2026-09-18 修订，取代 `RELEASE_PORTABLE_EXE_PLAN.md`（v1，2026-09-17）。
> 关系：**v1 仍然有效**，v2 = v1 的增量改进清单（§1 给出"改在哪、为什么"），
> 施工时以 v2 为准、v1 作基线参照。
> 触发需求（用户，未变）：项目本体零改动；只发行**单 exe + 无控制台**；版本冻结（无测试/改版本能力）；
> 日志快照放 exe 同目录。
> 本次修订的输入：① 第 27 轮（2026-09-18）v1.27.0 落地，冻结基线随之变化；
> ② 第 27 轮**真实事故**暴露了一类 v1 未覆盖的风险（"通用兜底会主动做错事"），
> 打包版必须把这类"专用处理通道"一并保护；③ 对 v1 的架构取舍做二次审视。

## 0-A. 用户已拍板的决策（2026-09-18，覆盖本方案中一切冲突表述）

| # | 决策 | 影响 |
|---|---|---|
| **D1** | **发行形态＝`--onefile`（单文件）**；启动时间 2–4s 可接受；**不使用 `--onedir`，不使用 7z SFX** | 覆盖 §3 的 **P1（双档发行）**：只做 onefile 一档；**不做 splash**（§3 P2 取消；改用 `bootstrap.log` 记录冷启耗时，见 §6 E2） |
| **D2** | **本方案文档暂不提交 git**（仅落盘存档） | §6 E7 的"零改动证明"仍按 `git status` 只显示 `package/` 与 `docs/` 两处未跟踪项 |
| D3 | 其余约束（项目本体零改动 / 版本冻结 / 数据落 exe 同目录 / 无测试与改版本能力）维持 v1 | 不变 |

> 因此施工面收敛为：**一个入口文件 + 一个 spec + 一个构建脚本 + 一个冒烟脚本 + 发行说明**，
> 产物 = **单个 exe**。

## 0. 本次修订的冻结基线（施工须用，勿沿用 v1 的旧值）

| 项 | v1 记录（2026-09-17） | **v2 现值（2026-09-18）** |
|---|---|---|
| 版本 | v1.26.0 | **v1.27.0** |
| git HEAD | `2659235` | **`c610a6f`**（已推送 NAS `backup/main`） |
| 离线测试 | 232 全绿 / skip=1 | **239 全绿 / skip=1**（实测 91–93s） |
| 新增模板资产 | — | `anchors/friend_request_title.png`（101KB，判据必需，**打包清单必须含**） |
| keymap | — | 新增 `friend_request_end_tap` / `friend_request_settle_s`（打包数据须含） |
| 模拟器 | 在线 | 在线（`emulator-5554 device`），可做 live 验收 |
| Python 环境 | 3.10.6 / cv2 4.7.0 / numpy 1.24.4 / PySide6 6.11.2 | 同（未变） |

---

## 1. v1 → v2 改了什么（先看这张表）

| # | v1 的做法 | v2 的改法 | 为什么（依据） |
|---|---|---|---|
| A1 | 数据路径用 runtime hook **前缀重写**（`os.path.join` 白名单改写） | **改为"引导式 entry + 显式环境根"**：新增 `package/entry.py` 作为打包入口，**先把 `_MEIPASS` 与 `<exe目录>` 的关系建立好**（把 bundle 数据当作 fallback 层），再导入 `gui/app2.py` 调 `main()`；hook 只保留最小兜底 | 字符串改写 `os.path.join` 属"拦截解释器内部语义"，风险高、难调试；而本项目**所有**资源路径都汇聚到 48 处 `__file__` 推导，从**入口**控制远比拦截调用可靠 |
| A2 | 只保护"写路径"重定向 | **同时保护"专用处理通道"**：把 `_settlement_state` 的 **禁止区**（AP 弹窗、`friend_request`）在打包版里做**启动自检断言** | 第 27 轮真实事故：通用兜底 (1389,798) 压在『申请好友』上会**主动误发好友申请**。打包版若因路径/模板缺失导致 `friend_request` 类失效，就会**静默退化成"做错事"**——必须启动期拦下，而不是等跑局时 |
| A3 | 首启解包判据 = "目录是否存在" | 改为**带指纹的版本化 seed**（`data/.seed.json`：版本 + 逐文件 SHA256 + 大小）→ 缺失/缺项/版本变化才补齐，**永不覆盖用户改过的文件** | "存在即跳过"会让新版模板/新 keymap 永远进不去；"无条件覆盖"会毁掉用户的关卡与标定 |
| P1 | 单文件每次解包 2–4s | 提供**两档发行**（`--onefile` 快启版 / `--onedir`+SFX 秒启版），并给**启动 splash** | 每次冷启解包 150–220MB 是真实体感成本；splash 让 2–4s 不"像死了" |
| R1 | 崩溃只落 traceback 文件 | 增加**启动期自检报告**（缺哪个模板/文件、实际数据根、环境变量、adb 是否存在）+ 缺失即弹窗给可操作指引 | 无控制台的发行版最怕"点了没反应"；自检报告是唯一现场证据 |
| R2 | `--noconsole` 下 `print()` 兜底 | 同一 hook 内**统一接管 stdout/stderr 到 `runner/out/bootstrap.log`**，并保留 `-X utf8` 语义（**实测工程所有 `open()` 均显式带 encoding，含中文无风险**） | 打包版没有任何控制台，启动期信息必须有落点 |
| S1 | 未提 | **PE 版本资源 + 图标 + 不用 UPX**，并明确"SmartScreen/EV 签名"的现实预期与用户侧操作 | 单文件 exe 被拦是最高频的"发不出去"原因 |
| S2 | adb 路径靠环境变量 | 增加 **`<exe目录>\adb_path.txt` / `config.ini`**（hook 读取后注入 `LDPLAYER_ADB`/`LDPLAYER_SERIAL`，仍**不改任何源码**） | 换机器不用懂环境变量；GUI 进程在 Windows 下未必继承用户新设的环境变量 |
| E1 | "构建时读 version.py" | **依赖锁定清单 + 一条命令出包 + SHA256 + 构建溯源**（含 requirements-lock、PyInstaller 版本、HEAD） | 发行版要能"原地复现"，否则下次改 FGO UI 后无法证明打的是哪一版 |
| E2 | 人工验收清单 | 增加**自动化冒烟**（拉起 exe → 断言进程存活/日志生成/无控制台 → 自动退出） | "打出来的 exe 根本起不来"是打包最常见的翻车点，必须机器判定 |
| E3 | 未提 | **回滚预案 + 数据兼容**（上一版 exe 与数据目录并存说明） | 固定版本脚本一旦实跑出问题，用户需要一条明确的退路 |

---

## 2. 架构角度的改进

### 2.1 引导式入口（替代 `os.path.join` 改写）

```
package/entry.py（新增，打包入口；仍不改工程任何文件）
  1) 解析两个根：
       BUNDLE = sys._MEIPASS（只读快照：anchors/gui/card_refs/keymap/quests 种子/源码）
       HOME   = exe 所在目录（可写；不可写→%LOCALAPPDATA%\Emu-Script，并记日志）
  2) 首启 seed（指纹式，见 2.3）
  3) 让工程"看到"的根 = HOME：
       · sys.path 仍然指向 BUNDLE（源码从包内导入，绝不从 HOME 导入用户可改的 .py）
       · 把 gui/app2.py、gui/battle_loop.py 等模块级常量所依赖的
         "数据根"通过环境变量 + hook 暴露为 HOME（hook 只做**一次**前缀映射，
         不做逐调用改写；映射表只有 6 条：quests/runner-out/work/archive/anchors/gui）
  4) 记录 bootstrap 报告（stdout/stderr → HOME/runner/out/bootstrap.log）
  5) from app2 import main; main()
```

**要点**：源码目录（`sys.path`）与数据目录（`HOME`）**分离**——
- 源码只从包内来（用户改不了 = 版本冻结的语义保证）；
- 数据只从 HOME 读写（用户改得了 = 关卡/标定/keymap 可维护）。
> v1 没写清这条边界，容易出现"用户在 exe 旁放个 `gui/battle_loop.py` 就能改脚本"的漏洞
> （与用户"固定版本、无改版本能力"的要求冲突）。

### 2.2 专用处理通道的保护（A2，本次最重要的一条）

第 27 轮教训：**"通用兜底序列"最坏情况可能不是"没反应"，而是"主动做错事"**
（(1389,798) 压在『申请好友』= 误发好友申请）。

打包版新增**启动自检断言**（在任何 live 运行前执行，失败即拒绝启动并弹窗）：

| 断言 | 失败后果 | 检查方式 |
|---|---|---|
| `anchors/ap_recover.png` + `ap_name_gold|silver|copper|bronze.png` 存在 | AP 弹窗无法安全处理 → 可能误点（含圣晶石行风险） | 文件存在 + 可解码 |
| `anchors/friend_request_title.png` 存在 | 该界面退化为通用兜底 → **误发好友申请** | 同上 |
| `anchors/loot_page_title.png` / `formation_restrict_title.png` / `attack_disc.png` 存在 | 结算/编队/入场误判 | 同上 |
| `gui/keymap.json` 中 `settlement_generic_taps` 非空、`friend_request_end_tap` 存在 | 通用序列空 → 旧实现曾 ZeroDivisionError | JSON 解析 + 键存在 |
| `LDPLAYER_ADB` 指向的 adb 可执行 | 全程失败在第一步 | 文件存在（不必联通） |
| 数据根可写 | 日志/关卡无法落盘 | 临时文件写删测试 |

**同时把这些"禁止区"写进打包版 README-发行版.md 的显著位置**：
"本 exe 固定版本；若某界面出现异常，请把 `<exe目录>\runner\out\` 最新日志与
`_panel_unknown_*.png` 一并反馈"。

### 2.3 首启 seed 的指纹化（A3）

```
<HOME>/data/.seed.json
{
  "seed_version": "1.27.0",
  "bundle_sha256_16": "<由构建期写入的清单文件>",
  "files": { "quests/骑冠诺亚/plan.json": {"size":…, "sha256_16":"…"}, … }
}
```
补齐规则（**逐文件**）：
- 目标不存在 → 复制；
- 目标存在、且 SHA256 等于"上次 seed 写入的值"（即用户没改过）→ 允许被新版覆盖；
- 目标存在、但 SHA256 已被用户改动 → **保留用户版本**，把新版落到 `.new` 并记日志（绝不静默覆盖）。
- 只在 `seed_version` 或 `bundle_sha256_16` 变化时才做增量比对，避免每次启动扫全树。

### 2.4 明确"什么不可写、什么可写"（面向用户）

| 位置 | 可写 | 说明 |
|---|---|---|
| exe 内（`_MEIPASS`） | ✗ | 源码/默认模板/默认关卡：**只读快照** |
| `<exe目录>\quests\` | ✓ | 关卡计划、段库、纹章标定、新建关卡（**运行与标定真正读这里**） |
| `<exe目录>\gui\keymap.json` | ✓ | 坐标/阈值调参（首启 seed 一份，程序优先读它） |
| `<exe目录>\anchors\` | ✓ | 标定工具重裁模板落这里 |
| `<exe目录>\runner\out\` `work\` `archive\` | ✓ | 日志/快照/手牌截图/删除关卡归档 |

---

## 3. 性能与发行体验角度的改进

| # | 改进 | 说明 |
|---|---|---|
| P1 | **发行形态：单档 `--onefile`**（~~双档~~，见 §0-A D1 用户裁定） | 冷启 2–4s 已接受；产物=单个 exe。**不做** onedir / SFX 自解压 |
| ~~P2~~ | ~~启动 splash~~ **取消**（D1） | 改用 `bootstrap.log` + 自检报告记录冷启耗时（可测量即可，不加 UI 复杂度） |
| P3 | **不压缩数据段** | 图像已压缩，再套一层压缩收益低却增加冷启时间；`--noupx` 同时降低误报 |
| P4 | **排除清单**（沿用 v1 并补实测） | `QtWebEngine*/QtQuick*/Qt3D*/QtMultimedia*/translations/doc/Designer`；评估去掉 `opencv_videoio_ffmpeg470_64.dll`（26MB，仅视频 IO 用，本项目只用 imdecode/matchTemplate）**须实测** |
| P5 | **体积/启动双记录** | 出包时记录"exe 体积 + 三次冷启耗时中位数"到 `package/build_reports/`，未来版本可比 |

---

## 4. 健壮性与自诊断角度的改进

| # | 改进 | 说明 |
|---|---|---|
| R1 | **启动自检报告** | `<HOME>\runner\out\selfcheck_<ts>.json`：exe 路径/版本/数据根/可写性/关键模板与 keymap 键/adb 路径存在性/依赖版本（PySide6、cv2）。GUI 也应有入口一键导出（打包版才需要） |
| R2 | **stdout/stderr 接管** | hook 内把两者接到 `bootstrap.log`；`--noconsole` 下永不出现 `AttributeError: 'NoneType'` |
| R3 | **异常可视化** | 顶层 try/except：写 traceback + 弹 `QMessageBox` 显示"日志已存到 X，请把该文件反馈"，而不是静默退出 |
| R4 | **中文与长路径** | 实测工程全部 `open()` 显式带 encoding（含中文安全）；仍建议：hook 记录 `sys.getfilesystemencoding()`/`sys.flags.utf8_mode` 到自检报告；打包 manifest 开 `longPathAware`（`quests\` 文件名含中文且层级深） |
| R5 | **adb 未连接的可操作提示** | 启动自检不阻断（模拟器可后开），但 GUI 首行日志给出"未检测到设备：请启动雷电并确认 `adb_path.txt`" |
| R6 | **单实例** | 已有 GUI 在运行时再次双击 → 提示"已在运行"（防两个进程同时注入点击）——**这条是安全相关**，不止体验 |
| R7 | **DPI / 缩放** | manifest 声明 per-monitor DPI aware（GUI 用 Qt 自绘，避免系统缩放导致点击坐标与截图几何不一致的错觉） |

---

## 5. 安全与风险控制角度的改进（本项目特有）

| # | 风险/改进 | 说明 |
|---|---|---|
| S1 | **"误发好友申请"这类副作用必须列入发行版红线** | 打包版的启动自检（§2.2）与 README 都要写明：任何"通用兜底"界面若模板缺失 → **拒绝启动**而不是降级 |
| S2 | **绝不因路径问题导致"点了不该点的"** | 若 `keymap.json` 解析失败/键缺失 → 自检失败拒绝启动（旧行为是回退默认值，可能回退到与当前 UI 不符的坐标） |
| S3 | **SmartScreen / 杀软** | 交付物附 SHA256；优先做**自签名**（内网可用）并在 Readme 写明"更多信息→仍要运行"的路径；**不做**任何混淆/加壳 |
| S4 | **数据目录可写性降级** | 只读位置（Program Files）→ 回退 `%LOCALAPPDATA%\Emu-Script`，并在 GUI 日志首行显示实际数据根（避免用户找不到日志） |
| S5 | **不改安全铁律的证明** | 打包前后对 `strategy.py`/`plan_runner.py`/`battle_loop.py` 的安全相关常量做**哈希对照**（退款铁律、AP 禁点、BACK 预算），证明"零源码改动"逐字节成立 |

---

## 6. 工程化与交付角度的改进

| # | 改进 | 说明 |
|---|---|---|
| E1 | **依赖锁定** | `package/requirements-lock.txt`（Python 3.10.6 / PyInstaller 6.22.3 / PySide6 6.11.2 / opencv-python 4.7.0.72 / numpy 1.24.4）+ `pip freeze` 快照；构建脚本先校验再打包 |
| E2 | **一条命令出包** | `package\build_exe.bat`：清理 → ASCII 中转目录构建（规避中文 `--distpath`，v1 的 R2）→ 拷回 → 写 `SHA256.txt` → 写 `build_reports\build_<ts>.json`（含 HEAD、版本、依赖、体积、冷启耗时） |
| E3 | **自动化冒烟** | `package\smoke_exe.py`：以子进程拉起 exe（限定 `--selfcheck` 参数或超时后 kill）→ 断言 ①进程存活 ≥N 秒 ②`runner\out\` 出现日志 ③无控制台窗口（`GetConsoleWindow`/父子进程检查）→ 输出 PASS/FAIL；作为"能否交付"的机器判据 |
| E4 | **发布前固定回归** | 离线 239 测试（源树）+ 冒烟 + 真机 live 一轮（L5/L8/L9）——写入 `docs/dev/RELEASE_CHECKLIST.md`，每次出包勾选 |
| E5 | **版本冻结纪律** | 版本号只由 `runner/version.py` 决定（现有单一来源）；出包脚本把 `VERSION/VERSION_NAME/VERSION_DATE` 写进 PE 版本资源 + 文件名 + 自检报告；**禁止**在发行包里放 `.py` 让用户改版本 |
| E6 | **回滚预案** | 保留上一版 exe（`Emu-Script-v1.26.0-portable.exe`）与"数据目录向后兼容"说明：新版首启只**增补**、不删用户数据（§2.3 规则保证） |
| E7 | **工程隔离** | 所有新增物只在 `Emu\package\`；`git status` 在出包前后应仅显示该目录（可写进 checklist 作为"零改动"证明） |

---

## 7. 运维与用户角度的改进

| # | 改进 | 说明 |
|---|---|---|
| O1 | **数据根可迁移** | 整个文件夹（exe + `quests/ runner/out/ work/ anchors/ gui/`）拷到 U 盘/另一台机器即可继续用；文档写明"迁机只改 `adb_path.txt`" |
| O2 | **日志可自助** | `README-发行版.md` 给"出问题怎么办"三步：找 `<exe目录>\runner\out\gui_log_*.txt` → 找 `_panel_unknown_*.png` → 一起反馈 |
| O3 | **不污染系统** | 不写注册表、不装服务、不开机自启；卸载 = 删文件夹（写明） |
| O4 | **明确不包含什么** | 不含测试/标定脚本的命令行入口（GUI 内已有）；提示"本 exe 为固定版本，FGO UI 更新后需重出包" |

---

## 8. 实施时序清单（**可直接执行版**；D1/D2 已生效）

> 口径：六阶段、20 步。每步给出「动作 / 产出 / 通过判据」。
> **等待用户下达"开始"指令后才执行**；执行中每步失败即停下报告，不跳步。
> 全局约定：所有新增物只落 `Emu\package\`；工程既有文件**一行都不改**；
> 每阶段结束跑一次 `git status --short`，预期只出现 `package/` 与 `docs/dev/RELEASE_PORTABLE_EXE_PLAN*.md`。

### 阶段一：构建环境与冻结基线（约 25min）

| 步 | 动作 | 产出 | 通过判据 |
|---|---|---|---|
| 1.1 | 记录冻结基线：`git rev-parse HEAD`、`runner/version.py` 三个值、`py -3.10` 依赖版本 | 写入 `package/build_reports/baseline_<ts>.json` | HEAD=`c610a6f`、VERSION=`1.27.0` |
| 1.2 | 计算"零改动对照哈希"：`strategy.py`、`plan_runner.py`、`battle_loop.py`、`quest_config.py` 的 SHA256 | 写入同文件 `safety_hashes` | 供 L14 比对 |
| 1.3 | 安装 PyInstaller（6.22.3，实测可下载）到 `py -3.10` 环境 | `pip show pyinstaller` | 版本打印成功 |
| 1.4 | 写依赖锁 `package/requirements-lock.txt`（Python/PySide6/cv2/numpy/PyInstaller/Pillow） | 文件 | `pip freeze` 覆盖到全部实际依赖 |
| 1.5 | 跑一次源树离线测试（打包前的黄金基线） | 输出存档 | **239 通过 / skip=1** |

### 阶段二：引导入口（约 60min）—— 本方案技术核心

| 步 | 动作 | 产出 | 通过判据 |
|---|---|---|---|
| 2.1 | 写 `package/entry.py`：解析 `BUNDLE=sys._MEIPASS` 与 `HOME=exe目录`（不可写→`%LOCALAPPDATA%\Emu-Script`） | 文件 | 不 import 工程模块，纯标准库 |
| 2.2 | `sys.path` 只放 BUNDLE 三条（根/runner/gui）；**删掉 sys.path[0] 若等于 exe 目录**（版本冻结语义：源码只从包内来） | 同上 | 打印 sys.path 前 5 项 |
| 2.3 | 指纹式 seed：`<HOME>/data/.seed.json`（seed_version + bundle 指纹 + 逐文件 SHA256/大小）→ 缺失补齐、用户改过则保留并落 `.new` | `<HOME>` 首启目录树 | L11/L12 判据 |
| 2.4 | 路径映射（**只需重启进程即可回滚**）：`os.path.abspath` 前缀映射 + `open/mkdir/makedirs/stat/listdir/rename/replace` 兜底；白名单 6 条：`quests/ runner/out/ work/ archive/ anchors/ gui/`；**`sys.path` 用到的源码目录不映射** | 同上 | 映射表只在文件头一处定义 |
| 2.5 | 预建可写目录：`HOME/runner/out/_adb`、`HOME/runner/out/_gui_poll`、`HOME/{quests,work,archive}`（**导入期零写盘已实测**，此处只是确保首次运行即存在） | 目录 | `os.access(w)` 为真 |
| 2.6 | `stdout/stderr` 接管到 `HOME/runner/out/bootstrap.log`（`--noconsole` 下为 `None`）+ 记录 `sys.flags.utf8_mode`/`filesystemencoding` | 日志 | 无 `AttributeError` |
| 2.7 | 启动自检断言（§2.2 表）：关键模板 + keymap 关键键 + adb 存在 + 数据根可写 → 失败**弹窗拒绝启动** | `runner/out/selfcheck_<ts>.json` | L10 判据 |
| 2.8 | 单实例：绑定 `127.0.0.1:<固定端口>`；已占用→弹窗"已在运行"退出 | 同上 | 双击两次只有一个进程 |
| 2.9 | 顶层 try/except：traceback 落 `bootstrap_error.log` + `QMessageBox` 指路 | 同上 | 人为抛错可见弹窗 |
| 2.10 | `from app2 import main; main()` | — | 本地（非冻结）也能跑通：`py -3.10 package\entry.py` |

### 阶段三：spec 与构建脚本（约 40min）

| 步 | 动作 | 产出 | 通过判据 |
|---|---|---|---|
| 3.1 | 写 `package/emu_portable.spec`：入口 `entry.py`、`console=False`、`onefile`、`noupx`、`--clean` 语义；PE 版本资源（VERSION/NAME/DATE 从 `runner/version.py` 读）；图标由 `gui/icons.py` 自绘导出（不引入外部资产） | 文件 | `pyi-makespec` 校验无报错 |
| 3.2 | 数据白名单（进包）：`gui/*.py`、`runner/*.py`（除 `float_probe.py`）、`anchors/*.png`、`gui/card_refs/**`、`gui/keymap.json`、`gui/loop_support.json`、`gui/support_templates/**`、`gui/enemy_refs/**`、`quests/**`；**不打包** `tests/ docs/ work/ temp/ archive/ *.zip runner/out/` 与 `__pycache__` | 同上 | 逐项对照文件清单 |
| 3.3 | 模块排除：`PySide6.QtWebEngine*`、`QtQml`、`QtQuick*`、`Qt3D*`、`QtMultimedia*`、`QtNetwork*`（若未用）、`QtDesigner`、`QtSql/QtTest`、`tkinter`、`matplotlib`、`scipy`、`PIL`（活跃代码零引用） | 同上 | 构建日志无 `import` 警告致错 |
| 3.4 | 写 `package/build_exe.bat`：**ASCII 中转目录构建**（规避中文 `--distpath`）→ 拷回 `package/dist/` → 写 `SHA256.txt` → 写 `build_reports/build_<ts>.json`（HEAD/版本/依赖/体积/冷启耗时） | 脚本 | 一条命令可重复出包 |
| 3.5 | 出**最小冒烟 exe**：暂时用 `package/smoke_entry.py`（只打印 BUNDLE/HOME/映射结果后退出）替代正式入口 | `package/dist/_smoke.exe` | 见阶段四 |

### 阶段四：冒烟验证（约 50min）—— 风险结清点

| 步 | 动作 | 通过判据 |
|---|---|---|
| 4.1 | 跑 `_smoke.exe`：检查无控制台、BUNDLE/HOME 正确、6 条映射生效、seed 已解包 | 目视 + 输出文件 |
| 4.2 | 写 `package/smoke_exe.py`：拉起 exe → 断言 ①进程存活 ≥8s ②`runner/out/` 出现日志 ③**无控制台**（窗口枚举）④进程退出码 | 机器判定 PASS |
| 4.3 | 用正式 exe 重跑 4.2 | PASS |
| 4.4 | **R1/A1/A2 结清**：确认导入期无写 `_MEIPASS`、`Adb` 实例化落 HOME（已实测：仅调用期建目录） | 记录到冒烟报告 |
| 4.5 | 冷启耗时测量：进程启动 → bootstrap.log 首行 "BOOT ok"，取三次中位数 | 记录（预期 2–4s） |

### 阶段五：正式出包与离线验收（约 70min）

| 步 | 动作 | 通过判据 |
|---|---|---|
| 5.1 | 正式出包（onefile + PE 版本资源 + 图标 + 排除清单） | `package/dist/Emu-Script-v1.27.0-portable.exe` |
| 5.2 | 体积记录 + SHA256 | 写入 `build_reports/` |
| 5.3 | L1 启动：双击，无控制台，GUI 出现，标题含 `v1.27.0` | 目视 + 截图 |
| 5.4 | L2 资源：4 个关卡（含**狂冠海叔**）在列表、模板/纹章库/助战参照加载无异常 | GUI 无错误日志 |
| 5.5 | L3 写盘：`<exe目录>\runner\out\gui_log_*.txt` 生成；`quests/` 已解包 | 文件存在 |
| 5.6 | L4 dry 演练：选关 → 计划校验 → dry 跑通（零注入） | 日志含 `[DRY]`，rc=0 |
| 5.7 | L6 工具：导入 1 份 `.record` + 保存助战参照 + 计划保存 | 产物落 exe 目录 |
| 5.8 | L10/L11/L12/L13/L14 全部跑一遍（禁止区拦截/seed 不覆盖/指纹补种/无控制台/哈希对照） | 逐项记录 |

### 阶段六：真机验收与交付（约 80min；模拟器已在线）

| 步 | 动作 | 通过判据 |
|---|---|---|
| 6.1 | L5 真机 live：骑冠诺亚或月光关跑 **≥1 轮** | 日志 rc=0 |
| 6.2 | L8 关卡管理闭环：新建 `_测试关` → 存计划 → **重启 exe** → 复制 → 删除 | `quests/_测试关` 与 `archive/quest-deleted/_测试关2-*` 存在 |
| 6.3 | L9 纹章标定闭环：抓帧 → 填 5 槽 → 应用 → 出卡行选新 token → dry | `samples/emblems/noem/emblems.json` 全生成且演练解析正确 |
| 6.4 | L15（新增）：**好友申请界面闭环**——若实跑中触发该界面，确认**只点『结束』**、绝不点『申请好友』 | 日志 `好友申请-结束` + 后续正常推进 |
| 6.5 | 写 `docs/dev/README-发行版.md`（双击即用 / 数据目录 / 日志位置 / adb_path.txt / 卸载=删文件夹 / 已知限制 / 反馈三步法） | 文件 |
| 6.6 | 写 `docs/dev/RELEASE_CHECKLIST.md`（本次勾选记录 + 回滚说明：保留上一版 exe） | 文件 |
| 6.7 | 交付物整理：exe + SHA256.txt + 两份 md + build_reports | 目录清单核对 |
| 6.8 | `git status --short` 零改动证明（预期仅 `package/`、`docs/dev/RELEASE_PORTABLE_EXE_PLAN*.md` 未跟踪） | 输出记录 |

> 合计 ≈ **5.5h**（D1 砍掉双档发行与 splash 后，比 §8 初版 7–8h 减少）。
> **不提交 git**（D2）：交付物留在 `package/`，需要提交时另行下令。

## 9. 验收标准（在 v1 的 L1–L9 上追加）

| 编号 | 项 | 判据 |
|---|---|---|
| L10 | **启动自检** | 故意改名 `anchors/friend_request_title.png` → exe **拒绝启动**并弹窗指明缺失项（证明"禁止区"退化被拦下，而非静默误发申请） |
| L11 | **seed 不覆盖用户数据** | 改 `<exe目录>\quests\骑冠诺亚\plan.json` → 重启 exe → 用户改动**仍在**（不被 seed 覆盖） |
| L12 | **指纹补种** | 删除 `<exe目录>\anchors\attack_disc.png` → 重启 → 自动补齐且日志记录 |
| L13 | **无控制台** | 自动化断言（窗口枚举/父进程检查）而非仅目视 |
| L14 | **零源码改动** | 打包前后安全相关文件哈希一致（§5 S5） |
| **L15** | **好友申请界面闭环**（2026-09-18 新增） | 实跑触发该界面时日志出现 `好友申请-结束 tap(412,767)`、**绝不出现 (1389,798)/(1192,768)**，且随后正常回到结算推进/连续出击 |

## 10. 仍然不做（维持 v1 口径）

- 不改工程源码、不做项目瘦身（`archive/`、`work/`、快照 zip 一律不迁）；
- 不删改 `tests/`（测试只在源树跑，不进发行包）；
- 不放任何可被用户修改的 `.py` 进发行包（版本冻结语义）；
- 不动安全铁律相关逻辑（源码零改动 = 逐字节继承，并用 L14 证明）。

## 11. 溯源

- v1：2026-09-17（`docs\RELEASE_PORTABLE_EXE_PLAN.md`），含两次修订（重定向前缀 3→6、读写同映射）。
- v2：2026-09-18，输入=第 27 轮 v1.27.0 落地（HEAD `c610a6f`，239 测试）+ 第 27 轮"通用兜底会
  主动做错事"的真实教训（LESSONS §47）→ 新增"专用处理通道保护/启动自检断言"这条主线，
  并把 v1 的 `os.path.join` 前缀改写改为**引导式入口**。
- v2 定稿（同日追加）：用户拍板 **D1=只做 onefile**（不用 onedir/SFX、不做 splash）、
  **D2=本文档暂不提交 git**；§8 重写为**六阶段 20 步可执行时序清单**（含每步通过判据），
  并新增 L15（好友申请界面闭环）。
- 相关：`docs\LESSONS_20260901.md` §45–§47（判据分层/弱判别/兜底边界）、`README.md`（铁律与目录结构）。
