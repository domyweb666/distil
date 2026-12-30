"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import ImportPanel from "@/components/import/ImportPanel";
import { Icon, type IconName } from "@/components/ui/Icon";
import { useCoach } from "@/components/coach/CoachProvider";
import { api } from "@/lib/api";
import { ask } from "@/lib/confirm";
import { useSyncStatus } from "@/lib/librarySync";
import { useSupportUnread } from "@/lib/support/store";
import { applyTheme, isTheme, readCachedTheme, type Theme } from "@/lib/theme";
import { AutoGenerationCard, AUTO_GEN_ANCHOR } from "./AutoGeneration";
import { LibrarySyncCard, SYNC_ANCHOR } from "./LibrarySync";
import { EmbeddingEngineCard, EMBEDDING_ANCHOR, EMBEDDING_QUERY_KEY, useEmbeddingStatus } from "./EmbeddingEngine";

/* ─── Design system ─────────────────────────────────────────── */
// 色調三選一，預設跟系統（Windows 設定 → 個人化 → 色彩）；存在後端 config.json 的 ui_theme
const THEMES: { k: Theme; label: string; desc: string; bg: string; ink: string }[] = [
  // 例外:色塊是色調預覽，要固定顯示那個色調的底色與字色，不能跟著目前的色調變
  { k: "system", label: "跟系統", desc: "Windows 切深色就跟著切", bg: "linear-gradient(135deg, #f5f5f7 50%, #161618 50%)", ink: "#1d1d1f" },
  { k: "light",  label: "淺色", desc: "淺灰底、白卡片", bg: "#f5f5f7", ink: "#1d1d1f" },
  { k: "dark",   label: "深色", desc: "深灰底、亮字", bg: "#161618", ink: "#f2f2f5" },
];

/* 文章長度快捷 */
const LENGTH_PRESETS = [
  { k: "short", label: "短文", desc: "約 1500 字",   min: 1200, max: 2000 },
  { k: "std",   label: "標準", desc: "3000–5000",   min: 3000, max: 5000 },
  { k: "long",  label: "長文", desc: "8000–12000",  min: 8000, max: 12000 },
] as const;

/* ─── Backend API ───────────────────────────────────────────── */
// 桌面版建置時 NEXT_PUBLIC_API_URL=""＝同源相對路徑，故用 ?? 不用 ||
const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const FETCH_TIMEOUT_MS = 35_000;

function fetchWithTimeout(url: string, init: RequestInit): Promise<Response> {
  const ctrl = new AbortController();
  const t = window.setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS);
  return fetch(url, { ...init, signal: ctrl.signal }).finally(() => clearTimeout(t));
}

async function parseErrorDetail(res: Response): Promise<string> {
  const text = await res.text();
  if (!text) return `HTTP ${res.status}`;
  try {
    const j = JSON.parse(text) as { detail?: string | unknown };
    if (typeof j.detail === "string") return j.detail;
    if (Array.isArray(j.detail)) return JSON.stringify(j.detail);
    return text.slice(0, 200);
  } catch {
    return text.slice(0, 200);
  }
}

type SettingsData = {
  anthropic_api_key_set: boolean;
  openai_api_key_set: boolean;
  article_threshold: number;
  min_cluster_notes_for_draft: number;
  connection_similarity_threshold: number;
  cluster_assignment_threshold: number;
  max_connections_per_note: number;
  skip_connector_llm_verification: boolean;
  draft_max_chars_per_note: number;
  draft_word_target_min?: number;
  draft_word_target_max?: number;
  draft_small_cluster_model?: string;
  draft_small_cluster_threshold?: number;
  anthropic_key_preview: string;
  openai_key_preview: string;
  analyzer_model?: string;
  connector_model?: string;
  draft_model?: string;
  chat_model?: string;
  embedding_model?: string;
  ai_mode?: string;
  codex_model?: string;
  codex_model_low?: string;
  codex_model_mid?: string;
  codex_model_high?: string;
  api_protocol?: string;
  api_base_url?: string;
  api_model?: string;
  api_advanced?: boolean;
  api_model_low?: string;
  api_model_mid?: string;
  api_model_high?: string;
};

function isLikelyDeprecatedAnthropicModel(id: string): boolean {
  const m = (id || "").toLowerCase();
  if (!m.includes("claude")) return false;
  return (
    /claude-3-opus-20240229|claude-3-sonnet-20240229|claude-3-haiku-20240307/.test(m) ||
    /claude-3-5-sonnet-20240620|claude-3-5-sonnet-20241022/.test(m) ||
    /claude-3-5-haiku-20241022/.test(m) ||
    /\b20240229\b|\b20240307\b|\b20241022\b/.test(m)
  );
}

/* ─── Section wrapper ───────────────────────────────────────── */
/** 左邊導覽的項目。title 要跟下面每個 <SettingSection title> 一字不差（錨點用它） */
const SECTIONS: { title: string; icon: IconName; anchor?: string }[] = [
  { title: "開始使用", icon: "school" },
  { title: "色調", icon: "brush" },
  { title: "API 金鑰", icon: "key" },
  // 種下頁「到設定調整」連到 /settings#auto-generation，錨點要固定不能跟著排序變
  { title: "文章生成", icon: "auto_awesome", anchor: AUTO_GEN_ANCHOR },
  { title: "文章長度", icon: "article" },
  { title: "寫作風格", icon: "edit_note" },
  { title: "匯入資料", icon: "download" },
  { title: "備份與還原", icon: "history" },
  { title: "多台電腦同步", icon: "sync", anchor: SYNC_ANCHOR },
  { title: "整合服務", icon: "extension" },
  { title: "關於", icon: "info" },
  // 支援對話頁的「‹ 設定」連到 /settings#contact
  { title: "聯絡作者", icon: "chat", anchor: "contact" },
];
const sectionId = (title: string) => {
  const i = SECTIONS.findIndex((x) => x.title === title);
  return SECTIONS[i]?.anchor ?? `set-${i}`;
};

function SettingSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section
      id={sectionId(title)}
      data-setting-section={title}
      className="mb-8"
      style={{ scrollMarginTop: "calc(var(--shell-toolbar-h) + var(--sp-6))" }}
    >
      <h2 className="section-title mb-3">{title}</h2>
      {children}
    </section>
  );
}

/** 左邊的分節導覽：點了捲到那一節；捲動時標出目前在哪一節 */
function SectionNav() {
  const [active, setActive] = useState(SECTIONS[0].title);
  useEffect(() => {
    const els = Array.from(document.querySelectorAll<HTMLElement>("[data-setting-section]"));
    if (els.length === 0) return;
    // 開頭已經捲過視窗上緣三分之一的最後一節，就是目前在讀的那一節
    let raf = 0;
    const update = () => {
      raf = 0;
      const line = window.innerHeight / 3;
      let cur = els[0];
      for (const el of els) if (el.getBoundingClientRect().top <= line) cur = el;
      setActive(cur.dataset.settingSection!);
    };
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(update); };
    window.addEventListener("scroll", onScroll, { passive: true });
    update();
    return () => {
      window.removeEventListener("scroll", onScroll);
      if (raf) cancelAnimationFrame(raf);
    };
  }, []);
  return (
    <nav
      aria-label="設定分節"
      className="hidden nav:flex flex-col gap-0.5 shrink-0 sticky"
      style={{ width: 176, top: "calc(var(--shell-toolbar-h) + var(--sp-6))" }}
    >
      {SECTIONS.map(({ title, icon }) => (
        <button
          key={title}
          type="button"
          className="nav-item"
          aria-current={active === title ? "page" : undefined}
          onClick={() => {
            setActive(title);
            document.getElementById(sectionId(title))?.scrollIntoView({ behavior: "smooth", block: "start" });
          }}
        >
          <Icon name={icon} size={16} />
          <span className="nav-label">{title}</span>
        </button>
      ))}
    </nav>
  );
}

/* ─── Paper input ───────────────────────────────────────────── */
function PaperInput({
  type = "text",
  placeholder,
  value,
  onChange,
  suffix,
}: {
  type?: string;
  placeholder?: string;
  value: string;
  onChange: (v: string) => void;
  suffix?: React.ReactNode;
}) {
  return (
    <div className="relative">
      <input
        type={type}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="input tabular-nums pr-10"
      />
      {suffix && (
        <div className="absolute right-3 top-1/2 -translate-y-1/2">{suffix}</div>
      )}
    </div>
  );
}

/* ─── Chrome 剪藏外掛安裝卡 ─────────────────────────────────── */
const CLIPPER_DIRNAME = "chrome-extension";
const CLIPPER_EXAMPLE = "範例：D:\\你的專案\\distil\\chrome-extension";

