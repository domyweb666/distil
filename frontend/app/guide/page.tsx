"use client";

import Link from "next/link";
import { Icon, type IconName } from "@/components/ui/Icon";
import { useCoach } from "@/components/coach/CoachProvider";

/* ─── 小元件 ─────────────────────────────────────────────────── */

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <section className="mb-10">
      <div className="tabular-nums text-xs mb-4" style={{ color: "var(--ap-text-2)" }}>
        {label}
      </div>
      {children}
    </section>
  );
}

function FeatureRow({ icon, name, desc }: { icon: IconName; name: string; desc: string }) {
  return (
    <div className="paper rounded-2xl px-5 py-4 flex items-start gap-4">
      <div
        className="w-10 h-10 rounded-xl flex items-center justify-center shrink-0"
        style={{ background: "var(--ap-accent-bg)" }}
      >
        <Icon name={icon} filled style={{ fontSize: 20, color: "var(--ap-accent-text)" }} />
      </div>
      <div className="flex-1">
        <div className="text-base font-medium mb-0.5" style={{ color: "var(--ap-text)" }}>{name}</div>
        <div className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>{desc}</div>
      </div>
    </div>
  );
}

function Step({ n, title, desc }: { n: number; title: string; desc: string }) {
  return (
    <div className="flex items-start gap-4">
      <div
        className="w-8 h-8 rounded-full flex items-center justify-center shrink-0 tabular-nums text-sm font-medium"
        style={{ background: "var(--ap-inverse-bg)", color: "var(--ap-text-on-color)" }}
      >
        {n}
      </div>
      <div className="flex-1 pt-0.5">
        <div className="text-base font-medium mb-0.5" style={{ color: "var(--ap-text)" }}>{title}</div>
        <div className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>{desc}</div>
      </div>
    </div>
  );
}

function QA({ q, a }: { q: string; a: string }) {
  return (
    <div className="paper rounded-2xl px-5 py-4">
      <div className="text-sm font-medium mb-1" style={{ color: "var(--ap-text)" }}>{q}</div>
      <div className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>{a}</div>
    </div>
  );
}

/* ─── 頁面 ───────────────────────────────────────────────────── */

