import type { Config } from "tailwindcss";

/**
 * 筍記的 Tailwind 只是把 class 名接到 Domy 桌面設計系統的代號（design/domy-desktop*.css）。
 * 字級五階、圓角五階、陰影四階都在那裡；這裡不放任何數值。
 */
const v = (name: string) => `var(--${name})`;

const config: Config = {
  content: [
    "./pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./components/**/*.{js,ts,jsx,tsx,mdx}",
    "./app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  darkMode: ["class", '[data-theme="dark"]'],
  theme: {
    extend: {
      screens: {
        // 側欄從圖示欄變成帶字：對應 Windows 版面分界 1008 epx（W2-4）
        nav: "1008px",
        // 640 以下：單欄版面
        mid: "641px",
      },
      colors: {
        bg: v("ap-bg"),
        surface: v("ap-surface"),
        "surface-2": v("ap-surface-2"),
        fill: v("ap-fill"),
        "fill-hover": v("ap-fill-hover"),
        ink: v("ap-text"),
        "ink-2": v("ap-text-body"),
        "ink-3": v("ap-text-2"),
        "ink-4": v("ap-text-3"),
        accent: v("ap-accent"),
        "accent-text": v("ap-accent-text"),
        "accent-ink": v("ap-accent-deep"),
        "accent-bg": v("ap-accent-bg"),
        danger: v("ap-danger"),
        line: v("ap-border"),
        sep: v("ap-sep-soft"),
      },
      // 介面字級五階。舊 class 名留著接到同一組：xs=caption、sm=small、base=body、lg=heading、xl 以上=title
      fontSize: {
        caption: v("fs-caption"),
        small: v("fs-small"),
        body: v("fs-body"),
        heading: v("fs-heading"),
        lead: v("fs-lead"),
        title: v("fs-title"),
        xs: v("fs-caption"),
        sm: v("fs-small"),
        base: v("fs-body"),
        lg: v("fs-heading"),
        xl: v("fs-title"),
        "2xl": v("fs-title"),
        display: v("fs-title"),
      },
      fontFamily: {
        sans: [v("ap-font")],
        mono: [v("ap-font-mono")],
      },
      // 圓角五階。舊 class 名收到最近一階（一樣近往大的收）
      borderRadius: {
        none: "0",
        xs: v("r-xs"),
        sm: v("r-xs"),
        DEFAULT: v("r-sm"),
        md: v("r-md"),
        lg: v("r-lg"),
        xl: v("r-lg"),
        "2xl": v("r-lg"),
        "3xl": v("r-lg"),
        full: v("r-full"),
      },
      boxShadow: {
        card: v("ap-shadow-card"),
        float: v("ap-shadow-float"),
        menu: v("ap-shadow-menu"),
        modal: v("ap-shadow-modal"),
      },
      transitionDuration: {
        fast: v("dur-fast"),
        base: v("dur-base"),
        slow: v("dur-slow"),
      },
    },
  },
  plugins: [require("@tailwindcss/typography")],
};
export default config;
