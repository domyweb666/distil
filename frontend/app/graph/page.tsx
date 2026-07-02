"use client";

import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api, type GraphNode, type GraphEdge, type Note, type DraftListItem, type DraftPrerequisiteEdge, type BlastRadius } from "@/lib/api";
import { NoteDetailModal } from "@/components/notes/NoteDetailModal";

// ─── colour palette for clusters ──────────────────────────────────────────────
const PALETTE = [
  "#6366f1", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6",
  "#ec4899", "#14b8a6", "#f97316", "#84cc16", "#06b6d4",
  "#a78bfa", "#fb7185", "#34d399", "#fbbf24", "#60a5fa",
];

function clusterColor(clusterId: string | null, clusterIndex: Map<string, number>): string {
  if (!clusterId) return "#94a3b8"; // slate-400 for unclustered
  const idx = clusterIndex.get(clusterId) ?? 0;
  return PALETTE[idx % PALETTE.length];
}

// ─── Force simulation (no external deps) ──────────────────────────────────────

interface SimNode {
  id: string;
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  data: GraphNode;
}

interface SimEdge {
  source: SimNode;
  target: SimNode;
  data: GraphEdge;
}

function buildSimulation(
  nodes: GraphNode[],
  edges: GraphEdge[],
  width: number,
  height: number,
): { simNodes: SimNode[]; simEdges: SimEdge[] } {
  const simNodes: SimNode[] = nodes.map((n) => ({
    id: n.id,
    x: width / 2 + (Math.random() - 0.5) * Math.min(width, height) * 0.6,
    y: height / 2 + (Math.random() - 0.5) * Math.min(width, height) * 0.6,
    vx: 0,
    vy: 0,
    radius: Math.max(5, Math.min(22, 5 + Math.sqrt(Math.max(0, n.degree)) * 3)),
    data: n,
  }));

  const nodeMap = new Map(simNodes.map((n) => [n.id, n]));
  const simEdges: SimEdge[] = edges
    .map((e) => {
      const source = nodeMap.get(e.source);
      const target = nodeMap.get(e.target);
      if (!source || !target) return null;
      return { source, target, data: e };
    })
    .filter(Boolean) as SimEdge[];

  return { simNodes, simEdges };
}

function tickSimulation(
  simNodes: SimNode[],
  simEdges: SimEdge[],
  width: number,
  height: number,
  alpha: number,
) {
  const REPEL = 800;
  const ATTRACT = 0.04;
  const CENTER = 0.02;
  const DAMPING = 0.7;
  const cx = width / 2;
  const cy = height / 2;

  // Repulsion between all node pairs
  for (let i = 0; i < simNodes.length; i++) {
    for (let j = i + 1; j < simNodes.length; j++) {
      const a = simNodes[i];
      const b = simNodes[j];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist2 = dx * dx + dy * dy + 1;
      const dist = Math.sqrt(dist2);
      const force = (REPEL / dist2) * alpha;
      const nx = (dx / dist) * force;
      const ny = (dy / dist) * force;
      a.vx -= nx;
      a.vy -= ny;
      b.vx += nx;
      b.vy += ny;
    }
  }

  // Attraction along edges
  for (const edge of simEdges) {
    const dx = edge.target.x - edge.source.x;
    const dy = edge.target.y - edge.source.y;
    const dist = Math.sqrt(dx * dx + dy * dy) + 1;
    const idealLen = 80 + (1 - edge.data.strength) * 120;
    const diff = (dist - idealLen) / dist * ATTRACT * alpha;
    edge.source.vx += dx * diff;
    edge.source.vy += dy * diff;
    edge.target.vx -= dx * diff;
    edge.target.vy -= dy * diff;
  }

  // Centering force
  for (const n of simNodes) {
    n.vx += (cx - n.x) * CENTER * alpha;
    n.vy += (cy - n.y) * CENTER * alpha;
    n.vx *= DAMPING;
    n.vy *= DAMPING;
    n.x += n.vx;
    n.y += n.vy;
    // Keep within bounds
    n.x = Math.max(n.radius + 8, Math.min(width - n.radius - 8, n.x));
    n.y = Math.max(n.radius + 8, Math.min(height - n.radius - 8, n.y));
  }
}

// ─── Connection type label ─────────────────────────────────────────────────────
const TYPE_LABEL: Record<string, string> = {
  semantic: "語意", conceptual: "概念", causal: "因果",
  contrasting: "對比", analogical: "類比", keyword: "關鍵字",
};

const DRAFT_STATUS_LABEL: Record<string, string> = {
  pending: "待生成", generated: "已生成", user_editing: "編輯中",
  published: "已發布", archived: "已封存",
};

