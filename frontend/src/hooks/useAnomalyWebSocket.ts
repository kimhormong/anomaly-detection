import { useEffect, useRef, useState } from "react";
import { endpoints } from "../config/api";
import { isAnomalyEvent, type AnomalyEvent } from "../types/anomaly";
export type ConnectionState = "connecting" | "connected" | "reconnecting";
// Live messages that aren't measurements. Pages that don't care ignore them.
export type StreamMessage = { type: "alert" | "alerts_changed" } & Record<
  string,
  unknown
>;
const otherTypes = new Set(["alert", "alerts_changed"]);

export function useAnomalyWebSocket(
  onEvent: (event: AnomalyEvent) => void,
  onResync: () => void,
  onMessage?: (message: StreamMessage) => void,
) {
  const callbacks = useRef({ onEvent, onResync, onMessage });
  useEffect(() => {
    callbacks.current = { onEvent, onResync, onMessage };
  }, [onEvent, onResync, onMessage]);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [malformedCount, setMalformedCount] = useState(0);
  useEffect(() => {
    let stopped = false;
    let socket: WebSocket | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let attempt = 0;
    function retry() {
      if (stopped) return;
      setConnection("reconnecting");
      timer = setTimeout(
        connect,
        Math.min(30000, 1000 * 2 ** Math.min(attempt++, 5)) +
          Math.random() * 300,
      );
    }
    function connect() {
      if (stopped) return;
      try {
        socket = new WebSocket(endpoints.anomalyStream);
      } catch {
        retry();
        return;
      }
      const current = socket;
      current.onopen = () => {
        if (stopped) return;
        attempt = 0;
        setConnection("connected");
        callbacks.current.onResync();
      };
      current.onmessage = (message) => {
        if (stopped) return;
        try {
          const data: unknown = JSON.parse(String(message.data));
          if (
            data &&
            typeof data === "object" &&
            "type" in data &&
            data.type === "resync_required"
          ) {
            callbacks.current.onResync();
            return;
          }
          if (
            data &&
            typeof data === "object" &&
            "type" in data &&
            otherTypes.has(String(data.type))
          ) {
            callbacks.current.onMessage?.(data as StreamMessage);
            return;
          }
          if (!isAnomalyEvent(data)) {
            setMalformedCount((v) => v + 1);
            return;
          }
          callbacks.current.onEvent(data);
        } catch {
          setMalformedCount((v) => v + 1);
        }
      };
      current.onerror = () => current.close();
      current.onclose = retry;
    }
    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      if (socket) {
        socket.onclose = null;
        socket.onmessage = null;
        socket.onopen = null;
        socket.onerror = null;
        socket.close();
      }
    };
  }, []);
  return { connection, malformedCount };
}
