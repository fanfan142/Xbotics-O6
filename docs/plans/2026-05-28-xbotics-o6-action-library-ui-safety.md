# Xbotics O6 Action Library UI Safety Implementation Plan

> **历史文档（2026-05-28）**：本文是当时的实施计划与上下文记录，不是当前状态说明。文中的提交哈希（如 `161435b`）、任务清单进度、`<repo-root>`/`<work-root>`/`<dataset-root>` 等占位路径均可能已过期或仅存在于当时的本机；当前用法与最新状态请以仓库根目录 `README.md` 和实际代码为准。

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在 `<repo-root>` 中，把 Xbotics O6 控制台改造成干净可维护的真机控制仓库，新增官方数据集 O6 时序动作库、集中任务库 UI、宏功能入口和软件级速度/电流/过冲保护。

**Architecture:** 以 GitHub 克隆仓库为代码工作目录，保留本地已验证 `o6/o6_student_minipack/xbotics2` 作为真机可用基线。动作轨迹从 `Linkerhand-Open-World-Dataset/linkerhand+linkerarm` 的 O6 六关节轨迹中重新提取，产物放入新仓库可加载的 `runtime/action_library`，中间分析与提取日志放入 `<work-root>/artifacts`。UI 采用 PySide6 现有单窗口架构，在左侧集中展示设备信息、设置/宏入口、紧凑预设和数据集动作库，在服务层统一经过安全保护再下发 O6。

**Tech Stack:** Python 3.11/3.12、PySide6、OpenCV、MediaPipe、NumPy、python-can、vendored `linkerbot` O6 SDK、pytest、PyInstaller。

---

## 0. 当前工作目录和外部资源

### 0.1 新工作目录

用户指定本次工作目录：

```text
<work-root>
```

当前已存在：

```text
<repo-root>
```

这是用户已拉取的 GitHub 仓库：

```text
https://github.com/fanfan142/Xbotics-O6
```

当前仓库 git 状态：

```text
分支：main...origin/main
最新提交：161435b Merge pull request #3 from fanfan142/copilot/repackage-exe-and-zip-release
```

注意：`<work-root>` 本身不是 git 仓库，真正仓库在子目录 `Xbotics-O6`。

### 0.2 中间产物目录

本次任务的中间产物目录：

```text
<work-root>/artifacts
```

用途：

- 官方数据集 tar.gz 扫描摘要
- O6 手部轨迹索引 CSV/JSON
- 候选动作评分结果
- 提取后的临时 CSV/NPZ/JSON
- UI 草稿、测试日志、实机验证日志

### 0.3 本地已验证控制台基线

用户明确说这个入口执行控制实际机器测试没问题：

```text
<legacy-xbotics2-root>/run.bat
```

该本地基线目录：

```text
<legacy-xbotics2-root>
```

已确认特征：

- `run.bat` 存在，直接运行 `main.py` 或打包 exe。
- `main.py` 入口可用。
- `app/services/o6_service.py` 中 `connect()` 后会调用 `self._hand.stop_polling()`，用于避免 CAN 队列/轮询冲突。
- `set_angles()` 失败后会 `stop_polling()` 并 `close()`。
- `get_angles()` 使用 `get_snapshot()` 获取角度。
- UI 文件体量更大，包含较完整的摄像头跟随、猜拳和设备信息逻辑。
- 这是用户实机验证过的优先参考。

### 0.4 官方数据集来源

官方数据集目录：

```text
<dataset-root>
```

主要内容：

```text
Linkerhand-Open-World-Dataset/
├── linkerhand+linkerarm/
│   ├── manipulation_net_insert_cube.tar.gz
│   ├── manipulation_net_insert_cuboid.tar.gz
│   ├── manipulation_net_insert_first_row.tar.gz
│   ├── manipulation_net_insert_hexagon.tar.gz
│   └── tube_insertion.tar.gz
└── pick-and-place/
    ├── apple_real.tar.gz
    ├── building_blocks.tar.gz
    ├── cabbage_toy.tar.gz
    ├── magic_cube.tar.gz
    ├── Miduoqi_bread.tar.gz
    ├── purple_doll.tar.gz
    └── tennis_ball.tar.gz
```

优先使用 `linkerhand+linkerarm`，因为抽样 metadata 显示：

- 双臂双手任务
- `left_hand_dof=6`
- `right_hand_dof=6`
- `total_dof=26`
- `dt=0.04` 或部分 tube 数据 `dt=0.2`
- `telemetry.npz` 包含 `timestamps/qpos/qvel/effort/actions`

`pick-and-place` 抽样显示设备为 `L10v6/L10v7 + piper_arm`，不是本次 O6 首选来源。

`pick-and-place/magic_cube.tar.gz` 当前读取时报：

```text
EOFError: Compressed file ended before the end-of-stream marker was reached
```

暂时视为损坏或未完整下载，不作为首批数据源。

### 0.5 已验证动作库参考

参考目录：

```text
<o6-real-hand-release-root>/o6_right_hand_action_level_deploy
```

重要文件：

```text
ACTION_MANIFEST.csv
ACTION_MANIFEST.json
actions/*/safe_deploy_trajectory.csv
actions/*/safe_deploy_trajectory.npz
source_scripts/export_o6_deploy_trajectories.py
source_scripts/export_o6_action_library.py
source_scripts/add_speed_limited_o6_trajectories.py
```

