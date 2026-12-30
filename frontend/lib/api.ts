/** 預設用 127.0.0.1：與 start-ai-note.bat 的 uvicorn --host 127.0.0.1 一致；避免 Windows 上 localhost 走 IPv6(::1) 而連不到僅監聽 IPv4 的後端。
 * 桌面版（靜態匯出、由後端同源掛載）建置時設 NEXT_PUBLIC_API_URL=""：空字串＝相對路徑同源請求，故用 ?? 不用 ||。 */
export const API_PUBLIC_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

const API_BASE = API_PUBLIC_BASE;

const DEFAULT_FETCH_TIMEOUT_MS = 30_000;

const SYNC_TIMEOUT_MS = 15 * 60_000;

export type SyncStatus = {
  enabled: boolean;
  folder: string | null;
  state: "off" | "synced" | "local_changed" | "empty" | "remote_newer" | "conflict" | "downloading" | "error";
  busy: "pushing" | "loading" | null;
  error: string | null;
  /** 要不要跳出來問（使用者按過「先不處理」的那份就不再問） */
  prompt: boolean;
  first_time: boolean;
  last_push_at: number | null;
  last_load_at: number | null;
  remote: { id: string; device_name: string; created_at: number; notes: number; drafts: number } | null;
};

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
  duplicate?: number;
  /** 連結重驗：linking_version 落後、等 relink worker 補跑的筆記數 */
  relink_pending?: number;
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

export type EmbeddingProvider = "openai" | "local";

