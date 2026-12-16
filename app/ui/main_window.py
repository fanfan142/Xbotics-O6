from __future__ import annotations

import threading
import time
from pathlib import Path

import cv2
from PySide6.QtCore import QThread, Signal, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
    QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QSizePolicy, QScrollArea, QTabWidget,
    QVBoxLayout, QWidget,
)

from app.constants import (
    BUNDLE_DATA_DIR,
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_TITLE,
    DEFAULT_WINDOW_WIDTH,
    PROMPT_VERSION_DIST_DIR,
    PROMPT_VERSION_SOURCE_DIR,
    RUNTIME_CONFIG_PATH,
)
from app.models.config_models import load_app_config, save_app_config
from app.services.action_importer import import_trajectory_csv
from app.services.action_library_service import ActionLibraryService
from app.services.camera_service import annotate_hand_overlay
from app.services.macro_service import MacroService
from app.services.o6_service import O6Service, O6DeviceState, PRESET_ACTIONS, JOINT_NAMES as O6_JOINT_NAMES
from app.services.safety import SafetyConfig
from app.services.trajectory_player import TrajectoryPlayer
from app.ui.widgets.macro_dialog import MacroDialog
from app.ui.widgets.settings_dialog import SettingsDialog

APP_STYLE = """
QWidget {
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    background: #f8fafc;
    color: #0f172a;
}
QPushButton {
    background: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 8px 14px;
}
QPushButton:hover { background: #f1f5f9; border-color: #94a3b8; }
QPushButton:pressed { background: #e2e8f0; }
QPushButton#GestureBtn {
    min-width: 68px; min-height: 38px;
    font-size: 12px;
    background: #ffffff; color: #0f172a;
    border: 1px solid #cbd5e1;
    padding: 5px 8px;
}
QPushButton#GestureBtn[high_risk="true"] {
    background: #fff7f7; color: #9f1239; border: 1px solid #fecdd3;
}
QPushButton#DatasetActionBtn {
    min-width: 68px; min-height: 36px;
    font-size: 12px;
    padding: 5px 8px;
}
QPushButton#ToolbarBtn {
    padding: 7px 10px;
    font-weight: 600;
}
QPushButton#GestureBtn[high_risk="true"]:hover { background: #fff1f2; }
QPushButton:disabled, QPushButton#GestureBtn:disabled { background: #e2e8f0; color: #94a3b8; }
QFrame#Card {
    background: #ffffff; border: 1px solid #e2e8f0;
    border-radius: 10px; padding: 8px;
}
QLabel#SectionTitle { color: #0f172a; font-size: 15px; font-weight: bold; background: transparent; }
QLabel#SmallSectionTitle { color: #475569; font-size: 12px; font-weight: bold; background: transparent; margin-top: 6px; }
QLabel#GestureLabel { color: #0f766e; font-size: 20px; font-weight: bold; background: transparent; }
QTabWidget::pane { border: 1px solid #e2e8f0; background: #ffffff; }
QTabBar::tab { background: #e2e8f0; color: #334155; padding: 8px 14px; border: 1px solid #cbd5e1; }
QTabBar::tab:selected { background: #ffffff; color: #0f172a; }
QScrollArea { border: none; background: transparent; }
QComboBox, QPlainTextEdit {
    background: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
}
QProgressBar {
    background: #e2e8f0;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    height: 12px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background: #0f766e;
    border-radius: 5px;
}
"""

def _probe_cameras() -> list[dict]:
    results = []
    for idx in range(5):
        cap = None
        try:
            cap = cv2.VideoCapture(idx)
            if cap.isOpened():
                backend = cap.getBackendName()
                results.append({"index": idx, "name": f"Camera {idx} ({backend})"})
        except Exception:
            pass
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
    return results


class InfoPanel(QFrame):
    JOINT_NAMES = O6_JOINT_NAMES

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        lbl = QLabel("设备信息总览")
        lbl.setObjectName("SectionTitle")
        layout.addWidget(lbl)

        self._summary: dict[str, QLabel] = {}
        for name, value in [
            ("连接", "未连接"),
            ("设备侧", "--"),
            ("CAN", "--"),
            ("当前动作", "--"),
            ("最近错误", "--"),
        ]:
            self._add_summary_row(layout, name, value)

        self._joints: dict[str, QLabel] = {}
        self._joint_rows: list[QWidget] = []
        for name in self.JOINT_NAMES:
            row_widget = QWidget()
            row = QHBoxLayout(row_widget)
            row.setContentsMargins(0, 0, 0, 0)
            lbl_name = QLabel(name)
            lbl_name.setStyleSheet("color: #64748b;")
            lbl_val = QLabel("--")
            lbl_val.setStyleSheet("color: #0369a1; font-weight: bold;")
            row.addWidget(lbl_name)
            row.addStretch(1)
            row.addWidget(lbl_val)
            layout.addWidget(row_widget)
            self._joints[name] = lbl_val
            self._joint_rows.append(row_widget)

        self._extra: dict[str, QLabel] = {}
        self._extra_rows: dict[str, QWidget] = {}
        for key, label in [("effort", "电流/力矩"), ("temperature", "温度"), ("fault", "故障")]:
            row_widget = QWidget()
            row = QHBoxLayout(row_widget)
            row.setContentsMargins(0, 0, 0, 0)
            lbl_name = QLabel(label)
            lbl_name.setStyleSheet("color: #64748b;")
            lbl_val = QLabel("不可用")
            lbl_val.setStyleSheet("color: #475569; font-weight: bold;")
            row.addWidget(lbl_name)
            row.addStretch(1)
            row.addWidget(lbl_val)
            layout.addWidget(row_widget)
            self._extra[key] = lbl_val
            self._extra_rows[key] = row_widget

        self._status = QLabel("状态：就绪")
        self._status.setStyleSheet("color: #15803d; font-weight: bold; margin-top: 8px;")
        layout.addWidget(self._status)
        layout.addStretch(1)

    def _add_summary_row(self, layout: QVBoxLayout, name: str, value: str) -> None:
        row_widget = QWidget()
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(0, 0, 0, 0)
        lbl_name = QLabel(name)
        lbl_name.setStyleSheet("color: #64748b;")
        lbl_val = QLabel(value)
        lbl_val.setStyleSheet("color: #0f172a; font-weight: bold;")
        row.addWidget(lbl_name)
        row.addStretch(1)
        row.addWidget(lbl_val)
        layout.addWidget(row_widget)
        self._summary[name] = lbl_val

    def update_all_joints(self, angles: list[float] | list[str]) -> None:
        for i, name in enumerate(self.JOINT_NAMES):
            if i < len(angles):
                value = angles[i]
                self._joints[name].setText(value if isinstance(value, str) else f"{value:.0f}")
            else:
                self._joints[name].setText("--")

    def set_display_options(self, show_angles: bool, show_effort: bool, show_temperature: bool, show_fault: bool) -> None:
        for row in self._joint_rows:
            row.setVisible(show_angles)
        self._extra_rows["effort"].setVisible(show_effort)
        self._extra_rows["temperature"].setVisible(show_temperature)
        self._extra_rows["fault"].setVisible(show_fault)

    def set_current_action(self, text: str) -> None:
        self._summary["当前动作"].setText(text)

    def update_state(self, state: O6DeviceState) -> None:
        self._summary["连接"].setText("已连接" if state.connected else "未连接")
        self._summary["设备侧"].setText(state.side)
        self._summary["CAN"].setText(f"{state.interface_name} / {state.interface_type}")
        self._summary["最近错误"].setText(state.error or "--")
        self.update_all_joints(state.angles if state.angles is not None else ["--"] * 6)
        self._extra["effort"].setText(self._format_values(state.current or state.effort or state.torque))
        self._extra["temperature"].setText(self._format_values(state.temperature, suffix="°C"))
        self._extra["fault"].setText(state.fault or "不可用")

    @staticmethod
    def _format_values(values: list[float] | None, suffix: str = "") -> str:
        if values is None:
            return "不可用"
        return ", ".join(f"{float(v):.1f}{suffix}" for v in values)

    def set_status(self, text: str, ok: bool = True) -> None:
        color = "#15803d" if ok else "#dc2626"
        self._status.setStyleSheet(f"color: {color}; font-weight: bold; margin-top: 8px;")
        self._status.setText(f"状态：{text}")


