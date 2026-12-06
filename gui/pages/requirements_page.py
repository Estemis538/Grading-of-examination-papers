"""Страница «Требования»: шаблоны требований и их редактирование.

Слева — список шаблонов (встроенные и свои). Нажатие на шаблон делает
его активным: требования сразу применяются к проверке. Справа — параметры
активного шаблона. Встроенные шаблоны защищены от изменения: правки
можно сохранить как новый шаблон.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from config.loader import ConfigError, StandardConfig
from config.template_store import TemplateInfo, TemplateStore
from gui import theme
from gui.widgets.decor import CapsLabel, GeometricMark, SectionHeader, StatusIndicator, ThinRule
from gui.widgets.standard_editor import StandardEditor
from gui.widgets.template_list import TemplateList


class RequirementsPage(QWidget):
    # Активный шаблон изменился (выбран другой или сохранены правки): (настройки, сведения о шаблоне).
    standard_changed = Signal(object, object)
    status_message = Signal(str)

    def __init__(self, store: TemplateStore, active_id: str | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("page")
        self.store = store
        self.active_id = active_id
        self._active_config: StandardConfig | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 28, 40, 24)
        layout.setSpacing(0)
        layout.addLayout(self._build_header())
        layout.addSpacing(16)
        layout.addWidget(ThinRule())
        layout.addSpacing(18)

        columns = QHBoxLayout()
        columns.setSpacing(28)
        columns.addLayout(self._build_templates_column(), stretch=0)
        columns.addLayout(self._build_editor_column(), stretch=1)
        layout.addLayout(columns, stretch=1)

        self.reload_templates()
        if active_id:
            self._show_template(active_id)

    # --- Построение интерфейса ------------------------------------------------------

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(6)
        kicker = CapsLabel("Раздел 02 — Требования", muted=False)
        kicker.setObjectName("kicker")
        title = QLabel("Шаблоны требований")
        title.setObjectName("pageTitle")
        title.setFont(theme.serif(34))
        subtitle = QLabel(
            "Выберите шаблон под тип работы — его требования сразу применятся к проверке. "
            "Встроенные шаблоны можно взять за основу и сохранить как собственные."
        )
        subtitle.setObjectName("subtitle")
        subtitle.setWordWrap(True)
        for widget in (kicker, title, subtitle):
            left.addWidget(widget)
        header.addLayout(left, stretch=1)
        header.addWidget(GeometricMark(QSize(120, 76)), alignment=Qt.AlignmentFlag.AlignBottom)
        return header

    def _build_templates_column(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(10)
        column.addWidget(SectionHeader("01", "Шаблоны"))

        self.template_list = TemplateList()
        self.template_list.template_clicked.connect(self.activate_template)
        scroll = QScrollArea()
        scroll.setObjectName("plainScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.template_list)
        scroll.setFixedWidth(340)
        column.addWidget(scroll, stretch=1)

        self.create_button = QPushButton("Создать шаблон…")
        self.create_button.setObjectName("secondaryButton")
        self.create_button.setToolTip("Новый шаблон на основе активного")
        self.create_button.clicked.connect(self.create_template)
        self.delete_button = QPushButton("Удалить")
        self.delete_button.setObjectName("dangerButton")
        self.delete_button.clicked.connect(self.delete_template)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.create_button, stretch=1)
        buttons.addWidget(self.delete_button)
        column.addLayout(buttons)

        folder_button = QPushButton("Открыть папку своих шаблонов")
        folder_button.setObjectName("linkButton")
        folder_button.setCursor(Qt.CursorShape.PointingHandCursor)
        folder_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.templates_dir)))
        )
        column.addWidget(folder_button, alignment=Qt.AlignmentFlag.AlignLeft)
        return column

    def _build_editor_column(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(10)
        self.editor_header = SectionHeader("02", "Параметры шаблона")
        column.addWidget(self.editor_header)

        panel = QFrame()
        panel.setObjectName("panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(0)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(26, 18, 26, 14)
        self.template_title = QLabel()
        self.template_title.setFont(theme.serif(24, QFont.Weight.Normal))
        self.template_kind = CapsLabel("")
        title_row.addWidget(self.template_title, stretch=1)
        title_row.addWidget(self.template_kind, alignment=Qt.AlignmentFlag.AlignBottom)
        panel_layout.addLayout(title_row)
        panel_layout.addWidget(ThinRule())

        self.editor = StandardEditor()
        self.editor.changed.connect(self._on_editor_changed)
        panel_layout.addWidget(self.editor, stretch=1)

        panel_layout.addWidget(ThinRule())
        footer = QVBoxLayout()
        footer.setContentsMargins(26, 12, 20, 14)
        footer.setSpacing(10)
        self.edit_status = StatusIndicator()
        footer.addWidget(self.edit_status)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.revert_button = QPushButton("Отменить изменения")
        self.revert_button.setObjectName("linkButton")
        self.revert_button.clicked.connect(self.revert_changes)
        self.save_as_button = QPushButton("Сохранить как новый…")
        self.save_as_button.setObjectName("secondaryButton")
        self.save_as_button.clicked.connect(self.save_as_new)
        self.save_button = QPushButton("Сохранить")
        self.save_button.setObjectName("primaryButton")
        self.save_button.clicked.connect(self.save_changes)
        actions.addWidget(self.revert_button)
        actions.addStretch(1)
        actions.addWidget(self.save_as_button)
        actions.addWidget(self.save_button)
        footer.addLayout(actions)
        panel_layout.addLayout(footer)

        column.addWidget(panel, stretch=1)
        return column

    # --- Список шаблонов ------------------------------------------------------------

    def reload_templates(self) -> None:
        self.templates = self.store.list_templates()
        self.template_list.set_templates(self.templates, self.active_id)

    def _info(self, template_id: str | None) -> TemplateInfo | None:
        return next((t for t in self.templates if t.template_id == template_id), None)

    def _confirm_discard(self) -> bool:
        """Спросить, что делать с несохранёнными изменениями. False — действие отменено."""
        if not self.editor.is_modified():
            return True
        info = self._info(self.active_id)
        buttons = QMessageBox.StandardButton
        if info and not info.builtin:
            answer = QMessageBox.question(
                self, "Несохранённые изменения",
                f"В шаблоне «{info.name}» есть несохранённые изменения. Сохранить их?",
                buttons.Save | buttons.Discard | buttons.Cancel,
            )
            if answer == buttons.Save:
                return self.save_changes()
        else:
            answer = QMessageBox.question(
                self, "Несохранённые изменения",
                "Изменения во встроенном шаблоне не сохранены и будут потеряны. Продолжить?",
                buttons.Discard | buttons.Cancel,
            )
        return answer == buttons.Discard

    def activate_template(self, template_id: str) -> None:
        """Сделать шаблон активным и применить его требования к проверке."""
        if template_id == self.active_id and not self.editor.is_modified():
            return
        if template_id != self.active_id and not self._confirm_discard():
            return
        try:
            config = self.store.load(template_id)
        except ConfigError as error:
            QMessageBox.warning(self, "Шаблон не загружен", f"Не удалось открыть шаблон:\n\n{error}")
            return
        self.active_id = template_id
        self.store.set_active_id(template_id)
        self.reload_templates()
        self._show_loaded(config)
        self.standard_changed.emit(config, self._info(template_id))
        self.status_message.emit(f"Применён шаблон «{config.info.name}»")

    def _show_template(self, template_id: str) -> None:
        try:
            self._show_loaded(self.store.load(template_id))
        except ConfigError as error:
            self._set_edit_status(str(error), "error")

    def _show_loaded(self, config: StandardConfig) -> None:
        self._active_config = config
        info = self._info(self.active_id)
        builtin = bool(info and info.builtin)
        self.template_title.setText(config.info.name)
        self.template_kind.setText("Встроенный шаблон · только чтение" if builtin else "Свой шаблон")
        self.editor.load(config)
        self.delete_button.setEnabled(not builtin)
        self._update_edit_state()

    # --- Редактирование ----------------------------------------------------------------

    def _set_edit_status(self, text: str, kind: str) -> None:
        self.edit_status.set_status(text, kind)

    def _on_editor_changed(self) -> None:
        self._update_edit_state()

    def _update_edit_state(self) -> None:
        info = self._info(self.active_id)
        builtin = bool(info and info.builtin)
        modified = self.editor.is_modified()
        self.save_button.setEnabled(modified and not builtin)
        self.revert_button.setEnabled(modified)
        if builtin and modified:
            self._set_edit_status("Встроенный шаблон не изменяется — сохраните правки как новый шаблон", "warning")
        elif builtin:
            self._set_edit_status("Встроенный шаблон: правки можно сохранить как новый", "neutral")
        elif modified:
            self._set_edit_status("Есть несохранённые изменения", "warning")
        else:
            self._set_edit_status("Изменения сохранены", "success")

    def _collect(self) -> dict | None:
        try:
            return self.editor.to_dict()
        except ConfigError as error:
            self._set_edit_status(str(error), "error")
            QMessageBox.warning(self, "Проверьте значения", str(error))
            return None

    def save_changes(self) -> bool:
        if self.active_id is None or self.store.is_builtin(self.active_id):
            return False
        data = self._collect()
        if data is None:
            return False
        try:
            self.store.save_user_template(data, self.active_id)
            config = self.store.load(self.active_id)
        except ConfigError as error:
            self._set_edit_status(str(error), "error")
            QMessageBox.warning(self, "Шаблон не сохранён", str(error))
            return False
        self.reload_templates()
        self._show_loaded(config)
        self.standard_changed.emit(config, self._info(self.active_id))
        self.status_message.emit(f"Шаблон «{config.info.name}» сохранён и применён")
        return True

    def _ask_name(self, title: str, default: str) -> str | None:
        name, ok = QInputDialog.getText(self, title, "Название шаблона:", QLineEdit.EchoMode.Normal, default)
        name = name.strip()
        return name if ok and name else None

    def save_as_new(self) -> None:
        data = self._collect()
        if data is None:
            return
        name = self._ask_name("Сохранить как новый шаблон", f"{data['standard']['name']} (копия)")
        if name is None:
            return
        data["standard"]["name"] = name
        self._save_new(data)

    def create_template(self) -> None:
        if self.active_id is None:
            return
        if not self._confirm_discard():
            return
        base = self._info(self.active_id)
        name = self._ask_name("Новый шаблон", f"Мой шаблон — {base.name if base else 'новый'}")
        if name is None:
            return
        try:
            template_id = self.store.create_from(self.active_id, name)
        except ConfigError as error:
            QMessageBox.warning(self, "Шаблон не создан", str(error))
            return
        if self._active_config is not None:
            self.editor.load(self._active_config)  # правки уже учтены выше — сбросить перед переключением
        self.activate_template(template_id)

    def _save_new(self, data: dict) -> None:
        try:
            template_id = self.store.save_user_template(data)
        except ConfigError as error:
            QMessageBox.warning(self, "Шаблон не сохранён", str(error))
            return
        if self._active_config is not None:
            self.editor.load(self._active_config)  # исходный шаблон остаётся без изменений
        self.activate_template(template_id)

    def revert_changes(self) -> None:
        if self._active_config is not None:
            self.editor.load(self._active_config)
            self._update_edit_state()

    def delete_template(self) -> None:
        info = self._info(self.active_id)
        if info is None or info.builtin:
            return
        answer = QMessageBox.question(
            self, "Удалить шаблон", f"Удалить шаблон «{info.name}»? Это действие нельзя отменить.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.delete(info.template_id)
        except ConfigError as error:
            QMessageBox.warning(self, "Шаблон не удалён", str(error))
            return
        active_id, config, _ = self.store.load_active()
        self.active_id = None
        if active_id and config:
            self.editor.load(config)  # чтобы не спрашивать о несохранённых правках удалённого шаблона
            self.activate_template(active_id)
        self.status_message.emit(f"Шаблон «{info.name}» удалён")

    def active_info(self) -> TemplateInfo | None:
        return self._info(self.active_id)

    def has_unsaved_changes(self) -> bool:
        return self.editor.is_modified()
