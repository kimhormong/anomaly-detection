import { statusMeta } from "../types/anomaly";
import {
  elapsed,
  relativeTime,
  type FleetDevice,
  type FleetState,
} from "../utils/fleet";
import { Link } from "react-router-dom";
import Sparkline from "./Sparkline";
import { Icon } from "./Icon";

const stateLabel: Record<FleetState, string> = {
  CRITICAL: "NG",
  WARNING: "Warning",
  DEGRADING: "Degrading",
  NORMAL: "Normal",
  STALE: "Stale",
  NO_DATA: "No data",
};

const stateTone = (state: FleetState) =>
  state === "STALE" || state === "NO_DATA" ? "unknown" : statusMeta[state].tone;

const fmt = (value?: number) => (value === undefined ? "—" : value.toFixed(3));

export default function DeviceTile({
  item,
  now,
  open,
}: {
  item: FleetDevice;
  now: number;
  open: (deviceId: string) => void;
}) {
  const { device, latest, state, config, events, error } = item;
  const tone = stateTone(state);
  return (
    <li className="device-tile-item">
      <button
        type="button"
        className={`device-tile device-tile-${tone} ${state === "STALE" ? "device-tile-stale" : ""} ${device.enabled ? "" : "device-tile-disabled"}`}
        onClick={() => open(device.device_id)}
        aria-label={`${device.name}: ${stateLabel[state]}. Open dashboard`}
      >
        <div className="device-tile-head">
          <div className="device-tile-name">
            <strong>{device.name}</strong>
            <span>{device.device_id}</span>
          </div>
          <span className={`status-badge ${tone}`}>
            <span className="status-dot" />
            {stateLabel[state]}
          </span>
        </div>

        <div className="device-tile-values">
          <div>
            <span>Latest score</span>
            <strong>{fmt(latest?.score)}</strong>
          </div>
          <div>
            <span>Moving avg</span>
            <strong>{fmt(latest?.moving_average)}</strong>
          </div>
        </div>

        <Sparkline events={events} config={config} />

        <div className="device-tile-foot">
          {error ? (
            <span className="error-text">Unable to load: {error}</span>
          ) : latest ? (
            <>
              <span>
                {state === "STALE" ? "No data for " : "Last seen "}
                <time dateTime={latest.timestamp}>
                  {state === "STALE"
                    ? elapsed(latest.timestamp, now)
                    : relativeTime(latest.timestamp, now)}
                </time>
              </span>
              {state === "STALE" && (
                <span className="device-tile-last">
                  Last status: {statusMeta[latest.status].label}
                </span>
              )}
            </>
          ) : (
            <span>No measurements recorded yet</span>
          )}
          {!device.enabled && <span className="device-tile-off">Disabled</span>}
        </div>
      </button>
      <div className="device-tile-links">
        <Link
          to={`/devices/${encodeURIComponent(device.device_id)}/data`}
          aria-label={`View all data for ${device.name}`}
        >
          <Icon name="table" size={14} />
          Data
        </Link>
        <Link
          to={`/devices/${encodeURIComponent(device.device_id)}/images`}
          aria-label={`View images for ${device.name}`}
        >
          <Icon name="image" size={14} />
          Images
        </Link>
      </div>
    </li>
  );
}
