from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import ValidationError

from lumenguard.config import RuntimeConfig
from lumenguard.runner import run_cycle, send_telegram_message


def _config() -> RuntimeConfig:
    return RuntimeConfig.model_validate(
        {
            "telegram_bot_token": "123456789:AAExampleToken",
            "monitor_config": [
                {
                    "id": "home",
                    "name": "Квартира",
                    "host": "1.2.3.4",
                    "port": 443,
                    "chat_id": "-100123456789",
                }
            ],
            "check_interval_seconds": 300,
            "check_timeout_seconds": 2.0,
            "check_attempts": 3,
            "check_attempt_delay_seconds": 0.0,
            "offline_confirmation_cycles": 2,
            "online_confirmation_cycles": 2,
            "include_target_name_in_message": False,
            "state_path": "state.json",
            "timezone_name": "Europe/Kyiv",
        }
    )


def test_run_cycle_first_observation_saves_state_without_notification(monkeypatch) -> None:
    config = _config()
    now = datetime(2026, 2, 11, 10, 0, tzinfo=timezone.utc)

    sent = {"called": False}

    monkeypatch.setattr(
        "lumenguard.runner.probe_target",
        lambda *args, **kwargs: type(
            "Probe",
            (),
            {"is_online": True, "successful_attempts": 3, "total_attempts": 3},
        )(),
    )

    def fake_send(*args, **kwargs):
        sent["called"] = True
        return True

    monkeypatch.setattr("lumenguard.runner.send_telegram_message", fake_send)

    state, has_state_update = run_cycle(config, {}, now=now)

    assert has_state_update is True
    assert sent["called"] is False
    assert state["home"]["status"] == "online"
    assert state["home"]["changed_at"] == now.isoformat()


def test_run_cycle_updates_state_when_status_changed_and_sent(monkeypatch) -> None:
    config = _config()
    now = datetime(2026, 2, 11, 10, 0, tzinfo=timezone.utc)
    previous_state = {
        "home": {
            "status": "online",
            "changed_at": (now - timedelta(minutes=13)).isoformat(),
            "pending_status": "offline",
            "pending_count": 1,
            "pending_since": (now - timedelta(minutes=8)).isoformat(),
        }
    }

    sent_messages: list[str] = []
    monkeypatch.setattr(
        "lumenguard.runner.probe_target",
        lambda *args, **kwargs: type(
            "Probe",
            (),
            {"is_online": False, "successful_attempts": 0, "total_attempts": 3},
        )(),
    )

    def fake_send(token: str, chat_id: str, text: str) -> bool:
        sent_messages.append(text)
        return True

    monkeypatch.setattr("lumenguard.runner.send_telegram_message", fake_send)

    state, has_state_update = run_cycle(config, previous_state, now=now)

    expected_event_time = now - timedelta(minutes=8)
    assert has_state_update is True
    assert state["home"]["status"] == "offline"
    assert state["home"]["changed_at"] == expected_event_time.isoformat()
    assert len(sent_messages) == 1
    assert "⏰ Час зникнення: <b>11:52</b>" in sent_messages[0]
    assert "⏳ Світло було присутнє <b>5 хв</b>" in sent_messages[0]


def test_run_cycle_does_not_update_state_when_telegram_fails(monkeypatch) -> None:
    config = _config()
    now = datetime(2026, 2, 11, 10, 0, tzinfo=timezone.utc)
    previous_pending_since = (now - timedelta(minutes=5)).isoformat()
    previous_state = {
        "home": {
            "status": "online",
            "changed_at": (now - timedelta(minutes=10)).isoformat(),
            "pending_status": "offline",
            "pending_count": 1,
            "pending_since": previous_pending_since,
        }
    }

    monkeypatch.setattr(
        "lumenguard.runner.probe_target",
        lambda *args, **kwargs: type(
            "Probe",
            (),
            {"is_online": False, "successful_attempts": 0, "total_attempts": 3},
        )(),
    )
    monkeypatch.setattr("lumenguard.runner.send_telegram_message", lambda *args, **kwargs: False)

    state, has_state_update = run_cycle(config, previous_state, now=now)

    assert has_state_update is False
    assert state["home"]["status"] == "online"
    assert state["home"]["changed_at"] == (now - timedelta(minutes=10)).isoformat()
    assert state["home"]["pending_status"] == "offline"
    assert state["home"]["pending_count"] == 1
    assert state["home"]["pending_since"] == previous_pending_since


def test_run_cycle_no_change_keeps_state_and_skips_notification(monkeypatch) -> None:
    config = _config()
    now = datetime(2026, 2, 11, 10, 0, tzinfo=timezone.utc)
    previous_state = {
        "home": {
            "status": "offline",
            "changed_at": (now - timedelta(minutes=3)).isoformat(),
        }
    }

    sent = {"count": 0}
    monkeypatch.setattr(
        "lumenguard.runner.probe_target",
        lambda *args, **kwargs: type(
            "Probe",
            (),
            {"is_online": False, "successful_attempts": 0, "total_attempts": 3},
        )(),
    )

    def fake_send(*args, **kwargs):
        sent["count"] += 1
        return True

    monkeypatch.setattr("lumenguard.runner.send_telegram_message", fake_send)

    state, has_state_update = run_cycle(config, previous_state, now=now)

    assert has_state_update is False
    assert sent["count"] == 0
    assert state == previous_state


