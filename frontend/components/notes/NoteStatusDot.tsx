import type { Note } from "@/lib/api";

type StatusCfg = { label: string; color: string };

const STATUS_MAP: Record<string, StatusCfg> = {
  ready:           { label: "已完成",   color: "var(--ap-accent-text)"  },
  processing:      { label: "處理中",   color: "var(--ap-warning)"        },
  linking_pending: { label: "連結中",   color: "var(--ap-warning)"        },
  pending:         { label: "未處理",   color: "var(--ap-text-3)"   },
  error:           { label: "分析失敗", color: "var(--ap-danger)"        },
  junk:            { label: "已廢棄",   color: "var(--ap-text-3)"   },
  duplicate:       { label: "重複",     color: "var(--ap-text-3)"   },
};

interface Props {
  status: Note["status"];
}

export function NoteStatusDot({ status }: Props) {
  // 正常狀態不說話：庫裡 99% 都是 ready，逐卡標「已完成」只是噪音，
  // 狀態標籤只留給需要使用者注意的情況（處理中/失敗/廢棄⋯）
  if (status === "ready") return null;
  const cfg = STATUS_MAP[status] ?? { label: status, color: "var(--ap-text-3)" };
  return (
    <span
      className="inline-flex items-center gap-1.5 tabular-nums text-xs"
      style={{ color: "var(--ap-text-2)" }}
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
