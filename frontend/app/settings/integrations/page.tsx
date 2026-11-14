"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { API_PUBLIC_BASE } from "@/lib/api";
import { parseUTC } from "@/lib/time";
import { Icon, type IconName } from "@/components/ui/Icon";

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

const SERVICE_INFO: Record<string, { label: string; icon: IconName; desc: string; tokenHint: string }> = {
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
      style={{ borderLeft: `3px solid ${integration.connected ? "var(--ap-accent)" : "var(--ap-border)"}` }}
    >
      <div className="flex items-start gap-3">
        <Icon name={info.icon} className="mt-0.5 shrink-0"
          style={{ fontSize: 24, color: integration.connected ? "var(--ap-accent-text)" : "var(--ap-text-3)" }} />

        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-0.5">
            <span className="font-medium" style={{ fontSize: "var(--fs-heading)" }}>{info.label}</span>
            {integration.connected && (
              <span className="chip chip-accent text-xs">已連接</span>
            )}
          </div>
          <p className="text-sm" style={{ color: "var(--ap-text-2)" }}>{info.desc}</p>

          {integration.connected && (
            <p className="tabular-nums text-xs mt-1" style={{ color: "var(--ap-text-3)" }}>
              上次同步：{fmtDate(integration.last_synced_at)}
            </p>
          )}

          {integration.error_message && (
            <p className="tabular-nums text-xs mt-1" style={{ color: "var(--ap-danger)" }}>
              錯誤：{integration.error_message}
            </p>
          )}

          {syncResult && (
            <div
              className="mt-2 text-sm rounded-lg px-3 py-2"
              style={{
                background: syncResult.ok ? "var(--ap-accent-bg)" : "var(--ap-danger-bg)",
                color: syncResult.ok ? "var(--ap-accent-text)" : "var(--ap-danger)",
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
                className="flex-1 rounded-xl px-3 py-2 text-sm tabular-nums"
                style={{ border: "1px solid var(--ap-border)", background: "var(--ap-bg)", color: "var(--ap-text)", outline: "none" }}
                onKeyDown={(e) => e.key === "Enter" && tokenInput && connect.mutate()}
              />
              <button
                onClick={() => connect.mutate()}
                disabled={!tokenInput || connect.isPending}
                className="btn btn-accent"
              >
                {connect.isPending ? "驗證中⋯" : "連接"}
              </button>
              <button
                onClick={() => { setShowInput(false); setTokenInput(""); }}
                className="btn btn-ghost rounded-xl px-3 py-2"
              >
                取消
              </button>
            </div>
          )}

          {connect.isError && (
            <p className="text-sm mt-1" style={{ color: "var(--ap-danger)" }}>{(connect.error as Error).message}</p>
          )}
        </div>

        {/* Action buttons */}
        <div className="flex items-center gap-2 shrink-0">
          {integration.connected ? (
            <>
              <button
                onClick={() => { setSyncResult(null); sync.mutate(); }}
                disabled={sync.isPending}
                className="btn btn-ghost px-3 py-1.5 rounded-xl flex items-center gap-1"
                style={{ border: "1px solid var(--ap-border)" }}
              >
                <Icon name={sync.isPending ? "hourglass_top" : "sync"} style={{ fontSize: 14 }} />
                {sync.isPending ? "同步中⋯" : "立即同步"}
              </button>
              <button
                onClick={() => disconnect.mutate()}
                disabled={disconnect.isPending}
                className="btn btn-ghost px-3 py-1.5 rounded-xl"
                style={{ color: "var(--ap-danger)", border: "1px solid var(--sj-danger-line)" }}
              >
                中斷連接
              </button>
            </>
          ) : (
            <button
              onClick={() => setShowInput(true)}
              className="btn btn-accent btn-sm"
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
          className="tabular-nums text-xs uppercase tracking-[0.18em]"
          style={{ color: "var(--ap-text-2)" }}
        >
          設定
        </Link>
        <span style={{ color: "var(--ap-text-3)" }}>/</span>
        <span className="tabular-nums text-xs uppercase tracking-[0.18em]" style={{ color: "var(--ap-text-body)" }}>
          整合服務
        </span>
      </div>

      <h1 className="page-title mb-6">整合服務</h1>

      {isLoading && (
        <div className="tabular-nums text-sm" style={{ color: "var(--ap-text-3)" }}>載入中⋯</div>
      )}

      {error && (
        <div className="text-sm" style={{ color: "var(--ap-danger)" }}>無法連接後端：{(error as Error).message}</div>
      )}

      {integrations && (
        <div className="space-y-4">
          {integrations.map((intg) => (
            <ServiceCard key={intg.service} integration={intg} />
          ))}
        </div>
      )}

      <p className="mt-8 text-sm" style={{ color: "var(--ap-text-3)" }}>
        整合服務的 token 以明文儲存在本機資料庫，不會上傳至任何第三方服務。
      </p>
    </div>
  );
}
