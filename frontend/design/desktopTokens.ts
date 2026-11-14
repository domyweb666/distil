// 由 domy-design/scripts/build-css.mjs 從 tokens/desktop.json 產生,不要手改。
// 跟 css/domy-desktop*.css 同一組值。給讀不到 CSS 變數的地方用(canvas 2D、匯出圖檔)
export const desktopTokens = {
  "version": "1.5.0",
  "font": {
    "ui": "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang TC', 'Segoe UI Variable Text', 'Segoe UI', 'Microsoft JhengHei', sans-serif",
    "mono": "ui-monospace, 'SF Mono', Menlo, 'Cascadia Mono', Consolas, monospace"
  },
  "type": {
    "caption": 11,
    "small": 12,
    "body": 13,
    "heading": 15,
    "title": 20
  },
  "space": {
    "1": 4,
    "2": 8,
    "3": 12,
    "4": 16,
    "5": 20,
    "6": 24,
    "8": 32,
    "0_5": 2,
    "1_5": 6,
    "2_5": 10
  },
  "radius": {
    "xs": 4,
    "sm": 6,
    "md": 8,
    "lg": 12,
    "full": 999
  },
  "duration": {
    "fast": 120,
    "base": 160,
    "slow": 240
  },
  "neutral": {
    "light": {
      "text": "#1d1d1f",
      "textBody": "#3a3a3c",
      "text2": "#636366",
      "text3": "#8e8e93",
      "textOnColor": "#ffffff",
      "bg": "#f5f5f7",
      "surface": "#ffffff",
      "surface2": "#fafafa",
      "inverseBg": "#2c2c2e",
      "fill": "rgba(118, 118, 128, 0.12)",
      "fillHover": "rgba(118, 118, 128, 0.18)",
      "border": "rgba(60, 60, 67, 0.14)",
      "borderStrong": "rgba(60, 60, 67, 0.24)",
      "sep": "rgba(60, 60, 67, 0.16)",
      "sepSoft": "rgba(60, 60, 67, 0.1)",
      "danger": "#9c4a42",
      "dangerBg": "#f3e9e7",
      "dangerFill": "#9c4a42",
      "success": "#4d7556",
      "warning": "#886200",
      "warningBg": "#fff3cd",
      "highlight": "#fde68a",
      "highlightActive": "#fdba74",
      "highlightRing": "#ea580c",
      "shadowCard": "0 1px 2px rgba(0, 0, 0, 0.04), 0 2px 8px rgba(0, 0, 0, 0.04)",
      "shadowFloat": "0 0 0 0.5px var(--ap-sep), 0 8px 28px rgba(0, 0, 0, 0.12)",
      "shadowMenu": "0 0 0 0.5px var(--ap-sep), 0 10px 32px rgba(0, 0, 0, 0.16)",
      "shadowModal": "0 0 0 0.5px var(--ap-sep), 0 24px 64px rgba(0, 0, 0, 0.22)",
      "material": "rgba(252, 252, 253, 0.78)",
      "materialStrong": "rgba(252, 252, 253, 0.94)",
      "materialSide": "rgba(244, 244, 247, 0.86)",
      "scrollThumb": "rgba(0, 0, 0, 0.18)",
      "scrollThumbHover": "rgba(0, 0, 0, 0.3)",
      "draftPaper": "#f8f8f6"
    },
    "dark": {
      "text": "#f2f2f5",
      "textBody": "#d4d4d8",
      "text2": "#aeaeb2",
      "text3": "#6c6c72",
      "textOnColor": "#ffffff",
      "bg": "#161618",
      "surface": "#232326",
      "surface2": "#1c1c1f",
      "inverseBg": "#3a3a3d",
      "fill": "rgba(118, 118, 128, 0.24)",
      "fillHover": "rgba(118, 118, 128, 0.34)",
      "border": "rgba(235, 235, 245, 0.14)",
      "borderStrong": "rgba(235, 235, 245, 0.26)",
      "sep": "rgba(235, 235, 245, 0.16)",
      "sepSoft": "rgba(235, 235, 245, 0.1)",
      "danger": "#d9948a",
      "dangerBg": "rgba(217, 148, 138, 0.16)",
      "dangerFill": "#9c4a42",
      "success": "#4d7556",
      "warning": "#ffd60a",
      "warningBg": "rgba(255, 214, 10, 0.14)",
      "highlight": "rgba(253, 230, 138, 0.3)",
      "highlightActive": "rgba(253, 186, 116, 0.5)",
      "highlightRing": "#ff9f0a",
      "shadowCard": "0 1px 2px rgba(0, 0, 0, 0.4), 0 2px 8px rgba(0, 0, 0, 0.3)",
      "shadowFloat": "0 0 0 0.5px var(--ap-sep), 0 8px 28px rgba(0, 0, 0, 0.5)",
      "shadowMenu": "0 0 0 0.5px var(--ap-sep), 0 10px 32px rgba(0, 0, 0, 0.55)",
      "shadowModal": "0 0 0 0.5px var(--ap-sep), 0 24px 64px rgba(0, 0, 0, 0.6)",
      "material": "rgba(40, 40, 43, 0.78)",
      "materialStrong": "rgba(40, 40, 43, 0.94)",
      "materialSide": "rgba(30, 30, 32, 0.86)",
      "scrollThumb": "rgba(255, 255, 255, 0.2)",
      "scrollThumbHover": "rgba(255, 255, 255, 0.32)",
      "draftPaper": "#2a2a2d"
    }
  },
  "themes": {
    "plum": {
      "label": "藕荷",
      "light": {
        "accent": "#8b5a71",
        "accentHover": "#6e4459",
        "accentText": "#8b5a71",
        "accentDeep": "#6e4459",
        "accentBg": "rgba(139, 90, 113, 0.12)",
        "accentBgHover": "rgba(139, 90, 113, 0.16)"
      },
      "dark": {
        "accent": "#94627a",
        "accentHover": "#7d5266",
        "accentText": "#d39bb5",
        "accentDeep": "#e6bfd0",
        "accentBg": "rgba(148, 98, 122, 0.24)",
        "accentBgHover": "rgba(148, 98, 122, 0.32)"
      }
    },
    "sunji": {
      "label": "筍尖綠",
      "light": {
        "accent": "#4a7a1f",
        "accentHover": "#36591a",
        "accentText": "#44711c",
        "accentDeep": "#36591a",
        "accentBg": "rgba(74, 122, 31, 0.12)",
        "accentBgHover": "rgba(74, 122, 31, 0.16)"
      },
      "dark": {
        "accent": "#4d7d21",
        "accentHover": "#3f681b",
        "accentText": "#a3cc63",
        "accentDeep": "#c9e0a6",
        "accentBg": "rgba(77, 125, 33, 0.24)",
        "accentBgHover": "rgba(77, 125, 33, 0.32)"
      }
    }
  }
} as const

export type DesktopScheme = 'light' | 'dark'
export type DesktopThemeName = keyof typeof desktopTokens.themes
