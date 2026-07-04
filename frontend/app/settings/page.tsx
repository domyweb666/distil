"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { parseUTC } from "@/lib/time";

/* ─── Design system ─────────────────────────────────────────── */
type Palette = "sanctuary" | "terra" | "nocturne" | "distil";
type SidebarMode = "basic" | "advanced";

const SIDEBAR_MODES: { k: SidebarMode; label: string; desc: string }[] = [
  { k: "basic",    label: "初始版", desc: "首頁、筆記、草稿、AI 對話、匯入" },
  { k: "advanced", label: "進階版", desc: "再加上 叢集、AI 發現（缺漏/矛盾/抽象連結）" },
];

const PALETTES: { k: Palette; label: string; desc: string; bg: string; ink: string }[] = [
  { k: "sanctuary", label: "Sanctuary", desc: "溫暖米白", bg: "#f4f1ea", ink: "#1a1c1e" },
  { k: "terra",     label: "Terra",     desc: "大地紅棕", bg: "#f0ebe2", ink: "#1e1a17" },
  { k: "nocturne",  label: "Nocturne",  desc: "深墨夜晚", bg: "#1a1c1e", ink: "#f4f1ea" },
  { k: "distil",    label: "Distil",    desc: "蒸餾米白 + 琥珀", bg: "#faf9f5", ink: "#1a1a1a" },
];

/* ─── Backend API ───────────────────────────────────────────── */
const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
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
  api_protocol?: string;
  api_base_url?: string;
  api_model?: string;
};

const MODEL_CHOICES: { label: string; value: string }[] = [
  { label: "Haiku 4.5（便宜、速度快）", value: "claude-haiku-4-5-20251001" },
  { label: "Sonnet 4.6（品質最好，最貴）", value: "claude-sonnet-4-6" },
];

const HAIKU = "claude-haiku-4-5-20251001";
const SONNET = "claude-sonnet-4-6";

/* ─── AI 用量檔位（preset）──────────────────────────────────── */
type PresetValues = {
  connectionSimilarity: number;
  maxConnectionsPerNote: number;
  skipConnectorLlm: boolean;
  draftMaxChars: number;
  draftSmallModel: string;
  draftSmallThreshold: number;
  chatModel: string;
};

const PRESETS: { k: string; label: string; icon: string; desc: string; values: PresetValues }[] = [
  {
    k: "saver",
    label: "省錢",
    icon: "savings",
    desc: "Haiku 為主、跳過連結驗證、素材截短。大量匯入時先用這檔。",
    values: {
      connectionSimilarity: 0.75,
      maxConnectionsPerNote: 3,
      skipConnectorLlm: true,
      draftMaxChars: 1500,
      draftSmallModel: HAIKU,
      draftSmallThreshold: 15,
      chatModel: HAIKU,
    },
  },
  {
    k: "balanced",
    label: "平衡",
    icon: "balance",
    desc: "預設值。日常使用，費用與品質折衷。",
    values: {
      connectionSimilarity: 0.6,
      maxConnectionsPerNote: 6,
      skipConnectorLlm: true,
      draftMaxChars: 2500,
      draftSmallModel: HAIKU,
      draftSmallThreshold: 10,
      chatModel: HAIKU,
    },
  },
  {
    k: "quality",
    label: "品質",
    icon: "workspace_premium",
    desc: "Sonnet 對話與草稿、開啟 Claude 連結驗證。費用最高。",
    values: {
      connectionSimilarity: 0.55,
      maxConnectionsPerNote: 10,
      skipConnectorLlm: false,
      draftMaxChars: 4000,
      draftSmallModel: SONNET,
      draftSmallThreshold: 5,
      chatModel: SONNET,
    },
  },
];

function presetMatches(v: PresetValues, cur: PresetValues): boolean {
  return (
    Math.abs(v.connectionSimilarity - cur.connectionSimilarity) < 0.005 &&
    v.maxConnectionsPerNote === cur.maxConnectionsPerNote &&
    v.skipConnectorLlm === cur.skipConnectorLlm &&
    v.draftMaxChars === cur.draftMaxChars &&
    v.draftSmallModel === cur.draftSmallModel &&
    v.draftSmallThreshold === cur.draftSmallThreshold &&
    v.chatModel === cur.chatModel
  );
}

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
function SettingSection({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mb-10">
      <div className="font-mono text-[10px] uppercase tracking-[0.2em] mb-4" style={{ color: "var(--ink-3)" }}>
        {title}
      </div>
      {children}
    </section>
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
        className="w-full paper rounded-xl px-4 py-2.5 font-mono text-[13px] outline-none pr-10"
        style={{ border: "1px solid var(--line-2)", color: "var(--ink-2)" }}
      />
      {suffix && (
        <div className="absolute right-3 top-1/2 -translate-y-1/2">{suffix}</div>
      )}
    </div>
  );
}

/* ─── Slider row ────────────────────────────────────────────── */
function SliderRow({
  label, desc, value, min, max, step, onChange, fmt,
}: {
  label: string; desc: string; value: number; min: number; max: number; step: number;
  onChange: (v: number) => void; fmt?: (v: number) => string;
}) {
  return (
    <div className="mb-6">
      <div className="flex items-center justify-between mb-1">
        <span className="text-[13px]" style={{ color: "var(--ink-2)" }}>{label}</span>
        <span
          className="font-mono text-[12px] px-2 py-0.5 rounded-lg"
          style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)", color: "var(--ink)" }}
        >
          {fmt ? fmt(value) : value}
        </span>
      </div>
      <p className="text-[12px] mb-2" style={{ color: "var(--ink-3)" }}>{desc}</p>
      <input
        type="range" min={min} max={max} step={step} value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full accent-[var(--accent)]"
      />
    </div>
  );
}

