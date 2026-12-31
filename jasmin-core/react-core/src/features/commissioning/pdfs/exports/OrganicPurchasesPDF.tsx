import { Document, Page, StyleSheet, Text, View } from "@react-pdf/renderer";
import type { TFunction } from "i18next";
import { SheetAmount, UNIT_WIDTH } from "./articleSheet";
import {
  SheetFooter,
  SheetHeader,
  type TenantInfo,
} from "./ListPDFSharedComponents";
import { pdfTheme } from "./pdfTheme";
import { breakAfterMarks, rowStyle, sheetStyles } from "./sheetBase";

const { sheet, organic, certificate } = pdfTheme.colors;

const AMOUNT_WIDTH = 94;
const AMOUNT_GAP = 10;

const columns = StyleSheet.create({
  week: { width: 48, flexShrink: 0, paddingRight: 8 },
  article: { flex: 1, paddingRight: 10 },
  amount: { width: AMOUNT_WIDTH, flexShrink: 0 },
  amountLabel: {
    width: AMOUNT_WIDTH,
    flexShrink: 0,
    paddingRight: UNIT_WIDTH + AMOUNT_GAP,
    textAlign: "right",
  },
  supplier: { width: 130, flexShrink: 0, paddingRight: 10 },
  certificateNumber: { width: 112, flexShrink: 0 },
});

const styles = StyleSheet.create({
  note: { marginBottom: 12, fontSize: 8.25, color: sheet.muted },
  row: {
    alignItems: "flex-start",
    paddingVertical: 6,
    color: sheet.text,
  },
  article: { fontSize: 10.5, fontWeight: 600, color: sheet.ink },
  inConversion: {
    marginTop: 2,
    fontSize: 8.25,
    fontWeight: 600,
    color: organic.inConversion,
  },
  supplier: { fontSize: 9, fontWeight: 500, color: sheet.ink },
  detail: { marginTop: 2, fontSize: 8.25, color: sheet.muted },
  number: { fontSize: 9, fontWeight: 600, color: sheet.ink },
  absent: { fontSize: 8.25, color: sheet.secondary },
  missing: { fontSize: 8.25, fontWeight: 600, color: certificate.missing },
  none: { marginTop: 7.5, color: sheet.secondary },
});

// ─── Types ──────────────────────────────────────────────────────────────────

export interface PrintedPurchase {
  key: string;
  /** The delivery week with its year, "41/2026". */
  week: string;
  /** With its size, where it has one to name. */
  article: string;
  inConversion: boolean;
  /** In the tenant's number format, without its unit. */
  amount: string;
  unit: string;
  /** Empty where none is recorded. */
  supplier: string;
  /** Empty where none is recorded. */
  controlNumber: string;
  /** Empty for a certificate without a number. */
  certificateNumber: string;
  certificateMissing: boolean;
}

export interface OrganicPurchasesPDFProps {
  /** In the order to print. */
  purchases: PrintedPurchase[];
  tenant: TenantInfo;
  /** The dates and weeks it covers, formatted. */
  period: string;
  /** The day it's printed, formatted: the articles' organic status is of it. */
  asOf: string;
  decimalChar: string;
  t: TFunction;
}

// ─── Component ──────────────────────────────────────────────────────────────

function Supplier({
  purchase,
  t,
}: {
  purchase: PrintedPurchase;
  t: TFunction;
}) {
  if (!purchase.supplier) {
    return (
      <Text style={styles.absent}>
        {t("commissioning.organic_purchases_pdf.without_supplier")}
      </Text>
    );
  }
  const controlNumber =
    purchase.controlNumber ||
    t("resellers.certificates_pdf.without_control_number");
  return (
    <>
      <Text style={styles.supplier}>{purchase.supplier}</Text>
      <Text style={styles.detail} hyphenationCallback={breakAfterMarks}>
        {`${t("resellers.certificates_pdf.control_number")} ${controlNumber}`}
      </Text>
    </>
  );
}

function CertificateNumber({
  purchase,
  t,
}: {
  purchase: PrintedPurchase;
  t: TFunction;
}) {
  if (purchase.certificateMissing) {
    return (
      <Text style={styles.missing} hyphenationCallback={breakAfterMarks}>
        {t("commissioning.organic_purchases_pdf.without_certificate")}
      </Text>
    );
  }
  return (
    <Text
      style={purchase.certificateNumber ? styles.number : styles.absent}
      hyphenationCallback={breakAfterMarks}
    >
      {purchase.certificateNumber ||
        t("resellers.certificates_pdf.without_number")}
    </Text>
  );
}

function PurchaseRow({
  purchase,
  last,
  decimalChar,
  t,
}: {
  purchase: PrintedPurchase;
  last: boolean;
  decimalChar: string;
  t: TFunction;
}) {
  return (
    <View style={rowStyle(last, styles.row)} wrap={false}>
      <Text style={columns.week}>{purchase.week}</Text>
      <View style={columns.article}>
        <Text style={styles.article}>{purchase.article}</Text>
        {purchase.inConversion && (
          <Text style={styles.inConversion}>
            {t("commissioning.organic.in_conversion")}
          </Text>
        )}
      </View>
      <SheetAmount
        text={purchase.amount}
        unit={purchase.unit}
        decimalChar={decimalChar}
        wholeWidth={36}
        style={columns.amount}
      />
      <View style={columns.supplier}>
        <Supplier purchase={purchase} t={t} />
      </View>
      <View style={columns.certificateNumber}>
        <CertificateNumber purchase={purchase} t={t} />
      </View>
    </View>
  );
}

/** The organic and in-conversion goods bought in a period, by week, each with
 *  its supplier and the certificate valid in that week, for the organic
 *  inspection. A period without any prints too, as the record of that. */
export default function OrganicPurchasesPDF({
  purchases,
  tenant,
  period,
  asOf,
  decimalChar,
  t,
}: OrganicPurchasesPDFProps) {
  const title = t("commissioning.organic_purchases_pdf.title");

  const label = sheetStyles.columnLabel;
  return (
    <Document title={title}>
      <Page size="A4" style={sheetStyles.page}>
        <SheetHeader tenant={tenant} title={title} subtitle={period} t={t} />
        <Text style={styles.note}>
          {t("commissioning.organic_purchases_pdf.note", { date: asOf })}
        </Text>
        <View>
          <View style={sheetStyles.columnLabels} fixed>
            <Text style={[label, columns.week]}>{t("commissioning.KW")}</Text>
            <Text style={[label, columns.article]}>
              {t("commissioning.share_article")}
            </Text>
            <Text style={[label, columns.amountLabel]}>
              {t("commissioning.amount")}
            </Text>
            <Text style={[label, columns.supplier]}>
              {t("resellers.certificates_pdf.supplier")}
            </Text>
            <Text style={[label, columns.certificateNumber]}>
              {t("resellers.certificates_pdf.certificate_number")}
            </Text>
          </View>
          {purchases.length === 0 && (
            <Text style={styles.none}>
              {t("commissioning.organic_purchases_pdf.none")}
            </Text>
          )}
          {purchases.map((purchase, index) => (
            <PurchaseRow
              key={purchase.key}
              purchase={purchase}
              last={index === purchases.length - 1}
              decimalChar={decimalChar}
              t={t}
            />
          ))}
        </View>
        <SheetFooter text={`${title} · ${period}`} pages="document" t={t} />
      </Page>
    </Document>
  );
}