class GestureGrid(QFrame):
    def __init__(self, on_gesture) -> None:
        super().__init__()
        self.setObjectName("Card")
        self._on_gesture = on_gesture
        self._active_key: str | None = None

        layout = QVBoxLayout(self)
        lbl = QLabel("手势控制")
        lbl.setObjectName("SectionTitle")
        layout.addWidget(lbl)

        self._btns: dict[str, QPushButton] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        for idx, (label, key, high_risk) in enumerate(PRESET_ACTIONS):
            btn = QPushButton(label)
            btn.setObjectName("GestureBtn")
            btn.setProperty("high_risk", high_risk)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setMinimumHeight(38)
            btn.clicked.connect(lambda _, k=key: self._on_click(k))
            self._btns[key] = btn
            grid.addWidget(btn, idx // 5, idx % 5)
        layout.addLayout(grid)

    def _on_click(self, key: str) -> None:
        if self._active_key is not None:
            return
        self._active_key = key
        self._set_buttons_enabled(False)
        self._on_gesture(key)

    def set_loading(self, loading: bool) -> None:
        self._active_key = None
        self._set_buttons_enabled(not loading)

    def _set_buttons_enabled(self, enabled: bool) -> None:
        for btn in self._btns.values():
            btn.setEnabled(enabled)


class ActionLibraryPanel(QFrame):
    def __init__(self, on_action) -> None:
        super().__init__()
        self.setObjectName("Card")
        self._on_action = on_action
        self._btns: dict[str, QPushButton] = {}
        layout = QVBoxLayout(self)
        lbl = QLabel("数据集动作库")
        lbl.setObjectName("SectionTitle")
        layout.addWidget(lbl)
        self._progress_box = QFrame()
        self._progress_box.setStyleSheet("QFrame { background: transparent; border: none; }")
        progress_layout = QVBoxLayout(self._progress_box)
        progress_layout.setContentsMargins(0, 2, 0, 8)
        self._progress_label = QLabel("未播放")
        self._progress_label.setStyleSheet("background: transparent; color: #334155; font-weight: 600;")
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 1000)
        self._progress_bar.setValue(0)
        self._progress_detail = QLabel("0 / 0 帧")
        self._progress_detail.setStyleSheet("background: transparent; color: #64748b; font-size: 12px;")
        progress_layout.addWidget(self._progress_label)
        progress_layout.addWidget(self._progress_bar)
        progress_layout.addWidget(self._progress_detail)
        self._progress_box.setVisible(False)
        layout.addWidget(self._progress_box)
        self._body = QVBoxLayout()
        layout.addLayout(self._body)
        self._empty = QLabel("动作库未加载")
        self._empty.setStyleSheet("color: #64748b;")
        self._body.addWidget(self._empty)

    @staticmethod
    def _clear_layout(layout) -> None:
        # 只处理 item.widget() 会漏掉嵌套 grid 里的按钮（旧按钮仍挂在父 widget 上可见），
        # 因此需要递归清理子布局并删除子布局本身
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
                continue
            child = item.layout()
            if child is not None:
                ActionLibraryPanel._clear_layout(child)
                child.deleteLater()

    def set_actions_by_category(self, grouped) -> None:
        self._clear_layout(self._body)
        self._btns.clear()
        if not grouped:
            self._empty = QLabel("动作库为空")
            self._empty.setStyleSheet("color: #64748b;")
            self._body.addWidget(self._empty)
            return
        for category, actions in grouped.items():
            title = QLabel(category)
            title.setObjectName("SmallSectionTitle")
            self._body.addWidget(title)
            grid = QGridLayout()
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(6)
            for idx, action in enumerate(actions):
                btn = QPushButton(action.label_zh)
                btn.setObjectName("DatasetActionBtn")
                btn.setToolTip(f"{action.description}\n{action.frames} 帧 / {action.duration_s:.1f}s")
                btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                btn.clicked.connect(lambda _, a=action: self._on_action(a))
                self._btns[action.id] = btn
                grid.addWidget(btn, idx // 5, idx % 5)
            self._body.addLayout(grid)
        self._body.addStretch(1)

    def set_loading(self, loading: bool) -> None:
        for btn in self._btns.values():
            btn.setEnabled(not loading)

    def start_progress(self, label: str, total_frames: int) -> None:
        self._progress_box.setVisible(True)
        self._progress_label.setText(label)
        self.update_progress(0, max(total_frames, 0))

    def update_progress(self, sent: int, total: int) -> None:
        total = max(total, 0)
        sent = max(0, min(sent, total)) if total else max(0, sent)
        value = int(sent * 1000 / total) if total else 0
        percent = int(sent * 100 / total) if total else 0
        self._progress_bar.setValue(value)
        self._progress_detail.setText(f"{sent} / {total} 帧  ·  {percent}%")

    def finish_progress(self, message: str) -> None:
        self._progress_label.setText(message)


class _CameraThread(QThread):
    frame_ready = Signal(object, object)

    def __init__(self, service, mirrored: bool = False) -> None:
        super().__init__()
        self._service = service
        self._stop = False
        self._mirrored = mirrored

    def run(self) -> None:
        while not self._stop:
            frame_data = self._service.read_frame(mirrored=self._mirrored)
            if frame_data is None:
                time.sleep(0.03)
                continue
            bgr, detection = frame_data
            self.frame_ready.emit(bgr, detection)

    def stop(self) -> None:
        self._stop = True


class CameraPanel(QFrame):
    def __init__(self, o6_service=None, info_panel=None, start_guard=None) -> None:
        super().__init__()
        self.setObjectName("Card")
        self._service = None
        self._o6 = o6_service
        self._info_panel = info_panel
        self._start_guard = start_guard
        self._teleop = None
        self._mirror = True

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        title = QLabel("摄像头跟随")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self._gesture_lbl = QLabel("手势：--")
        self._gesture_lbl.setObjectName("GestureLabel")
        header.addWidget(self._gesture_lbl, 1)
        layout.addLayout(header)

        calib_row = QHBoxLayout()
        self._calib_open_btn = QPushButton("张开标定")
        self._calib_open_btn.clicked.connect(self._on_calib_open)
        calib_row.addWidget(self._calib_open_btn)
        self._calib_fist_btn = QPushButton("握拳标定")
        self._calib_fist_btn.clicked.connect(self._on_calib_fist)
        calib_row.addWidget(self._calib_fist_btn)
        self._calib_thumb_btn = QPushButton("拇指内收标定")
        self._calib_thumb_btn.clicked.connect(self._on_calib_thumb)
        calib_row.addWidget(self._calib_thumb_btn)
        self._calib_status_lbl = QLabel("未标定")
        calib_row.addWidget(self._calib_status_lbl)
        calib_row.addStretch(1)
        layout.addLayout(calib_row)

        teleop_row = QHBoxLayout()
        self._teleop_btn = QPushButton("启动跟随")
        self._teleop_btn.clicked.connect(self._toggle_teleop)
        teleop_row.addWidget(self._teleop_btn)
        teleop_row.addWidget(QLabel("摄像头跟随：实时将手部动作映射到 O6 关节"))
        teleop_row.addStretch(1)
        layout.addLayout(teleop_row)

        self._camera_lbl = QLabel("<center><span style='color:#6b7280'>摄像头画面</span></center>")
        self._camera_lbl.setMinimumHeight(200)
        self._camera_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._camera_lbl.setStyleSheet("background: #0b1220; border: 1px solid #1e3a5f; border-radius: 10px;")
        layout.addWidget(self._camera_lbl)

    def set_shared_camera(self, service, mirror: bool) -> None:
        self._service = service
        self._mirror = mirror

    def _on_shared_frame(self, bgr, detection) -> None:
        self._on_frame(bgr, detection)

    def _on_frame(self, bgr, detection) -> None:
        frame = cv2.flip(bgr, 1) if self._mirror else bgr
        annotated = annotate_hand_overlay(frame, detection, mirrored=self._mirror)
        rgb = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
        h, w, _ = rgb.shape
        from PySide6.QtGui import QImage
        qimage = QImage(rgb.data, w, h, w * 3, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimage).scaled(max(self._camera_lbl.width(), 1), max(self._camera_lbl.height(), 1), Qt.AspectRatioMode.KeepAspectRatio)
        self._camera_lbl.setPixmap(pixmap)

        if self._teleop is not None and self._teleop.is_running:
            if self._o6 is None or not getattr(self._o6, "is_connected", False):
                # 设备断开后自动结束跟随，避免界面仍显示“跟随中”但指令全部发往失效句柄
                self._stop_teleop()
            else:
                teleop_angles = self._teleop.process_detection(detection)
                if teleop_angles and self._info_panel:
                    self._info_panel.update_all_joints(teleop_angles)
                    self._gesture_lbl.setText("角度：" + " / ".join(f"{int(v):02d}" for v in teleop_angles))
                    self._update_calib_status()
                    return

        gesture = detection.gesture if detection else None
        self._gesture_lbl.setText(f"手势：{gesture or '--'}")

    def _on_camera_stopped(self) -> None:
        self._stop_teleop()
        self._gesture_lbl.setText("手势：--")
        self._camera_lbl.setText("<center><span style='color:#6b7280'>摄像头已停止</span></center>")

    def _toggle_teleop(self) -> None:
        if self._teleop is not None and self._teleop.is_running:
            self._stop_teleop()
        else:
            self._start_teleop()

    def _start_teleop(self) -> None:
        if self._o6 is None or not getattr(self._o6, "is_connected", False):
            self._gesture_lbl.setText("O6 未连接")
            return
        if self._service is None or not self._service.is_running:
            self._gesture_lbl.setText("请先启动摄像头")
            return
        if self._start_guard is not None:
            allowed, reason = self._start_guard()
            if not allowed:
                self._gesture_lbl.setText(reason)
                return
        if self._teleop is not None:
            self._stop_teleop()

        from app.services.camera_teleop import CameraTeleop

        self._teleop = CameraTeleop(camera_service=self._service, o6_service=self._o6)
        side = getattr(self._o6, "side", getattr(self._o6, "_side", "right"))
        self._teleop.set_target_handedness(side)
        self._teleop.start()
        if not self._teleop.is_running:
            self._gesture_lbl.setText("跟随启动失败：上一控制线程尚未退出")
            self._teleop = None
            return
        self._teleop_btn.setText("停止跟随")
        self._gesture_lbl.setText("跟随中...")
        self._update_calib_status()

    def _stop_teleop(self) -> None:
        if self._teleop is not None:
            self._teleop.stop()
            self._teleop = None
        self._teleop_btn.setText("启动跟随")
        if self._service and self._service.is_running:
            self._gesture_lbl.setText("手势：--")
        self._update_calib_status()

    def _on_calib_open(self) -> None:
        if self._teleop is None:
            self._gesture_lbl.setText("请先启动跟随")
            return
        self._teleop.start_calibration("open")
        self._gesture_lbl.setText("标定中：张开...")

    def _on_calib_fist(self) -> None:
        if self._teleop is None:
            self._gesture_lbl.setText("请先启动跟随")
            return
        self._teleop.start_calibration("fist")
        self._gesture_lbl.setText("标定中：握拳...")

    def _on_calib_thumb(self) -> None:
        if self._teleop is None:
            self._gesture_lbl.setText("请先启动跟随")
            return
        self._teleop.start_calibration("thumb_in")
        self._gesture_lbl.setText("标定中：拇指向掌内...")

    def _update_calib_status(self) -> None:
        if self._teleop is None:
            self._calib_status_lbl.setText("未标定")
            self._calib_status_lbl.setStyleSheet("color: #f87171; font-size: 12px;")
            return
        if self._teleop.calibration_ready:
            self._calib_status_lbl.setText("已标定")
            self._calib_status_lbl.setStyleSheet("color: #34d399; font-size: 12px;")
        else:
            self._calib_status_lbl.setText("标定中：请保持当前手势约 1 秒")
            self._calib_status_lbl.setStyleSheet("color: #fbbf24; font-size: 12px;")


class _RPSTask(QThread):
    result_ready = Signal(object, object, object)
    failed = Signal(str)

    def __init__(self, frame_provider) -> None:
        super().__init__()
        self._frame_provider = frame_provider
        self._stop = False

    def run(self) -> None:
        from app.services.camera_service import GestureDebouncer

        deadline = time.monotonic() + 5.0
        debouncer = GestureDebouncer(required_frames=3)
        gesture = None
        while time.monotonic() < deadline and not self._stop:
            frame_data = self._frame_provider()
            if frame_data is None:
                time.sleep(0.03)
                continue
            _, detection = frame_data
            detected = detection.gesture if detection else None
            confirmed = debouncer.push(detected)
            if confirmed in ("Rock", "Paper", "Scissors"):
                gesture = confirmed
                break
            time.sleep(0.03)
        if self._stop:
            return
        if gesture:
            counter_map = {"Rock": "Paper", "Paper": "Scissors", "Scissors": "Rock"}
            computer = counter_map[gesture]
            self.result_ready.emit(gesture, computer, "你输了！")
            return
        self.failed.emit("5 秒内未识别到稳定手势，请重试")

    def stop(self) -> None:
        self._stop = True


class RSPanel(QFrame):
    def __init__(self, o6_service=None, start_guard=None) -> None:
        super().__init__()
        self.setObjectName("Card")
        self._o6 = o6_service
        self._start_guard = start_guard
        self._service = None
        self._mirror = True
        self._thread: _RPSTask | None = None
        self._wins = self._losses = self._draws = 0
        self._latest_frame_detection = None

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        title = QLabel("猜拳互动")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self._score_lbl = QLabel("胜: 0 | 负: 0 | 平: 0")
        header.addWidget(self._score_lbl, 1)
        self._start_btn = QPushButton("开始猜拳")
        self._start_btn.clicked.connect(self._toggle_game)
        header.addWidget(self._start_btn)
        layout.addLayout(header)
        self._camera_lbl = QLabel("<center><span style='color:#6b7280'>摄像头画面</span></center>")
        self._camera_lbl.setMinimumHeight(140)
        self._camera_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._camera_lbl.setStyleSheet("background: #0b1220; border: 1px solid #1e3a5f; border-radius: 10px;")
        layout.addWidget(self._camera_lbl)
        self._result_lbl = QLabel("做出手势：石头/布/剪刀")
        self._result_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._result_lbl)
        self._detected_lbl = QLabel("检测到手势：--")
        self._detected_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._detected_lbl)

    def set_shared_camera(self, service, mirror: bool) -> None:
        self._service = service
        self._mirror = mirror

    def _current_frame_data(self):
        return self._latest_frame_detection

    def _toggle_game(self) -> None:
        if self._thread and self._thread.isRunning():
            self._stop_game()
        else:
            self._start_game()

    def _start_game(self) -> bool:
        if self._service is None or not self._service.is_running:
            self._result_lbl.setText("请先启动摄像头")
            return False
        if self._start_guard is not None:
            allowed, reason = self._start_guard()
            if not allowed:
                self._result_lbl.setText(reason)
                return False
        self._start_btn.setText("停止猜拳")
        self._start_btn.setEnabled(True)
        self._thread = _RPSTask(self._current_frame_data)
        self._thread.result_ready.connect(self._on_result)
        self._thread.failed.connect(self._on_failed)
        self._thread.start()
        return True

    def _on_shared_frame(self, bgr, detection) -> None:
        self._latest_frame_detection = (bgr, detection)
        frame = cv2.flip(bgr, 1) if self._mirror else bgr
        annotated = annotate_hand_overlay(frame, detection, mirrored=self._mirror)
        rgb = cv2.cvtColor(annotated, cv2.COLOR_BGR2RGB)
        h, w, _ = rgb.shape
        from PySide6.QtGui import QImage
        qimage = QImage(rgb.data, w, h, w * 3, QImage.Format_RGB888)
        pixmap = QPixmap.fromImage(qimage).scaled(max(self._camera_lbl.width(), 1), max(self._camera_lbl.height(), 1), Qt.AspectRatioMode.KeepAspectRatio)
        self._camera_lbl.setPixmap(pixmap)
        gesture = detection.gesture if detection else None
        self._detected_lbl.setText(f"检测到手势：{gesture or '--'}")

    def _on_camera_stopped(self) -> None:
        self._latest_frame_detection = None
        self._camera_lbl.setText("<center><span style='color:#6b7280'>摄像头已停止</span></center>")
        self._detected_lbl.setText("检测到手势：--")
        if self._thread is not None:
            self._stop_game()

    def _stop_game(self) -> bool:
        thread_stopped = True
        if self._thread:
            self._thread.stop()
            self._thread.quit()
            thread_stopped = self._thread.wait(2000)
            if thread_stopped:
                self._thread = None
        if not thread_stopped:
            self._start_btn.setText("等待停止...")
            self._start_btn.setEnabled(False)
            return False
        self._start_btn.setText("开始猜拳")
        self._start_btn.setEnabled(True)
        self._detected_lbl.setText("检测到手势：--")
        self._result_lbl.setText("做出手势：石头/布/剪刀")
        return True

    def _on_result(self, player, computer, outcome) -> None:
        thread = self._thread
        if thread is None:
            # 停止/关闭竞赛后迟到的队列信号：丢弃，避免仍驱动 O6 或改写比分
            return
        self._thread = None
        if thread is not None:
            thread.wait(1000)
        counter_preset = {
            "Rock": "rps_paper",
            "Paper": "rps_scissors",
            "Scissors": "rps_rock",
        }.get(player)
        if self._o6 is not None and counter_preset is not None:
            self._o6.execute_preset(counter_preset)

        if outcome == "你赢了！":
            self._wins += 1
        elif outcome == "你输了！":
            self._losses += 1
        else:
            self._draws += 1

        self._score_lbl.setText(f"胜: {self._wins} | 负: {self._losses} | 平: {self._draws}")
        self._result_lbl.setText(f"你出：{player} | O6 出：{computer} -> {outcome}")
        self._detected_lbl.setText(f"检测到手势：{player}")
        self._start_btn.setText("开始猜拳")
        self._start_btn.setEnabled(True)

    def _on_failed(self, message: str) -> None:
        thread = self._thread
        if thread is None:
            return
        self._thread = None
        if thread is not None:
            thread.wait(1000)
        self._start_btn.setText("开始猜拳")
        self._start_btn.setEnabled(True)
        self._result_lbl.setText(message)
        self._detected_lbl.setText("检测到手势：--")


