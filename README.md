## Запуск backend (локально)
```bash
cd backend
pip install -r requirements.txt
python -m uvicorn main:app --host 127.0.0.1 --port 8001 --reload
```

## Запуск frontend (dev, локально)
```bash
npm install
npm start
```

## Админ (dev)
При старте backend создаётся демо-админ (если ещё не существует):
- логин/пароль по умолчанию: `admin` / `admin123`
- можно переопределить через `.env`: `ADMIN_USERNAME`, `ADMIN_PASSWORD`

Демо-администратор создаётся только вне production. В production задайте отдельные `ADMIN_USERNAME` и `ADMIN_PASSWORD` для первичного создания администратора.

## Сессия и данные пользователя

После входа сервер устанавливает подписанную HttpOnly-cookie; фронтенд восстанавливает сессию через `/api/auth/session`. Для изменяющих запросов используется подписанный CSRF-токен. Корзина авторизованного пользователя и избранное сохраняются в SQLite (гостевая корзина до входа хранится в браузере); обращения с формы контактов доступны администратору, фотографии отзывов сохраняются в базе, а бронирования доступны владельцу и администратору.

## Заказы, лист ожидания и рекомендации

Авторизованные пользователи видят серверную историю заказов и получают обновления статуса в профиле с периодическим обновлением страницы. Администратор меняет статус заказа и задаёт примерное время до готовности; доставка поддерживает этап «Курьер в пути». Если подходящих столиков на выбранное время нет, пользователь может встать в лист ожидания. При освобождении столика заявка обновится в профиле, откуда его можно сразу забронировать; предложение действует 15 минут. Меню предлагает персональные блюда по избранному, истории заказов и содержимому корзины, с фильтром максимальной цены.

Для production установите `APP_ENV=production`, задайте уникальный `AUTH_SECRET_KEY` (не менее 32 байт), `ADMIN_USERNAME` и `ADMIN_PASSWORD`; секрет можно сгенерировать командой `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Для локальной разработки используйте один hostname для фронтенда и API: пример `.env` настроен на `localhost`. Для cross-site размещения нужны HTTPS, `AUTH_COOKIE_SECURE=1`, `AUTH_COOKIE_SAMESITE=none` и `CORS_ALLOW_CREDENTIALS=1`; не используйте `CORS_ALLOW_ALL=1` с cookie-сессиями.

`ALLOW_DEMO_PRO_ACTIVATION=1` включает тестовое самостоятельное включение PRO. Не включайте эту настройку в production.

## PRO (demo)
В профиле можно включить PRO. Сейчас это демо-активация (без оплаты) — открывает бронирование нескольких столов и закрытые мероприятия, а также VIP-линию в чате поддержки.

## ИИ-бот (GigaChat / demo)
В правом чате поддержки есть переключатель `Support / AI`. Режим `AI` делает автоподбор ответа через бэкенд‑прокси (секреты остаются на сервере).

### Быстро включить демо (без внешних API)
- Оставь `AI_PROVIDER=mock` в `.env` — бот будет отвечать офлайн “заглушкой”, чтобы проверить UX.

### Подключить GigaChat
1) В `.env` выставь `AI_PROVIDER=gigachat`
2) Укажи **один** из вариантов авторизации:
   - `GIGACHAT_AUTHORIZATION_KEY` (как в документации: `Authorization: Basic <Authorization key>`) — самый простой вариант
   - **или** пару `GIGACHAT_CLIENT_ID` / `GIGACHAT_CLIENT_SECRET` (бэкенд сам соберёт Basic)
   - **или** `GIGACHAT_ACCESS_TOKEN` (тогда токен придётся обновлять вручную, обычно раз в ~30 минут)
3) При необходимости поправь `GIGACHAT_SCOPE`, `GIGACHAT_MODEL`, `GIGACHAT_OAUTH_URL`, `GIGACHAT_API_URL` (актуальные значения смотри в документации GigaChat)
   - Если словишь SSL-ошибки, сначала поставь нормальные сертификаты (или укажи CA-файл через `GIGACHAT_CA_FILE`). `GIGACHAT_VERIFY_SSL=0` оставил только как аварийный dev‑флаг (не для продакшена).
4) Перезапусти backend

### Как вручную получить Access Token (если нужно)
Запрос в GigaChat OAuth:
```bash
curl -L -X POST "https://ngw.devices.sberbank.ru:9443/api/v2/oauth" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -H "Accept: application/json" \
  -H "RqUID: <uuid>" \
  -H "Authorization: Basic <Authorization key>" \
  --data-urlencode "scope=GIGACHAT_API_PERS"
```
В ответе придёт `access_token` — его можно положить в `.env` как `GIGACHAT_ACCESS_TOKEN`, но удобнее хранить `GIGACHAT_AUTHORIZATION_KEY`, чтобы бэкенд сам обновлял токен.

### Где это реализовано
- Backend: `backend/ai.py` (эндпоинты: `/api/ai/support/thread/{id}/reply` и `/api/ai/admin/thread/{id}/reply`)
- Frontend: `src/components/support/SupportWidget.jsx` и `src/components/admin/AdminModal.jsx`

Важно: не включайте demo PRO-активацию в production. Также настройте лимиты запросов для публичных форм, входа и запросов к ИИ.

## Локальное тестирование + CORS

Если фронт открыт не с того же origin, что и бэкенд (например, фронт на хостинге, а API локально `http://127.0.0.1:8001`), то нужно разрешить CORS на бэкенде:

- Добавь origin фронта в `FRONTEND_ORIGINS` в `.env` **или** включи `CORS_ALLOW_ALL=1`.
- Для туннелей можно задать шаблон: `FRONTEND_ORIGIN_REGEX=^https://.*\\.ngrok-free\\.app$`

Важно: если фронт открыт по `https://...`, браузер может блокировать запросы к локальному `http://...` (mixed content). В этом случае тестируй фронт локально (`npm start`) или подними HTTPS/туннель для API и укажи его в `REACT_APP_API_BASE`.
