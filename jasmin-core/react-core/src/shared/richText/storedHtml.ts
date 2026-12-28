/**
 * The HTML the rich-text editor loads and saves.
 *
 * Stored HTML is free text from the API, so it is sanitized before the editor
 * reads it. Texts written with Quill, the earlier editor, come in two list
 * shapes: the semantic one (``<ol>`` / ``<ul>``, a deeper level nested in its
 * parent ``<li>``), which the editor reads as it is, and the editing-surface
 * one, which puts every item in one ``<ol>``, marks the kind on the item
 * (``<li data-list="bullet">``) and the depth as a ``ql-indent-N`` class. Read
 * as it is, every bullet of that shape would turn into a number on the next
 * save, so it is nested into the semantic shape first.
 *
 * A blank line is stored as ``<p><br></p>``, which every page and PDF that
 * prints stored text shows as an empty line. The editor writes it as an empty
 * ``<p></p>``, which a browser collapses to nothing, and reads ``<p><br></p>``
 * as a line holding a line break, which shows two lines high.
 *
 * A page that shows stored HTML to its readers takes it through
 * ``toDisplayHtml``, which keeps formatting only.
 */
import DOMPurify, { type DOMPurify as Purifier } from "dompurify";

const QUILL_INDENT = /\bql-indent-(\d+)\b/;

interface OpenList {
  list: HTMLElement;
  /** The item a deeper list goes into. */
  item?: HTMLElement;
}

function openList(
  parent: OpenList | undefined,
  tag: "ol" | "ul",
  nested: DocumentFragment,
): OpenList {
  const doc = nested.ownerDocument;
  const list = doc.createElement(tag);
  if (parent) {
    parent.item ??= parent.list.appendChild(doc.createElement("li"));
    parent.item.append(list);
  } else {
    nested.append(list);
  }
  return { list };
}

function nestQuillList(list: Element, nested: DocumentFragment) {
  const open: OpenList[] = [];
  for (const item of Array.from(list.children)) {
    if (!(item instanceof HTMLElement)) continue;
    const depth = Number(QUILL_INDENT.exec(item.className)?.[1] ?? 0);
    const kind = item.getAttribute("data-list");
    // Checklist items (``checked`` / ``unchecked``) become bullets.
    const ordered = kind ? kind === "ordered" : list.localName === "ol";
    const tag = ordered ? "ol" : "ul";
    open.length = Math.min(open.length, depth + 1);
    if (open[depth]?.list.localName !== tag) {
      open.length = Math.min(open.length, depth);
    }
    while (open.length <= depth) {
      open.push(openList(open.at(-1), tag, nested));
    }
    item.querySelectorAll(".ql-ui").forEach((marker) => marker.remove());
    item.removeAttribute("data-list");
    item.removeAttribute("class");
    // The loop above leaves an open list at ``depth``.
    const level = open[depth]!;
    level.list.append(item);
    level.item = item;
  }
}

/** ``html`` with the editing-surface lists nested into semantic ones. */
export function nestQuillLists(html: string): string {
  if (!html.includes("data-list")) return html;
  // DOMParser's document has no browsing context: nothing in it loads or runs.
  const doc = new DOMParser().parseFromString(html, "text/html");
  for (const list of Array.from(doc.body.querySelectorAll("ol, ul"))) {
    if (!list.querySelector(":scope > li[data-list]")) continue;
    const nested = doc.createDocumentFragment();
    nestQuillList(list, nested);
    list.replaceWith(nested);
  }
  return doc.body.innerHTML;
}

// The tags of the backend's two allowlists (``apps/shared/html_sanitizer.py``):
// what the editor writes, and the layout a text written elsewhere may bring.
// No form control, image, frame or ``<style>``.
const DISPLAY_TAGS = [
  "p", "br", "hr", "div", "span",
  "h1", "h2", "h3", "h4", "h5", "h6",
  "strong", "em", "b", "i", "u", "s",
  "ol", "ul", "li", "a",
  "table", "thead", "tbody", "tr", "th", "td",
];
const DISPLAY_ATTRIBUTES = ["href", "rel", "style", "start", "colspan", "rowspan"];

/** The text and background colour of a style value, the only declarations a
 * shown text keeps: any other can move an element over the page around it. */
function colourDeclarations(style: string, doc: Document): string {
  const probe = doc.createElement("span");
  probe.setAttribute("style", style);
  const { color, backgroundColor } = probe.style;
  return [
    color && `color: ${color}`,
    backgroundColor && `background-color: ${backgroundColor}`,
  ]
    .filter(Boolean)
    .join("; ");
}

let displayPurifier: Purifier | undefined;

// An instance of its own: a hook on the shared one would run for every other
// ``DOMPurify.sanitize`` call too.
function getDisplayPurifier(): Purifier {
  if (!displayPurifier) {
    displayPurifier = DOMPurify(window);
    displayPurifier.addHook("uponSanitizeAttribute", (node, attribute) => {
      if (attribute.attrName !== "style") return;
      const kept = colourDeclarations(attribute.attrValue, node.ownerDocument);
      if (kept) attribute.attrValue = kept;
      else attribute.keepAttr = false;
    });
  }
  return displayPurifier;
}

/**
 * Stored HTML as a page shows it to its readers: formatting and links only.
 * A stored text may hold more than the editor writes: a consent document's
 * body is kept as it was agreed to.
 */
export function toDisplayHtml(stored: string): string {
  return getDisplayPurifier().sanitize(nestQuillLists(stored), {
    ALLOWED_TAGS: DISPLAY_TAGS,
    ALLOWED_ATTR: DISPLAY_ATTRIBUTES,
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
  });
}

/** Stored HTML as the editor reads it. */
export function toEditorHtml(stored: string): string {
  return nestQuillLists(DOMPurify.sanitize(stored))
    .replace(/<p><br\s*\/?><\/p>/gi, "<p></p>")
    .replace(/<li><br\s*\/?>(?=<\/li>|<[ou]l[\s>])/gi, "<li>");
}

// An item's only paragraph, followed by the item's end or a nested list.
const ITEM_PARAGRAPH = /<li><p>((?:(?!<\/?p[\s>]).)*?)<\/p>(?=<\/li>|<[ou]l[\s>])/gs;

/**
 * The editor's HTML as it is stored. The editor puts an item's text in a
 * paragraph (``<li><p>…</p></li>``); stored, an item with one paragraph keeps
 * its text bare, as the pages, PDFs and emails that print stored text expect:
 * none of them takes a paragraph's spacing out of a list.
 */
export function fromEditorHtml(html: string): string {
  return html
    .replaceAll("<p></p>", "<p><br></p>")
    .replace(ITEM_PARAGRAPH, "<li>$1");
}

const LINK_SCHEMES = /^(https?|mailto|tel|sms):/i;
/** Whether a link address starts with a scheme, any scheme. */
export const ANY_SCHEME = /^[a-z][a-z0-9+.-]*:/i;

/**
 * Whether a link may point at ``url``: one of the schemes the backend's
 * rich-text allowlist keeps, or an address without a scheme. Browsers skip
 * whitespace and control characters in a scheme, so they don't count here
 * either.
 */
export function isAllowedLink(url: string): boolean {
  const compact = Array.from(url)
    .filter((char) => char > " " && char.trim() !== "")
    .join("");
  return LINK_SCHEMES.test(compact) || !ANY_SCHEME.test(compact);
}