已验证部署格式：

```csv
time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend
0.000000,0.01000000,0.00000000,0.01000000,0.01000000,0.01000000,0.01000000
```

关节顺序：

```text
thumb_bend, thumb_abduction, index_bend, middle_bend, ring_bend, little_bend
```

安全处理：

- 采样周期常用 `0.04s`
- `safe_deploy_trajectory.*` 已做逐帧限速
- 参考脚本中的默认 `max_step=0.04`
- 每条轨迹通常从 neutral open pose 开始，包含 ramp、hold、closing segment、hold closed

---

## 1. 远程仓库和本地已验证基线差异

### 1.1 新仓库关键文件

新仓库根目录：

```text
<repo-root>
```

关键文件：

```text
main.py
requirements.txt
runtime/config.json
app/services/o6_service.py
app/services/camera_service.py
app/services/camera_teleop.py
app/ui/main_window.py
xbotics2.spec
build_dist.py
prompt_version/vendor/linkerbot/...
```

注意：当前新仓库根目录没有 `run.bat`。README 中启动方式是：

```powershell
python main.py
```

### 1.2 文件差异摘要

和本地已验证 `xbotics2` 对比：

```text
main.py: old=6645b3a0e935 new=c2e985f2d952 old_size=415 new_size=586
app/services/o6_service.py: old=c1427a93b525 new=b98cc8b724d1 old_size=5310 new_size=4621
app/ui/main_window.py: old=4a34347bcf3b new=9783badae080 old_size=43115 new_size=24281
app/services/camera_service.py: old=3221c5576f20 new=173985c9a8a0 old_size=11177 new_size=8226
app/services/camera_teleop.py: old=11ee5c5c5cda new=00c361d9f7f5 old_size=11033 new_size=9852
runtime/config.json: old=fb197e7d54f2 new=625f841824a8 old_size=348 new_size=364
build_dist.py: old=63cdffc2b164 new=da9915457628 old_size=2237 new_size=1671
xbotics2.spec: old=cd4360c35547 new=26a2496d65f5 old_size=3490 new_size=1241
```

`app/ui/main_window.py` 差异很大：

```text
1 file changed, 56 insertions(+), 527 deletions(-)
```

`app/services/o6_service.py` 差异：

```text
1 file changed, 4 insertions(+), 22 deletions(-)
```

### 1.3 关键风险

新仓库的 `app/services/o6_service.py` 当前：

- `connect()` 创建 O6 后没有调用 `stop_polling()`。
- `disconnect()` 只 `close()`，没有先 `stop_polling()`。
- `set_angles()` 异常清理只 `close()`，没有 `stop_polling()`。
- `get_angles()` 使用 `self._hand.angle.get_current_angles()`，而本地已验证版本使用 `get_snapshot()`。

用户明确说本地 `run.bat` 真机控制已测试没问题。因此实现时应优先把本地已验证服务层行为合入新仓库，尤其是：

```python
self._hand.stop_polling()
```

以及异常时先停轮询再关闭。

### 1.4 新仓库可保留优势

新仓库 `main.py` 增加了 vendored SDK 路径：

```python
_linkerbot_path = PROJECT_ROOT / "prompt_version" / "vendor"
if str(_linkerbot_path) not in sys.path:
    sys.path.insert(0, str(_linkerbot_path))
```

这是好改动，应保留。

新仓库 `xbotics2.spec` 更干净，只打包本仓库内 `assets/runtime/prompt_version`，不再硬编码 `<python-site-packages>/linkerbot` 等绝对路径，也应保留。

---

## 2. 用户需求总目标

用户希望：

1. 重新从官方数据集提取 O6 手部动作轨迹。
2. 数据集包含手臂和其他设备数据，但本任务只要：
   - 动作标签
   - O6 手部六关节时序轨迹
   - 每种动作一条轨迹或可选择的代表轨迹
3. 轨迹格式不强制 CSV，但要适合控制台加载和执行。
4. 当前控制台 UI 重新设计：
   - 设备信息总览放到左侧上面。
   - 左上角增加设置和功能按钮。
   - 设置中未来支持导入轨迹、语言设置、速度保护、电流保护、显示字段开关等。
   - 左下手势控制保留现有预设动作，但更紧凑，一行 5 个按钮。
   - 在现有预设下方加入约 16 个数据集动作，按小标题分类。
   - 加入宏功能按钮，打开小界面，可以把预设动作和数据集动作按顺序、次数加入宏队列，并一键执行。
5. 软件级保护：
   - 速度保护
   - 电流保护
   - 过冲保护
   - 信息总览可显示电流等可从 CAN/SDK 获取的数据
   - 设置里可开关显示哪些字段
6. 用户稍后会实机上电，供读取信息和测试。

---

## 3. 已识别动作标签

### 3.1 官方数据集 O6 相关标签

优先来源：

```text
<dataset-root>/linkerhand+linkerarm
```

动作/任务标签：

