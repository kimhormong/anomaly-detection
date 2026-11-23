import { useMemo } from "react";
import type { AnomalyEvent } from "../types/anomaly";
import { summarizeTrend } from "../utils/trendSummary";

export default function TrendOverview({ events }: { events: AnomalyEvent[] }) {
  const summary = useMemo(() => summarizeTrend(events), [events]);
  return (
    <div className="trend-overview" aria-label="Selected range overview">
      <p className="trend-overview-scope">
        {events.length >= 10000
          ? "Overview of latest 10,000 measurements — narrow the range for full coverage"
          : "Selected-range overview"}
      </p>
      <dl>
        <div>
          <dt>Average score</dt>
          <dd>{summary.average?.toFixed(3) ?? "—"}</dd>
        </div>
        <div>
          <dt>Peak score</dt>
          <dd>{summary.peak?.score.toFixed(3) ?? "—"}</dd>
        </div>
        <div>
          <dt>Warning measurements</dt>
          <dd className={summary.counts.WARNING ? "overview-warning" : ""}>
            {summary.counts.WARNING.toLocaleString()}
          </dd>
        </div>
        <div>
          <dt>NG (Not Good) measurements</dt>
          <dd className={summary.counts.CRITICAL ? "overview-critical" : ""}>
            {summary.counts.CRITICAL.toLocaleString()}
          </dd>
        </div>
      </dl>
    </div>
  );
}
