import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  acknowledgeAlert,
  acknowledgeAllAlerts,
  getAlerts,
} from "../services/alertApi";
import { isAlert, type Alert } from "../types/anomaly";
import { useAnomalyWebSocket, type StreamMessage } from "./useAnomalyWebSocket";
import { showDesktopAlert } from "../utils/desktopAlerts";

// How long a pop-up stays before fading away on its own.
export const TOAST_MS = 8000;

interface AlertsState {
  open: Alert[];
  openCount: number;
  toasts: Alert[];
  dismissToast: (id: string) => void;
  acknowledge: (id: string) => Promise<void>;
  acknowledgeAll: () => Promise<void>;
  /** Bumped whenever alerts change, so pages showing history can reload. */
  revision: number;
}
const AlertsContext = createContext<AlertsState | null>(null);

export const alertTitle: Record<Alert["kind"], string> = {
  critical: "NG alert",
  warning: "Warning alert",
  stale: "Device stopped reporting",
};

export function AlertsProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState<Alert[]>([]);
  const [openCount, setOpenCount] = useState(0);
  const [toasts, setToasts] = useState<Alert[]>([]);
  const [revision, setRevision] = useState(0);
  const timers = useRef(new Map<string, ReturnType<typeof setTimeout>>());

  const reload = useCallback(() => {
    getAlerts("open")
      .then((list) => {
        setOpen(list.items);
        setOpenCount(list.open_count);
        setRevision((v) => v + 1);
      })
      .catch(() => {
        // Keep showing what we had; the next live message or resync retries.
      });
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToasts((list) => list.filter((t) => t.id !== id));
    clearTimeout(timers.current.get(id));
    timers.current.delete(id);
  }, []);

  const onMessage = useCallback(
    (message: StreamMessage) => {
      if (message.type === "alerts_changed") {
        reload();
        return;
      }
      const { type: _, ...alert } = message;
      if (!isAlert(alert)) return;
      setOpen((list) => [alert, ...list.filter((a) => a.id !== alert.id)]);
      setOpenCount((count) => count + 1);
      setRevision((v) => v + 1);
      setToasts((list) => [alert, ...list].slice(0, 3));
      timers.current.set(
        alert.id,
        setTimeout(() => dismissToast(alert.id), TOAST_MS),
      );
      showDesktopAlert(alertTitle[alert.kind], alert.message, alert.id);
    },
    [reload, dismissToast],
  );
  const ignore = useCallback(() => {}, []);
  useAnomalyWebSocket(ignore, reload, onMessage);

  useEffect(() => {
    const pending = timers.current;
    return () => pending.forEach(clearTimeout);
  }, []);

  const apply = useCallback((list: { items: Alert[]; open_count: number }) => {
    setOpen(list.items);
    setOpenCount(list.open_count);
    setRevision((v) => v + 1);
  }, []);
  const acknowledge = useCallback(
    async (id: string) => {
      apply(await acknowledgeAlert(id));
      dismissToast(id);
    },
    [apply, dismissToast],
  );
  const acknowledgeAll = useCallback(async () => {
    apply(await acknowledgeAllAlerts());
    setToasts([]);
  }, [apply]);

  return (
    <AlertsContext.Provider
      value={{
        open,
        openCount,
        toasts,
        dismissToast,
        acknowledge,
        acknowledgeAll,
        revision,
      }}
    >
      {children}
    </AlertsContext.Provider>
  );
}

export function useAlerts() {
  const context = useContext(AlertsContext);
  if (!context) throw new Error("Alerts provider is missing");
  return context;
}
