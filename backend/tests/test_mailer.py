"""SMTP failures: honest messages for users, a useful log, and local development that still works."""

import smtplib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services import mailer, otp


class FailingSMTP:
    """Behaves like Gmail when it drops the connection after the password (the reported failure)."""

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, **k):
        pass

    def login(self, *a):
        raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")


def _settings(env: str):
    return SimpleNamespace(smtp_configured=True, app_env=env, is_production=env == "production", smtp_from="a@b.c",
                           smtp_port=587, smtp_host="smtp.example.com", smtp_use_tls=True, smtp_username="u",
                           smtp_password="p")


def test_production_reports_a_server_problem_not_a_bad_address(monkeypatch):
    monkeypatch.setattr(mailer, "get_settings", lambda: _settings("production"))
    monkeypatch.setattr(mailer.smtplib, "SMTP", FailingSMTP)
    with pytest.raises(HTTPException) as err:
        otp._deliver("reader@example.com", "Code", "123456", None)
    assert err.value.status_code == 503 and "Check" not in err.value.detail


def test_development_keeps_working_with_the_code_in_the_log(monkeypatch):
    monkeypatch.setattr(mailer, "get_settings", lambda: _settings("development"))
    monkeypatch.setattr(mailer.smtplib, "SMTP", FailingSMTP)
    mailer.OUTBOX.clear()  # it keeps only the last 50 emails, so count from empty
    mailer.send_email("dev@example.com", "Code", "Your code is 654321")
    assert len(mailer.OUTBOX) == 1 and mailer.OUTBOX[-1]["to"] == "dev@example.com"