| 文件 | 标签 | episode 数 | 说明 |
| --- | --- | ---: | --- |
| `manipulation_net_insert_cube.tar.gz` | `插入圆柱体金属` | 200 | 圆柱抓取/插入 |
| `manipulation_net_insert_hexagon.tar.gz` | `插入六边柱体金属` | 200 | 六边柱抓取/插入 |
| `manipulation_net_insert_cuboid.tar.gz` | `插入长方体金属` | 151 | 长方体抓取/插入 |
| `manipulation_net_insert_first_row.tar.gz` | `金属物体插入（第一排1000）` | 1000 | 包含圆柱、六边柱、三角柱、长方体、L 型柱体 |
| `tube_insertion.tar.gz` | `试管抓取1`、`试管抓取2` | 1300 | 细长管/试管抓取 |

首批动作大类：

1. 圆柱抓取/插入
2. 六边柱抓取/插入
3. 三角柱抓取/插入
4. 长方体抓取/插入
5. L 型物体抓取/插入
6. 试管/细长管抓取 1
7. 试管/细长管抓取 2

### 3.2 已验证 release 中的 42 条动作

`ACTION_MANIFEST.csv` 中已有 42 条安全轨迹，可作为命名、评分和格式参考，但本次目标是“重新开始提取轨迹数据”。

7 个主轨迹：

1. `cylinder_grasp` - 圆柱抓取 主轨迹
2. `cuboid_grasp` - 长方体抓取 主轨迹
3. `hexagonal_prism_grasp` - 六边柱抓取 主轨迹
4. `triangular_prism_grasp` - 三角柱抓取 主轨迹
5. `l_shape_grasp` - L 型物体抓取 主轨迹
6. `tube_grasp_1` - 试管/细长管抓取 1 主轨迹
7. `tube_grasp_2` - 试管/细长管抓取 2 主轨迹

真实变体：

- 长方体抓取 真实变体 02/03/04
- 圆柱抓取 真实变体 02/03/04
- 六边柱抓取 真实变体 02/03/04
- L 型物体抓取 真实变体 02/03/04
- 三角柱抓取 真实变体 02/03/04
- 试管抓取 1 真实变体 02/03/04
- 试管抓取 2 真实变体 02/03/04

动作模式/手型代表：

1. 前指半闭合代表
2. 前指半闭合代表 B
3. 前指夹持代表
4. 强包络代表 A
5. 全指包络代表 A
6. 全指包络代表 B
7. 侧向强包络代表
8. 拇指外展协同代表 A
9. 拇指外展协同代表 B
10. 拇指外展协同代表 C
11. 食指-拇指协同代表
12. 拇指深包覆代表
13. L 型物体捏取倾向真实轨迹 1
14. L 型物体捏取倾向真实轨迹 2

### 3.3 首批 UI 建议动作

用户希望先做效果看 UI。首批约 16 个数据集动作建议：

物体抓取类：

1. 圆柱抓取
2. 长方体抓取
3. 六边柱抓取
4. 三角柱抓取
5. L 型物体抓取
6. 试管抓取 1
7. 试管抓取 2

手型/模式类：

8. 前指半闭合
9. 前指夹持
10. 强包络
11. 全指包络 A
12. 全指包络 B
13. 侧向强包络
14. 拇指外展协同
15. 食指-拇指协同
16. 拇指深包覆
17. L 型捏取倾向

如果 UI 太挤，可先隐藏一两个或使用滚动区域。

---

## 4. UI 目标布局

### 4.1 整体布局

现有主窗口仍然是左右分栏：

```text
┌──────────────────────────────────────────────────────────────┐
│ 左侧控制栏                          │ 右侧摄像头/猜拳主区域 │
│ 宽度建议 420-520                    │ 占剩余空间             │
├─────────────────────────────────────┼────────────────────────┤
│ 顶部工具条：设置 / 宏 / 急停或回中   │ 摄像头选择条            │
│ 设备信息总览                         │ 摄像头跟随 tab          │
│ 现有预设动作，一行 5 个              │ 猜拳互动 tab            │
│ 数据集任务库，分类小标题             │                        │
│ 状态日志或保护状态                   │                        │
└─────────────────────────────────────┴────────────────────────┘
```

### 4.2 左侧顶部

放置：

- `设置` 按钮
- `宏` 按钮
- 可选：`回中/张开` 快捷按钮
- 可选：`停止` 按钮，如果服务层能可靠中止队列

下方立刻显示设备信息总览，替代当前放在左下的位置。

设备信息卡片建议字段：

基础字段：

- 连接状态
- 设备侧：right/left
- CAN 通道：PCAN_USBBUS1
- 当前动作/宏状态
- 最近错误

可选扩展字段：

- 当前六关节角度
- 当前速度配置
- 当前温度，如果 SDK 能获取
- 当前电流/力矩/effort，如果 SDK 能获取
- 故障状态，如果 SDK 能获取

注意：不要假设 SDK 一定有所有字段。实现时需要探测 vendored `linkerbot` 的 O6 snapshot 数据结构。

### 4.3 左侧中下部动作区

动作区使用滚动区域，避免挤爆窗口。

分区建议：

```text
手势预设
[张开] [半开] [握拳] [布] [石头]
[剪刀] [点赞] [胜利] [食指] [OK]
[爱你] [数字三] [一] [二] [五]
[轻捏] [中捏] [强握]

数据集动作库
物体抓取
[圆柱] [长方体] [六边柱] [三角柱] [L型]
[试管1] [试管2]

手型模式
[前指半闭] [前指夹持] [强包络] [全包络A] [全包络B]
[侧向包络] [拇指协同] [食拇协同] [拇指深包] [L型捏取]
```

