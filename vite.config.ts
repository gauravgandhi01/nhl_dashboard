import { defineConfig } from "vite";

export default defineConfig({
  plugins: [{
    name: "local-bets",
    apply: "serve",
    transformIndexHtml(html) {
      return html.replace("<head>", '<head><meta name="local-bets" content="enabled">');
    },
  }],
  server: {
    proxy: { "/api": "http://127.0.0.1:8000" },
    fs: {
      deny: [
        ".env",
        ".env.*",
        "*.{crt,pem}",
        "**/.git/**",
        "**/config/key.txt",
        "**/data/my-bets.sqlite3*",
      ],
    },
  },
});
