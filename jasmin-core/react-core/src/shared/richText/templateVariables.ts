/**
 * Template variables in the email-template editor.
 *
 * An inserted variable (e.g. ``user.first_name``) shows as a read-only chip
 * with a human-friendly label (``Vorname Mitglied``):
 * ``<span class="email-tpl-var" data-var="user.first_name" contenteditable="false">Vorname Mitglied</span>``.
 * On save, the chip turns back into its ``{{ user.first_name }}`` placeholder
 * so the backend renderer can substitute it.
 */
import { mergeAttributes, Node } from "@tiptap/react";

export const TemplateVariable = Node.create({
  name: "tplVar",
  group: "inline",
  inline: true,
  atom: true,

  addAttributes() {
    return {
      name: {
        default: "",
        parseHTML: (element) => element.getAttribute("data-var") ?? "",
        renderHTML: (attributes) => ({ "data-var": attributes.name }),
      },
      label: {
        default: "",
        parseHTML: (element) => element.textContent,
        rendered: false,
      },
    };
  },

  parseHTML() {
    return [{ tag: "span.email-tpl-var[data-var]" }];
  },

  renderHTML({ node, HTMLAttributes }) {
    const { name, label } = node.attrs as { name: string; label: string };
    return [
      "span",
      mergeAttributes({ class: "email-tpl-var" }, HTMLAttributes, {
        contenteditable: "false",
      }),
      label || `{{ ${name} }}`,
    ];
  },

  renderText({ node }) {
    return `{{ ${(node.attrs as { name: string }).name} }}`;
  },
});

/**
 * ``html`` parsed, with every chip replaced by its ``{{ name }}`` placeholder.
 * The chip is found as an element, whatever it holds. DOMParser's document
 * has no browsing context: nothing in the HTML loads or runs.
 */
function parseWithPlaceholders(html: string): Document {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("span.email-tpl-var[data-var]").forEach((chip) => {
    chip.replaceWith(`{{ ${chip.getAttribute("data-var")} }}`);
  });
  return doc;
}

/**
 * Convert chips in editor HTML back to raw ``{{ name }}`` placeholders.
 * Use this before saving / previewing.
 */
export function chipsToPlaceholders(html: string): string {
  if (!html) return html;
  return parseWithPlaceholders(html).body.innerHTML;
}

/**
 * Convert raw ``{{ name }}`` placeholders into chip HTML using a label
 * lookup. Use this when loading content into the editor.
 */
export function placeholdersToChips(
  html: string,
  labels: Record<string, string>,
): string {
  if (!html) return html;
  return html.replace(/\{\{\s*([\w.]+)\s*\}\}/g, (_m, name: string) => {
    const label = labels[name] || `{{ ${name} }}`;
    // Escape for HTML — labels are plain text from the backend registry.
    const safe = label
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    return `<span class="email-tpl-var" data-var="${name}" contenteditable="false">${safe}</span>`;
  });
}

/**
 * Convert a plain-text value (with ``{{ name }}`` placeholders) to chip
 * HTML — used by the single-line subject editor.
 */
export function plainTextToChips(
  text: string,
  labels: Record<string, string>,
): string {
  if (!text) return "";
  const escaped = text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
  return placeholdersToChips(escaped, labels);
}

/**
 * Convert chip HTML from the single-line subject editor back to a
 * plain-text value with ``{{ name }}`` placeholders.
 */
export function chipsToPlainText(html: string): string {
  if (!html) return "";
  // The browser's parser decodes every entity exactly once, so a typed
  // "&lt;" stays "&lt;", and no markup survives in textContent.
  const doc = parseWithPlaceholders(html);
  doc.querySelectorAll("br").forEach((lineBreak) => lineBreak.replaceWith(" "));
  doc.querySelectorAll("p + p").forEach((paragraph) => paragraph.prepend(" "));
  return (doc.body.textContent ?? "").replace(/ /g, " ").trim();
}
