# P2 设计：本关纹章小分类器（runner/quest_emblem.py + 标定流程）

> 日期：2026-09-01　状态：设计评审
> 前提：同从者的多张同色指令卡（如学姐两张红卡）卡面完全相同，**指令纹章徽章是唯一身份标识**，
> 因此纹章识别不可删除；本设计将其从"230 枚通用库识别"降级为"每关 2~4 类小分类器"。

## 1. 目标 / 非目标

目标：
1. 每关一次性标定（一帧选卡画面 + 用户命名 2~4 枚纹章），生成 quest 注册表。
2. 运行时对"同色重复卡"逐槽做小分类：返回 emblem_id / name3 / score / margin 或"unknown"。
3. 集成进 card_find.find_cards（`find_cards(img, quest=None)`），供 P3 策略解析消费。
4. 性能预算：整帧 5 槽 × 2~3 模板 × 3 档匹配 < 50ms。

非目标：
- 不再识别"任意纹章的名字"（不做 230 库、alpha 蒙版、A/B/C 会话自动登记、库自动命名）。
- 不做"纹章归属从者"推断（同从者同色卡同立绘，立绘不可用；主判据仅徽章）。
- 不做帧级缓存（P4 每帧调用一次即可，成本在预算内）；如未来需要，由调用方缓存。

## 2. 为什么不能用 Chaldea 库图标做运行时匹配（实测证据）

- 库图标为白底 128x128 独立渲染；屏幕徽章为金框内嵌、带发光/描边的游戏渲染。
- 实测（w1_cardsel.png slot1 已知=沙海的海市蜃楼）：对图标 `砂の海の蜃気楼` 直接 TM_CCOEFF=0.018 / TM_CCORR=0.473（无法区分），
  对同一槽屏幕模板 沙海=1.000 / 风神之子=0.366。→ **不同源模板不可比，运行时模板必须来自本关屏幕采样**。
- 结论：chaldea 图标数据仅可能用于"人工命名时的提示"，不作为运行时信号；本设计干脆不依赖它（命名靠用户肉眼）。

## 3. 小分类器原理

输入：`img(BGR), bx, by（徽章锚点，来自 keymap card_slots_layout.badges）, color`

1. 窗口裁剪（与 card_find 完全同几何，消除跨关尺寸问题）：
   `win = img[by-80:by+60, bx-48:bx+52]`（100x140）。
2. 候选：注册表中 `color == color` 的模板（2~4 枚，均为本关同几何屏幕裁剪）。
3. 匹配：对每枚模板，`if tpl.shape > win.shape: skip(0)`（防超尺寸崩，同 card_find._sim 教训），
   `cv2.matchTemplate(win, tpl, TM_CCOEFF_NORMED)`，缩放档 `[0.95, 1.0, 1.05]`
   （模板以 1.0 命中时=1.000，见实测；窄档保留 ±5% 渲染抖动余量）；分数取最大。
4. 判定：`top1 >= 0.86 且 top1 - top2 >= 0.03` → (emblem_id, name3, top1, margin)；
   否则 → ("unknown", "", 0, 0)。
5. 语义：unknown 是**合法结果**（不是错误）：策略层按 `missing` 策略处理或停手；**严禁为 unknown 报名字或猜测**。

## 4. 注册表 schema（quests/<quest>/emblems.json）

```json
{
  "quest": "月光_学姐杀狐2T",
  "geometry": {"badge": [-48, -80, 52, 60], "badges_abs": [[255,515],[575,515],[895,515],[1215,515],[1535,515]]},
  "threshold": {"top1": 0.86, "margin": 0.03, "scales": [0.95, 1.0, 1.05]},
  "emblems": [
    {"id": "sha_hai",     "color": "red", "name": "沙海的海市蜃楼", "name3": "沙海的海", "file": "red_sha_hai.png"},
    {"id": "tian_nv",     "color": "red", "name": "天之女主人",     "name3": "天之女主", "file": "red_tian_nv.png"},
    {"id": "hua_zhi",     "color": "blue","name": "花之魔术师",     "name3": "花之魔术", "file": "blue_hua_zhi.png"}
  ]
}
```

- 模板文件用 PNG（BGR via imencode，与现有 card_refs 一致），路径相对注册表目录。
- **模板恒为 100x140**（标定裁剪与运行时窗口完全同几何）→ 不存在"跨关模板大于窗口"问题；
  分类器仍保留超尺寸跳过守卫（防外部手工放入大模板）。
- `geometry` 直存，防 keymap 变更导致历史 quest 失效；运行时优先读 quest.geometry，缺失回退 keymap。

## 5. 标定流程（每关一次，1 帧）