按钮一行 5 个，按钮高度小于当前 `52px`，建议 `36-42px`。标题使用小字号但清晰，不要花哨。

### 4.4 设置弹窗

首版设置弹窗可先做“能看到和能保存配置”的最小版本，不必完善英文版。

分组：

1. 设备连接
   - side
   - interface_name
   - interface_type
2. 保护设置
   - 启用速度保护
   - 最大每帧步长
   - 启用过冲保护
   - 目标容差
   - 启用电流/力矩保护
   - 电流/力矩阈值
3. 信息显示
   - 显示角度
   - 显示电流/力矩
   - 显示温度
   - 显示故障
4. 轨迹库
   - 导入轨迹按钮
   - 刷新动作库按钮
5. 语言
   - 简体中文
   - 英文选项可保留但暂不完整实现

配置文件建议：

```text
runtime/config.json
```

新增配置键建议：

```json
{
  "safety": {
    "speed_protection_enabled": true,
    "max_step_per_frame": 0.04,
    "min_frame_dt_s": 0.04,
    "overshoot_protection_enabled": true,
    "overshoot_tolerance": 0.08,
    "current_protection_enabled": false,
    "max_effort_or_current": 0.0,
    "stop_on_read_error": false
  },
  "action_library": {
    "path": "runtime/action_library/manifest.json"
  },
  "ui": {
    "show_angles": true,
    "show_effort": true,
    "show_temperature": false,
    "show_fault": true
  }
}
```

### 4.5 宏功能

宏按钮打开一个小窗口或对话框。

首版能力：

- 左侧：可选动作列表，包括静态预设和数据集轨迹动作。
- 中间：添加按钮，选择次数。
- 右侧：宏队列列表。
- 支持：上移、下移、删除、清空。
- 支持：执行宏。
- 执行时：逐个动作串行执行。
- 执行前：确认 O6 已连接。
- 执行中：禁用动作按钮或至少禁用宏重复执行。
- 执行后：显示成功/失败。

暂不做复杂宏保存到文件，除非用户后续要求。可以先内存态。

---

## 5. 安全保护设计

### 5.1 速度保护

所有 `set_angles()` 和轨迹播放都应经过统一保护层。

保护逻辑：

- 输入角度长度必须为 6。
- 限制角度范围。当前 UI 静态预设使用 0-100，数据集轨迹是 0.01 级别的 qpos。必须明确映射单位。
- 对相邻帧最大变化做限制。
- 对单个指令与当前角度的跳变做限制。

注意：当前已有预设使用 0-100，而已验证 CSV 使用小数 qpos 格式。之前能映射到实物，说明已有部署脚本或 SDK 路径可能接受该格式或另有映射。实现前必须确认 `o6_service.set_angles()` 期望单位。不要盲目把 qpos 直接和 0-100 混用。

建议在服务层引入两个模式：

- `preset_percent`：现有 0-100 预设动作。
- `dataset_qpos`：官方数据集 6D qpos 轨迹。

如果 `linkerbot` O6 SDK `angle.set_angles()` 实际要求 0-100，数据集 qpos 需要映射成 0-100。参考 `o6_real_hand_grasp_release` 的真机执行脚本确认映射方式后再实现。

### 5.2 过冲保护

目标：防止动作轨迹或宏执行时关节越界、跳变太大、执行后偏离太大。

首版建议：

- 轨迹播放前扫描全轨迹，发现 NaN、inf、长度不对、超过允许范围直接拒绝。
- 对每一帧做限速插值。
- 可选读取当前角度，如果当前角度到轨迹起点距离过大，自动插入 ramp。
- 若 `get_angles()` 可用，执行后读取角度，和目标最后一帧比较，超出容差则提示。

### 5.3 电流/力矩保护

要先从 SDK 确认可读数据来源。

候选模块：

```text
prompt_version/vendor/linkerbot/hand/o6/force_sensor.py
prompt_version/vendor/linkerbot/hand/o6/torque.py
prompt_version/vendor/linkerbot/hand/o6/fault.py
prompt_version/vendor/linkerbot/hand/o6/temperature.py
prompt_version/vendor/linkerbot/hand/o6/o6.py
```

实现原则：

- 如果 snapshot 中有 effort/current/torque，优先用 snapshot。
- 如果没有，探测具体 SDK 方法。
- 如果读不到，不要伪造电流数据。UI 显示“不可用”。
- 电流保护默认可先关闭，直到实机确认阈值。
- 保护开关可以存在，但阈值必须保守，不要默认写危险值。

### 5.4 停止策略

当前 SDK 服务层未见硬停止 API。首版至少做到：

- 轨迹播放循环中每帧检查 `_stop_requested`。
- 宏执行循环中每步检查停止标记。
- UI 关闭或切换功能时停止播放线程。
- 若支持 `stop_polling()` 和 `close()`，紧急时断开连接。

---

## 6. 数据提取方案

### 6.1 不要直接覆盖旧 release

旧 release 只作为参考。本次重新提取，产物进入：

```text
<work-root>/artifacts/action_extraction
```

最终运行时动作库进入：

```text
<repo-root>/runtime/action_library
```

### 6.2 推荐运行时动作库格式

最终用于 UI 的 manifest：

```text
runtime/action_library/manifest.json
```

建议结构：