function ClipperCard() {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  const copyDir = async () => {
    try {
      await navigator.clipboard.writeText(CLIPPER_DIRNAME);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      /* 剪貼簿被擋就算了，名稱本身看得到 */
    }
  };

  return (
    <div className="paper rounded-2xl px-5 py-4 mb-10" style={{ border: "1px solid var(--ap-sep-soft)" }}>
      {/* header：與「新手教學」同結構（用 div 不用 button，避免圖示 ligature 失效） */}
      <div onClick={() => setOpen((v) => !v)} className="flex items-center gap-4 cursor-pointer">
        <div
          className="w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
          style={{ background: "var(--ap-accent-bg)" }}
        >
          <Icon name="extension" filled style={{ fontSize: 20, color: "var(--ap-accent-text)" }} />
        </div>
        <div className="flex-1">
          <div className="text-base font-medium" style={{ color: "var(--ap-text)" }}>Chrome 剪藏外掛</div>
          <div className="text-sm mt-0.5" style={{ color: "var(--ap-text-2)" }}>
            在網頁上劃線右鍵就存進筆記庫。筍記沒開也能先存，開了自動補匯入。
          </div>
        </div>
        <Icon name="chevron_right" className="shrink-0"
          style={{ fontSize: 20, color: "var(--ap-text-3)", transform: open ? "rotate(90deg)" : "none", transition: "transform .15s" }} />
      </div>

      {open && (
        <div className="mt-4 pt-4" style={{ borderTop: "1px solid var(--ap-sep-soft)" }}>
          <div className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>
            這個外掛沒有上架商店，用開發人員模式手動載入即可：
          </div>
          <ol className="mt-3 space-y-2 text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>
            <li>1. 網址列輸入 <code className="tabular-nums px-1 rounded" style={{ background: "var(--ap-accent-bg)" }}>chrome://extensions</code>（不能從這裡自動跳，請自己貼上）</li>
            <li>2. 打開右上角「開發人員模式」</li>
            <li>3. 點「載入未封裝項目」，選你存放筍記專案資料夾裡的 <code className="tabular-nums px-1 rounded" style={{ background: "var(--ap-accent-bg)" }}>chrome-extension</code> 子資料夾</li>
          </ol>
          <div className="mt-3 flex items-center gap-2">
            <code
              className="flex-1 tabular-nums text-sm px-3 py-2 rounded-lg overflow-x-auto whitespace-nowrap"
              style={{ background: "var(--paper-2, var(--ap-accent-bg))", color: "var(--ap-text-2)" }}
            >
              {CLIPPER_EXAMPLE}
            </code>
            <button
              onClick={copyDir}
              className="btn btn-soft btn-sm shrink-0" >
              <Icon name={copied ? "check" : "content_copy"} filled style={{ fontSize: 15 }} />
              {copied ? "已複製" : "複製資料夾名稱"}
            </button>
          </div>
          <div className="text-xs mt-3" style={{ color: "var(--ap-text-2)" }}>
            載入後在任何網頁選一段文字 → 右鍵「存到筍記」。第一次會自動連到這台電腦上的筍記
            <code className="tabular-nums mx-1">http://127.0.0.1:8000</code>，要改就點外掛圖示。
          </div>
        </div>
      )}
    </div>
  );
}

