# Emu 审查修复正式方案（2026-09-07 · 第 20 轮）

> 状态：**已拍板，顺序执行中**（用户决策见 §五）。
> 依据：① 2026-09-06 四角度审查清单（编号沿用：A=逻辑/状态机，B=视觉，C=IO/ADB/GUI，D=仓库/文档/测试）；
> ② 本机验证事实（py_compile 全绿；138 项测试 1 error=`test_shell_ok_is_readonly` 需设备在线、1 skip；`.git` 197MB；
> README 12 条路径已归档；`after_cards_probe_times` 键层级错位）；
> ③ 知识库 `KnowledgeBase/projects/emu-script.md`（KB 教训/铁律/维护约定）。

## 一、遵守的既有决策（知识库裁决）

1. **skip 语义即用户裁定**（KB·第九轮）：缺卡=流程偏差=中断留人工，不做 any 兜底 → 不改关卡计划数据，
   只把 `validate_plan` 的 skip 从"错误"降为"警告"层。
2. **通用纹章库保留**（2026-09-07 决策 1）：`gui/card_refs/chaldea/`、`emblem_match.py`、
   `build_chaldea_lib.py`、`benchmark_emblem_lib.py`、`chaldea_emblem_library_plan.md` 全部保留；
   仅做 B3/B6 的"实现合并 + 空 alpha 守卫"。
3. **回归验证链**（KB 教训 #22 + plan-b §7）：每批 `py_compile → 离线特征/解析自检 → dry 演练 → 才可 --live`；
   live 行为改动一律 dry + 用户实跑确认。
4. **铁律**：defeat→只撤退、绝不令咒/圣晶石；BACK 只在 card_select/popup 盲发之外，结算一次 BACK 为用户
   批准方案 → 按推荐方案：**模板确认模态面板后才发 + README 铁律节注记例外**（2026-09-07 决策 3）。
5. **KB 教训 #10**："测试全绿 ≠ 测试没被截断" → 新增 AST 完整性守卫（对应 A1 根因）。
6. **KB 教训 #11/12/23**：阈值改动先在工作区证据帧（`work/*_live.png`）量分；改完必 py_compile + 逐行复查。
7. **环境约定**：Git Bash、`py -3.10 -X utf8`、路径含空格须引号、子进程输出重定向文件（沙箱）、`strftime %f` 不可用。

## 二、批次划分（每批独立提交、独立验证、可单独回退）

### 批次 0 —— 基线固化
- 0.1 提交未提交改动：`quests/月光学姐杀狐2T/{plan.json,emblems.json,candidates.json,emblems/red_A.png,
  emblems/red_B.png,samples/slot1_red.png}` + 新增 `samples/slot{2,3,4,5}*.png`；`work/` 两张 png 不入库。
- 0.2 基线：现有 `Emu-snapshot-20260906.zip`（1.3GB）即变更前基线；本批不改任何代码。
- 0.3 记录测试基线：138 项/1 error（device 未连）/1 skip；批次 1 后离线应零 error。

### 批次 1 —— 测试完整性（最高优先）
- 1.1 A1：`tests/test_plan_runner.py` 恢复 `test_np_optimistic_click_when_detection_miss` 到 TestCase（当前为
  `mk_seg_quest` 内嵌套 def、位于 return 后，从未运行）。
- 1.2 新增 `tests/test_test_integrity.py`：AST 扫描 —— 每个 `def test_*` 必须直接属于 TestCase 类；
  禁止函数内嵌套 test_ def / return 后死代码 def / TestCase 无 test_ 方法。
- 1.3 A3：`test_static_result_confirmed` 改真实帧驱动（`work/result_page_live.png` 真结算 vs
  `work/flash_live.png`、`work/cardsel_noah_whiteflash.png` 白闪/白屏），FakeAdb 支持按 phase 帧序列。
- 1.4 D9：`tests/test_adbwrap.py` 设备可达才跑（`adb devices` 含 emulator-5554，否则 skipTest）。

