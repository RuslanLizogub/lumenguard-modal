# Changelog

All notable changes to `lumenguard-modal` are documented in this file.

## [0.2.0] - 2026-12-19

### Security
- Masked `TELEGRAM_BOT_TOKEN` (`[REDACTED]`) in all Telegram HTTP and network error logs to prevent accidental secret leakage into Modal logs.
- Added `html.escape()` for `target_name` in Telegram HTML messages (`format_ua_message`) to prevent HTML injection / `400 Bad Request` on special characters (`&`, `<`, `>`).
- Replaced real-looking address and test channel placeholders in `.env.example`, `README.md`, and `docs/contracts/runtime_config.md`.

### Reliability & Accuracy
- Used `pending_since` as the actual event timestamp (`changed_at` and displayed notification time) when a state transition is confirmed across multiple cycles, removing the +5 minute confirmation lag.
- Added explicit `ok === true` JSON response verification and bounded retries (up to 3 attempts) for transient Telegram API errors (`429` with capped `Retry-After`, `5xx`, network errors), while failing fast on permanent `4xx` errors.
- Added explicit `timeout=60` on the Modal cron function (`modal_app.py`) and added `tzdata>=2024.1` dependency to guarantee `Europe/Kyiv` timezone availability in slim container images.
- Added duplicate `id` validation in `RuntimeConfig` (`MONITOR_CONFIG`).
- Improved duration formatting for outages longer than 24 hours (`X дн Y год Z хв`).
- Fixed pending-transition cancellation log line so it no longer prints `0/2 циклів`, and added target-level log context when Telegram delivery fails.

### Performance
- Added early exit (`break`) in `probe_target` on the first successful TCP attempt, avoiding redundant retries and `sleep()` delays on healthy targets and reducing Modal compute usage.

### Maintenance
- Removed unused legacy root shim `logic.py`.
- Updated contracts, memory bank docs, and expanded unit test suite from 19 to 29 tests.

## [0.1.0] - 2026-04-20

### Added
- TCP monitoring for multiple targets on Modal Cron (`*/5 * * * *`) with `modal.Dict` state store and `modal.Secret` configuration.
- Multi-attempt probing and multi-cycle confirmation debounce (`offline_confirmation_cycles` / `online_confirmation_cycles`).
- Ukrainian HTML-formatted Telegram notifications with timezone support (`Europe/Kyiv`).
