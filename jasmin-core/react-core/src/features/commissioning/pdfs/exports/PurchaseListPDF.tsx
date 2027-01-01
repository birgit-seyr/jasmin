import { Document, Page, StyleSheet, Text, View } from "@react-pdf/renderer";
import type { Styles } from "@react-pdf/renderer";
import type { TFunction } from "i18next";
import type { SplitNumber } from "@features/commissioning/utils/splitNumber";
import type { PurchaseSheetRow } from "@features/commissioning/utils/purchaseSheet";
import {
  SheetFigures,
  SheetFooter,
  SheetHeader,
  type TenantInfo,
} from "./ListPDFSharedComponents";
import { pdfTheme } from "./pdfTheme";
import { rowStyle, sheetStyles } from "./sheetBase";

const { sheet } = pdfTheme.colors;

type Style = Styles[string];

const columns = StyleSheet.create({
  article: { width: 165, paddingRight: 6 },
  perPu: { width: 112.5 },
  ordered: { width: 112.5 },
  note: { flex: 1, paddingLeft: 18 },
});

const styles = StyleSheet.create({
  // The amount columns' labels end over the decimal part.
  perPuLabel: { paddingRight: 49.5, textAlign: "right" },
  orderedLabel: { paddingRight: 30, textAlign: "right" },
  row: { minHeight: 24, paddingVertical: 3 },
  article: {
    fontSize: 11.25,
    fontWeight: 500,
    lineHeight: 1.2,
    color: sheet.ink,
  },
  figures: { flexDirection: "row", alignItems: "baseline" },
  perPuFigure: { fontSize: 9.75, color: sheet.text },
  perPuUnit: {
    minWidth: 49.5,
    flexShrink: 0,
    paddingLeft: 3,
    fontSize: 9,
    color: sheet.secondary,
  },
  orderedFigure: { fontSize: 11.25, fontWeight: 700, color: sheet.ink },
  orderedUnit: {
    minWidth: 30,
    flexShrink: 0,
    paddingLeft: 3,
    fontSize: 9,
    fontWeight: 600,
    color: sheet.ink,
  },
  missing: { fontSize: 9.75, color: sheet.secondary },
  note: { fontSize: 9.75, lineHeight: 1.25, color: sheet.muted },
});

export interface PurchaseListPDFProps {
  rows: PurchaseSheetRow[];
  tenant: TenantInfo;
  year: number;
  week: number;
  /** The week after, whose needs the amounts include; null when they don't. */
  nextWeek: { year: number; week: number } | null;
  /** The supplier the list is narrowed to. */
  supplier: string | null;
  t: TFunction;
}

/** The week, and next week where it is included, by its own year when that
 *  is the next one: "KW 41+42/2026", "KW 53/2026+1/2027". */
function periodText(
  year: number,
  week: number,
  nextWeek: PurchaseListPDFProps["nextWeek"],
  t: TFunction,
) {
  const kw = t("commissioning.KW");
  if (!nextWeek) return `${kw} ${week}/${year}`;
  if (nextWeek.year !== year) {
    return `${kw} ${week}/${year}+${nextWeek.week}/${nextWeek.year}`;
  }
  return `${kw} ${week}+${nextWeek.week}/${year}`;
}

function Figures({
  value,
  wholeWidth,
  figure,
  unit,
  unitText,
}: {
  value: SplitNumber | null;
  wholeWidth: number;
  figure: Style;
  unit: Style;
  unitText: string;
}) {
  return (
    <View style={styles.figures}>
      <SheetFigures
        whole={value ? value.whole : "—"}
        fraction={value ? value.fraction : ""}
        wholeWidth={wholeWidth}
        fractionWidth={21}
        style={figure}
        wholeStyle={value ? figure : styles.missing}
      />
      {value && <Text style={unit}>{unitText}</Text>}
    </View>
  );
}

function PurchaseRow({
  row,
  last,
  puLabel,
}: {
  row: PurchaseSheetRow;
  last: boolean;
  puLabel: string;
}) {
  return (
    <View style={rowStyle(last, styles.row)} wrap={false}>
      <View style={columns.article}>
        <Text style={styles.article}>{row.article}</Text>
      </View>
      <View style={columns.perPu}>
        <Figures
          value={row.amountPerPu}
          wholeWidth={42}
          figure={styles.perPuFigure}
          unit={styles.perPuUnit}
          unitText={`${row.unitLabel}/${puLabel}`}
        />
      </View>
      <View style={columns.ordered}>
        <Figures
          value={row.packagingUnits ?? row.amountInUnit ?? null}
          wholeWidth={61.5}
          figure={styles.orderedFigure}
          unit={styles.orderedUnit}
          unitText={row.packagingUnits ? puLabel : row.unitLabel}
        />
      </View>
      <View style={columns.note}>
        <Text style={styles.note}>{row.note}</Text>
      </View>
    </View>
  );
}

/** The week's purchases to order, an article a row, with the amount per
 *  packaging unit and the packaging units to order, or the amount to order in
 *  the article's unit where no amount per packaging unit is known. */
export default function PurchaseListPDF({
  rows,
  tenant,
  year,
  week,
  nextWeek,
  supplier,
  t,
}: PurchaseListPDFProps) {
  const listName = t("commissioning.purchase_list");
  const puLabel = t("commissioning.pu");
  const label = sheetStyles.columnLabel;
  const subtitle = [
    supplier,
    nextWeek &&
      t("commissioning.purchase_list_with_next_week", {
        week:
          nextWeek.year === year
            ? String(nextWeek.week)
            : `${nextWeek.week}/${nextWeek.year}`,
      }),
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <Document>
      <Page size="A4" style={sheetStyles.page}>
        <SheetHeader
          tenant={tenant}
          title={listName}
          subtitle={subtitle || undefined}
          sheetDate={{ week, date: String(year) }}
          t={t}
        />
        <View>
          <View style={sheetStyles.columnLabels} fixed>
            <Text style={[label, columns.article]}>
              {t("commissioning.vegetables_and_fruits")}
            </Text>
            <Text style={[label, columns.perPu, styles.perPuLabel]}>
              {t("commissioning.amount_per_pu")}
            </Text>
            <Text style={[label, columns.ordered, styles.orderedLabel]}>
              {t("commissioning.ordered_amount_purchasing_list")}
            </Text>
            <Text style={[label, columns.note]}>{t("commissioning.note")}</Text>
          </View>
          {rows.map((row, index) => (
            <PurchaseRow
              key={row.key}
              row={row}
              last={index === rows.length - 1}
              puLabel={puLabel}
            />
          ))}
        </View>
        <SheetFooter
          text={`${listName} · ${periodText(year, week, nextWeek, t)}`}
          pages="document"
          t={t}
        />
      </Page>
    </Document>
  );
}
