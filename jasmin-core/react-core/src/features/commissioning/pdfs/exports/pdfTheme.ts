/**
 * The design tokens of the printed sheets rendered out of
 * ``features/commissioning/pdfs/exports`` and the staff sheets: the colours
 * ``sheetBase.ts`` and the sheets' own styles draw from, and the page margin.
 * Add a token here once rather than writing its hex into a sheet.
 */
export const pdfTheme = {
  colors: {
    page: "#FFFFFF",

    // Green ink for names and figures, a brighter green for the rules and
    // labels that structure a page, and greys, darkest first, for what reads
    // second.
    sheet: {
      ink: "#143a27",
      text: "#213547",
      accent: "#226c47",
      muted: "#44544a",
      label: "#4d5c53",
      secondary: "#5c6b62",
      faint: "#6b766f",
      tick: "#3d4a42",
      groupRule: "#b7c6bb",
      rowRule: "#e1e7e3",
      guide: "#e8ede9",
    },

    // An article in conversion to organic.
    organic: {
      inConversion: "#b45309",
    },

    // An organic certificate that is missing or not valid.
    certificate: {
      missing: "#b42318",
    },
  },

  spacing: {
    page: 40,
  },
} as const;