// ─── Graph canvas ──────────────────────────────────────────────────────────────

function GraphCanvas({
  nodes,
  edges,
  clusterIndex,
  onNodeClick,
  onNodeContextMenu,
  directed = false,
}: {
  nodes: GraphNode[];
  edges: GraphEdge[];
  clusterIndex: Map<string, number>;
  onNodeClick: (node: GraphNode) => void;
  onNodeContextMenu?: (node: GraphNode, clientX: number, clientY: number) => void;
  directed?: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const simRef = useRef<{ nodes: SimNode[]; edges: SimEdge[] } | null>(null);
  const animRef = useRef<number>(0);
  const alphaRef = useRef(1);
  const hoveredRef = useRef<SimNode | null>(null);
  const isDraggingRef = useRef(false);
  const dragNodeRef = useRef<SimNode | null>(null);
  const [hovered, setHovered] = useState<SimNode | null>(null);

  // ── Camera (zoom / pan) ──
  const scaleRef = useRef(1);
  const offsetRef = useRef({ x: 0, y: 0 });
  const isPanningRef = useRef(false);
  const panStartRef = useRef({ sx: 0, sy: 0, ox: 0, oy: 0 });

  const toWorld = useCallback((sx: number, sy: number) => ({
    x: (sx - offsetRef.current.x) / scaleRef.current,
    y: (sy - offsetRef.current.y) / scaleRef.current,
  }), []);

  const zoomAround = useCallback((sx: number, sy: number, factor: number) => {
    const old = scaleRef.current;
    const next = Math.max(0.2, Math.min(5, old * factor));
    if (next === old) return;
    // 讓游標所指的世界座標縮放後仍停在游標下
    offsetRef.current = {
      x: sx - ((sx - offsetRef.current.x) / old) * next,
      y: sy - ((sy - offsetRef.current.y) / old) * next,
    };
    scaleRef.current = next;
  }, []);

  const getCanvasSize = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return { w: 800, h: 600 };
    return { w: canvas.offsetWidth, h: canvas.offsetHeight };
  }, []);

  // Initialize simulation
  useEffect(() => {
    const { w, h } = getCanvasSize();
    const { simNodes, simEdges } = buildSimulation(nodes, edges, w, h);
    simRef.current = { nodes: simNodes, edges: simEdges };
    alphaRef.current = 1;
  }, [nodes, edges, getCanvasSize]);

  // Draw loop
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    // Set DPR
    const dpr = window.devicePixelRatio || 1;
    const resize = () => {
      canvas.width = canvas.offsetWidth * dpr;
      canvas.height = canvas.offsetHeight * dpr;
      // 變換每幀於 draw() 內設定（含相機縮放/平移），這裡不預先 scale
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    let frame = 0;
    const draw = () => {
      const w = canvas.offsetWidth;
      const h = canvas.offsetHeight;
      const sim = simRef.current;
      if (!sim) { animRef.current = requestAnimationFrame(draw); return; }

      // Run simulation ticks
      if (alphaRef.current > 0.01 && !isDraggingRef.current) {
        for (let i = 0; i < 3; i++) {
          tickSimulation(sim.nodes, sim.edges, w, h, alphaRef.current);
        }
        alphaRef.current *= 0.99;
      }

      // 清畫面（identity）後，套用相機變換（dpr × 縮放，加平移）
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const sc = scaleRef.current;
      const off = offsetRef.current;
      ctx.setTransform(dpr * sc, 0, 0, dpr * sc, off.x * dpr, off.y * dpr);

      // Draw edges
      for (const e of sim.edges) {
        const alpha = Math.max(0.1, e.data.strength * 0.6);
        const strokeColor = `rgba(148, 163, 184, ${alpha})`;
        const lw = Math.max(0.5, e.data.strength * 2.5);
        ctx.beginPath();
        ctx.moveTo(e.source.x, e.source.y);
        ctx.lineTo(e.target.x, e.target.y);
        ctx.strokeStyle = strokeColor;
        ctx.lineWidth = lw;
        ctx.stroke();

        // Draw arrowhead for directed edges
        if (directed) {
          const dx = e.target.x - e.source.x;
          const dy = e.target.y - e.source.y;
          const dist = Math.sqrt(dx * dx + dy * dy) || 1;
          const ux = dx / dist;
          const uy = dy / dist;
          const arrowTip = {
            x: e.target.x - ux * (e.target.radius + 4),
            y: e.target.y - uy * (e.target.radius + 4),
          };
          const arrowLen = 10;
          const arrowAngle = 0.45;
          ctx.beginPath();
          ctx.moveTo(arrowTip.x, arrowTip.y);
          ctx.lineTo(
            arrowTip.x - arrowLen * Math.cos(Math.atan2(uy, ux) - arrowAngle),
            arrowTip.y - arrowLen * Math.sin(Math.atan2(uy, ux) - arrowAngle),
          );
          ctx.lineTo(
            arrowTip.x - arrowLen * Math.cos(Math.atan2(uy, ux) + arrowAngle),
            arrowTip.y - arrowLen * Math.sin(Math.atan2(uy, ux) + arrowAngle),
          );
          ctx.closePath();
          ctx.fillStyle = strokeColor;
          ctx.fill();
        }
      }

      // Draw nodes
      for (const n of sim.nodes) {
        const color = clusterColor(n.data.cluster_id, clusterIndex);
        const isHovered = hoveredRef.current?.id === n.id;

        // Glow for hovered
        if (isHovered) {
          ctx.beginPath();
          ctx.arc(n.x, n.y, n.radius + 5, 0, Math.PI * 2);
          ctx.fillStyle = color + "33";
          ctx.fill();
        }

        ctx.beginPath();
        ctx.arc(n.x, n.y, n.radius, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
        ctx.strokeStyle = isHovered ? "#ffffff" : "rgba(255,255,255,0.3)";
        ctx.lineWidth = isHovered ? 2 : 1;
        ctx.stroke();
      }

      // Hover 標籤畫在最上層（所有球之後），避免被後畫的球蓋住
      const hn = hoveredRef.current;
      if (hn) {
        const label = hn.data.title.slice(0, 20) + (hn.data.title.length > 20 ? "…" : "");
        ctx.font = `bold 11px "Noto Sans TC", sans-serif`;
        const tw = ctx.measureText(label).width;
        const lx = hn.x + hn.radius + 4;
        const ly = hn.y + 4;
        ctx.fillStyle = "rgba(15, 23, 42, 0.92)";
        ctx.fillRect(lx - 2, ly - 11, tw + 4, 14);
        ctx.fillStyle = "#f8fafc";
        ctx.fillText(label, lx, ly);
      }

      animRef.current = requestAnimationFrame(draw);
      frame++;
    };

    draw();
    return () => {
      cancelAnimationFrame(animRef.current);
      ro.disconnect();
    };
  }, [clusterIndex]);

  // 滾輪縮放（非被動監聽，才能 preventDefault 擋掉頁面捲動）
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const rect = canvas.getBoundingClientRect();
      const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
      zoomAround(e.clientX - rect.left, e.clientY - rect.top, factor);
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [zoomAround]);

  const findNodeAt = useCallback((x: number, y: number): SimNode | null => {
    const sim = simRef.current;
    if (!sim) return null;
    for (let i = sim.nodes.length - 1; i >= 0; i--) {
      const n = sim.nodes[i];
      const dx = n.x - x;
      const dy = n.y - y;
      if (dx * dx + dy * dy <= (n.radius + 4) ** 2) return n;
    }
    return null;
  }, []);

  const getPos = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current!.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  };

  const zoomByButton = (factor: number) => {
    const c = canvasRef.current;
    if (!c) return;
    zoomAround(c.offsetWidth / 2, c.offsetHeight / 2, factor);
  };
  const resetView = () => {
    scaleRef.current = 1;
    offsetRef.current = { x: 0, y: 0 };
    alphaRef.current = Math.max(alphaRef.current, 0.3);
  };

  return (
    <>
    <canvas
      ref={canvasRef}
      className="w-full h-full"
      style={{ cursor: isPanningRef.current ? "grabbing" : hovered ? "pointer" : "grab" }}
      onMouseMove={(e) => {
        const s = getPos(e);
        if (isPanningRef.current) {
          offsetRef.current = {
            x: panStartRef.current.ox + (s.x - panStartRef.current.sx),
            y: panStartRef.current.oy + (s.y - panStartRef.current.sy),
          };
          return;
        }
        const { x, y } = toWorld(s.x, s.y);
        if (dragNodeRef.current) {
          dragNodeRef.current.x = x;
          dragNodeRef.current.y = y;
          dragNodeRef.current.vx = 0;
          dragNodeRef.current.vy = 0;
          alphaRef.current = Math.max(alphaRef.current, 0.3);
          return;
        }
        const node = findNodeAt(x, y);
        hoveredRef.current = node;
        setHovered(node);
      }}
      onMouseDown={(e) => {
        const s = getPos(e);
        const { x, y } = toWorld(s.x, s.y);
        const node = findNodeAt(x, y);
        if (node) {
          isDraggingRef.current = true;
          dragNodeRef.current = node;
        } else {
          // 空白處按下 → 平移畫布
          isPanningRef.current = true;
          panStartRef.current = { sx: s.x, sy: s.y, ox: offsetRef.current.x, oy: offsetRef.current.y };
        }
      }}
      onMouseUp={(e) => {
        const wasDragging = isDraggingRef.current;
        const wasPanning = isPanningRef.current;
        isDraggingRef.current = false;
        dragNodeRef.current = null;
        isPanningRef.current = false;
        if (!wasDragging && !wasPanning) {
          const s = getPos(e);
          const { x, y } = toWorld(s.x, s.y);
          const node = findNodeAt(x, y);
          if (node) onNodeClick(node.data);
        }
      }}
      onMouseLeave={() => {
        hoveredRef.current = null;
        setHovered(null);
        isDraggingRef.current = false;
        dragNodeRef.current = null;
        isPanningRef.current = false;
      }}
      onContextMenu={(e) => {
        const s = getPos(e);
        const { x, y } = toWorld(s.x, s.y);
        const node = findNodeAt(x, y);
        if (node && onNodeContextMenu) {
          e.preventDefault();
          onNodeContextMenu(node.data, e.clientX, e.clientY);
        }
      }}
    />
    {/* 縮放控制 */}
    <div className="absolute top-4 right-4 flex flex-col gap-1">
      {[
        { label: "+", fn: () => zoomByButton(1.25), title: "放大" },
        { label: "−", fn: () => zoomByButton(1 / 1.25), title: "縮小" },
        { label: "⤢", fn: resetView, title: "重置視角" },
      ].map((b) => (
        <button
          key={b.label}
          onClick={b.fn}
          title={b.title}
          className="flex items-center justify-center rounded-lg transition-colors"
          style={{
            width: 32, height: 32, fontSize: 16,
            background: "var(--paper)", border: "1px solid var(--line)", color: "var(--ink-2)",
          }}
        >
          {b.label}
        </button>
      ))}
    </div>
    </>
  );
}

