# Industrial anomaly monitoring backend

FastAPI receives Jetson measurements, stores raw scores in QuestDB, saves optional
images on disk, computes configurable trends, and serves React through REST and
WebSocket. No model inference runs here.

## Run

With Docker Engine/Desktop running:

```bash
docker compose -f ../docker-compose.yml up --build -d
```

Interactive API documentation: http://localhost:8000/docs.
The root Compose stack also serves the frontend on 5173 and exposes QuestDB
console/PGWire on loopback for local administration. The frontend uses only FastAPI.
Separate named volumes preserve images and database data. The backend container
runs as a non-root user with exactly one worker.

Local development with Python 3.12+ and uv:

```bash
uv sync --group dev
cp .env.example .env
docker compose -f ../docker-compose.yml -f ../docker-compose.dev.yml up -d questdb
uv run uvicorn app.main:app --reload
```

Settings use Pydantic Settings with the APP_ prefix; see `.env.example`.
CORS origins must be a JSON array. Schema initialization runs at startup and
fails startup if QuestDB is unavailable. Existing schemas are not migrated.

## First measurement

Register devices before submitting measurements:

```bash
curl -X POST http://localhost:8000/api/v1/devices \
  -H 'Content-Type: application/json' \
  -d '{"device_id":"jetson_01","name":"Inspection line 1"}'

curl -X POST http://localhost:8000/api/v1/anomalies \
  -F device_id=jetson_01 \
  -F timestamp=2026-11-02T17:20:00.123Z \
  -F product_id=P00125 \
  -F raw_score=0.82 \
  -F normalized_score=0.76 \
  -F model_name=efficientad \
  -F model_version=v1 \
  -F latency_ms=18.4
```

Add `-F image=@/path/to/anomaly.jpg` for an image. Omit unused optional fields
rather than sending strings like null. Multipart fields are flat, with no JSON
wrapper. URL-encoded forms also work without an image. HTTP 201 returns a record
ID, measurement, optional image URL, metrics, status, and effective config version.

Timestamps require a timezone and are converted to UTC with microsecond precision.
Scores and latency must be finite; latency is nonnegative, raw scores may be signed
(e.g., standardized z-scores), and normalized scores are in [0,1].
Device IDs use letters, digits, underscores and hyphens, up to 64 characters.
The ID `default` is reserved. Disabled devices reject ingestion with HTTP 409.
Images are verified as JPEG, PNG or WebP independently of supplied names/MIME.
Default size limit is 10 MiB; decompression bombs are rejected. Filenames use
`device_id/UTC-date/UUID.extension`. Image retrieval checks resolved paths remain
inside the storage root. QuestDB stores URLs only. Failed persistence triggers
best-effort file cleanup.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/v1/anomalies` | Multipart ingestion |
| GET | `/api/v1/anomalies` | Recent/time-filtered history |
| GET | `/api/v1/anomalies/{device_id}` | Device history |
| GET / POST | `/api/v1/devices` | List/register devices |
| GET / PUT | `/api/v1/devices/{device_id}` | Read/replace device settings |
| GET | `/api/v1/config/trend` | Explicit configs plus default |
| GET / PUT | `/api/v1/config/trend/{device_id}` | Effective config/replace override |
| GET / PUT | `/api/v1/config/trend/default` | Global default |
| GET / PUT | `/api/v1/config/dashboard` | Shared dashboard preferences |
| GET | `/health` | API and writable image storage |
| GET | `/health/db` | QuestDB connectivity |
| GET | `/images/{path}` | Stored image |
| WS | `/ws/anomalies` | Live measurements/status |

History accepts `device_id`, `start_time`, `end_time`, `limit` (1–10000, default
100), `status`, and `has_image`. Time bounds are inclusive. Results are JSON
arrays, newest first, ordered by `(timestamp, id)`. Use `has_image=true` for
image-bearing records.

```bash
curl -G http://localhost:8000/api/v1/anomalies/jetson_01 \
  --data-urlencode start_time=2026-11-02T00:00:00Z \
  --data-urlencode end_time=2026-11-03T00:00:00Z \
  --data-urlencode limit=100

curl -X PUT http://localhost:8000/api/v1/config/trend/jetson_01 \
  -H 'Content-Type: application/json' \
  -d '{"ma_window":20,"roc_window":5,"warning_threshold":0.5,"critical_threshold":0.75,"degrading_roc_threshold":0.01,"enabled":true}'