### 批次 2 —— 运行安全
- 2.1 C1：`app2.py:985-996`/`app.py` closeEvent → `ev.ignore()` + QTimer 复查线程退出后 accept（保留
  done→finished→deleteLater 现有修复）；`bridge.StatePoller` 阻塞 adb 调用可中断（poller 超时降为 ~5s）。
- 2.2 C2：`adbwrap._run` 超时分支 raise 前清理临时 `_out_*.bin`（`_err_*.txt` 按 B12 保留）；测试补断言。
- 2.3 C7：`Adb._n` 递增加 `threading.Lock`。
- 2.4 C8：`gui_log_*`/`rec_*` 同秒冲突加序号（复用 unique_dir 思路）。

### 批次 3 —— 逻辑与配置修正
- 3.1 A9：`plan_runner.py:153-154,805-806` 改读顶层 `km["after_cards_probe_times"]`；新增单测。
- 3.2 A2：`strategy.resolve` 的 `any_<color>` 回退不得跨色；reason 修正；测试断言颜色。
- 3.3 A7：`play_cards` 采用 `step.get("turn", self.turn+1)` 并校验单调（仅日志）。
- 3.4 A8：`battle_loop._run_loop` 把 `interval_s` 移到结算/助战导航之后。
- 3.5 A10：`plan_runner.py:71-74` 陈旧注释更新。

### 批次 4 —— 视觉层（先用证据帧量分）
- 4.1 B1：`classify` 输出不变，features/classify 补充"结构命中"标记（victory/banner 得分）暴露给调用方；
  零行为回归；证据帧 profile 附数据。
- 4.2 B2：`emblem_match` 删除 `_hist/HIST_BINS/_h` 死管线与"两级匹配"错误 docstring。
- 4.3 B3：`_masked_best` 与 `benchmark_emblem_lib.masked_score` 合并共享实现（统一 SCALES + 空 alpha 守卫）。
- 4.4 B4：`quest_emblem.load_frame` 复用 `phase_detect.load_frame`。
- 4.5 B5：`card_find` 删死路径 `_best_color/_match/COLOR_TEXT/COLOR_CREST/SCALES`；docstring 坐标更新。
- 4.6 B6：`benchmark_emblem_lib.load_alpha` 补空 alpha 守卫。

### 批次 5 —— IO / 配置可移植性
- 5.1 C3：`adbwrap` 支持环境变量 `LDPLAYER_ADB`/`LDPLAYER_SERIAL` 覆盖，默认不变。
- 5.2 C4：JSON 写改 `tmp + os.replace` 原子写（records_store > quest_config > clickset > import_record）。
- 5.3 C5：`import_record` 读 `.record`：utf-8-sig 失败回退 gbk；失败给出含文件名与建议的报错。
- 5.4 C10：`gui/loop_support.json` 改存相对路径，`load_support_cfg` 解析绝对路径。

### 批次 6 —— 仓库与文档
- 6a D1/D2/D4/D13：README 重写（目录树/用法=当前管线 plan_runner+quests+app2+battle_loop；旧链标已归档；
  "已验证事实"表更新：攻击圆盘 0.60、NP y270-430/np_slots_at、阶段加 bond_up；铁律节补结算 BACK 例外）。
