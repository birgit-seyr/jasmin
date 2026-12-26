import { Document, Page, StyleSheet, Text, View } from "@react-pdf/renderer";
import type { TFunction } from "i18next";
import type { CommissioningListResellersEntry } from "@shared/api/generated/models";
import { getVegetableSizeLabelPure } from "@hooks/useVegetableSizeOptions";
import { getUnitLabelPure } from "@hooks/useUnitOptions";
import { formatAmountForUnit, formatPuCount } from "@shared/utils/amountFormat";
import { formatNumber } from "@shared/utils/numberFormat";
import { orderLineArticleLabel } from "@features/commissioning/utils/orderLineLabel";
import {
  articleSheetStyles,
  DayListFooter,
  DayListHeader,
} from "./articleSheet";
import {
  HeadedSection,
  SheetTickBox,
  type TenantInfo,
} from "./ListPDFSharedComponents";
import { pdfTheme } from "./pdfTheme";
import { rowStyle, sheetStyles } from "./sheetBase";

const { sheet } = pdfTheme.colors;

const styles = StyleSheet.create({
  // Room between one reseller's order and the next.
  reseller: {
    marginBottom: 18,
  },
  columnLabels: {
    marginTop: 6,
  },
  row: {
    minHeight: 21,
  },
  puCountBox: {
    minWidth: 25.5,
    flexShrink: 0,
    alignItems: "flex-end",
  },
  puLabel: {
    minWidth: 28.5,
    flexShrink: 0,
    paddingLeft: 3,
    fontSize: 9,
    fontWeight: 600,
    color: sheet.ink,
  },
  quieter: {
    fontSize: 9,
    color: sheet.secondary,
  },
  article: {
    fontSize: 10.5,
    fontWeight: 500,
    lineHeight: 1.3,
    color: sheet.ink,
  },
  perPuNumberBox: {
    minWidth: 45,
    flexShrink: 0,
    alignItems: "flex-end",
  },
  perPuUnit: {
    paddingLeft: 3,
  },
});

// The columns across the portrait A4 page's 515 pt between its margins; the
// note takes what the others leave.
const columns = StyleSheet.create({
  amount: { width: 127.5 },
  article: { width: 142.5, paddingLeft: 12, paddingRight: 6 },
  perPu: { width: 94.5 },
  perPuLabel: { width: 94.5, paddingRight: 49.5, textAlign: "right" },
  note: { flex: 1, paddingLeft: 12 },
});

type OrderLine = CommissioningListResellersEntry["order"]["contents"][number];

export interface CommissioningListResellersPDFProps {
  data: CommissioningListResellersEntry[];
  tenant: TenantInfo;
  year: number;
  week: number;
  dayName: string;
  t: TFunction;
  /** BCP-47 number locale (e.g. "de-DE"). Passed in because the PDF is
   *  rendered outside the React tree where `useNumberFormat` is unavailable. */
  locale?: string;
}

/** A reseller's name over its column labels, the two repeated on every page
 *  its order runs over. */
function ResellerHead({ name, t }: { name: string; t: TFunction }) {
  const label = sheetStyles.columnLabel;
  return (
    <View fixed>
      <Text style={articleSheetStyles.groupName}>{name}</Text>
      <View style={[sheetStyles.columnLabels, styles.columnLabels]}>
        <Text style={[label, columns.amount]}>{t("commissioning.amount")}</Text>
        <Text style={[label, columns.article]}>
          {t("commissioning.vegetable")}
        </Text>
        <Text style={[label, columns.perPuLabel]}>
          {t("commissioning.per_pu")}
        </Text>
        <Text style={[label, columns.note]}>{t("commissioning.note")}</Text>
        <Text
          style={[label, articleSheetStyles.centered, articleSheetStyles.done]}
        >
          {t("commissioning.done")}
        </Text>
      </View>
    </View>
  );
}

function OrderRow({
  item,
  last,
  locale,
  unitLabel,
  articleLabel,
  t,
}: {
  item: OrderLine;
  last: boolean;
  locale: string;
  unitLabel: string;
  articleLabel: string;
  t: TFunction;
}) {
  const { row, figures, figure, missing, note } = articleSheetStyles;
  const amount = Number(item.amount);
  const amountPerPu = Number(item.amount_per_pu);
  const format = (value: number, decimals: number) =>
    formatNumber(value, decimals, locale);
  const puCount =
    !isNaN(amount) && !isNaN(amountPerPu) && amountPerPu !== 0
      ? formatPuCount(amount / amountPerPu, format)
      : "";
  const formattedAmount = !isNaN(amount) ? formatAmountForUnit(amount, item.unit, format) : "-";
  const puLabel = t("commissioning.pu");
  return (
    <View
      style={rowStyle(last, row, styles.row)}
      wrap={false}
    >
      <View style={[figures, columns.amount]}>
        <View style={styles.puCountBox}>
          <Text style={puCount ? figure : [figure, missing]}>
            {puCount || "—"}
          </Text>
        </View>
        <Text style={styles.puLabel}>{puCount ? puLabel : ""}</Text>
        <Text style={styles.quieter}>
          {/* lint-allow: no-raw-decimal -- formatted by formatNumber above */}
          {`(${formattedAmount} ${unitLabel})`}
        </Text>
      </View>
      <View style={columns.article}>
        <Text style={styles.article}>{articleLabel}</Text>
      </View>
      <View style={[figures, styles.quieter, columns.perPu]}>
        <View style={styles.perPuNumberBox}>
          <Text>{`(${formatNumber(item.amount_per_pu, 2, locale)}`}</Text>
        </View>
        <Text style={styles.perPuUnit}>{`${unitLabel}/${puLabel})`}</Text>
      </View>
      <View style={columns.note}>
        <Text style={note}>{item.note}</Text>
      </View>
      <View style={articleSheetStyles.done}>
        <SheetTickBox />
      </View>
    </View>
  );
}

/** The resellers' orders of one delivery day as the team commissions them: a
 *  group per reseller with something to pack, a row per order line. */
const CommissioningListResellersPDF = ({
  data,
  tenant,
  year,
  week,
  dayName,
  t,
  locale = "de-DE",
}: CommissioningListResellersPDFProps) => {
  const getUnitLabel = (value: string) => getUnitLabelPure(value, t);
  const getVegetableSizeLabel = (value: string) =>
    getVegetableSizeLabelPure(value, t);
  const title = t("commissioning.commissioning_list_resellers_short");
  const day = { year, week, dayName };

  const resellersWithOrders = data.filter(
    (reseller) => reseller.order.contents.length > 0,
  );

  return (
    <Document>
      <Page size="A4" style={sheetStyles.page}>
        <DayListHeader tenant={tenant} title={title} day={day} t={t} />
        <View>
          {resellersWithOrders.map((reseller) => (
            <HeadedSection key={reseller.id} room={64} style={styles.reseller}>
              <ResellerHead name={reseller.name} t={t} />
              {reseller.order.contents.map((item, index) => (
                <OrderRow
                  key={item.id ?? index}
                  item={item}
                  last={index === reseller.order.contents.length - 1}
                  locale={locale}
                  unitLabel={getUnitLabel(item.unit)}
                  articleLabel={orderLineArticleLabel(item, getVegetableSizeLabel)}
                  t={t}
                />
              ))}
            </HeadedSection>
          ))}
        </View>
        <DayListFooter title={title} day={day} t={t} />
      </Page>
    </Document>
  );
};

export default CommissioningListResellersPDF;
