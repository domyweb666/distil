/** 預設用 127.0.0.1：與 start-ai-note.bat 的 uvicorn --host 127.0.0.1 一致；避免 Windows 上 localhost 走 IPv6(::1) 而連不到僅監聽 IPv4 的後端。 */
export const API_PUBLIC_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

const API_BASE = API_PUBLIC_BASE;

const DEFAULT_FETCH_TIMEOUT_MS = 30_000;

type FetchAPIOptions = RequestInit & { timeoutMs?: number };

function isLikelyNetworkFailure(msg: string): boolean {
  const m = msg.toLowerCase();
  return (
    m.includes("failed to fetch") ||
    m.includes("networkerror") ||
    m.includes("network request failed") ||
    m.includes("load failed") ||
    m.includes("econnrefused") ||
    m.includes("ecurefused") ||
    (m.includes("fetch") && m.includes("network"))
  );
}

async function fetchAPI<T>(path: string, options?: FetchAPIOptions): Promise<T> {
  const timeoutMs = options?.timeoutMs ?? DEFAULT_FETCH_TIMEOUT_MS;
  const { timeoutMs: _omit, signal: userSignal, ...rest } = options ?? {};
  const controller = new AbortController();
  const tid = globalThis.setTimeout(() => controller.abort(), timeoutMs);
  const signal =
    userSignal && typeof AbortSignal !== "undefined" && "any" in AbortSignal
      ? AbortSignal.any([userSignal, controller.signal])
      : userSignal ?? controller.signal;
  if (userSignal && !(typeof AbortSignal !== "undefined" && "any" in AbortSignal)) {
    globalThis.clearTimeout(tid);
  }
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      headers: { "Content-Type": "application/json", ...rest.headers },
      ...rest,
      signal,
    });
    if (!res.ok) {
      const err = await res.text();
      throw new Error(err || `HTTP ${res.status}`);
    }
    return res.json();
  } catch (e) {
    if (e instanceof Error && e.name === "AbortError") {
      throw new Error(
        userSignal && !(typeof AbortSignal !== "undefined" && "any" in AbortSignal)
          ? "請求已取消"
          : `連線逾時（超過 ${Math.round(timeoutMs / 1000)} 秒）：無法連上 ${API_BASE}。請確認後端已啟動、防火牆／Docker 埠已對應，且 NEXT_PUBLIC_API_URL 正確。`
      );
    }
    if (e instanceof Error && isLikelyNetworkFailure(e.message)) {
      throw new Error(
        `無法連上後端 ${API_BASE}（${e.message}）。請啟動 API 服務後重新整理；資料仍在資料庫中，並未因連線失敗而刪除。`
      );
    }
    throw e;
  } finally {
    globalThis.clearTimeout(tid);
  }
}

export type NoteStats = {
  pending: number;
  /** 未處理且尚未執行「清理文字」— 不會進入 Stage 1 佇列 */
  pending_awaits_text_clean?: number;
  /** 未處理且已標記「已清理文字」— 會被背景 worker 取走分析 */
  pending_ready_for_analysis?: number;
  processing: number;
  ready: number;
  error: number;
  junk: number;
  total: number;
  estimated_seconds: number;
  /** Stage 1 分析並行路數（後端用於折算牆上時間粗估） */
  analysis_parallelism?: number;
  /** 連續致命 API 錯誤後，分析佇列暫停中 */
  analysis_circuit_open?: boolean;
  analysis_circuit_seconds_remaining?: number;
  /** OpenAI embedding 因金鑰／額度等被停用，語意連結暫停 */
  openai_embedding_paused?: boolean;
  openai_embedding_pause_reason?: string | null;
};

