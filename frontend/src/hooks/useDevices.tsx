import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import type { Device } from "../types/device";
import { getDevices } from "../services/deviceApi";
import { errorMessage } from "../services/apiClient";
interface DevicesState {
  devices: Device[];
  selected: string;
  setSelected: (id: string) => void;
  loading: boolean;
  error: string;
  reload: () => void;
}
const DevicesContext = createContext<DevicesState | null>(null);
export function DevicesProvider({ children }: { children: ReactNode }) {
  const [devices, setDevices] = useState<Device[]>([]);
  const [selected, setSelected] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    getDevices(controller.signal)
      .then((values) => {
        setDevices(values);
        setSelected((id) =>
          values.some((d) => d.device_id === id)
            ? id
            : (values[0]?.device_id ?? ""),
        );
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(errorMessage(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [version]);
  return (
    <DevicesContext.Provider
      value={{ devices, selected, setSelected, loading, error, reload }}
    >
      {children}
    </DevicesContext.Provider>
  );
}
export function useDevices() {
  const context = useContext(DevicesContext);
  if (!context) throw new Error("Device provider is missing");
  return context;
}
