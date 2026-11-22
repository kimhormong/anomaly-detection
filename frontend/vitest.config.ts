import { defineConfig } from "vitest/config";
export default defineConfig({
  define: {
    "import.meta.env.VITE_API_BASE_URL": JSON.stringify(
      "http://fastapi.test:8000",
    ),
    "import.meta.env.VITE_WS_BASE_URL": JSON.stringify(
      "ws://fastapi.test:8000",
    ),
  },
  test: { environment: "jsdom", include: ["tests/**/*.test.ts"] },
});