export const api = {
  notes: {
    stats: () => fetchAPI<NoteStats>("/api/v1/notes/stats"),
    list: (params?: {
      page?: number;
      size?: number;
      status?: string;
      tag?: string;
      tag_id?: string;
      exclude_status?: string;
      include_tags?: boolean;
    }) => {
      const q = new URLSearchParams();
      if (params?.page) q.set("page", String(params.page));
      if (params?.size) q.set("size", String(params.size));
      if (params?.status) q.set("status", params.status);
      if (params?.tag) q.set("tag", params.tag);
      if (params?.tag_id) q.set("tag_id", params.tag_id);
      if (params?.exclude_status) q.set("exclude_status", params.exclude_status);
      if (params?.include_tags) q.set("include_tags", "true");
      return fetchAPI<NoteList>(`/api/v1/notes?${q}`);
    },
    get: (id: string) => fetchAPI<Note>(`/api/v1/notes/${id}`),
    create: (body: { raw_content: string; source_type?: string; source_url?: string }) =>
      fetchAPI<Note>("/api/v1/notes", { method: "POST", body: JSON.stringify(body) }),
    update: (id: string, body: { raw_content?: string }) =>
      fetchAPI<Note>(`/api/v1/notes/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    delete: (id: string) =>
      fetch(`${API_BASE}/api/v1/notes/${id}`, { method: "DELETE" }),
    deleteBulk: (ids: string[]) =>
      fetch(`${API_BASE}/api/v1/notes`, {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(ids),
      }),
    reanalyze: (id: string) =>
      fetchAPI<Note & { analysis_queued: boolean }>(`/api/v1/notes/${id}/reanalyze`, {
        method: "POST",
      }),
    relink: (id: string) =>
      fetchAPI<{ status: string; note_id: string }>(`/api/v1/notes/${id}/relink`, { method: "POST" }),
    reanalyzeBulk: (payload: {
      note_ids?: string[];
      scope?: "retry_eligible" | "all" | "non_pending";
    }) =>
      fetchAPI<{ reset: number; queued: number; analysis_queued: boolean }>(
        `/api/v1/notes/reanalyze-bulk`,
        {
          method: "POST",
          body: JSON.stringify({
            note_ids: payload.note_ids ?? null,
            scope: payload.scope ?? "retry_eligible",
          }),
        }
      ),
    normalizeText: (id: string) =>
      fetchAPI<Note>(`/api/v1/notes/${id}/normalize-text`, { method: "POST" }),
    normalizeTextBulk: (payload?: {
      note_ids?: string[] | null;
      /** 傳 null 表示不限狀態（仍受 limit 限制）；未傳則預設只處理 pending */
      only_status?: string | null;
      limit?: number;
    }) => {
      const onlyStatus =
        payload && Object.prototype.hasOwnProperty.call(payload, "only_status")
          ? payload.only_status
          : "pending";
      return fetchAPI<{
        updated: number;
        scanned: number;
        marked_text_cleaned?: number;
      }>(`/api/v1/notes/normalize-text-bulk`, {
        method: "POST",
        body: JSON.stringify({
          note_ids: payload?.note_ids ?? null,
          only_status: onlyStatus,
          limit: payload?.limit ?? 5000,
        }),
      });
    },
    connections: (id: string) =>
      fetchAPI<NoteConnection[]>(`/api/v1/notes/${id}/connections`),
    ids: (params?: { status?: string; tag?: string; tag_id?: string; exclude_status?: string }) => {
      const q = new URLSearchParams();
      if (params?.status) q.set("status", params.status);
      if (params?.tag) q.set("tag", params.tag);
      if (params?.tag_id) q.set("tag_id", params.tag_id);
      if (params?.exclude_status) q.set("exclude_status", params.exclude_status);
      return fetchAPI<{ ids: string[] }>(`/api/v1/notes/ids?${q}`);
    },
  },
  uploads: {
    file: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return fetch(`${API_BASE}/api/v1/uploads`, { method: "POST", body: form }).then((r) => r.json());
    },
    url: (url: string, source_type: string) => {
      const form = new FormData();
      form.append("url", url);
      form.append("source_type", source_type);
      return fetch(`${API_BASE}/api/v1/uploads/url`, { method: "POST", body: form }).then((r) => r.json());
    },
    bulkImport: (blob: Blob, filename = "import.zip"): Promise<ImportResult> => {
      const form = new FormData();
      form.append("file", blob, filename);
      return fetch(`${API_BASE}/api/v1/import`, { method: "POST", body: form }).then((r) => r.json());
    },
  },
  drafts: {
    list: (type?: DraftType, page = 1, size = 100) =>
      fetchAPI<DraftList>(`/api/v1/drafts?type=${type ?? "article"}&page=${page}&size=${size}`),
    /** 抓完所有分頁（清單只含 preview，payload 很小）；既有頁面沿用陣列介面。
     *  第 2 頁起平行抓，1000 筆從 10 次序列往返縮成 1+1 波 */
    listAll: async (type?: DraftType): Promise<DraftListItem[]> => {
      const size = 100;
      const first = await api.drafts.list(type, 1, size);
      const totalPages = Math.ceil(first.total / size);
      if (totalPages <= 1) return first.items;
      const rest = await Promise.all(
        Array.from({ length: totalPages - 1 }, (_, i) => api.drafts.list(type, i + 2, size))
      );
      return [...first.items, ...rest.flatMap((r) => r.items)];
    },
    get: (id: string) => fetchAPI<Draft>(`/api/v1/drafts/${id}`),
    update: (id: string, body: Partial<Draft>) =>
      fetchAPI<Draft>(`/api/v1/drafts/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    generate: () =>
      fetchAPI<DraftGenerateResult>("/api/v1/drafts/generate", { method: "POST", timeoutMs: 30_000 }),
    generateAnalysis: () =>
      fetchAPI<{ queued: number; already_exists: number }>("/api/v1/drafts/generate-analysis", { method: "POST", timeoutMs: 60_000 }),
    insightStats: () =>
      fetchAPI<{ total_with_article: number; cross_domain_insight: number; pending_insight: number }>("/api/v1/drafts/insight-stats"),
    delete: (id: string) =>
      fetch(`${API_BASE}/api/v1/drafts/${id}`, { method: "DELETE" }),
    regenerate: (id: string) =>
      fetchAPI<{ status: string; cluster_id: string }>(`/api/v1/drafts/${id}/regenerate`, { method: "POST" }),
    clearPending: () =>
      fetch(`${API_BASE}/api/v1/drafts`, { method: "DELETE" }),
    /** 匯出草稿的下載 URL（瀏覽器直接下載；使用者自行拖到雲端） */
    exportUrl: (id: string, fmt: "docx" | "md" | "txt" | "html") =>
      `${API_BASE}/api/v1/drafts/${id}/export/${fmt}`,
    related: (id: string) =>
      fetchAPI<{ related: RelatedDraft[] }>(`/api/v1/drafts/${id}/related`),
    prerequisites: () =>
      fetchAPI<{ edges: DraftPrerequisiteEdge[] }>("/api/v1/drafts/prerequisites"),
    /** 用指定風格重寫草稿內文（Sonnet 潤飾整篇，長 timeout） */
    applyStyle: (id: string, styleId: string) =>
      fetchAPI<Draft>(`/api/v1/drafts/${id}/apply-style`, {
        method: "POST",
        body: JSON.stringify({ style_id: styleId }),
        timeoutMs: 180_000,
      }),
  },
  writingStyles: {
    list: () => fetchAPI<WritingStyle[]>("/api/v1/writing-styles"),
    get: (id: string) => fetchAPI<WritingStyle>(`/api/v1/writing-styles/${id}`),
    create: (body: { name?: string | null; sample_text?: string | null }) =>
      fetchAPI<WritingStyle>("/api/v1/writing-styles", { method: "POST", body: JSON.stringify(body) }),
    update: (id: string, body: { name?: string | null; sample_text?: string | null }) =>
      fetchAPI<WritingStyle>(`/api/v1/writing-styles/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    addSample: (id: string, text: string) =>
      fetchAPI<WritingStyle>(`/api/v1/writing-styles/${id}/samples`, { method: "POST", body: JSON.stringify({ text }) }),
    /** 讀當前樣本萃取風格畫像＋算進度（同步等待 LLM，長 timeout） */
    train: (id: string) =>
      fetchAPI<WritingStyle>(`/api/v1/writing-styles/${id}/train`, { method: "POST", timeoutMs: 120_000 }),
    delete: (id: string) =>
      fetch(`${API_BASE}/api/v1/writing-styles/${id}`, { method: "DELETE" }),
  },
  settings: {
    rebuildEmbeddings: () =>
      fetchAPI<{ status: string }>("/api/v1/settings/rebuild-embeddings", { method: "POST" }),
    rebuildStatus: () =>
      fetchAPI<{ running: boolean; total: number; done: number; error: string }>("/api/v1/settings/rebuild-embeddings/status"),
    tokenStats: () =>
      fetchAPI<TokenStats>("/api/v1/settings/token-stats"),
  },
  search: {
    query: (q: string) => fetchAPI<Note[]>(`/api/v1/search?q=${encodeURIComponent(q)}`),
  },
  clusters: {
    stats: () => fetchAPI<ClusterStats>("/api/v1/clusters/stats"),
    notes: (clusterId: string) =>
      fetchAPI<ClusterNotes>(`/api/v1/clusters/${clusterId}/notes`),
    removeNote: (clusterId: string, noteId: string) =>
      fetch(`${API_BASE}/api/v1/clusters/${clusterId}/notes/${noteId}`, { method: "DELETE" }),
    nameCluster: (clusterId: string) =>
      fetchAPI<{ status: string; cluster_id: string }>(`/api/v1/clusters/${clusterId}/name`, { method: "POST" }),
    nameAllUnnamed: () =>
      fetchAPI<{ queued: number; remaining: number }>("/api/v1/clusters/name-all-unnamed", { method: "POST" }),
  },
  superclusters: {
    list: () =>
      fetchAPI<{ superclusters: SuperCluster[] }>("/api/v1/superclusters"),
    rebuild: () =>
      fetchAPI<{ status: string }>("/api/v1/superclusters/rebuild", { method: "POST" }),
    rebuildStatus: () =>
      fetchAPI<SuperClusterRebuildStatus>("/api/v1/superclusters/rebuild/status"),
    rename: (id: string, name: string) =>
      fetchAPI<{ id: string; name: string }>(`/api/v1/superclusters/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      }),
    nameOne: (id: string) =>
      fetchAPI<{ status: string; supercluster_id: string }>(`/api/v1/superclusters/${id}/name`, { method: "POST" }),
    nameAllUnnamed: () =>
      fetchAPI<{ queued: number }>("/api/v1/superclusters/name-all-unnamed", { method: "POST" }),
    generateLearningPath: (id: string) =>
      fetchAPI<{ status: string }>(`/api/v1/superclusters/${id}/learning-path`, { method: "POST", timeoutMs: 120_000 }),
    getLearningPath: (id: string) =>
      fetchAPI<LearningPath>(`/api/v1/superclusters/${id}/learning-path`),
    analyzePrerequisites: (id: string) =>
      fetchAPI<{ status: string }>(`/api/v1/superclusters/${id}/analyze-prerequisites`, { method: "POST", timeoutMs: 120_000 }),
    gaps: (id: string) =>
      fetchAPI<SuperClusterGaps>(`/api/v1/superclusters/${id}/gaps`),
    triggerCoverage: (id: string) =>
      fetchAPI<{ status: string }>(`/api/v1/superclusters/${id}/coverage`, { method: "POST", timeoutMs: 120_000 }),
    getCoverage: (id: string) =>
      fetchAPI<CoverageAudit>(`/api/v1/superclusters/${id}/coverage`),
  },
  graph: {
    data: (limit?: number, view?: string) => {
      const params = new URLSearchParams();
      if (limit) params.set("limit", String(limit));
      if (view && view !== "all") params.set("view", view);
      const qs = params.toString();
      return fetchAPI<GraphData>(`/api/v1/graph/data${qs ? `?${qs}` : ""}`);
    },
    domains: () =>
      fetchAPI<DomainGraphData>("/api/v1/graph/domains"),
    local: (noteId: string) =>
      fetchAPI<GraphData & { focus_id: string }>(
        `/api/v1/graph/local?note_id=${encodeURIComponent(noteId)}`
      ),
    blast: (noteId: string) =>
      fetchAPI<BlastRadius>(`/api/v1/graph/blast?note_id=${encodeURIComponent(noteId)}`),
  },
  tags: {
    list: () => fetchAPI<TagItem[]>("/api/v1/tags"),
    get: (id: string) => fetchAPI<TagItem>(`/api/v1/tags/${encodeURIComponent(id)}`),
    create: (name: string) =>
      fetchAPI<TagItem>("/api/v1/tags", { method: "POST", body: JSON.stringify({ name }) }),
    delete: (id: string) =>
      fetch(`${API_BASE}/api/v1/tags/${id}`, { method: "DELETE" }),
    assign: (note_ids: string[], tag_name: string) =>
      fetchAPI<{ tag_id: string; added: number }>("/api/v1/tags/assign", {
        method: "POST",
        body: JSON.stringify({ note_ids, tag_name }),
      }),
    unassign: (note_ids: string[], tag_name: string) =>
      fetchAPI<{ removed: number }>("/api/v1/tags/unassign", {
        method: "POST",
        body: JSON.stringify({ note_ids, tag_name }),
      }),
    forNote: (noteId: string) => fetchAPI<TagItem[]>(`/api/v1/tags/notes/${noteId}`),
  },
  notifications: {
    list: () => fetchAPI<AppNotification[]>("/api/v1/notifications"),
    markRead: (id: string) =>
      fetch(`${API_BASE}/api/v1/notifications/${id}/read`, { method: "POST" }),
  },
};