- 6b D3/D6/D10：`.gitignore` 加 `work/`、`err.txt`；测试硬依赖帧（约 16 张 work/*.png + np3_tpl.png）迁入
  `tests/fixtures/` 并改测试路径，**再** `git rm --cached work/ err.txt`（本地保留）；`docs/dev/STATUS_20260901.md`
  标快照；keymap 死键 `servant_names`、`overlay_probe_taps` 清理（`card_slots` 待 app.py 退役后删）。

### 批次 7 —— 旧链归档（决策 2：不再用则归档）
- 归档到 `archive/retired-20260907/`：`runner/emu_runner.py`、`runner/template_match.py`、
  `gui/app.py`、`gui/clickset.py`、`gui/records_store.py`、`gui/records/`、`gui/test_support_scan.py`、
  `gui/bridge.py` 中 `ReplayThread/BattleExecutor/LogTee`（`StatePoller` 保留供 app2）。
  被归档文件**一并放入归档目录**，工程内先确认无引用后 `git rm`。

### 批次 8 —— 收口
- 8.1 `runner/version.py` → `v1.20.0`（docstring 汇总本批修复与统一后的测试数）。
- 8.2 `docs/dev/LESSONS_20260901.md` 新增 `## 40. 【2026-09-07 第二十轮】…`（背景/根因/修复/验证/方法论）。
- 8.3 `KnowledgeBase/projects/emu-script.md` 收工存档节更新（版本、修复主线、测试数、快照、git 末端）。
- 8.4 README 版本行更新；最终快照 `Emu-snapshot-20260907.zip`（排除 .git 与 Emu*.zip）。
- 8.5 每批一提交（信息含测试数）；最终 `git log` 收口；用户实跑确认（模拟器在线）。

## 三、验证门（每批）

```
py -3.10 -m py_compile <改动文件>
py -3.10 -X utf8 -m unittest discover -s tests -p "test_*.py"   # 离线零 error
（涉及识别阈值） 证据帧 profile / 基准分数对比
（涉及 live 行为） dry 演练 → 用户实跑确认
```

## 四、风险与回退

- 每批独立提交、可 `git revert`；批内改动遵循验证链，live 行为改动 dry + 用户实跑后才算完成。
- 阈值/识别改动必须有证据帧量分数据附注，无数据不动（KB 教训 #11/12）。
- 不改动：`<LDPlayer-root>`、模拟器、quests 用户数据（除批次 0 提交）、不 rewrite Git 历史、不新增第三方依赖。
- fixtures 迁移"先复制再解绑"，任何时刻测试集可运行；`work/` 保留为现场证据库，仅不入 git。

## 五、用户拍板决策（2026-09-07）

| # | 事项 | 决策 |
|---|---|---|
| 1 | 通用纹章库（chaldea 230 图标） | **保留**（含 builder/benchmark/文档；仅做合并与守卫） |
| 2 | 旧链 | **不再使用则归档**（emu_runner/template_match/app.py/clickset/records_store/bridge 多余类等 → archive/retired-20260907/） |
| 3 | 结算 BACK | **推荐方案**：模板确认模态面板后才发 + README 铁律注记例外 |
| 4 | 月光 skip 语义 | **确定用户裁定**：不改计划数据，validate_plan 错误/警告分层 |
| 5 | 版本号 | **v1.20.0** |
| 6 | 测试数口径 | **统一**为"可收集测试方法数"（version/LESSONS/README/KB 一致） |

## 六、执行记录（2026-09-07 全部完成，git 提交见下）

| 批次 | 提交 | 状态 |
|---|---|---|
| 0 基线 | 291beec（方案文档）/ e027ab5（用户现场改动） | ✅ |
| 1 测试完整性 | 7220fe9 | ✅ 141 测试 |
| 2 运行安全 | e9f0cb2 | ✅ 142 测试 |
| 3 逻辑/配置 | 9259f13 | ✅ 144 测试 |
| 4 视觉层 | 4d940ab | ✅ 144 测试 + 基准 PASS |
| 5 IO/配置 | d269712 | ✅ 147 测试 |
| 6 仓库/文档/铁律 | b2526b2 | ✅ 148 测试（含 A4/C16 结算 BACK 模板确认；D3 fixtures 迁移 23 帧） |
| 7 旧链归档 | 2dfe063 | ✅ archive/retired-20260907/ + bridge 精简 |
| 8 收口 | e0149c3 | ✅ v1.20.0 + LESSONS §40 + KB 卡片 + 快照 |

**与方案的三处偏差（已定稿）**：
1. 5.2 C4 原子写：`clickset.py`/`records_store.py` 因批次 7 整体归档未改（只改 quest_config/
   import_record）——旧文件不复用，无需原子写。
2. "结算 BACK 例外"代码落地放在批次 6（A4/C16：模板确认后才发 BACK，新增"未确认不发
   BACK"回归测试），README 铁律节同步注记。
3. fixtures：批次 1 建立（2 帧）→ 批次 6 完整迁移（23 帧），最终 `work/` 已 gitignore，
   测试完全依赖 `tests/fixtures/`。
