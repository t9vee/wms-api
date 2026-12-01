# Warehouse Management API (Django REST Framework)

Backend for the 5x5 warehouse take-home. The React UI lives in the companion repository
(see the UI repo's `README.md`, `DESIGN.md` and `AI_USAGE.md` for the full write-up).

- **Python:** 3.11 - 3.13 (developed on 3.13). **Django 5.2**, DRF 3.18.
- **Database:** SQLite locally (`SQLITE_PATH`), PostgreSQL when hosted (`DATABASE_URL`).

## Quick start (local, SQLite)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# disposable demo passwords: 12-128 chars, no whitespace (placeholders - pick your own)
export EVAL_ADMIN_PASSWORD='change-me-admin-pass'
export EVAL_AUDITOR_PASSWORD='change-me-auditor-pass'
export EVAL_TECHNICIAN_PASSWORD='change-me-technician-pass'

python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

Health check: `GET /health/` (public). Run tests: `python manage.py test` (44 tests).

`migrate` alone already creates the 25-cell floor plan and the shuttle (structural data).
`seed_demo` adds accounts, sample pallets and the sample history.

## Environment variables

| Variable | Purpose | Default |
| --- | --- | --- |
| `SQLITE_PATH` | SQLite file path (parent dirs auto-created) | `./db.sqlite3` |
| `DATABASE_URL` | PostgreSQL URL; **takes precedence over SQLite** | unset |
| `DJANGO_DEBUG` | `1`/`0` | `1` |
| `DJANGO_SECRET_KEY` | Required when `DJANGO_DEBUG=0` | dev-only key when debug on |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hosts | `127.0.0.1,localhost,testserver` |
| `CORS_ALLOWED_ORIGINS` | Comma-separated UI origins | localhost 5173/3000 |
| `CSRF_TRUSTED_ORIGINS` | Only needed for the Django admin site over HTTPS | unset |
| `TOKEN_TTL_HOURS` | Session token lifetime | `168` |
| `LOGIN_THROTTLE_RATE` | Per-IP login rate limit | `60/min` |
| `TIME_ZONE` | Defines "a day" on the dashboard | `Asia/Kolkata` |
| `EVAL_{ADMIN,AUDITOR,TECHNICIAN}_USERNAME` | Demo usernames read by `seed_demo` | `demo_admin` / `demo_auditor` / `demo_technician` |
| `EVAL_{ADMIN,AUDITOR,TECHNICIAN}_PASSWORD` | Demo passwords (**no default**; account skipped with a warning if unset) | - |

## `seed_demo` (idempotent)

- Creates or **updates** the three demo accounts from the `EVAL_*` variables (role, active flag and
  password are re-applied; no duplicates). Passwords must be 12-128 characters with no whitespace.
- Creates 14 sample pallets (`DEMO-P001` ... `DEMO-P014`, 10 in stock, 4 already unloaded) with load/unload
  timestamps spread over the last 7 days, once. A re-run never recreates a sample pallet that was
  later unloaded and never touches non-demo data. `--skip-sample-data` creates accounts only.
- There is deliberately **no destructive reset command**.

`evaluation.json` wires this into the evaluator: seed command, `/health/` readiness path, CORS/hosts.

## API overview

All JSON; authenticate with `Authorization: Bearer <token>`. Errors are always
`{"detail": "...", "code": "...", "fields": {...}}`.

| Method & path | Roles | Notes |
| --- | --- | --- |
| `POST /api/auth/login/` | public (throttled) | returns `{token, expires_at, user}` |
| `POST /api/auth/logout/`, `GET /api/auth/me/` | any | logout revokes this session only |
| `GET /api/locations/` | any | 25 cells + pallet details + occupied/free summary |
| `POST /api/pallets/load/` | technician, admin | `pallet_number, barcode, item_name, quantity, location` |
| `POST /api/locations/{code}/unload/` | technician, admin | e.g. `/api/locations/B2/unload/` |
| `GET /api/shuttle/` | any | identifier, status, battery % |
| `GET /api/dashboard/` | auditor, admin | counts, 7-day history, pallet list, recent activity |
| `GET/POST /api/users/`, `GET/PATCH/DELETE /api/users/{id}/` | admin | auditor/technician accounts only |

Status codes: `400` validation, `401` unauthenticated, `403` wrong role, `404` unknown route/user,
`409` conflict with warehouse state (occupied, duplicate, already empty), `429` login throttled.

## Local vs hosted differences

- Hosted uses PostgreSQL (Neon) through `DATABASE_URL`, gunicorn and WhiteNoise; local uses SQLite with
  `transaction_mode=IMMEDIATE` so concurrent writes are serialised. Postgres relies on row locks
  (`SELECT ... FOR UPDATE`) plus the same partial unique indexes.
- Hosted runs with `DJANGO_DEBUG=0` (secure cookies, mandatory secret key).

## Deploying (free tier)

1. Create a free Postgres on Neon, copy its connection string.
2. Create a Render web service from this repo (or use `render.yaml`) and set `DATABASE_URL`,
   `DJANGO_SECRET_KEY`, `CORS_ALLOWED_ORIGINS=https://<your-ui-domain>`, and the three `EVAL_*_PASSWORD`
   values (choose different disposable ones).
3. Build command: `pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput && python manage.py seed_demo`; start command: `gunicorn config.wsgi:application`.
4. Free instances sleep when idle; the first request after a pause can take up to a minute.
