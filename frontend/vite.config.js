import { randomBytes } from "node:crypto";
import { cwd } from "node:process";
import { URL } from "node:url";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// VITE_API_BASE_URL değerinin yalnız kökeni CSP'ye girer. Hata metni değeri tekrar etmez.
export function apiOrigin(value = "") {
  const text = value.trim();
  if (!text || /^\/(?![/\\])/.test(text)) return ""; // Aynı köken, 'self' yeterli.
  const url = /^https?:\/\//i.test(text) && URL.canParse(text) ? new URL(text) : null;
  // URL ayrıştırıcısı alan adında * ; , ve ' karakterlerini kabul eder, CSP'de bunların özel anlamı var.
  if (!url || url.username || url.password || !/^[a-z0-9.-]+$/.test(url.hostname)) {
    throw new Error("VITE_API_BASE_URL geçerli bir http(s) adresi olmalı.");
  }
  return url.origin;
}

// nonce yalnız geliştirme sunucusunda bulunur: React yenileme betiği, HMR stilleri ve yeniden bağlanma işçisi için.
export function contentPolicy(api, nonce) {
  const own = "'self'" + (nonce ? ` 'nonce-${nonce}'` : "");
  return [
    "default-src 'self'",
    `script-src ${own}`,
    `style-src ${own}`,
    `connect-src 'self'${api ? " " + api : ""}`,
    "img-src 'self' blob:", // Kurum logosu
    "frame-src blob:", // PDF önizleme
    "object-src blob:", // Chrome'un PDF görüntüleyicisi
    `worker-src ${nonce ? "blob:" : "'none'"}`,
    "base-uri 'none'",
    "form-action 'self'",
  ].join("; ");
}

export default defineConfig(({ command, isPreview, mode }) => {
  const development = command === "serve" && !isPreview;
  const configured = loadEnv(mode, cwd(), "VITE_API_BASE_URL").VITE_API_BASE_URL;
  // Boş değerin karşılığı src/services/api.js ile aynıdır.
  const api = apiOrigin(configured?.trim() || (development ? "http://localhost:8000" : ""));
  const nonce = development ? randomBytes(16).toString("base64") : undefined;
  const policy = contentPolicy(api, nonce);
  const headers = {
    "Content-Security-Policy": policy + "; frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
  };

  return {
    plugins: [
      react(),
      {
        // Başlık eklemeyen bir sunucuya taşınan HTML için yedek. frame-ancestors meta etiketinde geçersizdir.
        name: "static-content-policy",
        apply: "build",
        transformIndexHtml: () => [{
          tag: "meta",
          attrs: { "http-equiv": "Content-Security-Policy", content: policy },
          injectTo: "head-prepend",
        }],
      },
    ],
    html: { cspNonce: nonce },
    server: { headers },
    preview: { headers },
  };
});
