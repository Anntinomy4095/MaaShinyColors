// The × of a scan's last-result line (扫描持有卡, 书库 read): closing it hides this one result; the next scan shows its own.
// A finished result lives only as long as the program, so its key stays in memory (finished_seq starts over with the program);
// the 「上次未扫完」 line comes back from files after a restart, so that one is remembered.
import { h, icon } from "./dom.js";

const STORE = "sc-ui-scan-note-closed";
const closed = new Set();

function saved() {
  try { return JSON.parse(globalThis.localStorage?.getItem(STORE) || "[]"); } catch { return []; }
}

/** `note` with a close button, or null when this result was closed. `keep`: also closed after a restart. */
export function closableNote(note, key, { keep = false } = {}) {
  if (!note || closed.has(key) || (keep && saved().includes(key))) return null;
  note.append(h("button", { type: "button", class: "icon-btn scan-note-close", "aria-label": "关闭", title: "关闭", dataset: { focusKey: "scan-note-close" },
    onclick: () => {
      closed.add(key);
      if (keep) { try { globalThis.localStorage?.setItem(STORE, JSON.stringify([key, ...saved()].slice(0, 20))); } catch { /* shown again next time */ } }
      note.remove?.();
    } }, icon("close", { size: 14 })));
  return note;
}
