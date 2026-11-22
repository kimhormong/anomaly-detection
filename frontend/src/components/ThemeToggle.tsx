import { useTheme } from "../hooks/useTheme";
import { Icon } from "./Icon";

export default function ThemeToggle() {
  const { theme, toggleTheme } = useTheme();
  return (
    <button
      type="button"
      className="theme-toggle"
      aria-label="Dark mode"
      aria-pressed={theme === "dark"}
      onClick={toggleTheme}
      title={theme === "light" ? "Switch to dark mode" : "Switch to light mode"}
    >
      <Icon name={theme === "light" ? "moon" : "sun"} size={17} />
      <span>{theme === "light" ? "Dark mode" : "Light mode"}</span>
    </button>
  );
}
