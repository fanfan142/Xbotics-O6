from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.models.action_library import ActionDefinition
from app.services.macro_service import MacroService, MacroStep


class MacroDialog(QDialog):
    def __init__(
        self,
        parent,
        preset_actions: list[tuple[str, str, bool]],
        trajectory_actions: list[ActionDefinition],
        execute_callback: Callable[[MacroService], None],
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("宏功能")
        self.setMinimumSize(760, 480)
        self._macro = MacroService()
        self._execute_callback = execute_callback

        layout = QVBoxLayout(self)
        body = QGridLayout()
        layout.addLayout(body, 1)

        body.addWidget(QLabel("动作库"), 0, 0)
        body.addWidget(QLabel("宏队列"), 0, 2)

        self._action_list = QListWidget()
        for label, key, _ in preset_actions:
            item = QListWidgetItem(f"预设 · {label}")
            item.setData(Qt.ItemDataRole.UserRole, ("preset", key, label))
            self._action_list.addItem(item)
        for action in trajectory_actions:
            item = QListWidgetItem(f"{action.category} · {action.label_zh}")
            item.setData(Qt.ItemDataRole.UserRole, ("trajectory", action.id, action.label_zh))
            self._action_list.addItem(item)
        body.addWidget(self._action_list, 1, 0)

        middle = QVBoxLayout()
        self._repeat = QSpinBox()
        self._repeat.setRange(1, 20)
        self._repeat.setValue(1)
        add_btn = QPushButton("添加 →")
        add_btn.clicked.connect(self._add_selected)
        middle.addWidget(QLabel("次数"))
        middle.addWidget(self._repeat)
        middle.addWidget(add_btn)
        middle.addStretch(1)
        body.addLayout(middle, 1, 1)

        self._queue = QListWidget()
        body.addWidget(self._queue, 1, 2)

        queue_actions = QHBoxLayout()
        for label, handler in [
            ("上移", self._move_up),
            ("下移", self._move_down),
            ("删除", self._remove),
            ("清空", self._clear),
        ]:
            btn = QPushButton(label)
            btn.clicked.connect(handler)
            queue_actions.addWidget(btn)
        queue_actions.addStretch(1)
        layout.addLayout(queue_actions)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        execute_btn = QPushButton("执行宏")
        execute_btn.clicked.connect(lambda: self._execute_callback(self._macro))
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        bottom.addWidget(execute_btn)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

    def _add_selected(self) -> None:
        item = self._action_list.currentItem()
        if item is None:
            return
        action_type, action_id, label = item.data(Qt.ItemDataRole.UserRole)
        self._macro.add_step(MacroStep(action_id=action_id, action_type=action_type, label=label, repeat=self._repeat.value()))
        self._refresh_queue()

    def _selected_queue_index(self) -> int:
        row = self._queue.currentRow()
        return row if row >= 0 else -1

    def _move_up(self) -> None:
        row = self._selected_queue_index()
        if row < 0:
            return
        self._macro.move_up(row)
        self._refresh_queue(max(0, row - 1))

    def _move_down(self) -> None:
        row = self._selected_queue_index()
        if row < 0:
            return
        self._macro.move_down(row)
        self._refresh_queue(min(len(self._macro.steps) - 1, row + 1))

    def _remove(self) -> None:
        row = self._selected_queue_index()
        if row < 0:
            return
        self._macro.remove_step(row)
        self._refresh_queue(min(len(self._macro.steps) - 1, row))

    def _clear(self) -> None:
        self._macro.clear()
        self._refresh_queue()

    def _refresh_queue(self, select_row: int | None = None) -> None:
        self._queue.clear()
        for step in self._macro.steps:
            kind = "预设" if step.action_type == "preset" else "轨迹"
            self._queue.addItem(f"{kind} · {step.label} x {step.repeat}")
        if select_row is not None and select_row >= 0:
            self._queue.setCurrentRow(select_row)