1. 用户进本关**一回合选卡界面**，抓帧（如 work/w1_cardsel.png）。
2. `gui/calibrate_emblems.py --frame <png> --quest <name> --out quests/<name>`：
   - 用 keymap 卡面网格 + 色字判定：5 槽 → (color, crop)。
   - 自动预填：凡与**现有** quest 模板或 legacy emblems.json 匹配（top1>=0.9 且 margin>=0.05）的槽，
     直接建议 id/name（例如槽1 → 沙海的海市蜃楼，实测 1.000）；其余标记"待命名"。
   - 输出 `candidates.json`：每槽裁剪文件 + 建议 + 待人工填写的 name。
3. 用户（GUI 大图比对，或编辑 candidates.json 的 name 字段）为"待命名"项命名：
   - 槽3 红卡 → 名"天之女主人"（用户肉眼确认，工具不猜）。
4. `--apply candidates.json` → 把命名结果写进 quest 注册表 + 模板文件（裁剪即模板，零重采样）。

## 6. 与 card_find 集成（改动收敛）

- `find_cards(img, quest=None)`：
  - quest 提供且该色在 quest 注册表有模板 → **总是 refine**（哪怕同色只有 1 张；
    因为策略可能引用该色唯一卡；成本毫秒级），输出 `emblem_id / emblem_name3 / emblem_score / emblem_margin`。
  - 未配置 quest → 保持现有行为（legacy emblems.json + A/B/C 会话登记仅作过渡，P5 移除）。
- legacy 路径保留的期限：P4 联调通过、新 GUI 上线后即归档（避免双规则冲突）。

## 7. 性能预算与验收

- 100 轮 5 槽全匹配（3 模板）应 < 5s（即 <50ms/帧）；测试断言 < 2s（CI 留余量）。
- 实测回归（离线，真实帧 work/w1_cardsel.png）：
  - 槽1(红) = 沙海 1.000（margin 大）；为同帧槽3(红) → 沙海仅 0.485 → 不会误配为沙海；
  - 槽3(红) 用其**自身裁剪**作模板后 = 1.000（标定闭环验证）；
  - 槽2(蓝)=花之魔术师 1.000；槽4(蓝) 相对花之魔术师 0.316 → unknown；
  - 两枚"相同图案"合成裁剪 → margin 不足 → unknown（拒绝歧义）。
- 单测：tests/test_quest_emblem.py（见上），另含"无注册表 → None/unknown 不抛错"。

## 8. 与策略层(P3)的用户契约

- 策略 picks 以 `role:"badge", token:"sha_hai"` 引用注册表 id（GUI 下拉自动带出 name3）；
  （2026-09-13 更新：原 `role:"emblem"` 已删除——与 badge 等价、badge 为超集，
  全仓计划已迁移为 badge + token；本文档下文的 "emblem" 均指"纹章"这一概念，非角色名。）
- 运行时"槽卡 emblem_id==id" 视为命中；unknown 视为未命中 → 走 missing 策略 / 停手；
- 歧义（margin 不足）与"未知纹章"同待遇：宁可停，不错点（与助战"3 次未命中即停"同哲学）。

## 9. 验收标准

1. 真实帧标定闭环：candidates 生成 → 命名 → 注册表 → 分类器把槽1=沙海、槽3=天女(用户确认名)、槽2=花之魔术师。
2. 全部单测绿；性能预算达标。
3. 运行时零库依赖（不 import chaldea 目录、不 import emblem_match）。
4. 未知/歧义永不报名字；输出含 margin 供 GUI 展示置信度。

---

## 10. v3 修订（2026-09-01 用户提议：区分≠命名 + 无纹章参照闸门）

- **输出 token 化**：分类结果只有 `emblem_id=A/B/C`（内部 token），名字仅 GUI 展示备注；
  策略角色 `badge:A / badge / no_badge`，不再要求任何纹章名。
- **第0层闸门**：每色 1 张"无纹章参照"（本关标定采集，窗口同几何）。
  大窗滑动匹配分数（实测标定帧×运行帧）：
  - 无纹章同色卡 0.565~0.748；有纹章卡 0.308~0.391 → 间隙干净；
  - 判定：gate ≥ 0.50 ⇒ 无纹章（零模板开销）；gate ≤ 0.42 ⇒ 有纹章（进入第1层）；
    0.42~0.50 ⇒ 不确定（有模板复核，无模板保守判无纹章）。
- **第1层**：仅当某色存在 ≥2 枚纹章（如本关双红）才建模板；蓝/绿（各 1 张无纹章卡）零模板。
- 实测闭环：失败运行帧 槽2=A(二天道,has_emblem) / 槽5=B(风神之子)；
  绿0.748/蓝0.704/0.565 = 无纹章；策略 [A,NP→any,B] 解析 [2,1,5] 无问题。
