# MOBFIX AUTH TOOL — Server Status System

Two components sharing one SQLite database, so any status change made in
the Admin Panel is immediately reflected by the Telegram bot on its next
reply — no restart required.

- **`bot/`** — Telegram bot (python-telegram-bot). Replies to `/status`
  and plain `status`, auto-saves every group it's added to, supports
  `/help /about /contact /download /news /website /reseller`, plus
  owner-only `/panel` and `/broadcast`.
- **`backend/`** — FastAPI Admin Panel + REST API (JWT auth, CSRF
  protection, bcrypt password hashing, rate-limited login).
- **`database/`** — SQLAlchemy models and shared session/init logic.
- **`templates/` + `static/`** — Dark glassmorphism / blue-neon admin UI
  (Bootstrap 5), responsive on desktop/tablet/mobile.

## 1. Local setup

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # then edit .env with your real values
```

Fill in `.env`:
- `BOT_TOKEN` — from [@BotFather](https://t.me/BotFather)
- `OWNER_TELEGRAM_IDS` — comma-separated numeric Telegram user IDs allowed to run `/panel` and `/broadcast`
- `JWT_SECRET` — any long random string
- `OWNER_PASSWORD` — the initial admin panel password (username is `admin`, created on first run — change the password immediately with the command below)

## 2. Run it

Two separate processes, same database file:

```bash
# Terminal 1 — Admin Panel + API
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2 — Telegram Bot
python -m bot.bot
```

Open `http://localhost:8000/login`, log in with `admin` / your `OWNER_PASSWORD`,
then immediately change your password:

```bash
python -m backend.reset_password admin "YourNewStrongPassword!23"
```

Add the bot to a Telegram group and type `status` or `/status` to test it.

## 3. Docker

```bash
docker compose up --build -d
```

This runs the web panel and bot as two containers sharing one persistent
volume for the database (`mobfix-data`).

## 4. Deploying to Railway / Render / Koyeb

- Set all `.env` values as environment variables in the platform's dashboard.
- Deploy **two services** from this same repo:
  - Web service — start command: `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`
  - Worker/background service — start command: `python -m bot.bot`
- Use a persistent volume/disk for the SQLite file (or point `DATABASE_URL`
  at a managed Postgres/MySQL instance if the platform doesn't support
  persistent disks — SQLAlchemy makes that a one-line change).

## 5. REST API

| Method | Path           | Auth              | Purpose                          |
|--------|----------------|-------------------|-----------------------------------|
| GET    | `/api/status`  | none (public)     | Current status text + per-server JSON |
| POST   | `/api/update`  | `X-API-Key` header | Update a server's status programmatically |
| GET    | `/api/groups`  | `X-API-Key` header | List connected groups            |
| GET    | `/api/logs`    | `X-API-Key` header | Recent activity logs             |

Example:

```bash
curl -X POST http://localhost:8000/api/update \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-api-key" \
  -d '{"key": "rpmb_all_model", "is_online": true}'
```

## 6. Security notes

- Passwords are hashed with bcrypt (never stored in plaintext).
- Admin sessions use JWT stored in an HttpOnly, SameSite=Lax cookie.
- All admin POST forms carry a CSRF token validated against a cookie pair.
- Login is rate-limited (5 attempts / 60s per IP).
- Security headers (X-Frame-Options, X-Content-Type-Options, etc.) are
  applied to every response.
- Write-access REST endpoints require an `X-API-Key` header when `API_KEY`
  is set in `.env` — set this in production.

## 7. Default servers seeded on first run

RPMB ALL MODEL · INFINIX/TECNO/ITEL MTK V6 AUTH · INFINIX/TECNO/ITEL SPD
AUTH · INFINIX/TECNO/ITEL MTK V5 AUTH · ANTI-CRACK SERVER · TRIGGER_P7
SERVER · CPID/IMEI SERVER

Edit, rename, add, or remove servers anytime from **Server Manager** —
the bot picks up the change immediately.