def test_run_cycle_stores_pending_offline_without_notification_on_first_bad_cycle(monkeypatch) -> None:
    config = _config()
    now = datetime(2026, 2, 11, 10, 0, tzinfo=timezone.utc)
    previous_state = {
        "home": {
            "status": "online",
            "changed_at": (now - timedelta(minutes=30)).isoformat(),
        }
    }

    sent = {"count": 0}
    monkeypatch.setattr(
        "lumenguard.runner.probe_target",
        lambda *args, **kwargs: type(
            "Probe",
            (),
            {"is_online": False, "successful_attempts": 0, "total_attempts": 3},
        )(),
    )

    def fake_send(*args, **kwargs):
        sent["count"] += 1
        return True

    monkeypatch.setattr("lumenguard.runner.send_telegram_message", fake_send)

    state, has_state_update = run_cycle(config, previous_state, now=now)

    assert has_state_update is True
    assert sent["count"] == 0
    assert state["home"]["status"] == "online"
    assert state["home"]["pending_status"] == "offline"
    assert state["home"]["pending_count"] == 1


def test_run_cycle_logs_pending_cancellation_without_zero_ratio(monkeypatch, capsys) -> None:
    config = _config()
    now = datetime(2026, 2, 11, 10, 0, tzinfo=timezone.utc)
    previous_state = {
        "home": {
            "status": "online",
            "changed_at": (now - timedelta(minutes=30)).isoformat(),
            "pending_status": "offline",
            "pending_count": 1,
            "pending_since": (now - timedelta(minutes=5)).isoformat(),
        }
    }

    monkeypatch.setattr(
        "lumenguard.runner.probe_target",
        lambda *args, **kwargs: type(
            "Probe",
            (),
            {"is_online": True, "successful_attempts": 1, "total_attempts": 1},
        )(),
    )

    state, has_state_update = run_cycle(config, previous_state, now=now)
    captured = capsys.readouterr().out

    assert has_state_update is True
    assert "pending_status" not in state["home"]
    assert "скасовано" in captured
    assert "0/2" not in captured


def test_send_telegram_message_masks_token_on_network_error(monkeypatch, capsys) -> None:
    secret_token = "999888777:AASecretTokenValueXYZ"

    class _FailingClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self) -> "_FailingClient":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url: str, json: dict) -> httpx.Response:
            raise httpx.ConnectError(f"Connection failed for {url}")

    monkeypatch.setattr(httpx, "Client", _FailingClient)

    ok = send_telegram_message(
        secret_token,
        "-100123456789",
        "test",
        max_attempts=2,
        retry_delay_seconds=0.0,
    )
    output = capsys.readouterr().out

    assert ok is False
    assert secret_token not in output
    assert "[REDACTED]" in output


def test_send_telegram_message_retries_transient_429_and_500_then_succeeds(monkeypatch) -> None:
    secret_token = "999888777:AASecretTokenValueXYZ"
    request = httpx.Request("POST", f"https://api.telegram.org/bot{secret_token}/sendMessage")
    responses = iter(
        [
            httpx.Response(429, headers={"Retry-After": "0"}, json={"ok": False}, request=request),
            httpx.Response(503, text="Service Unavailable", request=request),
            httpx.Response(200, json={"ok": True, "result": {"message_id": 1}}, request=request),
        ]
    )
    calls = {"count": 0}

    class _RetryClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self) -> "_RetryClient":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url: str, json: dict) -> httpx.Response:
            calls["count"] += 1
            return next(responses)

    monkeypatch.setattr(httpx, "Client", _RetryClient)

    ok = send_telegram_message(
        secret_token,
        "-100123456789",
        "test",
        max_attempts=3,
        retry_delay_seconds=0.0,
    )

    assert ok is True
    assert calls["count"] == 3


def test_send_telegram_message_does_not_retry_permanent_400(monkeypatch) -> None:
    secret_token = "999888777:AASecretTokenValueXYZ"
    request = httpx.Request("POST", f"https://api.telegram.org/bot{secret_token}/sendMessage")
    calls = {"count": 0}

    class _BadRequestClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self) -> "_BadRequestClient":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url: str, json: dict) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(
                400,
                json={"ok": False, "error_code": 400, "description": "Bad Request: chat not found"},
                request=request,
            )

    monkeypatch.setattr(httpx, "Client", _BadRequestClient)

    ok = send_telegram_message(
        secret_token,
        "-100123456789",
        "test",
        max_attempts=3,
        retry_delay_seconds=0.0,
    )

    assert ok is False
    assert calls["count"] == 1


def test_send_telegram_message_rejects_ok_false_with_200(monkeypatch) -> None:
    secret_token = "999888777:AASecretTokenValueXYZ"
    request = httpx.Request("POST", f"https://api.telegram.org/bot{secret_token}/sendMessage")

    class _OkFalseClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self) -> "_OkFalseClient":
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url: str, json: dict) -> httpx.Response:
            return httpx.Response(
                200,
                json={"ok": False, "description": "unexpected error"},
                request=request,
            )

    monkeypatch.setattr(httpx, "Client", _OkFalseClient)

    ok = send_telegram_message(
        secret_token,
        "-100123456789",
        "test",
        max_attempts=3,
        retry_delay_seconds=0.0,
    )

    assert ok is False


def test_runtime_config_rejects_duplicate_target_ids() -> None:
    with pytest.raises(ValidationError, match="Дублікати id"):
        RuntimeConfig.model_validate(
            {
                "telegram_bot_token": "123456789:AAExampleToken",
                "monitor_config": [
                    {
                        "id": "home",
                        "name": "Квартира 1",
                        "host": "1.2.3.4",
                        "port": 443,
                        "chat_id": "-1001",
                    },
                    {
                        "id": "home",
                        "name": "Квартира 2",
                        "host": "5.6.7.8",
                        "port": 443,
                        "chat_id": "-1002",
                    },
                ],
            }
        )
