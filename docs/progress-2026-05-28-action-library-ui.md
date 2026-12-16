# Xbotics O6 动作库 UI 与安全层进度

> **历史记录（2026-05-28）**：以下为当时阶段的进度与实机验证快照，测试数量、默认参数、UI 细节与 `../artifacts/...` 中间产物路径可能已变化或不在仓库内；当前说明请以仓库根目录 `README.md` 为准。

## 已完成

- 从 `<dataset-root>/linkerhand+linkerarm` 重新提取 O6 右手 6 关节轨迹。
- 生成 17 条 runtime 动作：
  - 物体抓取：圆柱、长方体、六边柱、三角柱、L 型物体、试管 1、试管 2。
  - 手型模式：前指半闭合、前指夹持、强包络、全指包络 A/B、侧向强包络、拇指外展协同、食指-拇指协同、拇指深包覆、L 型捏取倾向。
- 运行时动作库：
  - `runtime/action_library/manifest.json`
  - `runtime/action_library/trajectories/*.csv`
- 中间产物：
  - `../artifacts/dataset_scan/archives_summary.json`
  - `../artifacts/action_extraction/candidate_segments.csv`
  - `../artifacts/action_extraction/selected_actions.csv`
  - `../artifacts/action_extraction/report.md`
- UI 已调整为左侧集中任务库：
  - 顶部工具栏：连接、设置、宏、张开、停止。
  - 设备信息总览位于左上方。
  - 预设手势改为 5 列紧凑按钮。
  - 数据集动作库按分类显示在预设下方。
- 新增宏功能弹窗，可把预设动作和轨迹动作按次数加入队列执行。
- 新增设置弹窗，可保存连接参数、保护开关、显示字段和轨迹映射参数；导入轨迹与刷新动作库按钮已可用。
- 服务层恢复真机验证过的清理行为，并兼容旧 SDK `stop_polling()` 与 vendored SDK `stop_streaming()`。
- 修复 vendored `IterableQueue[T]` 在 Python 3.11 下的语法错误。
- 新增统一安全层和轨迹播放器，数据集 qpos 会在播放前映射到 Linkerbot SDK 0-100 角度命令。
- 静态预设也已加入 SDK 百分比限步插值，避免大跨度单帧跳变。

## 验证

```powershell
pytest -q
python -m compileall "app" "tools"
$env:QT_QPA_PLATFORM='offscreen'; python <Qt smoke script>
```

结果：

- `17 passed`
- `compileall` 通过
- Qt 离屏冒烟加载到 17 条数据集动作、17 个动作库按钮
- UI 截图：`../artifacts/ui_smoke_main_window.png`
- 实机状态读取成功：`../artifacts/inspect_o6_snapshot_2026-05-28_200108.json`
- 实机静态动作烟测成功：张开 -> 半开 -> 张开
- 实机短轨迹烟测成功：`食指-拇指协同`，250 帧，约 9.96s
- 实机宏链路烟测成功：张开 -> 食指-拇指协同 -> 张开
- 实机过冲保护已验证：`0.08 qpos` 会对 `食指-拇指协同` 产生误报，实测默认调整为 `0.12 qpos`

## 实机测试记录

状态探测：

```text
connect=True
side=right
interface=PCAN_USBBUS1 / pcan
angles=[99.6, 100.0, 99.6, 99.6, 99.6, 99.6]
current/torque=[19.5, 6.5, 6.5, 6.5, 6.5, 6.5]
temperature=[33.0, 36.0, 33.0, 33.0, 34.0, 36.0]
fault=无故障
```

静态动作：

```text
张开 -> 读回 [99.6, 100.0, 99.6, 99.6, 99.6, 99.6], fault=无故障
半开 -> 读回 [77.6, 77.3, 77.6, 77.6, 77.6, 77.6], fault=无故障
张开 -> 读回 [99.6, 99.6, 99.6, 99.6, 99.6, 99.6], fault=无故障
```

后续多轮测试后，拇指弯曲通道读回停在 `88.2`，其余通道接近 `100`；无插值直接张开和旧包 `safe_open_windows.bat --yes` 结果一致，判断不是本次限速逻辑造成，需后续结合实物观察确认该通道是否机械回位/读数偏差。

短轨迹：

```text
动作=食指-拇指协同
frames_sent=250
current_protection_threshold=800mA
result=播放完成
after_traj angles=[23.5, 4.7, 0.0, 19.2, 18.4, 19.6]
after_traj current=[84.5, 91.0, 0.0, 6.5, 0.0, 39.0]
after_traj temperature=[36.0, 39.0, 35.0, 35.0, 35.0, 37.0]
after_traj fault=无故障
after_open angles=[99.6, 99.6, 95.3, 99.6, 99.6, 99.6]
```

过冲保护校准：

```text
动作=食指-拇指协同
overshoot_tolerance=0.08 qpos
result=触发保护
max_error=0.0894 qpos
decision=默认容差调整为 0.12 qpos，避免正常实机跟随误报
verify_0.12=通过，250 帧播放完成，fault=无故障
```

宏：

```text
sequence=张开 -> 食指-拇指协同 -> 张开
result=宏执行完成
after_macro angles=[99.6, 99.6, 99.6, 99.6, 99.6, 99.6]
after_macro current=[45.5, 6.5, 6.5, 6.5, 6.5, 0.0]
after_macro temperature=[37.0, 41.0, 35.0, 35.0, 35.0, 37.0]
after_macro fault=无故障
```

后续还建议人工从 UI 点击一次设置弹窗、宏弹窗和停止按钮，确认真人操作路径符合预期。
