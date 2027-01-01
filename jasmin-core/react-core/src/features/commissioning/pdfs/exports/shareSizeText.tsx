/* eslint-disable react-refresh/only-export-components --
   react-pdf renders the documents built from these blocks to a file on
   demand, not into the page, so there is no mounted component for Fast
   Refresh to keep. */
import { Text } from "@react-pdf/renderer";
import type { Styles } from "@react-pdf/renderer";
import type { TFunction } from "i18next";

import { ShareTypeVariationSizeEnum } from "@shared/api/generated/models";
import { getShareTypeVariationSizeLabelPure } from "@hooks/useShareTypeVariationSizeOptions";

/**
 * Prints a share size's name on the sheets, whose type is set for a code of
 * one or two letters: the name in the largest type in which it fits its
 * room, broken between words. A bare code prints in the sheet's own style.
 */

type Style = Styles[string];

const MIN_FONT_SIZE = 6;
const FONT_SIZE_STEP = 0.25;

// How wide Inter Bold sets a character, in parts of the font size, rounded up
// to 0.02. The lighter weights run narrower, so a text in any of them fits
// the width estimated here. A fixed table, because a document is built before
// react-pdf has loaded the fonts.
const CHARACTER_WIDTHS = new Map(
  (
    [
      [0.28, " ,.:;ijl"],
      [0.3, "I"],
      [0.34, "!'’·"],
      [0.38, "t|"],
      [0.4, "()/[]f"],
      [0.42, "r"],
      [0.52, "–„"],
      [0.56, '"?“”'],
      [0.58, "Lsz"],
      [0.6, "FJacekvx"],
      [0.62, "Eoy"],
      [0.64, "bdghnpqu"],
      [0.66, "#$*+-0123456789<=>PRSß×"],
      [0.68, "&BTZ"],
      [0.72, "K€"],
      [0.74, "CDXY"],
      [0.76, "AGHUV"],
      [0.78, "NOQ"],
      [0.86, "w"],
      [0.92, "mæ½¼"],
      [0.94, "M"],
      [1.04, "%@WŒœÆ—…"],
    ] as const
  ).flatMap(([width, characters]) =>
    [...characters].map((character) => [character, width] as const),
  ),
);
const OTHER_CHARACTER_WIDTH = 0.8;

/** The width of ``text`` in points, as a printed sheet sets it at most. */
export function estimatedTextWidth(text: string, fontSize: number): number {
  // An accented letter is as wide as its base letter.
  const letters = text.normalize("NFD").replace(/\p{M}/gu, "");
  return [...letters].reduce(
    (width, character) =>
      width + (CHARACTER_WIDTHS.get(character) ?? OTHER_CHARACTER_WIDTH) * fontSize,
    0,
  );
}

/** What stays together on a line: a word, also up to its own hyphen. */
const unbrokenParts = (text: string): string[] =>
  text.match(/[^\s-]*-+|[^\s-]+|\s+/g) ?? [];

/** The width of the text's longest word: the least room it needs. */
export const longestWordWidth = (text: string, fontSize: number): number =>
  Math.max(
    0,
    ...unbrokenParts(text).map((part) => estimatedTextWidth(part, fontSize)),
  );

/** ``word`` in the fewest pieces of even length that each fit, so that no
 *  single letter is left for the last line. */
function evenPieces(word: string, fits: (piece: string) => boolean): string[] {
  const characters = [...word];
  for (let count = 1; count < characters.length; count += 1) {
    const length = Math.ceil(characters.length / count);
    const pieces = Array.from({ length: count }, (_, index) =>
      characters.slice(index * length, (index + 1) * length).join(""),
    );
    if (pieces.every(fits)) return pieces;
  }
  return characters;
}

/** ``text`` in lines no wider than ``width``. Only a word that has no room on
 *  a line of its own is broken inside. */
function linesOf(text: string, width: number, fontSize: number): string[] {
  const fits = (line: string) => estimatedTextWidth(line.trim(), fontSize) <= width;
  const lines = [""];
  for (const piece of unbrokenParts(text).flatMap((part) => evenPieces(part, fits))) {
    const line = lines[lines.length - 1] + piece;
    if (fits(line)) lines[lines.length - 1] = line;
    else lines.push(piece);
  }
  return lines.map((line) => line.trim()).filter(Boolean);
}

/** The largest font size up to ``maxFontSize`` at which ``text`` fits
 *  ``width`` in two lines without breaking a word; where it needs more lines,
 *  the largest at which its longest word fits. */
export function fittingFontSize(
  text: string,
  width: number,
  maxFontSize: number,
): number {
  let wordsFitAt: number | null = null;
  for (
    let fontSize = maxFontSize;
    fontSize >= MIN_FONT_SIZE;
    fontSize -= FONT_SIZE_STEP
  ) {
    if (longestWordWidth(text, fontSize) > width) continue;
    wordsFitAt ??= fontSize;
    if (linesOf(text, width, fontSize).length <= 2) return fontSize;
  }
  return wordsFitAt ?? MIN_FONT_SIZE;
}

const SIZE_CODES = Object.values(ShareTypeVariationSizeEnum);

/** Whether a size is printed as a name. One that is called like a size code,
 *  "M" say, has the room the code has, and prints as the code does. */
export const printsAsName = (
  sizeName: string | null | undefined,
  t: TFunction,
): sizeName is string =>
  Boolean(sizeName) &&
  !SIZE_CODES.some(
    (code) =>
      code === sizeName ||
      getShareTypeVariationSizeLabelPure(code, t) === sizeName,
  );

/** Keeps react-pdf from breaking a word by its English syllables, which would
 *  print a hyphen the name doesn't have. */
export const keepWordsWhole = (word: string): string[] => [word];

/** A share's size, or a text that holds one, in a room ``width`` points wide.
 *  Where it holds a name (``named``), its font size fits that room. */
export function ShareSizeText({
  text,
  named,
  width,
  maxFontSize,
  style,
}: {
  text: string;
  named: boolean;
  width: number;
  /** The font size a name starts from. */
  maxFontSize: number;
  style: Style | Style[];
}) {
  if (!named) return <Text style={style}>{text}</Text>;
  const fontSize = fittingFontSize(text, width, maxFontSize);
  return (
    <Text
      style={[style, { fontSize }].flat()}
      hyphenationCallback={keepWordsWhole}
    >
      {/* No-break spaces, as react-pdf counts the line break itself as a
          character and would move a full line's last word down. */}
      {linesOf(text, width, fontSize)
        .map((line) => line.replace(/\s/g, "\u00a0"))
        .join("\n")}
    </Text>
  );
}
