from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from .config import RuntimeConfig, load_runtime_config
from .logic import (
    SavedState,
    compare_states,
    format_ua_message,
    load_state,
    probe_target,
    save_state,
)

_BOT_TOKEN_PATH_RE = re.compile(r"/bot[^/\s]+/")
_MAX_RETRY_AFTER_SECONDS = 5.0


def _sanitize_error_text(text: str, bot_token: str) -> str:
    """Remove bot token from error messages before logging."""
    sanitized = _BOT_TOKEN_PATH_RE.sub("/bot[REDACTED]/", text)
    if bot_token:
        sanitized = sanitized.replace(bot_token, "[REDACTED]")
    return sanitized


def _parse_retry_after(response: httpx.Response, default_delay: float) -> float:
    """Extract Retry-After delay (capped) from a 429 response."""
    raw_header = response.headers.get("Retry-After")
    if raw_header:
        try:
            return min(_MAX_RETRY_AFTER_SECONDS, max(0.0, float(raw_header)))
        except ValueError:
            pass
    try:
        payload = response.json()
        retry_after = payload.get("parameters", {}).get("retry_after")
        if isinstance(retry_after, (int, float)) and retry_after >= 0:
            return min(_MAX_RETRY_AFTER_SECONDS, float(retry_after))
    except ValueError:
        pass
    return min(_MAX_RETRY_AFTER_SECONDS, max(0.0, default_delay))


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    text: str,
    *,
    max_attempts: int = 3,
    retry_delay_seconds: float = 1.0,
) -> bool:
    """Send message to Telegram channel/chat with retries on transient errors."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
    }
    attempts = max(1, max_attempts)

    with httpx.Client(timeout=10.0) as client:
        for attempt in range(1, attempts + 1):
            try:
                response = client.post(url, json=payload)
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                details = _sanitize_error_text(exc.response.text.strip(), bot_token)
                is_transient = status_code == 429 or status_code >= 500
                if is_transient and attempt < attempts:
                    delay = (
                        _parse_retry_after(exc.response, retry_delay_seconds * attempt)
                        if status_code == 429
                        else retry_delay_seconds * attempt
                    )
                    print(
                        "Тимчасова помилка Telegram API "
                        f"для chat_id={chat_id} (спроба {attempt}/{attempts}): "
                        f"status={status_code}, body={details}. Повтор через {delay:.1f}с."
                    )
                    if delay > 0:
                        time.sleep(delay)
                    continue

                print(
                    "Помилка Telegram API "
                    f"для chat_id={chat_id}: status={status_code}, body={details}"
                )
                return False
            except httpx.HTTPError as exc:
                safe_error = _sanitize_error_text(str(exc), bot_token)
                if attempt < attempts:
                    delay = retry_delay_seconds * attempt
                    print(
                        "Мережева помилка Telegram API "
                        f"для chat_id={chat_id} (спроба {attempt}/{attempts}): "
                        f"{type(exc).__name__}: {safe_error}. Повтор через {delay:.1f}с."
                    )
                    if delay > 0:
                        time.sleep(delay)
                    continue

                print(
                    f"Помилка Telegram API для chat_id={chat_id}: "
                    f"{type(exc).__name__}: {safe_error}"
                )
                return False

            try:
                body = response.json()
            except ValueError:
                print(
                    f"Помилка Telegram API для chat_id={chat_id}: "
                    "некоректний JSON у відповіді Telegram."
                )
                return False

            if isinstance(body, dict) and body.get("ok") is True:
                return True

            safe_body = _sanitize_error_text(response.text.strip(), bot_token)
            print(
                f"Помилка Telegram API для chat_id={chat_id}: "
                f"ok!=true, body={safe_body}"
            )
            return False

    return False


def run_cycle(
    config: RuntimeConfig,
    state: dict[str, SavedState],
    *,
    now: datetime | None = None,
) -> tuple[dict[str, SavedState], bool]:
    """Run one full monitoring cycle for all targets."""
    run_time = now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)
    has_state_update = False

    for target in config.monitor_config:
        probe = probe_target(
            target.host,
            target.port,
            timeout=config.check_timeout_seconds,
            attempts=config.check_attempts,
            delay_seconds=config.check_attempt_delay_seconds,
        )
        comparison = compare_states(
            state.get(target.id),
            probe.is_online,
            now=run_time,
            offline_confirmation_cycles=config.offline_confirmation_cycles,
            online_confirmation_cycles=config.online_confirmation_cycles,
        )

        status_ua = "онлайн" if probe.is_online else "офлайн"
        if comparison.is_first_observation:
            print(
                f"[{target.id}] Перше спостереження: {status_ua} "
                f"({probe.successful_attempts}/{probe.total_attempts} успішних перевірок)."
            )
            state[target.id] = comparison.new_state
            has_state_update = True
            continue

        if not comparison.changed:
            if comparison.state_updated:
                state[target.id] = comparison.new_state
                has_state_update = True
                pending_count = comparison.new_state.get("pending_count", 0)
                if pending_count > 0:
                    required_cycles = (
                        config.offline_confirmation_cycles
                        if comparison.current_status == "offline"
                        else config.online_confirmation_cycles
                    )
                    print(
                        f"[{target.id}] Кандидат на зміну: {status_ua} "
                        f"({pending_count}/{required_cycles} циклів, "
                        f"{probe.successful_attempts}/{probe.total_attempts} успішних перевірок)."
                    )
                else:
                    print(
                        f"[{target.id}] Непідтверджену зміну скасовано, статус залишився {status_ua} "
                        f"({probe.successful_attempts}/{probe.total_attempts} успішних перевірок)."
                    )
            else:
                print(
                    f"[{target.id}] Без змін: {status_ua} "
                    f"({probe.successful_attempts}/{probe.total_attempts} успішних перевірок)."
                )
            continue

        event_time = comparison.event_time or run_time
        message = format_ua_message(
            target_name=target.name,
            is_online=probe.is_online,
            duration_seconds=comparison.duration_seconds,
            now=event_time,
            timezone_name=config.timezone_name,
            include_target_name=config.include_target_name_in_message,
        )
        sent = send_telegram_message(config.telegram_bot_token, target.chat_id, message)
        if not sent:
            print(
                f"[{target.id}] Сповіщення не надіслано (chat_id={target.chat_id}); "
                "попередній стан збережено до наступного циклу."
            )
            continue

        state[target.id] = comparison.new_state
        has_state_update = True
        print(
            f"[{target.id}] Статус підтверджено як {status_ua}, повідомлення надіслано "
            f"({probe.successful_attempts}/{probe.total_attempts} успішних перевірок)."
        )

    return state, has_state_update


def run_once_file_state() -> None:
    """Run one cycle with local JSON persistence."""
    config = load_runtime_config()
    state = load_state(config.state_path)
    state, has_state_update = run_cycle(config, state)
    if has_state_update:
        save_state(config.state_path, state)


def run_forever() -> None:
    """Run cycles every N seconds (default 5 minutes)."""
    while True:
        config = load_runtime_config()
        state = load_state(config.state_path)

        state, has_state_update = run_cycle(config, state)
        if has_state_update:
            save_state(config.state_path, state)

        time.sleep(config.check_interval_seconds)


def coerce_state(raw_state: Any) -> dict[str, SavedState]:
    """Normalize external state object to SavedState dictionary."""
    if not isinstance(raw_state, dict):
        return {}

    cleaned: dict[str, SavedState] = {}
    for target_id, value in raw_state.items():
        if not isinstance(target_id, str) or not isinstance(value, dict):
            continue

        status = value.get("status")
        changed_at = value.get("changed_at")
        if status in {"online", "offline"} and isinstance(changed_at, str):
            cleaned_state: SavedState = {"status": status, "changed_at": changed_at}
            pending_status = value.get("pending_status")
            pending_count = value.get("pending_count")
            pending_since = value.get("pending_since")
            if (
                pending_status in {"online", "offline"}
                and isinstance(pending_count, int)
                and pending_count > 0
                and isinstance(pending_since, str)
            ):
                cleaned_state["pending_status"] = pending_status
                cleaned_state["pending_count"] = pending_count
                cleaned_state["pending_since"] = pending_since

            cleaned[target_id] = cleaned_state

    return cleaned
