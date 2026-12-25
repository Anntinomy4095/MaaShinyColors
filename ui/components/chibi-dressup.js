import { h, icon } from "./dom.js";
import {
  ACCESSORY_CATEGORIES,
  defaultWardrobeSelection,
  validateWardrobeSelection,
  saveWardrobe,
  clearWardrobe,
  randomValidMix,
} from "./chibi-wardrobe.js";

const PAGE_SIZE = 6;
const TABS = [
  { key: "full", label: "整套" },
  { key: "head", label: "发型" },
  { key: "body", label: "服装" },
  { key: "acc", label: "头饰" },
];

export function createChibiDressup(onApply, random = Math.random, onLayout = () => {}) {
  let actor = null;
  let lastCharKey = null;
  let activeTab = "full";
  let bodyScope = "self";
  let bodyCharKey = "";
  let accCat = "hat";
  let renderSeq = 0;
  const pages = {
    full: 0,
    head: 0,
    bodySelf: 0,
    bodyChars: 0,
    bodyCharOutfits: 0,
    acc: 0,
  };

  const title = h("span", { class: "chibi-dressup-title" });
  const randomBtn = h("button", {
    class: "btn btn-small", type: "button", title: "随机组合可行搭配",
    onclick: () => {
      if (!actor?.mixAllowed) return;
      const next = randomValidMix(actor.catalog, actor.key, random, { crossCharacter: bodyScope === "all" });
      if (next) apply(next);
    },
  }, "随机");
  const resetBtn = h("button", {
    class: "btn btn-small", type: "button", title: "还原为整套搭配",
    onclick: () => {
      if (!actor) return;
      const char = actor.catalog.byCharacter[actor.key];
      const base = char?.outfits?.[0];
      if (!base) return;
      apply(defaultWardrobeSelection(base), false);
    },
  }, "还原");
  const head = h("div", { class: "chibi-dressup-head" },
    title,
    h("div", { class: "chibi-dressup-actions" }, randomBtn, resetBtn));
  const tabBar = h("div", { class: "segmented chibi-dressup-tabs", role: "tablist", "aria-label": "换装分区" });
  const notice = h("div", { class: "chibi-dressup-notice", role: "status", hidden: true });
  const toolbar = h("div", { class: "chibi-dressup-toolbar", hidden: true });
  const content = h("div", { class: "chibi-dressup-body" });
  const pageCount = h("span", { class: "muted small num", "aria-live": "polite" });
  const pagerArrow = (label, direction, delta) => h("button", {
    class: `icon-btn chibi-page-${direction}`, type: "button", "aria-label": label,
    onclick: () => turnPage(delta),
  }, icon("chevron"));
  const prevBtn = pagerArrow("上一页", "previous", -1);
  const nextBtn = pagerArrow("下一页", "next", 1);
  const pager = h("div", { class: "chibi-pager chibi-dressup-pager", hidden: true }, prevBtn, pageCount, nextBtn);

  const panel = h("div", {
    class: "task-menu chibi-settings chibi-dressup", id: "chibi-dressup", popover: "auto",
    role: "group", "aria-label": "自由换装",
  }, head, tabBar, notice, toolbar, content, pager);

  let currentPageKey = "full";
  let currentTotalPages = 1;

  function setNotice(text = "") {
    notice.textContent = text;
    notice.hidden = !text;
  }

  let applySeq = 0;
  async function apply(candidate, persist = true) {
    if (!actor) return;
    const verdict = validateWardrobeSelection(actor.catalog, actor.key, candidate);
    if (!verdict.valid) {
      setNotice(verdict.reason || "该组合不可行");
      onLayout();
      return;
    }
    setNotice("");
    const key = actor.key;
    const seq = ++applySeq;
    let result;
    try {
      result = await onApply(verdict.selection);
    } catch {
      result = { ok: false, reason: "换装失败" };
    }
    if (seq !== applySeq || key !== actor?.key) return;
    if (result?.ok === false || result === false) {
      setNotice(result?.reason || "换装失败");
      onLayout();
    } else if (persist) {
      saveWardrobe(key, verdict.selection);
    } else {
      clearWardrobe(key);
    }
  }

  function turnPage(delta) {
    const next = Math.max(0, Math.min(currentTotalPages - 1, (pages[currentPageKey] || 0) + delta));
    if (next === pages[currentPageKey]) return;
    pages[currentPageKey] = next;
    render();
  }

  function paginate(items, pageKey, focusIndex = -1) {
    currentPageKey = pageKey;
    const totalPages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
    currentTotalPages = totalPages;
    if (pages[pageKey] === undefined || pages[pageKey] === null) {
      pages[pageKey] = focusIndex >= 0 ? Math.floor(focusIndex / PAGE_SIZE) : 0;
    }
    const page = Math.max(0, Math.min(totalPages - 1, pages[pageKey]));
    pages[pageKey] = page;
    prevBtn.disabled = page === 0;
    nextBtn.disabled = page >= totalPages - 1;
    pageCount.textContent = `${page + 1} / ${totalPages}`;
    pager.hidden = totalPages <= 1;
    return items.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  }

  function hidePager() {
    currentTotalPages = 1;
    pager.hidden = true;
  }

  function setToolbar(...nodes) {
    const visible = nodes.filter(Boolean);
    toolbar.hidden = !visible.length;
    toolbar.replaceChildren(...visible);
  }

  function makeVisualCard({
    square = false,
    loadThumb,
    label,
    titleText,
    badgeText = "",
    badgeClass = "",
    selected = false,
    disabled = false,
    onclick,
    seq,
  }) {
    const image = h("img", { alt: "", hidden: true });
    if (typeof loadThumb === "function") {
      Promise.resolve().then(() => loadThumb()).then(url => {
        if (!url || seq !== renderSeq) return;
        image.src = url;
        image.hidden = false;
      }).catch(() => {});
    }
    const badge = badgeText
      ? h("span", { class: `chibi-card-badge ${badgeClass}`, text: badgeText })
      : null;
    const art = h("span", { class: `chibi-card-art${square ? " is-square" : ""}` }, image, badge);
    return h("button", {
      class: `chibi-card${selected ? " is-on" : ""}`,
      type: "button",
      disabled,
      "aria-pressed": String(Boolean(selected)),
      title: titleText || label,
      onclick,
    }, art, h("span", { class: "chibi-card-label", text: label }));
  }

  function outfitBadge(outfit, disabled) {
    if (disabled) return { text: "不可", cls: "is-lock" };
    if (outfit.category === "fes") return { text: "FES", cls: "is-fes" };
    return { text: "", cls: "" };
  }

  function renderTabs() {
    tabBar.replaceChildren(...TABS.map(tab => h("button", {
      class: `segment${activeTab === tab.key ? " is-selected" : ""}`,
      type: "button",
      role: "tab",
      "aria-selected": String(activeTab === tab.key),
      onclick: () => { activeTab = tab.key; render(); },
    }, tab.label)));
  }

  function renderFull(char, sel, seq) {
    setToolbar();
    const visible = paginate(char.outfits, "full");
    const grid = h("div", { class: "chibi-card-grid" }, ...visible.map(outfit => {
      const selected = sel.head === outfit.id && sel.body === outfit.id
        && !sel.hiddenAccessories.length && !sel.overlayAccessories.length;
      const badge = outfitBadge(outfit, false);
      return makeVisualCard({
        seq,
        loadThumb: actor.thumbOutfit ? () => actor.thumbOutfit(outfit) : null,
        label: outfit.shortLabel,
        titleText: outfit.label,
        badgeText: badge.text,
        badgeClass: badge.cls,
        selected,
        disabled: false,
        onclick: () => apply(defaultWardrobeSelection(outfit)),
      });
    }));
    content.replaceChildren(grid);
  }

  function renderHead(char, sel, seq) {
    setToolbar();
    const visible = paginate(char.outfits, "head");
    const bodyOutfit = actor.catalog.outfitsById[sel.body];
    const grid = h("div", { class: "chibi-card-grid" }, ...visible.map(outfit => {
      const selected = sel.head === outfit.id;
      const nextBody = !outfit.canHead ? outfit.id : (bodyOutfit?.canBody ? sel.body : outfit.id);
      const disabled = !outfit.canHead;
      const badge = outfitBadge(outfit, disabled);
      return makeVisualCard({
        seq,
        square: true,
        loadThumb: actor.thumbHead ? () => actor.thumbHead(outfit) : null,
        label: outfit.shortLabel,
        titleText: disabled ? (outfit.headReason || "该发型不可拆换") : outfit.label,
        badgeText: badge.text,
        badgeClass: badge.cls,
        selected,
        disabled,
        onclick: () => {
          const validHidden = sel.hiddenAccessories.filter(cat =>
            outfit.accessories.some(acc => acc.category === cat && acc.canToggle));
          apply({
            head: outfit.id,
            body: nextBody,
            hiddenAccessories: validHidden,
            overlayAccessories: outfit.canHead ? sel.overlayAccessories : [],
          });
        },
      });
    }));
    content.replaceChildren(grid);
  }

  function renderBody(char, sel, seq) {
    const scopeBar = h("div", { class: "segmented chibi-scope-bar" },
      h("button", {
        class: `segment${bodyScope === "self" ? " is-selected" : ""}`, type: "button",
        onclick: () => { bodyScope = "self"; render(); },
      }, "本角色"),
      h("button", {
        class: `segment${bodyScope === "all" ? " is-selected" : ""}`, type: "button",
        onclick: () => { bodyScope = "all"; render(); },
      }, "其他角色"));

    const headOutfit = actor.catalog.outfitsById[sel.head];
    const headBlocked = headOutfit && !headOutfit.canHead;

    if (bodyScope === "self") {
      setToolbar(scopeBar);
      const visible = paginate(char.outfits, "bodySelf");
      const grid = h("div", { class: "chibi-card-grid" }, ...visible.map(outfit => {
        const sameAsHead = outfit.id === sel.head;
        const disabled = !sameAsHead && (!outfit.canBody || headBlocked);
        const reason = !outfit.canBody ? outfit.bodyReason : (headBlocked ? headOutfit.headReason : null);
        const badge = outfitBadge(outfit, disabled);
        return makeVisualCard({
          seq,
          loadThumb: actor.thumbOutfit ? () => actor.thumbOutfit(outfit) : null,
          label: outfit.shortLabel,
          titleText: disabled ? (reason || "不可用") : outfit.label,
          badgeText: badge.text,
          badgeClass: badge.cls,
          selected: sel.body === outfit.id,
          disabled,
          onclick: () => apply({ ...sel, body: outfit.id }),
        });
      }));
      content.replaceChildren(grid);
      return;
    }

    if (!bodyCharKey || !actor.catalog.byCharacter[bodyCharKey]) {
      bodyCharKey = "";
      setToolbar(scopeBar);
      const charList = Object.values(actor.catalog.byCharacter).filter(c => c.canMix);
      const visibleChars = paginate(charList, "bodyChars");
      const activeBodyChar = actor.catalog.outfitsById[sel.body]?.character;
      const grid = h("div", { class: "chibi-card-grid" }, ...visibleChars.map(c => makeVisualCard({
        seq,
        square: true,
        loadThumb: actor.portrait ? () => actor.portrait({ key: c.key, name: c.name }) : null,
        label: c.name,
        titleText: c.name,
        selected: activeBodyChar === c.key,
        disabled: false,
        onclick: () => {
          bodyCharKey = c.key;
          pages.bodyCharOutfits = 0;
          render();
        },
      })));
      content.replaceChildren(grid);
      return;
    }

    const pickedChar = actor.catalog.byCharacter[bodyCharKey];
    const backRow = h("div", { class: "chibi-subchar-bar" },
      h("button", {
        class: "btn btn-small", type: "button",
        onclick: () => { bodyCharKey = ""; render(); },
      }, "← 换角色"),
      h("span", { class: "chibi-subchar-name", text: pickedChar.name }));
    setToolbar(scopeBar, backRow);
    const visible = paginate(pickedChar.outfits, "bodyCharOutfits");
    const grid = h("div", { class: "chibi-card-grid" }, ...visible.map(outfit => {
      const sameAsHead = outfit.id === sel.head;
      const disabled = !sameAsHead && (!outfit.canBody || headBlocked);
      const reason = !outfit.canBody ? outfit.bodyReason : (headBlocked ? headOutfit.headReason : null);
      const badge = outfitBadge(outfit, disabled);
      return makeVisualCard({
        seq,
        loadThumb: actor.thumbOutfit ? () => actor.thumbOutfit(outfit) : null,
        label: outfit.shortLabel,
        titleText: disabled ? (reason || "不可用") : `${outfit.characterName} · ${outfit.label}`,
        badgeText: badge.text,
        badgeClass: badge.cls,
        selected: sel.body === outfit.id,
        disabled,
        onclick: () => apply({ ...sel, body: outfit.id }),
      });
    }));
    content.replaceChildren(grid);
  }

  function renderAcc(char, sel, seq) {
    const headOutfit = actor.catalog.outfitsById[sel.head];
    const ownRow = h("div", { class: "chibi-acc-own" },
      h("span", { class: "chibi-subhead", text: "自带" }),
      !headOutfit?.accessories?.length
        ? h("span", { class: "chibi-empty-inline", text: "无" })
        : h("div", { class: "chip-row chibi-acc-chips" }, ...headOutfit.accessories.map(acc => {
          const hidden = sel.hiddenAccessories.includes(acc.category);
          return h("button", {
            class: `chip${hidden ? "" : " is-on"}`,
            type: "button",
            disabled: !acc.canToggle,
            "aria-pressed": String(!hidden),
            title: acc.canToggle ? (hidden ? `显示${acc.label}` : `隐藏${acc.label}`) : (acc.reason || "禁止调整"),
            onclick: () => {
              const nextHidden = hidden
                ? sel.hiddenAccessories.filter(c => c !== acc.category)
                : [...sel.hiddenAccessories, acc.category];
              apply({ ...sel, hiddenAccessories: nextHidden });
            },
          }, acc.label);
        })));

    const equippedCats = new Set(
      sel.overlayAccessories
        .map(id => actor.catalog.accessoriesById[id]?.category)
        .filter(Boolean),
    );
    const catBar = h("div", { class: "segmented chibi-acc-cats", role: "tablist", "aria-label": "头饰类别" },
      ...ACCESSORY_CATEGORIES.map(cat => h("button", {
        class: `segment${accCat === cat.key ? " is-selected" : ""}`,
        type: "button",
        role: "tab",
        "aria-selected": String(accCat === cat.key),
        onclick: () => { accCat = cat.key; pages.acc = 0; render(); },
      }, cat.label, equippedCats.has(cat.key) ? h("span", { class: "chibi-cat-dot", "aria-hidden": "true" }) : null)));

    setToolbar(ownRow, catBar);

    if (headOutfit && !headOutfit.canHead) {
      hidePager();
      content.replaceChildren(h("div", { class: "chibi-empty", text: headOutfit.headReason || "当前发型禁止叠加头饰" }));
      return;
    }

    const items = actor.catalog.allAccessories
      .filter(item => item.category === accCat)
      .sort((a, b) => Number(b.character === char.key) - Number(a.character === char.key));

    if (!items.length) {
      hidePager();
      content.replaceChildren(h("div", { class: "chibi-empty", text: "本机暂无该类头饰" }));
      return;
    }

    const visible = paginate(items, "acc");
    const grid = h("div", { class: "chibi-card-grid" }, ...visible.map(item => {
      const selected = sel.overlayAccessories.includes(item.id);
      const disabled = !item.canOverlay;
      const isSelf = item.character === char.key;
      return makeVisualCard({
        seq,
        square: true,
        loadThumb: actor.thumbAccessory ? () => actor.thumbAccessory(item) : null,
        label: isSelf ? item.shortLabel : item.characterName,
        titleText: disabled ? (item.reason || "禁止叠加") : `${item.characterName} · ${item.outfitLabel}`,
        badgeText: disabled ? "不可" : "",
        badgeClass: disabled ? "is-lock" : "",
        selected,
        disabled,
        onclick: () => {
          let next = sel.overlayAccessories.filter(id => {
            const other = actor.catalog.accessoriesById[id];
            return other && other.category !== item.category;
          });
          if (!selected) next = [...next, item.id];
          apply({ ...sel, overlayAccessories: next });
        },
      });
    }));
    content.replaceChildren(grid);
  }

  function render() {
    if (!actor?.catalog) return;
    const char = actor.catalog.byCharacter[actor.key];
    if (!char) return;
    const seq = ++renderSeq;
    title.textContent = char.name;
    randomBtn.disabled = !actor.mixAllowed;
    renderTabs();
    const sel = actor.wardrobe || defaultWardrobeSelection(char.outfits[0]);
    if (activeTab === "full") renderFull(char, sel, seq);
    else if (activeTab === "head") renderHead(char, sel, seq);
    else if (activeTab === "body") renderBody(char, sel, seq);
    else renderAcc(char, sel, seq);
    onLayout();
  }

  function syncCharacter(nextActor) {
    actor = nextActor;
    if (nextActor?.key && nextActor.key !== lastCharKey) {
      lastCharKey = nextActor.key;
      pages.full = 0;
      pages.head = 0;
      pages.bodySelf = 0;
      pages.acc = 0;
      bodyCharKey = "";
    }
  }

  return {
    panel,
    show(nextActor) {
      syncCharacter(nextActor);
      setNotice("");
      render();
    },
    sync(nextActor) {
      syncCharacter(nextActor);
      if (panel.matches?.(":popover-open")) render();
    },
  };
}