```json
{
  "version": 1,
  "joint_order": [
    "thumb_bend",
    "thumb_abduction",
    "index_bend",
    "middle_bend",
    "ring_bend",
    "little_bend"
  ],
  "dt_s": 0.04,
  "actions": [
    {
      "id": "dataset_cylinder_grasp",
      "label_zh": "圆柱抓取",
      "category": "物体抓取",
      "source": "Linkerhand-Open-World-Dataset/linkerhand+linkerarm/manipulation_net_insert_first_row.tar.gz",
      "trajectory": "trajectories/dataset_cylinder_grasp.csv",
      "frames": 550,
      "duration_s": 21.96,
      "units": "dataset_qpos",
      "risk": "medium"
    }
  ]
}
```

轨迹文件可继续用 CSV：

```csv
time_s,thumb_bend,thumb_abduction,index_bend,middle_bend,ring_bend,little_bend
```

同时可保留 NPZ 作为中间产物，不一定打包进 UI。

### 6.3 数据集 DOF 切片假设

`linkerhand+linkerarm` 抽样：

- qpos shape: `(frames, 26)`
- active sides: left_arm, right_arm, left_hand, right_hand
- arm dof: left 7, right 7
- hand dof: left 6, right 6

合理切片顺序需要从旧脚本或数据验证确认。之前 release 的 `analysis/o6_all_hand_trajectories` 已经有 right hand npz，可反推切片逻辑。不要猜测后直接用于真机。

需要查阅：

```text
<o6-real-hand-release-root>/source_scripts/extract_o6_primitives.py
<o6-real-hand-release-root>/source_scripts/export_all_o6_trajectories.py
```

实现时先写检测脚本，输出每个候选切片的数值范围、变化量、和旧 release 对应动作的相关性，确认右手 6 维切片。

---

## 7. 实施任务清单

### Task 1: 建立工作目录基线和保护旧版本

**Files:**

- Modify: `<repo-root>/.gitignore`
- Create: `<work-root>/artifacts/README.md`
- Create: `<repo-root>/docs/plans/2026-05-28-xbotics-o6-action-library-ui-safety.md`

**Step 1: 检查 git 状态**

Run:

```bash
git -C "<repo-root>" status --short --branch
```

Expected:

```text
## main...origin/main
```

如果已有未提交改动，先报告用户，不覆盖。

**Step 2: 确保中间产物目录不进入仓库**

检查 `.gitignore`，如未包含本地大产物，添加：

```gitignore
artifacts/
*.tmp
*.log
__pycache__/
.pytest_cache/
.ruff_cache/
build/
dist/
```

注意：`artifacts` 在仓库外层，通常不会被仓库追踪，但仍可加防护。

**Step 3: 创建 artifacts README**

写入：

```markdown
# Xbotics O6 Artifacts

This directory stores local intermediate outputs for dataset scans, trajectory extraction, UI experiments, and real-hand test logs. It is not part of the runtime application package.
```

**Step 4: 运行状态检查**

Run:

```bash
git -C "<repo-root>" status --short
```

Expected: only planned docs/gitignore changes.

### Task 2: 恢复实机已验证 O6 服务层行为

**Files:**

- Modify: `app/services/o6_service.py`
- Test: `tests/test_o6_service_safety.py`

**Purpose:** 新 GitHub 版本的 O6 服务层比本地已验证版本少了 `stop_polling()` 等安全清理逻辑。先把真机已验证行为合入。

**Step 1: 写测试**

Create `tests/test_o6_service_safety.py`:

```python
from app.services.o6_service import O6Service


class FakeAngle:
    def __init__(self):
        self.commands = []

    def set_angles(self, angles):
        self.commands.append(list(angles))


class FakeO6:
    def __init__(self, *args, **kwargs):
        self.angle = FakeAngle()
        self.stop_polling_calls = 0
        self.close_calls = 0

    def stop_polling(self):
        self.stop_polling_calls += 1

    def close(self):
        self.close_calls += 1


def test_connect_stops_auto_polling(monkeypatch):
    created = []

    def fake_o6(*args, **kwargs):
        hand = FakeO6()
        created.append(hand)
        return hand

    monkeypatch.setattr("app.services.o6_service.O6", fake_o6)

    service = O6Service()
    assert service.connect() is True
    assert created[0].stop_polling_calls == 1


def test_disconnect_stops_polling_before_close(monkeypatch):
    monkeypatch.setattr("app.services.o6_service.O6", lambda *args, **kwargs: FakeO6())

    service = O6Service()
    service.connect()
    hand = service._hand
    service.disconnect()

    assert hand.stop_polling_calls >= 2
    assert hand.close_calls == 1
    assert service.is_connected is False
```

**Step 2: 运行测试确认失败**

Run:

```bash
pytest tests/test_o6_service_safety.py -v
```

Expected: 当前新仓库缺少 `stop_polling()` 调用，测试失败。

**Step 3: 修改 `app/services/o6_service.py`**

在 `connect()` 中创建 O6 后添加：

```python
self._hand.stop_polling()
```

在 `disconnect()` 和异常清理中添加：

```python
try:
    hand.stop_polling()
except Exception:
    pass
```

再 `close()`。

考虑恢复本地已验证版本中的 `get_snapshot()` 读取：

```python
snap = self._hand.get_snapshot()
if snap.angle is not None:
    return snap.angle.angles.to_list()
```

