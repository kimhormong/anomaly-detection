import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useDevices } from "../hooks/useDevices";
import { useAnomalyWebSocket } from "../hooks/useAnomalyWebSocket";
import { getAnomaliesByDevice } from "../services/anomalyApi";
import { getTrendConfig } from "../services/configApi";
import { errorMessage } from "../services/apiClient";
import { mergeEvents, type AnomalyEvent } from "../types/anomaly";
import type { TrendConfig } from "../types/config";
import StatusHero from "../components/StatusHero";
import AnomalyChart from "../components/AnomalyChart";
import TrendOverview from "../components/TrendOverview";
import DeviceSelector from "../components/DeviceSelector";
import RecentAnomalies from "../components/RecentAnomalies";
import { Icon } from "../components/Icon";
import { elapsed, isStale } from "../utils/fleet";
import { isFlaggedScore } from "../types/anomaly";
import {
  localInput,
  rangeLabels,
  rangeOptions,
  ranges,
} from "../utils/timeRange";
// Newest images fetched to look for flagged ones; up to FLAGGED_SHOWN are shown.
const IMAGE_CANDIDATES = 200;
const FLAGGED_SHOWN = 4;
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
  // Header slot where the chart renders its view controls.
  const [toolbarEl, setToolbarEl] = useState<HTMLDivElement | null>(null);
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
          .slice(-IMAGE_CANDIDATES),
      );
    },
    [range, applied, resync],
  );
  const { connection, malformedCount } = useAnomalyWebSocket(onEvent, resync);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 10_000);
    return () => clearInterval(timer);
  }, []);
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
        { ...query, has_image: true, limit: IMAGE_CANDIDATES },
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
              .slice(-IMAGE_CANDIDATES),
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
  // Newest first; judged by each image's own score, not the moving average.
  const flagged = [...images]
    .reverse()
    .filter((image) => isFlaggedScore(image.score, config));
  // Staleness only applies to live (rolling) ranges; custom ranges are historical.
  const staleFor =
    current && range !== "custom" && isStale(current.timestamp, now)
      ? elapsed(current.timestamp, now)
      : undefined;
  const emptyStatus = error ? "Unavailable" : loading ? "Loading…" : "No data";
  return (
    <div className="dashboard-page">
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
            {rangeOptions.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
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
      <StatusHero
        current={current}
        config={config}
        deviceLabel={device?.name}
        staleFor={staleFor}
        emptyLabel={emptyStatus}
        emptyNote={
          error
            ? "Unable to load the selected range"
            : loading
              ? "Loading selected range…"
              : "No measurements in selected range"
        }
        gaugeNote={
          !selected
            ? "Select a device to view thresholds"
            : configError
              ? `Thresholds unavailable: ${configError}`
              : "Loading thresholds…"
        }
      />
      <section className="panel trend-panel">
        <div className="section-heading trend-heading">
          <div>
            <div className="section-title">
              <Icon name="pulse" />
              <h2>Score trend</h2>
            </div>
            <p>
              {device ? device.name : "Select a device to view measurements"}
              <span className="separator">·</span>
              {rangeLabels[range]}
              <span className="separator">·</span>
              {visibleHistory.length.toLocaleString()} measurements
            </p>
          </div>
          <div ref={setToolbarEl} className="trend-toolbar-slot" />
        </div>
        {(configError || visibleHistory.length >= 10000) && (
          <div className="trend-notes">
            {configError && (
              <p className="error-text">
                Thresholds unavailable: {configError}
              </p>
            )}
            {visibleHistory.length >= 10000 && (
              <p>
                Showing the latest 10,000 measurements — narrow the range for
                full detail.
              </p>
            )}
          </div>
        )}
        <TrendOverview events={visibleHistory} />
        <div className="chart-container">
          <AnomalyChart
            key={`${selected}:${range}:${range === "custom" ? applied.start + ":" + applied.end : "rolling"}`}
            events={visibleHistory}
            config={config}
            start={bounds.start}
            end={bounds.end}
            toolbarTarget={toolbarEl}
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
      </section>
      <section className="panel">
        <div className="section-heading">
          <div>
            <div className="section-title">
              <Icon name="image" />
              <h2>Flagged images</h2>
              <span className="count-badge">{flagged.length}</span>
            </div>
            <p>
              Latest images whose own score reached the Warning or NG threshold.
            </p>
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
          events={flagged}
          config={config}
          loading={loading || (!config && !configError && !!selected)}
          error={imageError}
          limit={FLAGGED_SHOWN}
          scoreBadges
          emptyTitle="No flagged images in this range"
          emptyDescription="Images appear here when an inspection's score reaches the Warning threshold."
        />
      </section>
    </div>
  );
}
