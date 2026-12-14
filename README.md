# Visitor & Gate Pass Management System (Django edition)

A digital visitor register: registration, host approval, QR gate passes, gate check-in/check-out,
dashboards, reports, watchlist and audit logging. This is the Django version of the project and adds a
**public registration page** for employees.

## Features
- Roles: Administrator, Receptionist, Employee/Host, Security Guard (server-side role + object-level checks)
- **Self-registration** (`/register/`): creates **Employee/Host accounts only**; by default an admin must approve
  the account (User Management -> Approve). Both behaviours can be switched in Settings.
- Visitor registration (pre-registered, walk-in, group), duplicate-booking checks, photo validation, consent notice
- Approval workflow (draft -> pending -> approved/rejected/cancelled) with atomic, duplicate-proof transitions
- QR gate pass: random HMAC token, only its hash stored, no personal data in the QR, expiry/revoke/reissue/print/email
- Gate: camera scanner + manual lookup, atomic check-in/out, duplicate/reuse rejection, corrections with reasons
- Role dashboards with charts, in-app notifications, 7 report types with CSV/Excel/print, watchlist, audit log

## Quick start (local)
```bash
python -m venv venv && venv\Scripts\activate        # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                              # macOS/Linux: cp .env.example .env
python manage.py migrate
python manage.py seed                               # demo data and accounts
python manage.py runserver                          # http://127.0.0.1:8000
```
SQLite is used by default. For PostgreSQL set `DATABASE_URL=postgresql://user:pass@host:5432/dbname`.

### Demo accounts (created by `seed`)
| Role | Email | Password |
|---|---|---|
| Admin | admin@vgp-demo.com | Admin@123 |
| Receptionist | reception@vgp-demo.com | Recept@123 |
| Host | host1@vgp-demo.com | Host@1234 |
| Guard | guard@vgp-demo.com | Guard@123 |

Change or deactivate these before real use. To create your own admin: `python manage.py createsuperuser`
(the account gets the admin role automatically).

## Commands
- `python manage.py test` - run the 52 automated tests
- `python manage.py maintenance` - expire passes, mark missed visits, reminders (also runs on dashboard load)
- `python manage.py purge_old_records [--days N]` - anonymise visitors past the retention period

## Deploy on Render
1. Push the project to GitHub.
2. Render: **New -> PostgreSQL** (copy the *Internal Database URL*).
3. Render: **New -> Web Service** -> your repo, then:
   - Build Command: `./build.sh`
   - Start Command: `gunicorn config.wsgi:application`
   - Environment: `SECRET_KEY` (long random string), `DEBUG=False`, `DATABASE_URL` (Internal URL),
     `PYTHON_VERSION=3.11.9`. `RENDER_EXTERNAL_HOSTNAME` is provided by Render automatically.
4. After the first deploy, load demo data once from your computer with the *External Database URL*:
   ```powershell
   $env:DATABASE_URL="EXTERNAL_URL"; python manage.py migrate; python manage.py seed; Remove-Item Env:DATABASE_URL
   ```
5. Sign in, create your own admin, and deactivate the demo accounts.

Notes: Render's free disk is temporary, so uploaded visitor photos are lost on redeploy. Camera scanning needs HTTPS
(Render provides it). With several workers use a shared cache (e.g. Redis) so rate limits are global.

## Structure
`config/` settings & URLs, `accounts/` users, departments, login, registration, user admin, `gatepass/` models, services
(approval, passes, gate, notify, audit, maintenance), views, forms, tests, management commands; `templates/`, `static/`.
