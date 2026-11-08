import type { Note } from "@/lib/api";

type StatusCfg = { label: string; color: string };

const STATUS_MAP: Record<string, StatusCfg> = {
  ready:           { label: "已完成",   color: "var(--accent)"  },
  processing:      { label: "處理中",   color: "var(--caution)"        },
  linking_pending: { label: "連結中",   color: "var(--caution)"        },
  pending:         { label: "未處理",   color: "var(--ink-4)"   },
  error:           { label: "分析失敗", color: "var(--danger)"        },
  junk:            { label: "已廢棄",   color: "var(--ink-4)"   },
  duplicate:       { label: "重複",     color: "var(--ink-4)"   },
};

interface Props {
  status: Note["status"];
}

export function NoteStatusDot({ status }: Props) {
  // 正常狀態不說話：庫裡 99% 都是 ready，逐卡標「已完成」只是噪音，
  // 狀態標籤只留給需要使用者注意的情況（處理中/失敗/廢棄⋯）
  if (status === "ready") return null;
  const cfg = STATUS_MAP[status] ?? { label: status, color: "var(--ink-4)" };
  return (
    <span
      className="inline-flex items-center gap-1.5 font-mono text-xs"
      style={{ color: "var(--ink-3)" }}
      title={cfg.label}
    >
      <span
        className={status === "processing" || status === "linking_pending" ? "live-dot" : ""}
        style={{
          display: "inline-block",
          width: 6,
          height: 6,
          borderRadius: 999,
          background: cfg.color,
          flexShrink: 0,
        }}
      />
      {cfg.label}
    </span>
  );
}
