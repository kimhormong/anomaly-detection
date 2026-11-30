import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  Link,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { useDevices } from "../hooks/useDevices";
import {
  DEFAULT_EVENT_PAGE_SIZE,
  EVENT_PAGE_SIZES,
  eventsCsvUrl,
  getDeviceAnalysis,
  getDeviceEvents,
} from "../services/anomalyApi";
import { getTrendConfig } from "../services/configApi";
import { errorMessage } from "../services/apiClient";
import type {
  DeviceAnalysis,
  InspectionImage,
  InspectionRecord,
  Verdict,
} from "../types/anomaly";
import DeviceAnalysisPanel from "../components/DeviceAnalysisPanel";
import ReviewButtons from "../components/ReviewButtons";
import {
  isRollingRange,
  localInput,
  rangeLabels,
  rangeOptions,
  ranges,
  type RollingRange,
} from "../utils/timeRange";
import type { TrendConfig } from "../types/config";
import DeviceSelector from "../components/DeviceSelector";
import ImagePreview from "../components/ImagePreview";
import Pagination from "../components/Pagination";
import DeviceViewToggle from "../components/DeviceViewToggle";
import { Icon } from "../components/Icon";

const fmt = (value: number | null | undefined, digits = 4) =>
  typeof value === "number" && Number.isFinite(value)
    ? value.toFixed(digits)
    : "—";

// datetime-local values are wall-clock time in the viewer's zone.
export function localInputToIso(value: string): string | undefined {
  if (!value) return undefined;
  const time = Date.parse(value);
  return Number.isFinite(time) ? new Date(time).toISOString() : undefined;
}

// How long to wait after the last date edit before reloading.
export const RANGE_DEBOUNCE_MS = 500;

// Why a From/To pair can't be applied, or "" when it can.
export function rangeError(from: string, to: string): string {
  const start = from ? Date.parse(from) : null;
  const end = to ? Date.parse(to) : null;
  if (Number.isNaN(start) || Number.isNaN(end)) return "Enter a complete date.";
  if (start !== null && end !== null && start > end)
    return "From must be before To.";
  return "";
}

export type DataRange = "all" | RollingRange | "custom";

// The API start/end for a range, worked out at request time so "Last hour"
// always means the hour before now.
export function rangeQuery(
  range: DataRange,
  from: string,
  to: string,
  now = Date.now(),
): { start_time?: string; end_time?: string } {
  if (range === "custom")
    return { start_time: localInputToIso(from), end_time: localInputToIso(to) };
  if (range === "all") return {};
  return { start_time: new Date(now - ranges[range]).toISOString() };
}

