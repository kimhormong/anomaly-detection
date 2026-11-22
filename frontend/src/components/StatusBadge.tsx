import { statusMeta, type AnomalyStatus } from "../types/anomaly";
export default function StatusBadge({
  status,
  emptyLabel = "Awaiting data",
}: {
  status?: AnomalyStatus;
  emptyLabel?: string;
}) {
  if (!status)
    return <span className="status-badge unknown">{emptyLabel}</span>;
  const meta = statusMeta[status];
  return (
    <span className={`status-badge ${meta.tone}`}>
      <span className="status-dot" />
      {meta.label}
    </span>
  );
}
