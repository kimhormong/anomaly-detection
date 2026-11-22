# Inspect frontend

React, TypeScript, Vite, React Router, and ECharts dashboard for the existing
FastAPI backend. There are no direct QuestDB connections or production data mocks.

## Develop

Requires Node 22.12+ (22.x) or Node 24+.

```bash
npm install
cp .env.example .env
npm run dev
```

Open http://localhost:5173. Start the backend separately or use root Docker
Compose. REST and WebSocket origins are configured independently with
VITE_API_BASE_URL and VITE_WS_BASE_URL; restart Vite after changing environment
variables. Docker embeds these public values at build time.

## Appearance

Precision Light is the default theme. Use the header’s Dark mode / Light mode
button to switch appearances. The selection is saved in browser local storage
and shared across tabs; toggling also updates chart axes, tooltips, and series.
The toggle works for the current visit even when browser storage is unavailable.

## Pages

- `/`: per-device current score, MA, ROC, status, historical/live chart, and recent
  saved images. Presets cover 10 and 30 minutes, 1 hour and 24 hours. Custom date inputs
  use the browser's local time and send ISO timestamps with a timezone to FastAPI.
- `/settings/trend`: specific-device or all-device application for all backend trend
  settings, including the degrading ROC threshold. Saving a device that inherits
  defaults creates an override. All devices replaces existing device overrides
  and sets the default for future devices. Critical must be strictly greater than warning;
  windows must be integer sample counts from 1 through 1000.

The settings scope can be changed independently of the dashboard's selected
device. Device registration remains a backend operation; this UI does not monitor
device connectivity or provide device management.

## Data and connection behavior

REST is authoritative for device records, configuration, history, and image lists.
Metric cards and inspection status use the latest measurement within the selected
device and historical range. Empty ranges show dashes and No data; loading and
request failures have separate placeholders.
Chart history is bounded at 10000 points; narrow the range if the limit is reached.
Image filtering may return the backend's range-size error; narrowing the time
range resolves it. Image URLs are resolved once through the configured FastAPI
origin, and failed thumbnails show an unavailable state instead of broken images.

The native WebSocket hook reconnects with capped exponential backoff and jitter.
It validates incoming messages, filters by the selected device, and updates current
metrics and rolling charts. On connection/reconnection or resync_required, REST
history is refreshed. Late events trigger a refresh so downstream metrics are
recomputed by FastAPI. Historical custom ranges remain fixed; live measurements update cards, charts
and images only when their timestamps fall inside the selected range. REST also refreshes every 30 seconds.
No inference, moving-average calculations, or status decisions run in React.

Statuses and their visual labels live in src/types/anomaly.ts. API URLs live in
src/config/api.ts; request handling lives in src/services/. Request timeouts,
empty states, loading feedback and safe backend errors are handled explicitly.

## Verify

```bash
npm run typecheck
npm test
npm run build
```

Tests use isolated fake transports to check reconnects, malformed messages,
resynchronization, late-event ordering, image URL resolution, and REST payloads.
The application itself always uses the configured real FastAPI endpoints.

Browser integration was checked against the local Compose stack using the clearly
labeled `Frontend integration check` device (ui_check_956ec241) and synthetic
measurements/images submitted through FastAPI. These are verification fixtures,
not real inspection results; there is no automatic demo-data seeding in the app.

## Device image archive

Use **View all images** in the dashboard’s Recent anomaly images section to open
/devices/:deviceId/images. The archive is independent of the dashboard time range
and retrieves the selected device’s complete image history in pages of 8.
Use numbered pages, Previous and Next to browse older images; switch devices with the selector,
and Refresh images to see new uploads. Thumbnails open the existing full-size
preview. Recorded scores and capture timestamps are shown; historical trend
statuses are not attached to the archive because they depend on configuration.

The API is GET /api/v1/anomalies/{device_id}/images with page and limit query parameters. Page numbers are kept in the URL for reload and browser navigation.
No 10000-measurement scan cap applies to the image archive.

Use Sort by capture time to choose descending (newest first) or ascending
(oldest first). Sorting applies across the entire archive, not just visible
thumbnails, resets to page 1, and is kept in the URL during page navigation.

## Applying configuration

On Trend settings, choose Specific device or All devices in Apply configuration
to. Specific device updates only the selected Jetson. All devices updates every
registered device (including disabled devices and existing overrides) and saves
the future-device default. A partial storage failure is reported explicitly;
retrying completes the application. Applying all uses PUT /api/v1/config/trend,
not the legacy default-only endpoint.

## Score trend overview

The score panel includes selected-range average and peak scores, and counts of
measurements classified WARNING or CRITICAL by FastAPI. These counts are samples,
not distinct incidents. Summaries use displayed records; when the 10000-row cap
is reached, narrow the range for full coverage. No status thresholds are
recalculated in React.

The larger chart includes shaded warning/critical regions, a peak marker, an
interactive legend, and a full-range navigator. Fit data zooms to the available
measurements (helpful when a long selected range has sparse data). Full range
restores the selected time range. Expand chart provides more vertical space.
Live data refreshes preserve zoom; changing devices or ranges resets the view.
Ordinary mouse-wheel scrolling no longer zooms the chart accidentally.