export type Note = {
  id: string;
  raw_content: string;
  processed_text: string | null;
  title: string | null;
  summary: string | null;
  source_type: "text" | "pdf" | "image" | "youtube" | "podcast" | "url";
  source_url: string | null;
  concept_count: number;
  word_count: number;
  status: "pending" | "processing" | "linking_pending" | "ready" | "error" | "junk";
  /** 失敗狀態時後端寫入的錯誤說明 */
  error_message?: string | null;
  /** 已執行「清理文字」或建立／上傳流程已正規化；Stage 1 僅處理為 true 者 */
  text_cleaned?: boolean;
  has_embedding: boolean;
  connection_count: number;
  created_at: string;
  updated_at: string;
  /** 僅在 notes.list(include_tags: true) 時由後端填入 */
  tag_names?: string[] | null;
};

export type NoteList = { items: Note[]; total: number; page: number; size: number };

export type ImportDroppedItem = { name: string; reason: string; label: string; detail: string };

export type ImportResult = {
  total_found: number;
  imported: number;
  duplicates: number;
  skipped: number;
  dropped: number;
  attachments_saved: number;
  attachments_failed: number;
  by_reason: Record<string, number>;
  details: ImportDroppedItem[];
  warnings: ImportDroppedItem[];
  note_ids: string[];
};

