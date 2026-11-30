// Opt-in desktop notifications for alerts, shown when the tab isn't in view.
const storageKey = "inspect-desktop-alerts";

export type DesktopAlertState = "unsupported" | "denied" | "off" | "on";

export function desktopAlertState(): DesktopAlertState {
  if (typeof Notification === "undefined") return "unsupported";
  if (Notification.permission === "denied") return "denied";
  let enabled = false;
  try {
    enabled = localStorage.getItem(storageKey) === "on";
  } catch {
    // Storage can be blocked; treat as off.
  }
  return enabled && Notification.permission === "granted" ? "on" : "off";
}

// Must run from a click: browsers only show the permission prompt then.
export async function enableDesktopAlerts(): Promise<DesktopAlertState> {
  if (typeof Notification === "undefined") return "unsupported";
  const permission =
    Notification.permission === "default"
      ? await Notification.requestPermission()
      : Notification.permission;
  if (permission !== "granted")
    return permission === "denied" ? "denied" : "off";
  try {
    localStorage.setItem(storageKey, "on");
  } catch {
    // Ignore; notifications just won't persist across reloads.
  }
  return "on";
}

export function disableDesktopAlerts(): DesktopAlertState {
  try {
    localStorage.removeItem(storageKey);
  } catch {
    // Ignore.
  }
  return desktopAlertState();
}

export function showDesktopAlert(title: string, body: string, tag: string) {
  if (desktopAlertState() !== "on" || !document.hidden) return;
  try {
    const note = new Notification(title, { body, tag });
    note.onclick = () => {
      window.focus();
      note.close();
    };
  } catch {
    // Some browsers only allow notifications from a service worker.
  }
}
