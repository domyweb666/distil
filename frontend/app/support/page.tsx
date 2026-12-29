"use client";

import Link from "next/link";
import { useCallback, useEffect } from "react";
import { Icon } from "@/components/ui/Icon";
import { Composer } from "@/components/support/Composer";
import { ConsentDialog } from "@/components/support/ConsentDialog";
import { ThreadView } from "@/components/support/ThreadView";
import { PRIVACY_NOTE, TicketList } from "@/components/support/TicketList";
import { enterPage, isLocal, select, setPageOpen, useSupport } from "@/lib/support/store";

/** 跟 support.css 的窄版分界一樣：窄的時候清單和對話輪流顯示 */
const WIDE = "(min-width: 761px)";

export default function SupportPage() {
  const { selected, tickets, outgoing, listLoaded, listError } = useSupport();

  const enter = useCallback(() => void enterPage(window.matchMedia(WIDE).matches), []);
  useEffect(() => {
    setPageOpen(true);
    enter();
    return () => setPageOpen(false);
  }, [enter]);

  const hasList = tickets.length > 0 || !!listError || outgoing.some((o) => isLocal(o.key));
  const loading = !listLoaded && !listError;

  return (
    <div className="page support-page">
      <div className="page-head">
        <Link href="/settings#contact" className="btn btn-ghost" style={{ marginLeft: "calc(var(--sp-2) * -1)" }}>
          <Icon name="chevron_left" size={16} />
          設定
        </Link>
        <h1 className="page-title flex-1">支援對話</h1>
        {hasList && selected !== "new" && (
          <button type="button" className="btn btn-ink" onClick={() => select("new")}>
            <Icon name="add" size={14} />
            回報新問題
          </button>
        )}
      </div>

      <div className="paper support-box" data-view={selected ? "detail" : "list"}>
        {hasList && <TicketList onRetry={enter} />}
        <section className="support-detail" aria-label="對話">
          {hasList && selected && (
            <button type="button" className="btn btn-ghost support-back" onClick={() => select(null)}>
              <Icon name="chevron_left" size={16} />
              回報清單
            </button>
          )}
          {selected === "new" ? (
            <div className="support-new">
              <h2 className="section-title">有話直接跟多米說</h2>
              <p style={{ color: "var(--ap-text-2)" }}>多米會親自看，回覆會出現在這裡。不用留名字，也不用留信箱。</p>
              <Composer ticket="new" tall autoFocus />
              <p className="support-hint">會一起送出：筍記版本、Windows 或 macOS 版本、處理器類型、語言。不同的問題分開寫，比較好追。</p>
              {!hasList && <p className="support-hint">{PRIVACY_NOTE}</p>}
            </div>
          ) : selected ? (
            <ThreadView ticket={selected} />
          ) : (
            <p className="support-blank">{loading ? "載入中⋯" : "點左邊的一則看對話。"}</p>
          )}
        </section>
      </div>
      <ConsentDialog />
    </div>
  );
}