export type NoteConnection = {
  note: Note;
  connection_type: string;
  strength: number;
  explanation: string;
};

export type DraftType = "article" | "gap" | "contradiction" | "insight";

export type LinkedCluster = {
  id: string;
  name: string;
};

export type Draft = {
  id: string;
  cluster_id: string | null;
  /** 跨領域 insight：含 seed + peers 的所有 cluster id；其他類型為 null */
  cluster_ids?: string[] | null;
  /** 對應的叢集名（前端徽章 / 來源列表用） */
  linked_clusters?: LinkedCluster[] | null;
  title: string | null;
  content: string | null;
  draft_type: DraftType;
  status: "pending" | "generated" | "user_editing" | "published" | "archived";
  note_count: number;
  concept_score: number;
  /** concept_score / article_threshold, clamped to [0, 1] */
  threshold_progress: number;
  created_at: string;
  updated_at: string;
};

/** 清單項：content 全文換成 preview（前 200 字），全文走 api.drafts.get(id) */
export type DraftListItem = Omit<Draft, "content"> & { preview: string };

export type DraftList = {
  items: DraftListItem[];
  total: number;
  page: number;
  size: number;
};

/** Claude 從樣本萃取出的結構化風格畫像 */
export type StyleProfile = {
  tone?: string;
  sentence_style?: string;
  vocabulary?: string[];
  punctuation_habits?: string;
  opening_habits?: string;
  ending_habits?: string;
  signature_moves?: string[];
  person_and_stance?: string;
  confidence?: number;
  missing?: string;
};

