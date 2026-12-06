from __future__ import annotations

import os
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest

from config.loader import StandardConfig, load_standard
from core.checker import DocumentChecker
from core.formats import find_libreoffice
from tests.fixtures.generate_fixtures import generate_all
from tests.fixtures.generate_format_fixtures import generate_format_fixtures
from tests.fixtures.generate_pdf_fixtures import FONT_FAMILY, generate_pdf_fixtures
from utils.paths import default_standard_path


def pytest_configure(config) -> None:
    # Тесты не должны трогать настоящие шаблоны и настройки пользователя.
    os.environ["DOCX_CHECKER_DATA_DIR"] = tempfile.mkdtemp(prefix="docx_checker_test_")


@pytest.fixture(scope="session")
def standard() -> StandardConfig:
    return load_standard(default_standard_path())


@pytest.fixture(scope="session")
def checker(standard: StandardConfig) -> DocumentChecker:
    return DocumentChecker(standard)


@pytest.fixture(scope="session")
def fixture_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Все тестовые документы, сгенерированные заново во временной папке."""
    return generate_all(tmp_path_factory.mktemp("documents"))


@pytest.fixture(scope="session")
def pdf_standard(standard: StandardConfig) -> StandardConfig:
    """Требования для синтетических PDF: шрифт заменён на поставляемый с программой."""
    return replace(standard, body_text=replace(standard.body_text, font_names=(FONT_FAMILY,)))


@pytest.fixture(scope="session")
def pdf_files(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return generate_pdf_fixtures(tmp_path_factory.mktemp("pdf"))


@pytest.fixture(scope="session")
def format_files(tmp_path_factory: pytest.TempPathFactory, fixture_files: dict[str, Path]) -> dict[str, Path]:
    """Документы в других форматах. Без LibreOffice создаются только .docm/.dotx/.dotm."""
    return generate_format_fixtures(fixture_files, tmp_path_factory.mktemp("formats"))


requires_libreoffice = pytest.mark.skipif(find_libreoffice() is None, reason="LibreOffice не установлен")