/** 語意引擎的狀態：目前用哪個、本機模型下載進度、換引擎的重算進度 */
export type EmbeddingStatus = {
  provider: EmbeddingProvider;
  openai_key_set: boolean;
  /** 庫裡已有向量的筆記數；0 = 切換立即生效 */
  library_vectors: number;
  local: {
    model: string;
    supported: boolean;
    unsupported_reason: string | null;
    installed: boolean;
    download: {
      state: "idle" | "downloading" | "done" | "error";
      done_bytes: number;
      total_bytes: number;
      error: string | null;
    };
  };
  switch: {
    state: "idle" | "running" | "finalizing" | "error";
    target: EmbeddingProvider | null;
    done: number;
    total: number;
    error: string | null;
  };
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
      connectivity?: "isolated" | "hub";
    }) => {
      const q = new URLSearchParams();
      if (params?.page) q.set("page", String(params.page));
      if (params?.size) q.set("size", String(params.size));
      if (params?.status) q.set("status", params.status);
      if (params?.tag) q.set("tag", params.tag);
      if (params?.tag_id) q.set("tag_id", params.tag_id);
      if (params?.exclude_status) q.set("exclude_status", params.exclude_status);
      if (params?.include_tags) q.set("include_tags", "true");
      if (params?.connectivity) q.set("connectivity", params.connectivity);
      return fetchAPI<NoteList>(`/api/v1/notes?${q}`);
    },
    get: (id: string) => fetchAPI<Note>(`/api/v1/notes/${id}`),
    create: (body: { raw_content: string; source_type?: string; source_url?: string }) =>
      fetchAPI<Note>("/api/v1/notes", { method: "POST", body: JSON.stringify(body) }),
    update: (id: string, body: { raw_content?: string }) =>
      fetchAPI<Note>(`/api/v1/notes/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    // keepalive：離開頁面（pagehide）時送出的刪除不會被瀏覽器砍掉
    delete: (id: string, opts?: { keepalive?: boolean }) =>
      fetch(`${API_BASE}/api/v1/notes/${id}`, { method: "DELETE", keepalive: !!opts?.keepalive }),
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
    /** 筆記長在哪個領域／子題、被哪些文章用到（筆記詳情） */
    usage: (id: string) => fetchAPI<NoteUsage>(`/api/v1/notes/${id}/usage`),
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
  leiden: {
    /** 知識地圖：領域 → 子題 → 筆記量與文章覆蓋（唯讀，/map 頁用） */
    map: () => fetchAPI<KnowledgeMap>("/api/v1/leiden/map"),
    /** 每篇草稿屬於哪些領域（meta.note_ids 對當前地圖投票；跨領域草稿掛多個領域） */
    draftDomains: () => fetchAPI<DraftDomains>("/api/v1/leiden/draft-domains"),
    /** 一個子題的筆記與文章（長出頁子題抽屜）。用「領域編號＋子題名」定址，名稱對不到才用子題編號 */
    subtopic: (domain: number, name?: string, sub?: number) => {
      const q = new URLSearchParams({ domain: String(domain) });
      if (name) q.set("name", name);
      if (sub !== undefined) q.set("sub", String(sub));
      return fetchAPI<SubtopicDetail>(`/api/v1/leiden/subtopic?${q}`);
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
    /** 從新的 Leiden 領域/子題生成文章（背景執行，預設一次 1 篇最成熟的子題） */
    generateLeiden: (limit: number | null = 1) =>
      fetchAPI<{ queued: number; eligible_pairs: number; already_done: number; min_notes: number }>(
        "/api/v1/drafts/generate-leiden",
        { method: "POST", body: JSON.stringify({ limit }), timeoutMs: 30_000 }
      ),
    /** 每個領域的綜述現況（文章數 / 是否達門檻 / 既有綜述是否過期），唯讀 */
    compilationsStatus: () =>
      fetchAPI<{ items: CompilationStatusItem[]; min_articles: number }>(
        "/api/v1/drafts/compilations/status"
      ),
    /** 生成（或重生）一篇領域綜述；不帶 domain_idx 時自動挑最值得合成的領域 */
    generateCompilation: (domainIdx?: number) =>
      fetchAPI<{ queued: number; domain_idx?: number; domain_name?: string; articles?: number;
                 skipped?: string; reason?: string }>(
        "/api/v1/drafts/generate-compilation",
        { method: "POST", body: JSON.stringify({ domain_idx: domainIdx ?? null }), timeoutMs: 30_000 }
      ),
    /** 「自動生成文章」開關狀態（筆記頁開關用） */
    getAutoGeneration: () =>
      fetchAPI<{ enabled: boolean }>("/api/v1/drafts/auto-generation"),
    setAutoGeneration: (enabled: boolean) =>
      fetchAPI<{ enabled: boolean }>("/api/v1/drafts/auto-generation", {
        method: "POST", body: JSON.stringify({ enabled }),
      }),
    /** 自動生成的即時狀態（筆記頁狀態列輪詢用；唯讀，不觸發生成） */
    getAutoGenerationStatus: () =>
      fetchAPI<{
        enabled: boolean;
        eligible_pairs: number;
        pending: number;
        already_done: number;
        running: boolean;
        last_run_at: string | null;
        next_run_at: string | null;
        generated_session: number;
        /** 現在正在生成的主題名（可能多篇並發；空陣列代表此刻無文章在跑） */
        now_generating: string[];
        /** 上一輪生成的最後一筆錯誤（null＝上輪全部成功）；額度耗盡、逾時等原因會出現在這 */
        last_error: string | null;
        /** 訂閱額度快照（null＝後端啟動後還沒有 LLM 呼叫） */
        usage: {
          status: string | null;
          rate_limit_type: string | null;
          utilization: number | null;
          resets_at: number | null;
          overage_status: string | null;
          captured_at: number;
        } | null;
        /** 額度警戒讓路中：接近上限時自動生成暫停，把額度留給互動工作 */
        usage_paused: boolean;
        poll_seconds: number;
      }>("/api/v1/drafts/auto-generation/status"),
    delete: (id: string) =>
      fetch(`${API_BASE}/api/v1/drafts/${id}`, { method: "DELETE" }),
    /** 匯出草稿的下載 URL（瀏覽器直接下載；使用者自行拖到雲端） */
    exportUrl: (id: string, fmt: "docx" | "md" | "txt" | "html") =>
      `${API_BASE}/api/v1/drafts/${id}/export/${fmt}`,
    related: (id: string) =>
      fetchAPI<{ related: RelatedDraft[] }>(`/api/v1/drafts/${id}/related`),
    /** 用指定風格重寫草稿；strong 會多做一次聲音校對。
     *  入列即回（202）：潤飾在後端背景跑，完成後靠 SSE（style_polish_done /
     *  style_polish_failed）通知，另可用 styleJobStatus 輪詢兜底。 */
    applyStyle: (id: string, styleId: string, mode: "faithful" | "strong" = "faithful") =>
      fetchAPI<{ job_id: string; draft_id: string }>(`/api/v1/drafts/${id}/apply-style`, {
        method: "POST",
        body: JSON.stringify({ style_id: styleId, mode }),
        timeoutMs: 30_000,
      }),
    /** SSE 斷線時的兜底：查背景潤飾 job 狀態 */
    styleJobStatus: (jobId: string) =>
      fetchAPI<{ status: "running" | "done" | "failed"; draft_id: string; style_name: string; mode: string; error: string | null; warnings?: string[] }>(
        `/api/v1/drafts/apply-style/jobs/${jobId}`
      ),
    /** 快速改寫選取的一段文字，回傳純文字結果（前端替換選取範圍） */
    transform: (text: string, action: string) =>
      fetchAPI<{ result: string }>(`/api/v1/drafts/transform`, {
        method: "POST",
        body: JSON.stringify({ text, action }),
        timeoutMs: 90_000,
      }),
    /** 版本歷史：潤飾／編輯／還原前都會存一份快照，可回溯 */
    versions: {
      list: (draftId: string) =>
        fetchAPI<DraftVersionItem[]>(`/api/v1/drafts/${draftId}/versions`),
      get: (draftId: string, versionId: string) =>
        fetchAPI<DraftVersionDetail>(`/api/v1/drafts/${draftId}/versions/${versionId}`),
      /** 還原到指定版本；後端會先把當前內容存成 before_restore 再覆寫，所以還原本身也可再還原 */
      restore: (draftId: string, versionId: string) =>
        fetchAPI<Draft>(`/api/v1/drafts/${draftId}/versions/${versionId}/restore`, {
          method: "POST",
          timeoutMs: 30_000,
        }),
    },
  },
  topicWriting: {
    explore: (body: TopicWritingExploreInput) =>
      fetchAPI<TopicWritingExploreResult>("/api/v1/topic-writing/explore", {
        method: "POST", body: JSON.stringify(body), timeoutMs: 180_000,
      }),
    // 入列即回（背景生成 + SSE 通知），不再讓 HTTP 請求等整篇文章寫完
    generate: (body: TopicWritingGenerateInput) =>
      fetchAPI<TopicWritingGenerateResult>("/api/v1/topic-writing/generate", {
        method: "POST", body: JSON.stringify(body), timeoutMs: 30_000,
      }),
    jobStatus: (jobId: string) =>
      fetchAPI<TopicWritingJobStatus>(`/api/v1/topic-writing/jobs/${jobId}`, {
        timeoutMs: 15_000,
      }),
  },
  writingStyles: {
    list: () => fetchAPI<WritingStyle[]>("/api/v1/writing-styles"),
    get: (id: string) => fetchAPI<WritingStyle>(`/api/v1/writing-styles/${id}`),
    create: (body: { name?: string | null; sample_text?: string | null }) =>
      fetchAPI<WritingStyle>("/api/v1/writing-styles", { method: "POST", body: JSON.stringify(body) }),
    update: (id: string, body: { name?: string | null; sample_text?: string | null; user_rules?: string[] }) =>
      fetchAPI<WritingStyle>(`/api/v1/writing-styles/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    addSample: (id: string, text: string) =>
      fetchAPI<WritingStyle>(`/api/v1/writing-styles/${id}/samples`, { method: "POST", body: JSON.stringify({ text }) }),
    /** 讀當前樣本萃取風格畫像＋算進度。
     *  入列即回（202）：訓練一次要跑 2–3 分鐘，在後端背景跑，完成後靠 SSE
     *  （style_train_done / style_train_failed）通知，另可用 trainJobStatus 輪詢兜底。 */
    train: (id: string) =>
      fetchAPI<{ job_id: string; style_id: string }>(`/api/v1/writing-styles/${id}/train`, {
        method: "POST",
        timeoutMs: 30_000,
      }),
    /** SSE 斷線時的兜底：查背景訓練 job 狀態 */
    trainJobStatus: (jobId: string) =>
      fetchAPI<{ status: "running" | "done" | "failed"; style_id: string; readiness: number | null; error: string | null }>(
        `/api/v1/writing-styles/train/jobs/${jobId}`
      ),
    delete: (id: string) =>
      fetch(`${API_BASE}/api/v1/writing-styles/${id}`, { method: "DELETE" }),
  },
  books: {
    /** 可編書的領域（已命名且文章數達門檻的 Leiden 領域） */
    domains: () => fetchAPI<BookDomainOption[]>("/api/v1/books/domains"),
    list: () => fetchAPI<BookListItem[]>("/api/v1/books"),
    get: (id: string) => fetchAPI<Book>(`/api/v1/books/${id}`),
    /** 開一本書：入列即回（202），架構師在背景編目錄，SSE book_outline_done/failed 通知 */
    create: (domainIdx: number) =>
      fetchAPI<{ job_id: string; book_id: string }>("/api/v1/books", {
        method: "POST",
        body: JSON.stringify({ domain_idx: domainIdx }),
        timeoutMs: 30_000,
      }),
    update: (id: string, body: { title?: string; thesis?: string; reader?: string }) =>
      fetchAPI<Book>(`/api/v1/books/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
    delete: (id: string) => fetch(`${API_BASE}/api/v1/books/${id}`, { method: "DELETE" }),
    addChapter: (id: string, title: string, goal?: string, kind: "normal" | "synthesis" = "normal") =>
      fetchAPI<Book>(`/api/v1/books/${id}/chapters`, {
        method: "POST", body: JSON.stringify({ title, goal, kind }),
      }),
    /** 一鍵全生成：沒內容的章依序生成（已生成的跳過、統整章壓最後）。
     *  入列即回（202）：每章完成推 book_chapter_done，整批完成推 book_write_all_done */
    writeAll: (id: string) =>
      fetchAPI<{ job_id: string; book_id: string; total: number }>(`/api/v1/books/${id}/write-all`, {
        method: "POST",
        timeoutMs: 30_000,
      }),
    updateChapter: (
      id: string, chapterId: string,
      body: { title?: string; goal?: string; gap?: string; content?: string; article_ids?: string[] },
    ) =>
      fetchAPI<Book>(`/api/v1/books/${id}/chapters/${chapterId}`, {
        method: "PATCH", body: JSON.stringify(body),
      }),
    deleteChapter: (id: string, chapterId: string) =>
      fetchAPI<Book>(`/api/v1/books/${id}/chapters/${chapterId}`, { method: "DELETE" }),
    reorderChapters: (id: string, chapterIds: string[]) =>
      fetchAPI<Book>(`/api/v1/books/${id}/chapters/reorder`, {
        method: "POST", body: JSON.stringify({ chapter_ids: chapterIds }),
      }),
    /** 重編目錄（再抽一次籤）：清掉現有章節重跑架構師；SSE book_outline_done/failed 通知 */
    regenerateOutline: (id: string) =>
      fetchAPI<{ job_id: string; book_id: string }>(`/api/v1/books/${id}/regenerate-outline`, {
        method: "POST",
        timeoutMs: 30_000,
      }),
    /** 生成一章：入列即回（202），SSE book_chapter_done/failed 通知 */
    generateChapter: (id: string, chapterId: string) =>
      fetchAPI<{ job_id: string; book_id: string; chapter_id: string }>(
        `/api/v1/books/${id}/chapters/${chapterId}/generate`,
        { method: "POST", timeoutMs: 30_000 },
      ),
    /** SSE 斷線時的兜底：查背景 job 狀態 */
    jobStatus: (jobId: string) =>
      fetchAPI<{ status: "running" | "done" | "failed"; kind: string; book_id: string; chapter_id: string | null; error: string | null }>(
        `/api/v1/books/jobs/${jobId}`
      ),
    /** 整本書匯出 markdown 的下載 URL */
    exportUrl: (id: string) => `${API_BASE}/api/v1/books/${id}/export/md`,
  },
  settings: {
    /** 讀後端設定（給需要顯示實際模型的頁面用，如聊天頁 footer；主題寫作頁用字數帶估篇幅） */
    get: () =>
      fetchAPI<{
        chat_model?: string;
        ai_mode?: string;
        api_model?: string;
        draft_word_target_min?: number;
        draft_word_target_max?: number;
        ui_theme?: "system" | "light" | "dark";
        coach_seen?: string[];
      }>("/api/v1/settings"),
    /** 看過的引導代號，整份覆寫（單欄更新，不動別的設定）。存後端的理由同色調 */
    setCoachSeen: (coach_seen: string[]) =>
      fetchAPI<{ coach_seen: string[] }>("/api/v1/settings", { method: "POST", body: JSON.stringify({ coach_seen }) }),
    /** 色調單欄更新：後端 payload 其他欄位都是「沒送就不動」，只送這一欄不會洗掉別的設定 */
    setTheme: (ui_theme: "system" | "light" | "dark") =>
      fetchAPI<{ ui_theme: string }>("/api/v1/settings", { method: "POST", body: JSON.stringify({ ui_theme }) }),
  },
  embedding: {
    get: () => fetchAPI<EmbeddingStatus>("/api/v1/embedding"),
    /** 開始或續傳下載本機模型 */
    download: () => fetchAPI<EmbeddingStatus>("/api/v1/embedding/download", { method: "POST" }),
    cancelDownload: () => fetchAPI<EmbeddingStatus>("/api/v1/embedding/download/cancel", { method: "POST" }),
    /** 庫裡有向量時在背景重算，全部算好才換過去；失敗後再送同一個 target 會接續 */
    switchTo: (target: EmbeddingProvider) =>
      fetchAPI<EmbeddingStatus>("/api/v1/embedding/switch", { method: "POST", body: JSON.stringify({ target }) }),
    cancelSwitch: () => fetchAPI<EmbeddingStatus>("/api/v1/embedding/switch/cancel", { method: "POST" }),
  },
  /** 同步資料夾（多台電腦輪流用）。寫出、載入都是整庫操作，不能套一般 30 秒逾時 */
  sync: {
    get: () => fetchAPI<SyncStatus>("/api/v1/sync"),
    providers: () => fetchAPI<{ key: string; name: string; path: string }[]>("/api/v1/sync/providers"),
    /** 開系統的選資料夾視窗，等使用者選完；取消是 null */
    pickFolder: () => fetchAPI<{ path: string | null }>("/api/v1/sync/pick-folder", { method: "POST", timeoutMs: SYNC_TIMEOUT_MS }),
    enable: (folder: string) =>
      fetchAPI<SyncStatus>("/api/v1/sync/enable", { method: "POST", body: JSON.stringify({ folder }), timeoutMs: SYNC_TIMEOUT_MS }),
    disable: () => fetchAPI<SyncStatus>("/api/v1/sync/disable", { method: "POST", timeoutMs: SYNC_TIMEOUT_MS }),
    now: () => fetchAPI<SyncStatus>("/api/v1/sync/now", { method: "POST", timeoutMs: SYNC_TIMEOUT_MS }),
    resolve: (action: "load" | "keep_local", remote_id: string) =>
      fetchAPI<SyncStatus>("/api/v1/sync/resolve", { method: "POST", body: JSON.stringify({ action, remote_id }), timeoutMs: SYNC_TIMEOUT_MS }),
    dismiss: () => fetchAPI<SyncStatus>("/api/v1/sync/dismiss", { method: "POST" }),
  },
  chat: {
    /** 問問的對話歷史（存後端 SQLite；桌面版 localStorage 跟埠走，不能當儲存處） */
    listConversations: () => fetchAPI<ChatConversationRecord[]>("/api/v1/chat/conversations"),
    // keepalive：離開頁面時補存用；瀏覽器限制 keepalive 本文約 64KB，太大就退回一般請求
    saveConversation: (
      id: string,
      body: { title: string; messages: ChatConversationRecord["messages"]; updated_at: string },
      opts?: { keepalive?: boolean },
    ) => {
      const payload = JSON.stringify(body);
      return fetch(`${API_BASE}/api/v1/chat/conversations/${id}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: payload,
        keepalive: !!opts?.keepalive && payload.length < 15_000, // 中文一字 3 bytes，抓保守一點
      });
    },
    deleteConversation: (id: string) =>
      fetch(`${API_BASE}/api/v1/chat/conversations/${id}`, { method: "DELETE" }),
  },
  search: {
    query: (q: string) => fetchAPI<Note[]>(`/api/v1/search?q=${encodeURIComponent(q)}`),
  },
  tags: {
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

export type ChatConversationRecord = {
  id: string;
  title: string;
  messages: {
    role: "user" | "assistant";
    content: string;
    referencedNotes?: { id: string; title: string | null }[];
    error?: boolean;
  }[];
  updated_at: string;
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
  status: "pending" | "processing" | "linking_pending" | "ready" | "error" | "junk" | "duplicate";
  /** 失敗狀態時後端寫入的錯誤說明 */
  error_message?: string | null;
  /** status=duplicate 時指向留下的那篇（近重複合併） */
  duplicate_of?: string | null;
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

export type TopicWritingNote = {
  id: string;
  title: string;
  summary: string;
  preview: string;
  similarity: number;
  matched_queries: number;
};

export type TopicWritingAngle = {
  id: string;
  title: string;
  thesis: string;
  rationale: string;
  note_ids: string[];
  gaps: string[];
};

export type TopicWritingExploreInput = { topic: string; source_text?: string };

export type TopicWritingExploreResult = {
  queries: string[];
  notes: TopicWritingNote[];
  angles: TopicWritingAngle[];
};

export type TopicWritingGenerateInput = TopicWritingExploreInput & {
  angle_title: string;
  angle_thesis: string;
  note_ids: string[];
  instructions?: string;
};

export type TopicWritingGenerateResult = {
  job_id: string;
  note_count: number;
};

export type TopicWritingJobStatus = {
  status: "running" | "done" | "failed";
  label: string;
  draft_id: string | null;
  title: string | null;
  error: string | null;
  created_at: string;
};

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

export type NoteUsage = {
  domain: { idx: number; name: string } | null;
  subtopic: { idx: number; name: string } | null;
  drafts: { id: string; title: string; draft_type: string; created_at: string }[];
};

export type NoteConnection = {
  note: Note;
  connection_type: string;
  strength: number;
  explanation: string;
};

export type DraftType = "article" | "gap" | "contradiction" | "insight" | "compilation";

/** 領域綜述現況（GET /drafts/compilations/status） */
export type CompilationStatusItem = {
  domain_idx: number;
  domain_name: string;
  article_count: number;
  eligible: boolean;
  compilation_draft_id: string | null;
  is_stale: boolean;
};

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
  /** 生成溯源（Leiden 去重指紋 / compilation 來源文章），一般 UI 用不到 */
  meta?: Record<string, unknown> | null;
  /** 只有 compilation 會填：來源子題文章已變（新增/重生/刪除）→ 可重新生成 */
  is_stale?: boolean | null;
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

// ─── 知識地圖（GET /leiden/map）────────────────────────────
export type MapSubtopic = {
  idx: number;
  name: string;
  total: number;
  covered: number;
  /** 是否達生成門檻（≥ min_notes 則） */
  eligible: boolean;
};

export type MapDomain = {
  idx: number;
  name: string;
  total: number;
  covered: number;
  subs: MapSubtopic[];
};

export type KnowledgeMap = {
  /** 地圖上次重新分組的時間（UTC；舊資料沒時區標記，用 parseUTC 讀） */
  generated_at: string;
  min_notes: number;
  notes_total: number;
  covered_total: number;
  /** ready 但還沒進地圖的筆記數（啟動/每週維護會自動收編） */
  unassigned_ready: number;
  domains: MapDomain[];
};

// ─── 子題抽屜（GET /leiden/subtopic）──────────────────────
export type SubtopicDetail = {
  /** false＝地圖重建後對不到這個子題了 */
  found: boolean;
  domain: { idx: number; name: string };
  name: string;
  subtopic_idxs?: number[];
  min_notes: number;
  total: number;
  /** 還沒寫進文章的筆記數（跟生成條件同一把尺） */
  uncovered: number;
  /** 還沒寫進文章的排前面，其次新到舊 */
  notes: { id: string; title: string | null; excerpt: string; created_at: string; covered: boolean }[];
  /** 用到這個子題至少 2 則筆記的文章，用得多的排前面 */
  drafts: { id: string; title: string | null; draft_type: string; status: string; created_at: string; notes_used: number }[];
};

// ─── 草稿領域歸戶（GET /leiden/draft-domains）──────────────
export type DraftDomains = {
  /** 有草稿的領域清單（依草稿數 desc） */
  domains: { idx: number; name: string; drafts: number }[];
  /** draft_id → 所屬領域 idx 清單；歸不了戶的老草稿不在其中 */
  assignments: Record<string, number[]>;
};

/** 版本快照類型：AI 生成 / 手動編輯 / 風格潤飾前 / 還原前 */
export type DraftVersionType =
  | "ai_generated"
  | "user_edit"
  | "before_style_polish"
  | "before_restore";

export type DraftVersionItem = {
  id: string;
  title: string | null;
  version_type: string;
  /** 該快照關聯的動作補充：潤飾前快照存套用的風格名，舊資料為 null */
  label: string | null;
  created_at: string;
};

export type DraftVersionDetail = DraftVersionItem & { content: string | null };

/** Claude 從樣本萃取出的結構化風格畫像 */
export type StyleProfile = {
  tone?: string;
  sentence_style?: string;
  reasoning_cadence?: string;
  vocabulary?: string[];
  punctuation_habits?: string;
  opening_habits?: string;
  ending_habits?: string;
  signature_moves?: string[];
  person_and_stance?: string;
  unlike_author?: string[];
  verbatim_anchors?: string[];
  confidence?: number;
  missing?: string;
};

export type WritingStyle = {
  id: string;
  name: string | null;
  sample_text: string | null;
  sample_char_count: number;
  style_profile: StyleProfile | null;
  /** 使用者明訂的固定規則（獨立於畫像，重新訓練不會被洗掉） */
  user_rules: string[] | null;
  /** 綜合進度 0–100 */
  readiness: number;
  /** Claude 對「還缺什麼」的一句話 */
  readiness_note: string | null;
  status: "draft" | "ready";
  created_at: string;
  updated_at: string;
};

export type BookDomainOption = {
  domain_idx: number;
  name: string;
  article_count: number;
  /** 這個領域已編過幾本書；> 0 時前端標「已編過」並在點擊時要求確認 */
  book_count: number;
  /** 已編過時，最近一本的書名 */
  book_title: string | null;
};

export type BookListItem = {
  id: string;
  title: string | null;
  domain_name: string | null;
  status: string;
  chapter_count: number;
  ready_count: number;
  updated_at: string;
};

export type BookChapterItem = {
  id: string;
  position: number;
  /** normal＝一般章；synthesis＝全書統整章（吃其他章骨架，不配文章） */
  kind: "normal" | "synthesis";
  title: string | null;
  goal: string | null;
  article_ids: string[];
  /** 配給這章的文章 [{id, title}] */
  articles: { id: string; title: string }[];
  /** 架構師標的素材缺口；有值代表這章還沒素材 */
  gap: string | null;
  content: string | null;
  status: "pending" | "generating" | "ready" | "error";
  last_error: string | null;
  updated_at: string;
};

export type Book = {
  id: string;
  title: string | null;
  thesis: string | null;
  reader: string | null;
  domain_idx: number | null;
  domain_name: string | null;
  status: "outline_generating" | "ready" | "error";
  last_error: string | null;
  meta: { titles?: string[]; unused?: { draft_id: string; title: string; why: string }[] } | null;
  created_at: string;
  updated_at: string;
  chapters: BookChapterItem[];
};

export type RelatedDraft = {
  id: string;
  title: string | null;
  cluster_label: string;
  similarity: number;
  updated_at: string;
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
