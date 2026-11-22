import { useEffect } from "react";
import {
  BrowserRouter,
  Link,
  NavLink,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import { DevicesProvider } from "./hooks/useDevices";
import DashboardPage from "./pages/DashboardPage";
import TrendSettingsPage from "./pages/TrendSettingsPage";
import DeviceImagesPage from "./pages/DeviceImagesPage";
import { Icon } from "./components/Icon";
import ThemeToggle from "./components/ThemeToggle";
function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}
export default function App() {
  return (
    <BrowserRouter>
      <ScrollToTop />
      <DevicesProvider>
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
                Dashboard
              </NavLink>
              <NavLink to="/settings/trend">
                <Icon name="sliders" />
                Trend settings
              </NavLink>
            </nav>
            <ThemeToggle />
          </header>
          <div className="main-shell">
            <main>
              <Routes>
                <Route path="/" element={<DashboardPage />} />
                <Route path="/settings/trend" element={<TrendSettingsPage />} />
                <Route
                  path="/devices/:deviceId/images"
                  element={<DeviceImagesPage />}
                />
                <Route
                  path="*"
                  element={
                    <div className="page-heading">
                      <div>
                        <h1>Page not found</h1>
                        <Link to="/">Return to the dashboard</Link>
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
        </div>
      </DevicesProvider>
    </BrowserRouter>
  );
}
