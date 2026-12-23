import layoutDocument from "@react-pdf/layout";
import { type DocumentProps, Font, pdf } from "@react-pdf/renderer";
import type { ReactElement } from "react";

/**
 * Lays a document out with the real react-pdf engine and its fonts, and gives
 * each page's text in lower case with single spaces, as printed (capitals by
 * ``textTransform`` included), so a test can read what lands on which page: a long list's
 * rows on later pages, the column labels repeated over them.
 */

interface LaidOutNode {
  type: string;
  box?: { width: number };
  lines?: { string: string; xAdvance: number }[];
  children?: LaidOutNode[];
}

// The engine takes the font store as a second argument its typings leave out.
const layOut = layoutDocument as unknown as (
  document: unknown,
  fontStore: typeof Font,
) => Promise<LaidOutNode>;

const textOf = (node: LaidOutNode): string =>
  node.type === "TEXT"
    ? (node.lines ?? []).map((line) => line.string).join(" ")
    : (node.children ?? []).map(textOf).join(" ");

const textsOf = (node: LaidOutNode): LaidOutNode[] =>
  node.type === "TEXT" ? [node] : (node.children ?? []).flatMap(textsOf);

/** Every text of the document in the lines it is printed in, and whether one
 *  of them is wider than the text's box. */
export async function printedTexts(
  document: ReactElement<DocumentProps>,
): Promise<{ lines: string[]; overflows: boolean }[]> {
  const { container } = pdf(document);
  return textsOf(await layOut(container.document, Font)).map(({ lines = [], box }) => ({
    lines: lines.map((line) => line.string.replace(/\s+/g, " ").trim()),
    overflows: lines.some((line) => line.xAdvance > (box?.width ?? 0) + 0.01),
  }));
}

export async function pageTexts(
  document: ReactElement<DocumentProps>,
): Promise<string[]> {
  const { container } = pdf(document);
  const laidOut = await layOut(container.document, Font);
  return (laidOut.children ?? []).map((page) =>
    textOf(page).replace(/\s+/g, " ").toLowerCase(),
  );
}
