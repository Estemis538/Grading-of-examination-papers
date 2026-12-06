"""Редактор требований шаблона.

Форма отображает StandardConfig и собирает из полей словарь в формате
файла требований. Проверку итоговых значений выполняет загрузчик
(config.loader.parse_standard) — так в редакторе и в файле действуют
одни и те же правила.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config.loader import ALIGNMENT_LABELS, ConfigError, StandardConfig, standard_to_dict
from core.rules import ALL_RULES
from core.units import format_number
from gui.widgets.decor import CapsLabel, SectionHeader

HEADING_LEVELS = (1, 2, 3)
_ALIGNMENT_SHORT = {"left": "слева", "center": "центр", "right": "справа", "justify": "ширина"}


# --- Поля ввода ---------------------------------------------------------------------


def _spin(suffix: str, maximum: float, decimals: int = 1, step: float = 0.5) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setDecimals(decimals)
    spin.setRange(0, maximum)
    spin.setSingleStep(step)
    spin.setSuffix(suffix)
    spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
    spin.setFixedWidth(110)
    return spin


class NumberListEdit(QLineEdit):
    """Список допустимых значений через «;», например «12; 14» или «1; 1,5»."""

    def __init__(self, placeholder: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setToolTip("Несколько допустимых значений перечисляются через точку с запятой: 12; 14")

    def set_values(self, values: tuple[float, ...]) -> None:
        self.setText("; ".join(format_number(v, 2) for v in values))

    def values(self, field_name: str) -> list[float]:
        parts = [p.strip() for p in self.text().split(";") if p.strip()]
        if not parts:
            raise ConfigError(f"{field_name}: укажите хотя бы одно значение")
        result = []
        for part in parts:
            try:
                value = float(part.replace(",", "."))
            except ValueError:
                raise ConfigError(f"{field_name}: «{part}» не является числом") from None
            if value <= 0:
                raise ConfigError(f"{field_name}: значение должно быть больше нуля")
            result.append(int(value) if value.is_integer() else value)
        return result


class AlignmentPicker(QWidget):
    """Выбор одного или нескольких допустимых вариантов выравнивания."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._buttons: dict[str, QPushButton] = {}
        for key, label in _ALIGNMENT_SHORT.items():
            button = QPushButton(label)
            button.setObjectName("toggleChip")
            button.setCheckable(True)
            button.setToolTip(ALIGNMENT_LABELS[key])
            button.toggled.connect(lambda _checked: self.changed.emit())
            layout.addWidget(button)
            self._buttons[key] = button
        layout.addStretch(1)

    def set_values(self, values: tuple[str, ...]) -> None:
        for key, button in self._buttons.items():
            button.setChecked(key in values)

    def values(self, field_name: str) -> list[str]:
        selected = [key for key, button in self._buttons.items() if button.isChecked()]
        if not selected:
            raise ConfigError(f"{field_name}: выберите хотя бы один вариант выравнивания")
        return selected


def _tri_state_combo(yes: str, no: str) -> QComboBox:
    combo = QComboBox()
    combo.addItem(yes, True)
    combo.addItem(no, False)
    combo.addItem("не проверять", None)
    return combo


def _set_combo_data(combo: QComboBox, value: Any) -> None:
    index = combo.findData(value)
    combo.setCurrentIndex(max(index, 0))


# --- Группы формы ---------------------------------------------------------------------


