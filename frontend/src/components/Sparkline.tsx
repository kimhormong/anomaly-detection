import type { AnomalyEvent } from "../types/anomaly";
import type { TrendConfig } from "../types/config";

const WIDTH = 240;
const HEIGHT = 56;

/** Lightweight SVG trend line of the moving average with threshold guides. */
export default function Sparkline({
  events,
  config,
}: {
  events: AnomalyEvent[];
  config: TrendConfig | null;
}) {
  if (events.length < 2)
    return <div className="sparkline sparkline-empty">Not enough data</div>;
  const values = events.map((e) => e.moving_average ?? e.score);
  const hasThresholds =
    !!config &&
    Number.isFinite(config.warning_threshold) &&
    Number.isFinite(config.critical_threshold);
  const max =
    Math.max(...values, hasThresholds ? config.critical_threshold * 1.1 : 0) ||
    1;
  const min = Math.min(0, ...values);
  const y = (v: number) => HEIGHT - 2 - ((v - min) / (max - min)) * (HEIGHT - 4);
  const x = (i: number) => (i / (values.length - 1)) * WIDTH;
  const points = values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`);
  return (
    <svg
      className="sparkline"
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      {hasThresholds && (
        <>
          <line
            className="sparkline-warning"
            x1={0}
            x2={WIDTH}
            y1={y(config.warning_threshold)}
            y2={y(config.warning_threshold)}
          />
          <line
            className="sparkline-critical"
            x1={0}
            x2={WIDTH}
            y1={y(config.critical_threshold)}
            y2={y(config.critical_threshold)}
          />
        </>
      )}
      <polygon
        className="sparkline-area"
        points={`0,${HEIGHT} ${points.join(" ")} ${WIDTH},${HEIGHT}`}
      />
      <polyline className="sparkline-line" points={points.join(" ")} />
    </svg>
  );
}
