<p align="center">
  <img src="docs/brand/logo.webp" alt="ThirdGear" width="360">
</p>

<p align="center">
  <img src="docs/brand/banner.webp" alt="ThirdGear: from first enquiry to driving test. Manage lessons, instructors, vehicles and learner progress in one place." width="100%">
</p>

A management system for one driving school. A new learner can phone the school and talk to an AI receptionist, use the web app, or message a Telegram bot. All three work on the same data.

Built as a hackathon MVP.

## What it does

**Phone (voice agent)**
- Answers calls in Hindi, Marathi or English and takes course enquiries.
- Lets a learner prove who they are by typing a 6-digit code on the keypad, then manage lessons.
- Reads every change back and makes it only after a spoken "yes" or keypad 1.

**Web app**
- Office: enquiries, enrolment with an online signature, billing and invoices, dues, scheduling, instructors, vehicles, licences and reports.
- Learner: lessons, lesson times, practice tests, documents, billing, Telegram linking and the phone code.
- Lessons are booked automatically once a learner saves the times they are free.
- When a vehicle breaks down, its lessons move to a free vehicle where one is available.

**Telegram bot**
- View, book, move and cancel lessons.
- Check fees, progress, licence status, documents and courses.
- Ask for a callback, and receive notices about lesson changes.

## How it fits together

```
Phone ──> LiveKit voice worker ──┐
                                 ├──> FastAPI ──> PostgreSQL (Neon)
Telegram ──> polling bot ────────┘       ▲
                                         │
Browser ──> React web app ───────────────┘
```

The voice worker and the bot never touch the database. They call the API with their own service key.

| Folder | Contents |
|---|---|
| `backend/` | FastAPI API, database models and migrations |
| `frontend/` | React and Vite web app |
| `agents/` | Voice worker, Telegram bot and shared AI tools |
| `contracts/` | OpenAPI description and example requests and responses |

**Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, React (JavaScript), Tailwind, TanStack Query, LiveKit, Deepgram, Groq and Cartesia.

## Run it locally

You need [uv](https://docs.astral.sh/uv/), Node.js with npm, and a PostgreSQL database that accepts TLS connections (the project uses [Neon](https://neon.tech)).

In each of `backend/`, `frontend/` and `agents/`, copy `.env.example` to `.env` and fill it in. Never commit a `.env` file.

### 1. API

```bash
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run python -m app.scripts.seed
uv run uvicorn app.main:app --reload --port 8000
```

- `DATABASE_URL` is the pooled database URL and `DIRECT_DATABASE_URL` the direct one.
- `JWT_SECRET` must be at least 32 characters to sign in.
- The seed runs only with `APP_ENV=development`. It adds the courses and sample data, plus an owner sign-in from `SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD`.
- Email is sent only when `SMTP_HOST` and `SMTP_FROM` are set.

### 2. Web app

```bash
cd frontend
npm ci
npm run dev
```

Open http://localhost:5173. Set `VITE_TELEGRAM_BOT_USERNAME` to your bot's username.

### 3. Telegram bot

```bash
cd agents
uv sync --frozen
uv run python -m telegram_bot.main
```

Set `API_MODE=http` (the default is `mock`), `TELEGRAM_BOT_TOKEN`, `GROQ_API_KEYS`, and set `AGENT_SERVICE_KEY` to the backend's `TELEGRAM_SERVICE_KEY`.

### 4. Voice agent

```bash
cd agents
uv run python -m voice.main dev
```

Set the `LIVEKIT_*`, `DEEPGRAM_API_KEY`, `CARTESIA_API_KEY` and `GROQ_API_KEYS` values, and set `VOICE_SERVICE_KEY` to the backend's value. Use `console` in place of `dev` to talk to it from your own computer.

Real phone calls need a LiveKit phone number and a dispatch rule (`agents/voice/dispatch-rule.json`). A deployed worker also needs an API address it can reach from the internet.

## Checks

```bash
(cd backend && uv run ruff check . && uv run pytest -q)
(cd agents && uv run ruff check . && uv run pytest -q)
(cd frontend && npm run lint && npm run build && npx playwright test)
```

The browser tests use mocked API data.

## Team

| Person | Area |
|---|---|
| Devyash | Management, authentication, finance and shared foundations |
| Basil | Scheduling, instructors, vehicles, progress, licensing and notifications |
| Aditya | Phone agent, Telegram bot and AI tools |
