# Renew Skin Clinic — new build

Patient and treatment platform for Renew Aesthetics, built from scratch. Features merge into
`develop`; `main` holds released code.

- Requirements, features and tasks: [Docs/MASTER-PRD.md](Docs/MASTER-PRD.md)
- Tables and columns, with the source field of the current application: [Docs/DATA_DICTIONARY.md](Docs/DATA_DICTIONARY.md)
- Working rules for contributors and coding assistants: [CLAUDE.md](CLAUDE.md)

Stack: React 19, TypeScript, Vite, Tailwind 4 · FastAPI, SQLAlchemy 2, Alembic, Pydantic 2 ·
PostgreSQL (outside Docker).

## Backend (local, without Docker)

Needs Python 3.12 and a PostgreSQL server with two empty databases, for example `renew_dev` and
`renew_test`.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
copy .env.example .env          # then fill in the database addresses and JWT_SECRET
.\.venv\Scripts\alembic.exe upgrade head          # migrations are always a separate step
.\.venv\Scripts\python.exe -m app.cli bootstrap --org-code REN --org-name "Renew Aesthetics" `
    --branch-code TVM --branch-name "Trivandrum" --username admin --full-name "Administrator"
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --port 8030 --reload
```

`bootstrap` asks for the administrator's password at the prompt; it is never an argument.
API documentation (development only): http://127.0.0.1:8030/api/v1/docs

Checks, as the pipeline runs them:

```powershell
.\.venv\Scripts\ruff.exe check . ; .\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\mypy.exe app scripts
.\.venv\Scripts\python.exe -m pytest --cov=app     # uses TEST_DATABASE_URI (*_test), rebuilt every run
.\.venv\Scripts\python.exe scripts\gen_data_dictionary.py   # after any model change
```

## Screens (local)

Needs Node 22 or later. The screens call the API only at `/api/v1`; in development Vite passes
it to the API on port 8030.

```powershell
cd frontend
npm ci
npm run dev            # http://localhost:5180 (the API must be running)
npm run lint ; npm run typecheck ; npm test ; npm run build
```

Browser checks at desktop, tablet and mobile widths (both servers running, a test account with
invented data):

```powershell
npx playwright install chromium        # once
$env:E2E_LOGIN="..."; $env:E2E_PASSWORD="..."; $env:E2E_SCREENSHOTS="C:\temp\shots"; npm run e2e
```

The UI gallery at http://localhost:5180/dev/ui shows every shared component (development only).

Ports for this build: API 8030, web 5180 (the earlier app keeps 8022 and 5175).
