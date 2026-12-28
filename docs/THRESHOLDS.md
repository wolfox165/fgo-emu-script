# 阈值台账（自动生成，勿手改）

> 由 `runner/threshold_ledger.py --write` 从 `cv.json` / `device.json` / `keymap.json` 投影生成。
> 改完数据必须重跑；`tests/test_cv.py::test_ledger_is_up_to_date` 会拦住"改了数不更新台账"。
>
> 单位说明：`*_region` / `*_center` 是**归一化**坐标（运行时按分辨率还原成像素）；
> `*_min_px` / `*_max_px` / `*_bucket_min_px` 是**像素计数**（随面积缩放）；
> `*_score` / `*_min` / `*_max`（亮度比、变化比）是**无量纲比例**。


## 1. 感知判据（cv.json）

### command / default / disc_blue

> 圆盘 (1420,770) r60：真 command 5768 / 选卡帧 1255（4.6 倍分离）

| 键 | 类型 | 值 |
|---|---|---|
| `attack_center` | 归一化点 | `[0.8875, 0.855556]` |
| `attack_radius` | 数量/像素 | `60` |
| `attack_min_px` | 像素计数 | `3000` |
| `attack_max_px` | 像素计数 | `30000` |

### command / default / disc_shape（必需）

> 实测分离：真 command 1.000 / 入场水纹 0.195 / 选卡 0.344 / 演出白闪 0.148 / 报酬页 0.165 / 助战 0.228 → 阈值 0.60…

| 键 | 类型 | 值 |
|---|---|---|
| `attack_disc_template` | 模板路径 | `anchors/attack_disc.png` |
| `attack_disc_region` | 归一化区域 | `[0.8125, 0.711111, 0.9875, 1]` |
| `attack_disc_score` | 阈值/数量 | `0.6` |
| `attack_disc_missing_score` | 阈值/数量 | `1` |

### card_select / default / card_band

> 真选卡帧 6 桶均 ≥4300；非选卡帧 ≤1480（阈值 3000）。B2 修复：旧区 (280,560,1480,780) 排除卡1、截断卡5 → 改为覆盖五卡全带

| 键 | 类型 | 值 |
|---|---|---|
| `card_region` | 归一化区域 | `[0.0375, 0.622222, 0.975, 0.866667]` |
| `card_buckets` | 数量/像素 | `6` |
| `card_bucket_min_px` | 像素计数 | `3000` |
| `card_bucket_need` | 阈值/数量 | `4` |
| `vivid_v` | 参数 | `190` |
| `vivid_s` | 参数 | `120` |

### result / default / result_banner（必需）

> 真'战斗结果'页 banner≈0.99 / 演出白闪 ≤0.36

| 键 | 类型 | 值 |
|---|---|---|
| `result_banner_template` | 模板路径 | `anchors/result_banner.png` |
| `result_banner_region` | 归一化区域 | `[0.375, 0.011111, 0.63125, 0.133333]` |
| `result_banner_score` | 阈值/数量 | `0.6` |

### result / default / victory（必需）

| 键 | 类型 | 值 |
|---|---|---|
| `victory_template` | 模板路径 | `anchors/victory_screen.png` |
| `victory_tpl_score` | 阈值/数量 | `0.75` |

### result / default / bright_floor

> 白色'报酬'页 bright=1.0、结构分=0 → 只能靠亮度兜底

| 键 | 类型 | 值 |
|---|---|---|
| `result_bright_min` | 阈值/数量 | `0.45` |

### bond_up / default / banner

> 面板帧 1.000 / 无面板战斗结果页 0.071 / command 0.096 / 选卡 -0.017 / AP 弹窗 0.172

| 键 | 类型 | 值 |
|---|---|---|
| `bond_up_template` | 模板路径 | `anchors/bond_up_banner.png` |
| `bond_up_region` | 归一化区域 | `[0.225, 0.08, 0.8875, 0.333333]` |
| `bond_up_tpl_score` | 阈值/数量 | `0.6` |

### bond_up / default / title

> C15：诺亚/月光两关黑面板 → 金色横幅模板分离度只有 0.292，标题带 0.997~1.000

| 键 | 类型 | 值 |
|---|---|---|
| `bond_up_title_template` | 模板路径 | `anchors/bond_up_title.png` |
| `bond_up_title_region` | 归一化区域 | `[0.0625, 0.216667, 0.96875, 0.288889]` |
| `bond_up_title_score` | 阈值/数量 | `0.6` |

### bond_up / default / banner_big

> C16：弓冠关第三种样式（金色大字横幅压在战斗结果页上，位置/缩放都不同）。201 帧实测：该样式 13 帧全 1.000，其余 188 帧最高 0.166

| 键 | 类型 | 值 |
|---|---|---|
| `bond_up_banner2_template` | 模板路径 | `anchors/bond_up_banner2.png` |
| `bond_up_banner2_region` | 归一化区域 | `[0.1875, 0.066667, 1, 0.355556]` |

### popup / default / status