class _FormGroup(QWidget):
    """Пронумерованная группа полей: заголовок-разделитель и сетка «подпись — поле»."""

    def __init__(self, number: str, title: str, note: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(SectionHeader(number, title, note))
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnMinimumWidth(0, 170)
        self.grid.setColumnStretch(1, 1)
        layout.addLayout(self.grid)
        self._row = 0

    def add_row(self, label: str, widget: QWidget, hint: str = "") -> None:
        caption = QLabel(label)
        caption.setObjectName("formLabel")
        self.grid.addWidget(caption, self._row, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        if hint:
            box = QVBoxLayout()
            box.setSpacing(3)
            box.addWidget(widget)
            hint_label = QLabel(hint)
            hint_label.setObjectName("hintText")
            hint_label.setWordWrap(True)
            box.addWidget(hint_label)
            self.grid.addLayout(box, self._row, 1)
        elif isinstance(widget, (QLineEdit, QPlainTextEdit)) and not isinstance(widget, NumberListEdit):
            self.grid.addWidget(widget, self._row, 1)  # текстовые поля — на всю ширину
        else:
            self.grid.addWidget(widget, self._row, 1, Qt.AlignmentFlag.AlignLeft)
        self._row += 1

    def add_widget(self, widget: QWidget) -> None:
        self.grid.addWidget(widget, self._row, 0, 1, 2)
        self._row += 1


class StandardEditor(QScrollArea):
    """Форма редактирования всех параметров шаблона."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("editorScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._original: dict[str, Any] = {}
        self._loading = False
        # Значения, которых нет в форме, но которые нужно сохранить без изменений.
        self._extra_levels: dict[str, Any] = {}
        self._notice = ""
        self._version = "1.0"

        content = QWidget()
        content.setObjectName("editorContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(26, 22, 26, 26)
        layout.setSpacing(28)
        layout.addWidget(self._build_general())
        layout.addWidget(self._build_page())
        layout.addWidget(self._build_body())
        layout.addWidget(self._build_tables())
        layout.addWidget(self._build_headings())
        layout.addWidget(self._build_numbering())
        layout.addWidget(self._build_structure())
        layout.addWidget(self._build_whitespace())
        layout.addWidget(self._build_tolerances())
        layout.addWidget(self._build_rules())
        layout.addStretch(1)
        self.setWidget(content)
        self._connect_change_signals(content)

    # --- Построение групп ----------------------------------------------------------

    def _build_general(self) -> QWidget:
        group = _FormGroup("01", "Общие сведения")
        self.name_edit = QLineEdit()
        self.description_edit = QLineEdit()
        self.demo_check = QCheckBox("Значения демонстрационные (примерные)")
        self.skip_front_check = QCheckBox("Не проверять титульный лист (всё до первого заголовка)")
        group.add_row("Название шаблона", self.name_edit)
        group.add_row("Описание", self.description_edit)
        group.add_row("", self.demo_check)
        group.add_row("", self.skip_front_check)
        self.name_edit.setMinimumWidth(240)
        self.description_edit.setMinimumWidth(240)
        return group

    def _build_page(self) -> QWidget:
        group = _FormGroup("02", "Страница")
        size_row = QHBoxLayout()
        self.page_width = _spin(" мм", 1000)
        self.page_height = _spin(" мм", 1000)
        size_row.addWidget(self.page_width)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.page_height)
        size_row.addStretch(1)
        size_widget = QWidget()
        size_widget.setLayout(size_row)
        size_row.setContentsMargins(0, 0, 0, 0)
        group.add_row("Формат листа", size_widget, "A4 — 210 × 297 мм")

        self.orientation = QComboBox()
        self.orientation.addItem("книжная", "portrait")
        self.orientation.addItem("альбомная", "landscape")
        group.add_row("Ориентация", self.orientation)

        margins = QGridLayout()
        margins.setContentsMargins(0, 0, 0, 0)
        margins.setHorizontalSpacing(10)
        self.margins: dict[str, QDoubleSpinBox] = {}
        margins.setVerticalSpacing(4)
        for index, (side, label) in enumerate(
            (("left", "левое"), ("right", "правое"), ("top", "верхнее"), ("bottom", "нижнее"))
        ):
            spin = _spin(" мм", 200)
            self.margins[side] = spin
            row, column = divmod(index, 2)
            margins.addWidget(CapsLabel(label), row * 2, column)
            margins.addWidget(spin, row * 2 + 1, column)
        margins.setColumnStretch(2, 1)
        margins_widget = QWidget()
        margins_widget.setLayout(margins)
        group.add_row("Поля", margins_widget)
        return group

    def _build_body(self) -> QWidget:
        group = _FormGroup("03", "Основной текст")
        self.font_names = QLineEdit()
        self.font_names.setPlaceholderText("Times New Roman")
        self.font_names.setMinimumWidth(240)
        group.add_row("Шрифт", self.font_names, "Несколько допустимых шрифтов — через точку с запятой")
        self.body_sizes = NumberListEdit("14")
        group.add_row("Размер шрифта, pt", self.body_sizes)
        self.body_spacing = NumberListEdit("1,5")
        group.add_row("Межстрочный интервал", self.body_spacing, "Множитель: 1 — одинарный, 1,5 — полуторный")
        self.body_alignments = AlignmentPicker()
        group.add_row("Выравнивание", self.body_alignments)
        self.first_indent = _spin(" мм", 100)
        group.add_row("Отступ первой строки", self.first_indent)
        return group

    def _build_tables(self) -> QWidget:
        group = _FormGroup("04", "Текст в таблицах")
        self.tables_check = QCheckBox("Отдельные требования для текста в таблицах")
        group.add_row("", self.tables_check)
        self.table_sizes = NumberListEdit("12; 14")
        group.add_row("Размер шрифта, pt", self.table_sizes)
        self.table_spacing = NumberListEdit("1; 1,5")
        group.add_row("Межстрочный интервал", self.table_spacing)
        self.tables_check.toggled.connect(self.table_sizes.setEnabled)
        self.tables_check.toggled.connect(self.table_spacing.setEnabled)
        return group

    def _build_headings(self) -> QWidget:
        group = _FormGroup("05", "Заголовки", "уровни 1–3")
        selector = QHBoxLayout()
        selector.setContentsMargins(0, 0, 0, 0)
        selector.setSpacing(0)
        self.level_stack = QStackedWidget()
        self.level_stack.setObjectName("levelStack")
        self.level_buttons = QButtonGroup(self)
        self.level_buttons.setExclusive(True)
        self.heading_fields: dict[int, dict[str, QWidget]] = {}

        for index, level in enumerate(HEADING_LEVELS):
            button = QPushButton(f"Уровень {level}")
            button.setObjectName("toggleChip")
            button.setCheckable(True)
            self.level_buttons.addButton(button, index)
            selector.addWidget(button)

            fields: dict[str, QWidget] = {
                "enabled": QCheckBox(f"Проверять заголовки {level}-го уровня"),
                "sizes": NumberListEdit("14"),
                "bold": _tri_state_combo("да", "нет"),
                "alignments": AlignmentPicker(),
                "all_caps": QComboBox(),
                "period": QCheckBox("допускается"),
                "new_page": QCheckBox("с новой страницы"),
            }
            fields["all_caps"].addItem("обязательно", True)
            fields["all_caps"].addItem("не требуется", False)
            fields["sizes"].setFixedWidth(160)
            level_form = _FormGroup("", "", "")
            level_form.layout().itemAt(0).widget().hide()  # без собственного заголовка
            level_form.add_row("", fields["enabled"])
            level_form.add_row("Размер шрифта, pt", fields["sizes"])
            level_form.add_row("Полужирный", fields["bold"])
            level_form.add_row("Выравнивание", fields["alignments"])
            level_form.add_row("Прописные буквы", fields["all_caps"])
            level_form.add_row("Точка в конце", fields["period"])
            level_form.add_row("Начало", fields["new_page"])
            enabled = fields["enabled"]
            for key, widget in fields.items():
                if key != "enabled":
                    enabled.toggled.connect(widget.setEnabled)
            self.heading_fields[level] = fields
            self.level_stack.addWidget(level_form)

        selector.addStretch(1)
        self.level_buttons.idClicked.connect(self.level_stack.setCurrentIndex)
        self.level_buttons.button(0).setChecked(True)
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(0, 0, 0, 0)
        holder_layout.setSpacing(14)
        holder_layout.addLayout(selector)
        holder_layout.addWidget(self.level_stack)
        group.add_widget(holder)
        return group

    def _build_numbering(self) -> QWidget:
        group = _FormGroup("06", "Нумерация страниц")
        self.numbering_required = QCheckBox("Нумерация обязательна")
        group.add_row("", self.numbering_required)
        self.numbering_position = QComboBox()
        self.numbering_position.addItem("нижний колонтитул", "footer")
        self.numbering_position.addItem("верхний колонтитул", "header")
        self.numbering_position.addItem("любой колонтитул", "any")
        group.add_row("Расположение номера", self.numbering_position)
        self.numbering_alignments = AlignmentPicker()
        group.add_row("Выравнивание номера", self.numbering_alignments)
        self.title_without_number = QCheckBox("На титульном листе номер не ставится")
        group.add_row("", self.title_without_number)
        return group

    def _build_structure(self) -> QWidget:
        group = _FormGroup("07", "Обязательные разделы")
        self.sections_edit = QPlainTextEdit()
        self.sections_edit.setObjectName("sectionsEdit")
        self.sections_edit.setFixedHeight(130)
        self.sections_edit.setPlaceholderText("Введение\nЗаключение\nСписок использованных источников | Список литературы")
        group.add_row(
            "Разделы", self.sections_edit,
            "По одному разделу в строке, в нужном порядке. Допустимые варианты названия — через «|».",
        )
        self.check_order = QCheckBox("Проверять порядок разделов")
        group.add_row("", self.check_order)
        return group

    def _build_whitespace(self) -> QWidget:
        group = _FormGroup("08", "Пробелы и пустые абзацы")
        self.max_empty = QSpinBox()
        self.max_empty.setRange(0, 20)
        self.max_empty.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.max_empty.setFixedWidth(110)
        group.add_row("Пустых абзацев подряд, не более", self.max_empty)
        self.double_spaces = QCheckBox("Двойные пробелы")
        self.edge_spaces = QCheckBox("Пробелы в начале и в конце абзаца")
        self.punct_spaces = QCheckBox("Пробел перед знаком препинания")
        for check in (self.double_spaces, self.edge_spaces, self.punct_spaces):
            group.add_row("", check)
        return group

    def _build_tolerances(self) -> QWidget:
        group = _FormGroup("09", "Допуски", "погрешность, при которой значение считается верным")
        self.tol_font = _spin(" pt", 5, 1, 0.5)
        self.tol_spacing = _spin("", 1, 2, 0.01)
        self.tol_indent = _spin(" мм", 10, 1, 0.1)
        self.tol_margin = _spin(" мм", 10, 1, 0.1)
        self.tol_page = _spin(" мм", 10, 1, 0.1)
        group.add_row("Размер шрифта", self.tol_font)
        group.add_row("Межстрочный интервал", self.tol_spacing)
        group.add_row("Отступ первой строки", self.tol_indent)
        group.add_row("Поля страницы", self.tol_margin)
        group.add_row("Размер листа", self.tol_page)
        return group

    def _build_rules(self) -> QWidget:
        group = _FormGroup("10", "Правила проверки", "уровень нарушения")
        self.rule_fields: dict[str, tuple[QCheckBox, QComboBox]] = {}
        for rule_class in ALL_RULES:
            check = QCheckBox(rule_class.title)
            severity = QComboBox()
            severity.addItem("ошибка", "error")
            severity.addItem("предупреждение", "warning")
            check.toggled.connect(severity.setEnabled)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            check.setMinimumWidth(240)
            row.addWidget(check)
            row.addWidget(severity)
            row.addStretch(1)
            holder = QWidget()
            holder.setLayout(row)
            group.add_widget(holder)
            self.rule_fields[rule_class.rule_id] = (check, severity)
        return group

    # --- Отслеживание изменений --------------------------------------------------------

    def _connect_change_signals(self, root: QWidget) -> None:
        for widget in root.findChildren(QLineEdit):
            widget.textEdited.connect(self._emit_changed)
        for widget in root.findChildren(QPlainTextEdit):
            widget.textChanged.connect(self._emit_changed)
        for widget in root.findChildren(QCheckBox):
            widget.toggled.connect(self._emit_changed)
        for widget in root.findChildren(QComboBox):
            widget.currentIndexChanged.connect(self._emit_changed)
        for widget in root.findChildren(QDoubleSpinBox) + root.findChildren(QSpinBox):
            widget.valueChanged.connect(self._emit_changed)
        for widget in root.findChildren(AlignmentPicker):
            widget.changed.connect(self._emit_changed)

    def _emit_changed(self, *_args) -> None:
        if not self._loading:
            self.changed.emit()

    def is_modified(self) -> bool:
        try:
            return self.to_dict() != self._original
        except ConfigError:
            return True

    # --- Загрузка и сбор значений --------------------------------------------------------

    def load(self, config: StandardConfig) -> None:
        self._loading = True
        self._extra_levels = {}
        try:
            self._fill(config)
        finally:
            self._loading = False
        self._extra_levels = {
            level: data for level, data in standard_to_dict(config)["headings"]["levels"].items()
            if int(level) not in HEADING_LEVELS
        }
        self._original = self.to_dict()
        self.verticalScrollBar().setValue(0)

    def _fill(self, config: StandardConfig) -> None:
        self.name_edit.setText(config.info.name)
        self.description_edit.setText(config.info.description)
        self.demo_check.setChecked(config.info.is_demo)
        self.skip_front_check.setChecked(config.skip_front_matter)
        self._notice = config.info.notice
        self._version = config.info.version

        self.page_width.setValue(config.page.width_mm)
        self.page_height.setValue(config.page.height_mm)
        _set_combo_data(self.orientation, config.page.orientation)
        for side, spin in self.margins.items():
            spin.setValue(config.page.margins_mm[side])

        body = config.body_text
        self.font_names.setText("; ".join(body.font_names))
        self.body_sizes.set_values(body.font_sizes_pt)
        self.body_spacing.set_values(body.line_spacing)
        self.body_alignments.set_values(body.alignments)
        self.first_indent.setValue(body.first_line_indent_mm)

        self.tables_check.setChecked(config.table_text is not None)
        table = config.table_text
        self.table_sizes.set_values(table.font_sizes_pt if table else (12, 14))
        self.table_spacing.set_values(table.line_spacing if table else (1.0,))
        self.table_sizes.setEnabled(table is not None)
        self.table_spacing.setEnabled(table is not None)

        for level, fields in self.heading_fields.items():
            heading = config.heading_levels.get(level)
            enabled = heading is not None
            fields["enabled"].setChecked(enabled)
            fields["sizes"].set_values(heading.font_sizes_pt if heading else (14,))
            _set_combo_data(fields["bold"], heading.bold if heading else True)
            fields["alignments"].set_values(heading.alignments if heading else ("left",))
            _set_combo_data(fields["all_caps"], bool(heading.all_caps) if heading else False)
            fields["period"].setChecked(heading.trailing_period_allowed if heading else False)
            fields["new_page"].setChecked(heading.starts_on_new_page if heading else False)
            for key, widget in fields.items():
                if key != "enabled":
                    widget.setEnabled(enabled)

        numbering = config.page_numbering
        self.numbering_required.setChecked(numbering.required)
        _set_combo_data(self.numbering_position, numbering.position)
        self.numbering_alignments.set_values(numbering.alignments)
        self.title_without_number.setChecked(numbering.title_page_without_number)

        self.sections_edit.setPlainText(
            "\n".join(" | ".join(section.all_titles) for section in config.structure.required_sections)
        )
        self.check_order.setChecked(config.structure.check_order)

        ws = config.whitespace
        self.max_empty.setValue(ws.max_consecutive_empty_paragraphs)
        self.double_spaces.setChecked(ws.check_double_spaces)
        self.edge_spaces.setChecked(ws.check_leading_trailing_spaces)
        self.punct_spaces.setChecked(ws.check_space_before_punctuation)

        tol = config.tolerances
        self.tol_font.setValue(tol.font_size_pt)
        self.tol_spacing.setValue(tol.line_spacing)
        self.tol_indent.setValue(tol.indent_mm)
        self.tol_margin.setValue(tol.margin_mm)
        self.tol_page.setValue(tol.page_size_mm)

        for rule_class in ALL_RULES:
            check, severity = self.rule_fields[rule_class.rule_id]
            settings = config.rules.get(rule_class.rule_id)
            check.setChecked(settings.enabled if settings else True)
            _set_combo_data(severity, (settings.severity if settings else rule_class.default_severity).value)
            severity.setEnabled(check.isChecked())

    def to_dict(self) -> dict[str, Any]:
        """Собрать значения полей. Ошибки ввода — ConfigError с указанием поля."""
        fonts = [name.strip() for name in self.font_names.text().split(";") if name.strip()]
        if not fonts:
            raise ConfigError("Основной текст → Шрифт: укажите хотя бы один шрифт")

        levels: dict[str, Any] = dict(self._extra_levels)
        for level, fields in self.heading_fields.items():
            if not fields["enabled"].isChecked():
                continue
            prefix = f"Заголовки → уровень {level}"
            levels[str(level)] = {
                "font_sizes_pt": fields["sizes"].values(f"{prefix} → размер шрифта"),
                "bold": fields["bold"].currentData(),
                "alignments": fields["alignments"].values(f"{prefix} → выравнивание"),
                "all_caps": fields["all_caps"].currentData(),
                "trailing_period_allowed": fields["period"].isChecked(),
                "starts_on_new_page": fields["new_page"].isChecked(),
            }

        sections = []
        for line in self.sections_edit.toPlainText().splitlines():
            titles = [t.strip() for t in line.split("|") if t.strip()]
            if titles:
                sections.append({"title": titles[0], "alternatives": titles[1:]})

        data: dict[str, Any] = {
            "standard": {
                "name": self.name_edit.text().strip(),
                "description": self.description_edit.text().strip(),
                "version": self._version or "1.0",
                "is_demo": self.demo_check.isChecked(),
                "notice": self._notice if self.demo_check.isChecked() else "",
            },
            "tolerances": {
                "font_size_pt": self.tol_font.value(),
                "line_spacing": self.tol_spacing.value(),
                "indent_mm": self.tol_indent.value(),
                "margin_mm": self.tol_margin.value(),
                "page_size_mm": self.tol_page.value(),
            },
            "front_matter": {"skip_before_first_heading": self.skip_front_check.isChecked()},
            "page": {
                "width_mm": self.page_width.value(),
                "height_mm": self.page_height.value(),
                "orientation": self.orientation.currentData(),
                "margins_mm": {side: spin.value() for side, spin in self.margins.items()},
            },
            "body_text": {
                "font_names": fonts,
                "font_sizes_pt": self.body_sizes.values("Основной текст → размер шрифта"),
                "line_spacing": self.body_spacing.values("Основной текст → межстрочный интервал"),
                "alignments": self.body_alignments.values("Основной текст → выравнивание"),
                "first_line_indent_mm": self.first_indent.value(),
            },
            "headings": {"levels": levels},
            "page_numbering": {
                "required": self.numbering_required.isChecked(),
                "position": self.numbering_position.currentData(),
                "alignments": self.numbering_alignments.values("Нумерация страниц → выравнивание"),
                "title_page_without_number": self.title_without_number.isChecked(),
            },
            "whitespace": {
                "max_consecutive_empty_paragraphs": self.max_empty.value(),
                "check_double_spaces": self.double_spaces.isChecked(),
                "check_leading_trailing_spaces": self.edge_spaces.isChecked(),
                "check_space_before_punctuation": self.punct_spaces.isChecked(),
            },
            "structure": {"check_order": self.check_order.isChecked(), "required_sections": sections},
            "rules": {
                rule_id: {"enabled": check.isChecked(), "severity": severity.currentData()}
                for rule_id, (check, severity) in self.rule_fields.items()
            },
        }
        if self.tables_check.isChecked():
            data["table_text"] = {
                "font_sizes_pt": self.table_sizes.values("Текст в таблицах → размер шрифта"),
                "line_spacing": self.table_spacing.values("Текст в таблицах → межстрочный интервал"),
            }
        if not data["standard"]["name"]:
            raise ConfigError("Общие сведения → Название шаблона: укажите название")
        return data