如新 vendored SDK 不支持 `get_snapshot()`，保留兼容 fallback，但不要为了兼容写复杂层，先测试实机。

**Step 4: 运行测试通过**

Run:

```bash
pytest tests/test_o6_service_safety.py -v
```

Expected: PASS。

### Task 3: 增加源码启动脚本

**Files:**

- Create: `run.bat`

**Purpose:** 用户已验证旧目录 `run.bat` 启动路径可用。新仓库缺少根目录 `run.bat`，补上便于实机测试。

**Step 1: 创建 `run.bat`**

内容：

```bat
@echo off
cd /d "%~dp0"
python ".\main.py"
pause
```

如果后续打包 exe 目录确定，再增加 exe 优先启动逻辑。

**Step 2: 手动运行检查**

Run:

```bash
cmd.exe /c "<repo-root>\run.bat"
```

Expected: UI 启动。如果缺依赖，记录错误并安装或提示。

### Task 4: 探测 O6 SDK 可读取状态字段

**Files:**

- Create: `tools/inspect_o6_snapshot.py`
- Create: `tests/test_device_snapshot_parser.py`
- Modify: `app/services/o6_service.py`

**Purpose:** 为设备信息总览和电流/力矩保护确认 SDK 实际可读字段，不伪造数据。

**Step 1: 创建离线解析模型**

在 `app/services/o6_service.py` 或新文件 `app/services/device_state.py` 定义轻量数据结构：

```python
from dataclasses import dataclass

@dataclass
class O6DeviceState:
    connected: bool
    angles: list[float] | None = None
    effort: list[float] | None = None
    current: list[float] | None = None
    torque: list[float] | None = None
    temperature: list[float] | None = None
    fault: str | None = None
    error: str | None = None
```

**Step 2: 添加 `get_device_state()`**

在 `O6Service` 中新增：

```python
def get_device_state(self) -> O6DeviceState:
    ...
```

策略：

- 未连接返回 `connected=False`。
- 优先调用 `get_snapshot()`。
- 对 snapshot 中存在的字段用 `hasattr` 安全读取。
- 读不到就保持 `None`。
- 发生异常时不要崩 UI，返回 `error=str(e)`。

**Step 3: 创建实机探测脚本**

`tools/inspect_o6_snapshot.py`：

```python
from app.services.o6_service import O6Service

service = O6Service()
print("connect", service.connect(), service.connection_error)
state = service.get_device_state()
print(state)
service.disconnect()
```

**Step 4: 等用户上电后运行**

Run:

```bash
python tools/inspect_o6_snapshot.py
```

Expected: 打印可读状态字段。把输出保存到：

```text
<work-root>/artifacts/inspect_o6_snapshot_<timestamp>.txt
```

时间戳必须用命令获取：

```bash
date +'%Y-%m-%d_%H%M%S'
```

### Task 5: 实现动作库数据模型和加载器

**Files:**

- Create: `app/models/action_library.py`
- Create: `app/services/action_library_service.py`
- Create: `tests/test_action_library_service.py`
- Create: `runtime/action_library/manifest.json`

**Purpose:** UI 不直接读 CSV 目录，统一读 manifest 和动作模型。

**Step 1: 写测试**

测试内容：

- 能加载 manifest。
- 能按 category 分组。
- 轨迹路径解析为绝对路径。
- 缺文件时报清晰错误。

**Step 2: 数据模型**

```python
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class ActionDefinition:
    id: str
    label_zh: str
    category: str
    source: str
    trajectory: Path
    frames: int
    duration_s: float
    units: str
    risk: str = "medium"
```

**Step 3: 服务实现**

`ActionLibraryService`：

```python
class ActionLibraryService:
    def __init__(self, manifest_path: Path): ...
    def load(self) -> list[ActionDefinition]: ...
    def by_category(self) -> dict[str, list[ActionDefinition]]: ...
    def get(self, action_id: str) -> ActionDefinition | None: ...
```

**Step 4: 初始 manifest**

先写空动作或少量占位，不接入 UI 直到提取完成：

```json
{
  "version": 1,
  "joint_order": ["thumb_bend", "thumb_abduction", "index_bend", "middle_bend", "ring_bend", "little_bend"],
  "dt_s": 0.04,
  "actions": []
}
```

### Task 6: 编写官方数据集扫描脚本

**Files:**

- Create: `tools/scan_open_world_dataset.py`
- Test: optional `tests/test_dataset_scan_parsing.py`
- Output: `<work-root>/artifacts/dataset_scan/*.json`

**Purpose:** 不解压全部视频，只扫描 tar.gz 内 manifest/metadata/telemetry.npz 结构。

**Step 1: 脚本输入**

参数：

```bash
python tools/scan_open_world_dataset.py --dataset-root "<dataset-root>" --out "<work-root>/artifacts/dataset_scan"
```

**Step 2: 输出内容**

`archives_summary.json` 包含：

- archive path
- task labels
- episode count
- qpos shape sample
- dt
- hand dof
- active sides
- errors

**Step 3: 错误处理**

`magic_cube.tar.gz` EOF 这类错误记录到 summary，不中断整个扫描。

### Task 7: 重新提取右手 O6 六关节轨迹

**Files:**