```

Config PUTs replace settings, applying model defaults for omitted fields. Device
overrides take precedence over global defaults. Reading a device without an
override returns its effective config with `device_id: default`. Built-in defaults
have version 0; saved scopes start at version 1. Config/device changes are
append-only snapshots. Dashboard configuration is shared, not per-user.

## Trend semantics

- Selected score: normalized score when present, including zero; otherwise raw
  score. Keep score scales consistent across a device's models/configuration.
- MA: mean of the latest ma_window scores in event-time order, with partial
  windows for new devices.
- ROC: `(current_MA - MA_n_samples_ago) / n`, where n is the smaller of roc_window
  and available preceding sample count. Units are score per sample, not per
  second. First-sample ROC is zero. RateCalculator supports alternative formulas.
- Status priority: CRITICAL when MA >= critical threshold; else WARNING when
  MA >= warning threshold; else DEGRADING when ROC > degrading_roc_threshold;
  else NORMAL. Disabled analysis still returns metrics but reports NORMAL.
- Warning must be lower than critical. Windows are sample counts from 1 to 1000.
- History recalculates using current effective settings and warms up MA/ROC from
  raw samples preceding the selected range. Stored raw measurements remain the
  source of truth. Historical statuses are not immutable alert events.
- Late arrivals are accepted. Their live event describes their event-time
  position. Later history queries incorporate them into subsequent metrics;
  clients should refresh their visible range after a late event.

Unfiltered recent history reads only the requested latest records. Status/image
filters scan a bounded candidate range (default 10000 records); oversized ranges
return 422 history_range_too_large. Narrow the time/device range. Extreme groups
of equal timestamps can return ambiguous_history_boundary instead of incomplete
metrics. Downsampling and paginated scans can be added behind service interfaces.

## WebSocket and edge integration

Connect to `ws://localhost:8000/ws/anomalies`. Each message has `type: anomaly`
and the ingestion response fields, including id, device_id, timestamp, score,
moving_average, rate_of_change, status, image_url, and config_version.
Broadcasts occur only after successful persistence. Per-client bounded queues
isolate ingestion from dashboard sends. Overflow emits `type: resync_required`;
refetch the visible range through REST. Reconnects also require a history refresh;
WebSocket is not a durable replay log. Browser WebSocket origins use the CORS
allowlist. React always communicates through FastAPI, never directly to QuestDB.

Jetson network operations must run outside the inference thread, consuming a
bounded queue or durable local outbox. Use timeouts, backoff, and an explicit
queue overflow policy. The HTTP endpoint waits for persistence; it cannot make a
blocking edge caller asynchronous. Retries create separate measurements; request
deduplication is not implemented yet.

## Architecture and deployment boundaries

API routing, Pydantic contracts, business services, database repositories, and
configuration/logging live in separate modules. Repository is a protocol so future
PostgreSQL adapters can own device/configuration metadata while QuestDB retains
measurements. ImageService can move to object storage; WebSocketHub is the live
messaging boundary.

This first implementation reads bounded raw context for live trends instead of
keeping authoritative in-memory scores, favoring correctness after restarts,
late events, and config updates. PGWire inserts and non-WAL tables provide immediate
read-after-write visibility. One application lock serializes mutations and
trend/history processing. Run one worker and one instance. Redis coordination and
pubsub are needed before horizontal scaling. For higher throughput, add pooling,
batching, and benchmark ILP/WAL with explicit visibility semantics. QuestDB
supports PGWire inserts for lower-volume ingestion:
[QuestDB PGWire documentation](https://questdb.com/docs/connect/compatibility/pgwire/overview/).

Initial scope has no authentication, authorization, retention jobs, or durable
alert delivery. Deploy within a trusted network until those are added. Filesystem
and database writes are not transactional together; process crashes or ambiguous
network failures may require orphan-file reconciliation. Existing tables must
match the shipped schema, including non-WAL mode.

Errors use a consistent envelope:

```json
{"error":{"code":"unknown_device","message":"Device is not registered"}}
```

Validation errors are 422 with safe field locations/messages. Database/storage
failures are 503. Internal SQL errors are logged, not returned. Logs are JSON;
successful per-frame requests are DEBUG. Config changes and WebSocket lifecycle
are INFO.

## Verification

```bash
uv run pytest -q
uv run ruff check app tests main.py
uv run ruff format --check app tests main.py
```

API tests inject an in-memory repository and exercise FastAPI requests, images,
trend history, failures, and WebSocket delivery. Opt-in integration tests create
tables and unique device records in a test QuestDB instance and verify PGWire
persistence, timestamps, and null handling:

```bash
TEST_QUESTDB_DSN='host=localhost port=8812 user=admin password=quest dbname=qdb' \
  uv run pytest -q tests/test_questdb_integration.py
```

Integration tests are skipped if TEST_QUESTDB_DSN is unset. Live Docker/QuestDB
verification requires a running Docker daemon.

## Paginated device image archive

GET /api/v1/anomalies/{device_id}/images returns all-time image-bearing records
for one registered device. Query parameters: limit (1–100, default 24) and an
optional opaque cursor from the previous page. The response is
`{"items": [...], "next_cursor": "..."}`; next_cursor is null at the end. Each item
includes the raw measurement, image URL, and selected score (normalized when
present, otherwise raw). No derived trend status is implied.

Images are filtered in QuestDB before applying the page limit. Pagination uses
the exact UTC timestamp and record ID, preserving microseconds and correctly
handling equal timestamps. It is independent of the bounded trend-history scan.
New uploads are visible after refreshing the first page; cursors browse older
records without duplicating items that share a timestamp. Missing devices return
404; malformed or wrong-device cursors return 422.

Numbered pagination is also available: pass page (1-based) and limit. The response
is {items, page, total, total_pages}. The gallery uses this mode to jump directly
to any page. Cursor requests remain supported for existing clients; page and
cursor cannot be combined. New uploads can shift numbered page boundaries;
refresh returns to page 1 to see the latest images.

Numbered image pages accept sort=desc (default) or sort=asc, ordering by capture
timestamp and record ID before pagination. Invalid sort values return 422.

## Apply trend settings to all devices

PUT /api/v1/config/trend accepts TrendConfigInput and applies it to every
registered device, then saves the default for future devices. It replaces
existing overrides without changing device enabled flags. The response contains
default_config and applied_devices. Existing per-device and default-only PUT
endpoints retain their behavior. Writes run under the application mutation lock.
QuestDB does not make these snapshots a shared transaction: on storage failure,
503 configuration_apply_incomplete reports how many device writes finished,
and the operation can be retried.
