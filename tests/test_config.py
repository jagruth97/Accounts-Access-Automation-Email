"""
Unit tests for Config loading and department-config loading helpers.
No network access required — everything is local file I/O against tmp_path.
"""

import json

import pytest

from tap_automation import Config, load_department_config

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


def test_config_loads_values_from_file(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"company_name": "Acme", "sender_email": "it@acme.com"}))

    config = Config(str(config_path))

    assert config.get("company_name") == "Acme"
    assert config.get("sender_email") == "it@acme.com"


def test_config_get_returns_default_for_missing_key(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({}))

    config = Config(str(config_path))

    assert config.get("does_not_exist", "fallback") == "fallback"
    assert config.get("does_not_exist") is None


def test_config_missing_file_exits(tmp_path):
    missing_path = tmp_path / "does_not_exist.json"

    with pytest.raises(SystemExit):
        Config(str(missing_path))


def test_config_invalid_json_exits(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text("{ not valid json")

    with pytest.raises(SystemExit):
        Config(str(config_path))


# ---------------------------------------------------------------------------
# load_department_config
# ---------------------------------------------------------------------------


def test_load_department_config_returns_parsed_file(tmp_path):
    dept_path = tmp_path / "department_access_config.json"
    dept_path.write_text(json.dumps({"divisions": {"Cloud": {"applications": []}}}))

    result = load_department_config(str(dept_path))

    assert "divisions" in result
    assert "Cloud" in result["divisions"]


def test_load_department_config_missing_file_returns_empty_default(tmp_path):
    missing_path = tmp_path / "does_not_exist.json"

    result = load_department_config(str(missing_path))

    assert result == {"departments": {}}
