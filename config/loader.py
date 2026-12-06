"""Загрузка и проверка файла требований к оформлению (JSON).

Каждый параметр проверяется на наличие и тип. Если файл составлен неверно,
выбрасывается ConfigError с понятным указанием на проблемный параметр,
например: «body_text.font_sizes_pt: ожидается список чисел».
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.models import Severity

ALIGNMENTS = {"left", "center", "right", "justify"}
ALIGNMENT_LABELS = {
    "left": "по левому краю",
    "center": "по центру",
    "right": "по правому краю",
    "justify": "по ширине",
}
ORIENTATIONS = {"portrait", "landscape"}
NUMBER_POSITIONS = {"footer", "header", "any"}


class ConfigError(Exception):
    """Ошибка в файле требований к оформлению."""


# --- Структуры настроек ---------------------------------------------------


@dataclass(frozen=True)
class StandardInfo:
    name: str
    version: str
    is_demo: bool
    notice: str
    description: str = ""


@dataclass(frozen=True)
class Tolerances:
    font_size_pt: float
    line_spacing: float
    indent_mm: float
    margin_mm: float
    page_size_mm: float


@dataclass(frozen=True)
class PageSettings:
    width_mm: float
    height_mm: float
    orientation: str
    margins_mm: dict[str, float]


@dataclass(frozen=True)
class BodyTextSettings:
    font_names: tuple[str, ...]
    font_sizes_pt: tuple[float, ...]
    line_spacing: tuple[float, ...]
    alignments: tuple[str, ...]
    first_line_indent_mm: float


@dataclass(frozen=True)
class TableTextSettings:
    font_sizes_pt: tuple[float, ...]
    line_spacing: tuple[float, ...]


@dataclass(frozen=True)
class HeadingLevelSettings:
    font_sizes_pt: tuple[float, ...]
    bold: bool | None
    alignments: tuple[str, ...]
    all_caps: bool | None
    trailing_period_allowed: bool
    starts_on_new_page: bool


@dataclass(frozen=True)
class PageNumberingSettings:
    required: bool
    position: str
    alignments: tuple[str, ...]
    title_page_without_number: bool


@dataclass(frozen=True)
class WhitespaceSettings:
    max_consecutive_empty_paragraphs: int
    check_double_spaces: bool
    check_leading_trailing_spaces: bool
    check_space_before_punctuation: bool


@dataclass(frozen=True)
class RequiredSection:
    title: str
    alternatives: tuple[str, ...]

    @property
    def all_titles(self) -> tuple[str, ...]:
        return (self.title, *self.alternatives)


@dataclass(frozen=True)
class StructureSettings:
    check_order: bool
    required_sections: tuple[RequiredSection, ...]


@dataclass(frozen=True)
class RuleSettings:
    enabled: bool
    severity: Severity


@dataclass(frozen=True)
class StandardConfig:
    source_path: Path
    info: StandardInfo
    tolerances: Tolerances
    skip_front_matter: bool
    page: PageSettings
    body_text: BodyTextSettings
    table_text: TableTextSettings | None
    heading_levels: dict[int, HeadingLevelSettings]
    page_numbering: PageNumberingSettings
    whitespace: WhitespaceSettings
    structure: StructureSettings
    rules: dict[str, RuleSettings] = field(default_factory=dict)


# --- Чтение с проверкой типов ---------------------------------------------


class _Section:
    """Обёртка над частью JSON, которая помнит свой путь для сообщений."""

    def __init__(self, data: Any, path: str) -> None:
        if not isinstance(data, dict):
            raise ConfigError(f"{path or 'корень файла'}: ожидается объект {{...}}")
        self._data = data
        self._path = path

    def _full(self, key: str) -> str:
        return f"{self._path}.{key}" if self._path else key

    def has(self, key: str) -> bool:
        return key in self._data

    def _get(self, key: str) -> Any:
        if key not in self._data:
            raise ConfigError(f"{self._full(key)}: обязательный параметр отсутствует")
        return self._data[key]

    def list_of_sections(self, key: str) -> list[_Section]:
        value = self._get(key)
        if not isinstance(value, list):
            raise ConfigError(f"{self._full(key)}: ожидается список")
        return [_Section(item, f"{self._full(key)}[{i}]") for i, item in enumerate(value)]

    def section(self, key: str) -> _Section:
        return _Section(self._get(key), self._full(key))

    def text(self, key: str, default: str | None = None) -> str:
        # Для необязательного параметра (с default) пустое значение равносильно отсутствию.
        if default is not None and (key not in self._data or self._data[key] in ("", None)):
            return default
        value = self._get(key)
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{self._full(key)}: ожидается непустая строка")
        return value.strip()

    def boolean(self, key: str, default: bool | None = None) -> bool:
        if default is not None and key not in self._data:
            return default
        value = self._get(key)
        if not isinstance(value, bool):
            raise ConfigError(f"{self._full(key)}: ожидается true или false")
        return value

    def optional_boolean(self, key: str) -> bool | None:
        """true/false — требование задано; null или отсутствие — не проверять."""
        value = self._data.get(key)
        if value is not None and not isinstance(value, bool):
            raise ConfigError(f"{self._full(key)}: ожидается true, false или null")
        return value

    def number(self, key: str, minimum: float = 0.0) -> float:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConfigError(f"{self._full(key)}: ожидается число")
        if value < minimum:
            raise ConfigError(f"{self._full(key)}: значение должно быть не меньше {minimum}")
        return float(value)

    def integer(self, key: str, minimum: int = 0) -> int:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{self._full(key)}: ожидается целое число")
        if value < minimum:
            raise ConfigError(f"{self._full(key)}: значение должно быть не меньше {minimum}")
        return value

    def numbers(self, key: str) -> tuple[float, ...]:
        value = self._get(key)
        if (
            not isinstance(value, list)
            or not value
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 for v in value)
        ):
            raise ConfigError(f"{self._full(key)}: ожидается непустой список положительных чисел")
        return tuple(float(v) for v in value)

    def texts(self, key: str, allow_empty: bool = False) -> tuple[str, ...]:
        value = self._get(key)
        if not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value):
            raise ConfigError(f"{self._full(key)}: ожидается список строк")
        if not value and not allow_empty:
            raise ConfigError(f"{self._full(key)}: список не должен быть пустым")
        return tuple(v.strip() for v in value)

    def choices(self, key: str, allowed: set[str]) -> tuple[str, ...]:
        values = self.texts(key)
        for v in values:
            if v not in allowed:
                raise ConfigError(
                    f"{self._full(key)}: недопустимое значение «{v}», возможны: {', '.join(sorted(allowed))}"
                )
        return values

    def choice(self, key: str, allowed: set[str]) -> str:
        value = self.text(key)
        if value not in allowed:
            raise ConfigError(
                f"{self._full(key)}: недопустимое значение «{value}», возможны: {', '.join(sorted(allowed))}"
            )
        return value

    def items(self) -> list[tuple[str, Any]]:
        return list(self._data.items())


# --- Разбор отдельных разделов --------------------------------------------


def _parse_heading_levels(section: _Section) -> dict[int, HeadingLevelSettings]:
    levels: dict[int, HeadingLevelSettings] = {}
    levels_section = section.section("levels")
    for key, _ in levels_section.items():
        if not key.isdigit() or not 1 <= int(key) <= 9:
            raise ConfigError(f"headings.levels.{key}: уровень заголовка должен быть числом от 1 до 9")
        level = levels_section.section(key)
        levels[int(key)] = HeadingLevelSettings(
            font_sizes_pt=level.numbers("font_sizes_pt"),
            bold=level.optional_boolean("bold"),
            alignments=level.choices("alignments", ALIGNMENTS),
            all_caps=level.optional_boolean("all_caps"),
            trailing_period_allowed=level.boolean("trailing_period_allowed", default=True),
            starts_on_new_page=level.boolean("starts_on_new_page", default=False),
        )
    return levels


def _parse_rules(section: _Section) -> dict[str, RuleSettings]:
    rules: dict[str, RuleSettings] = {}
    for rule_id, _ in section.items():
        rule = section.section(rule_id)
        severity_text = rule.choice("severity", {"error", "warning"})
        rules[rule_id] = RuleSettings(
            enabled=rule.boolean("enabled"),
            severity=Severity(severity_text),
        )
    return rules


def parse_standard(data: Any, source_path: Path) -> StandardConfig:
    """Проверить и разобрать требования, уже прочитанные из JSON (например, из редактора)."""
    return _parse(data, source_path)


def _parse(data: Any, source_path: Path) -> StandardConfig:
    root = _Section(data, "")

    standard = root.section("standard")
    info = StandardInfo(
        name=standard.text("name"),
        version=standard.text("version", default="—"),
        is_demo=standard.boolean("is_demo"),
        notice=standard.text("notice", default=""),
        description=standard.text("description", default=""),
    )

    tol = root.section("tolerances")
    tolerances = Tolerances(
        font_size_pt=tol.number("font_size_pt"),
        line_spacing=tol.number("line_spacing"),
        indent_mm=tol.number("indent_mm"),
        margin_mm=tol.number("margin_mm"),
        page_size_mm=tol.number("page_size_mm"),
    )

    skip_front_matter = False
    if root.has("front_matter"):
        skip_front_matter = root.section("front_matter").boolean("skip_before_first_heading")

    page = root.section("page")
    margins = page.section("margins_mm")
    page_settings = PageSettings(
        width_mm=page.number("width_mm", minimum=1),
        height_mm=page.number("height_mm", minimum=1),
        orientation=page.choice("orientation", ORIENTATIONS),
        margins_mm={side: margins.number(side) for side in ("left", "right", "top", "bottom")},
    )

    body = root.section("body_text")
    body_settings = BodyTextSettings(
        font_names=body.texts("font_names"),
        font_sizes_pt=body.numbers("font_sizes_pt"),
        line_spacing=body.numbers("line_spacing"),
        alignments=body.choices("alignments", ALIGNMENTS),
        first_line_indent_mm=body.number("first_line_indent_mm"),
    )

    table_settings = None
    if root.has("table_text"):
        table = root.section("table_text")
        table_settings = TableTextSettings(
            font_sizes_pt=table.numbers("font_sizes_pt"),
            line_spacing=table.numbers("line_spacing"),
        )

    heading_levels = _parse_heading_levels(root.section("headings"))

    numbering = root.section("page_numbering")
    numbering_settings = PageNumberingSettings(
        required=numbering.boolean("required"),
        position=numbering.choice("position", NUMBER_POSITIONS),
        alignments=numbering.choices("alignments", ALIGNMENTS),
        title_page_without_number=numbering.boolean("title_page_without_number"),
    )

    ws = root.section("whitespace")
    whitespace_settings = WhitespaceSettings(
        max_consecutive_empty_paragraphs=ws.integer("max_consecutive_empty_paragraphs"),
        check_double_spaces=ws.boolean("check_double_spaces"),
        check_leading_trailing_spaces=ws.boolean("check_leading_trailing_spaces"),
        check_space_before_punctuation=ws.boolean("check_space_before_punctuation"),
    )

    structure = root.section("structure")
    required_sections = [
        RequiredSection(
            title=item.text("title"),
            alternatives=item.texts("alternatives", allow_empty=True) if item.has("alternatives") else (),
        )
        for item in structure.list_of_sections("required_sections")
    ]
    structure_settings = StructureSettings(
        check_order=structure.boolean("check_order"),
        required_sections=tuple(required_sections),
    )

    rules = _parse_rules(root.section("rules")) if root.has("rules") else {}

    return StandardConfig(
        source_path=source_path,
        info=info,
        tolerances=tolerances,
        skip_front_matter=skip_front_matter,
        page=page_settings,
        body_text=body_settings,
        table_text=table_settings,
        heading_levels=heading_levels,
        page_numbering=numbering_settings,
        whitespace=whitespace_settings,
        structure=structure_settings,
        rules=rules,
    )


def load_standard(path: str | Path) -> StandardConfig:
    """Прочитать файл требований. Все проблемы — в виде ConfigError."""
    path = Path(path)
    try:
        raw_text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"Файл требований не найден: {path}") from None
    except OSError as error:
        raise ConfigError(f"Не удалось прочитать файл требований {path}: {error}") from None

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as error:
        raise ConfigError(
            f"Файл требований {path.name} содержит ошибку JSON "
            f"(строка {error.lineno}, позиция {error.colno}): {error.msg}"
        ) from None

    return _parse(data, path)


def standard_to_dict(config: StandardConfig) -> dict[str, Any]:
    """Обратное преобразование: настройки → структура JSON того же формата, что читает load_standard."""

    def numbers(values: tuple[float, ...]) -> list[float | int]:
        return [int(v) if float(v).is_integer() else v for v in values]

    data: dict[str, Any] = {
        "standard": {
            "name": config.info.name,
            "description": config.info.description,
            "version": config.info.version,
            "is_demo": config.info.is_demo,
            "notice": config.info.notice,
        },
        "tolerances": {
            "font_size_pt": config.tolerances.font_size_pt,
            "line_spacing": config.tolerances.line_spacing,
            "indent_mm": config.tolerances.indent_mm,
            "margin_mm": config.tolerances.margin_mm,
            "page_size_mm": config.tolerances.page_size_mm,
        },
        "front_matter": {"skip_before_first_heading": config.skip_front_matter},
        "page": {
            "width_mm": config.page.width_mm,
            "height_mm": config.page.height_mm,
            "orientation": config.page.orientation,
            "margins_mm": dict(config.page.margins_mm),
        },
        "body_text": {
            "font_names": list(config.body_text.font_names),
            "font_sizes_pt": numbers(config.body_text.font_sizes_pt),
            "line_spacing": numbers(config.body_text.line_spacing),
            "alignments": list(config.body_text.alignments),
            "first_line_indent_mm": config.body_text.first_line_indent_mm,
        },
        "headings": {
            "levels": {
                str(level): {
                    "font_sizes_pt": numbers(h.font_sizes_pt),
                    "bold": h.bold,
                    "alignments": list(h.alignments),
                    "all_caps": h.all_caps,
                    "trailing_period_allowed": h.trailing_period_allowed,
                    "starts_on_new_page": h.starts_on_new_page,
                }
                for level, h in sorted(config.heading_levels.items())
            }
        },
        "page_numbering": {
            "required": config.page_numbering.required,
            "position": config.page_numbering.position,
            "alignments": list(config.page_numbering.alignments),
            "title_page_without_number": config.page_numbering.title_page_without_number,
        },
        "whitespace": {
            "max_consecutive_empty_paragraphs": config.whitespace.max_consecutive_empty_paragraphs,
            "check_double_spaces": config.whitespace.check_double_spaces,
            "check_leading_trailing_spaces": config.whitespace.check_leading_trailing_spaces,
            "check_space_before_punctuation": config.whitespace.check_space_before_punctuation,
        },
        "structure": {
            "check_order": config.structure.check_order,
            "required_sections": [
                {"title": s.title, "alternatives": list(s.alternatives)} for s in config.structure.required_sections
            ],
        },
        "rules": {
            rule_id: {"enabled": r.enabled, "severity": r.severity.value} for rule_id, r in config.rules.items()
        },
    }
    if config.table_text is not None:
        data["table_text"] = {
            "font_sizes_pt": numbers(config.table_text.font_sizes_pt),
            "line_spacing": numbers(config.table_text.line_spacing),
        }
    return data