| 键 | 类型 | 值 |
|---|---|---|
| `popup_template` | 模板路径 | `anchors/status_popup.png` |
| `popup_tpl_score` | 阈值/数量 | `0.6` |

### popup / default / sort_dialog

> 2026-09-13 修 #3：本帧 1.000 / 27 张其它证据帧 ≤0.228

| 键 | 类型 | 值 |
|---|---|---|
| `sort_dialog_template` | 模板路径 | `anchors/sort_dialog_title.png` |
| `sort_dialog_region` | 归一化区域 | `[0.25, 0.044444, 0.8125, 0.133333]` |
| `sort_dialog_score` | 阈值/数量 | `0.6` |

### popup / default / select_target

> 2026-11-08 真机：「请选择对象」目标选择模态（御主技能3 这类要点名的技能）。★2026-11-13 重裁模板为**纯文字带** 52x194（真模态帧 (706,214…

| 键 | 类型 | 值 |
|---|---|---|
| `select_target_template` | 模板路径 | `anchors/select_target_title.png` |
| `select_target_region` | 归一化区域 | `[0.325, 0.211111, 0.5625, 0.308889]` |
| `select_target_tpl_score` | 阈值/数量 | `0.7` |

### popup / default / order_change

> 2026-12-13：换人面板（御主技能「换人服」点开后的前后排选择框）。判据=**纯文字带**模板 34x686（真面板帧 (470,188) 裁，只含「请从首发成员和候补成员中…

| 键 | 类型 | 值 |
|---|---|---|
| `order_change_template` | 模板路径 | `anchors/order_change_title.png` |
| `order_change_region` | 归一化区域 | `[0.26875, 0.194444, 0.7375, 0.266667]` |
| `order_change_tpl_score` | 阈值/数量 | `0.7` |

### target_select / default / dialog

> 2026-11-13 修：原来这里挂的是 target_template/target_tpl_score（anchors/target_dialog.png），但那张图的内容其实…

| 键 | 类型 | 值 |
|---|---|---|
| `select_target_template` | 模板路径 | `anchors/select_target_title.png` |
| `select_target_region` | 归一化区域 | `[0.325, 0.211111, 0.5625, 0.308889]` |
| `select_target_tpl_score` | 阈值/数量 | `0.7` |

### defeat / default / screen（必需）

| 键 | 类型 | 值 |
|---|---|---|
| `defeat_template` | 模板路径 | `anchors/defeat_screen.png` |
| `defeat_tpl_score` | 阈值/数量 | `0.75` |

### overlay / default / bright_band

> 出卡界面亮度域 0.162~0.167 与该带结构性重叠 → 必须靠卡桶证据否掉（C12）

| 键 | 类型 | 值 |
|---|---|---|
| `overlay_bright_min` | 阈值/数量 | `0.16` |
| `overlay_bright_max` | 阈值/数量 | `0.25` |

## 2. 全局参数

| 键 | 值 | 说明 |
|---|---|---|
| `diff_threshold` | `60` | 参数 |
| `diff_stride` | `8` | 参数 |
| `bright_stride` | `4` | 参数 |

## 2b. 战斗场次 HUD（S3-4b 面边界判据）

> 战斗场次（S3-4b 后半「面边界判据」）的读取参数。★不是「相位」，所以不挂在 screens 下：HUD 在 command / card_select / target_se…

| 键 | 类型 | 值 |
|---|---|---|
| `wave_box` | 参数 | `[1080, 8, 1200, 58]` |
| `wave_digit_template` | 模板路径 | `anchors/hud_wave_digits.png` |
| `wave_binarize_th` | 参数 | `200` |
| `wave_score_min` | 阈值/数量 | `0.7` |
| `wave_margin_min` | 阈值/数量 | `0.25` |
| `wave_min_white_px` | 参数 | `40` |
| `wave_gap_min` | 阈值/数量 | `4` |
| `wave_gap_max` | 阈值/数量 | `22` |
| `wave_blob_min_h` | 参数 | `8` |
| `wave_blob_min_w` | 参数 | `3` |
| `wave_max_value` | 参数 | `9` |

## 3. 禁止画面（S1 闸门3）

| 画面 | 模板 | 区域 | 阈值 | 为什么 |
|---|---|---|---|---|
| `ap_recover` | `ap_recover.png` | `[0.1875, 0.022222, 0.8125, 0.333333]` | `0.6` | 行动力回复弹窗（AP 不足）——圣晶石行就在这个画面里 |
| `friend_request` | `friend_request_title.png` | `[0.2375, 0.166667, 0.7625, 0.4]` | `0.6` | 『是否发送好友申请?』弹窗——右下就是『申请好友』按钮（不可撤回） |

## 4. 几何与设备（device.json / keymap.json）

| 项 | 值 |
|---|---|
| 基准分辨率（归一化坐标的标定基准） | `[1600, 900]` |
| 当前游戏分辨率 | `[1600, 900]` |
| DPI | `240` |
| `keymap.attack`（像素） | `(1420, 770)` |
| `keymap.target`（像素） | `(808, 498)` |
| `keymap.top_right`（像素） | `(1138, 262)` |
