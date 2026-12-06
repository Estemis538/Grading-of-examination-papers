"""Шаблоны требований: встроенные, пользовательские, активный шаблон."""

from __future__ import annotations

import json

import pytest

from config.loader import ConfigError, load_standard, parse_standard, standard_to_dict
from config.template_store import TemplateStore
from utils.paths import builtin_templates_dir, default_standard_path

DEFAULT_ID = "builtin:01_coursework.json"


@pytest.fixture
def store(tmp_path):
    return TemplateStore(builtin_templates_dir(), tmp_path, default_id=DEFAULT_ID)


def test_all_builtin_templates_are_valid_and_marked_demo():
    paths = sorted(builtin_templates_dir().glob("*.json"))
    assert len(paths) == 5
    names = set()
    for path in paths:
        config = load_standard(path)
        assert config.info.is_demo, path.name
        assert config.info.description
        names.add(config.info.name)
    assert {"Курсовая работа", "Дипломная работа", "Отчёт о практике", "Реферат"} <= names


def test_serializer_round_trip():
    original = load_standard(default_standard_path())
    data = standard_to_dict(original)
    json.dumps(data, ensure_ascii=False)  # сериализуемо в JSON
    restored = parse_standard(data, original.source_path)
    assert restored == original


def test_store_lists_builtin_then_user(store):
    store.create_from(DEFAULT_ID, "Мой шаблон")
    templates = store.list_templates()
    assert [t.builtin for t in templates] == [True] * 5 + [False]
    assert templates[-1].name == "Мой шаблон"


def test_create_edit_delete_user_template(store):
    template_id = store.create_from("builtin:02_thesis.json", "Диплом кафедры")
    data = standard_to_dict(store.load(template_id))
    data["body_text"]["font_sizes_pt"] = [13]
    store.save_user_template(data, template_id)
    assert store.load(template_id).body_text.font_sizes_pt == (13.0,)
    store.delete(template_id)
    assert all(t.template_id != template_id for t in store.list_templates())


def test_builtin_templates_are_read_only(store):
    data = standard_to_dict(store.load(DEFAULT_ID))
    with pytest.raises(ConfigError):
        store.save_user_template(data, DEFAULT_ID)
    with pytest.raises(ConfigError):
        store.delete(DEFAULT_ID)


def test_invalid_template_is_not_saved(store):
    data = standard_to_dict(store.load(DEFAULT_ID))
    data["page"]["margins_mm"]["left"] = "много"
    with pytest.raises(ConfigError, match="margins_mm.left"):
        store.save_user_template(data)
    assert len(store.list_templates()) == 5


def test_active_template_is_remembered_and_falls_back(store):
    template_id = store.create_from(DEFAULT_ID, "Активный")
    store.set_active_id(template_id)
    active_id, config, error = store.load_active()
    assert active_id == template_id and config.info.name == "Активный" and not error

    store.delete(template_id)
    active_id, config, _ = store.load_active()
    assert active_id == DEFAULT_ID
    assert config is not None


def test_broken_active_template_falls_back_with_message(store):
    template_id = store.create_from(DEFAULT_ID, "Сломанный")
    store.set_active_id(template_id)
    store.path_of(template_id).write_text("{ не json", encoding="utf-8")
    active_id, config, error = store.load_active()
    assert active_id == DEFAULT_ID and config is not None
    assert "JSON" in error


def test_template_id_cannot_escape_folder(store):
    with pytest.raises(ConfigError):
        store.path_of("user:../../etc/passwd.json")