- Create: `tools/extract_o6_action_library.py`
- Output: `artifacts/action_extraction/*`
- Output: `runtime/action_library/manifest.json`
- Output: `runtime/action_library/trajectories/*.csv`

**Purpose:** 从官方数据集重新提取每类一条代表轨迹。

**Step 1: 确认 right hand 切片**

读取旧参考脚本：

```text
<o6-real-hand-release-root>/source_scripts/export_all_o6_trajectories.py
<o6-real-hand-release-root>/source_scripts/extract_o6_primitives.py
```

不要猜 26DOF 切片顺序。确认后在脚本中明确注释来源。

**Step 2: 选择首批动作**

输出 16-17 个动作：

- 圆柱抓取
- 长方体抓取
- 六边柱抓取
- 三角柱抓取
- L 型物体抓取
- 试管抓取 1
- 试管抓取 2
- 前指半闭合
- 前指夹持
- 强包络
- 全指包络 A
- 全指包络 B
- 侧向强包络
- 拇指外展协同
- 食指-拇指协同
- 拇指深包覆
- L 型捏取倾向

**Step 3: 轨迹后处理**

- 重采样到 `0.04s`。
- 起点插入 neutral open ramp。
- 结尾 hold。
- 逐帧限速，默认最大步长 `0.04`。
- 写 CSV。
- 写 manifest。

**Step 4: 生成提取报告**

写入：

```text
<work-root>/artifacts/action_extraction/report.md
```

报告包括：

- 每条动作来源 archive/episode/frame range
- 帧数、时长、最大步长
- 是否有 NaN/越界
- 推荐 UI 标签

### Task 8: 实现轨迹播放器和安全层

**Files:**

- Create: `app/services/trajectory_player.py`
- Create: `app/services/safety.py`
- Test: `tests/test_trajectory_player.py`
- Test: `tests/test_safety.py`
- Modify: `app/services/o6_service.py`

**Purpose:** 所有时序动作经过统一播放器和保护逻辑，不让 UI 直接循环调用 `set_angles()`。

**SafetyConfig:**

```python
@dataclass
class SafetyConfig:
    speed_protection_enabled: bool = True
    max_step_per_frame: float = 0.04
    min_frame_dt_s: float = 0.04
    overshoot_protection_enabled: bool = True
    overshoot_tolerance: float = 0.08
    current_protection_enabled: bool = False
    max_effort_or_current: float = 0.0
    stop_on_read_error: bool = False
```

**TrajectoryPlayer:**

- `load_csv(path) -> Trajectory`
- `play(action, o6_service, stop_event, progress_callback)`
- 每帧 sleep 到 `time_s`
- 每帧检查 stop_event
- 每帧下发前检查 safety
- 失败立即停止并返回错误

**Tests:**

- 限速会插值。
- NaN 会拒绝。
- 关节数量不是 6 会拒绝。
- stop_event 会中断播放。
- 播放顺序正确。

### Task 9: 重构左侧 UI 布局

**Files:**

- Modify: `app/ui/main_window.py`
- Optional Create: `app/ui/widgets/action_library_panel.py`
- Optional Create: `app/ui/widgets/device_info_panel.py`
- Optional Create: `app/ui/widgets/settings_dialog.py`
- Optional Create: `app/ui/widgets/macro_dialog.py`
- Test: `tests/test_main_window_overview.py`

**Purpose:** 按用户要求把设备信息放左上，预设一行五个，数据集任务库集中展示。

**Implementation sketch:**

- 保留 `InfoPanel`，移动到左侧顶部。
- 顶部增加 toolbar：设置、宏、回中/张开。
- `GestureGrid` 改为 5 列，按钮更矮。
- 新增 `ActionLibraryPanel`，从 `ActionLibraryService` 加载分类动作。
- 左侧动作区放入 `QScrollArea`。
- 右侧摄像头 tab 结构保持。

**UI 密度规则:**

- 主色保持当前浅色系，别换大风格。
- 按钮一行 5 个。
- 分类标题小字、清楚即可。
- 动作多时滚动，不压缩右侧摄像头区域。

### Task 10: 设置弹窗

**Files:**

- Create: `app/ui/widgets/settings_dialog.py`
- Modify: `app/models/config_models.py`
- Modify: `runtime/config.json`
- Modify: `app/ui/main_window.py`
- Test: `tests/test_config_models.py`

**Purpose:** 提供设置入口，首版可保存保护开关和显示字段。

**Fields:**

- 连接参数：side/interface_name/interface_type
- 保护：速度保护、电流保护、过冲保护
- 显示：角度、电流/力矩、温度、故障
- 轨迹：导入轨迹、刷新动作库按钮
- 语言：简体中文，英文占位

**YAGNI:**

- 不做完整英文版。
- 不做复杂主题系统。
- 不做云同步。

### Task 11: 宏功能弹窗

**Files:**

- Create: `app/ui/widgets/macro_dialog.py`
- Create: `app/services/macro_service.py`
- Test: `tests/test_macro_service.py`
- Modify: `app/ui/main_window.py`

**Purpose:** 允许用户把所有预设动作和数据集动作按顺序、次数加入宏列，一键执行。

**MacroStep:**

```python
@dataclass
class MacroStep:
    action_id: str
    action_type: Literal["preset", "trajectory"]
    repeat: int = 1
```

**MacroService:**

- `add_step()`
- `remove_step()`
- `move_up()`
- `move_down()`
- `clear()`
- `execute()`

