/**
 * Quill custom embed blot used by the email-template editor.
 *
 * Renders inserted template variables (e.g. ``user.first_name``) as
 * read-only "chips" displaying a human-friendly label
 * (``Vorname Mitglied``). On save, the chip is converted back to its
 * raw ``{{ user.first_name }}`` placeholder so the backend renderer can
 * substitute it.
 *
 * Importing this module registers the blot with Quill (side-effect).
 */
import { Quill } from "react-quill-new";

const Embed: any = Quill.import("blots/embed");

interface VariableValue {
  name: string;
  label: string;
}

class VariableBlot extends Embed {
  static blotName = "tplVar";
  static tagName = "span";
  static className = "email-tpl-var";

  static create(value: VariableValue) {
    const node: HTMLElement = super.create(value);
    node.setAttribute("data-var", value.name);
    node.setAttribute("contenteditable", "false");
    node.textContent = value.label || `{{ ${value.name} }}`;
    return node;
  }

  static value(node: HTMLElement): VariableValue {
    return {
      name: node.getAttribute("data-var") || "",
      label: node.textContent || "",
    };
  }
}

Quill.register(VariableBlot, true);

/**
 * ``html`` parsed, with every chip replaced by its ``{{ name }}`` placeholder.
 * Quill wraps a chip's label in markup of its own, so the chip is found as an
 * element, whatever it holds. DOMParser's document has no browsing context:
 * nothing in the HTML loads or runs.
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