export default function GuidePage() {
  const { startTour } = useCoach();
  return (
    <div className="page page-narrow">
      <div className="page-head">
        <h1 className="page-title">新手教學</h1>
        <span className="text-sm" style={{ color: "var(--ap-text-2)" }}>一頁看懂每個地方在幹嘛</span>
      </div>

      {/* 它在幹嘛 */}
      <Section label="這個工具在幹嘛">
        <div className="paper rounded-2xl px-5 py-4 flex items-center gap-4">
          <div className="flex-1 min-w-0">
            <p className="text-sm leading-relaxed" style={{ color: "var(--ap-text-body)" }}>
              筍記幫你把散在各處的筆記變成能用的東西。你把資料丟進來，它自己讀懂內容、自動歸類、把講同一件事的筆記接起來；等某個主題累積得夠多，它會直接幫你生一篇文章。你要做的只有兩件事：把東西丟進來，然後偶爾回來看它整理成什麼。
            </p>
            <button type="button" onClick={startTour} className="btn btn-soft mt-3">
              帶我走一遍
            </button>
          </div>
        </div>
      </Section>

      {/* 動線 */}
      <Section label="一則筆記進來會發生什麼">
        <div className="paper rounded-2xl px-5 py-5 space-y-5">
          <Step n={1} title="分析" desc="AI 讀懂這則筆記在講什麼，抽出裡面的概念。太短的筆記會走簡單規則、不花 AI 費用。" />
          <Step n={2} title="歸類" desc="把講同一件事的筆記自動歸成一個子題，再把相關的子題連成領域。" />
          <Step n={3} title="生文章" desc="某一堆筆記夠多、夠成熟了，系統自動寫成一篇文章，放進「收成」等你來改。" />
          <div className="text-sm pt-1" style={{ color: "var(--ap-text-2)" }}>
            這整條你都不用手動操作。丟進來就會自己跑。
          </div>
        </div>
      </Section>

      {/* 側邊欄四個地方 */}
      <Section label="側邊欄四個地方">
        <div className="space-y-3">
          <FeatureRow icon="auto_stories" name="收成" desc="打開 app 先看到的那一頁。最上面那一格是丟東西進來的入口，可以打字、貼網址（YouTube 會自動抓逐字稿）、或直接拖檔案進來。丟完就不用管了。下面排的是剛長出來的文章。" />
          <FeatureRow icon="sprout" name="種下" desc="所有進來的資料都在這，照日期排。要找某一則，打標題或內文裡的字；只記得大意就去「問問」。" />
          <FeatureRow icon="hub" name="長出" desc="每個領域底下有哪些子題、各有幾則筆記、多少已經寫進文章。哪個主題快夠寫一篇，看這頁。" />
          <FeatureRow icon="chat" name="問問" desc="拿你所有筆記當底問問題。它只根據你存進來的東西回答，不是憑空掰。" />
        </div>
      </Section>

      {/* 文章長出來之後 */}
      <Section label="文章長出來之後">
        <div className="space-y-3">
          <FeatureRow icon="article" name="所有文章" desc="系統自動生的文章。可以直接改、用「改寫成我的風格」套成你的文風、或匯出成 Word／Markdown／純文字／網頁。" />
          <FeatureRow icon="menu_book" name="編成一本書" desc="挑一個長得夠多的領域，排目錄、逐章寫出來。" />
          <FeatureRow icon="edit_square" name="出個題目寫一篇" desc="你給題目，從筆記裡找材料，馬上寫成一篇文章。" />
        </div>
      </Section>

      {/* 設定裡有什麼 */}
      <Section label="設定裡有什麼">
        <div className="space-y-3">
          <FeatureRow icon="smart_toy" name="API 金鑰" desc="決定用哪個 AI。本機可以用 Claude Code 或 Codex 的訂閱額度；也能填自己的 API 金鑰，走自己的帳。" />
          <FeatureRow icon="article" name="文章長度" desc="挑一個你喜歡的閱讀長度。料多的主題寫長一點、料少的寫短一點，不灌水。" />
          <FeatureRow icon="brush" name="寫作風格" desc="丟幾篇你自己寫的文章進去，AI 學你的用字跟語氣，之後文章可以一鍵套上去。" />
          <FeatureRow icon="download" name="匯入資料" desc="從 Evernote、Notion、Obsidian、Google Keep 這些地方一次把舊筆記搬進來。" />
          <FeatureRow icon="inventory_2" name="備份與還原" desc="把整份資料備份起來，之後可以還原。" />
          <FeatureRow icon="sync" name="多台電腦同步" desc="選一個 Dropbox、Google 雲端硬碟之類的資料夾，換電腦時接著用同一個筆記庫。" />
        </div>
      </Section>

      {/* 常被問的 */}
      <Section label="幾個常被問的">
        <div className="space-y-3">
          <QA q="文章怎麼來的？" a="不是你手動開的。某個主題的筆記累積夠多、夠成熟，系統會自己排一篇。" />
          <QA q="右上角那顆燈是什麼？" a="綠燈是一切正常。變黃是有東西暫停了，點它可以一鍵恢復；變紅是後端沒回應。筆記資料都在資料庫裡，不會因此不見。" />
          <QA q="我丟進來的東西怎麼沒出現？" a="剛丟進來會先跑「分析中」，跑完才會被歸類。稍等一下再回來看。" />
        </div>
      </Section>

      {/* 回設定 */}
      <Link
        href="/settings"
        className="btn btn-ghost inline-flex items-center gap-1.5"
        style={{ border: "1px solid var(--ap-sep-soft)", color: "var(--ap-text-body)", textDecoration: "none" }}
      >
        <Icon name="arrow_back" style={{ fontSize: 16 }} />
        回設定
      </Link>
    </div>
  );
}