export default function DeviceDataPage() {
  const { deviceId = "" } = useParams();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const sortOrder = searchParams.get("sort") === "asc" ? "asc" : "desc";
  const imagesOnly = searchParams.get("show") === "images";
  const requestedSize = Number(searchParams.get("size"));
  const pageSize = (EVENT_PAGE_SIZES as readonly number[]).includes(
    requestedSize,
  )
    ? requestedSize
    : DEFAULT_EVENT_PAGE_SIZE;
  const requestedPage = Number(searchParams.get("page") ?? "1");
  const pageNumber =
    Number.isSafeInteger(requestedPage) &&
    requestedPage >= 1 &&
    requestedPage <= 1000000000
      ? requestedPage
      : 1;
  const rangeParam = searchParams.get("range");
  const range: DataRange =
    rangeParam === "custom" || isRollingRange(rangeParam) ? rangeParam : "all";
  const from = searchParams.get("from") ?? "";
  const to = searchParams.get("to") ?? "";
  // product_id prefix of one image, set by selecting a problem image.
  const product = searchParams.get("product") ?? "";
  const [draftFrom, setDraftFrom] = useState(from);
  const [draftTo, setDraftTo] = useState(to);
  const [revision, setRevision] = useState(0);
  const {
    devices,
    setSelected,
    loading: devicesLoading,
    error: devicesError,
    reload,
  } = useDevices();
  const [items, setItems] = useState<InspectionRecord[]>([]);
  const [config, setConfig] = useState<TrendConfig | null>(null);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<InspectionImage | null>(null);
  const [analysis, setAnalysis] = useState<DeviceAnalysis | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(true);
  const [analysisError, setAnalysisError] = useState("");
  // Bumped after a review is saved, so the accuracy figures pick it up.
  const [analysisRevision, setAnalysisRevision] = useState(0);
  function setRowReview(anomalyId: string, verdict: Verdict | null) {
    setItems((rows) =>
      rows.map((row) =>
        row.id === anomalyId ? { ...row, review: verdict } : row,
      ),
    );
  }
  const tableSection = useRef<HTMLElement>(null);
  const request = useRef<AbortController | null>(null);
  const pagination = useRef<HTMLDivElement>(null);
  const paginationTop = useRef<number | null>(null);

  useEffect(() => {
    setDraftFrom(from);
    setDraftTo(to);
  }, [from, to]);

  // Dates apply on their own once the user pauses, so there's no Apply button.
  const draftError = rangeError(draftFrom, draftTo);
  useEffect(() => {
    if (
      range !== "custom" ||
      draftError ||
      (draftFrom === from && draftTo === to)
    )
      return;
    const timer = window.setTimeout(
      () => update({ page: "1", from: draftFrom, to: draftTo }),
      RANGE_DEBOUNCE_MS,
    );
    return () => window.clearTimeout(timer);
    // update() is left out on purpose: it changes every render and would keep
    // resetting the timer. It reads the URL state when the timer fires.
  }, [range, draftFrom, draftTo, from, to, draftError]);

  function update(changes: Record<string, string>) {
    const next = {
      page: String(pageNumber),
      sort: sortOrder,
      size: String(pageSize),
      show: imagesOnly ? "images" : "",
      range: range === "all" ? "" : range,
      from: range === "custom" ? from : "",
      to: range === "custom" ? to : "",
      product,
      ...changes,
    };
    setSearchParams(
      Object.fromEntries(Object.entries(next).filter(([, v]) => v !== "")),
    );
  }

  function goToPage(page: number) {
    if (page === pageNumber) return;
    paginationTop.current =
      pagination.current?.getBoundingClientRect().top ?? null;
    update({ page: String(page) });
  }

  useLayoutEffect(() => {
    if (loading || paginationTop.current === null || !pagination.current)
      return;
    // Keep the controls under the pointer even when the last page is shorter.
    const delta =
      pagination.current.getBoundingClientRect().top - paginationTop.current;
    window.scrollBy(0, delta);
    paginationTop.current = null;
  }, [items, loading]);

  const load = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError("");
    try {
      const page = await getDeviceEvents(
        deviceId,
        {
          page: pageNumber,
          limit: pageSize,
          sort: sortOrder,
          ...rangeQuery(range, from, to),
          has_image: imagesOnly || undefined,
          product: product || undefined,
        },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setItems(page.items);
      setTotal(page.total);
      setTotalPages(page.total_pages);
    } catch (e) {
      if (!controller.signal.aborted) {
        setItems([]);
        setError(errorMessage(e));
      }
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [
    deviceId,
    pageNumber,
    pageSize,
    sortOrder,
    range,
    from,
    to,
    imagesOnly,
    product,
  ]);

  // The analysis follows the device and date range, not the table's own filters.
  useEffect(() => {
    if (!deviceId) return;
    const controller = new AbortController();
    setAnalysisLoading(true);
    setAnalysisError("");
    getDeviceAnalysis(deviceId, rangeQuery(range, from, to), controller.signal)
      .then(setAnalysis)
      .catch((e) => {
        if (controller.signal.aborted) return;
        setAnalysis(null);
        setAnalysisError(errorMessage(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setAnalysisLoading(false);
      });
    return () => controller.abort();
  }, [deviceId, range, from, to, revision, analysisRevision]);

  useEffect(() => {
    setItems([]);
    setConfig(null);
    paginationTop.current = null;
    if (!deviceId) return;
    const controller = new AbortController();
    getTrendConfig(deviceId, controller.signal)
      .then(setConfig)
      .catch(() => {});
    return () => controller.abort();
  }, [deviceId, revision]);

  useEffect(() => {
    void load();
    return () => request.current?.abort();
  }, [load, revision]);
  useEffect(() => {
    if (devices.some((device) => device.device_id === deviceId))
      setSelected(deviceId);
  }, [devices, deviceId, setSelected]);
  const name =
    devices.find((device) => device.device_id === deviceId)?.name ?? deviceId;
  const filtered = range !== "all";
  // Same rows the table shows, across every page.
  const exportQuery = {
    sort: sortOrder,
    ...rangeQuery(range, from, to),
    has_image: imagesOnly || undefined,
    product: product || undefined,
  } as const;
  // Selecting the image already shown clears the filter again.
  function selectImage(image: string) {
    update({ page: "1", product: image === product ? "" : image });
    tableSection.current?.scrollIntoView({ behavior: "smooth" });
  }
  const productName =
    analysis?.problem_images.find((p) => p.image === product)?.name ??
    product.replace(/_$/, "");
  const firstRow = (pageNumber - 1) * pageSize + 1;

  return (
    <>
      <Link className="gallery-back-link" to="/dashboard">
        <Icon name="chevron" size={16} />
        Back to dashboard
      </Link>
      <div className="page-heading">
        <div>
          <h1>
            All device data<span className="heading-dot">.</span>
          </h1>
        </div>
        <button
          type="button"
          className="button button-secondary"
          disabled={loading}
          onClick={() => {
            reload();
            update({ page: "1" });
            setRevision((value) => value + 1);
          }}
        >
          <Icon name="refresh" size={16} />
          Refresh
        </button>
      </div>
      <div className="filter-bar">
        <div className="device-filter-group">
          <DeviceSelector
            devices={devices}
            value={deviceId}
            onChange={(id) =>
              navigate(
                `/devices/${encodeURIComponent(id)}/data?${new URLSearchParams(
                  Object.entries({
                    sort: sortOrder,
                    size: String(pageSize),
                    show: imagesOnly ? "images" : "",
                    range: range === "all" ? "" : range,
                    from: range === "custom" ? from : "",
                    to: range === "custom" ? to : "",
                  }).filter(([, v]) => v),
                )}`,
              )
            }
            loading={devicesLoading}
          />
          <DeviceViewToggle deviceId={deviceId} current="data" />
        </div>
        <label className="control-label">
          Historical range
          <select
            value={range}
            onChange={(event) => {
              const next = event.target.value as DataRange;
              if (next === "custom") {
                // Start from the last hour, like the Dashboard does.
                const end = new Date();
                const start = new Date(end.getTime() - ranges["1h"]);
                update({
                  page: "1",
                  range: next,
                  from: from || localInput(start),
                  to: to || localInput(end),
                });
              } else {
                update({
                  page: "1",
                  range: next === "all" ? "" : next,
                  from: "",
                  to: "",
                });
              }
            }}
          >
            <option value="all">All time</option>
            {rangeOptions.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
            <option value="custom">{rangeLabels.custom}</option>
          </select>
        </label>
      </div>
      {range === "custom" && (
        <div className="custom-range">
          <label className="control-label">
            From (local time)
            <input
              type="datetime-local"
              value={draftFrom}
              max={draftTo || undefined}
              aria-invalid={Boolean(draftError) || undefined}
              onChange={(event) => setDraftFrom(event.target.value)}
            />
          </label>
          <label className="control-label">
            To (local time)
            <input
              type="datetime-local"
              value={draftTo}
              min={draftFrom || undefined}
              aria-invalid={Boolean(draftError) || undefined}
              onChange={(event) => setDraftTo(event.target.value)}
            />
          </label>
          {draftError && (
            <p className="error-text" role="alert">
              {draftError}
            </p>
          )}
        </div>
      )}
      {devicesError && (
        <div className="notice error-notice" role="alert">
          {devicesError} <button onClick={reload}>Retry devices</button>
        </div>
      )}
      {error && (
        <div className="notice error-notice" role="alert">
          {error} <button onClick={() => void load()}>Try again</button>
        </div>
      )}
      <DeviceAnalysisPanel
        analysis={analysis}
        loading={analysisLoading}
        error={analysisError}
        selectedImage={product}
        onSelectImage={(image) => selectImage(image.image)}
        onSelectPointImage={selectImage}
      />
      <section
        className="panel archive-panel"
        aria-busy={loading}
        ref={tableSection}
      >
        <div className="section-heading">
          <div>
            <div className="section-title">
              <Icon name="table" />
              <h2>{name}</h2>
              <span className="count-badge">
                {total.toLocaleString()}{" "}
                {imagesOnly ? "with images" : "measurements"}
              </span>
            </div>
            <p>
              {imagesOnly
                ? filtered
                  ? "Measurements with a saved image in the selected range"
                  : "Every measurement with a saved image"
                : filtered
                  ? "Measurements in the selected range"
                  : "Every measurement"}
              , exactly as the device sent it.
            </p>
            {product && (
              <p className="data-product-filter">
                Showing only image <code>{productName}</code>
                <button
                  type="button"
                  className="text-button"
                  onClick={() => update({ page: "1", product: "" })}
                >
                  Show all images
                </button>
              </p>
            )}
          </div>
          <div className="data-table-controls">
            <label className="control-label">
              <select
                aria-label="Show rows"
                value={imagesOnly ? "images" : "all"}
                onChange={(event) =>
                  update({
                    page: "1",
                    show: event.target.value === "images" ? "images" : "",
                  })
                }
              >
                <option value="all">All rows</option>
                <option value="images">Only rows with images</option>
              </select>
            </label>
            <label className="control-label">
              <select
                aria-label="Rows per page"
                value={pageSize}
                onChange={(event) =>
                  update({ page: "1", size: event.target.value })
                }
              >
                {EVENT_PAGE_SIZES.map((size) => (
                  <option key={size} value={size}>
                    {size} per page
                  </option>
                ))}
              </select>
            </label>
            <label className="control-label">
              <select
                aria-label="Sort by measurement time"
                value={sortOrder}
                onChange={(event) =>
                  update({ page: "1", sort: event.target.value })
                }
              >
                <option value="desc">Newest first</option>
                <option value="asc">Oldest first</option>
              </select>
            </label>
            <details className="export-menu">
              <summary
                className="button button-secondary"
                aria-disabled={!total || undefined}
              >
                <Icon name="download" size={16} />
                Export
              </summary>
              <div className="export-menu-list" role="menu">
                {(
                  [
                    [
                      "xlsx",
                      "Excel (.xlsx)",
                      "Typed columns, filters and an About sheet",
                    ],
                    ["csv", "CSV (.csv)", "Plain text for any tool"],
                  ] as const
                ).map(([format, label, hint]) => (
                  <a
                    key={format}
                    role="menuitem"
                    href={eventsCsvUrl(deviceId, exportQuery, format)}
                    download
                    onClick={(event) =>
                      event.currentTarget
                        .closest("details")
                        ?.removeAttribute("open")
                    }
                  >
                    <strong>{label}</strong>
                    <span>{hint}</span>
                  </a>
                ))}
                <p className="export-menu-note">
                  All {total.toLocaleString()} matching rows, not just this
                  page.
                </p>
              </div>
            </details>
          </div>
        </div>
        <div className="data-table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">Timestamp</th>
                <th scope="col">Product ID</th>
                <th scope="col" className="numeric">
                  Raw score
                </th>
                <th scope="col" className="numeric">
                  Normalized score
                </th>
                <th scope="col" className="numeric">
                  Latency
                </th>
                <th scope="col">Model name</th>
                <th scope="col">Model version</th>
                <th scope="col">Image</th>
                <th scope="col">Review</th>
              </tr>
            </thead>
            <tbody>
              {items.map((record) => (
                <tr key={record.id}>
                  <td>
                    <time dateTime={record.timestamp}>
                      {new Date(record.timestamp).toLocaleString()}
                    </time>
                  </td>
                  <td className="data-table-product">
                    {record.product_id || "—"}
                  </td>
                  <td className="numeric">{fmt(record.raw_score)}</td>
                  <td className="numeric">{fmt(record.normalized_score)}</td>
                  <td className="numeric">
                    {typeof record.latency_ms === "number"
                      ? `${record.latency_ms.toFixed(1)} ms`
                      : "—"}
                  </td>
                  <td className="data-table-muted">
                    {record.model_name || "—"}
                  </td>
                  <td className="data-table-muted">{record.model_version}</td>
                  <td>
                    {record.image_url ? (
                      <button
                        type="button"
                        className="text-button"
                        onClick={() =>
                          setPreview({
                            id: record.id,
                            device_id: record.device_id,
                            timestamp: record.timestamp,
                            score: record.normalized_score ?? record.raw_score,
                            image_url: record.image_url,
                          })
                        }
                      >
                        View
                      </button>
                    ) : (
                      <span className="data-table-muted">—</span>
                    )}
                  </td>
                  <td>
                    <ReviewButtons
                      compact
                      deviceId={record.device_id}
                      anomalyId={record.id}
                      value={record.review ?? null}
                      onChange={(verdict) => setRowReview(record.id, verdict)}
                      onSaved={() => setAnalysisRevision((v) => v + 1)}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {!loading && !items.length && (
            <div className="data-table-empty">
              <strong>
                {error
                  ? "Data could not be loaded"
                  : imagesOnly
                    ? filtered
                      ? "No measurements with images in this range"
                      : "No measurements with images for this device"
                    : filtered
                      ? "No measurements in this range"
                      : "No measurements recorded for this device"}
              </strong>
              <p>
                {error
                  ? "Retry the request to load this device's data."
                  : imagesOnly
                    ? "Choose All rows to see every measurement."
                    : "Measurements will appear here as the device submits results."}
              </p>
            </div>
          )}
        </div>
        <Pagination
          ref={pagination}
          pageNumber={pageNumber}
          totalPages={totalPages}
          loading={loading}
          label="Data pages"
          onPage={goToPage}
          summary={
            loading
              ? `Loading page ${pageNumber}…`
              : items.length
                ? `Rows ${firstRow.toLocaleString()}–${(firstRow + items.length - 1).toLocaleString()} of ${total.toLocaleString()}`
                : `${total.toLocaleString()} ${imagesOnly ? "measurements with images" : "measurements"}`
          }
        />
      </section>
      {preview && (
        <ImagePreview
          event={preview}
          config={config}
          close={() => setPreview(null)}
          onReviewed={(anomalyId, verdict) => {
            setRowReview(anomalyId, verdict);
            setAnalysisRevision((v) => v + 1);
          }}
        />
      )}
    </>
  );
}
