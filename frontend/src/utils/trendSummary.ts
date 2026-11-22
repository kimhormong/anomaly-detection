import {
  anomalyStatuses,
  type AnomalyEvent,
  type AnomalyStatus,
} from "../types/anomaly";

export function summarizeTrend(events: AnomalyEvent[]) {
  const counts = Object.fromEntries(
    anomalyStatuses.map((status) => [status, 0]),
  ) as Record<AnomalyStatus, number>;
  let peak: AnomalyEvent | undefined;
  let average = 0;
  for (const event of events) {
    counts[event.status] += 1;
    average += event.score / events.length;
    if (!peak || event.score > peak.score) peak = event;
  }
  return { average: events.length ? average : undefined, peak, counts };
}
