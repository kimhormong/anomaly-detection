export type Theme = "light" | "dark";
export const themeStorageKey = "inspect-theme";

// Shared tokens drive the entire application, including ECharts canvas colors.
export const palettes = {
  light: {
    background: "#f0f4fa",
    surface: "#ffffff",
    subtle: "#f7f9fd",
    text: "#101d31",
    muted: "#42526b",
    border: "#dae2ee",
    grid: "#e9eef5",
    accent: "#2453c0",
    hover: "#214fb8",
    tint: "#edf3ff",
    contrast: "#ffffff",
    focus: "#91b5ff",
    average: "#526b88",
    green: "#287454",
    greenBg: "#e9f5ef",
    amber: "#916000",
    amberBg: "#fff3d7",
    red: "#b44141",
    redBg: "#fff0ef",
    blue: "#4267a2",
    blueBg: "#ebf1fc",
    overlay: "#ffffffdf",
    backdrop: "#152742b8",
    shadow: "#1527420a",
    chartArea: "#2c63dd0c",
    chartSelection: "#2c63dd18",
  },
  dark: {
    background: "#0d1421",
    surface: "#151f30",
    subtle: "#19263a",
    text: "#f3f6fc",
    muted: "#c5d2e6",
    border: "#2c3b52",
    grid: "#243249",
    accent: "#9cbcff",
    hover: "#9bbcff",
    tint: "#203456",
    contrast: "#0c1c39",
    focus: "#a4c1ff",
    average: "#bccbe1",
    green: "#83d9b2",
    greenBg: "#16392f",
    amber: "#f0c570",
    amberBg: "#3b301b",
    red: "#ffaaa3",
    redBg: "#43262b",
    blue: "#adc9ff",
    blueBg: "#243656",
    overlay: "#151f30e8",
    backdrop: "#030811cc",
    shadow: "#00000026",
    chartArea: "#79a5ff10",
    chartSelection: "#79a5ff25",
  },
} as const;

export function readTheme(): Theme {
  try {
    return localStorage.getItem(themeStorageKey) === "dark" ? "dark" : "light";
  } catch {
    return "light";
  }
}

export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  root.dataset.theme = theme;
  root.style.colorScheme = theme;
  for (const [name, value] of Object.entries(palettes[theme])) {
    root.style.setProperty(`--color-${name}`, value);
  }
}
