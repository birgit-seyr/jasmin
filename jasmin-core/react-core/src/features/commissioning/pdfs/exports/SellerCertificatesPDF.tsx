import {
  Document,
  Link,
  Page,
  StyleSheet,
  Text,
  View,
} from "@react-pdf/renderer";
import type { TFunction } from "i18next";
import {
  SheetFooter,
  SheetHeader,
  type TenantInfo,
} from "./ListPDFSharedComponents";
import { pdfTheme } from "./pdfTheme";
import { breakAfterMarks, rowStyle, sheetStyles } from "./sheetBase";

const { sheet, certificate: certificateColors } = pdfTheme.colors;

const columns = StyleSheet.create({
  seller: { flex: 1, paddingRight: 12 },
  controlNumber: { width: 96, flexShrink: 0, paddingRight: 12 },
  certificateNumber: { width: 120, flexShrink: 0, paddingRight: 12 },
  validity: { width: 132, flexShrink: 0 },
});

const styles = StyleSheet.create({
  row: {
    alignItems: "flex-start",
    paddingVertical: 7.5,
    color: sheet.text,
  },
  name: { fontSize: 10.5, fontWeight: 600, color: sheet.ink },
  inactive: { fontSize: 8.25, fontWeight: 500, color: sheet.secondary },
  detail: { marginTop: 2, fontSize: 8.25, color: sheet.muted },
  number: { fontSize: 9, fontWeight: 600, color: sheet.ink },
  absent: { fontSize: 8.25, color: sheet.secondary },
  link: { marginTop: 1.5, fontSize: 8.25, color: sheet.accent },
  state: { marginTop: 1.5, fontSize: 8.25, fontWeight: 600 },
  valid: { color: sheet.accent },
  notValid: { color: certificateColors.missing },
  none: { marginTop: 7.5, color: sheet.secondary },
});

// ─── Types ──────────────────────────────────────────────────────────────────

export interface PrintedCertificate {
  number: string;
  link: string;
  /** The period it covers, formatted. */
  validity: string;
  state: "valid" | "expired" | "upcoming";
}

export interface PrintedSeller {
  id: string;
  name: string;
  isActive: boolean;
  /** Contact person, address, email and phones, as far as they are known. */
  details: string[];
  controlNumber: string;
  /** The most recent one. */
  certificate: PrintedCertificate | null;
}

export interface SellerCertificatesPDFProps {
  /** In the order to print. */
  sellers: PrintedSeller[];
  tenant: TenantInfo;
  /** The day it's printed, formatted: the certificates' states are of it. */
  asOf: string;
  t: TFunction;
}

// ─── Component ──────────────────────────────────────────────────────────────

function SellerRow({
  seller,
  last,
  t,
}: {
  seller: PrintedSeller;
  last: boolean;
  t: TFunction;
}) {
  const { certificate } = seller;
  return (
    <View style={rowStyle(last, styles.row)} wrap={false}>
      <View style={columns.seller}>
        <Text style={styles.name}>
          {seller.name}
          {!seller.isActive && (
            <Text style={styles.inactive}>
              {` (${t("resellers.certificates_pdf.inactive")})`}
            </Text>
          )}
        </Text>
        {seller.details.map((detail) => (
          <Text
            key={detail}
            style={styles.detail}
            hyphenationCallback={breakAfterMarks}
          >
            {detail}
          </Text>
        ))}
      </View>
      <View style={columns.controlNumber}>
        <Text
          style={seller.controlNumber ? styles.number : styles.absent}
          hyphenationCallback={breakAfterMarks}
        >
          {seller.controlNumber ||
            t("resellers.certificates_pdf.without_control_number")}
        </Text>
      </View>
      <View style={columns.certificateNumber}>
        {certificate && (
          <Text
            style={certificate.number ? styles.number : styles.absent}
            hyphenationCallback={breakAfterMarks}
          >
            {certificate.number ||
              t("resellers.certificates_pdf.without_number")}
          </Text>
        )}
        {certificate?.link && (
          <Link src={certificate.link} style={styles.link}>
            {t("resellers.certificates_pdf.open_link")}
          </Link>
        )}
      </View>
      <View style={columns.validity}>
        {certificate && <Text>{certificate.validity}</Text>}
        <Text
          style={[
            styles.state,
            certificate?.state === "valid" ? styles.valid : styles.notValid,
          ]}
        >
          {certificate
            ? t(`resellers.certificates_pdf.state.${certificate.state}`)
            : t("resellers.certificates_pdf.without_certificate")}
        </Text>
      </View>
    </View>
  );
}

/** The organic suppliers, each with its most recent certificate and the period
 *  it covers, for the organic inspection. */
export default function SellerCertificatesPDF({
  sellers,
  tenant,
  asOf,
  t,
}: SellerCertificatesPDFProps) {
  const listName = t("resellers.certificates_pdf.title");
  const asOfText = t("resellers.certificates_pdf.as_of", { date: asOf });

  const label = sheetStyles.columnLabel;
  return (
    <Document title={listName}>
      <Page size="A4" style={sheetStyles.page}>
        <SheetHeader tenant={tenant} title={listName} t={t} />
        <View>
          <View style={sheetStyles.columnLabels} fixed>
            <Text style={[label, columns.seller]}>
              {t("resellers.certificates_pdf.supplier")}
            </Text>
            <Text style={[label, columns.controlNumber]}>
              {t("resellers.certificates_pdf.control_number")}
            </Text>
            <Text style={[label, columns.certificateNumber]}>
              {t("resellers.certificates_pdf.certificate_number")}
            </Text>
            <Text style={[label, columns.validity]}>
              {t("resellers.certificates_pdf.validity")}
            </Text>
          </View>
          {sellers.length === 0 && (
            <Text style={styles.none}>
              {t("resellers.certificates_pdf.none")}
            </Text>
          )}
          {sellers.map((seller, index) => (
            <SellerRow
              key={seller.id}
              seller={seller}
              last={index === sellers.length - 1}
              t={t}
            />
          ))}
        </View>
        <SheetFooter
          text={`${listName} · ${asOfText}`}
          pages="document"
          t={t}
        />
      </Page>
    </Document>
  );
}
