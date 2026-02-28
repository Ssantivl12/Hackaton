# Run Locally with PostgreSQL (Windows)

## 1) Environment file

This project now includes a local `.env` at repo root:

- `.env`
- `.env_example`

Required keys used by Django settings:

- `SECRET_KEY`
- `DEBUG`
- `ALLOWED_HOSTS`
- `DB_NAME`
- `DB_USER`
- `DB_PASSWORD`
- `DB_HOST`
- `DB_PORT`

## 2) Important Windows note (`DEBUG=release`)

If your system environment has `DEBUG=release`, `python-decouple` may read that
instead of `.env`.

In this repo, `hackaton/settings.py` now parses `DEBUG` defensively, so it no
longer crashes on non-boolean values.

## 3) Validate Python env

```powershell
.\.venv\Scripts\python.exe -V
.\.venv\Scripts\python.exe manage.py check
```

## 4) Migrations

### Test settings (SQLite in-memory)

```powershell
.\.venv\Scripts\python.exe manage.py migrate --settings=hackaton.test_settings
```

### Production settings (PostgreSQL from `.env`)

```powershell
.\.venv\Scripts\python.exe manage.py migrate
```

If this fails with auth errors, update `DB_USER` / `DB_PASSWORD` in `.env` and
ensure `DB_NAME` exists.

## 5) Operational commands

```powershell
.\.venv\Scripts\python.exe manage.py ira_metrics
.\.venv\Scripts\python.exe manage.py ira_metrics --semester 2024-I

.\.venv\Scripts\python.exe manage.py check_overdue_alerts --dry-run
.\.venv\Scripts\python.exe manage.py check_overdue_alerts

.\.venv\Scripts\python.exe manage.py retrain_models --dry-run
.\.venv\Scripts\python.exe manage.py retrain_models
.\.venv\Scripts\python.exe manage.py retrain_models --layer academic
.\.venv\Scripts\python.exe manage.py retrain_models --force-activate
```

## 6) Excel import and risk detection

Teacher upload (validate + persist + score):

```powershell
.\.venv\Scripts\python.exe manage.py import_teacher_excel --file C:\path\teachers_2026_I.xlsx
```

What happens:

1. File is validated against Template v1.
2. Student + Academic + Attendance data are upserted.
3. `score_student()` runs for affected student-semester pairs.
4. Alerts are created/updated for `risk_level >= medium`.

Prerequisite: at least one active trained model per layer (run `train_model` or
`retrain_models` first).

