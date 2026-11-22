import type { Device } from "../types/device";
export default function DeviceSelector({
  devices,
  value,
  onChange,
  loading,
  includeDefault = false,
}: {
  devices: Device[];
  value: string;
  onChange: (id: string) => void;
  loading?: boolean;
  includeDefault?: boolean;
}) {
  return (
    <label className="control-label">
      {includeDefault ? "Configuration scope" : "Device"}
      <select
        aria-label={includeDefault ? "Configuration scope" : "Device"}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={loading || (!includeDefault && !devices.length)}
      >
        {includeDefault && <option value="default">Global default</option>}
        {!includeDefault && !devices.length && (
          <option value="">
            {loading ? "Loading devices…" : "No devices registered"}
          </option>
        )}
        {devices.map((device) => (
          <option key={device.device_id} value={device.device_id}>
            {device.name} · {device.device_id}
          </option>
        ))}
      </select>
    </label>
  );
}
