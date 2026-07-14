import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// https://vitejs.dev/config/
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    fileParallelism: false,
    maxWorkers: 1,
    exclude: ["e2e/**", "e2e-fullstack/**", "node_modules/**", "dist/**"],
    globals: true,
    setupFiles: ["./src/test/setup.js"],
  },
});
