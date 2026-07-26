"""
Unit tests for AuditLogger in local-file mode (no Azure Blob Storage).

Azure Blob mode is skipped in CI by ensuring AzureWebJobsStorage /
AZURE_STORAGE_CONNECTION_STRING are unset, so every test here is 100% local
file I/O against tmp_path — no network calls.
"""

from datetime import datetime, timedelta, timezone

import pytest

from tap_automation import AuditLogger


@pytest.fixture(autouse=True)
def _force_local_file_mode(monkeypatch):
    """Guarantee AuditLogger falls back to local-file mode during tests."""
    monkeypatch.delenv("AzureWebJobsStorage", raising=False)
    monkeypatch.delenv("AZURE_STORAGE_CONNECTION_STRING", raising=False)


def test_audit_logger_uses_local_file_mode(tmp_path):
    log_file = tmp_path / "tap_audit.json"
    logger = AuditLogger(str(log_file))

    assert logger._use_blob is False


def test_log_operation_appends_entries(tmp_path):
    log_file = tmp_path / "tap_audit.json"
    logger = AuditLogger(str(log_file))

    logger.log_operation(
        user_id="id-1",
        user_email="user1@example.com",
        display_name="User One",
        operation="temp_password_and_email",
        status="success",
    )
    logger.log_operation(
        user_id="id-2",
        user_email="user2@example.com",
        display_name="User Two",
        operation="temp_password_and_email",
        status="failed",
        error="SMTP timeout",
    )

    assert log_file.exists()
    entries = _read_json(log_file)
    assert len(entries) == 2
    assert entries[0]["user_email"] == "user1@example.com"
    assert entries[1]["status"] == "failed"
    assert entries[1]["error"] == "SMTP timeout"


def test_check_day1_email_sent_true_when_success_entry_present(tmp_path):
    log_file = tmp_path / "tap_audit.json"
    logger = AuditLogger(str(log_file))

    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    _write_json(
        log_file,
        [
            {
                "timestamp": f"{yesterday}T07:00:00+00:00",
                "user_email": "new.hire@example.com",
                "operation": "temp_password_and_email",
                "status": "success",
            }
        ],
    )

    assert logger.check_day1_email_sent("new.hire@example.com", days_ago=1) is True


def test_check_day1_email_sent_false_when_no_matching_entry(tmp_path):
    log_file = tmp_path / "tap_audit.json"
    logger = AuditLogger(str(log_file))

    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    _write_json(
        log_file,
        [
            {
                "timestamp": f"{yesterday}T07:00:00+00:00",
                "user_email": "someone.else@example.com",
                "operation": "temp_password_and_email",
                "status": "success",
            }
        ],
    )

    assert logger.check_day1_email_sent("new.hire@example.com", days_ago=1) is False


def test_check_day1_email_sent_fails_open_when_log_missing(tmp_path):
    log_file = tmp_path / "does_not_exist.json"
    logger = AuditLogger(str(log_file))

    # Fail-open: no audit log at all should never block Day 2 processing.
    assert logger.check_day1_email_sent("anyone@example.com", days_ago=1) is True


def test_get_entries_for_date_range_filters_by_timestamp(tmp_path):
    log_file = tmp_path / "tap_audit.json"
    logger = AuditLogger(str(log_file))

    now = datetime.now(timezone.utc)
    in_range = now - timedelta(hours=1)
    out_of_range = now - timedelta(days=10)

    _write_json(
        log_file,
        [
            {"timestamp": in_range.isoformat(), "user_email": "in-range@example.com"},
            {"timestamp": out_of_range.isoformat(), "user_email": "out-of-range@example.com"},
        ],
    )

    results = logger.get_entries_for_date_range(now - timedelta(days=1), now)

    emails = [entry["user_email"] for entry in results]
    assert "in-range@example.com" in emails
    assert "out-of-range@example.com" not in emails


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _read_json(path):
    import json

    with open(path) as f:
        return json.load(f)


def _write_json(path, data):
    import json

    with open(path, "w") as f:
        json.dump(data, f)
