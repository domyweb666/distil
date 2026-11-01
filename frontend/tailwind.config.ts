import type { Config } from "tailwindcss";

/**
 * Distil Editorial tokens.
 * Colours/borders are CSS variables defined in app/globals.css (:root & [data-theme]).
 * Kept intentionally small vs. the legacy frontend's Material 3 bridge — this build
 * uses the design handoff's token set (ink / paper / canvas / accent / warn / gap).
 */
const ink = (name: string) => `var(--${name})`;

const config: Config = {
  content: [
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  darkMode: ["class", '[data-palette="nocturne"]'],
  theme: {
    extend: {
      screens: {
        // 側欄從圖示欄變成帶字：對應 Windows 版面分界 1008 epx（W2-4）
        nav: "1008px",
        // 640 以下：單欄版面
        mid: "641px",
      },
      colors: {
        canvas: ink("canvas"),
        "canvas-dim": ink("canvas-dim"),
        paper: ink("paper"),
        ink: ink("ink"),
        "ink-2": ink("ink-2"),
        "ink-3": ink("ink-3"),
        "ink-4": ink("ink-4"),
        accent: ink("accent"),
        "accent-ink": ink("accent-ink"),
        "accent-soft": ink("accent-soft"),
        "accent-mid": ink("accent-mid"),
        shell: ink("shell"),
        warn: ink("warn"),
        "warn-soft": ink("warn-soft"),
        gap: ink("gap"),
        "gap-soft": ink("gap-soft"),
        line: ink("line"),
        "line-2": ink("line-2"),
      },
      // 字級只有這幾級（一致性審查 C2）；值在 globals.css 的 --fs-*。只給字級、不帶行高
      fontSize: {
        xs: "var(--fs-xs)",
        sm: "var(--fs-sm)",
        base: "var(--fs-base)",
        lg: "var(--fs-lg)",
        xl: "var(--fs-xl)",
        "2xl": "var(--fs-2xl)",
        display: "var(--fs-display)",
      },
      fontFamily: {
        serif: [
          "var(--font-noto-serif-tc)",
          "Noto Serif TC",
          "Georgia",
          "serif",
        ],
        sans: [
          "var(--font-noto-sans-tc)",
          "var(--font-inter)",
          "Noto Sans TC",
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "sans-serif",
        ],
        mono: [
          "var(--font-jetbrains-mono)",
          "JetBrains Mono",
          "ui-monospace",
          "monospace",
        ],
      },
      borderRadius: {
        DEFAULT: "0.375rem",
        sm: "0.25rem",
        md: "0.5rem",
        lg: "0.625rem",
        xl: "0.875rem",
        "2xl": "1.25rem",
        "3xl": "1.5rem",
        full: "9999px",
      },
    },
  },
  plugins: [require("@tailwindcss/typography")],
};
export default config;
