import { ShareTypeVariationSizeEnum } from "@shared/api/generated/models";

/** A small table cell's padding left and right, in em. */
const CELL_PADDING = 1.5;

const SIZE_CODES = new Set<string>(Object.values(ShareTypeVariationSizeEnum));

/**
 * A character's width in em, as bold text in a wide font needs it. The page's
 * font depends on the system, so this is a rough estimate; the printed lists
 * have a table of their own for the Inter they embed (`shareSizeText.tsx`).
 */
function characterWidth(character: string): number {
  if (/[fijlrtI.,:;'|() -]/.test(character)) return 0.4;
  if (/[mwMW@%]/.test(character)) return 0.95;
  if (/[A-ZÄÖÜ0-9]/.test(character)) return 0.75;
  return 0.62;
}

/**
 * About how wide `text` is on one line, in em. An estimate on the wide side:
 * a table's columns are laid out from their configured widths, before any
 * text of theirs could be measured.
 */
export function textWidth(text: string | null | undefined): number {
  return [...(text ?? "")].reduce(
    (width, character) => width + characterWidth(character),
    0,
  );
}

/**
 * The width of each of the `columns` columns standing under one text or cell
 * of `contentWidth` em: `minWidth`, or more where the content needs it.
 */
export function columnWidthFor(
  minWidth: string,
  contentWidth: number,
  columns = 1,
): string {
  const needed =
    contentWidth > 0 ? (contentWidth + CELL_PADDING) / Math.max(columns, 1) : 0;
  return needed > parseFloat(minWidth)
    ? `${Math.ceil(needed * 10) / 10}em`
    : minWidth;
}

/**
 * The width of a column that shows sizes by their names: the width it has for
 * the size codes, or more where the longest name needs it to stand on one
 * line. The table's scroll width follows its columns, so a table that gets too
 * wide scrolls sideways.
 */
export function widthForNames(
  minWidth: string,
  names: readonly (string | null | undefined)[],
  {
    besideName = 0,
    columns = 1,
    maxWidth,
  }: {
    /** What stands beside the name in its cell, such as a button, in em. */
    besideName?: number;
    /** How many columns the name heads. */
    columns?: number;
    /** The widest the column gets; a longer name wraps. */
    maxWidth?: string;
  } = {},
): string {
  const longest = names.reduce((width, name) => Math.max(width, textWidth(name)), 0);
  const width = columnWidthFor(minWidth, longest > 0 ? longest + besideName : 0, columns);
  return maxWidth && parseFloat(width) > parseFloat(maxWidth) ? maxWidth : width;
}

/**
 * Those of the backend's variation strings that end in a size's name, as
 * "Gemüse - Familienkiste" does, and not in a size code, as "Gemüse - M" does.
 */
export function withSizeName(
  variationStrings: readonly (string | null | undefined)[],
): string[] {
  return variationStrings.filter((text): text is string => {
    const [, ...afterFirst] = (text ?? "").split(/ [-–] /);
    const last = afterFirst.at(-1);
    return last !== undefined && !SIZE_CODES.has(last);
  });
}
