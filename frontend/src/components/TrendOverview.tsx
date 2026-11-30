import { useMemo } from "react";
import type { AnomalyEvent } from "../types/anomaly";
import { summarizeTrend } from "../utils/trendSummary";

export default function TrendOverview({ events }: { events: AnomalyEvent[] }) {
  const summary = useMemo(() => summarizeTrend(events), [events]);
  const peakTime = summary.peak
    ? new Date(summary.peak.timestamp).toLocaleTimeString(undefined, {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      })
    : null;
  return (
    <dl className="trend-stats" aria-label="Selected range overview">
      <div>
        <dt>Peak</dt>
        <dd>
          {summary.peak?.score.toFixed(3) ?? "—"}
          {peakTime && <small>at {peakTime}</small>}
        </dd>
      </div>
      <div className={summary.counts.WARNING ? "trend-stat-warning" : ""}>
        <dt>Warning</dt>
        <dd>{summary.counts.WARNING.toLocaleString()}</dd>
      </div>
      <div className={summary.counts.CRITICAL ? "trend-stat-critical" : ""}>
        <dt>NG</dt>
        <dd>{summary.counts.CRITICAL.toLocaleString()}</dd>
      </div>
    </dl>
  );
}