class _ActionTask(QThread):
    # 不覆盖 QThread.finished 内建信号，避免干扰 Qt 自身的线程结束处理
    done = Signal(str)
    progress = Signal(int, int)

    def __init__(self, fn, accepts_progress: bool = False) -> None:
        super().__init__()
        self._fn = fn
        self._accepts_progress = accepts_progress

    def run(self) -> None:
        try:
            if self._accepts_progress:
                result = self._fn(self.progress.emit)
            else:
                result = self._fn()
        except Exception as exc:
            result = f"执行失败：{exc}"
        self.done.emit(result)


class OpenClawHelpDialog(QDialog):
    def __init__(self, parent, text: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("OpenClaw 调用说明")
        self.setMinimumSize(860, 520)
        layout = QVBoxLayout(self)
        self._text_edit = QPlainTextEdit()
        self._text_edit.setReadOnly(True)
        self._text_edit.setPlainText(text)
        layout.addWidget(self._text_edit, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        copy_btn = QPushButton("复制全文")
        copy_btn.clicked.connect(self._copy_text)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        actions.addWidget(copy_btn)
        actions.addWidget(close_btn)
        layout.addLayout(actions)

    def _copy_text(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._text_edit.toPlainText())


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self._config = load_app_config(RUNTIME_CONFIG_PATH)
        self.setWindowTitle(self._config.ui.window_title or DEFAULT_WINDOW_TITLE)
        self.resize(self._config.ui.window_width or DEFAULT_WINDOW_WIDTH, self._config.ui.window_height or DEFAULT_WINDOW_HEIGHT)
        self.setStyleSheet(APP_STYLE)
        self._action_task: _ActionTask | None = None
        self._stop_event = threading.Event()
        self._o6_service = None
        self._camera_service = None
        self._camera_thread: _CameraThread | None = None
        self._camera_index = 0
        self._mirror = True
        self._safety_config = self._build_safety_config()
        self._trajectory_player = TrajectoryPlayer(self._safety_config)
        self._action_library_service = ActionLibraryService(self._action_manifest_path())
        self._trajectory_actions = []
        self._library_error: str | None = None
        self._overview_timer = QTimer(self)
        self._overview_timer.setInterval(1000)
        self._overview_timer.timeout.connect(self._refresh_device_overview)

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        content = QHBoxLayout()
        outer.addLayout(content, 1)

        left = QVBoxLayout()
        right = QVBoxLayout()
        content.addLayout(left, 3)
        content.addLayout(right, 5)

        toolbar = QFrame()
        toolbar.setObjectName("Card")
        toolbar_layout = QHBoxLayout(toolbar)
        self._connect_btn = QPushButton("连接")
        self._connect_btn.setObjectName("ToolbarBtn")
        self._connect_btn.clicked.connect(self._connect_o6)
        self._settings_btn = QPushButton("设置")
        self._settings_btn.setObjectName("ToolbarBtn")
        self._settings_btn.clicked.connect(self._show_settings)
        self._macro_btn = QPushButton("宏")
        self._macro_btn.setObjectName("ToolbarBtn")
        self._macro_btn.clicked.connect(self._show_macro_dialog)
        self._open_btn = QPushButton("张开")
        self._open_btn.setObjectName("ToolbarBtn")
        self._open_btn.clicked.connect(lambda: self._on_gesture("open_hand"))
        self._stop_btn = QPushButton("停止")
        self._stop_btn.setObjectName("ToolbarBtn")
        self._stop_btn.clicked.connect(self._request_stop)
        for btn in (self._connect_btn, self._settings_btn, self._macro_btn, self._open_btn, self._stop_btn):
            toolbar_layout.addWidget(btn)
        toolbar_layout.addStretch(1)
        left.addWidget(toolbar)

        self._info_panel = InfoPanel()
        self._info_panel.set_display_options(
            self._config.ui.show_angles,
            self._config.ui.show_effort,
            self._config.ui.show_temperature,
            self._config.ui.show_fault,
        )
        self._gesture_grid = GestureGrid(self._on_gesture)
        self._action_library_panel = ActionLibraryPanel(self._on_trajectory_action)
        left.addWidget(self._info_panel)

        action_scroll = QScrollArea()
        action_scroll.setWidgetResizable(True)
        action_content = QWidget()
        action_layout = QVBoxLayout(action_content)
        action_layout.addWidget(self._gesture_grid)
        action_layout.addWidget(self._action_library_panel)
        action_layout.addStretch(1)
        action_scroll.setWidget(action_content)
        left.addWidget(action_scroll, 1)

        camera_bar = QFrame()
        camera_bar.setObjectName("Card")
        camera_bar_layout = QHBoxLayout(camera_bar)
        camera_bar_layout.addWidget(QLabel("共享摄像头"))
        self._camera_combo = QComboBox()
        self._camera_combo.setMinimumWidth(180)
        self._populate_shared_cameras()
        self._camera_combo.currentIndexChanged.connect(self._on_shared_camera_changed)
        camera_bar_layout.addWidget(self._camera_combo)
        self._mirror_check = QCheckBox("镜像翻转")
        self._mirror_check.setChecked(True)
        self._mirror_check.stateChanged.connect(self._on_shared_mirror_changed)
        camera_bar_layout.addWidget(self._mirror_check)
        self._camera_toggle_btn = QPushButton("启动摄像头")
        self._camera_toggle_btn.clicked.connect(self._toggle_shared_camera)
        camera_bar_layout.addWidget(self._camera_toggle_btn)
        self._openclaw_help_btn = QPushButton("OpenClaw 调用说明")
        self._openclaw_help_btn.clicked.connect(self._show_openclaw_help)
        camera_bar_layout.addWidget(self._openclaw_help_btn)
        self._camera_status_lbl = QLabel("状态：摄像头未启动")
        camera_bar_layout.addWidget(self._camera_status_lbl, 1)
        right.addWidget(camera_bar)

        self._camera_tabs = QTabWidget()
        self._camera_panel = CameraPanel(
            o6_service=None, info_panel=self._info_panel, start_guard=self._guard_teleop_start
        )
        self._rps_panel = RSPanel(o6_service=None, start_guard=self._guard_rps_start)
        self._camera_tabs.addTab(self._camera_panel, "摄像头跟随")
        self._camera_tabs.addTab(self._rps_panel, "猜拳互动")
        right.addWidget(self._camera_tabs, 3)

        self._camera_panel.set_shared_camera(self._camera_service, self._mirror)
        self._rps_panel.set_shared_camera(self._camera_service, self._mirror)
        self._load_action_library()
        self._init_o6()

    def _build_safety_config(self) -> SafetyConfig:
        return SafetyConfig(
            speed_protection_enabled=self._config.safety.speed_protection_enabled,
            max_step_per_frame=self._config.safety.max_step_per_frame,
            min_frame_dt_s=self._config.safety.min_frame_dt_s,
            overshoot_protection_enabled=self._config.safety.overshoot_protection_enabled,
            overshoot_tolerance=self._config.safety.overshoot_tolerance,
            current_protection_enabled=self._config.safety.current_protection_enabled,
            max_effort_or_current=self._config.safety.max_effort_or_current,
            stop_on_read_error=self._config.safety.stop_on_read_error,
            qpos_max=self._config.action_library.qpos_max,
            qpos_mapping=self._config.action_library.qpos_mapping,
            thumb_abd_mode=self._config.action_library.thumb_abd_mode,
        )

    def _action_manifest_path(self) -> Path:
        path = Path(self._config.action_library.path)
        return path if path.is_absolute() else BUNDLE_DATA_DIR / path

    def _load_action_library(self) -> bool:
        try:
            self._action_library_service = ActionLibraryService(self._action_manifest_path())
            self._trajectory_actions = self._action_library_service.load()
            self._action_library_service.validate_files()
            self._action_library_panel.set_actions_by_category(self._action_library_service.by_category())
            self._library_error = None
            return True
        except Exception as exc:
            self._library_error = str(exc)
            self._trajectory_actions = []
            self._action_library_panel.set_actions_by_category({})
            self._info_panel.set_status(f"动作库加载失败（{exc}）", ok=False)
            return False

    def _init_o6(self) -> None:
        try:
            service = O6Service(
                side=self._config.o6.side,
                interface_name=self._config.o6.interface_name,
                interface_type=self._config.o6.interface_type,
                default_speed=self._config.o6.default_speed,
                default_acceleration=self._config.o6.default_acceleration,
                default_torque=self._config.o6.default_torque,
                speed_protection_enabled=self._config.safety.speed_protection_enabled,
                # 与 safety.to_sdk_trajectory 的 +1e-6 容差保持一致，避免边界帧被误拆成两个子指令；
                # 不用 1.0 兜底，否则较小的 max_step_per_frame 会被静默放宽。
                max_sdk_step_per_command=max(
                    1e-6,
                    (self._config.safety.max_step_per_frame + 1e-6) * 100.0 / max(self._config.action_library.qpos_max, 1e-6),
                ),
                command_interval_s=self._config.safety.min_frame_dt_s,
            )
            self._o6_service = service
            library_suffix = f"；动作库加载失败（{self._library_error}）" if self._library_error else ""
            if service.connect():
                self._info_panel.set_status(f"O6 已连接{library_suffix}", ok=not self._library_error)
                self._connect_btn.setText("重连")
                self._overview_timer.start()
                self._refresh_device_overview()
            else:
                self._info_panel.set_status(f"O6 未连接（{service.connection_error or '等待上电'}）{library_suffix}", ok=False)
                self._overview_timer.start()
                self._refresh_device_overview()
            self._camera_panel._o6 = service
            self._rps_panel._o6 = service
        except Exception as exc:
            self._info_panel.set_status(f"O6 初始化失败（{exc}）", ok=False)

    def _connect_o6(self) -> None:
        if self._camera_panel._teleop is not None:
            # 跟随对象固化了旧的 O6Service 引用，重建连接前先停止
            self._camera_panel._stop_teleop()
        if self._o6_service is not None:
            self._o6_service.disconnect()
        self._o6_service = None
        self._init_o6()

    def _show_settings(self) -> None:
        dialog = SettingsDialog(self, self._config, import_callback=self._import_trajectory_from_settings, refresh_callback=self._refresh_action_library_from_settings)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        old_o6 = self._config.o6
        old_safety = self._config.safety
        old_qpos_max = self._config.action_library.qpos_max
        self._config = dialog.result_config()
        saved_ok = True
        try:
            save_app_config(RUNTIME_CONFIG_PATH, self._config)
        except OSError as exc:
            saved_ok = False
            QMessageBox.warning(self, "设置", f"配置保存失败：{exc}\n本次设置仅在当前运行期间生效。")
        self._safety_config = self._build_safety_config()
        self._trajectory_player = TrajectoryPlayer(self._safety_config)
        self._info_panel.set_display_options(
            self._config.ui.show_angles,
            self._config.ui.show_effort,
            self._config.ui.show_temperature,
            self._config.ui.show_fault,
        )
        library_ok = self._load_action_library()
        # O6Service 的速度保护/步长/帧间隔在构造时固化，相关设置变化后需要重建连接才能生效
        needs_o6_rebuild = (
            self._config.o6 != old_o6
            or self._config.safety.speed_protection_enabled != old_safety.speed_protection_enabled
            or self._config.safety.max_step_per_frame != old_safety.max_step_per_frame
            or self._config.safety.min_frame_dt_s != old_safety.min_frame_dt_s
            or self._config.action_library.qpos_max != old_qpos_max
        )
        if needs_o6_rebuild:
            self._connect_o6()
        prefix = "设置已保存" if saved_ok else "设置已应用但未保存"
        if not library_ok:
            self._info_panel.set_status(f"{prefix}，但动作库加载失败（{self._library_error}）", ok=False)
        elif needs_o6_rebuild and (self._o6_service is None or not self._o6_service.is_connected):
            reason = self._o6_service.connection_error if self._o6_service is not None else None
            self._info_panel.set_status(f"{prefix}，但 O6 未连接（{reason or '初始化失败'}）", ok=False)
        elif not saved_ok:
            self._info_panel.set_status("设置已应用，但配置文件保存失败", ok=False)
        else:
            self._info_panel.set_status("设置已保存", ok=True)

    def _refresh_action_library_from_settings(self) -> None:
        self._load_action_library()
        QMessageBox.information(self, "动作库", f"已刷新动作库，共 {len(self._trajectory_actions)} 条轨迹。")

    def _import_trajectory_from_settings(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入轨迹 CSV", str(Path.home()), "CSV 文件 (*.csv)")
        if not path:
            return
        label, ok = QInputDialog.getText(self, "导入轨迹", "动作中文名：", text=Path(path).stem)
        if not ok:
            return
        units, ok = QInputDialog.getItem(self, "轨迹单位", "选择轨迹单位：", ["dataset_qpos", "sdk_percent"], 0, False)
        if not ok:
            return
        try:
            action = import_trajectory_csv(
                Path(path),
                self._action_manifest_path(),
                label,
                units=units,
                qpos_max=self._config.action_library.qpos_max,
            )
            self._load_action_library()
            QMessageBox.information(self, "导入轨迹", f"已导入：{action['label_zh']}")
        except Exception as exc:
            QMessageBox.warning(self, "导入轨迹", f"导入失败：{exc}")

    def _show_macro_dialog(self) -> None:
        MacroDialog(self, PRESET_ACTIONS, self._trajectory_actions, self._execute_macro).exec()

    def _request_stop(self) -> None:
        self._stop_event.set()
        self._info_panel.set_current_action("停止请求")
        self._info_panel.set_status("已请求停止当前轨迹/宏", ok=False)

    def _set_action_controls_enabled(self, enabled: bool) -> None:
        self._gesture_grid._set_buttons_enabled(enabled)
        self._action_library_panel.set_loading(not enabled)
        self._macro_btn.setEnabled(enabled)
        # 执行期间禁止重连/改设置，避免 O6Service 被中途断开替换、轨迹句柄失效
        self._connect_btn.setEnabled(enabled)
        self._settings_btn.setEnabled(enabled)

    def _populate_shared_cameras(self) -> None:
        devices = _probe_cameras()
        self._camera_combo.blockSignals(True)
        self._camera_combo.clear()
        if devices:
            for dev in devices:
                self._camera_combo.addItem(dev["name"], dev["index"])
        else:
            self._camera_combo.addItem("未检测到摄像头", -1)
        self._camera_combo.blockSignals(False)

    def _on_shared_camera_changed(self, index: int) -> None:
        self._camera_index = int(self._camera_combo.currentData() or 0)
        if self._camera_service is not None and self._camera_service.is_running:
            # 旧线程未停下时不能覆盖 _camera_thread，否则旧线程失去引用仍在发帧
            if self._stop_shared_camera():
                self._start_shared_camera()

    def _on_shared_mirror_changed(self, state: int) -> None:
        self._mirror = bool(state)
        if self._camera_thread is not None:
            self._camera_thread._mirrored = self._mirror
        self._camera_panel.set_shared_camera(self._camera_service, self._mirror)
        self._rps_panel.set_shared_camera(self._camera_service, self._mirror)

    def _toggle_shared_camera(self) -> None:
        if self._camera_service is not None and self._camera_service.is_running:
            self._stop_shared_camera()
        else:
            self._start_shared_camera()

    def _start_shared_camera(self) -> bool:
        from app.services.camera_service import CameraService
        try:
            index = int(self._camera_combo.currentData())
        except (TypeError, ValueError):
            index = -1
        if index < 0:
            self._camera_status_lbl.setText("状态：未检测到可用摄像头")
            return False
        self._camera_index = index
        self._camera_service = CameraService(camera_index=self._camera_index)
        if not self._camera_service.start():
            self._camera_status_lbl.setText("状态：摄像头无法打开")
            return False
        self._camera_thread = _CameraThread(self._camera_service, mirrored=self._mirror)
        self._camera_thread.frame_ready.connect(self._on_shared_frame)
        self._camera_thread.start()
        self._camera_toggle_btn.setText("停止摄像头")
        self._camera_combo.setEnabled(False)
        detector_error = getattr(self._camera_service, "last_error", None)
        if detector_error:
            self._camera_status_lbl.setText(f"状态：摄像头运行中（识别异常：{detector_error}）")
        else:
            self._camera_status_lbl.setText("状态：摄像头运行中")
        self._camera_panel.set_shared_camera(self._camera_service, self._mirror)
        self._rps_panel.set_shared_camera(self._camera_service, self._mirror)
        return True

    def _stop_shared_camera(self) -> bool:
        if self._camera_service is not None:
            self._camera_service.stop()
        thread_stopped = True
        if self._camera_thread is not None:
            self._camera_thread.stop()
            self._camera_thread.quit()
            thread_stopped = self._camera_thread.wait(2000)
            if thread_stopped:
                self._camera_thread = None
        if not thread_stopped:
            self._camera_status_lbl.setText("状态：等待摄像头停止...")
            return False
        self._camera_toggle_btn.setText("启动摄像头")
        self._camera_combo.setEnabled(True)
        self._camera_status_lbl.setText("状态：摄像头未启动")
        self._camera_panel.set_shared_camera(None, self._mirror)
        self._rps_panel.set_shared_camera(None, self._mirror)
        self._camera_panel._on_camera_stopped()
        self._rps_panel._on_camera_stopped()
        return True

    def _on_shared_frame(self, frame, detection) -> None:
        # 猜拳页隐藏时也刷新其最新帧缓存，避免切 Tab 后 _RPSTask 反复使用旧帧
        self._rps_panel._latest_frame_detection = (frame, detection)
        current = self._camera_tabs.currentWidget()
        if current is self._rps_panel:
            self._rps_panel._on_shared_frame(frame, detection)
            return
        self._camera_panel._on_shared_frame(frame, detection)

    @staticmethod
    def _prompt_version_dir() -> Path:
        if PROMPT_VERSION_DIST_DIR.exists():
            return PROMPT_VERSION_DIST_DIR
        return PROMPT_VERSION_SOURCE_DIR

    @staticmethod
    def _render_openclaw_prompt(prompt_dir: Path) -> str:
        prompt_path = prompt_dir / "PROMPT.md"
        content = prompt_path.read_text(encoding="utf-8")
        return content.replace("__PROMPT_VERSION_DIR__", prompt_dir.resolve().as_posix())

    @classmethod
    def _openclaw_help_text(cls, prompt_dir: Path | None = None) -> str:
        resolved_dir = prompt_dir or cls._prompt_version_dir()
        rendered_prompt = cls._render_openclaw_prompt(resolved_dir)
        return (
            "OpenClaw 调用说明\n"
            "1. 确保 prompt_version 目录与应用位于同一分发目录中。\n"
            "2. 点击复制全文，把下面提示词直接发给 OpenClaw。\n"
            f"3. 当前提示词目录：{resolved_dir.resolve().as_posix()}\n\n"
            "可直接复制的提示词：\n"
            f"{rendered_prompt}"
        )

    def _show_openclaw_help(self) -> None:
        try:
            text = self._openclaw_help_text()
        except Exception as exc:
            QMessageBox.warning(self, "OpenClaw 调用说明", f"无法生成 OpenClaw 提示词。\n\n详情：{exc}")
            return
        OpenClawHelpDialog(self, text).exec()

    def _refresh_device_overview(self) -> None:
        if self._action_task is not None:
            # 轨迹/宏执行期间 O6Service 锁可能被多段插值长时间占用，跳过总览刷新避免卡 UI
            return
        if self._o6_service is None:
            self._info_panel.update_all_joints(["--"] * 6)
            return
        state = self._o6_service.get_device_state(blocking=False)
        self._info_panel.update_state(state)

    def _preset_label(self, preset_key: str) -> str:
        for label, key, _ in PRESET_ACTIONS:
            if key == preset_key:
                return label
        return preset_key

    def _teleop_is_active(self) -> bool:
        teleop = self._camera_panel._teleop
        return teleop is not None and teleop.is_running

    def _rps_is_active(self) -> bool:
        thread = self._rps_panel._thread
        return thread is not None and thread.isRunning()

    def _stop_motion_sources(self) -> None:
        """动作类控制（预设/轨迹/宏）启动前停止摄像头跟随与猜拳，保证单只手同一时间只有一个控制源。"""
        if self._teleop_is_active():
            self._camera_panel._stop_teleop()
        if self._rps_is_active():
            self._rps_panel._stop_game()

    def _guard_teleop_start(self) -> tuple[bool, str]:
        if self._action_task is not None:
            return False, "动作执行中，请等待完成后再启动跟随"
        if self._rps_is_active():
            self._rps_panel._stop_game()
        return True, ""

    def _guard_rps_start(self) -> tuple[bool, str]:
        if self._action_task is not None:
            return False, "动作执行中，请等待完成后再开始猜拳"
        if self._teleop_is_active():
            self._camera_panel._stop_teleop()
        return True, ""

    def _on_gesture(self, preset_key: str) -> None:
        if self._action_task is not None:
            return
        self._stop_motion_sources()
        self._stop_event.clear()
        self.setCursor(Qt.CursorShape.WaitCursor)
        label = self._preset_label(preset_key)
        self._info_panel.set_current_action(label)
        self._info_panel.set_status(f"执行 {label}...", ok=True)

        def do_it() -> str:
            if self._o6_service is None or not self._o6_service.is_connected:
                return "O6 未连接，无法执行动作"
            try:
                ok = self._o6_service.execute_preset(preset_key)
                return f"{label} 执行完成" if ok else f"{label} 发送失败"
            except Exception as exc:
                return f"{label} 错误：{exc}"

        self._set_action_controls_enabled(False)
        self._action_task = _ActionTask(do_it)
        self._action_task.done.connect(self._on_action_done)
        self._action_task.start()

    def _on_trajectory_action(self, action) -> None:
        if self._action_task is not None:
            return
        self._stop_motion_sources()
        self._stop_event.clear()
        self.setCursor(Qt.CursorShape.WaitCursor)
        self._info_panel.set_current_action(action.label_zh)
        self._info_panel.set_status(f"播放 {action.label_zh}...", ok=True)
        self._action_library_panel.start_progress(action.label_zh, action.frames)

        def do_it(progress_callback) -> str:
            if self._o6_service is None or not self._o6_service.is_connected:
                return "O6 未连接，无法播放轨迹"
            result = self._trajectory_player.play(
                action,
                self._o6_service,
                stop_event=self._stop_event,
                progress_callback=progress_callback,
            )
            return result.message

        self._set_action_controls_enabled(False)
        self._action_task = _ActionTask(do_it, accepts_progress=True)
        self._action_task.progress.connect(self._action_library_panel.update_progress)
        self._action_task.done.connect(self._on_action_done)
        self._action_task.start()

    def _execute_macro(self, macro: MacroService) -> None:
        if self._action_task is not None:
            QMessageBox.information(self, "宏功能", "当前已有动作在执行。")
            return
        self._stop_motion_sources()
        self._stop_event.clear()
        self.setCursor(Qt.CursorShape.WaitCursor)
        self._info_panel.set_current_action("宏执行")
        self._info_panel.set_status("宏执行中...", ok=True)

        def do_it() -> str:
            if self._o6_service is None or not self._o6_service.is_connected:
                return "O6 未连接，无法执行宏"

            def run_preset(step):
                if self._stop_event.is_set():
                    return False, "宏执行已停止"
                ok = self._o6_service.execute_preset(step.action_id)
                return ok, f"{step.label} 发送失败" if not ok else f"{step.label} 完成"

            def run_trajectory(step):
                if self._stop_event.is_set():
                    return False, "宏执行已停止"
                action = self._action_library_service.get(step.action_id)
                if action is None:
                    return False, f"宏动作缺失：{step.label}"
                result = self._trajectory_player.play(action, self._o6_service, stop_event=self._stop_event)
                return result.ok, result.message

            ok, message = macro.execute(run_preset, run_trajectory, stop_event=self._stop_event)
            return message if ok else f"宏失败：{message}"

        self._set_action_controls_enabled(False)
        self._action_task = _ActionTask(do_it)
        self._action_task.done.connect(self._on_action_done)
        self._action_task.start()

    def _on_action_done(self, result: str) -> None:
        task = self._action_task
        self._action_task = None
        if task is not None:
            task.wait(1000)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._gesture_grid.set_loading(False)
        self._action_library_panel.set_loading(False)
        self._action_library_panel.finish_progress(result)
        self._macro_btn.setEnabled(True)
        self._connect_btn.setEnabled(True)
        self._settings_btn.setEnabled(True)
        self._info_panel.set_current_action("--")
        self._info_panel.set_status(
            result,
            ok=not any(word in result for word in ("失败", "错误", "停止", "未连接", "无法", "无效", "为空", "未识别")),
        )
        self._refresh_device_overview()

    def closeEvent(self, event) -> None:
        self._overview_timer.stop()
        self._stop_event.set()
        if self._camera_panel._teleop is not None:
            self._camera_panel._stop_teleop()
        if self._rps_panel._thread is not None and self._rps_panel._thread.isRunning():
            self._rps_panel._stop_game()
        task = self._action_task
        self._action_task = None
        if task is not None and task.isRunning():
            task.wait(5000)
        if self._camera_service is not None and self._camera_service.is_running:
            self._stop_shared_camera()
        if self._o6_service is not None:
            self._o6_service.disconnect()
        super().closeEvent(event)
