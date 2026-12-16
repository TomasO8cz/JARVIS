import { fileURLToPath, URL } from "node:url";
import path  from "path";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// https://vitejs.dev/config/
export default defineConfig({
  server: { 
    host: "127.0.0.1",
    port: 9999, 
    open: true, 
  },  
  plugins: [vue()],
  base: "./",
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
});
