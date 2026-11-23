import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useDevices } from "../hooks/useDevices";
import { useAnomalyWebSocket } from "../hooks/useAnomalyWebSocket";
import { getAnomaliesByDevice } from "../services/anomalyApi";
import { getTrendConfig } from "../services/configApi";
import { errorMessage } from "../services/apiClient";
import { mergeEvents, statusMeta, type AnomalyEvent } from "../types/anomaly";
import type { TrendConfig } from "../types/config";
import MetricCard from "../components/MetricCard";
import StatusBadge from "../components/StatusBadge";
import AnomalyChart from "../components/AnomalyChart";
import TrendOverview from "../components/TrendOverview";
import DeviceSelector from "../components/DeviceSelector";
import RecentAnomalies from "../components/RecentAnomalies";
import { Icon } from "../components/Icon";
const ranges = {
  "5m": 5 * 60000,
  "30m": 30 * 60000,
  "1h": 3600000,
  "2h": 2 * 3600000,
  "4h": 4 * 3600000,
  "24h": 86400000,
};
const format = (value?: number, signed = false) =>
  value === undefined
    ? "—"
    : `${signed && value > 0 ? "+" : ""}${value.toFixed(3)}`;
const localInput = (date: Date) =>
  new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
export default function DashboardPage() {
  const {
    devices,
    selected,
    setSelected,
    loading: devicesLoading,
    error: devicesError,
    reload,
  } = useDevices();
  const [range, setRange] = useState<keyof typeof ranges | "custom">("1h");
  const [customStart, setCustomStart] = useState(() =>
    localInput(new Date(Date.now() - 3600000)),
  );
  const [customEnd, setCustomEnd] = useState(() => localInput(new Date()));
  const [applied, setApplied] = useState({ start: 0, end: 0 });
  const [rangeError, setRangeError] = useState("");
  const [revision, setRevision] = useState(0);
  const [bounds, setBounds] = useState({
    start: Date.now() - 3600000,
    end: Date.now(),
  });
  const [history, setHistory] = useState<AnomalyEvent[]>([]);
  const [images, setImages] = useState<AnomalyEvent[]>([]);
  const [config, setConfig] = useState<TrendConfig | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [imageError, setImageError] = useState("");
  const [configError, setConfigError] = useState("");
  const liveBuffer = useRef<AnomalyEvent[]>([]);
  const latestTimestamp = useRef(-Infinity);
  const activeBounds = useRef(bounds);
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const resync = useCallback(() => setRevision((v) => v + 1), []);
  const onEvent = useCallback(
    (event: AnomalyEvent) => {
      if (event.device_id !== selectedRef.current) return;
      liveBuffer.current = mergeEvents(liveBuffer.current, [event]).slice(
        -10000,
      );
      const end = range === "custom" ? applied.end : Date.now();
      const start = range === "custom" ? applied.start : end - ranges[range];
      if (range === "custom" && !applied.start) return;
      const inRange = (row: AnomalyEvent) =>
        Date.parse(row.timestamp) >= start && Date.parse(row.timestamp) <= end;
      // Events outside the selected range must not affect its metrics or status.
      if (!inRange(event)) return;
      const timestamp = Date.parse(event.timestamp);
      if (timestamp < latestTimestamp.current) resync();
      latestTimestamp.current = Math.max(latestTimestamp.current, timestamp);
      activeBounds.current = { start, end };
      setBounds({ start, end });
      setHistory((previous) =>
        mergeEvents(previous, [event]).filter(inRange).slice(-10000),
      );
      setImages((previous) =>
        mergeEvents(previous, event.image_url ? [event] : [])
          .filter(inRange)
          .slice(-8),
      );
    },
    [range, applied, resync],
  );
  const { connection, malformedCount } = useAnomalyWebSocket(onEvent, resync);
  useEffect(() => {
    const timer = setInterval(resync, 30000);
    return () => clearInterval(timer);
  }, [resync]);
  useEffect(() => {
    setConfig(null);
    setHistory([]);
    setImages([]);
    liveBuffer.current = [];
    latestTimestamp.current = -Infinity;
  }, [selected]);
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    setConfigError("");
    getTrendConfig(selected, controller.signal)
      .then(setConfig)
      .catch((e) => {
        if (!controller.signal.aborted) setConfigError(errorMessage(e));
      });
    return () => controller.abort();
  }, [selected, revision]);
  useEffect(() => {
    if (!selected || (range === "custom" && !applied.start)) return;
    const controller = new AbortController();
    const end = range === "custom" ? applied.end : Date.now();
    const start = range === "custom" ? applied.start : end - ranges[range];
    activeBounds.current = { start, end };
    setBounds({ start, end });
    setLoading(true);
    setError("");
    setImageError("");
    const query = {
      start_time: new Date(start).toISOString(),
      end_time: new Date(end).toISOString(),
      limit: 10000,
    };
    const inRange = (row: AnomalyEvent) =>
      Date.parse(row.timestamp) >= activeBounds.current.start &&
      Date.parse(row.timestamp) <= activeBounds.current.end;
    Promise.allSettled([
      getAnomaliesByDevice(selected, query, controller.signal)
        .then((rows) => {
          if (controller.signal.aborted) return;
          const merged = mergeEvents(liveBuffer.current, rows)
            .filter(inRange)
            .slice(-10000);
          latestTimestamp.current = merged.length
            ? Date.parse(merged[merged.length - 1].timestamp)
            : -Infinity;
          setHistory(merged);
        })
        .catch((e) => {
          if (!controller.signal.aborted) {
            setHistory([]);
            setError(errorMessage(e));
          }
        }),
      getAnomaliesByDevice(
        selected,
        { ...query, has_image: true, limit: 8 },
        controller.signal,
      )
        .then((rows) => {
          if (controller.signal.aborted) return;
          setImages(
            mergeEvents(
              liveBuffer.current.filter((e) => !!e.image_url && inRange(e)),
              rows,
            )
              .filter(inRange)
              .slice(-8),
          );
        })
        .catch((e) => {
          if (!controller.signal.aborted) {
            setImages([]);
            setImageError(errorMessage(e));
          }
        }),
    ]).then(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [selected, range, applied, revision]);
  function applyCustom() {
    const start = new Date(customStart).getTime(),
      end = new Date(customEnd).getTime();
    if (!Number.isFinite(start) || !Number.isFinite(end) || start >= end) {
      setRangeError("Choose valid dates with the start before the end.");
      return;
    }
    setRangeError("");
    setHistory([]);
    setImages([]);
    setApplied({ start, end });
  }
  const device = devices.find((d) => d.device_id === selected);
  const visibleHistory = history.filter(
    (e) =>
      e.device_id === selected &&
      Date.parse(e.timestamp) >= bounds.start &&
      Date.parse(e.timestamp) <= bounds.end &&
      (range !== "custom" || applied.start !== 0),
  );
  const current = error ? null : (visibleHistory.at(-1) ?? null);
  const emptyStatus = error ? "Unavailable" : loading ? "Loading…" : "No data";
  return (
    <>
      <div className="page-heading">
        <div>
          <h1>
            Anomaly monitoring<span className="heading-dot">.</span>
          </h1>
        </div>
        <button
          className="button button-secondary"
          onClick={() => {
            reload();
            resync();
          }}
        >
          <Icon name="refresh" size={16} />
          Refresh
        </button>
      </div>
      <div className="filter-bar">
        <DeviceSelector
          devices={devices}
          value={selected}
          onChange={setSelected}
          loading={devicesLoading}
        />
        <label className="control-label">
          Historical range
          <select
            value={range}
            onChange={(e) => {
              setRange(e.target.value as typeof range);
              setHistory([]);
              setImages([]);
            }}
          >
            <option value="5m">Last 5 minutes</option>
            <option value="30m">Last 30 minutes</option>
            <option value="1h">Last 1 hour</option>
            <option value="2h">Last 2 hours</option>
            <option value="4h">Last 4 hours</option>
            <option value="24h">Last 24 hours</option>
            <option value="custom">Custom range</option>
          </select>
        </label>
        <div className={`connection ${connection}`}>
          <span className="status-dot" />
          {connection === "connected"
            ? "Live stream connected"
            : connection === "connecting"
              ? "Connecting to live stream…"
              : "Live connection lost. Reconnecting…"}
        </div>
      </div>
      {range === "custom" && (
        <div className="custom-range">
          <label className="control-label">
            From (local time)
            <input
              type="datetime-local"
              value={customStart}
              onChange={(e) => setCustomStart(e.target.value)}
            />
          </label>
          <label className="control-label">
            To (local time)
            <input
              type="datetime-local"
              value={customEnd}
              onChange={(e) => setCustomEnd(e.target.value)}
            />
          </label>
          <button className="button button-primary" onClick={applyCustom}>
            Apply range
          </button>
          {rangeError && (
            <p className="error-text" role="alert">
              {rangeError}
            </p>
          )}
        </div>
      )}
      {devicesError && (
        <div className="notice error-notice" role="alert">
          {devicesError} <button onClick={reload}>Retry devices</button>
        </div>
      )}
      {!devicesLoading && !devicesError && !devices.length && (
        <div className="notice">
          No devices registered. Register a Jetson through the backend device
          API to begin monitoring.
        </div>
      )}
      {malformedCount > 0 && (
        <div className="notice">
          Ignored {malformedCount} malformed live message(s). Valid measurements
          continue to display.
        </div>
      )}
      <section className="metrics" aria-label="Selected range measurements">
        <MetricCard
          label="Latest score"
          value={format(current?.score)}
          note="Latest measurement in selected range"
          accent
        />
        <MetricCard
          label="Moving average"
          value={format(current?.moving_average)}
          note={
            config
              ? `${config.ma_window}-sample moving window`
              : "Configured score average"
          }
        />
        <MetricCard
          label="Rate of change"
          value={format(current?.rate_of_change, true)}
          note={
            config
              ? `Score / sample · ${config.roc_window}-sample window`
              : "Moving-average change per sample"
          }
        />
        <MetricCard
          label="Inspection status"
          value={
            <StatusBadge status={current?.status} emptyLabel={emptyStatus} />
          }
          note={
            current
              ? config && !config.enabled
                ? "Trend analysis is disabled"
                : statusMeta[current.status].description
              : error
                ? "Unable to load the selected range"
                : loading
                  ? "Loading selected range…"
                  : "No measurements in selected range"
          }
        />
      </section>
      <section className="panel trend-panel">
        <div className="section-heading">
          <div>
            <div className="section-title">
              <Icon name="pulse" />
              <h2>Score trend</h2>
            </div>
            <p>
              {device
                ? `${device.name} / ${device.device_id}`
                : "Select a device to view measurements"}
              <span className="separator">·</span>
              {range === "custom"
                ? "Historical view"
                : "Live & historical measurements"}
            </p>
          </div>
        </div>
        {configError && (
          <p className="inline-note error-text">
            Thresholds unavailable: {configError}
          </p>
        )}
        <TrendOverview events={visibleHistory} />
        <div className="chart-container">
          <AnomalyChart
            key={`${selected}:${range}:${range === "custom" ? applied.start + ":" + applied.end : "rolling"}`}
            events={visibleHistory}
            config={config}
            start={bounds.start}
            end={bounds.end}
          />
          {((loading && !visibleHistory.length) ||
            error ||
            !visibleHistory.length) && (
            <div className="chart-overlay" role={error ? "alert" : "status"}>
              <Icon name="pulse" size={28} />
              <strong>
                {error
                  ? "History unavailable"
                  : loading
                    ? "Loading history…"
                    : "No anomaly data available"}
              </strong>
              <p>
                {error ||
                  (range === "custom" && !applied.start
                    ? "Select your dates and apply the range."
                    : "Measurements will appear as devices submit results in this range.")}
              </p>
              {error && (
                <button className="text-button" onClick={resync}>
                  Try again
                </button>
              )}
            </div>
          )}
        </div>
        <div className="panel-footer">
          <span>
            {visibleHistory.length.toLocaleString()} measurements
            {visibleHistory.length >= 10000 &&
              " · Latest 10,000 shown; narrow range for full detail"}
          </span>
          <span>
            Updated{" "}
            {current ? new Date(current.timestamp).toLocaleString() : "—"}
          </span>
        </div>
      </section>
      <section className="panel">
        <div className="section-heading">
          <div>
            <div className="section-title">
              <Icon name="image" />
              <h2>Recent anomaly images</h2>
              <span className="count-badge">{images.length}</span>
            </div>
            <p>Saved inspection images in the selected time range.</p>
          </div>
          <div className="image-section-actions">
            {selected && (
              <Link
                className="view-all-images-link"
                to={`/devices/${encodeURIComponent(selected)}/images`}
              >
                View all images <Icon name="chevron" size={14} />
              </Link>
            )}
          </div>
        </div>
        <RecentAnomalies
          events={[...images].reverse()}
          config={config}
          loading={loading}
          error={imageError}
        />
      </section>
    </>
  );
}
