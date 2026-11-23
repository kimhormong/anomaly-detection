# Industrial anomaly system

A monorepo for industrial visual anomaly monitoring. Jetson devices perform model
inference; FastAPI ingests the results and serves the React frontend. The frontend
never connects directly to QuestDB.

```text
industrial-anomaly-system/
├── backend/                 FastAPI, Python dependencies, tests, image storage
│   ├── app/
│   ├── tests/
│   ├── storage/anomalies/    Local development uploads (ignored by Git)
│   ├── pyproject.toml
│   ├── uv.lock
│   ├── Dockerfile
│   └── .env.example
├── frontend/                React + TypeScript + Vite dashboard
│   ├── src/config/api.ts    Central REST, WebSocket and image URL helpers
│   ├── public/
│   ├── package.json
│   ├── package-lock.json
│   ├── vite.config.ts
│   ├── Dockerfile
│   └── .env.example
├── docker-compose.yml
└── docker-compose.dev.yml   Optional local-development override
```

## Backend development

Requires Python 3.12+, uv, and a running QuestDB instance. Start QuestDB from the
repository root if needed:

```bash
docker compose up -d questdb
```

Then:

```bash
cd backend
cp .env.example .env
uv sync
uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Uvicorn is the existing project's supported development command; the optional
FastAPI CLI is not required. Python dependencies and the single Python environment
belong exclusively to backend/. Open http://localhost:8000/docs for API docs.

Backend settings retain their existing APP_ prefix:

- APP_QUESTDB_DSN: PGWire connection string; localhost for local Python, questdb
  service hostname inside Compose.
- APP_IMAGE_ROOT: storage/anomalies in backend/. Its built-in default is anchored
  to the backend directory, so uploads stay backend-controlled even if launched
  from another working directory.
- APP_CORS_ORIGINS: JSON array of permitted frontend origins, including
  http://localhost:5173. No wildcard origins are used.

The existing ingestion, history, trend calculations, device/configuration routes,
WebSocket, image routes, and health endpoints are preserved. See
[backend API guide](backend/README.md) for API examples and trend semantics.

## Frontend development

Use Node.js 22.12+ (22.x) or Node 24+ and npm; see
[Vite's runtime requirements](https://vite.dev/guide/).

```bash
cd frontend
cp .env.example .env
npm install
npm run dev
```

Open http://localhost:5173 for the per-device monitoring dashboard.
Trend configuration is available at /settings/trend. See
[frontend guide](frontend/README.md) for connection behavior and verification.
Build with npm run build and preview with npm run preview.

Frontend configuration is separate from backend configuration:

```dotenv
VITE_API_BASE_URL=http://localhost:8000
VITE_WS_BASE_URL=ws://localhost:8000
```

The centralized module frontend/src/config/api.ts exposes URL helpers and endpoint
constants. REST requests target /api/v1/...; the anomaly stream is /ws/anomalies.
Resolve stored /images/... paths with apiUrl(image_url). No database credentials
or QuestDB URLs belong in frontend code or VITE_ variables (which are public).
Restart Vite after changing its environment.

## Full Docker environment

From the repository root:

```bash
docker compose up --build
```

| Service | Address | Purpose |
| --- | --- | --- |
| Frontend | http://localhost:5173 | Built React app served by nginx |
| FastAPI | http://localhost:8000 | REST, images, WebSocket, OpenAPI |
| QuestDB console | http://localhost:9000 | Local administration only |
| QuestDB PGWire | localhost:8812 | Local backend development/tests |

QuestDB host ports bind to 127.0.0.1. The backend connects to questdb:8812 on the
Compose network, using the existing PGWire protocol. No Redis or PostgreSQL is
included. Browser requests use the publicly reachable backend address, not the
Docker hostname backend. For remote access, set VITE_API_BASE_URL and
VITE_WS_BASE_URL in the shell before building, and update backend CORS origins in
Compose to match the frontend's actual origin. Vite embeds URLs at build time;
changing container environment alone after a build does not change them.

Named volumes questdb and images persist database data and uploaded images.
The images volume now mounts at /srv/storage with the same anomalies/ subdirectory,
so existing volume contents and /images/... URLs remain compatible. The repository
folder and Compose project name are unchanged, preserving existing volume names.
If you previously used a custom Compose project name, continue passing the same
-p name. Do not use docker compose down -v unless you intend to delete data.

No host uploads directory existed during this migration. If importing older local
files, move the contents of uploads/anomalies/ into backend/storage/anomalies/;
do not put images under frontend/public/. The optional development override is
still available as docker-compose.dev.yml, but root Compose already exposes the
local QuestDB ports.

## Verification

```bash
cd backend
uv sync --group dev
uv run pytest -q
uv run ruff check app tests main.py
uv run ruff format --check app tests main.py
```

Opt-in real database test (writes unique test-device records):

```bash
cd backend
TEST_QUESTDB_DSN='host=localhost port=8812 user=admin password=quest dbname=qdb' \
  uv run pytest -q tests/test_questdb_integration.py
```

```bash
cd frontend
npm ci
npm run typecheck
npm test
npm run build
```

From the repository root:

```bash
docker compose config --quiet
curl http://localhost:8000/health
curl http://localhost:8000/health/db
```

The backend remains a single-worker deployment. Authentication and durable alert
notifications remain future work; consult the backend
guide for existing operational boundaries. Keep local .env files and uploaded
images out of version control; commit both dependency lockfiles.

## Jetson simulator (PUAD v2 Final TensorRT)

Use the [simulator](simulator/README.md) to run live **PUAD v2 Final** TensorRT inference (`FP16` Teacher + `INT8` Student & AutoEncoder) across all 20 dataset categories (15 MVTec AD + 5 MVTec LOCO AD, one device per category) and stream real scores and inspection images through FastAPI:

```bash
/home/dear/Desktop/ml_env/bin/python -m simulator.main --categories all --mode mixed --interval 1
```

It registers missing category devices (`jetson_bottle` .. `jetson_splicing_connectors`) and sends signed `raw_score` + shifted-sigmoid `normalized_score` (`0.75` = category F1-max threshold for `NG`, `0.50–0.74` = `Warning`, `< 0.50` = `OK`) along with real dataset inspection images exclusively through FastAPI.
