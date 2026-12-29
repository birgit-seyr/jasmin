import { StyleSheet } from "@react-pdf/renderer";
import "../registerFonts";

// ─── Shared styles ──────────────────────────────────────────────────────────

export const baseStyles = StyleSheet.create({
  page: {
    paddingLeft: 40,
    paddingRight: 40,
    paddingTop: 60,
    paddingBottom: 120,
    fontSize: 10,
    fontFamily: "Roboto",
  },
  header: {
    position: "absolute",
    top: 200,
    left: 40,
  },
  logoContainer: {
    position: "absolute",
    top: 40,
    right: 40,
    width: 120,
    height: 60,
  },
  logo: {
    width: "100%",
    height: "100%",
    objectFit: "contain",
  },
  resellerInfoContainer: {
    position: "absolute",
    top: 100,
    left: 40,
  },
  title: {
    fontSize: 18,
    fontWeight: "bold",
    marginBottom: 5,
  },
  section: {
    marginTop: 80,
    marginBottom: 10,
    width: "100%",
    alignItems: "flex-end",
  },
  label: {
    textAlign: "right",
    marginBottom: 3,
  },
  table: {
    marginTop: 0,
    marginBottom: 10,
  },
  tableHeader: {
    flexDirection: "row",
    borderBottomWidth: 2,
    borderBottomColor: "#000",
    paddingBottom: 5,
    marginBottom: 5,
    marginTop: 0,
    fontWeight: "bold",
    backgroundColor: "#fff",
  },
  tableRow: {
    flexDirection: "row",
    paddingVertical: 3,
    borderBottomWidth: 1,
    borderBottomColor: "#ddd",
  },
  col1: { width: "30%" },
  col2: { width: "8%", textAlign: "right", paddingRight: 5 },
  col3: { width: "8%", textAlign: "left", paddingLeft: 5 },
  col4: { width: "18%", textAlign: "right", paddingRight: 5 },
  col5: { width: "8%", textAlign: "center", paddingRight: 5 },
  col6: { width: "8%", textAlign: "center", paddingRight: 5 },
  col7: { width: "20%", textAlign: "right", paddingRight: 5 },
  greetingSection: {
    width: "100%",
    marginTop: 10,
    marginBottom: 10,
  },
  entrySection: {
    width: "100%",
    marginBottom: 8,
  },
  hashBar: {
    position: "absolute",
    bottom: 30,
    left: 40,
    right: 40,
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    paddingVertical: 5,
    fontSize: 7,
    color: "#666",
  },
  footer: {
    position: "absolute",
    bottom: 50,
    left: 40,
    right: 40,
    flexDirection: "row",
    justifyContent: "space-between",
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: "#ddd",
    fontSize: 9,
  },
  footerColumn: {
    width: "30%",
    fontSize: 9,
    lineHeight: 1.3,
  },
  footerLeft: {
    textAlign: "left",
  },
  footerMiddle: {
    textAlign: "center",
  },
  footerRight: {
    textAlign: "right",
  },
  text_grey: {
    fontSize: 8,
    color: "#666",
    marginBottom: 5,
  },
  // Muted grey for secondary/placeholder labels (sort line, LOGO / QR preview
  // placeholders). @react-pdf resolves no CSS custom properties, so these must
  // be a literal — the hex ``--color-text-tertiary`` maps to.
  text_muted: {
    color: "#767676",
  },
  divider: {
    borderTopWidth: 1,
    borderTopColor: "#ddd",
    marginTop: -4,
    marginBottom: 6,
  },
  row: {},
});
