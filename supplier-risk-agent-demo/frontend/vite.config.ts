import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  return {
    plugins: [react()],
    server: {
      port: 5173,
      fs: {
        allow: [
          ".",
          "../docs/evidence-templates/customer-oidc-browser-config-v1.json",
          "../docs/evidence-templates/customer-postgres-backup-config-v1.json",
        ],
      },
      proxy: {
        "/api": {
          target: env.VITE_API_PROXY_TARGET || "http://127.0.0.1:8000",
          changeOrigin: true,
        },
      },
    },
  };
});
