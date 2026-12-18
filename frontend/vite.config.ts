import { defineConfig } from "vite";
import solid from "vite-plugin-solid";

const BACKEND = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [solid()],
  server: {
    port: 5173,
    // what is not the app itself goes to the FastAPI server: the JSON API, the generated substrate drawings, the structure downloads and the PDF reports
    proxy: {
      ...Object.fromEntries(["/api", "/structures", "/boltz"].map((path) => [path, BACKEND])),
      "^/runs/\\d+/report.*\\.pdf$": BACKEND,
    },
  },
  build: { outDir: "dist", emptyOutDir: true, sourcemap: true },
});
