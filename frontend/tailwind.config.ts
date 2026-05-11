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
      colors: {
        canvas: ink("canvas"),
        "canvas-dim": ink("canvas-dim"),
        paper: ink("paper"),
        ink: ink("ink"),
        "ink-2": ink("ink-2"),
        "ink-3": ink("ink-3"),
        "ink-4": ink("ink-4"),
        accent: ink("accent"),
        "accent-soft": ink("accent-soft"),
        warn: ink("warn"),
        "warn-soft": ink("warn-soft"),
        gap: ink("gap"),
        "gap-soft": ink("gap-soft"),
        line: ink("line"),
        "line-2": ink("line-2"),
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
        DEFAULT: "0.25rem",
        lg: "0.5rem",
        xl: "0.75rem",
        full: "9999px",
      },
    },
  },
  plugins: [require("@tailwindcss/typography")],
};
export default config;