// ─── Main page ─────────────────────────────────────────────────────────────────

export default function GraphPage() {
  const [previewNote, setPreviewNote] = useState<Note | null>(null);
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [filterCluster, setFilterCluster] = useState<string | null>(null);
  const router = useRouter();
  const [mode, setMode] = useState<"notes" | "articles">("notes");
  const [view, setView] = useState<"all" | "orphans" | "hubs">("all");
  const [focusId, setFocusId] = useState<string | null>(null);
  const [ctxMenu, setCtxMenu] = useState<{ node: GraphNode; x: number; y: number } | null>(null);
  const [blastNoteId, setBlastNoteId] = useState<string | null>(null);

  // 影響範圍：一則筆記牽動的叢集與草稿
  const { data: blastData, isLoading: blastLoading } = useQuery<BlastRadius>({
    queryKey: ["graph-blast", blastNoteId],
    queryFn: () => api.graph.blast(blastNoteId!),
    enabled: !!blastNoteId,
    staleTime: 60_000,
  });

  const { data: fullData, isLoading, error } = useQuery({
    queryKey: ["graph-data", view],
    queryFn: () => api.graph.data(300, view),
    staleTime: 60_000,
  });

  // 局部圖譜：聚焦一則筆記 + 直接鄰居
  const { data: localData } = useQuery({
    queryKey: ["graph-local", focusId],
    queryFn: () => api.graph.local(focusId!),
    enabled: !!focusId,
    staleTime: 60_000,
  });

  // notes 模式下聚焦時改用局部資料（局部尚未載入時暫時 fallback 回全圖，避免閃錯誤畫面）
  const data = mode === "notes" && focusId ? (localData ?? fullData) : fullData;
  const focusNode = focusId
    ? (localData?.nodes ?? fullData?.nodes)?.find((n) => n.id === focusId)
    : null;

  // Article graph data
  const { data: articleDrafts } = useQuery({
    queryKey: ["drafts", "article"],
    queryFn: () => api.drafts.listAll("article"),
    staleTime: 60_000,
    enabled: mode === "articles",
  });
  const { data: prereqData } = useQuery({
    queryKey: ["draft-prerequisites"],
    queryFn: () => api.drafts.prerequisites(),
    staleTime: 60_000,
    enabled: mode === "articles",
  });

  // Build article graph nodes/edges
  const articleNodes = useMemo<GraphNode[]>(() => {
    if (!articleDrafts) return [];
    const edges = prereqData?.edges ?? [];
    const degreeMap = new Map<string, number>();
    for (const e of edges) {
      degreeMap.set(e.source_draft_id, (degreeMap.get(e.source_draft_id) ?? 0) + 1);
      degreeMap.set(e.target_draft_id, (degreeMap.get(e.target_draft_id) ?? 0) + 1);
    }
    return articleDrafts.map((d: DraftListItem) => ({
      id: d.id,
      title: d.title ?? "(無標題)",
      summary: "",
      source_type: "article",
      cluster_id: d.cluster_id,
      degree: degreeMap.get(d.id) ?? 1,
    }));
  }, [articleDrafts, prereqData]);

  const articleEdges = useMemo<GraphEdge[]>(() => {
    if (!prereqData) return [];
    return prereqData.edges.map((e: DraftPrerequisiteEdge) => ({
      id: e.id,
      source: e.source_draft_id,
      target: e.target_draft_id,
      type: "prerequisite",
      strength: e.strength,
      explanation: e.reason ?? "",
    }));
  }, [prereqData]);

  // Article clusters (unique cluster_ids for coloring)
  const articleClusters = useMemo(() => {
    const seen = new Map<string, number>();
    let i = 0;
    for (const n of articleNodes) {
      if (n.cluster_id && !seen.has(n.cluster_id)) seen.set(n.cluster_id, i++);
    }
    return seen;
  }, [articleNodes]);

  const clusterIndex = useMemo(() => {
    if (mode === "articles") return articleClusters;
    const map = new Map<string, number>();
    (data?.clusters ?? []).forEach((c, i) => map.set(c.id, i));
    return map;
  }, [data?.clusters, mode, articleClusters]);

  const filteredNodes = useMemo(() => {
    if (mode === "articles") return articleNodes;
    if (!filterCluster) return data?.nodes ?? [];
    return (data?.nodes ?? []).filter((n) => n.cluster_id === filterCluster);
  }, [data?.nodes, filterCluster, mode, articleNodes]);

  const filteredNodeIds = useMemo(() => new Set(filteredNodes.map((n) => n.id)), [filteredNodes]);

  const filteredEdges = useMemo(() => {
    if (mode === "articles") return articleEdges;
    if (!filterCluster) return data?.edges ?? [];
    return (data?.edges ?? []).filter(
      (e) => filteredNodeIds.has(e.source) && filteredNodeIds.has(e.target)
    );
  }, [data?.edges, filterCluster, filteredNodeIds, mode, articleEdges]);

  const openNote = useCallback(async (node: GraphNode) => {
    if (mode === "articles") return; // drafts don't open note modal
    setLoadingId(node.id);
    try {
      const note = await api.notes.get(node.id);
      setPreviewNote(note);
    } catch { /* silently ignore */ }
    finally { setLoadingId(null); }
  }, [mode]);

  // 點節點：notes 模式 → 進入局部圖譜聚焦；articles 模式不處理
  const handleNodeClick = useCallback((node: GraphNode) => {
    if (mode === "articles") return;
    setFocusId(node.id);
  }, [mode]);

  // 右鍵節點 → 開選單
  const handleNodeContextMenu = useCallback((node: GraphNode, x: number, y: number) => {
    setCtxMenu({ node, x, y });
  }, []);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center" style={{ height: "calc(100vh - 80px)" }}>
        <div className="text-center">
          <span className="material-symbols-outlined mb-4 block" style={{ fontSize: 40, color: "var(--ink-4)", animation: "spin 2s linear infinite" }}>hub</span>
          <p style={{ color: "var(--ink-3)", fontSize: 14 }}>載入知識圖譜…</p>
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="flex flex-col items-center justify-center gap-3" style={{ height: "calc(100vh - 80px)" }}>
        <span className="material-symbols-outlined" style={{ fontSize: 36, color: "var(--ink-4)" }}>hub</span>
        <p className="font-mono text-[13px]" style={{ color: "var(--ink-3)" }}>無法載入圖譜資料</p>
        {error && (
          <p className="font-mono text-[11px] max-w-sm text-center" style={{ color: "var(--ink-4)" }}>
            {(error as Error).message}
          </p>
        )}
        <p className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
          請確認後端已啟動（F12 → Console 查看詳細錯誤）
        </p>
      </div>
    );
  }

  const totalNodes = filteredNodes.length;
  const totalEdges = filteredEdges.length;

  if (totalNodes === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-3" style={{ height: "calc(100vh - 80px)" }}>
        <span className="material-symbols-outlined" style={{ fontSize: 36, color: "var(--ink-4)" }}>hub</span>
        <p className="font-mono text-[13px]" style={{ color: "var(--ink-3)" }}>尚無可顯示的筆記</p>
        <p className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
          匯入並分析筆記後，知識圖譜將自動出現
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col" style={{ height: "calc(100vh - 80px)", background: "var(--canvas)" }}>
      {/* Header */}
      <div className="shrink-0 px-6 py-3 hairline-b flex items-center gap-4" style={{ background: "var(--paper)" }}>
        <span className="material-symbols-outlined" style={{ fontSize: 18, color: "var(--accent)" }}>hub</span>
        <h1 className="font-serif font-medium" style={{ fontSize: 17 }}>知識圖譜</h1>
        <div className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
          {totalNodes} {mode === "articles" ? "篇文章" : "則筆記"} · {totalEdges} 條{mode === "articles" ? "前置關係" : "連結"}
        </div>

        {/* Mode toggle */}
        <div className="flex items-center gap-0.5 rounded-full px-0.5 py-0.5" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)" }}>
          {(["notes", "articles"] as const).map((m) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              className="rounded-full px-3 py-1 text-[11px] transition-colors"
              style={{
                background: mode === m ? "var(--ink)" : "transparent",
                color: mode === m ? "var(--paper)" : "var(--ink-3)",
              }}
            >
              {m === "notes" ? "筆記圖" : "文章圖"}
            </button>
          ))}
        </div>

        {/* View toggle — only for notes mode：全部 / 孤島 / 樞紐 */}
        {mode === "notes" && (
          <div className="flex items-center gap-0.5 rounded-full px-0.5 py-0.5" style={{ background: "var(--canvas-dim)", border: "1px solid var(--line-2)" }}>
            {([
              { v: "all", label: "全部", icon: "hub" },
              { v: "orphans", label: "孤島", icon: "scatter_plot" },
              { v: "hubs", label: "樞紐", icon: "star" },
            ] as const).map((o) => (
              <button
                key={o.v}
                onClick={() => { setView(o.v); setFilterCluster(null); }}
                className="flex items-center gap-1 rounded-full px-2.5 py-1 text-[11px] transition-colors"
                style={{
                  background: view === o.v ? "var(--accent)" : "transparent",
                  color: view === o.v ? "#fff" : "var(--ink-3)",
                }}
                title={o.v === "orphans" ? "0 連結的失聯筆記" : o.v === "hubs" ? "連結最多的核心概念" : "最新筆記"}
              >
                <span className="material-symbols-outlined" style={{ fontSize: 13 }}>{o.icon}</span>
                {o.label}
              </button>
            ))}
          </div>
        )}

        <div className="flex-1" />
        {/* Cluster filter — only for notes mode */}
        {mode === "notes" && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <button
              onClick={() => setFilterCluster(null)}
              className={`chip transition-colors ${!filterCluster ? "chip-accent" : ""}`}
              style={{ fontSize: 10 }}
            >
              全部
            </button>
            {data.clusters.map((c, i) => (
              <button
                key={c.id}
                onClick={() => setFilterCluster(filterCluster === c.id ? null : c.id)}
                className="chip transition-colors"
                style={{
                  fontSize: 10,
                  background: filterCluster === c.id
                    ? PALETTE[i % PALETTE.length] + "33"
                    : "var(--canvas-dim)",
                  borderColor: filterCluster === c.id ? PALETTE[i % PALETTE.length] : "var(--line)",
                  color: filterCluster === c.id ? PALETTE[i % PALETTE.length] : "var(--ink-3)",
                }}
              >
                {c.label}
              </button>
            ))}
          </div>
        )}
        {mode === "articles" && (
          <p className="font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>
            節點 = 文章草稿 · 箭頭 = 先備知識方向
          </p>
        )}
      </div>

      {/* Canvas */}
      <div className="flex-1 relative overflow-hidden">
        {/* 局部圖譜聚焦橫幅 */}
        {focusId && (
          <div className="absolute top-3 left-1/2 -translate-x-1/2 z-10 flex items-center gap-2 px-3 py-1.5 rounded-full"
            style={{ background: "var(--paper)", border: "1px solid var(--line)", boxShadow: "0 2px 8px rgba(0,0,0,0.08)" }}>
            <span className="material-symbols-outlined" style={{ fontSize: 14, color: "var(--accent)" }}>my_location</span>
            <span className="text-[12px] font-medium" style={{ color: "var(--ink)" }}>
              局部圖譜：{(focusNode?.title ?? "").slice(0, 18) || "此筆記"}
            </span>
            <span className="font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>
              {Math.max(0, totalNodes - 1)} 個鄰居
            </span>
            {focusNode && (
              <button onClick={() => openNote(focusNode)}
                className="text-[11px] rounded-full px-2 py-0.5"
                style={{ background: "var(--accent)", color: "#fff" }}>
                開啟筆記
              </button>
            )}
            <button onClick={() => setFocusId(null)}
              className="text-[11px] rounded-full px-2 py-0.5"
              style={{ background: "var(--canvas-dim)", border: "1px solid var(--line)", color: "var(--ink-2)" }}>
              ← 返回全圖
            </button>
          </div>
        )}
        {totalNodes === 0 ? (
          <div className="absolute inset-0 flex flex-col items-center justify-center text-center p-12">
            <span className="material-symbols-outlined mb-4" style={{ fontSize: 48, color: "var(--ink-4)" }}>hub</span>
            <h2 className="font-serif font-medium mb-2" style={{ fontSize: 22 }}>
              {mode === "articles" ? "尚無文章前置知識圖" : "圖譜還是空的"}
            </h2>
            <p className="text-[14px]" style={{ color: "var(--ink-3)", maxWidth: 320 }}>
              {mode === "articles"
                ? "在叢集頁點選領域 → 「分析前置知識」，AI 會建立文章間的先備關係。"
                : "目前沒有已分析且建立連結的筆記。新增筆記後，AI 會自動找出語意連結。"}
            </p>
          </div>
        ) : (
          <GraphCanvas
            nodes={filteredNodes}
            edges={filteredEdges}
            clusterIndex={clusterIndex}
            onNodeClick={handleNodeClick}
            onNodeContextMenu={handleNodeContextMenu}
            directed={mode === "articles"}
          />
        )}

        {/* Loading overlay for node click */}
        {loadingId && (
          <div className="absolute bottom-4 right-4 flex items-center gap-2 px-3 py-2 rounded-xl text-[12px]"
            style={{ background: "var(--paper)", border: "1px solid var(--line)", color: "var(--ink-3)" }}>
            <span className="material-symbols-outlined" style={{ fontSize: 14 }}>hourglass_empty</span>
            載入筆記…
          </div>
        )}

        {/* Legend */}
        <div className="absolute bottom-4 left-4 flex flex-col gap-1.5 text-[11px]"
          style={{ color: "var(--ink-4)" }}>
          <div className="flex items-center gap-1.5">
            <div className="w-3 h-3 rounded-full" style={{ background: "#94a3b8" }} />
            未分組
          </div>
          <div className="flex items-center gap-1.5">
            <div className="w-3 h-0.5 rounded-full" style={{ background: "rgba(148,163,184,0.8)" }} />
            連結強度
          </div>
          <div className="text-[10px]" style={{ color: "var(--ink-4)" }}>
            {focusId ? "點鄰居可再聚焦 · 滾輪縮放 · 拖曳平移" : "點節點看局部圖 · 滾輪縮放 · 拖曳平移"}
          </div>
        </div>
      </div>

      {/* 右鍵選單 */}
      {ctxMenu && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setCtxMenu(null)} onContextMenu={(e) => { e.preventDefault(); setCtxMenu(null); }} />
          <div
            className="fixed z-50 min-w-[160px] rounded-xl py-1 overflow-hidden"
            style={{
              left: Math.min(ctxMenu.x, (typeof window !== "undefined" ? window.innerWidth : 9999) - 180),
              top: ctxMenu.y,
              background: "var(--paper)", border: "1px solid var(--line)", boxShadow: "0 6px 24px rgba(0,0,0,0.14)",
            }}
          >
            <div className="px-3 py-1.5 text-[11px] truncate" style={{ color: "var(--ink-4)", maxWidth: 220 }}>
              {ctxMenu.node.title}
            </div>
            <div className="h-px my-0.5" style={{ background: "var(--line)" }} />
            {mode === "articles" ? (
              <button className="w-full text-left px-3 py-1.5 text-[13px] hover:bg-[var(--canvas-dim)]"
                onClick={() => { router.push(`/drafts/${ctxMenu.node.id}`); setCtxMenu(null); }}>
                開啟文章
              </button>
            ) : (
              <>
                <button className="w-full text-left px-3 py-1.5 text-[13px] hover:bg-[var(--canvas-dim)]"
                  onClick={() => { openNote(ctxMenu.node); setCtxMenu(null); }}>
                  開啟筆記
                </button>
                <button className="w-full text-left px-3 py-1.5 text-[13px] hover:bg-[var(--canvas-dim)]"
                  onClick={() => { setFocusId(ctxMenu.node.id); setCtxMenu(null); }}>
                  聚焦局部圖譜
                </button>
                <button className="w-full text-left px-3 py-1.5 text-[13px] hover:bg-[var(--canvas-dim)]"
                  onClick={() => { setBlastNoteId(ctxMenu.node.id); setCtxMenu(null); }}>
                  影響範圍
                </button>
              </>
            )}
          </div>
        </>
      )}

      {/* 影響範圍側欄 */}
      {blastNoteId && (
        <>
          <div className="fixed inset-0 z-40" style={{ background: "rgba(0,0,0,0.12)" }}
            onClick={() => setBlastNoteId(null)} />
          <div className="fixed top-0 right-0 z-50 h-full w-[340px] flex flex-col"
            style={{ background: "var(--paper)", borderLeft: "1px solid var(--line)", boxShadow: "-4px 0 24px rgba(0,0,0,0.10)" }}>
            <div className="shrink-0 px-4 py-3 hairline-b flex items-center gap-2">
              <span className="material-symbols-outlined" style={{ fontSize: 18, color: "var(--accent)" }}>radar</span>
              <span className="font-serif font-medium" style={{ fontSize: 15 }}>影響範圍</span>
              <div className="flex-1" />
              <button onClick={() => setBlastNoteId(null)}
                className="text-[12px] rounded-full px-2 py-0.5"
                style={{ background: "var(--canvas-dim)", border: "1px solid var(--line)", color: "var(--ink-2)" }}>
                關閉
              </button>
            </div>
            <div className="flex-1 overflow-y-auto px-4 py-3">
              {blastLoading || !blastData ? (
                <p className="text-[12px]" style={{ color: "var(--ink-4)" }}>計算影響範圍…</p>
              ) : (
                <>
                  <p className="text-[13px] font-medium mb-1" style={{ color: "var(--ink)" }}>
                    {blastData.title || "(無標題)"}
                  </p>
                  <p className="font-mono text-[11px] mb-4" style={{ color: "var(--ink-4)" }}>
                    直接相連 {blastData.neighbor_count} 則 · 牽動 {blastData.clusters.length} 叢集 · {blastData.drafts.length} 草稿
                  </p>

                  <div className="text-[11px] font-medium mb-1.5" style={{ color: "var(--ink-3)" }}>牽動的叢集</div>
                  {blastData.clusters.length === 0 ? (
                    <p className="text-[12px] mb-4" style={{ color: "var(--ink-4)" }}>尚未歸入任何叢集</p>
                  ) : (
                    <div className="flex flex-col gap-1 mb-4">
                      {blastData.clusters.map((c) => (
                        <div key={c.id} className="flex items-center gap-1.5 text-[12px] px-2 py-1 rounded-lg"
                          style={{ background: "var(--canvas-dim)", color: "var(--ink-2)" }}>
                          <span className="w-1.5 h-1.5 rounded-full"
                            style={{ background: c.is_direct ? "var(--accent)" : "var(--ink-4)" }} />
                          <span className="truncate">{c.name}</span>
                          {c.is_direct && (
                            <span className="font-mono text-[9.5px] ml-auto shrink-0" style={{ color: "var(--accent)" }}>所屬</span>
                          )}
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="text-[11px] font-medium mb-1.5" style={{ color: "var(--ink-3)" }}>牽動的草稿</div>
                  {blastData.drafts.length === 0 ? (
                    <p className="text-[12px]" style={{ color: "var(--ink-4)" }}>這些叢集還沒生成草稿</p>
                  ) : (
                    <div className="flex flex-col gap-1">
                      {blastData.drafts.map((d) => (
                        <button key={d.id}
                          onClick={() => router.push(`/drafts/${d.id}`)}
                          className="flex items-center gap-2 text-left text-[12px] px-2 py-1.5 rounded-lg hover:bg-[var(--canvas-dim)]"
                          style={{ border: "1px solid var(--line)" }}>
                          <span className="truncate flex-1" style={{ color: "var(--ink)" }}>{d.title || "(未命名草稿)"}</span>
                          <span className="font-mono text-[9.5px] shrink-0 px-1.5 py-0.5 rounded-full"
                            style={{
                              background: d.status === "pending" ? "var(--canvas-dim)" : "var(--accent)" + "22",
                              color: d.status === "pending" ? "var(--ink-4)" : "var(--accent)",
                            }}>
                            {DRAFT_STATUS_LABEL[d.status] ?? d.status}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </>
      )}

      {/* Note modal */}
      {previewNote && (
        <NoteDetailModal
          note={previewNote}
          onClose={() => setPreviewNote(null)}
        />
      )}
    </div>
  );
}
