// Tailwind build for the app. Colours point at the CSS custom properties in
// app.css, so light/dark switching happens in one place (docs/design-system.md).
/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["../templates/**/*.html", "../routes/**/*.py", "../templates.py"],
  // Class names built in templates (`pchip-{{ pos }}`, `s{{ level }}`) are invisible to the
  // content scan, so list them here or the build drops them.
  safelist: ["pchip-C", "pchip-LW", "pchip-RW", "pchip-D", "pchip-G", "s1", "s2", "s3", "s4",
    "lv-safe", "lv-likely", "lv-protect", "lv-chase", "lv-long"],
  theme: {
    extend: {
      colors: {
        bg: "var(--bg)",
        app: "var(--app)",
        panel: "var(--panel)",
        panel2: "var(--panel-2)",
        line: "var(--line)",
        line2: "var(--line-2)",
        fg: "var(--fg)",
        strong: "var(--strong)",
        muted: "var(--muted)",
        dim: "var(--dim)",
        accent: "var(--accent)",
        accentsoft: "var(--accent-soft)",
        up: "var(--up)",
        down: "var(--down)",
        dtd: "var(--dtd)",
        inj: "var(--inj)",
      },
      fontFamily: {
        sans: ['"Bricolage Grotesque"', "system-ui", "-apple-system", "Segoe UI", "sans-serif"],
        mono: ['"DM Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
        // "cond" is the label role (nav, column heads, tags). Since the 2026-12 cardboard
        // reskin it is DM Mono in caps; the name stays so templates don't change.
        cond: ['"DM Mono"', "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
    },
  },
  plugins: [],
};
