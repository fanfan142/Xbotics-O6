from __future__ import annotations

from dataclasses import replace

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from app.models.config_models import AppConfig, O6Config, UIConfig, SafetyConfigModel, ActionLibraryConfig


class SettingsDialog(QDialog):
    def __init__(self, parent, config: AppConfig, import_callback=None, refresh_callback=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.setMinimumWidth(520)
        self._config = config

        layout = QVBoxLayout(self)
        layout.addWidget(self._section_title("设备连接"))
        conn_form = QFormLayout()
        self._side = QComboBox()
        self._side.addItems(["right", "left"])
        self._side.setCurrentText(config.o6.side)
        self._interface_name = QLineEdit(config.o6.interface_name)
        self._interface_type = QComboBox()
        self._interface_type.addItems(["pcan", "socketcan", "virtual"])
        self._interface_type.setCurrentText(config.o6.interface_type)
        conn_form.addRow("设备侧", self._side)
        conn_form.addRow("CAN 通道", self._interface_name)
        conn_form.addRow("接口类型", self._interface_type)
        layout.addLayout(conn_form)

        layout.addWidget(self._section_title("运动默认值"))
        motion_form = QFormLayout()
        self._default_speed = self._double_spin(0.0, 100.0, config.o6.default_speed, 0)
        self._default_acceleration = self._double_spin(0.0, 100.0, config.o6.default_acceleration, 0)
        self._default_torque = self._double_spin(0.0, 100.0, getattr(config.o6, "default_torque", 50), 0)
        motion_form.addRow("默认速度", self._default_speed)
        motion_form.addRow("默认加速度", self._default_acceleration)
        motion_form.addRow("默认力矩", self._default_torque)
        layout.addLayout(motion_form)

        layout.addWidget(self._section_title("保护设置"))
        safety_form = QFormLayout()
        self._speed_enabled = QCheckBox("启用速度保护")
        self._speed_enabled.setChecked(config.safety.speed_protection_enabled)
        self._max_step = self._double_spin(0.001, 1.0, config.safety.max_step_per_frame, 3)
        self._min_dt = self._double_spin(0.001, 1.0, config.safety.min_frame_dt_s, 3)
        self._overshoot_enabled = QCheckBox("启用过冲保护")
        self._overshoot_enabled.setChecked(config.safety.overshoot_protection_enabled)
        self._overshoot_tolerance = self._double_spin(0.0, 20.0, config.safety.overshoot_tolerance, 3)
        self._current_enabled = QCheckBox("启用电流/力矩保护")
        self._current_enabled.setChecked(config.safety.current_protection_enabled)
        self._current_limit = self._double_spin(0.0, 5000.0, config.safety.max_effort_or_current, 1)
        safety_form.addRow(self._speed_enabled)
        safety_form.addRow("最大 qpos 每帧步长", self._max_step)
        safety_form.addRow("最小帧间隔(s)", self._min_dt)
        safety_form.addRow(self._overshoot_enabled)
        safety_form.addRow("过冲容差", self._overshoot_tolerance)
        safety_form.addRow(self._current_enabled)
        safety_form.addRow("电流/力矩阈值", self._current_limit)
        layout.addLayout(safety_form)

        layout.addWidget(self._section_title("信息显示"))
        display_row = QHBoxLayout()
        self._show_angles = QCheckBox("角度")
        self._show_angles.setChecked(config.ui.show_angles)
        self._show_effort = QCheckBox("电流/力矩")
        self._show_effort.setChecked(config.ui.show_effort)
        self._show_temperature = QCheckBox("温度")
        self._show_temperature.setChecked(config.ui.show_temperature)
        self._show_fault = QCheckBox("故障")
        self._show_fault.setChecked(config.ui.show_fault)
        for widget in (self._show_angles, self._show_effort, self._show_temperature, self._show_fault):
            display_row.addWidget(widget)
        display_row.addStretch(1)
        layout.addLayout(display_row)

        layout.addWidget(self._section_title("轨迹库"))
        traj_form = QFormLayout()
        self._action_path = QLineEdit(config.action_library.path)
        self._qpos_max = self._double_spin(0.1, 5.0, config.action_library.qpos_max, 3)
        self._mapping = QComboBox()
        self._mapping.addItems(["invert", "direct"])
        self._mapping.setCurrentText(config.action_library.qpos_mapping)
        self._thumb_mode = QComboBox()
        self._thumb_mode.addItems(["same", "invert", "direct", "hold-open"])
        self._thumb_mode.setCurrentText(config.action_library.thumb_abd_mode)
        import_btn = QPushButton("导入轨迹")
        import_btn.clicked.connect(import_callback or (lambda: None))
        import_btn.setEnabled(import_callback is not None)
        refresh_btn = QPushButton("刷新动作库")
        refresh_btn.clicked.connect(refresh_callback or (lambda: None))
        refresh_btn.setEnabled(refresh_callback is not None)
        traj_buttons = QHBoxLayout()
        traj_buttons.addWidget(import_btn)
        traj_buttons.addWidget(refresh_btn)
        traj_buttons.addStretch(1)
        traj_form.addRow("manifest", self._action_path)
        traj_form.addRow("qpos 最大值", self._qpos_max)
        traj_form.addRow("qpos 映射", self._mapping)
        traj_form.addRow("拇指外展映射", self._thumb_mode)
        traj_form.addRow(traj_buttons)
        layout.addLayout(traj_form)

        layout.addWidget(self._section_title("语言"))
        language = QComboBox()
        language.addItems(["简体中文", "English（占位）"])
        language.setCurrentIndex(0)
        language.setEnabled(False)
        layout.addWidget(language)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _section_title(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("font-weight: 700; margin-top: 10px;")
        return label

    @staticmethod
    def _double_spin(minimum: float, maximum: float, value: float, decimals: int) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(minimum, maximum)
        spin.setDecimals(decimals)
        spin.setSingleStep(10 ** (-decimals))
        spin.setValue(float(value))
        return spin

    def result_config(self) -> AppConfig:
        return replace(
            self._config,
            o6=O6Config(
                side=self._side.currentText(),
                interface_name=self._interface_name.text().strip() or "PCAN_USBBUS1",
                interface_type=self._interface_type.currentText(),
                default_speed=int(self._default_speed.value()),
                default_acceleration=int(self._default_acceleration.value()),
                default_torque=int(self._default_torque.value()),
                timeout_ms=self._config.o6.timeout_ms,
                force_timeout_ms=self._config.o6.force_timeout_ms,
            ),
            ui=UIConfig(
                theme=self._config.ui.theme,
                window_title=self._config.ui.window_title,
                window_width=self._config.ui.window_width,
                window_height=self._config.ui.window_height,
                show_angles=self._show_angles.isChecked(),
                show_effort=self._show_effort.isChecked(),
                show_temperature=self._show_temperature.isChecked(),
                show_fault=self._show_fault.isChecked(),
            ),
            safety=SafetyConfigModel(
                speed_protection_enabled=self._speed_enabled.isChecked(),
                max_step_per_frame=self._max_step.value(),
                min_frame_dt_s=self._min_dt.value(),
                overshoot_protection_enabled=self._overshoot_enabled.isChecked(),
                overshoot_tolerance=self._overshoot_tolerance.value(),
                current_protection_enabled=self._current_enabled.isChecked(),
                max_effort_or_current=self._current_limit.value(),
                stop_on_read_error=self._config.safety.stop_on_read_error,
            ),
            action_library=ActionLibraryConfig(
                path=self._action_path.text().strip() or "runtime/action_library/manifest.json",
                qpos_max=self._qpos_max.value(),
                qpos_mapping=self._mapping.currentText(),
                thumb_abd_mode=self._thumb_mode.currentText(),
            ),
        )
