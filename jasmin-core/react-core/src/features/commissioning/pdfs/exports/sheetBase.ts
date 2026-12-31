import { StyleSheet } from "@react-pdf/renderer";
import type { Styles } from "@react-pdf/renderer";
import { pdfTheme } from "./pdfTheme";
import "../registerFonts";

const { colors, spacing } = pdfTheme;
const { sheet } = colors;

/**
 * The look of the printed sheets: Inter, green ink, and green rules only where
 * they give a page its structure — under the head, under a table's column
 * labels, around a group — with fine grey rules between rows. The head carries
 * the farm, the sheet's title and its week; the foot says whom to tell when
 * something is wrong, and the page.
 *
 * Sizes are in points (an A4 page is 595 × 842 pt).
 */

// Room the absolutely placed footer takes at the page's foot: its offset from
// the edge, two lines of text and the gap above it.
const FOOTER_BOTTOM = 27;
const FOOTER_ROOM = FOOTER_BOTTOM + 42;

export const sheetStyles = StyleSheet.create({
  page: {
    fontFamily: "Inter",
    // Figures of equal width, so the amounts in a column line up.
    fontFeatureSettings: ["tnum"],
    fontSize: 9,
    paddingTop: spacing.page,
    paddingBottom: FOOTER_ROOM,
    paddingHorizontal: spacing.page,
    backgroundColor: colors.page,
    color: sheet.text,
  },

  // ─── Head ────────────────────────────────────────────────────────────────
  head: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 12,
  },
  // A logo keeps its proportions at the head's height; a wide one may take up
  // to three times that, and one wider still is fitted inside.
  logo: {
    height: 48,
    maxWidth: 144,
    objectFit: "contain",
    objectPosition: "left",
  },
  headMain: {
    flex: 1,
  },
  farmName: {
    fontSize: 8.25,
    fontWeight: 600,
    letterSpacing: 1,
    textTransform: "uppercase",
    color: sheet.secondary,
  },
  title: {
    marginTop: 4,
    fontSize: 24,
    fontWeight: 700,
    letterSpacing: -0.4,
    color: sheet.ink,
  },
  subtitle: {
    marginTop: 4,
    fontSize: 12,
    fontWeight: 500,
    color: sheet.text,
  },
  // The question a sheet hung at a station answers, such as who picks up what.
  question: {
    marginTop: 3,
    fontSize: 9,
    fontWeight: 700,
    letterSpacing: 1.1,
    textTransform: "uppercase",
    color: sheet.accent,
  },
  headWeek: {
    alignItems: "flex-end",
  },
  weekLabel: {
    fontSize: 8.25,
    fontWeight: 700,
    letterSpacing: 1.15,
    textTransform: "uppercase",
    color: sheet.accent,
  },
  week: {
    fontSize: 36,
    fontWeight: 600,
    lineHeight: 1,
    letterSpacing: -1,
    color: sheet.ink,
  },
  weekDay: {
    flexDirection: "row",
    gap: 6,
    marginTop: 6,
  },
  weekday: {
    fontSize: 9,
    fontWeight: 700,
    letterSpacing: 1.1,
    textTransform: "uppercase",
    color: sheet.ink,
  },
  date: {
    fontSize: 9,
    fontWeight: 500,
    color: sheet.secondary,
  },
  headRule: {
    marginTop: 12,
    marginBottom: 18,
    borderTopWidth: 1.5,
    borderTopColor: sheet.accent,
  },

  // ─── Foot ────────────────────────────────────────────────────────────────
  foot: {
    position: "absolute",
    bottom: FOOTER_BOTTOM,
    left: spacing.page,
    right: spacing.page,
    flexDirection: "row",
    alignItems: "flex-end",
    justifyContent: "space-between",
    gap: 18,
    paddingTop: 6,
    borderTopWidth: 0.75,
    borderTopColor: sheet.rowRule,
  },
  footMain: {
    flex: 1,
  },
  footLead: {
    fontSize: 9,
    fontWeight: 700,
    color: sheet.ink,
  },
  footText: {
    fontSize: 9,
    color: sheet.text,
  },
  footPlain: {
    fontSize: 8.25,
    color: sheet.secondary,
  },
  footPage: {
    fontSize: 7.5,
    color: sheet.faint,
  },

  // ─── Tables ──────────────────────────────────────────────────────────────
  // Rules sit under the rows — grey, the last one green — so a row that
  // starts a page leans on the repeated column labels' rule instead of
  // doubling it. A list gives its rows their height.
  columnLabels: {
    flexDirection: "row",
    alignItems: "flex-end",
    paddingBottom: 4.5,
    borderBottomWidth: 0.75,
    borderBottomColor: sheet.accent,
  },
  row: {
    flexDirection: "row",
    alignItems: "center",
    borderBottomWidth: 0.75,
    borderBottomColor: sheet.rowRule,
  },
  lastRow: {
    borderBottomColor: sheet.accent,
  },
  // A column's name over its values.
  columnLabel: {
    fontSize: 7.5,
    fontWeight: 600,
    letterSpacing: 0.75,
    textTransform: "uppercase",
    color: sheet.label,
  },
  // A group of columns or rows, named in green capitals.
  groupLabel: {
    fontSize: 8.25,
    fontWeight: 700,
    letterSpacing: 1,
    textTransform: "uppercase",
    color: sheet.accent,
  },
  // An empty square to tick on the printed sheet.
  tickBox: {
    width: 10.5,
    height: 10.5,
    borderWidth: 0.75,
    borderColor: sheet.tick,
  },
});

type Style = Styles[string];

/** A table row's style: the shared rule under it, the list's own styles, and
 *  the green rule where the row is the table's last. */
export function rowStyle(last: boolean, ...own: Style[]): Style[] {
  return last
    ? [sheetStyles.row, ...own, sheetStyles.lastRow]
    : [sheetStyles.row, ...own];
}

/** Breaks an email address or a number only after a mark of its own: react-pdf
 *  would break it by English syllables and print a hyphen it doesn't have. */
export const breakAfterMarks = (word: string) =>
  word.split(/(?<=[@._/-])/).map((string) => ({ string, hyphen: null }));
