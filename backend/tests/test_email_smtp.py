"""Unit tests for SMTP transport paths in app.services.email."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.services import email as email_service


def _smtp_settings(port: int = 587, username: str = "user", password: str = "pass"):
    return SimpleNamespace(
        email_from="noreply@resq.in",
        smtp_host="smtp.example.in",
        smtp_port=port,
        smtp_username=username,
        smtp_password=password,
        frontend_url="https://resq.in",
        invitation_token_hours=24,
    )


def test_send_email_smtp_starttls_with_auth_and_html(monkeypatch):
    email_service.clear_outbox()
    monkeypatch.setattr(email_service, "get_settings", lambda: _smtp_settings(port=587))
    server = MagicMock()
    server.has_extn.return_value = True
    cm = MagicMock()
    cm.__enter__.return_value = server
    cm.__exit__.return_value = False

    with patch("app.services.email.smtplib.SMTP", return_value=cm) as mock_smtp:
        ok = email_service._send_raw_email("a@example.in", "Subj", "Text body", html_content="<p>Hi</p>")

    assert ok is True
    mock_smtp.assert_called_once_with("smtp.example.in", 587, timeout=10)
    server.ehlo.assert_called()
    server.starttls.assert_called_once()
    server.login.assert_called_once_with("user", "pass")
    server.send_message.assert_called_once()


def test_send_email_smtp_ssl_465(monkeypatch):
    email_service.clear_outbox()
    monkeypatch.setattr(email_service, "get_settings", lambda: _smtp_settings(port=465))
    server = MagicMock()
    cm = MagicMock()
    cm.__enter__.return_value = server
    cm.__exit__.return_value = False

    with patch("app.services.email.smtplib.SMTP_SSL", return_value=cm) as mock_ssl:
        ok = email_service._send_raw_email("b@example.in", "SSL", "Body")

    assert ok is True
    mock_ssl.assert_called_once_with("smtp.example.in", 465, timeout=10)
    server.login.assert_called_once_with("user", "pass")
    server.send_message.assert_called_once()


def test_send_email_smtp_exception_returns_false(monkeypatch):
    email_service.clear_outbox()
    monkeypatch.setattr(email_service, "get_settings", lambda: _smtp_settings(port=587))
    with patch("app.services.email.smtplib.SMTP", side_effect=OSError("connection refused")):
        ok = email_service._send_raw_email("c@example.in", "Fail", "Body")
    assert ok is False