/* ─── Main page ─────────────────────────────────────────────── */
export default function SettingsPage() {
  /* Design prefs */
  const [palette, setPalette] = useState<Palette>("sanctuary");
  const [sidebarMode, setSidebarMode] = useState<SidebarMode>("basic");

  /* Backend settings */
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [aiMode, setAiMode] = useState<"claude_code" | "api">("claude_code");
  const [apiProtocol, setApiProtocol] = useState<"openai" | "anthropic">("openai");
  const [apiBaseUrl, setApiBaseUrl] = useState("");
  const [apiModel, setApiModel] = useState("");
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
  const [draftSmallModel, setDraftSmallModel] = useState("claude-haiku-4-5-20251001");
  const [draftSmallThreshold, setDraftSmallThreshold] = useState(10);
  const [chatModel, setChatModel] = useState("claude-haiku-4-5-20251001");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [fetchError, setFetchError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [rebuildStatus, setRebuildStatus] = useState<{ running: boolean; total: number; done: number; error: string } | null>(null);
  const [scRebuildStatus, setScRebuildStatus] = useState<{ running: boolean; total: number; done: number; created: number; error: string } | null>(null);
  const [tokenStats, setTokenStats] = useState<{
    started_at: string;
    totals: { api_in: number; api_out: number; api_total: number; proxy_chars: number; calls: number };
    by_type: Record<string, { api_in: number; api_out: number; api_total: number; proxy_chars: number; calls: number }>;
  } | null>(null);

  /* Load design prefs */
  useEffect(() => {
    const p = localStorage.getItem("palette") as Palette | null;
    const s = localStorage.getItem("sidebarMode") as SidebarMode | null;
    if (p) setPalette(p);
    if (s === "basic" || s === "advanced") setSidebarMode(s);
  }, []);

  /* Load token stats */
  useEffect(() => {
    fetch(`${API_BASE}/api/v1/settings/token-stats`)
      .then((r) => r.ok ? r.json() : null)
      .then((d) => d && setTokenStats(d))
      .catch(() => { /* non-critical */ });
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
        if (data.ai_mode === "api" || data.ai_mode === "claude_code") setAiMode(data.ai_mode);
        if (data.api_protocol === "openai" || data.api_protocol === "anthropic") setApiProtocol(data.api_protocol);
        if (typeof data.api_base_url === "string") setApiBaseUrl(data.api_base_url);
        if (typeof data.api_model === "string") setApiModel(data.api_model);
        setArticleThreshold(data.article_threshold);
        setMinClusterNotes(data.min_cluster_notes_for_draft ?? 2);
        setConnectionSimilarity(data.connection_similarity_threshold ?? 0.6);
        setMaxConnectionsPerNote(data.max_connections_per_note ?? 6);
        setSkipConnectorLlm(Boolean(data.skip_connector_llm_verification));
        setDraftMaxChars(data.draft_max_chars_per_note ?? 2500);
        if (data.draft_small_cluster_model) setDraftSmallModel(data.draft_small_cluster_model);
        if (typeof data.draft_small_cluster_threshold === "number") setDraftSmallThreshold(data.draft_small_cluster_threshold);
        if (data.chat_model) setChatModel(data.chat_model);
      })
      .catch((e: unknown) => {
        if (e instanceof Error && e.name === "AbortError") {
          setFetchError(`連線逾時（${FETCH_TIMEOUT_MS / 1000} 秒）：請確認後端已啟動。`);
        } else {
          setFetchError(e instanceof Error ? e.message : "無法連接到後端");
        }
      });
  }, []);

  const applyPalette = (p: Palette) => {
    setPalette(p);
    localStorage.setItem("palette", p);
    document.documentElement.setAttribute("data-palette", p);
  };

  const applySidebarMode = (m: SidebarMode) => {
    setSidebarMode(m);
    localStorage.setItem("sidebarMode", m);
    window.dispatchEvent(new Event("sidebar-mode-change"));
  };

  const save = async (overrides?: Partial<PresetValues>) => {
    setSaving(true);
    setSaveError("");
    const safety = window.setTimeout(() => {
      setSaving(false);
      setSaveError(`連線異常：超過 ${Math.round((FETCH_TIMEOUT_MS + 5000) / 1000)} 秒仍無回應。`);
    }, FETCH_TIMEOUT_MS + 5000);
    try {
      const res = await fetchWithTimeout(`${API_BASE}/api/v1/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          anthropic_api_key: anthropicKey,
          openai_api_key: openaiKey,
          data_dir: "",
          article_threshold: articleThreshold,
          min_cluster_notes_for_draft: minClusterNotes,
          connection_similarity_threshold: overrides?.connectionSimilarity ?? connectionSimilarity,
          cluster_assignment_threshold: settings?.cluster_assignment_threshold ?? 0.65,
          max_connections_per_note: overrides?.maxConnectionsPerNote ?? maxConnectionsPerNote,
          skip_connector_llm_verification: overrides?.skipConnectorLlm ?? skipConnectorLlm,
          draft_max_chars_per_note: overrides?.draftMaxChars ?? draftMaxChars,
          draft_small_cluster_model: overrides?.draftSmallModel ?? draftSmallModel,
          draft_small_cluster_threshold: overrides?.draftSmallThreshold ?? draftSmallThreshold,
          chat_model: overrides?.chatModel ?? chatModel,
          ai_mode: aiMode,
          api_protocol: apiProtocol,
          api_base_url: apiBaseUrl,
          api_model: apiModel,
        }),
      });
      if (!res.ok) throw new Error(await parseErrorDetail(res));
      const updated: SettingsData = await res.json();
      setSettings(updated);
      setConnectionSimilarity(updated.connection_similarity_threshold ?? 0.6);
      setMaxConnectionsPerNote(updated.max_connections_per_note ?? 6);
      setSkipConnectorLlm(Boolean(updated.skip_connector_llm_verification));
      setDraftMaxChars(updated.draft_max_chars_per_note ?? 2500);
      if (updated.draft_small_cluster_model) setDraftSmallModel(updated.draft_small_cluster_model);
      if (typeof updated.draft_small_cluster_threshold === "number") setDraftSmallThreshold(updated.draft_small_cluster_threshold);
      if (updated.chat_model) setChatModel(updated.chat_model);
      if (updated.api_protocol === "openai" || updated.api_protocol === "anthropic") setApiProtocol(updated.api_protocol);
      if (typeof updated.api_base_url === "string") setApiBaseUrl(updated.api_base_url);
      if (typeof updated.api_model === "string") setApiModel(updated.api_model);
      setAnthropicKey("");
      setOpenaiKey("");
      setSaved(true);
      setTimeout(() => setSaved(false), 4000);
    } catch (e) {
      const aborted = e instanceof Error && e.name === "AbortError";
      setSaveError(
        aborted
          ? `儲存逾時（${FETCH_TIMEOUT_MS / 1000} 秒）未收到後端回應。`
          : e instanceof Error ? e.message : "儲存失敗"
      );
    } finally {
      window.clearTimeout(safety);
      setSaving(false);
    }
  };

  const applyPreset = (values: PresetValues) => {
    setConnectionSimilarity(values.connectionSimilarity);
    setMaxConnectionsPerNote(values.maxConnectionsPerNote);
    setSkipConnectorLlm(values.skipConnectorLlm);
    setDraftMaxChars(values.draftMaxChars);
    setDraftSmallModel(values.draftSmallModel);
    setDraftSmallThreshold(values.draftSmallThreshold);
    setChatModel(values.chatModel);
    void save(values); // state 更新是非同步的，直接帶值存檔
  };

  const currentValues: PresetValues = {
    connectionSimilarity,
    maxConnectionsPerNote,
    skipConnectorLlm,
    draftMaxChars,
    draftSmallModel,
    draftSmallThreshold,
    chatModel,
  };
  const activePresetKey = PRESETS.find((p) => presetMatches(p.values, currentValues))?.k ?? null;

  const isReady =
    aiMode === "claude_code"
      ? true
      : Boolean((settings?.anthropic_api_key_set || anthropicKey) && apiModel.trim());
  const hasDeprecated =
    settings &&
    (isLikelyDeprecatedAnthropicModel(settings.analyzer_model || "") ||
      isLikelyDeprecatedAnthropicModel(settings.connector_model || ""));

  /* ── Render ── */
  return (
    <div className="px-10 py-8 max-w-2xl">
      {/* Header */}
      <div className="mb-8">
        <div className="font-mono text-[11px] uppercase tracking-[0.18em] mb-1" style={{ color: "var(--ink-3)" }}>
          偏好設定
        </div>
        <h1 className="font-serif" style={{ fontSize: 34, letterSpacing: "-0.01em" }}>設定</h1>
      </div>

      {/* ── 介面模式 ── */}
      <SettingSection title="介面模式">
        <div className="flex gap-3">
          {SIDEBAR_MODES.map(({ k, label, desc }) => (
            <button
              key={k}
              onClick={() => applySidebarMode(k)}
              className="flex-1 paper rounded-xl p-4 text-left transition-all hover-lift"
              style={{
                outline: sidebarMode === k ? "2px solid var(--ink)" : "1px solid var(--line-2)",
                outlineOffset: sidebarMode === k ? -2 : 0,
              }}
            >
              <div className="font-mono text-[11px] font-medium mb-1">{label}</div>
              <div className="text-[12px]" style={{ color: "var(--ink-3)" }}>{desc}</div>
              {sidebarMode === k && (
                <span className="material-symbols-outlined msf mt-2 block" style={{ fontSize: 16, color: "var(--accent)" }}>check_circle</span>
              )}
            </button>
          ))}
        </div>
        <div className="mt-3 text-[11px]" style={{ color: "var(--ink-3)" }}>
          進階模式會多顯示叢集、缺漏、矛盾、抽象連結頁面；隱藏的頁面仍可由首頁卡片或網址直接進入。
        </div>
      </SettingSection>

      {/* ── 色調 ── */}
      <SettingSection title="色調">
        <div className="flex gap-3">
          {PALETTES.map(({ k, label, desc, bg, ink }) => (
            <button
              key={k}
              onClick={() => applyPalette(k)}
              className="flex-1 rounded-xl p-4 text-left transition-all hover-lift"
              style={{
                background: bg, color: ink,
                outline: palette === k ? "2px solid var(--ink)" : "1px solid var(--line-2)",
                outlineOffset: palette === k ? -2 : 0,
              }}
            >
              <div className="font-mono text-[11px] font-medium mb-1">{label}</div>
              <div style={{ fontSize: 12, opacity: 0.7 }}>{desc}</div>
              {palette === k && (
                <span className="material-symbols-outlined msf mt-2 block" style={{ fontSize: 16 }}>check_circle</span>
              )}
            </button>
          ))}
        </div>
      </SettingSection>

      {/* ── API 設定 ── */}
      <SettingSection title="API 金鑰">
        {/* AI Engine toggle */}
        <div className="paper rounded-2xl px-5 py-4 mb-5">
          <div className="font-mono text-[10px] uppercase tracking-[0.18em] mb-3" style={{ color: "var(--ink-3)" }}>
            AI 引擎
          </div>
          <div
            className="flex rounded-xl overflow-hidden"
            style={{ border: "1px solid var(--line-2)", background: "var(--canvas-dim)" }}
          >
            {(
              [
                { k: "claude_code" as const, label: "Claude Code", desc: "本機 claude CLI（Max / Pro 訂閱）" },
                { k: "api" as const,         label: "自訂 API", desc: "自填端點，支援 DeepSeek 等" },
              ] as const
            ).map(({ k, label, desc }) => (
              <button
                key={k}
                onClick={() => setAiMode(k)}
                className="flex-1 px-4 py-3 text-left transition-all cursor-pointer"
                style={{
                  background: aiMode === k ? "var(--canvas)" : "transparent",
                  outline: aiMode === k ? "2px solid var(--ink)" : "none",
                  outlineOffset: -2,
                  borderRadius: "inherit",
                }}
              >
                <div className="flex items-center gap-2 mb-0.5">
                  <span
                    className="w-3.5 h-3.5 rounded-full border flex items-center justify-center shrink-0"
                    style={{
                      borderColor: aiMode === k ? "var(--ink)" : "var(--ink-4)",
                      background: aiMode === k ? "var(--ink)" : "transparent",
                    }}
                  >
                    {aiMode === k && (
                      <span className="block w-1.5 h-1.5 rounded-full" style={{ background: "var(--canvas)" }} />
                    )}
                  </span>
                  <span className="text-[13px] font-medium" style={{ color: "var(--ink)" }}>{label}</span>
                </div>
                <p className="text-[11px] pl-[22px]" style={{ color: "var(--ink-3)" }}>{desc}</p>
              </button>
            ))}
          </div>
          {aiMode === "claude_code" && (
            <p className="mt-3 text-[12px]" style={{ color: "var(--ink-3)" }}>
              使用本機安裝的 <code className="px-1 rounded" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)" }}>claude</code> CLI 呼叫 AI，消耗 Anthropic Max / Pro 訂閱配額，無需填入 API 金鑰。
            </p>
          )}
          {aiMode === "api" && (
            <p className="mt-3 text-[12px]" style={{ color: "var(--ink-3)" }}>
              直接呼叫你自訂的 API 端點，按該服務的用量計費。請在下方選協定並填入 Base URL、Model、API Key。
            </p>
          )}
        </div>

        {fetchError && (
          <div className="paper rounded-xl px-4 py-3 mb-5 flex items-start gap-2 text-[13px]"
            style={{ border: "1px solid oklch(0.75 0.12 25)", background: "oklch(0.96 0.02 25)", color: "oklch(0.45 0.18 25)" }}>
            <span className="material-symbols-outlined msf shrink-0" style={{ fontSize: 16, marginTop: 1 }}>error</span>
            <span>{fetchError}</span>
          </div>
        )}

        {/* Status banner */}
        {settings && (
          <div
            className="paper rounded-xl px-4 py-3 mb-5 flex items-center gap-2 text-[13px]"
            style={
              isReady
                ? { background: "oklch(0.96 0.03 145)", border: "1px solid oklch(0.82 0.08 145)", color: "oklch(0.40 0.13 145)" }
                : { background: "oklch(0.97 0.03 80)", border: "1px solid oklch(0.85 0.09 80)", color: "oklch(0.50 0.12 65)" }
            }
          >
            <span className="material-symbols-outlined msf" style={{ fontSize: 16 }}>
              {isReady ? "check_circle" : "warning"}
            </span>
            {aiMode === "claude_code"
              ? "使用 Claude Code 模式（本機 claude CLI），無需 API 金鑰"
              : isReady
                ? "自訂 API 端點已設定（Model 與 Key 都已備妥），AI 功能正常運作中"
                : "自訂 API 尚未備妥：請確認已填 Model name 與 API Key"}
          </div>
        )}

        {/* Deprecated model warning */}
        {hasDeprecated && (
          <div className="paper rounded-xl px-4 py-3 mb-5 text-[13px]"
            style={{ background: "oklch(0.96 0.02 25)", border: "1px solid oklch(0.80 0.10 25)", color: "oklch(0.45 0.18 25)" }}>
            <p className="font-semibold mb-1">偵測到可能已下架的模型 ID</p>
            <p>
              若筆記大量顯示「分析失敗」且錯誤為 404，請編輯設定檔{" "}
              <code className="px-1 rounded" style={{ background: "rgba(0,0,0,0.07)" }}>%USERPROFILE%\.ainote\config.json</code>{" "}
              將 <code className="px-1 rounded" style={{ background: "rgba(0,0,0,0.07)" }}>analyzer_model</code> 改為 Anthropic 主控台目前提供的模型名稱後重啟後端。
            </p>
          </div>
        )}

        {/* Active model display */}
        {settings && (settings.analyzer_model || settings.draft_model) && (
          <div className="paper rounded-2xl px-5 py-4 mb-5">
            <div className="font-mono text-[10px] uppercase tracking-[0.18em] mb-3" style={{ color: "var(--ink-3)" }}>
              目前使用的 AI 模型
            </div>
            <div className="space-y-2 text-[13px]">
              <div className="flex items-start justify-between gap-4">
                <span style={{ color: "var(--ink-3)" }}>筆記分析 Stage 1</span>
                <code className="font-mono text-[12px] px-1.5 py-0.5 rounded" style={{ background: "var(--canvas-dim)", color: "var(--ink)" }}>
                  {settings.analyzer_model || "—"}
                </code>
              </div>
              <div className="flex items-start justify-between gap-4">
                <span style={{ color: "var(--ink-3)" }}>連結驗證 Stage 2</span>
                <code className="font-mono text-[12px] px-1.5 py-0.5 rounded" style={{ background: "var(--canvas-dim)", color: "var(--ink)" }}>
                  {settings.connector_model || "—"}
                </code>
              </div>
              <div className="flex items-start justify-between gap-4">
                <span style={{ color: "var(--ink-3)" }}>
                  長文草稿
                  {settings.draft_small_cluster_threshold ? (
                    <span className="text-[11px] ml-1" style={{ color: "var(--ink-4)" }}>
                      （叢集 ≥ {settings.draft_small_cluster_threshold} 篇）
                    </span>
                  ) : null}
                </span>
                <code className="font-mono text-[12px] px-1.5 py-0.5 rounded" style={{ background: "var(--canvas-dim)", color: "var(--ink)" }}>
                  {settings.draft_model || "—"}
                </code>
              </div>
              {settings.draft_small_cluster_threshold ? (
                <div className="flex items-start justify-between gap-4">
                  <span style={{ color: "var(--ink-3)" }}>
                    小叢集草稿
                    <span className="text-[11px] ml-1" style={{ color: "var(--ink-4)" }}>
                      （&lt; {settings.draft_small_cluster_threshold} 篇）
                    </span>
                  </span>
                  <code className="font-mono text-[12px] px-1.5 py-0.5 rounded" style={{ background: "var(--canvas-dim)", color: "var(--ink)" }}>
                    {settings.draft_small_cluster_model || "—"}
                  </code>
                </div>
              ) : null}
              <div className="flex items-start justify-between gap-4">
                <span style={{ color: "var(--ink-3)" }}>Chat 對話</span>
                <code className="font-mono text-[12px] px-1.5 py-0.5 rounded" style={{ background: "var(--canvas-dim)", color: "var(--ink)" }}>
                  {settings.chat_model || "—"}
                </code>
              </div>
              <div className="flex items-start justify-between gap-4">
                <span style={{ color: "var(--ink-3)" }}>語意向量</span>
                <code className="font-mono text-[12px] px-1.5 py-0.5 rounded" style={{ background: "var(--canvas-dim)", color: "var(--ink)" }}>
                  {settings.embedding_model || "text-embedding-3-small"}
                </code>
              </div>
            </div>
          </div>
        )}

        {/* Cost info */}
        <div className="paper rounded-2xl px-5 py-4 mb-5 text-[13px]">
          <div className="font-mono text-[10px] uppercase tracking-[0.18em] mb-3" style={{ color: "var(--ink-3)" }}>
            API 費用說明
          </div>
          <ul className="space-y-2" style={{ color: "var(--ink-2)" }}>
            <li><strong style={{ color: "var(--ink)" }}>Stage 1（每筆筆記）</strong>：建立或重新分析時呼叫 Claude 產生標題/摘要/標籤；批量分析 = 筆數 × 單次費用。</li>
            <li><strong style={{ color: "var(--ink)" }}>Stage 2 連結（每筆完成）</strong>：向量化後對候選筆記各呼叫一次 Claude 驗證；提高相似度門檻或降低 N 可省錢。</li>
            <li><strong style={{ color: "var(--ink)" }}>長文草稿</strong>：合併多篇筆記送進 Claude；可在下方限制每篇字數以壓低 token。</li>
          </ul>
          <div
            className="mt-3 rounded-xl px-3 py-2.5 text-[12px]"
            style={{ background: "var(--accent-soft)", border: "1px solid var(--accent)", color: "var(--accent)" }}
          >
            <strong>省錢提示：</strong>「略過連結 Claude 驗證」現為預設開啟，連結改以純向量相似度判斷。若你想要更精準的連結品質，可到下方取消勾選。
          </div>
        </div>

        {/* 自訂 API 端點 — only shown in API mode */}
        {aiMode === "api" && (
          <div className="paper rounded-2xl px-5 py-4 mb-4 space-y-4">
            {/* Protocol */}
            <div>
              <label className="text-[13px] font-medium block mb-1" style={{ color: "var(--ink)" }}>協定</label>
              <p className="text-[12px] mb-2" style={{ color: "var(--ink-3)" }}>
                DeepSeek、OpenRouter、Groq、Ollama、LM Studio 等選 <strong>OpenAI 相容</strong>；Anthropic 相容中轉站選 <strong>Anthropic 相容</strong>。
              </p>
              <select
                value={apiProtocol}
                onChange={(e) => setApiProtocol(e.target.value as "openai" | "anthropic")}
                className="w-full paper rounded-xl px-3 py-2 text-[13px]"
                style={{ border: "1px solid var(--line-2)", color: "var(--ink-2)" }}
              >
                <option value="openai">OpenAI 相容（/v1/chat/completions，含 DeepSeek）</option>
                <option value="anthropic">Anthropic 相容（/v1/messages）</option>
              </select>
            </div>

            {/* Base URL */}
            <div>
              <label className="text-[13px] font-medium block mb-1" style={{ color: "var(--ink)" }}>Base URL</label>
              <p className="text-[12px] mb-2" style={{ color: "var(--ink-3)" }}>
                端點根網址，例如 <code className="px-1 rounded" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)" }}>https://api.deepseek.com</code>。留空則用該協定官方端點。
              </p>
              <PaperInput
                type="text"
                placeholder="https://api.deepseek.com"
                value={apiBaseUrl}
                onChange={setApiBaseUrl}
              />
            </div>

            {/* Model name */}
            <div>
              <label className="text-[13px] font-medium block mb-1" style={{ color: "var(--ink)" }}>Model name（必填）</label>
              <p className="text-[12px] mb-2" style={{ color: "var(--ink-3)" }}>
                此模型會用於所有 AI 工作（分析、連結、草稿、對話）。例如 <code className="px-1 rounded" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)" }}>deepseek-chat</code>。
              </p>
              <PaperInput
                type="text"
                placeholder="deepseek-chat"
                value={apiModel}
                onChange={setApiModel}
              />
            </div>

            {/* API Key */}
            <div>
              <div className="flex items-center justify-between mb-1">
                <label className="text-[13px] font-medium" style={{ color: "var(--ink)" }}>API Key（必填）</label>
                {settings?.anthropic_api_key_set && (
                  <span className="flex items-center gap-1 text-[12px]" style={{ color: "var(--accent)" }}>
                    <span className="material-symbols-outlined msf" style={{ fontSize: 13 }}>check</span>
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
                  <button onClick={() => setShowAnthropic(v => !v)} style={{ color: "var(--ink-4)" }}>
                    <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                      {showAnthropic ? "visibility_off" : "visibility"}
                    </span>
                  </button>
                }
              />
            </div>
          </div>
        )}

        {/* OpenAI key */}
        <div className="paper rounded-2xl px-5 py-4">
          <div className="flex items-center justify-between mb-1">
            <label className="text-[13px] font-medium" style={{ color: "var(--ink)" }}>
              OpenAI <span className="font-normal text-[12px]" style={{ color: "var(--ink-3)" }}>（選填）</span>
            </label>
            {settings?.openai_api_key_set && (
              <span className="flex items-center gap-1 text-[12px]" style={{ color: "var(--accent)" }}>
                <span className="material-symbols-outlined msf" style={{ fontSize: 13 }}>check</span>
                {settings.openai_key_preview}
              </span>
            )}
          </div>
          <p className="text-[12px] mb-2" style={{ color: "var(--ink-3)" }}>語意搜尋與筆記連結偵測</p>
          <PaperInput
            type={showOpenai ? "text" : "password"}
            placeholder={settings?.openai_api_key_set ? "輸入新金鑰以更換" : "sk-..."}
            value={openaiKey}
            onChange={setOpenaiKey}
            suffix={
              <button onClick={() => setShowOpenai(v => !v)} style={{ color: "var(--ink-4)" }}>
                <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                  {showOpenai ? "visibility_off" : "visibility"}
                </span>
              </button>
            }
          />
        </div>
      </SettingSection>

      {/* ── AI 用量檔位 ── */}
      <SettingSection title="AI 用量檔位">
        <div className="flex gap-3">
          {PRESETS.map(({ k, label, icon, desc, values }) => (
            <button
              key={k}
              onClick={() => applyPreset(values)}
              disabled={saving}
              className="flex-1 paper rounded-xl p-4 text-left transition-all hover-lift"
              style={{
                outline: activePresetKey === k ? "2px solid var(--ink)" : "1px solid var(--line-2)",
                outlineOffset: activePresetKey === k ? -2 : 0,
                opacity: saving ? 0.6 : 1,
              }}
            >
              <div className="flex items-center gap-1.5 mb-1">
                <span className="material-symbols-outlined" style={{ fontSize: 16, color: "var(--ink-2)" }}>{icon}</span>
                <span className="font-mono text-[12px] font-medium">{label}</span>
                {activePresetKey === k && (
                  <span className="material-symbols-outlined msf ml-auto" style={{ fontSize: 15, color: "var(--accent)" }}>check_circle</span>
                )}
              </div>
              <div className="text-[12px] leading-relaxed" style={{ color: "var(--ink-3)" }}>{desc}</div>
            </button>
          ))}
        </div>
        <div className="mt-3 text-[11px]" style={{ color: "var(--ink-3)" }}>
          {activePresetKey
            ? "點選檔位會立即存檔生效。想微調個別參數再展開下方的進階區。"
            : "目前的參數組合是自訂的（不完全等於任何一檔）。點選任一檔位會覆蓋成該檔的值並立即存檔。"}
        </div>
      </SettingSection>

      {/* ── 進階 AI 參數 ── */}
      <SettingSection title="進階 AI 參數">
        <details className="paper rounded-2xl overflow-hidden">
          <summary
            className="cursor-pointer px-5 py-4 flex items-center gap-2 select-none list-none [&::-webkit-details-marker]:hidden"
            style={{ color: "var(--ink-2)" }}
          >
            <span className="material-symbols-outlined transition-transform [[open]>&]:rotate-90" style={{ fontSize: 16, color: "var(--ink-3)" }}>
              chevron_right
            </span>
            <span className="text-[13px] font-medium" style={{ color: "var(--ink)" }}>展開調整連結、草稿、門檻設定</span>
          </summary>
          <div className="px-5 pb-5 pt-2" style={{ borderTop: "1px solid var(--line-2)" }}>
            <SliderRow
              label="連結候選相似度門檻"
              desc="愈高則相似候選愈少，Claude 連結驗證次數通常愈少（較省錢），但可能漏掉較弱的關聯。"
              value={connectionSimilarity} min={0.35} max={0.95} step={0.01}
              onChange={setConnectionSimilarity} fmt={(v) => v.toFixed(2)}
            />
            <SliderRow
              label="每筆筆記最多連結驗證次數"
              desc="每則「已完成」筆記在 Stage 2 最多對幾個相似候選呼叫 Claude；預設已降至 6 以節省費用。"
              value={maxConnectionsPerNote} min={1} max={20} step={1}
              onChange={setMaxConnectionsPerNote}
            />
            <label className="flex cursor-pointer items-start gap-2 mb-6 text-[13px]" style={{ color: "var(--ink-2)" }}>
              <input
                type="checkbox"
                checked={skipConnectorLlm}
                onChange={(e) => setSkipConnectorLlm(e.target.checked)}
                className="mt-0.5 accent-[var(--accent)]"
              />
              <span>
                <span className="font-medium" style={{ color: "var(--ink)" }}>略過連結的 Claude 驗證（僅用向量）</span>
                <span className="block text-[12px] mt-0.5" style={{ color: "var(--ink-3)" }}>
                  大幅減少 Anthropic 呼叫，改以相似度直接建連結；可能出現表面相似但語意不佳的連結。
                </span>
              </span>
            </label>
            <SliderRow
              label="草稿素材每篇字數上限"
              desc="長文草稿會合併多篇筆記；此上限截斷每篇送入 Claude 的正文，避免單次 prompt 過長。"
              value={draftMaxChars} min={500} max={8000} step={100}
              onChange={setDraftMaxChars}
            />
            <div className="mb-6">
              <div className="text-[13px] mb-1" style={{ color: "var(--ink-2)" }}>
                長文草稿模型（大叢集）
              </div>
              <p className="text-[12px] mb-2" style={{ color: "var(--ink-3)" }}>
                叢集筆記數 ≥ 下面的「小叢集門檻」時採用此模型。Sonnet 品質較好但較貴。
              </p>
              <select
                value={settings?.draft_model || "claude-sonnet-4-6"}
                disabled
                className="w-full paper rounded-xl px-3 py-2 font-mono text-[12px]"
                style={{ border: "1px solid var(--line-2)", color: "var(--ink-4)" }}
              >
                <option>{settings?.draft_model || "claude-sonnet-4-6"}（此欄為唯讀；修改 draft_model 請直接改 config.json）</option>
              </select>
            </div>
            <div className="mb-6">
              <div className="text-[13px] mb-1" style={{ color: "var(--ink-2)" }}>
                小叢集改用的便宜模型
              </div>
              <p className="text-[12px] mb-2" style={{ color: "var(--ink-3)" }}>
                叢集筆記數 &lt; 下方門檻時使用；Haiku 處理 3–10 篇筆記通常已足夠。
              </p>
              <select
                value={draftSmallModel}
                onChange={(e) => setDraftSmallModel(e.target.value)}
                className="w-full paper rounded-xl px-3 py-2 font-mono text-[12px]"
                style={{ border: "1px solid var(--line-2)", color: "var(--ink-2)" }}
              >
                {MODEL_CHOICES.map((m) => (
                  <option key={m.value} value={m.value}>{m.label}</option>
                ))}
              </select>
            </div>
            <SliderRow
              label="小叢集門檻（篇數）"
              desc="叢集筆記數少於此值時改用便宜模型。設 0 代表永遠用長文模型（不啟用降級）。"
              value={draftSmallThreshold} min={0} max={30} step={1}
              onChange={setDraftSmallThreshold}
            />
            <div className="mb-6">
              <div className="text-[13px] mb-1" style={{ color: "var(--ink-2)" }}>
                對話模型（Chat 頁）
              </div>
              <p className="text-[12px] mb-2" style={{ color: "var(--ink-3)" }}>
                RAG 對話的 Claude 模型。Haiku 速度快、費用低；Sonnet 推理與文筆較好。
              </p>
              <select
                value={chatModel}
                onChange={(e) => setChatModel(e.target.value)}
                className="w-full paper rounded-xl px-3 py-2 font-mono text-[12px]"
                style={{ border: "1px solid var(--line-2)", color: "var(--ink-2)" }}
              >
                {MODEL_CHOICES.map((m) => (
                  <option key={m.value} value={m.value}>{m.label}</option>
                ))}
              </select>
            </div>
            <SliderRow
              label="叢集概念分門檻（觸發草稿）"
              desc="主題叢集的概念分（concept_score）達到此值，才會自動排程草稿。分數愈高代表主題愈成熟。"
              value={articleThreshold} min={10} max={200} step={5}
              onChange={setArticleThreshold}
            />
            <div className="flex justify-between text-[11px] -mt-5 mb-5" style={{ color: "var(--ink-4)" }}>
              <span>10（較易觸發）</span><span>200（較難觸發）</span>
            </div>
            <SliderRow
              label="草稿最少筆記數"
              desc="叢集內筆記篇數至少達此數字，且概念分已過門檻，才會產生草稿。"
              value={minClusterNotes} min={2} max={200} step={1}
              onChange={setMinClusterNotes}
            />
            <div className="rounded-xl px-4 py-3 text-[12px]" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)", color: "var(--ink-2)" }}>
              <p className="font-medium mb-1.5" style={{ color: "var(--ink)" }}>改完參數後，舊草稿會怎樣？</p>
              <p>上述設定主要影響之後何時為叢集自動排程新草稿。已產出的草稿不會自動改寫。若要套用新規則，請到草稿列表對該篇按「重新生成」。</p>
            </div>
          </div>
        </details>
      </SettingSection>

      {/* ── 向量資料庫維護 ── */}
      <SettingSection title="資料庫維護">
        <details className="paper rounded-2xl overflow-hidden">
          <summary
            className="cursor-pointer px-5 py-4 flex items-center gap-2 select-none list-none [&::-webkit-details-marker]:hidden"
            style={{ color: "var(--ink-2)" }}
          >
            <span className="material-symbols-outlined transition-transform [[open]>&]:rotate-90" style={{ fontSize: 16, color: "var(--ink-3)" }}>
              chevron_right
            </span>
            <span className="text-[13px] font-medium" style={{ color: "var(--ink)" }}>向量資料庫維護</span>
          </summary>
          <div className="px-5 pb-5 pt-3" style={{ borderTop: "1px solid var(--line-2)" }}>
            <p className="text-[13px] mb-4" style={{ color: "var(--ink-2)" }}>
              重建所有筆記的語意向量，使用「標題 + 摘要 + 原文」增強模式提升連結品質。
            </p>
            {rebuildStatus?.running && (
              <div className="mb-4">
                <div className="flex items-center justify-between text-[12px] mb-1.5" style={{ color: "var(--ink-3)" }}>
                  <span>重建進度</span>
                  <span className="font-mono">{rebuildStatus.done} / {rebuildStatus.total}</span>
                </div>
                <div className="w-full h-1.5 rounded-full overflow-hidden" style={{ background: "var(--canvas-dim)" }}>
                  <div
                    className="h-full rounded-full transition-all"
                    style={{
                      width: `${rebuildStatus.total > 0 ? (rebuildStatus.done / rebuildStatus.total) * 100 : 0}%`,
                      background: "var(--accent)",
                    }}
                  />
                </div>
              </div>
            )}
            {rebuildStatus?.error && (
              <p className="text-[13px] mb-3" style={{ color: "oklch(0.50 0.18 25)" }}>{rebuildStatus.error}</p>
            )}
            <button
              disabled={rebuildStatus?.running}
              onClick={async () => {
                try {
                  const res = await fetch(`${API_BASE}/api/v1/settings/rebuild-embeddings`, { method: "POST" });
                  const data = await res.json();
                  if (data.status === "already_running") {
                    setRebuildStatus(data);
                  } else {
                    setRebuildStatus({ running: true, total: 0, done: 0, error: "" });
                  }
                  const poll = setInterval(async () => {
                    const r = await fetch(`${API_BASE}/api/v1/settings/rebuild-embeddings/status`);
                    const s = await r.json();
                    setRebuildStatus(s);
                    if (!s.running) clearInterval(poll);
                  }, 3000);
                } catch {
                  setRebuildStatus({ running: false, total: 0, done: 0, error: "無法啟動重建" });
                }
              }}
              className="btn btn-ghost flex items-center gap-1.5"
              style={{ opacity: rebuildStatus?.running ? 0.5 : 1 }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                {rebuildStatus?.running ? "hourglass_top" : "refresh"}
              </span>
              {rebuildStatus?.running ? "重建中…" : "重建所有向量"}
            </button>

            {/* Divider */}
            <div className="my-5 hairline-t" />

            {/* SuperCluster rebuild */}
            <p className="text-[13px] mb-4" style={{ color: "var(--ink-2)" }}>
              重建<strong>領域層（SuperCluster）</strong>：把所有底層叢集依語意相似度收斂成數十個「領域」chip，供 /clusters 頁用來快速篩選。建議在底層叢集數量穩定後才執行一次。
            </p>
            {scRebuildStatus?.running && (
              <div className="mb-4">
                <div className="flex items-center justify-between text-[12px] mb-1.5" style={{ color: "var(--ink-3)" }}>
                  <span>領域重建進度</span>
                  <span className="font-mono">{scRebuildStatus.done} / {scRebuildStatus.total} · 新建 {scRebuildStatus.created}</span>
                </div>
                <div className="w-full h-1.5 rounded-full overflow-hidden" style={{ background: "var(--canvas-dim)" }}>
                  <div
                    className="h-full rounded-full transition-all"
                    style={{
                      width: `${scRebuildStatus.total > 0 ? (scRebuildStatus.done / scRebuildStatus.total) * 100 : 0}%`,
                      background: "var(--accent)",
                    }}
                  />
                </div>
              </div>
            )}
            {scRebuildStatus?.error && (
              <p className="text-[13px] mb-3" style={{ color: "oklch(0.50 0.18 25)" }}>{scRebuildStatus.error}</p>
            )}
            <button
              disabled={scRebuildStatus?.running}
              onClick={async () => {
                try {
                  const res = await fetch(`${API_BASE}/api/v1/superclusters/rebuild`, { method: "POST" });
                  const data = await res.json();
                  if (data.status === "already_running") {
                    setScRebuildStatus(data);
                  } else {
                    setScRebuildStatus({ running: true, total: 0, done: 0, created: 0, error: "" });
                  }
                  const poll = setInterval(async () => {
                    const r = await fetch(`${API_BASE}/api/v1/superclusters/rebuild/status`);
                    const s = await r.json();
                    setScRebuildStatus(s);
                    if (!s.running) clearInterval(poll);
                  }, 3000);
                } catch {
                  setScRebuildStatus({ running: false, total: 0, done: 0, created: 0, error: "無法啟動領域重建" });
                }
              }}
              className="btn btn-ghost flex items-center gap-1.5"
              style={{ opacity: scRebuildStatus?.running ? 0.5 : 1 }}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 16 }}>
                {scRebuildStatus?.running ? "hourglass_top" : "layers"}
              </span>
              {scRebuildStatus?.running ? "領域重建中…" : "重建領域（SuperCluster）"}
            </button>
          </div>
        </details>
      </SettingSection>

      {/* ── 儲存 ── */}
      <SettingSection title="">
        {saveError && (
          <p className="text-[13px] mb-3" style={{ color: "oklch(0.50 0.18 25)" }}>{saveError}</p>
        )}
        <button
          onClick={() => save()}
          disabled={saving || saved}
          className="btn btn-ink w-full justify-center py-3"
          style={{ opacity: saving ? 0.6 : 1 }}
        >
          <span className="material-symbols-outlined msf" style={{ fontSize: 16 }}>
            {saving ? "hourglass_top" : saved ? "check" : "save"}
          </span>
          {saving ? "儲存中…" : saved ? "儲存成功" : "儲存設定"}
        </button>
      </SettingSection>

      {/* ── Token 用量 ── */}
      <SettingSection title="Token 用量（本次服務啟動以來）">
        {tokenStats ? (
          <div className="paper px-5 py-4 space-y-4">
            {/* Totals */}
            <div className="flex items-center justify-between">
              <span className="font-mono text-[12px]" style={{ color: "var(--ink-3)" }}>合計 API tokens</span>
              <span className="font-mono text-[13px] font-semibold">
                {tokenStats.totals.api_total.toLocaleString()}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="font-mono text-[12px]" style={{ color: "var(--ink-3)" }}>輸入 / 輸出</span>
              <span className="font-mono text-[12px]">
                {tokenStats.totals.api_in.toLocaleString()} / {tokenStats.totals.api_out.toLocaleString()}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="font-mono text-[12px]" style={{ color: "var(--ink-3)" }}>AI 呼叫次數</span>
              <span className="font-mono text-[12px]">{tokenStats.totals.calls}</span>
            </div>
            {/* Per-type breakdown */}
            <div className="hairline-b" />
            {(["analysis", "connector", "draft"] as const).map((type) => {
              const c = tokenStats.by_type[type];
              if (!c || c.calls === 0) return null;
              const label: Record<string, string> = { analysis: "分析", connector: "連結驗證", draft: "草稿生成" };
              return (
                <div key={type} className="flex items-center justify-between">
                  <span className="font-mono text-[12px]" style={{ color: "var(--ink-3)" }}>
                    {label[type] ?? type}
                  </span>
                  <span className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
                    {c.api_total.toLocaleString()} tokens · {c.calls} 次呼叫
                  </span>
                </div>
              );
            })}
            <div className="font-mono text-[10px]" style={{ color: "var(--ink-4)" }}>
              服務啟動時間：{parseUTC(tokenStats.started_at).toLocaleString("zh-TW")}
            </div>
          </div>
        ) : (
          <p className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>尚無 AI 呼叫紀錄</p>
        )}
      </SettingSection>

      {/* ── 整合服務 ── */}
      <SettingSection title="整合服務">
        <Link
          href="/settings/integrations"
          className="paper flex items-center justify-between px-5 py-4 rounded-xl hover-lift transition-all"
          style={{ textDecoration: "none" }}
        >
          <div>
            <div className="font-serif font-medium text-[14px] mb-0.5">第三方服務連接</div>
            <div className="text-[12px]" style={{ color: "var(--ink-3)" }}>Readwise · Notion</div>
          </div>
          <span className="material-symbols-outlined" style={{ fontSize: 20, color: "var(--ink-4)" }}>chevron_right</span>
        </Link>
      </SettingSection>

      {/* ── 關於 ── */}
      <SettingSection title="關於">
        <div className="paper px-5 py-4 space-y-3">
          {[
            ["版本", "v2.0.0"],
            ["後端", "FastAPI · PGVector"],
            ["AI 模型", "Claude Sonnet 4.6 · OpenAI Embed-3"],
            ["儲存", "本機 · 不上傳雲端"],
          ].map(([k, v]) => (
            <div key={k} className="flex justify-between items-center text-[13px]">
              <span style={{ color: "var(--ink-3)" }}>{k}</span>
              <span className="font-mono text-[12px]">{v}</span>
            </div>
          ))}
        </div>
      </SettingSection>
    </div>
  );
}
