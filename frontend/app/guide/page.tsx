import Link from "next/link";

/* ─── 小元件 ─────────────────────────────────────────────────── */

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <section className="mb-10">
      <div className="font-mono text-[10px] uppercase tracking-[0.2em] mb-4" style={{ color: "var(--ink-3)" }}>
        {label}
      </div>
      {children}
    </section>
  );
}

function FeatureRow({ icon, name, desc }: { icon: string; name: string; desc: string }) {
  return (
    <div className="paper rounded-2xl px-5 py-4 flex items-start gap-4">
      <div
        className="w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
        style={{ background: "var(--accent-soft)" }}
      >
        <span className="material-symbols-outlined msf" style={{ fontSize: 20, color: "var(--accent)" }}>{icon}</span>
      </div>
      <div className="flex-1">
        <div className="text-[14px] font-medium mb-0.5" style={{ color: "var(--ink)" }}>{name}</div>
        <div className="text-[13px] leading-relaxed" style={{ color: "var(--ink-2)" }}>{desc}</div>
      </div>
    </div>
  );
}

function Step({ n, title, desc }: { n: number; title: string; desc: string }) {
  return (
    <div className="flex items-start gap-4">
      <div
        className="w-8 h-8 rounded-full flex items-center justify-center shrink-0 font-mono text-[13px] font-medium"
        style={{ background: "var(--ink)", color: "var(--paper)" }}
      >
        {n}
      </div>
      <div className="flex-1 pt-0.5">
        <div className="text-[14px] font-medium mb-0.5" style={{ color: "var(--ink)" }}>{title}</div>
        <div className="text-[13px] leading-relaxed" style={{ color: "var(--ink-2)" }}>{desc}</div>
      </div>
    </div>
  );
}

function QA({ q, a }: { q: string; a: string }) {
  return (
    <div className="paper rounded-2xl px-5 py-4">
      <div className="text-[13.5px] font-medium mb-1" style={{ color: "var(--ink)" }}>{q}</div>
      <div className="text-[13px] leading-relaxed" style={{ color: "var(--ink-2)" }}>{a}</div>
    </div>
  );
}

/* ─── 頁面 ───────────────────────────────────────────────────── */

export default function GuidePage() {
  return (
    <div className="px-10 py-8 max-w-2xl">
      {/* Header */}
      <div className="mb-8">
        <div className="font-mono text-[11px] uppercase tracking-[0.18em] mb-1" style={{ color: "var(--ink-3)" }}>
          上手指南
        </div>
        <h1 className="font-serif" style={{ fontSize: 34, letterSpacing: "-0.01em" }}>新手教學</h1>
      </div>

      {/* 它在幹嘛 */}
      <Section label="這個工具在幹嘛">
        <div className="paper rounded-2xl px-5 py-4">
          <p className="text-[13.5px] leading-relaxed" style={{ color: "var(--ink-2)" }}>
            Distil 幫你把散在各處的筆記變成能用的東西。你把資料丟進來，它自己讀懂內容、自動歸類、把講同一件事的筆記接起來；等某個主題累積得夠多，它會直接幫你生一篇草稿。你要做的只有兩件事：把東西丟進來，然後偶爾回來看它整理成什麼。
          </p>
        </div>
      </Section>

      {/* 動線 */}
      <Section label="一則筆記進來會發生什麼">
        <div className="paper rounded-2xl px-5 py-5 space-y-5">
          <Step n={1} title="分析" desc="AI 讀懂這則筆記在講什麼，抽出裡面的概念。太短的筆記會走簡單規則、不花 AI 費用。" />
          <Step n={2} title="歸類" desc="把講同一件事的筆記自動歸成一叢，再把相關的叢集連成領域。" />
          <Step n={3} title="生草稿" desc="某一堆筆記夠多、夠成熟了，系統自動寫成一篇文章草稿，放進草稿頁等你來改。" />
          <div className="text-[12.5px] pt-1" style={{ color: "var(--ink-3)" }}>
            這整條你都不用手動操作。丟進來就會自己跑，跑完才會出現在筆記裡。
          </div>
        </div>
      </Section>

      {/* 側邊欄四個地方 */}
      <Section label="側邊欄四個地方">
        <div className="space-y-3">
          <FeatureRow icon="edit_note" name="首頁" desc="丟東西進來的入口。可以打字、貼網址（YouTube 會自動抓逐字稿）、或直接拖檔案進來。丟完就不用管了。" />
          <FeatureRow icon="inventory_2" name="筆記" desc="所有進來的資料都在這。可以篩「孤島」（沒跟別的筆記連上的落單資料）跟「樞紐」（連最多、你最常回頭想的主題）。" />
          <FeatureRow icon="auto_stories" name="草稿" desc="系統自動生的文章草稿。可以直接改、用「風格潤飾」套成你的文風、或匯出成 Word／Markdown／純文字／網頁。" />
          <FeatureRow icon="chat" name="AI 對話" desc="拿你所有筆記當底問問題。它只根據你存進來的東西回答，不是憑空掰。" />
        </div>
      </Section>

      {/* 設定裡有什麼 */}
      <Section label="設定裡有什麼">
        <div className="space-y-3">
          <FeatureRow icon="smart_toy" name="AI 引擎" desc="決定用哪個 AI。本機裝了 Claude Code 就吃訂閱額度；或填自己的 API 金鑰（DeepSeek 這類），走自己的帳。" />
          <FeatureRow icon="tune" name="AI 用量檔位" desc="省錢／平衡／品質三檔，一鍵切。差別在花多少 AI 費用跟生成品質，想省就選省錢。" />
          <FeatureRow icon="brush" name="寫作風格" desc="丟幾篇你自己寫的文章進去，AI 學你的用字跟語氣，之後草稿可以一鍵套上去。" />
          <FeatureRow icon="download" name="匯入資料" desc="從 Evernote、Notion、Obsidian、Google Keep 這些地方一次把舊筆記搬進來。" />
          <FeatureRow icon="build" name="資料庫維護" desc="平常不用碰。分析卡住或連結怪怪的時候，才進來按修復。" />
        </div>
      </Section>

      {/* 常被問的 */}
      <Section label="幾個常被問的">
        <div className="space-y-3">
          <QA q="草稿怎麼來的？" a="不是你手動開的。某個主題的筆記累積夠多、夠成熟，系統會自己排一篇。你也可以在草稿頁對某篇按「重新生成」。" />
          <QA q="孤島跟樞紐差在哪？" a="孤島是沒接上任何其他筆記的落單資料，適合回頭補或清掉；樞紐是連最多的，通常是你反覆在想的重點。" />
          <QA q="我丟進來的東西怎麼沒出現？" a="剛丟進來會先跑「分析中」，跑完才會進筆記、被歸類。稍等一下再回來看。" />
        </div>
      </Section>

      {/* 回設定 */}
      <Link
        href="/settings"
        className="btn btn-ghost inline-flex items-center gap-1.5"
        style={{ border: "1px solid var(--line-2)", color: "var(--ink-2)", textDecoration: "none" }}
      >
        <span className="material-symbols-outlined" style={{ fontSize: 16 }}>arrow_back</span>
        回設定
      </Link>
    </div>
  );
}
