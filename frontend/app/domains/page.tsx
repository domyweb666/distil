"use client";

import { useState, useRef, useEffect, useCallback, useMemo } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { api, type DomainNode, type DomainEdge } from "@/lib/api";

// ─── colour palette（與 graph 頁一致）─────────────────────────
const PALETTE = [
  "#6366f1", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6",
  "#ec4899", "#14b8a6", "#f97316", "#84cc16", "#06b6d4",
  "#a78bfa", "#fb7185", "#34d399", "#fbbf24", "#60a5fa",
];

// ─── Force simulation（無外部依賴，沿用 graph 頁手寫物理）────────
interface SimNode {
  id: string;
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  color: string;
  data: DomainNode;
}

interface SimEdge {
  source: SimNode;
  target: SimNode;
  data: DomainEdge;
}

function buildSimulation(nodes: DomainNode[], edges: DomainEdge[], width: number, height: number) {
  const maxClusters = Math.max(1, ...nodes.map((n) => n.cluster_count));
  const simNodes: SimNode[] = nodes.map((n, i) => ({
    id: n.id,
    x: width / 2 + (Math.random() - 0.5) * Math.min(width, height) * 0.6,
    y: height / 2 + (Math.random() - 0.5) * Math.min(width, height) * 0.6,
    vx: 0,
    vy: 0,
    // 半徑隨叢集數縮放（10–34）
    radius: 10 + Math.round((n.cluster_count / maxClusters) * 24),
    color: PALETTE[i % PALETTE.length],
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

function tickSimulation(simNodes: SimNode[], simEdges: SimEdge[], width: number, height: number, alpha: number) {
  const REPEL = 1400;       // 領域節點較大，斥力調高避免重疊
  const ATTRACT = 0.05;
  const CENTER = 0.02;
  const DAMPING = 0.7;
  const cx = width / 2;
  const cy = height / 2;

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
      a.vx -= nx; a.vy -= ny;
      b.vx += nx; b.vy += ny;
    }
  }

  for (const edge of simEdges) {
    const dx = edge.target.x - edge.source.x;
    const dy = edge.target.y - edge.source.y;
    const dist = Math.sqrt(dx * dx + dy * dy) + 1;
    // 越相似 → 理想距離越短（拉得越近）
    const idealLen = 70 + (1 - edge.data.similarity) * 200;
    const diff = (dist - idealLen) / dist * ATTRACT * alpha;
    edge.source.vx += dx * diff;
    edge.source.vy += dy * diff;
    edge.target.vx -= dx * diff;
    edge.target.vy -= dy * diff;
  }

  for (const n of simNodes) {
    n.vx += (cx - n.x) * CENTER * alpha;
    n.vy += (cy - n.y) * CENTER * alpha;
    n.vx *= DAMPING;
    n.vy *= DAMPING;
    n.x += n.vx;
    n.y += n.vy;
    n.x = Math.max(n.radius + 8, Math.min(width - n.radius - 8, n.x));
    n.y = Math.max(n.radius + 8, Math.min(height - n.radius - 8, n.y));
  }
}

// ─── Domain canvas ───────────────────────────────────────────
function DomainCanvas({
  nodes,
  edges,
  onNodeClick,
}: {
  nodes: DomainNode[];
  edges: DomainEdge[];
  onNodeClick: (node: DomainNode) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const simRef = useRef<{ nodes: SimNode[]; edges: SimEdge[] } | null>(null);
  const animRef = useRef<number>(0);
  const alphaRef = useRef(1);
  const hoveredRef = useRef<SimNode | null>(null);
  const isDraggingRef = useRef(false);
  const dragNodeRef = useRef<SimNode | null>(null);
  const downPosRef = useRef<{ x: number; y: number } | null>(null);
  const [hovered, setHovered] = useState<SimNode | null>(null);

  const getCanvasSize = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return { w: 800, h: 600 };
    return { w: canvas.offsetWidth, h: canvas.offsetHeight };
  }, []);

  useEffect(() => {
    const { w, h } = getCanvasSize();
    const { simNodes, simEdges } = buildSimulation(nodes, edges, w, h);
    simRef.current = { nodes: simNodes, edges: simEdges };
    alphaRef.current = 1;
  }, [nodes, edges, getCanvasSize]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const resize = () => {
      canvas.width = canvas.offsetWidth * dpr;
      canvas.height = canvas.offsetHeight * dpr;
      ctx.scale(dpr, dpr);
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    const draw = () => {
      const w = canvas.offsetWidth;
      const h = canvas.offsetHeight;
      const sim = simRef.current;
      if (!sim) { animRef.current = requestAnimationFrame(draw); return; }

      if (alphaRef.current > 0.01 && !isDraggingRef.current) {
        for (let i = 0; i < 3; i++) tickSimulation(sim.nodes, sim.edges, w, h, alphaRef.current);
        alphaRef.current *= 0.99;
      }

      ctx.clearRect(0, 0, w, h);

      // Edges — 越相似越粗越亮
      for (const e of sim.edges) {
        const sim01 = e.data.similarity;
        const alpha = Math.max(0.12, (sim01 - 0.3) * 0.9);
        ctx.beginPath();
        ctx.moveTo(e.source.x, e.source.y);
        ctx.lineTo(e.target.x, e.target.y);
        ctx.strokeStyle = `rgba(148, 163, 184, ${alpha})`;
        ctx.lineWidth = Math.max(0.6, (sim01 - 0.3) * 6);
        ctx.stroke();
      }

      // Nodes
      for (const n of sim.nodes) {
        const isHovered = hoveredRef.current?.id === n.id;
        if (isHovered) {
          ctx.beginPath();
          ctx.arc(n.x, n.y, n.radius + 6, 0, Math.PI * 2);
          ctx.fillStyle = n.color + "33";
          ctx.fill();
        }
        ctx.beginPath();
        ctx.arc(n.x, n.y, n.radius, 0, Math.PI * 2);
        ctx.fillStyle = n.color;
        ctx.fill();
        ctx.strokeStyle = isHovered ? "#ffffff" : "rgba(255,255,255,0.35)";
        ctx.lineWidth = isHovered ? 2 : 1;
        ctx.stroke();

        // 領域節點一律顯示標籤（數量不多）
        const label = n.data.name.slice(0, 14) + (n.data.name.length > 14 ? "…" : "");
        ctx.font = `${isHovered ? "bold " : ""}12px "Noto Sans TC", sans-serif`;
        const tw = ctx.measureText(label).width;
        const lx = n.x - tw / 2;
        const ly = n.y + n.radius + 14;
        ctx.fillStyle = "rgba(15, 23, 42, 0.82)";
        ctx.fillRect(lx - 3, ly - 11, tw + 6, 15);
        ctx.fillStyle = "#f8fafc";
        ctx.fillText(label, lx, ly);
      }

      animRef.current = requestAnimationFrame(draw);
    };

    draw();
    return () => {
      cancelAnimationFrame(animRef.current);
      ro.disconnect();
    };
  }, []);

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

  return (
    <>
      <canvas
        ref={canvasRef}
        className="w-full h-full"
        style={{ cursor: hovered ? "pointer" : "default" }}
        onMouseMove={(e) => {
          const { x, y } = getPos(e);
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
          const { x, y } = getPos(e);
          downPosRef.current = { x, y };
          const node = findNodeAt(x, y);
          if (node) {
            isDraggingRef.current = true;
            dragNodeRef.current = node;
          }
        }}
        onMouseUp={(e) => {
          isDraggingRef.current = false;
          dragNodeRef.current = null;
          const { x, y } = getPos(e);
          const down = downPosRef.current;
          downPosRef.current = null;
          // 位移 < 5px 視為點擊（而非拖曳）→ 導航
          const moved = down ? Math.hypot(x - down.x, y - down.y) : 0;
          if (moved < 5) {
            const node = findNodeAt(x, y);
            if (node) onNodeClick(node.data);
          }
        }}
        onMouseLeave={() => {
          hoveredRef.current = null;
          setHovered(null);
          isDraggingRef.current = false;
          dragNodeRef.current = null;
          downPosRef.current = null;
        }}
      />
      {hovered && (
        <div
          className="absolute top-4 right-4 rounded-xl px-3 py-2.5 text-[12px] pointer-events-none"
          style={{ background: "var(--paper)", border: "1px solid var(--line)", maxWidth: 240 }}
        >
          <p className="font-serif font-medium mb-1" style={{ color: "var(--ink)" }}>{hovered.data.name}</p>
          <p className="font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>
            {hovered.data.cluster_count} 叢集 · 概念分數 {hovered.data.concept_score.toFixed(1)} · {hovered.data.degree} 條關係
          </p>
          <p className="font-mono text-[10px] mt-1" style={{ color: "var(--accent)" }}>點擊查看此領域 →</p>
        </div>
      )}
    </>
  );
}

// ─── Page ────────────────────────────────────────────────────
export default function DomainsPage() {
  const router = useRouter();
  const { data, isLoading, error } = useQuery({
    queryKey: ["graph-domains"],
    queryFn: () => api.graph.domains(),
    staleTime: 60_000,
  });

  const nodes = useMemo(() => data?.nodes ?? [], [data]);
  const edges = useMemo(() => data?.edges ?? [], [data]);

  const goToDomain = useCallback((node: DomainNode) => {
    router.push(`/clusters?domain=${encodeURIComponent(node.id)}`);
  }, [router]);

  if (isLoading) {
    return (
      <div className="flex items-center justify-center" style={{ height: "calc(100vh - 80px)" }}>
        <div className="text-center">
          <span className="material-symbols-outlined mb-4 block" style={{ fontSize: 40, color: "var(--ink-4)", animation: "spin 2s linear infinite" }}>scatter_plot</span>
          <p style={{ color: "var(--ink-3)", fontSize: 14 }}>載入領域關係圖…</p>
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="flex flex-col items-center justify-center gap-3" style={{ height: "calc(100vh - 80px)" }}>
        <span className="material-symbols-outlined" style={{ fontSize: 36, color: "var(--ink-4)" }}>scatter_plot</span>
        <p className="font-mono text-[13px]" style={{ color: "var(--ink-3)" }}>無法載入領域關係圖</p>
        {error && (
          <p className="font-mono text-[11px] max-w-sm text-center" style={{ color: "var(--ink-4)" }}>
            {(error as Error).message}
          </p>
        )}
      </div>
    );
  }

  if (nodes.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-3" style={{ height: "calc(100vh - 80px)" }}>
        <span className="material-symbols-outlined" style={{ fontSize: 36, color: "var(--ink-4)" }}>scatter_plot</span>
        <p className="font-mono text-[13px]" style={{ color: "var(--ink-3)" }}>還沒有領域</p>
        <p className="font-mono text-[11px] max-w-xs text-center" style={{ color: "var(--ink-4)" }}>
          累積足夠已命名的叢集後，到「叢集 → 領域」重建領域，這裡就會浮現領域之間的關係。
        </p>
      </div>
    );
  }

  return (
    <div className="flex flex-col" style={{ height: "calc(100vh - 80px)", background: "var(--canvas)" }}>
      {/* Header */}
      <div className="shrink-0 px-6 py-3 hairline-b flex items-center gap-4" style={{ background: "var(--paper)" }}>
        <span className="material-symbols-outlined msf" style={{ fontSize: 18, color: "var(--accent)" }}>scatter_plot</span>
        <h1 className="font-serif font-medium" style={{ fontSize: 17 }}>領域關係鳥瞰圖</h1>
        <div className="font-mono text-[11px]" style={{ color: "var(--ink-4)" }}>
          {nodes.length} 個領域 · {edges.length} 條關係
        </div>
        <div className="flex-1" />
        <p className="font-mono text-[10.5px]" style={{ color: "var(--ink-4)" }}>
          節點大小 = 叢集數 · 連線粗細 = 領域相似度
        </p>
      </div>

      {/* Canvas */}
      <div className="flex-1 relative overflow-hidden">
        <DomainCanvas nodes={nodes} edges={edges} onNodeClick={goToDomain} />
        <div className="absolute bottom-4 left-4 text-[10px]" style={{ color: "var(--ink-4)" }}>
          點擊領域 → 進入該領域的叢集與缺口／覆蓋盤點
        </div>
      </div>
    </div>
  );
}