**UI:**

- 左侧动作列表
- repeat spinbox
- 添加按钮
- 右侧队列
- 上移/下移/删除/清空/执行

**Execution:**

- 静态预设调用 `O6Service.execute_preset()`。
- 轨迹动作调用 `TrajectoryPlayer.play()`。
- 执行中禁用重复执行。
- 失败时停止宏并提示。

### Task 12: 信息总览接入状态刷新

**Files:**

- Modify: `app/ui/main_window.py`
- Modify: `app/services/o6_service.py`
- Test: `tests/test_device_snapshot_parser.py`

**Purpose:** 信息总览显示连接、角度、可用的电流/力矩/温度/故障字段。

**Implementation:**

- 使用 QTimer 定时刷新，频率不要太高，建议 1-2Hz。
- 不在 UI 线程做长阻塞读取。
- 如果读取会卡顿，则后续移到 QThread。
- 字段根据配置显示/隐藏。

### Task 13: 运行测试和 UI 冒烟测试

**Files:**

- Existing tests under `tests/`

**Commands:**

```bash
pytest -q
python main.py
```

**Manual test:**

- UI 能打开。
- 左上设备信息显示。
- 设置弹窗能打开关闭。
- 宏弹窗能打开关闭。
- 现有静态预设按钮仍能触发服务层。
- 动作库按钮存在但未连接真机时提示未连接。
- 摄像头跟随和猜拳 tab 不崩。

### Task 14: 实机测试计划

等用户上电后执行。

**Pre-flight:**

1. 确认 O6 上电。
2. 确认 PCAN-USB 可用。
3. 确认 `runtime/config.json`：

```json
{
  "side": "right",
  "interface_name": "PCAN_USBBUS1",
  "interface_type": "pcan"
}
```

**Commands:**

```bash
python tools/inspect_o6_snapshot.py
python main.py
```

**Manual sequence:**

1. 连接 O6。
2. 读取设备信息。
3. 执行 `张开`。
4. 执行 `半开`。
5. 执行 `握拳`。
6. 执行一个短的数据集动作。
7. 测试宏：张开 -> 圆柱抓取 -> 张开。
8. 测试停止/关闭。

**Safety:**

- 首次只空载。
- 手不要放在夹点中。
- 低速、低步长。
- 电流保护阈值未确认前不靠它兜底。

### Task 15: 打包检查

**Files:**

- Modify: `xbotics2.spec`
- Modify: `build_dist.py`
- Modify: `README.md`
- Modify: `README.txt`

**Purpose:** 确保新增 `runtime/action_library`、工具配置和 README 被打包。

**Steps:**

1. 确认 `xbotics2.spec` 的 datas 包含 `runtime`。
2. 确认 `runtime/action_library` 被包含。
3. 执行：

```bash
python build_dist.py
```

4. 检查：

```text
dist/Xbotics_O6控制台/Xbotics_O6控制台.exe
dist/Xbotics_O6控制台/runtime/action_library/manifest.json
```

---

## 8. 必须遵守的约束

1. 用户全局要求：始终用简体中文回复。
2. 不要再引入 OpenClaw 作为核心功能。已有 prompt_version 可以保留，但本次 xbotics2 项目聚焦 O6 本地控制和视觉/动作库。
3. 真机控制代码优先参考用户已验证的本地 `xbotics2/run.bat` 行为。
4. 不要在没有确认单位/映射的情况下把数据集 qpos 直接混入 0-100 静态预设。
5. 不要伪造电流、温度、力矩数据。读不到就显示不可用。
6. 不要删除旧目录。
7. 大文件和中间产物放到 `<work-root>/artifacts`，不要塞进 git 仓库。
8. 修改函数/类前按项目 CLAUDE.md 要求应做影响分析。但当前 GitNexus MCP 未连接，需在回复中说明并用本地搜索/测试替代。
9. 涉及 UI 改动，完成后必须运行应用观察 UI。若无法真机测试，要明确说明。
10. 只有用户明确要求才 commit。不要擅自提交。

---

## 9. 当前建议下一步

建议先执行：

1. Task 2：恢复实机已验证 O6 服务层行为。
2. Task 3：补 `run.bat`。
3. Task 5：动作库模型和空 manifest。
4. Task 9：先做 UI 效果版，把设备信息放左上、预设变五列、动作库区域和宏/设置入口做出来。
5. Task 6/7：再正式扫描和提取官方数据集轨迹。
6. Task 8/10/11/12：接入保护、设置、宏、信息刷新。

这样用户可以尽早看到 UI 效果，同时不阻塞在数据提取上。

---

## 10. 给后续执行者的提醒

- 当前计划文件本身就是上下文恢复点。若 conversation compact 后丢失上下文，先读本文件。
- 先不要动真机危险逻辑。所有轨迹播放必须经过安全层。
- 先不要大规模重写 UI 架构。保持 PySide6 单文件可运行，必要时逐步拆 widgets。
- 如果新仓库代码不如本地已验证版本，优先把本地已验证行为合入新仓库，而不是相信 GitHub 最新提交。
- 用户最终会实机上电，届时需要实时读取 SDK 可用字段并调整电流/力矩显示和保护阈值。

Plan complete and saved to `docs/plans/2026-05-28-xbotics-o6-action-library-ui-safety.md`.
