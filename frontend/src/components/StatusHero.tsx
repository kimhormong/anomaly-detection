import { statusMeta, type AnomalyEvent } from "../types/anomaly";
import type { TrendConfig } from "../types/config";

const shortLabel: Record<AnomalyEvent["status"], string> = {
  NORMAL: "Normal",
  DEGRADING: "Degrading",
  WARNING: "Warning",
  CRITICAL: "NG",
};

const clampPercent = (value: number) => Math.min(100, Math.max(0, value));

function distanceText(value: number, config: TrendConfig) {
  const { warning_threshold: warning, critical_threshold: critical } = config;
  if (value < warning) return `${(warning - value).toFixed(3)} below Warning`;
  if (value < critical) return `${(critical - value).toFixed(3)} below NG`;
  return `${(value - critical).toFixed(3)} above NG`;
}

export default function StatusHero({
  current,
  config,
  deviceLabel,
  emptyLabel,
  emptyNote,
  gaugeNote,
  staleFor,
}: {
  current: AnomalyEvent | null;
  config: TrendConfig | null;
  deviceLabel?: string;
  emptyLabel: string;
  emptyNote: string;
  gaugeNote: string;
  /** Human-readable silence duration (e.g. "7m") when live data has stopped. */
  staleFor?: string;
}) {
  const status = current?.status;
  const stale = !!current && !!staleFor;
  const tone = stale ? "stale" : status ? statusMeta[status].tone : "unknown";
  const disabled = !!config && !config.enabled;
  const value = current ? (current.moving_average ?? current.score) : undefined;
  // Only draw the gauge when both thresholds are present and valid.
  const thresholds =
    config &&
    Number.isFinite(config.warning_threshold) &&
    Number.isFinite(config.critical_threshold)
      ? config
      : null;

  const scaleMax = thresholds
    ? Math.max(thresholds.critical_threshold * 1.25, (value ?? 0) * 1.05) || 1
    : 1;
  const pct = (v: number) => clampPercent((v / scaleMax) * 100);

  return (
    <section
      className={`status-hero status-hero-${tone}`}
      aria-label="Current inspection status"
    >
      <div className="status-hero-main">
        <p className="status-hero-eyebrow">
          Inspection status
          {deviceLabel && (
            <>
              <span className="separator">·</span>
              {deviceLabel}
            </>
          )}
        </p>
        <div className="status-hero-label" role="status" aria-live="polite">
          <span className="status-hero-dot" aria-hidden="true" />
          {stale
            ? `No data for ${staleFor}`
            : status
              ? shortLabel[status]
              : emptyLabel}
        </div>
        <p className="status-hero-note">
          {stale && current ? (
            <>
              Device has stopped reporting. Last status was{" "}
              <strong
                className={`stale-last ${statusMeta[current.status].tone}`}
              >
                {shortLabel[current.status]}
              </strong>
            </>
          ) : current ? (
            disabled ? (
              "Trend analysis is disabled — status stays Normal"
            ) : (
              statusMeta[current.status].description
            )
          ) : (
            emptyNote
          )}
          {current && (
            <>
              <span className="separator">·</span>
              {stale && "Last measurement "}
              <time dateTime={current.timestamp}>
                {new Date(current.timestamp).toLocaleTimeString()}
              </time>
              <span className="separator">·</span>
              {stale ? "Last score " : "Latest score "}
              <strong className="status-hero-score">
                {current.score.toFixed(3)}
              </strong>
            </>
          )}
        </p>
      </div>

      <div className="status-hero-gauge">
        {thresholds ? (
          <>
            <div className="gauge-readout">
              <span>
                {stale ? "Last moving average" : "Moving average"}{" "}
                <strong>{value !== undefined ? value.toFixed(3) : "—"}</strong>
              </span>
              {value !== undefined && (
                <span className="gauge-distance">
                  {distanceText(value, thresholds)}
                </span>
              )}
            </div>
            <div
              className="gauge-track"
              role="meter"
              aria-label="Moving average relative to thresholds"
              aria-valuemin={0}
              aria-valuemax={Number(scaleMax.toFixed(3))}
              aria-valuenow={
                value !== undefined ? Number(value.toFixed(3)) : undefined
              }
            >
              <span
                className="gauge-zone gauge-zone-normal"
                style={{ width: `${pct(thresholds.warning_threshold)}%` }}
              />
              <span
                className="gauge-zone gauge-zone-warning"
                style={{
                  left: `${pct(thresholds.warning_threshold)}%`,
                  width: `${pct(thresholds.critical_threshold) - pct(thresholds.warning_threshold)}%`,
                }}
              />
              <span
                className="gauge-zone gauge-zone-critical"
                style={{
                  left: `${pct(thresholds.critical_threshold)}%`,
                  right: 0,
                }}
              />
              {value !== undefined && (
                <span
                  className="gauge-marker"
                  style={{ left: `${pct(value)}%` }}
                />
              )}
            </div>
            <div className="gauge-scale">
              <span
                style={{ left: `${pct(thresholds.warning_threshold)}%` }}
                className="gauge-tick gauge-tick-warning"
              >
                Warning {thresholds.warning_threshold.toFixed(2)}
              </span>
              <span
                style={{ left: `${pct(thresholds.critical_threshold)}%` }}
                className="gauge-tick gauge-tick-critical"
              >
                NG {thresholds.critical_threshold.toFixed(2)}
              </span>
            </div>
          </>
        ) : (
          <p className="gauge-empty">
            {config && !thresholds ? "Thresholds not configured" : gaugeNote}
          </p>
        )}
      </div>
    </section>
  );
}