export type WritingStyle = {
  id: string;
  name: string | null;
  sample_text: string | null;
  sample_char_count: number;
  style_profile: StyleProfile | null;
  /** 綜合進度 0–100 */
  readiness: number;
  /** Claude 對「還缺什麼」的一句話 */
  readiness_note: string | null;
  status: "draft" | "ready";
  created_at: string;
  updated_at: string;
};

export type RelatedDraft = {
  id: string;
  title: string | null;
  cluster_label: string;
  similarity: number;
  updated_at: string;
};

export type DraftPrerequisiteEdge = {
  id: string;
  source_draft_id: string;
  target_draft_id: string;
  reason: string | null;
  strength: number;
};

export type LearningPathStep = {
  draft_id: string;
  title: string | null;
  explanation: string;
};

export type LearningPath = {
  id: string;
  supercluster_id: string;
  steps: LearningPathStep[];
  generated_at: string;
};

/** Shape returned by POST /api/v1/drafts/generate (manual trigger) */
export type DraftGenerateResult = {
  clusters_scanned: number;
  clusters_queued: number;
  clusters_below_threshold: number;
  clusters_in_debounce: number;
};

/** Per-cluster diagnostic info from GET /api/v1/clusters/stats */
export type ClusterInfo = {
  id: string;
  label: string;
  note_count: number;
  concept_score: number;
  /** concept_score / article_threshold, clamped to [0,1] */
  threshold_progress: number;
  status: string;
  last_updated: string;
  minutes_since_update: number | null;
  has_pending_drafts: boolean;
  can_generate_now: boolean;
  /** "not_enough_notes" | "below_score" | "in_debounce" | "ready" | "has_draft" | other */
  blocker_reason: string;
  /** Parent 領域 (supercluster) id; null if not yet assigned */
  supercluster_id?: string | null;
};

