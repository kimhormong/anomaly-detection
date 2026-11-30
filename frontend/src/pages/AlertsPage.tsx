import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { alertTitle, useAlerts } from "../hooks/useAlerts";
import { useDevices } from "../hooks/useDevices";
import { getAlerts } from "../services/alertApi";
import { errorMessage } from "../services/apiClient";
import type { Alert } from "../types/anomaly";
import { relativeTime } from "../utils/fleet";
import { alertDataLink } from "../utils/alertLink";
import {
  desktopAlertState,
  disableDesktopAlerts,
  enableDesktopAlerts,
  type DesktopAlertState,
} from "../utils/desktopAlerts";
import { Icon } from "../components/Icon";

const tone = { critical: "critical", warning: "warning", stale: "unknown" };

const desktopText: Record<DesktopAlertState, string> = {
  on: "Desktop notifications are on. New alerts show even when this tab isn't in view.",
  off: "Get a desktop notification for new alerts when this tab isn't in view.",
  denied:
    "Notifications are blocked for this site. Allow them in your browser's site settings to turn them on.",
  unsupported: "This browser doesn't support desktop notifications.",
};

export default function AlertsPage() {
  const { open, openCount, acknowledge, acknowledgeAll, revision } =
    useAlerts();
  const { devices } = useDevices();
  const [view, setView] = useState<"open" | "all">("open");
  const [all, setAll] = useState<Alert[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [desktop, setDesktop] = useState(desktopAlertState);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (view !== "all") return;
    const controller = new AbortController();
    getAlerts("all", controller.signal)
      .then((list) => setAll(list.items))
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorMessage(e));
      });
    return () => controller.abort();
  }, [view, revision]);

  const items = view === "open" ? open : all;
  const name = (id: string) =>
    devices.find((d) => d.device_id === id)?.name ?? id;

  async function run(key: string, action: () => Promise<void>) {
    setBusy(key);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <div className="page-heading">
        <div>
          <h1>
            Alerts<span className="heading-dot">.</span>
          </h1>
        </div>
        {openCount > 0 && (
          <button
            type="button"
            className="button button-secondary"
            disabled={busy !== ""}
            onClick={() => void run("all", acknowledgeAll)}
          >
            Acknowledge all ({openCount})
          </button>
        )}
      </div>

      <div className="notice alert-desktop">
        <Icon name="bell" size={18} />
        <span>{desktopText[desktop]}</span>
        {desktop === "off" && (
          <button
            type="button"
            className="button button-secondary"
            onClick={() => void enableDesktopAlerts().then(setDesktop)}
          >
            Turn on
          </button>
        )}
        {desktop === "on" && (
          <button
            type="button"
            className="text-button"
            onClick={() => setDesktop(disableDesktopAlerts())}
          >
            Turn off
          </button>
        )}
      </div>

      {error && (
        <div className="notice error-notice" role="alert">
          {error}
        </div>
      )}

      <section className="panel">
        <div className="section-heading">
          <div>
            <div className="section-title">
              <Icon name="bell" />
              <h2>{view === "open" ? "Open alerts" : "All recent alerts"}</h2>
              <span className="count-badge">
                {(view === "open" ? openCount : all.length).toLocaleString()}
              </span>
            </div>
            <p>
              Raised when a device's status rises to Warning or NG, or when it
              stops reporting for 5 minutes.
            </p>
          </div>
          <div className="segmented" role="group" aria-label="Alerts to show">
            <button
              type="button"
              aria-pressed={view === "open"}
              onClick={() => setView("open")}
            >
              Open
            </button>
            <button
              type="button"
              aria-pressed={view === "all"}
              onClick={() => setView("all")}
            >
              All
            </button>
          </div>
        </div>
        {items.length ? (
          <ul className="alert-list">
            {items.map((alert) => (
              <li
                key={alert.id}
                className={alert.acknowledged_at ? "alert-acknowledged" : ""}
              >
                <span className={`status-badge ${tone[alert.kind]}`}>
                  <span className="status-dot" />
                  {alertTitle[alert.kind]}
                </span>
                <div className="alert-text">
                  <strong>{alert.message}</strong>
                  <span>
                    {name(alert.device_id)} ·{" "}
                    <time
                      dateTime={alert.raised_at}
                      title={new Date(alert.raised_at).toLocaleString()}
                    >
                      {relativeTime(alert.raised_at, now)}
                    </time>
                    {alert.acknowledged_at && (
                      <>
                        {" "}
                        · acknowledged{" "}
                        {relativeTime(alert.acknowledged_at, now)}
                      </>
                    )}
                  </span>
                </div>
                <div className="alert-actions">
                  <Link
                    className="text-button"
                    to={alertDataLink(alert)}
                    title={
                      alert.kind === "stale"
                        ? "The last results before the device stopped reporting"
                        : "Device data around the time of this alert"
                    }
                  >
                    View data
                  </Link>
                  {!alert.acknowledged_at && (
                    <button
                      type="button"
                      className="button button-secondary"
                      disabled={busy !== ""}
                      onClick={() =>
                        void run(alert.id, () => acknowledge(alert.id))
                      }
                    >
                      Acknowledge
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <div className="data-table-empty">
            <strong>
              {view === "open" ? "No open alerts" : "No alerts yet"}
            </strong>
            <p>
              {view === "open"
                ? "Every alert has been acknowledged."
                : "Alerts will appear here when a device needs attention."}
            </p>
          </div>
        )}
      </section>
    </>
  );
}
