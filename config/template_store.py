"""Хранилище шаблонов требований.

Шаблон — это файл требований (JSON) того же формата, что читает load_standard.
Бывают двух видов:

* встроенные — поставляются с программой (config/templates), только чтение;
* пользовательские — создаются в программе и хранятся в папке данных
  пользователя (…/DocxChecker/templates). Их можно изменять и удалять.

Идентификатор шаблона: "builtin:<имя файла>" или "user:<имя файла>".
Активный шаблон (по которому идёт проверка) запоминается в settings.json.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from config.loader import ConfigError, StandardConfig, load_standard, parse_standard

logger = logging.getLogger(__name__)

BUILTIN_PREFIX = "builtin:"
USER_PREFIX = "user:"
_SETTINGS_FILE = "settings.json"
_ACTIVE_KEY = "active_template"


@dataclass(frozen=True)
class TemplateInfo:
    template_id: str
    name: str
    description: str
    path: Path
    builtin: bool
    is_demo: bool
    load_error: str = ""   # непустая строка — файл шаблона повреждён


class TemplateStore:
    def __init__(self, builtin_dir: Path, user_dir: Path, default_id: str | None = None) -> None:
        self.builtin_dir = Path(builtin_dir)
        self.user_dir = Path(user_dir)
        self.templates_dir = self.user_dir / "templates"
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        self._default_id = default_id

    # --- Список -----------------------------------------------------------------

    def _info(self, path: Path, builtin: bool) -> TemplateInfo:
        template_id = (BUILTIN_PREFIX if builtin else USER_PREFIX) + path.name
        try:
            config = load_standard(path)
        except ConfigError as error:
            return TemplateInfo(template_id, path.stem, "", path, builtin, False, str(error))
        return TemplateInfo(
            template_id, config.info.name, config.info.description, path, builtin, config.info.is_demo
        )

    def list_templates(self) -> list[TemplateInfo]:
        builtin = [self._info(p, True) for p in sorted(self.builtin_dir.glob("*.json"))]
        user = [self._info(p, False) for p in self.templates_dir.glob("*.json")]
        user.sort(key=lambda info: info.name.lower())
        return builtin + user

    def path_of(self, template_id: str) -> Path:
        if template_id.startswith(BUILTIN_PREFIX):
            directory, name = self.builtin_dir, template_id[len(BUILTIN_PREFIX):]
        elif template_id.startswith(USER_PREFIX):
            directory, name = self.templates_dir, template_id[len(USER_PREFIX):]
        else:
            raise ConfigError(f"Неизвестный шаблон: {template_id}")
        # Имя файла не должно выводить за пределы папки шаблонов.
        if Path(name).name != name or not name.endswith(".json"):
            raise ConfigError(f"Некорректный идентификатор шаблона: {template_id}")
        return directory / name

    @staticmethod
    def is_builtin(template_id: str) -> bool:
        return template_id.startswith(BUILTIN_PREFIX)

    def load(self, template_id: str) -> StandardConfig:
        return load_standard(self.path_of(template_id))

    # --- Изменение -----------------------------------------------------------------

    def _write(self, path: Path, data: dict[str, Any]) -> None:
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)  # атомарная замена: файл не останется наполовину записанным

    def save_user_template(self, data: dict[str, Any], template_id: str | None = None) -> str:
        """Сохранить шаблон пользователя. Без template_id — создаётся новый.

        Данные предварительно проверяются; при ошибке — ConfigError, файл не меняется.
        Возвращает идентификатор сохранённого шаблона.
        """
        if template_id is not None and self.is_builtin(template_id):
            raise ConfigError("Встроенный шаблон нельзя изменить. Сохраните изменения как новый шаблон.")
        if template_id is None:
            template_id = f"{USER_PREFIX}template_{uuid.uuid4().hex[:10]}.json"
        path = self.path_of(template_id)
        parse_standard(data, path)  # проверка до записи
        try:
            self._write(path, data)
        except OSError as error:
            raise ConfigError(f"Не удалось сохранить шаблон: {error}") from None
        return template_id

    def create_from(self, source_id: str, new_name: str) -> str:
        """Новый пользовательский шаблон — копия существующего с другим названием."""
        source_path = self.path_of(source_id)
        try:
            data = json.loads(source_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ConfigError(f"Не удалось прочитать исходный шаблон: {error}") from None
        data.setdefault("standard", {})["name"] = new_name.strip() or "Новый шаблон"
        return self.save_user_template(data)

    def delete(self, template_id: str) -> None:
        if self.is_builtin(template_id):
            raise ConfigError("Встроенный шаблон удалить нельзя.")
        path = self.path_of(template_id)
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            raise ConfigError(f"Не удалось удалить шаблон: {error}") from None
        if self.active_id() == template_id:
            self.set_active_id(None)

    # --- Активный шаблон -------------------------------------------------------------

    def _settings_path(self) -> Path:
        return self.user_dir / _SETTINGS_FILE

    def _read_settings(self) -> dict[str, Any]:
        try:
            data = json.loads(self._settings_path().read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def active_id(self) -> str | None:
        value = self._read_settings().get(_ACTIVE_KEY)
        return value if isinstance(value, str) else None

    def set_active_id(self, template_id: str | None) -> None:
        settings = self._read_settings()
        if template_id is None:
            settings.pop(_ACTIVE_KEY, None)
        else:
            settings[_ACTIVE_KEY] = template_id
        try:
            self._write(self._settings_path(), settings)
        except OSError as error:
            logger.warning("Не удалось сохранить настройки: %s", error)

    def load_active(self) -> tuple[str | None, StandardConfig | None, str]:
        """Загрузить активный шаблон: (идентификатор, настройки, текст ошибки).

        Если сохранённый активный шаблон недоступен (удалён, повреждён),
        используется шаблон по умолчанию, а причина возвращается в тексте ошибки.
        """
        candidates: list[str] = []
        stored = self.active_id()
        if stored:
            candidates.append(stored)
        if self._default_id and self._default_id not in candidates:
            candidates.append(self._default_id)
        problems: list[str] = []
        for template_id in candidates:
            try:
                return template_id, self.load(template_id), "; ".join(problems)
            except ConfigError as error:
                problems.append(str(error))
        return None, None, "; ".join(problems) or "Нет доступных шаблонов требований."
