"use client";

/**
 * NoteMarkdownEditor — 筆記用的 markdown 編輯器。
 *
 * 重點：儲存的永遠是「純 markdown 文字」（onChange 吐字串），
 * 不會變成 HTML，因為 raw_content 要餵給 analyzer / embedding。
 * CodeMirror 只負責語法高亮與工具列，不改變儲存格式。
 */

import { useRef, useState } from "react";
import CodeMirror, { type ReactCodeMirrorRef } from "@uiw/react-codemirror";
import { markdown, markdownLanguage } from "@codemirror/lang-markdown";
import { languages } from "@codemirror/language-data";
import { EditorView } from "@codemirror/view";
import { marked } from "marked";

marked.setOptions({ async: false, gfm: true, breaks: true });

type Mode = "edit" | "preview";

const cmTheme = EditorView.theme({
  "&": { backgroundColor: "transparent", color: "var(--ink-2)", fontSize: "15px" },
  ".cm-content": {
    fontFamily: "ui-serif, Georgia, 'Noto Serif TC', serif",
    padding: "14px 16px",
    lineHeight: "1.75",
  },
  "&.cm-focused": { outline: "none" },
  ".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--accent)" },
  "&.cm-focused .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection": {
    backgroundColor: "var(--accent-soft)",
  },
  ".cm-gutters": { display: "none" },
  ".cm-activeLine": { backgroundColor: "transparent" },
});

// 包住選取（粗體 / 斜體 / 行內碼）
function wrapSelection(view: EditorView, before: string, after = before) {
  const { from, to } = view.state.selection.main;
  const sel = view.state.sliceDoc(from, to);
  view.dispatch({
    changes: { from, to, insert: `${before}${sel}${after}` },
    selection: { anchor: from + before.length, head: from + before.length + sel.length },
  });
  view.focus();
}

// 在所在行開頭加前綴（標題 / 清單 / 引用）
function prefixLine(view: EditorView, prefix: string) {
  const { from } = view.state.selection.main;
  const line = view.state.doc.lineAt(from);
  // 已有同前綴就移除（toggle）
  const has = line.text.startsWith(prefix);
  view.dispatch({
    changes: has
      ? { from: line.from, to: line.from + prefix.length, insert: "" }
      : { from: line.from, insert: prefix },
  });
  view.focus();
}

function insertLink(view: EditorView) {
  const { from, to } = view.state.selection.main;
  const sel = view.state.sliceDoc(from, to) || "連結文字";
  const snippet = `[${sel}](url)`;
  view.dispatch({
    changes: { from, to, insert: snippet },
    // 選取 url 方便直接貼上
    selection: { anchor: from + sel.length + 3, head: from + sel.length + 6 },
  });
  view.focus();
}

function ToolBtn({ label, icon, onClick }: { label: string; icon: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onMouseDown={(e) => e.preventDefault()} // 不要搶走編輯器焦點
      onClick={onClick}
      title={label}
      aria-label={label}
      className="w-7 h-7 rounded-md hover:bg-black/5 flex items-center justify-center"
      style={{ color: "var(--ink-3)" }}
    >
      <span className="material-symbols-outlined" style={{ fontSize: 16 }}>{icon}</span>
    </button>
  );
}

export function NoteMarkdownEditor({
  value,
  onChange,
  minHeight = 220,
  placeholder = "筆記內容⋯（支援 Markdown）",
}: {
  value: string;
  onChange: (v: string) => void;
  minHeight?: number;
  placeholder?: string;
}) {
  const cmRef = useRef<ReactCodeMirrorRef>(null);
  const [mode, setMode] = useState<Mode>("edit");

  const act = (fn: (view: EditorView) => void) => () => {
    const view = cmRef.current?.view;
    if (view) fn(view);
  };

  return (
    <div className="rounded-[10px] overflow-hidden" style={{ background: "var(--canvas-dim)" }}>
      {/* Toolbar */}
      <div
        className="flex items-center gap-0.5 px-2 hairline-b"
        style={{ height: 36 }}
      >
        <ToolBtn label="粗體" icon="format_bold" onClick={act((v) => wrapSelection(v, "**"))} />
        <ToolBtn label="斜體" icon="format_italic" onClick={act((v) => wrapSelection(v, "*"))} />
        <ToolBtn label="行內碼" icon="code" onClick={act((v) => wrapSelection(v, "`"))} />
        <span className="w-px h-4 mx-1" style={{ background: "var(--line)" }} />
        <ToolBtn label="標題" icon="title" onClick={act((v) => prefixLine(v, "## "))} />
        <ToolBtn label="項目清單" icon="format_list_bulleted" onClick={act((v) => prefixLine(v, "- "))} />
        <ToolBtn label="引用" icon="format_quote" onClick={act((v) => prefixLine(v, "> "))} />
        <ToolBtn label="連結" icon="link" onClick={act(insertLink)} />
        <div className="flex-1" />
        <button
          type="button"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => setMode((m) => (m === "edit" ? "preview" : "edit"))}
          className="flex items-center gap-1 px-2 h-7 rounded-md hover:bg-black/5 text-[12px]"
          style={{ color: "var(--ink-3)" }}
          title={mode === "edit" ? "預覽" : "回到編輯"}
        >
          <span className="material-symbols-outlined" style={{ fontSize: 15 }}>
            {mode === "edit" ? "visibility" : "edit"}
          </span>
          {mode === "edit" ? "預覽" : "編輯"}
        </button>
      </div>

      {/* Body */}
      {mode === "edit" ? (
        <CodeMirror
          ref={cmRef}
          value={value}
          onChange={onChange}
          placeholder={placeholder}
          theme={cmTheme}
          basicSetup={{
            lineNumbers: false,
            foldGutter: false,
            highlightActiveLine: false,
            highlightActiveLineGutter: false,
            autocompletion: false,
            searchKeymap: false,
          }}
          extensions={[
            markdown({ base: markdownLanguage, codeLanguages: languages }),
            EditorView.lineWrapping,
          ]}
          style={{ minHeight }}
        />
      ) : (
        <div
          className="prose-note px-4 py-3.5"
          style={{ minHeight, fontSize: 15, lineHeight: 1.75, color: "var(--ink-2)" }}
          dangerouslySetInnerHTML={{ __html: marked.parse(value || "") as string }}
        />
      )}
    </div>
  );
}
