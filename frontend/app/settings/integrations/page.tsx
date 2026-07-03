"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { API_PUBLIC_BASE } from "@/lib/api";
import { parseUTC } from "@/lib/time";

const API_BASE = API_PUBLIC_BASE;

type Integration = {
  service: string;
  enabled: boolean;
  connected: boolean;
  last_synced_at: string | null;
  error_message: string | null;
};

type SyncResult = {
  ok: boolean;
  imported?: number;
  skipped?: number;
  errors?: number;
  error?: string;
};

const SERVICE_INFO: Record<string, { label: string; icon: string; desc: string; tokenHint: string }> = {
  readwise: {
    label: "Readwise",
    icon: "auto_stories",
    desc: "同步書籍標註與文章 highlights，每本書合併為一張筆記",
    tokenHint: "從 readwise.io/access_token 取得 Access Token",
  },
  notion: {
    label: "Notion",
    icon: "article",
    desc: "同步 Notion Integration 可存取的所有頁面",
    tokenHint: "從 notion.so/my-integrations 建立 Internal Integration 並複製 token",
  },
};

async function fetchIntegrations(): Promise<Integration[]> {
  const res = await fetch(`${API_BASE}/api/v1/integrations`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function connectService(service: string, token: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/v1/integrations/${service}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
}

async function disconnectService(service: string): Promise<void> {
  await fetch(`${API_BASE}/api/v1/integrations/${service}`, { method: "DELETE" });
}

async function triggerSync(service: string): Promise<SyncResult> {
  const res = await fetch(`${API_BASE}/api/v1/integrations/${service}/sync`, { method: "POST" });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

function fmtDate(iso: string | null): string {
  if (!iso) return "從未同步";
  try {
    return parseUTC(iso).toLocaleString("zh-TW", { dateStyle: "short", timeStyle: "short" });
  } catch {
    return iso;
  }
}

// ─── ServiceCard ──────────────────────────────────────────────────────────────

function ServiceCard({ integration }: { integration: Integration }) {
  const qc = useQueryClient();
  const info = SERVICE_INFO[integration.service] ?? { label: integration.service, icon: "link", desc: "", tokenHint: "" };

  const [tokenInput, setTokenInput] = useState("");
  const [showInput, setShowInput] = useState(false);
  const [syncResult, setSyncResult] = useState<SyncResult | null>(null);

  const connect = useMutation({
    mutationFn: () => connectService(integration.service, tokenInput),
    onSuccess: () => {
      setShowInput(false);
      setTokenInput("");
      qc.invalidateQueries({ queryKey: ["integrations"] });
    },
  });

  const disconnect = useMutation({
    mutationFn: () => disconnectService(integration.service),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["integrations"] }),
  });

  const sync = useMutation({
    mutationFn: () => triggerSync(integration.service),
    onSuccess: (data) => {
      setSyncResult(data);
      qc.invalidateQueries({ queryKey: ["integrations"] });
      qc.invalidateQueries({ queryKey: ["notes-stats"] });
    },
    onError: (e: Error) => setSyncResult({ ok: false, error: e.message }),
  });

  return (
    <div
      className="paper rounded-2xl px-5 py-4"
      style={{ borderLeft: `3px solid ${integration.connected ? "var(--accent)" : "var(--line)"}` }}
    >
      <div className="flex items-start gap-3">
        <span
          className="material-symbols-outlined mt-0.5 shrink-0"
          style={{ fontSize: 24, color: integration.connected ? "var(--accent)" : "var(--ink-4)" }}
        >
          {info.icon}
        </span>

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-0.5">
            <span className="font-serif font-medium" style={{ fontSize: 16 }}>{info.label}</span>
            {integration.connected && (
              <span className="chip chip-accent text-[10px]">已連接</span>
            )}
          </div>
          <p className="text-[12px]" style={{ color: "var(--ink-3)" }}>{info.desc}</p>

          {integration.connected && (
            <p className="font-mono text-[11px] mt-1" style={{ color: "var(--ink-4)" }}>
              上次同步：{fmtDate(integration.last_synced_at)}
            </p>
          )}

          {integration.error_message && (
            <p className="font-mono text-[11px] mt-1" style={{ color: "#b5443a" }}>
              錯誤：{integration.error_message}
            </p>
          )}

          {syncResult && (
            <div
              className="mt-2 text-[12px] rounded-lg px-3 py-2"
              style={{
                background: syncResult.ok ? "var(--accent-soft)" : "rgba(181,68,58,0.07)",
                color: syncResult.ok ? "var(--accent)" : "#96362e",
              }}
            >
              {syncResult.ok
                ? `同步完成：匯入 ${syncResult.imported} 筆，略過 ${syncResult.skipped} 筆${syncResult.errors ? `，失敗 ${syncResult.errors} 筆` : ""}`
                : `同步失敗：${syncResult.error}`}
            </div>
          )}

          {/* Token input */}
          {showInput && (
            <div className="mt-3 flex gap-2">
              <input
                type="password"
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder={info.tokenHint}
                className="flex-1 rounded-xl px-3 py-2 text-[13px] font-mono"
                style={{ border: "1px solid var(--line)", background: "var(--bg)", color: "var(--ink-1)", outline: "none" }}
                onKeyDown={(e) => e.key === "Enter" && tokenInput && connect.mutate()}
              />
              <button
                onClick={() => connect.mutate()}
                disabled={!tokenInput || connect.isPending}
                className="btn btn-accent rounded-xl px-4 py-2 text-[13px]"
              >
                {connect.isPending ? "驗證中…" : "連接"}
              </button>
              <button
                onClick={() => { setShowInput(false); setTokenInput(""); }}
                className="btn btn-ghost rounded-xl px-3 py-2 text-[13px]"
              >
                取消
              </button>
            </div>
          )}

          {connect.isError && (
            <p className="text-[12px] mt-1" style={{ color: "#b5443a" }}>{(connect.error as Error).message}</p>
          )}
        </div>

        {/* Action buttons */}
        <div className="flex items-center gap-2 shrink-0">
          {integration.connected ? (
            <>
              <button
                onClick={() => { setSyncResult(null); sync.mutate(); }}
                disabled={sync.isPending}
                className="btn btn-ghost text-[12px] px-3 py-1.5 rounded-xl flex items-center gap-1"
                style={{ border: "1px solid var(--line)" }}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 14 }}>
                  {sync.isPending ? "hourglass_top" : "sync"}
                </span>
                {sync.isPending ? "同步中…" : "立即同步"}
              </button>
              <button
                onClick={() => disconnect.mutate()}
                disabled={disconnect.isPending}
                className="btn btn-ghost text-[12px] px-3 py-1.5 rounded-xl"
                style={{ color: "#b5443a", border: "1px solid rgba(181,68,58,.25)" }}
              >
                中斷連接
              </button>
            </>
          ) : (
            <button
              onClick={() => setShowInput(true)}
              className="btn btn-accent text-[12px] px-3 py-1.5 rounded-xl"
            >
              連接
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function IntegrationsPage() {
  const { data: integrations, isLoading, error } = useQuery({
    queryKey: ["integrations"],
    queryFn: fetchIntegrations,
  });

  return (
    <div className="px-10 py-8 max-w-2xl">
      <div className="mb-2 flex items-center gap-2">
        <Link
          href="/settings"
          className="font-mono text-[11px] uppercase tracking-[0.18em]"
          style={{ color: "var(--ink-3)" }}
        >
          設定
        </Link>
        <span style={{ color: "var(--ink-4)" }}>/</span>
        <span className="font-mono text-[11px] uppercase tracking-[0.18em]" style={{ color: "var(--ink-2)" }}>
          整合服務
        </span>
      </div>

      <h1 className="font-serif mb-6" style={{ fontSize: 34, letterSpacing: "-0.01em" }}>整合服務</h1>

      {isLoading && (
        <div className="font-mono text-[12px]" style={{ color: "var(--ink-4)" }}>載入中…</div>
      )}

      {error && (
        <div className="text-[12px]" style={{ color: "#b5443a" }}>無法連接後端：{(error as Error).message}</div>
      )}

      {integrations && (
        <div className="space-y-4">
          {integrations.map((intg) => (
            <ServiceCard key={intg.service} integration={intg} />
          ))}
        </div>
      )}

      <p className="mt-8 text-[12px]" style={{ color: "var(--ink-4)" }}>
        整合服務的 token 以明文儲存在本機資料庫，不會上傳至任何第三方服務。
      </p>
    </div>
  );
}
