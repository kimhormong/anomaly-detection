import { Link } from "react-router-dom";
import { Icon } from "./Icon";

type DeviceView = "data" | "images";

const views: { view: DeviceView; label: string; icon: "table" | "image" }[] = [
  { view: "data", label: "Data", icon: "table" },
  { view: "images", label: "Images", icon: "image" },
];

// Switches between a device's full data table and its image archive. It sits
// beside the Device dropdown and is labelled like the other filter controls.
export default function DeviceViewToggle({
  deviceId,
  current,
}: {
  deviceId: string;
  current: DeviceView;
}) {
  return (
    <div className="control-label device-view-toggle">
      <span id="device-view-label">View</span>
      <div
        className="segmented"
        role="group"
        aria-labelledby="device-view-label"
      >
        {views.map(({ view, label, icon }) => (
          <Link
            key={view}
            to={`/devices/${encodeURIComponent(deviceId)}/${view}`}
            aria-current={view === current ? "page" : undefined}
          >
            <Icon name={icon} size={15} />
            {label}
          </Link>
        ))}
      </div>
    </div>
  );
}
