import { NavLink } from "react-router-dom";
import { useAlerts } from "../hooks/useAlerts";
import { Icon } from "./Icon";

export default function AlertBell() {
  const { openCount } = useAlerts();
  return (
    <NavLink
      to="/alerts"
      className="alert-bell"
      aria-label={openCount ? `Alerts: ${openCount} open` : "Alerts: none open"}
    >
      <Icon name="bell" size={20} />
      {openCount > 0 && (
        <span className="alert-bell-count" aria-hidden="true">
          {openCount > 99 ? "99+" : openCount}
        </span>
      )}
    </NavLink>
  );
}
