# Контракт Backend <-> Telegram

## Вихідний запит (Backend -> Telegram)
Backend викликає `POST`:
`https://api.telegram.org/bot<TELEGRAM_BOT_TOKEN>/sendMessage`

### Request JSON
```json
{
  "chat_id": "-100123456789",
  "text": "🟢 <b>Світло з'явилося</b>\n⏰ Час появи: <b>21:40</b>\n⏳ Світло було відсутнє <b>6 хв</b>",
  "parse_mode": "HTML"
}
```

### Обов'язкові поля
- `chat_id`: рядок (ID каналу/чату)
- `text`: рядок (UA-текст повідомлення)
- `parse_mode`: `HTML`

## Вхідна відповідь (Telegram -> Backend)

### Успіх (мінімум)
```json
{
  "ok": true,
  "result": {
    "message_id": 321,
    "chat": { "id": -100123456789 },
    "date": 1760000000,
    "text": "..."
  }
}
```

### Помилка (мінімум)
```json
{
  "ok": false,
  "error_code": 400,
  "description": "Bad Request: chat not found"
}
```

## Правила обробки
- Успіхом вважається лише HTTP `2xx` із JSON-відповіддю `{"ok": true, ...}`.
- Для тимчасових помилок (`429`, `5xx`, мережеві таймаути/збої) виконується до 3 спроб з урахуванням `Retry-After` (з обмеженням затримки).
- Для постійних помилок (`400`, `401`, `403`, `404`) повторні спроби в межах циклу не виконуються.
- Токен бота завжди маскується (`[REDACTED]`) у логах помилок.
- Якщо запит до Telegram неуспішний (HTTP/network/API error), новий стан цілі не зберігається в цьому циклі.