/* ─── 備份與還原 ────────────────────────────────────────────── */
function BackupCard() {
  const [exporting, setExporting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const doExport = async () => {
    setErr(""); setMsg(""); setExporting(true);
    try {
      // 整庫打包要拍快照＋壓縮，不能用一般 35 秒逾時的 fetch
      const res = await fetch(`${API_BASE}/api/v1/backup/export`);
      if (!res.ok) throw new Error(await parseErrorDetail(res));
      const blob = await res.blob();
      const now = new Date();
      const pad = (n: number) => String(n).padStart(2, "0");
      const name = `distil-backup-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}.zip`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      URL.revokeObjectURL(url);
      setMsg("備份檔已下載。放進 Google Drive 資料夾或隨身碟，就是一份異地備份。");
    } catch (e) {
      setErr(`匯出失敗：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setExporting(false);
    }
  };

  const doImport = async (f: File) => {
    const yes = await ask({
      title: "用備份檔蓋掉目前的筆記庫？",
      body: "匯入前會先把現況留一份在資料夾裡（ainote.pre-import.db），出錯救得回來。",
      confirmLabel: "匯入",
      danger: true,
    });
    if (!yes) return;
    setErr(""); setMsg(""); setImporting(true);
    try {
      const fd = new FormData();
      fd.append("file", f);
      const res = await fetch(`${API_BASE}/api/v1/backup/import`, { method: "POST", body: fd });
      if (!res.ok) throw new Error(await parseErrorDetail(res));
      const d = (await res.json()) as { notes: number; drafts: number };
      setMsg(`匯入完成：${d.notes} 則筆記、${d.drafts} 篇文章。頁面即將重新整理。`);
      window.setTimeout(() => window.location.reload(), 2500);
    } catch (e) {
      setErr(`匯入失敗：${e instanceof Error ? e.message : String(e)}`);
      setImporting(false);
    }
  };

  return (
    <div className="paper rounded-2xl px-5 py-4">
      <p className="text-sm mb-4" style={{ color: "var(--ap-text-body)" }}>
        把筆記、分類、文章和 AI 分析結果打包成一個 zip 檔。換電腦時在新機器上匯入這個檔，內容就跟現在一模一樣，不用重跑分析。
      </p>
      <div className="flex gap-2 flex-wrap">
        <button
          onClick={doExport}
          disabled={exporting || importing}
          className="btn btn-ghost inline-flex items-center gap-1.5"
          style={{ border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-body)", opacity: exporting ? 0.6 : 1 }}
        >
          <Icon name={exporting ? "hourglass_top" : "download"} filled style={{ fontSize: 16 }} />
          {exporting ? "打包中⋯" : "匯出完整備份"}
        </button>
        <label
          className="btn btn-ghost inline-flex items-center gap-1.5 cursor-pointer"
          style={{ border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-body)", opacity: importing ? 0.6 : 1 }}
        >
          <Icon name={importing ? "hourglass_top" : "upload"} filled style={{ fontSize: 16 }} />
          {importing ? "匯入中⋯" : "匯入備份檔"}
          <input
            type="file"
            accept=".zip"
            className="hidden"
            disabled={exporting || importing}
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) void doImport(f);
            }}
          />
        </label>
      </div>
      {msg && <p className="text-sm mt-3" style={{ color: "var(--ap-text-body)" }}>{msg}</p>}
      {err && <p className="text-sm mt-3" style={{ color: "var(--ap-danger)" }}>{err}</p>}
      <p className="text-xs mt-3" style={{ color: "var(--ap-text-2)" }}>
        資料庫幾百 MB 的話，打包和匯入各要幾十秒，別關視窗。備份檔含你的全部筆記內容，放雲端請放在自己帳號的私人資料夾。
      </p>
    </div>
  );
}

/* ─── 支援對話入口 ──────────────────────────────────────────── */
function SupportRow() {
  const unread = useSupportUnread();
  return (
    <Link
      href="/support"
      className="paper flex items-center gap-4 px-5 py-4 rounded-xl hover-lift transition-all"
      style={{ textDecoration: "none", color: "var(--ap-text)" }}
    >
      <span
        className="w-10 h-10 rounded-md flex items-center justify-center shrink-0"
        style={{ background: "var(--ap-accent-bg)", color: "var(--ap-accent-deep)" }}
      >
        <Icon name="chat" size={20} />
      </span>
      <span className="flex-1 min-w-0">
        <span className="block font-medium text-base mb-0.5">支援對話</span>
        <span className="block" style={{ color: "var(--ap-text-2)" }}>哪裡壞了、看不懂、想要什麼功能，直接跟多米說。</span>
      </span>
      {unread > 0 && (
        <span className="font-semibold shrink-0" style={{ color: "var(--ap-accent-deep)" }}>{unread} 則新回覆</span>
      )}
      <Icon name="chevron_right" size={16} className="shrink-0" style={{ color: "var(--ap-text-2)" }} />
    </Link>
  );
}

/* ─── Main page ─────────────────────────────────────────────── */
export default function SettingsPage() {
  const { startTour } = useCoach();
  const qc = useQueryClient();
  const { data: embedding, isLoading: embeddingLoading } = useEmbeddingStatus();
  const { data: syncStatus } = useSyncStatus();
  /* Design prefs */
  const [theme, setTheme] = useState<Theme>("system");
  const [themeError, setThemeError] = useState("");

  /* Backend settings */
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [aiMode, setAiMode] = useState<"claude_code" | "codex_cli" | "api">("claude_code");
  const [codexModelLow, setCodexModelLow] = useState("gpt-5.6-luna");
  const [codexModelMid, setCodexModelMid] = useState("gpt-5.6-terra");
  const [codexModelHigh, setCodexModelHigh] = useState("gpt-5.6-sol");
  const [apiProtocol, setApiProtocol] = useState<"openai" | "anthropic">("openai");
  const [apiBaseUrl, setApiBaseUrl] = useState("");
  const [apiModel, setApiModel] = useState("");
  const [apiAdvanced, setApiAdvanced] = useState(false);
  const [apiModelLow, setApiModelLow] = useState("");
  const [apiModelMid, setApiModelMid] = useState("");
  const [apiModelHigh, setApiModelHigh] = useState("");
  const [anthropicKey, setAnthropicKey] = useState("");
  const [openaiKey, setOpenaiKey] = useState("");
  const [showAnthropic, setShowAnthropic] = useState(false);
  const [showOpenai, setShowOpenai] = useState(false);
  const [articleThreshold, setArticleThreshold] = useState(150);
  const [minClusterNotes, setMinClusterNotes] = useState(2);
  const [connectionSimilarity, setConnectionSimilarity] = useState(0.6);
  const [maxConnectionsPerNote, setMaxConnectionsPerNote] = useState(6);
  const [skipConnectorLlm, setSkipConnectorLlm] = useState(false);
  const [draftMaxChars, setDraftMaxChars] = useState(2500);
  const [wordMin, setWordMin] = useState(3000);
  const [wordMax, setWordMax] = useState(5000);
  // 並發/每輪批次已從 UI 退役（純技術旋鈕，預設 3/5/5 是實測甜蜜點；config.json 仍可調）
  const [draftSmallModel, setDraftSmallModel] = useState("claude-haiku-4-5-20251001");
  const [draftSmallThreshold, setDraftSmallThreshold] = useState(10);
  const [chatModel, setChatModel] = useState("claude-haiku-4-5-20251001");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [fetchError, setFetchError] = useState("");
  const [saveError, setSaveError] = useState("");

  /* 語意引擎用 OpenAI 時金鑰才是必填：沒存過、這次也沒輸入 → 提示欄位未完成。
     引擎狀態還在讀就先不亮警示；讀不到時當成 OpenAI */
  const openaiRequired = !embeddingLoading && embedding?.provider !== "local";
  const openaiMissing = openaiRequired && !settings?.openai_api_key_set && !openaiKey.trim();

  /* 測試連線 */
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; msg: string } | null>(null);

  /* 偵測可用模型 */
  const [detecting, setDetecting] = useState(false);
  const [detectResult, setDetectResult] = useState<{ ok: boolean; msg: string; models: string[] } | null>(null);
  const [npmCopied, setNpmCopied] = useState(false);

  /* 從別頁帶 #錨點 進來（例如種下頁「到設定調整」）：等版面站穩再捲到那一節 */
  useEffect(() => {
    const id = decodeURIComponent(window.location.hash.slice(1));
    if (!id) return;
    const t = window.setTimeout(() => document.getElementById(id)?.scrollIntoView({ block: "start" }), 120);
    return () => window.clearTimeout(t);
  }, []);

  /* Load design prefs：先用快取讓格子不跳，再以後端為準 */
  useEffect(() => {
    setTheme(readCachedTheme());
    api.settings.get()
      .then((s) => { if (isTheme(s.ui_theme)) { setTheme(s.ui_theme); applyTheme(s.ui_theme); } })
      .catch(() => { /* 後端沒醒就維持快取 */ });
  }, []);

  /* Load backend settings */
  useEffect(() => {
    fetchWithTimeout(`${API_BASE}/api/v1/settings`, { method: "GET" })
      .then(async (r) => {
        if (!r.ok) throw new Error(await parseErrorDetail(r));
        return r.json() as Promise<SettingsData>;
      })
      .then((data) => {
        setSettings(data);
        if (data.ai_mode === "api" || data.ai_mode === "claude_code" || data.ai_mode === "codex_cli") setAiMode(data.ai_mode);
        if (typeof data.codex_model_low === "string") setCodexModelLow(data.codex_model_low);
        if (typeof data.codex_model_mid === "string") setCodexModelMid(data.codex_model_mid);
        if (typeof data.codex_model_high === "string") setCodexModelHigh(data.codex_model_high);
        if (data.api_protocol === "openai" || data.api_protocol === "anthropic") setApiProtocol(data.api_protocol);
        if (typeof data.api_base_url === "string") setApiBaseUrl(data.api_base_url);
        if (typeof data.api_model === "string") setApiModel(data.api_model);
        setApiAdvanced(Boolean(data.api_advanced));
        if (typeof data.api_model_low === "string") setApiModelLow(data.api_model_low);
        if (typeof data.api_model_mid === "string") setApiModelMid(data.api_model_mid);
        if (typeof data.api_model_high === "string") setApiModelHigh(data.api_model_high);
        setArticleThreshold(data.article_threshold);
        setMinClusterNotes(data.min_cluster_notes_for_draft ?? 2);
        setConnectionSimilarity(data.connection_similarity_threshold ?? 0.6);
        setMaxConnectionsPerNote(data.max_connections_per_note ?? 6);
        setSkipConnectorLlm(Boolean(data.skip_connector_llm_verification));
        setDraftMaxChars(data.draft_max_chars_per_note ?? 2500);
        if (typeof data.draft_word_target_min === "number") setWordMin(data.draft_word_target_min);
        if (typeof data.draft_word_target_max === "number") setWordMax(data.draft_word_target_max);
        if (data.draft_small_cluster_model) setDraftSmallModel(data.draft_small_cluster_model);
        if (typeof data.draft_small_cluster_threshold === "number") setDraftSmallThreshold(data.draft_small_cluster_threshold);
        if (data.chat_model) setChatModel(data.chat_model);
      })
      .catch((e: unknown) => {
        if (e instanceof Error && e.name === "AbortError") {
          setFetchError(`連線逾時（${FETCH_TIMEOUT_MS / 1000} 秒）：筍記的背景程式可能還沒醒，等一下再重新整理。`);
        } else {
          setFetchError(e instanceof Error ? e.message : "連不上筍記的背景程式");
        }
      });
  }, []);

  const pickTheme = (t: Theme) => {
    setTheme(t);
    applyTheme(t);  // 立刻換，不用按儲存
    setThemeError("");
    api.settings.setTheme(t).catch(() => setThemeError("色調這次沒存起來，下次打開可能跳回舊的。"));
  };

  // 這頁要送出的欄位，跟 save() 的 body 是同一份
  const formValues = {
    anthropic_api_key: anthropicKey,
    openai_api_key: openaiKey,
    draft_word_target_min: wordMin,
    draft_word_target_max: wordMax,
    ai_mode: aiMode,
    codex_model_low: codexModelLow,
    codex_model_mid: codexModelMid,
    codex_model_high: codexModelHigh,
    api_protocol: apiProtocol,
    api_base_url: apiBaseUrl,
    api_model: apiModel,
    api_advanced: apiAdvanced,
    api_model_low: apiModelLow,
    api_model_mid: apiModelMid,
    api_model_high: apiModelHigh,
  };
  // 有沒有沒存的變更（審查 #37）：拿後端最後一次回來的值當基準，金鑰欄有字就算有變更
  const dirty = !!settings && (
    !!anthropicKey.trim() || !!openaiKey.trim() ||
    wordMin !== (settings.draft_word_target_min ?? wordMin) ||
    wordMax !== (settings.draft_word_target_max ?? wordMax) ||
    aiMode !== (settings.ai_mode ?? aiMode) ||
    codexModelLow !== (settings.codex_model_low ?? codexModelLow) ||
    codexModelMid !== (settings.codex_model_mid ?? codexModelMid) ||
    codexModelHigh !== (settings.codex_model_high ?? codexModelHigh) ||
    apiProtocol !== (settings.api_protocol ?? apiProtocol) ||
    apiBaseUrl !== (settings.api_base_url ?? apiBaseUrl) ||
    apiModel !== (settings.api_model ?? apiModel) ||
    apiAdvanced !== Boolean(settings.api_advanced) ||
    apiModelLow !== (settings.api_model_low ?? apiModelLow) ||
    apiModelMid !== (settings.api_model_mid ?? apiModelMid) ||
    apiModelHigh !== (settings.api_model_high ?? apiModelHigh)
  );

  const save = async () => {
    // 設定尚未成功載入就不准存：否則會把前端寫死的初始值 POST 回去、靜默蓋掉後端調校值
    // （含把省錢旗標翻成 false）。GET 逾時後按儲存就會踩到（2026-07-11）。
    if (!settings) {
      setSaveError("設定尚未載入完成，請重新整理後再儲存。");
      return;
    }
    setSaving(true);
    setSaveError("");
    const safety = window.setTimeout(() => {
      setSaving(false);
      setSaveError(`連線異常：超過 ${Math.round((FETCH_TIMEOUT_MS + 5000) / 1000)} 秒仍無回應。`);
    }, FETCH_TIMEOUT_MS + 5000);
    try {
      // 只送 UI 真正有控制項的欄位。退役欄位（threshold 群、data_dir、skip_connector、
      // draft_small_*、chat_model 等）不再回送——後端 None-guard 會保留現值，避免靜默覆蓋。
      const res = await fetchWithTimeout(`${API_BASE}/api/v1/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(formValues),
      });
      if (!res.ok) throw new Error(await parseErrorDetail(res));
      const updated: SettingsData = await res.json();
      setSettings(updated);
      if (openaiKey.trim()) void qc.invalidateQueries({ queryKey: EMBEDDING_QUERY_KEY });
      setConnectionSimilarity(updated.connection_similarity_threshold ?? 0.6);
      setMaxConnectionsPerNote(updated.max_connections_per_note ?? 6);
      setSkipConnectorLlm(Boolean(updated.skip_connector_llm_verification));
      setDraftMaxChars(updated.draft_max_chars_per_note ?? 2500);
      if (typeof updated.draft_word_target_min === "number") setWordMin(updated.draft_word_target_min);
      if (typeof updated.draft_word_target_max === "number") setWordMax(updated.draft_word_target_max);
      if (updated.draft_small_cluster_model) setDraftSmallModel(updated.draft_small_cluster_model);
      if (typeof updated.draft_small_cluster_threshold === "number") setDraftSmallThreshold(updated.draft_small_cluster_threshold);
      if (updated.chat_model) setChatModel(updated.chat_model);
      if (updated.api_protocol === "openai" || updated.api_protocol === "anthropic") setApiProtocol(updated.api_protocol);
      if (typeof updated.codex_model_low === "string") setCodexModelLow(updated.codex_model_low);
      if (typeof updated.codex_model_mid === "string") setCodexModelMid(updated.codex_model_mid);
      if (typeof updated.codex_model_high === "string") setCodexModelHigh(updated.codex_model_high);
      if (typeof updated.api_base_url === "string") setApiBaseUrl(updated.api_base_url);
      if (typeof updated.api_model === "string") setApiModel(updated.api_model);
      setApiAdvanced(Boolean(updated.api_advanced));
      if (typeof updated.api_model_low === "string") setApiModelLow(updated.api_model_low);
      if (typeof updated.api_model_mid === "string") setApiModelMid(updated.api_model_mid);
      if (typeof updated.api_model_high === "string") setApiModelHigh(updated.api_model_high);
      setAnthropicKey("");
      setOpenaiKey("");
      setSaved(true);
      setTimeout(() => setSaved(false), 4000);
    } catch (e) {
      const aborted = e instanceof Error && e.name === "AbortError";
      setSaveError(
        aborted
          ? `儲存逾時（${FETCH_TIMEOUT_MS / 1000} 秒）沒有收到回應。`
          : e instanceof Error ? e.message : "儲存失敗"
      );
    } finally {
      window.clearTimeout(safety);
      setSaving(false);
    }
  };

  /* 測試連線與偵測模型都測「已儲存的設定」，所以動作前先把畫面上的 AI 設定送出，
     否則 UI 已切到 Codex、後端卻還在測舊的 Claude 設定。 */
  const saveAiSettings = async (signal: AbortSignal) => {
    const saveRes = await fetch(`${API_BASE}/api/v1/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        anthropic_api_key: anthropicKey,
        openai_api_key: openaiKey,
        ai_mode: aiMode,
        codex_model_low: codexModelLow,
        codex_model_mid: codexModelMid,
        codex_model_high: codexModelHigh,
        api_protocol: apiProtocol,
        api_base_url: apiBaseUrl,
        api_model: apiModel,
        api_advanced: apiAdvanced,
        api_model_low: apiModelLow,
        api_model_mid: apiModelMid,
        api_model_high: apiModelHigh,
      }),
      signal,
    });
    if (!saveRes.ok) throw new Error(await parseErrorDetail(saveRes));
    const updated = (await saveRes.json()) as SettingsData;
    setSettings(updated);
    if (openaiKey.trim()) void qc.invalidateQueries({ queryKey: EMBEDDING_QUERY_KEY });
    setAnthropicKey("");
    setOpenaiKey("");
  };

  const testConnection = async () => {
    if (!settings) {
      setTestResult({ ok: false, msg: "設定尚未載入完成，請重新整理後再試。" });
      return;
    }
    setTesting(true);
    setTestResult(null);
    const ctrl = new AbortController();
    const t = window.setTimeout(() => ctrl.abort(), 40_000);
    try {
      await saveAiSettings(ctrl.signal);

      const res = await fetch(`${API_BASE}/api/v1/settings/test-connection`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
      });
      if (!res.ok) throw new Error(await parseErrorDetail(res));
      const data = (await res.json()) as { ok: boolean; model?: string; reply?: string; error?: string };
      if (data.ok) {
        setTestResult({ ok: true, msg: data.model ? `可用（${data.model}）` : "可用" });
      } else {
        setTestResult({ ok: false, msg: data.error || "連線失敗" });
      }
    } catch (e) {
      const aborted = e instanceof Error && e.name === "AbortError";
      setTestResult({
        ok: false,
        msg: aborted ? "測試逾時（40 秒沒有回應）：確認 AI 引擎已經設定好，再試一次。" : e instanceof Error ? e.message : "測試失敗",
      });
    } finally {
      window.clearTimeout(t);
      setTesting(false);
    }
  };

  /* 偵測目前這套設定有哪些模型可用，並把最新的直接填進欄位。
     CLI 模式沒有可查詢的端點（改用別名自動跟版），只有自訂 API 能真的問到清單。 */
  const detectModels = async () => {
    if (!settings) {
      setDetectResult({ ok: false, msg: "設定尚未載入完成，請重新整理後再試。", models: [] });
      return;
    }
    setDetecting(true);
    setDetectResult(null);
    const ctrl = new AbortController();
    const t = window.setTimeout(() => ctrl.abort(), 40_000);
    try {
      await saveAiSettings(ctrl.signal);

      const res = await fetch(`${API_BASE}/api/v1/settings/detect-models`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: ctrl.signal,
      });
      if (!res.ok) throw new Error(await parseErrorDetail(res));
      const data = (await res.json()) as {
        ok: boolean;
        models?: string[];
        suggestion?: Record<string, string>;
        hint?: string;
        error?: string;
      };
      if (!data.ok) {
        setDetectResult({ ok: false, msg: data.error || "偵測失敗", models: [] });
        return;
      }

      // 只有自訂 API 需要把型號寫進欄位；CLI 模式的別名本來就是預設值，不用動使用者的設定。
      const s = data.suggestion || {};
      let filled = false;
      if (aiMode === "api" && Object.keys(s).length > 0) {
        if (apiAdvanced) {
          if (s.low) setApiModelLow(s.low);
          if (s.mid) setApiModelMid(s.mid);
          if (s.high) setApiModelHigh(s.high);
        } else {
          setApiModel(s.mid || s.high || s.low || "");
        }
        filled = true;
      }
      setDetectResult({
        ok: true,
        msg: filled ? `${data.hint || ""}已把最新的填進上面的欄位，確認後按「儲存設定」。` : data.hint || "偵測完成。",
        models: data.models || [],
      });
    } catch (e) {
      const aborted = e instanceof Error && e.name === "AbortError";
      setDetectResult({
        ok: false,
        msg: aborted ? "偵測逾時（40 秒沒有回應）：確認端點網址連得上，再試一次。" : e instanceof Error ? e.message : "偵測失敗",
        models: [],
      });
    } finally {
      window.clearTimeout(t);
      setDetecting(false);
    }
  };

  const hasApiModel = apiAdvanced
    ? Boolean(apiModel.trim() || apiModelLow.trim() || apiModelMid.trim() || apiModelHigh.trim())
    : Boolean(apiModel.trim());
  const isReady =
    aiMode === "claude_code" || aiMode === "codex_cli"
      ? true
      : Boolean((settings?.anthropic_api_key_set || anthropicKey) && hasApiModel);
  const hasDeprecated =
    settings &&
    (isLikelyDeprecatedAnthropicModel(settings.analyzer_model || "") ||
      isLikelyDeprecatedAnthropicModel(settings.connector_model || ""));

  /* ── Render ── */
  return (
    <div className="page">
      <div className="page-head">
        <h1 className="page-title">設定</h1>
      </div>
      <div className="flex gap-8 items-start">
      <SectionNav />
      <div className="flex-1 min-w-0" style={{ maxWidth: 720 }}>

      {/* ── 開始使用：新手教學、Chrome 剪藏外掛 ── */}
      <SettingSection title="開始使用">
        <Link
          href="/guide"
          className="paper px-4 py-3 mb-3 flex items-center gap-3 hover-lift"
          style={{ textDecoration: "none" }}
        >
          <div
            className="w-8 h-8 rounded-md flex items-center justify-center shrink-0"
            style={{ background: "var(--ap-accent-bg)" }}
          >
            <Icon name="school" size={16} style={{ color: "var(--ap-accent-text)" }} />
          </div>
          <div className="flex-1">
            <div className="text-base font-medium" style={{ color: "var(--ap-text)" }}>新手教學</div>
            <div className="text-sm mt-0.5" style={{ color: "var(--ap-text-2)" }}>第一次用？一頁看懂每個地方在幹嘛。</div>
          </div>
          <Icon name="chevron_right" className="shrink-0" size={16} style={{ color: "var(--ap-text-3)" }} />
        </Link>
        <button
          type="button"
          onClick={startTour}
          className="paper px-4 py-3 mb-3 flex items-center gap-3 hover-lift w-full text-left"
        >
          <div
            className="w-8 h-8 rounded-md flex items-center justify-center shrink-0"
            style={{ background: "var(--ap-accent-bg)" }}
          >
            <Icon name="target" size={16} style={{ color: "var(--ap-accent-text)" }} />
          </div>
          <div className="flex-1">
            <div className="text-base font-medium" style={{ color: "var(--ap-text)" }}>重看導覽</div>
            <div className="text-sm mt-0.5" style={{ color: "var(--ap-text-2)" }}>再帶你走一遍，五步就結束。</div>
          </div>
          <Icon name="chevron_right" className="shrink-0" size={16} style={{ color: "var(--ap-text-3)" }} />
        </button>
        <ClipperCard />
      </SettingSection>

      {/* ── 色調 ── */}
      <SettingSection title="色調">
        <div className="flex gap-3" role="radiogroup" aria-label="色調">
          {THEMES.map(({ k, label, desc, bg, ink }) => (
            <button
              key={k}
              role="radio"
              aria-checked={theme === k}
              onClick={() => pickTheme(k)}
              className="flex-1 rounded-lg p-3 text-left hover-lift"
              style={{
                background: bg, color: ink,
                outline: theme === k ? "2px solid var(--ap-accent)" : "1px solid var(--ap-border)",
                outlineOffset: theme === k ? -2 : -1,
              }}
            >
              <div className="tabular-nums text-xs font-medium mb-1" style={k === "system" ? { background: "var(--ap-surface)", color: "var(--ap-text)", display: "inline-block", padding: "0 6px", borderRadius: 6 } : undefined}>{label}</div>
              <div style={k === "system" ? { fontSize: "var(--fs-caption)", background: "var(--ap-surface)", color: "var(--ap-text-body)", display: "inline-block", padding: "0 6px", borderRadius: 6 } : { fontSize: "var(--fs-caption)", opacity: 0.7 }}>{desc}</div>
              {theme === k && (
                <Icon name="check_circle" className="mt-2 block" filled style={{ fontSize: 16, color: k === "system" ? "var(--ap-text)" : undefined }} />
              )}
            </button>
          ))}
        </div>
        {themeError && <p className="text-sm mt-3" style={{ color: "var(--ap-danger)" }}>{themeError}</p>}
      </SettingSection>

      {/* ── API 設定 ── */}
      <SettingSection title="API 金鑰">
        {/* AI Engine toggle */}
        <div className="paper rounded-2xl px-5 py-4 mb-5">
          <div className="tabular-nums text-xs mb-3" style={{ color: "var(--ap-text-2)" }}>
            AI 引擎
          </div>
          <div className="flex flex-wrap gap-2">
            {(
              [
                { k: "claude_code" as const, label: "Claude Code", desc: "本機 claude CLI（Max / Pro 訂閱）" },
                { k: "codex_cli" as const,   label: "Codex", desc: "本機 codex CLI（ChatGPT 訂閱）" },
                { k: "api" as const,         label: "自訂 API", desc: "自填端點，支援 DeepSeek 等" },
              ] as const
            ).map(({ k, label, desc }) => (
              <button
                key={k}
                onClick={() => setAiMode(k)}
                className="flex-1 px-3 py-2.5 text-left cursor-pointer rounded-lg"
                style={{
                  minWidth: 160,
                  background: aiMode === k ? "var(--ap-accent-bg)" : "var(--ap-surface)",
                  boxShadow: `inset 0 0 0 1.5px ${aiMode === k ? "var(--ap-accent)" : "var(--ap-border)"}`,
                }}
              >
                <div className="flex items-center gap-2 mb-0.5">
                  <span
                    className="w-3.5 h-3.5 rounded-full border flex items-center justify-center shrink-0"
                    style={{
                      borderColor: aiMode === k ? "var(--ap-accent)" : "var(--ap-border-strong)",
                      background: aiMode === k ? "var(--ap-accent)" : "transparent",
                    }}
                  >
                    {aiMode === k && (
                      <span className="block w-1.5 h-1.5 rounded-full" style={{ background: "var(--ap-accent-on)" }} />
                    )}
                  </span>
                  <span className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>{label}</span>
                </div>
                <p className="text-xs pl-[22px]" style={{ color: "var(--ap-text-2)" }}>{desc}</p>
              </button>
            ))}
          </div>
          {aiMode === "claude_code" && (
            <div className="mt-3">
              <p className="text-sm" style={{ color: "var(--ap-text-2)" }}>
                呼叫這台電腦上的 <code className="px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>claude</code> 指令，用 Claude Code 的登入身分，不用另外填 API key。
              </p>

              <div className="mt-3 text-sm font-medium" style={{ color: "var(--ap-text)" }}>
                第一次用要先在這台電腦把 claude 準備好：
              </div>
              <ol className="mt-2 space-y-2.5 text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>
                <li>
                  1. 裝 Node.js（
                  <a href="https://nodejs.org" target="_blank" rel="noopener noreferrer" style={{ color: "var(--ap-accent-text)", textDecoration: "underline" }}>nodejs.org</a>
                  ）
                </li>
                <li>
                  2. 開終端機，貼上這行安裝：
                  <span className="mt-1.5 flex items-center gap-2">
                    <code
                      className="flex-1 tabular-nums text-sm px-3 py-2 rounded-lg overflow-x-auto whitespace-nowrap"
                      style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text)" }}
                    >
                      npm i -g @anthropic-ai/claude-code
                    </code>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText("npm i -g @anthropic-ai/claude-code");
                          setNpmCopied(true);
                          window.setTimeout(() => setNpmCopied(false), 1500);
                        } catch { /* 剪貼簿被擋就算了，指令本身看得到 */ }
                      }}
                      className="btn btn-soft btn-sm shrink-0" >
                      <Icon name={npmCopied ? "check" : "content_copy"} filled style={{ fontSize: 15 }} />
                      {npmCopied ? "已複製" : "複製"}
                    </button>
                  </span>
                </li>
                <li>
                  3. 打 <code className="tabular-nums px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>claude</code>，照指示登入你的 Anthropic 帳號（Pro / Max 訂閱或 API 額度）
                </li>
                <li>
                  4. 回來按下面「測試連線」確認
                </li>
              </ol>
            </div>
          )}
          {aiMode === "codex_cli" && (
            <div className="mt-3">
              <p className="text-sm" style={{ color: "var(--ap-text-2)" }}>
                呼叫這台電腦上的 <code className="px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>codex</code> 指令，使用 ChatGPT 帳號內含的 Codex 額度，不會改走 API 計費。
              </p>
              <ol className="mt-3 space-y-2.5 text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>
                <li>1. 開終端機，執行 <code className="tabular-nums px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>npm install -g @openai/codex</code></li>
                <li>2. 執行 <code className="tabular-nums px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>codex login</code>，在瀏覽器登入 ChatGPT</li>
                <li>3. 回來儲存設定，再按「測試連線」</li>
              </ol>
              <div className="mt-4 space-y-2.5">
                {([
                  { label: "Haiku 同級", note: "高頻、快速任務", value: codexModelLow, set: setCodexModelLow },
                  { label: "Sonnet 同級", note: "主力分析與寫作", value: codexModelMid, set: setCodexModelMid },
                  { label: "Opus 同級", note: "最高品質任務", value: codexModelHigh, set: setCodexModelHigh },
                ] as const).map((item) => (
                  <label key={item.label} className="grid grid-cols-[92px_1fr] items-center gap-3">
                    <span className="text-xs" style={{ color: "var(--ap-text-body)" }}>
                      <strong className="block" style={{ color: "var(--ap-text)" }}>{item.label}</strong>
                      {item.note}
                    </span>
                    <input
                      value={item.value}
                      onChange={(e) => item.set(e.target.value)}
                      className="w-full rounded-lg px-3 py-2 text-sm tabular-nums"
                      style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text)" }}
                    />
                  </label>
                ))}
              </div>
            </div>
          )}
          {aiMode === "api" && (
            <p className="mt-3 text-sm" style={{ color: "var(--ap-text-2)" }}>
              直接呼叫你自訂的 API 端點，按該服務的用量計費。請在下方選協定並填入 Base URL、Model、API Key。
            </p>
          )}

          {/* 測試連線：跑一次極短 prompt，確認 AI 真的打得通 */}
          <div className="mt-4 pt-4" style={{ borderTop: "1px solid var(--ap-sep-soft)" }}>
            <div className="flex items-center gap-3 flex-wrap">
              <button
                onClick={testConnection}
                disabled={testing}
                className="btn btn-ghost inline-flex items-center gap-1.5"
                style={{ border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-body)", opacity: testing ? 0.6 : 1 }}
              >
                <Icon name={testing ? "hourglass_top" : "wifi_tethering"} filled style={{ fontSize: 16 }} />
                {testing ? "測試中⋯" : "測試連線"}
              </button>
              <button
                onClick={detectModels}
                disabled={detecting}
                className="btn btn-ghost inline-flex items-center gap-1.5"
                style={{ border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-body)", opacity: detecting ? 0.6 : 1 }}
              >
                <Icon name={detecting ? "hourglass_top" : "travel_explore"} filled style={{ fontSize: 16 }} />
                {detecting ? "偵測中⋯" : "偵測最新模型"}
              </button>
              <span className="text-xs" style={{ color: "var(--ap-text-2)" }}>
                會先儲存目前選擇的 AI 引擎，再跑一句極短測試。
              </span>
            </div>

            {testResult && (
              <div
                className="mt-3 rounded-xl px-4 py-3 flex items-start gap-2 text-sm"
                style={
                  testResult.ok
                    ? { background: "var(--sj-success-bg)", border: "1px solid var(--sj-success-line)", color: "var(--sj-success-text)" }
                    : { background: "var(--ap-danger-bg)", border: "1px solid var(--sj-danger-line)", color: "var(--ap-danger)" }
                }
              >
                <Icon name={testResult.ok ? "check_circle" : "error"} className="shrink-0" filled style={{ fontSize: 16, marginTop: 1 }} />
                <span>
                  {testResult.ok ? "✅ " : ""}
                  {testResult.msg}
                </span>
              </div>
            )}

            {detectResult && (
              <div
                className="mt-3 rounded-xl px-4 py-3 text-sm"
                style={
                  detectResult.ok
                    ? { background: "var(--ap-surface-2)", border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-body)" }
                    : { background: "var(--ap-danger-bg)", border: "1px solid var(--sj-danger-line)", color: "var(--ap-danger)" }
                }
              >
                <div className="flex items-start gap-2">
                  <Icon name={detectResult.ok ? "travel_explore" : "error"} className="shrink-0" filled style={{ fontSize: 16, marginTop: 1 }} />
                  <span>{detectResult.msg}</span>
                </div>
                {detectResult.models.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {detectResult.models.slice(0, 12).map((m) => (
                      <span
                        key={m}
                        className="rounded-md px-1.5 py-0.5 text-xs"
                        style={{ background: "var(--ap-surface)", border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-2)" }}
                      >
                        {m}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            {aiMode !== "api" && (
              <p className="mt-2.5 text-xs" style={{ color: "var(--ap-text-2)" }}>
                測試失敗？先確認終端機裡已經登入；剛裝好的話，把筍記關掉重開一次。
              </p>
            )}
          </div>
        </div>

        {fetchError && (
          <div className="paper rounded-xl px-4 py-3 mb-5 flex items-start gap-2 text-sm"
            style={{ border: "1px solid var(--sj-danger-line)", background: "var(--ap-danger-bg)", color: "var(--ap-danger)" }}>
            <Icon name="error" className="shrink-0" filled style={{ fontSize: 16, marginTop: 1 }} />
            <span>{fetchError}</span>
          </div>
        )}

        {/* Status banner */}
        {settings && (
          <div
            className="paper rounded-xl px-4 py-3 mb-5 flex items-center gap-2 text-sm"
            style={
              isReady
                ? { background: "var(--sj-success-bg)", border: "1px solid var(--sj-success-line)", color: "var(--sj-success-text)" }
                : { background: "var(--ap-warning-bg)", border: "1px solid var(--sj-warning-line)", color: "var(--ap-warning)" }
            }
          >
            <Icon name={isReady ? "check_circle" : "warning"} filled style={{ fontSize: 16 }} />
            {aiMode === "claude_code"
              ? "使用 Claude Code 模式（本機 claude CLI），無需 API 金鑰"
              : aiMode === "codex_cli"
                ? "使用 Codex 模式（本機 codex CLI），消耗 ChatGPT 方案內的 Codex 額度"
              : isReady
                ? "自訂 API 端點已設定（Model 與 Key 都已備妥），AI 功能正常運作中"
                : "自訂 API 尚未備妥：請確認已填 Model name 與 API Key"}
          </div>
        )}

        {/* Deprecated model warning */}
        {hasDeprecated && (
          <div className="paper rounded-xl px-4 py-3 mb-5 text-sm"
            style={{ background: "var(--ap-danger-bg)", border: "1px solid var(--sj-danger-line)", color: "var(--ap-danger)" }}>
            <p className="font-semibold mb-1">有個模型可能已經停用了</p>
            <p>
              如果很多筆記顯示「分析失敗」，把筍記關掉重開，會自動換成目前能用的模型。還是不行的話，到下面「聯絡作者」跟我說。
            </p>
          </div>
        )}

        {/* Cost info */}
        <div className="paper rounded-2xl px-5 py-4 mb-5 text-sm">
          <div className="tabular-nums text-xs mb-3" style={{ color: "var(--ap-text-2)" }}>
            API 費用說明
          </div>
          <ul className="space-y-2" style={{ color: "var(--ap-text-body)" }}>
            <li><strong style={{ color: "var(--ap-text)" }}>筆記分析（每則一次）</strong>：種下或重新分析時，請 AI 下標題、寫摘要、貼標籤。</li>
            <li><strong style={{ color: "var(--ap-text)" }}>筆記連結（每則一次）</strong>：分析完後，找出意思相近的筆記接起來。</li>
            <li><strong style={{ color: "var(--ap-text)" }}>長篇文章</strong>：把同一個主題的筆記交給 AI 寫成一篇。</li>
          </ul>
          <div
            className="mt-3 rounded-xl px-3 py-2.5 text-sm"
            style={{ background: "var(--ap-accent-bg)", border: "1px solid var(--ap-accent)", color: "var(--ap-accent-text)" }}
          >
            <strong>省錢提示：</strong>筆記之間要不要接起來，預設只看意思有多接近，不再請 Claude 一對一確認，省下大部分連結的額度。
          </div>
        </div>

        {/* 自訂 API 端點 — only shown in API mode */}
        {aiMode === "api" && (
          <div className="paper rounded-2xl px-5 py-4 mb-4 space-y-4">
            {/* Protocol */}
            <div>
              <label className="text-sm font-medium block mb-1" style={{ color: "var(--ap-text)" }}>協定</label>
              <p className="text-sm mb-2" style={{ color: "var(--ap-text-2)" }}>
                Google Gemini、DeepSeek、OpenRouter、Groq、Ollama、LM Studio 等選 <strong>OpenAI 相容</strong>；Anthropic 相容中轉站選 <strong>Anthropic 相容</strong>。
              </p>
              <select
                value={apiProtocol}
                onChange={(e) => setApiProtocol(e.target.value as "openai" | "anthropic")}
                className="w-full paper rounded-xl px-3 py-2 text-sm"
                style={{ border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-body)" }}
              >
                <option value="openai">OpenAI 相容（/v1/chat/completions，含 DeepSeek）</option>
                <option value="anthropic">Anthropic 相容（/v1/messages）</option>
              </select>
            </div>

            {/* Base URL */}
            <div>
              <label className="text-sm font-medium block mb-1" style={{ color: "var(--ap-text)" }}>Base URL</label>
              <p className="text-sm mb-2" style={{ color: "var(--ap-text-2)" }}>
                端點根網址，例如 <code className="px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>https://api.deepseek.com</code>；
                Gemini 填 <code className="px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>https://generativelanguage.googleapis.com</code>（金鑰 AIza 開頭，後面的路徑筍記會自動補）。留空則用該協定官方端點。
              </p>
              <PaperInput
                type="text"
                placeholder="https://api.deepseek.com"
                value={apiBaseUrl}
                onChange={setApiBaseUrl}
              />
            </div>

            {/* Model name（單一或進階分層）*/}
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>
                  {apiAdvanced ? "分層模型（低 / 中 / 高）" : "Model name（必填）"}
                </label>
                <button
                  type="button"
                  onClick={() => setApiAdvanced((v) => !v)}
                  className="flex items-center gap-1 text-sm"
                  style={{ color: apiAdvanced ? "var(--ap-accent-text)" : "var(--ap-text-2)" }}
                >
                  <Icon name={apiAdvanced ? "toggle_on" : "toggle_off"} style={{ fontSize: 17 }} />
                  進階模式
                </button>
              </div>

              {!apiAdvanced ? (
                <>
                  <p className="text-sm mb-2" style={{ color: "var(--ap-text-2)" }}>
                    此模型會用於所有 AI 工作（分析、連結、文章、對話）。例如 <code className="px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>deepseek-chat</code>、<code className="px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>gemini-flash-latest</code>。開啟「進階模式」可依工作難度分低/中/高三檔各配一個模型省錢。
                  </p>
                  <PaperInput
                    type="text"
                    placeholder="deepseek-chat"
                    value={apiModel}
                    onChange={setApiModel}
                  />
                </>
              ) : (
                <>
                  <p className="text-sm mb-3" style={{ color: "var(--ap-text-2)" }}>
                    軟體很多工作用便宜模型就夠，只有長篇文章才值得動用最強的。依難度分三檔，各填一個模型名稱。<strong>任一檔留空會自動退回其他已填的檔</strong>，不會出錯。
                  </p>

                  {/* 低 */}
                  <div className="mb-3">
                    <label className="text-sm font-medium block mb-0.5" style={{ color: "var(--ap-text)" }}>
                      低階 · 高頻雜活
                    </label>
                    <p className="text-xs mb-1.5" style={{ color: "var(--ap-text-2)" }}>
                      筆記分析、確認連結、替主題取名，量最大、最該省。填最便宜的模型（Haiku 級），例如 <code className="px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>deepseek-chat</code>。
                    </p>
                    <PaperInput type="text" placeholder="低階模型（最便宜）" value={apiModelLow} onChange={setApiModelLow} />
                  </div>

                  {/* 中 */}
                  <div className="mb-3">
                    <label className="text-sm font-medium block mb-0.5" style={{ color: "var(--ap-text)" }}>
                      中階 · 對話
                    </label>
                    <p className="text-xs mb-1.5" style={{ color: "var(--ap-text-2)" }}>
                      寫作夥伴對話——要通順但不必最貴。填中等模型（Sonnet 級）。
                    </p>
                    <PaperInput type="text" placeholder="中階模型（留空退回其他檔）" value={apiModelMid} onChange={setApiModelMid} />
                  </div>

                  {/* 高 */}
                  <div>
                    <label className="text-sm font-medium block mb-0.5" style={{ color: "var(--ap-text)" }}>
                      高階 · 長篇文章與分析
                    </label>
                    <p className="text-xs mb-1.5" style={{ color: "var(--ap-text-2)" }}>
                      長篇文章、缺漏／矛盾／連結分析——最吃品質的地方。填最強的模型（Opus 級），例如 <code className="px-1 rounded" style={{ background: "var(--ap-fill)", border: "1px solid var(--ap-sep-soft)" }}>deepseek-reasoner</code>。
                    </p>
                    <PaperInput type="text" placeholder="高階模型（最強）" value={apiModelHigh} onChange={setApiModelHigh} />
                  </div>
                </>
              )}
            </div>

            {/* API Key */}
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>API Key（必填）</label>
                {settings?.anthropic_api_key_set && (
                  <span className="flex items-center gap-1 text-sm" style={{ color: "var(--ap-accent-text)" }}>
                    <Icon name="check" filled style={{ fontSize: 13 }} />
                    {settings.anthropic_key_preview}
                  </span>
                )}
              </div>
              <PaperInput
                type={showAnthropic ? "text" : "password"}
                placeholder={settings?.anthropic_api_key_set ? "輸入新金鑰以更換" : "sk-..."}
                value={anthropicKey}
                onChange={setAnthropicKey}
                suffix={
                  <button onClick={() => setShowAnthropic(v => !v)} className="btn-icon btn-icon-sm" aria-label={showAnthropic ? "隱藏金鑰" : "顯示金鑰"}>
                    <Icon name={showAnthropic ? "visibility_off" : "visibility"} style={{ fontSize: 16 }} />
                  </button>
                }
              />
            </div>
          </div>
        )}

        {/* 語意引擎：按了就生效，不進「儲存設定」的表單 */}
        <div
          id={EMBEDDING_ANCHOR}
          className="mb-5"
          style={{ scrollMarginTop: "calc(var(--shell-toolbar-h) + var(--sp-6))" }}
        >
          <EmbeddingEngineCard />
        </div>

        {/* OpenAI key：語意引擎用 OpenAI 時必填，缺了它整條 Note → Cluster → Draft
            資料流都不會動；用本機模型時選填 */}
        <div
          className="paper rounded-2xl px-5 py-4"
          style={openaiMissing ? { borderColor: "var(--sj-warning-line)", background: "var(--ap-warning-bg)" } : undefined}
        >
          <div className="flex items-center justify-between mb-1">
            <label className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>
              OpenAI API Key{embeddingLoading ? "" : openaiRequired ? "（必填）" : "（選填）"}
            </label>
            {settings?.openai_api_key_set && (
              <span className="flex items-center gap-1 text-sm" style={{ color: "var(--ap-accent-text)" }}>
                <Icon name="check" filled style={{ fontSize: 13 }} />
                {settings.openai_key_preview}
              </span>
            )}
          </div>
          <p className="text-sm mb-2" style={{ color: "var(--ap-text-2)" }}>
            {embedding?.provider === "local"
              ? "你現在用本機模型，不填也能用。要轉錄 podcast，或把語意引擎改成 OpenAI 時才需要。"
              : "語意引擎用 OpenAI 時要填，轉錄 podcast 也會用到。"}
            金鑰到 platform.openai.com 申請。ChatGPT 或 Codex 的訂閱不含這項功能，要另外申請。
          </p>
          {openaiMissing && (
            <p
              className="text-sm mb-2 flex items-start gap-1.5"
              style={{ color: "var(--ap-warning)" }}
            >
              <Icon name="warning" className="shrink-0" filled style={{ fontSize: 14, marginTop: 1 }} />
              <span>還沒填。筆記一樣會分析出標籤與摘要，但不會接起來，也長不出主題和文章。不想申請金鑰，可以在上面改用本機模型。</span>
            </p>
          )}
          <PaperInput
            type={showOpenai ? "text" : "password"}
            placeholder={settings?.openai_api_key_set ? "輸入新金鑰以更換" : "sk-..."}
            value={openaiKey}
            onChange={setOpenaiKey}
            suffix={
              <button onClick={() => setShowOpenai(v => !v)} className="btn-icon btn-icon-sm" aria-label={showOpenai ? "隱藏金鑰" : "顯示金鑰"}>
                <Icon name={showOpenai ? "visibility_off" : "visibility"} style={{ fontSize: 16 }} />
              </button>
            }
          />
        </div>
      </SettingSection>

      {/* ── 文章生成：自動長文章開關（12/09 從種下頁搬來） ── */}
      <SettingSection title="文章生成">
        <AutoGenerationCard />
      </SettingSection>

      {/* ── 文章長度 ── */}
      <SettingSection title="文章長度">
        <div className="paper rounded-2xl px-5 py-4">
          <p className="text-sm mb-3" style={{ color: "var(--ap-text-body)" }}>
            挑一個你喜歡的閱讀長度。系統會在這個範圍內，依每個主題的素材多寡自動決定篇幅：料多靠上限、料少靠下限，不灌水。
          </p>
          <div className="flex gap-2 flex-wrap">
            {LENGTH_PRESETS.map((p) => {
              const active = wordMin === p.min && wordMax === p.max;
              return (
                <button
                  key={p.k}
                  onClick={() => { setWordMin(p.min); setWordMax(p.max); }}
                  className="rounded-xl px-3.5 py-2 text-left transition-all hover-lift"
                  style={{
                    background: active ? "var(--ap-bg)" : "var(--ap-fill)",
                    outline: active ? "2px solid var(--ap-text)" : "1px solid var(--ap-sep-soft)",
                    outlineOffset: -2,
                  }}
                >
                  <div className="text-sm font-medium" style={{ color: "var(--ap-text)" }}>{p.label}</div>
                  <div className="tabular-nums text-xs" style={{ color: "var(--ap-text-2)" }}>{p.desc}</div>
                </button>
              );
            })}
          </div>
          <p className="text-sm mt-3" style={{ color: "var(--ap-text-2)" }}>
            長文更花時間、也更容易在額度見底時整篇報廢重生。改完按底下冒出來的「儲存設定」，下次生成就生效。
          </p>
        </div>
      </SettingSection>

      {/* ── 寫作風格 ── */}
      <SettingSection title="寫作風格">
        <div className="paper rounded-2xl px-5 py-4">
          <p className="text-sm mb-4" style={{ color: "var(--ap-text-body)" }}>
            訓練 AI 學你的文風，之後在文章頁按「改寫成我的風格」套用。
          </p>
          <Link
            href="/writing-styles"
            className="btn btn-ghost inline-flex items-center gap-1.5"
            style={{ border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-body)", textDecoration: "none" }}
          >
            <Icon name="brush" style={{ fontSize: 16 }} />
            開啟寫作風格訓練 →
          </Link>
        </div>
      </SettingSection>

      {/* ── 匯入資料 ── */}
      <SettingSection title="匯入資料">
        <ImportPanel />
      </SettingSection>

      {/* ── 備份與還原 ── */}
      <SettingSection title="備份與還原">
        <BackupCard />
      </SettingSection>

      {/* ── 多台電腦同步 ── */}
      <SettingSection title="多台電腦同步">
        <LibrarySyncCard />
      </SettingSection>

      {/* ── 整合服務 ── */}
      <SettingSection title="整合服務">
        <Link
          href="/settings/integrations"
          className="paper flex items-center justify-between px-5 py-4 rounded-xl hover-lift transition-all"
          style={{ textDecoration: "none" }}
        >
          <div>
            <div className="font-medium text-base mb-0.5">第三方服務連接</div>
            <div className="text-sm" style={{ color: "var(--ap-text-2)" }}>Readwise · Notion</div>
          </div>
          <Icon name="chevron_right" style={{ fontSize: 20, color: "var(--ap-text-3)" }} />
        </Link>
      </SettingSection>

      {/* ── 關於 ── */}
      <SettingSection title="關於">
        <div className="paper px-5 py-4 space-y-3">
          {[
            ["版本", `v${process.env.NEXT_PUBLIC_APP_VERSION}`],
            ["儲存", syncStatus?.enabled ? "本機，另有一份在同步資料夾" : "本機 · 不上傳雲端"],
          ].map(([k, v]) => (
            <div key={k} className="flex justify-between items-center text-sm">
              <span style={{ color: "var(--ap-text-2)" }}>{k}</span>
              <span className="tabular-nums text-sm">{v}</span>
            </div>
          ))}

          {/* 目前使用的 AI 模型（原獨立面板，併入此處） */}
          {settings && (settings.analyzer_model || settings.draft_model) && (
            <>
              <div className="hairline-b" />
              <div className="tabular-nums text-xs pt-1" style={{ color: "var(--ap-text-2)" }}>
                目前使用的 AI 模型
              </div>
              <div className="flex items-start justify-between gap-4 text-sm">
                <span style={{ color: "var(--ap-text-2)" }}>筆記分析</span>
                <code className="tabular-nums text-sm px-1.5 py-0.5 rounded" style={{ background: "var(--ap-fill)", color: "var(--ap-text)" }}>
                  {settings.analyzer_model || "—"}
                </code>
              </div>
              <div className="flex items-start justify-between gap-4 text-sm">
                <span style={{ color: "var(--ap-text-2)" }}>確認連結</span>
                <code className="tabular-nums text-sm px-1.5 py-0.5 rounded" style={{ background: "var(--ap-fill)", color: "var(--ap-text)" }}>
                  {settings.connector_model || "—"}
                </code>
              </div>
              <div className="flex items-start justify-between gap-4 text-sm">
                <span style={{ color: "var(--ap-text-2)" }}>
                  長篇文章
                  {settings.draft_small_cluster_threshold ? (
                    <span className="text-xs ml-1" style={{ color: "var(--ap-text-2)" }}>
                      （主題 ≥ {settings.draft_small_cluster_threshold} 則筆記）
                    </span>
                  ) : null}
                </span>
                <code className="tabular-nums text-sm px-1.5 py-0.5 rounded" style={{ background: "var(--ap-fill)", color: "var(--ap-text)" }}>
                  {settings.draft_model || "—"}
                </code>
              </div>
              {settings.draft_small_cluster_threshold ? (
                <div className="flex items-start justify-between gap-4 text-sm">
                  <span style={{ color: "var(--ap-text-2)" }}>
                    小主題文章
                    <span className="text-xs ml-1" style={{ color: "var(--ap-text-2)" }}>
                      （&lt; {settings.draft_small_cluster_threshold} 則筆記）
                    </span>
                  </span>
                  <code className="tabular-nums text-sm px-1.5 py-0.5 rounded" style={{ background: "var(--ap-fill)", color: "var(--ap-text)" }}>
                    {settings.draft_small_cluster_model || "—"}
                  </code>
                </div>
              ) : null}
              <div className="flex items-start justify-between gap-4 text-sm">
                <span style={{ color: "var(--ap-text-2)" }}>問問</span>
                <code className="tabular-nums text-sm px-1.5 py-0.5 rounded" style={{ background: "var(--ap-fill)", color: "var(--ap-text)" }}>
                  {settings.chat_model || "—"}
                </code>
              </div>
              <div className="flex items-start justify-between gap-4 text-sm">
                <span style={{ color: "var(--ap-text-2)" }}>找相近筆記</span>
                <code className="tabular-nums text-sm px-1.5 py-0.5 rounded" style={{ background: "var(--ap-fill)", color: "var(--ap-text)" }}>
                  {embedding
                    ? embedding.provider === "local" ? "gte-multilingual-base" : "text-embedding-3-small"
                    : settings.embedding_model || "text-embedding-3-small"}
                </code>
              </div>
            </>
          )}
        </div>
      </SettingSection>

      {/* ── 聯絡作者 ── */}
      <SettingSection title="聯絡作者">
        <div className="flex flex-col gap-3">
          <SupportRow />
          <a
            href="https://domyweb.org/tools/distil/"
            target="_blank"
            rel="noopener noreferrer"
            className="paper flex items-center justify-between px-5 py-4 rounded-xl hover-lift transition-all"
            style={{ textDecoration: "none" }}
          >
            <div>
              <div className="font-medium text-base mb-0.5">筍記的網站</div>
              <div className="text-sm" style={{ color: "var(--ap-text-2)" }}>下載新版、看介紹，在瀏覽器打開。</div>
            </div>
            <Icon name="open_in_new" style={{ fontSize: 20, color: "var(--ap-text-3)" }} />
          </a>
          <a
            href="https://portaly.cc/domyweb/support"
            target="_blank"
            rel="noopener noreferrer"
            className="paper flex items-center justify-between px-5 py-4 rounded-xl hover-lift transition-all"
            style={{ textDecoration: "none" }}
          >
            <div>
              <div className="font-medium text-base mb-0.5">請多米喝杯咖啡 ☕</div>
              <div className="text-sm" style={{ color: "var(--ap-text-2)" }}>覺得筍記好用？請多米喝杯咖啡，支持它繼續做下去。</div>
            </div>
            <Icon name="open_in_new" style={{ fontSize: 20, color: "var(--ap-text-3)" }} />
          </a>
        </div>
      </SettingSection>

      {/* ── 儲存列（審查 #37）：以前「儲存設定」埋在 3,700 px 長的頁面中段，改完找不到。
             現在有沒存的變更才從底部冒出來，捲到哪都看得到；色調那種即時生效的不走這裡 ── */}
      {(dirty || saving || saved || saveError) && (
        <div
          className="popover sticky bottom-4 mt-6 pl-4 pr-2 py-2 flex items-center gap-3"
          style={{ zIndex: "var(--z-dropdown)" }}
          role="status"
        >
          <span className="flex-1 text-sm" style={{ color: saveError ? "var(--ap-warning)" : "var(--ap-text-body)" }}>
            {saveError || (saving ? "儲存中⋯" : saved && !dirty ? "已儲存" : "有沒存的變更")}
          </span>
          <button
            onClick={() => save()}
            disabled={saving || !dirty}
            className="btn btn-ink shrink-0"
          >
            <Icon name={saving ? "hourglass_top" : saved && !dirty ? "check" : "save"} size={16} />
            儲存設定
          </button>
        </div>
      )}
      </div>
      </div>
    </div>
  );
}
