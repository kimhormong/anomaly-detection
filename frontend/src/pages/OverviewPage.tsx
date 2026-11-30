import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useDevices } from "../hooks/useDevices";
import { useAnomalyWebSocket } from "../hooks/useAnomalyWebSocket";
import { getAnomaliesByDevice } from "../services/anomalyApi";
import { getTrendConfigs } from "../services/configApi";
import { errorMessage } from "../services/apiClient";
import { mergeEvents, type AnomalyEvent } from "../types/anomaly";
import type { TrendConfig } from "../types/config";
import DeviceTile from "../components/DeviceTile";
import Pagination from "../components/Pagination";
import { Icon } from "../components/Icon";
import {
  DEFAULT_FLEET_PAGE_SIZE,
  FLEET_PAGE_SIZES,
  FLEET_SAMPLE_LIMIT,
  pageOf,
  configFor,
  countFleet,
  fleetState,
  sortFleet,
  type FleetDevice,
  type FleetState,
} from "../utils/fleet";

const summaryItems: { state: FleetState; label: string; tone: string }[] = [
  { state: "CRITICAL", label: "NG", tone: "critical" },
  { state: "WARNING", label: "Warning", tone: "warning" },
  { state: "DEGRADING", label: "Degrading", tone: "degrading" },
  { state: "STALE", label: "Stale", tone: "unknown" },
  { state: "NORMAL", label: "Normal", tone: "normal" },
  { state: "NO_DATA", label: "No data", tone: "unknown" },
];

export default function OverviewPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedSize = Number(searchParams.get("size"));
  const pageSize = (FLEET_PAGE_SIZES as readonly number[]).includes(
    requestedSize,
  )
    ? requestedSize
    : DEFAULT_FLEET_PAGE_SIZE;
  const {
    devices,
    setSelected,
    loading: devicesLoading,
    error: devicesError,
    reload,
  } = useDevices();
  const [events, setEvents] = useState<Record<string, AnomalyEvent[]>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [configs, setConfigs] = useState<TrendConfig[]>([]);
  const [loading, setLoading] = useState(false);
  const [revision, setRevision] = useState(0);
  const [now, setNow] = useState(() => Date.now());

  const resync = useCallback(() => setRevision((v) => v + 1), []);
  const onEvent = useCallback((event: AnomalyEvent) => {
    setEvents((previous) => ({
      ...previous,
      [event.device_id]: mergeEvents(previous[event.device_id] ?? [], [
        event,
      ]).slice(-FLEET_SAMPLE_LIMIT),
    }));
  }, []);
  const { connection } = useAnomalyWebSocket(onEvent, resync);

  // Keep "last seen" labels and stale detection current.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 10_000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    const timer = setInterval(resync, 30_000);
    return () => clearInterval(timer);
  }, [resync]);

  useEffect(() => {
    if (!devices.length) return;
    const controller = new AbortController();
    setLoading(true);
    const configsRequest = getTrendConfigs(controller.signal)
      .then((values) => {
        if (!controller.signal.aborted) setConfigs(values);
      })
      .catch(() => {
        // Thresholds are decorative here; tiles still render without them.
      });
    const historyRequests = devices.map((device) =>
      getAnomaliesByDevice(
        device.device_id,
        { limit: FLEET_SAMPLE_LIMIT },
        controller.signal,
      )
        .then((rows) => {
          if (controller.signal.aborted) return;
          setEvents((previous) => ({
            ...previous,
            [device.device_id]: mergeEvents(
              previous[device.device_id] ?? [],
              rows,
            ).slice(-FLEET_SAMPLE_LIMIT),
          }));
          setErrors(({ [device.device_id]: _, ...rest }) => rest);
        })
        .catch((e) => {
          if (!controller.signal.aborted)
            setErrors((previous) => ({
              ...previous,
              [device.device_id]: errorMessage(e),
            }));
        }),
    );
    Promise.allSettled([configsRequest, ...historyRequests]).then(() => {
      if (!controller.signal.aborted) {
        setLoading(false);
        setNow(Date.now());
      }
    });
    return () => controller.abort();
  }, [devices, revision]);

  const fleet: FleetDevice[] = useMemo(
    () =>
      sortFleet(
        devices.map((device) => {
          const rows = events[device.device_id] ?? [];
          const latest = rows.at(-1) ?? null;
          return {
            device,
            events: rows,
            latest,
            config: configFor(device.device_id, configs),
            state: fleetState(latest, now),
            error: errors[device.device_id],
          };
        }),
      ),
    [devices, events, configs, errors, now],
  );
  const counts = countFleet(fleet);
  // Counts above cover every device; only the tiles are paged.
  const visible = pageOf(
    fleet,
    Number(searchParams.get("page") ?? "1"),
    pageSize,
  );
  function setPage(page: number, size = pageSize) {
    const next: Record<string, string> = {};
    if (page > 1) next.page = String(page);
    if (size !== DEFAULT_FLEET_PAGE_SIZE) next.size = String(size);
    setSearchParams(next);
  }

  function open(deviceId: string) {
    setSelected(deviceId);
    navigate("/dashboard");
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>
            Fleet overview<span className="heading-dot">.</span>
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

      <div className="fleet-summary" aria-label="Fleet status summary">
        <span className="fleet-total">
          <strong>{devices.length}</strong>{" "}
          {devices.length === 1 ? "device" : "devices"}
        </span>
        {summaryItems
          .filter(
            (s) =>
              counts[s.state] > 0 ||
              ["CRITICAL", "WARNING", "NORMAL"].includes(s.state),
          )
          .map((s) => (
            <span
              key={s.state}
              className={`fleet-chip ${counts[s.state] ? s.tone : "fleet-chip-zero"}`}
            >
              <span className="status-dot" />
              {s.label} <strong>{counts[s.state]}</strong>
            </span>
          ))}
        <div className={`connection ${connection}`}>
          <span className="status-dot" />
          {connection === "connected"
            ? "Live stream connected"
            : connection === "connecting"
              ? "Connecting to live stream…"
              : "Live connection lost. Reconnecting…"}
        </div>
        {fleet.length > DEFAULT_FLEET_PAGE_SIZE && (
          <label className="control-label fleet-page-size">
            <select
              aria-label="Devices per page"
              value={pageSize}
              onChange={(event) => setPage(1, Number(event.target.value))}
            >
              {FLEET_PAGE_SIZES.map((size) => (
                <option key={size} value={size}>
                  {size} per page
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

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

      {fleet.length > 0 && (
        <ul
          className="fleet-grid"
          aria-label="Devices"
          aria-busy={loading || devicesLoading}
        >
          {visible.items.map((item) => (
            <DeviceTile
              key={item.device.device_id}
              item={item}
              now={now}
              open={open}
            />
          ))}
        </ul>
      )}
      {visible.totalPages > 1 && (
        <div className="fleet-pagination">
          <Pagination
            pageNumber={visible.page}
            totalPages={visible.totalPages}
            loading={false}
            label="Device pages"
            onPage={(page) => {
              setPage(page);
              window.scrollTo({ top: 0, behavior: "smooth" });
            }}
            summary={`Devices ${visible.first.toLocaleString()}–${(visible.first + visible.items.length - 1).toLocaleString()} of ${fleet.length.toLocaleString()}`}
          />
        </div>
      )}
    </>
  );
}
