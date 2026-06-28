/**
 * FootnoteRefs — TipTap 擴充：把正文裡的 [n] 標成可點擊的來源註腳。
 *
 * 用 ProseMirror decoration 實作，關鍵是：decoration 不會寫進文件，
 * 所以 tiptap-markdown 序列化時 [n] 仍是乾淨的純文字，不會變成
 * [1](#source-ref-1) 那種污染 markdown 的連結。
 *
 * 點擊行為由編輯器的 handleClick 處理（偵測 .footnote-ref + data-footnote）。
 */
import { Extension } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";

// 比對 [數字]，但排除 [n]( 與 [n][ 這種已經是連結語法的情況
const FOOTNOTE_RE = /\[(\d+)\](?![(\]])/g;

export const FootnoteRefs = Extension.create({
  name: "footnoteRefs",
  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: new PluginKey("footnoteRefs"),
        props: {
          decorations(state) {
            const decos: Decoration[] = [];
            state.doc.descendants((node, pos) => {
              if (!node.isText || !node.text) return;
              FOOTNOTE_RE.lastIndex = 0;
              let m: RegExpExecArray | null;
              while ((m = FOOTNOTE_RE.exec(node.text)) !== null) {
                const from = pos + m.index;
                const to = from + m[0].length;
                decos.push(
                  Decoration.inline(from, to, {
                    class: "footnote-ref",
                    "data-footnote": m[1],
                    title: `跳到來源筆記 ${m[1]}`,
                  })
                );
              }
            });
            return DecorationSet.create(state.doc, decos);
          },
        },
      }),
    ];
  },
});
