import { Link } from "react-router-dom";
import { alertTitle, useAlerts } from "../hooks/useAlerts";
import { alertDataLink } from "../utils/alertLink";

const tone = { critical: "critical", warning: "warning", stale: "unknown" };

// Pop-ups for newly raised alerts, bottom right; each fades on its own.
export default function AlertToasts() {
  const { toasts, dismissToast, acknowledge } = useAlerts();
  if (!toasts.length) return null;
  return (
    <div className="alert-toasts" role="region" aria-label="New alerts">
      {toasts.map((alert) => (
        <div
          key={alert.id}
          className={`alert-toast alert-toast-${tone[alert.kind]}`}
          role="alert"
        >
          <div className="alert-toast-body">
            <strong>{alertTitle[alert.kind]}</strong>
            <p>{alert.message}</p>
            <div className="alert-toast-actions">
              <Link
                to={alertDataLink(alert)}
                title="Device data around the time of this alert"
                onClick={() => dismissToast(alert.id)}
              >
                View data
              </Link>
              <button
                type="button"
                className="text-button"
                onClick={() => void acknowledge(alert.id)}
              >
                Acknowledge
              </button>
            </div>
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Dismiss alert"
            onClick={() => dismissToast(alert.id)}
          >
            ✕
          </button>
        </div>
      ))}
    </div>
  );
}