export type SuperCluster = {
  id: string;
  name: string | null;
  cluster_count: number;
  concept_score: number;
  last_rebuilt_at: string;
};

export type SuperClusterRebuildStatus = {
  running: boolean;
  total: number;
  done: number;
  created: number;
  error: string;
};

export type ClusterNoteItem = {
  id: string;
  title: string | null;
  summary: string | null;
  status: string;
  source_type: string;
  word_count: number;
  created_at: string;
  updated_at: string;
  membership: number;
};

export type ClusterNotes = {
  cluster_id: string;
  notes: ClusterNoteItem[];
};

export type ClusterStats = {
  total_clusters: number;
  ready_to_generate: number;
  below_threshold: number;
  article_threshold: number;
  min_notes_per_cluster: number;
  draft_debounce_minutes: number;
  notes_without_embedding: number;
  clusters: ClusterInfo[];
};

export type GraphNode = {
  id: string;
  title: string;
  summary: string;
  source_type: string;
  cluster_id: string | null;
  degree: number;
};

export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  type: string;
  strength: number;
  explanation: string;
};

export type GraphData = {
  nodes: GraphNode[];
  edges: GraphEdge[];
  clusters: { id: string; label: string }[];
};

// ─── 領域關係鳥瞰圖（GET /graph/domains）──────────────────────
export type DomainNode = {
  id: string;
  name: string;
  cluster_count: number;
  concept_score: number;
  degree: number;
};

export type DomainEdge = {
  source: string;
  target: string;
  similarity: number;
};

export type DomainGraphData = {
  nodes: DomainNode[];
  edges: DomainEdge[];
};

// ─── 影響範圍 / blast radius（GET /graph/blast）────────────────
export type BlastCluster = {
  id: string;
  name: string;
  /** 此筆記是否直接隸屬該叢集（vs 經由鄰居牽動） */
  is_direct: boolean;
};

export type BlastDraft = {
  id: string;
  title: string | null;
  draft_type: DraftType;
  status: Draft["status"];
};

export type BlastRadius = {
  note_id: string;
  title: string | null;
  neighbor_count: number;
  clusters: BlastCluster[];
  drafts: BlastDraft[];
};

// ─── 缺口聚合（GET /superclusters/{id}/gaps）─────────────────
export type GapItem = {
  draft_id: string;
  draft_type: "gap" | "contradiction";
  cluster_id: string;
  cluster_name: string | null;
  title: string | null;
  snippet: string;
  updated_at: string;
};

export type SuperClusterGaps = {
  supercluster: { id: string; name: string | null };
  gap_count: number;
  contradiction_count: number;
  items: GapItem[];
};

// ─── 領域覆蓋盤點（GET /superclusters/{id}/coverage）─────────
export type CoverageReport = {
  summary: string;
  covered: string[];
  missing: { topic: string; why: string }[];
};

export type CoverageAudit = {
  supercluster_id: string;
  name: string | null;
  report: CoverageReport;
  generated_at: string | null;
};

export type TokenCountEntry = {
  api_in: number;
  api_out: number;
  api_total: number;
  proxy_chars: number;
  calls: number;
};

export type TokenStats = {
  started_at: string;
  totals: TokenCountEntry;
  by_type: Record<string, TokenCountEntry>;
};

export type TagItem = {
  id: string;
  name: string;
  note_count: number;
};

export type AppNotification = {
  id: string;
  type: "article_ready" | "new_connection" | "processing_complete" | "error";
  payload: Record<string, unknown>;
  read: boolean;
  created_at: string;
};
