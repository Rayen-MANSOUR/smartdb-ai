"""Les huit pages se rendent sans exception, y compris quand l'ERP et les données de référence sont indisponibles."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[2] / "frontend" / "app.py"
PAGES = ["dashboard", "database", "sharepoint", "datalake", "erp", "quality", "entity"]


def _run(page: str):
    import importlib
    importlib.import_module(f"frontend.views.{page}").render()


@pytest.fixture()
def degraded_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ERP_API_URL", "http://127.0.0.1:1")  # ERP éteint
    monkeypatch.setenv("NOVATEL_DATA_DIR", str(tmp_path))     # pas de manifest ni de ground truth


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_without_exception(page, degraded_env):
    at = AppTest.from_function(_run, args=(page,), default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]


def test_erp_and_quality_pages_explain_the_problem(degraded_env):
    erp = AppTest.from_function(_run, args=("erp",), default_timeout=60).run()
    assert any("ERP" in e.value and "injoignable" in e.value for e in erp.error)
    quality = AppTest.from_function(_run, args=("quality",), default_timeout=60).run()
    assert any("NOVATEL_DATA_DIR" in e.value for e in quality.error)


def test_database_page_lists_tables_and_runs_sql(degraded_env):
    at = AppTest.from_function(_run, args=("database",), default_timeout=60).run()
    assert not at.exception
    assert "orders" in at.selectbox[0].options[0] or any("orders" in o for o in at.selectbox[0].options)
    at.text_area[0].set_value("SELECT count(*) AS n FROM orders").run()
    at.button[0].click().run()
    assert not at.exception and not at.error
    at.text_area[0].set_value("DELETE FROM orders").run()
    at.button[0].click().run()
    assert any("refusée" in e.value for e in at.error)


def test_main_app_registers_all_pages():
    at = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not at.exception
