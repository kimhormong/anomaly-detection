import { useEffect } from "react";
import {
  BrowserRouter,
  Link,
  Navigate,
  NavLink,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import { DevicesProvider, useDevices } from "./hooks/useDevices";
import DashboardPage from "./pages/DashboardPage";
import OverviewPage from "./pages/OverviewPage";
import TrendSettingsPage from "./pages/TrendSettingsPage";
import DeviceImagesPage from "./pages/DeviceImagesPage";
import DeviceDataPage from "./pages/DeviceDataPage";
import { Icon } from "./components/Icon";
import ThemeToggle from "./components/ThemeToggle";
import AlertBell from "./components/AlertBell";
import AlertToasts from "./components/AlertToasts";
import AlertsPage from "./pages/AlertsPage";
import { AlertsProvider } from "./hooks/useAlerts";
function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}
// Opens the data page for the device currently selected anywhere in the app.
function DeviceDataNavLink() {
  const { selected } = useDevices();
  const { pathname } = useLocation();
  return (
    <NavLink
      to={selected ? `/devices/${encodeURIComponent(selected)}/data` : "/data"}
      className={() =>
        /^\/devices\/[^/]+\/data$/.test(pathname) ? "active" : ""
      }
    >
      <Icon name="table" />
      Device data
    </NavLink>
  );
}
function DeviceDataRedirect() {
  const { selected, loading, error } = useDevices();
  if (selected)
    return (
      <Navigate to={`/devices/${encodeURIComponent(selected)}/data`} replace />
    );
  return (
    <div className="page-heading">
      <div>
        <h1>Device data</h1>
        <p>
          {loading
            ? "Loading devices…"
            : error || "No devices are registered yet."}
        </p>
      </div>
    </div>
  );
}
export default function App() {
  return (
    <BrowserRouter>
      <ScrollToTop />
      <DevicesProvider>
        <AlertsProvider>
          <div className="app-shell">
            <header className="app-header">
              <Link className="brand" to="/" aria-label="Inspect home">
                <span className="brand-symbol">
                  <Icon name="pulse" size={24} />
                </span>
                <span>
                  inspect<span className="brand-period">.</span>
                </span>
              </Link>
              <nav aria-label="Main navigation">
                <NavLink to="/" end>
                  <Icon name="grid" />
                  Overview
                </NavLink>
                <NavLink to="/dashboard">
                  <Icon name="pulse" />
                  Dashboard
                </NavLink>
                <DeviceDataNavLink />
                <NavLink to="/settings/trend">
                  <Icon name="sliders" />
                  Trend settings
                </NavLink>
              </nav>
              <div className="header-actions">
                <AlertBell />
                <ThemeToggle />
              </div>
            </header>
            <div className="main-shell">
              <main>
                <Routes>
                  <Route path="/" element={<OverviewPage />} />
                  <Route path="/dashboard" element={<DashboardPage />} />
                  <Route
                    path="/settings/trend"
                    element={<TrendSettingsPage />}
                  />
                  <Route
                    path="/devices/:deviceId/images"
                    element={<DeviceImagesPage />}
                  />
                  <Route path="/data" element={<DeviceDataRedirect />} />
                  <Route path="/alerts" element={<AlertsPage />} />
                  <Route
                    path="/devices/:deviceId/data"
                    element={<DeviceDataPage />}
                  />
                  <Route
                    path="*"
                    element={
                      <div className="page-heading">
                        <div>
                          <h1>Page not found</h1>
                          <Link to="/">Return to the overview</Link>
                        </div>
                      </div>
                    }
                  />
                </Routes>
              </main>
              <footer className="app-footer">
                <div className="app-footer-content">
                  <span>INSPECT / INDUSTRIAL ANOMALY SYSTEM</span>
                  <span>Powered by edge intelligence</span>
                </div>
              </footer>
            </div>
            <AlertToasts />
          </div>
        </AlertsProvider>
      </DevicesProvider>
    </BrowserRouter>
  );
}
