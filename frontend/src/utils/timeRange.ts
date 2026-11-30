// Rolling "last N" ranges shared by the Dashboard and the device data page.
export const ranges = {
  "5m": 5 * 60000,
  "30m": 30 * 60000,
  "1h": 3600000,
  "2h": 2 * 3600000,
  "4h": 4 * 3600000,
  "24h": 86400000,
};
export type RollingRange = keyof typeof ranges;

export const rangeLabels: Record<RollingRange | "custom", string> = {
  "5m": "Last 5 minutes",
  "30m": "Last 30 minutes",
  "1h": "Last hour",
  "2h": "Last 2 hours",
  "4h": "Last 4 hours",
  "24h": "Last 24 hours",
  custom: "Custom range",
};

// Wording used in the range dropdown; matches the Dashboard's options.
export const rangeOptions: { value: RollingRange; label: string }[] = [
  { value: "5m", label: "Last 5 minutes" },
  { value: "30m", label: "Last 30 minutes" },
  { value: "1h", label: "Last 1 hour" },
  { value: "2h", label: "Last 2 hours" },
  { value: "4h", label: "Last 4 hours" },
  { value: "24h", label: "Last 24 hours" },
];

export const isRollingRange = (value: string | null): value is RollingRange =>
  value !== null && Object.hasOwn(ranges, value);

// Value for a datetime-local input, in the viewer's local time.
export const localInput = (date: Date) =>
  new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 16);
