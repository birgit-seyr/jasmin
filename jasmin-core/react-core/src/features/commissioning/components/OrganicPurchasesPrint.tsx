import { Button } from "antd";
import type { TFunction } from "i18next";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { commissioningOrganicPurchasesList } from "@shared/api/generated/commissioning/commissioning";
import type { OrganicPurchase } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { DownloadIcon } from "@shared/icons";
import {
  downloadBlob,
  generatePdfFilename,
  isoWeekRangeLabel,
  todayApiDate,
} from "@shared/utils";
import {
  useDateFormat,
  useNumberFormat,
  useOrganicGate,
  useTenant,
} from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { getUnitLabelPure } from "@hooks/useUnitOptions";
import { getVegetableSizeLabelPure } from "@hooks/useVegetableSizeOptions";
import DateRangeExportModal, {
  type DateRangeParams,
} from "@features/commissioning/modals/DateRangeExportModal";
import type { PrintedPurchase } from "@features/commissioning/pdfs/exports/OrganicPurchasesPDF";
import { getSizeLabelOrEmpty } from "@features/commissioning/utils/sizeLabel";

function printedPurchase(
  purchase: OrganicPurchase,
  t: TFunction,
  format: (value: number, decimals: number) => string,
): Omit<PrintedPurchase, "key"> {
  const size = getSizeLabelOrEmpty(purchase.size, (code) =>
    getVegetableSizeLabelPure(code, t),
  );
  const amount = Number(purchase.amount);
  return {
    week: `${purchase.delivery_week}/${purchase.year}`,
    article: size
      ? `${purchase.share_article_name} (${size})`
      : purchase.share_article_name,
    inConversion: purchase.organic_status === "in_conversion",
    // Exact, as recorded: the inspection compares it with the receipts.
    amount: format(amount, Number.isInteger(amount) ? 0 : 2),
    unit: getUnitLabelPure(purchase.unit, t),
    supplier: purchase.seller_name ?? "",
    controlNumber: purchase.organic_control_number?.trim() ?? "",
    certificateNumber: purchase.organic_certificate_number?.trim() ?? "",
    certificateMissing: purchase.organic_certificate_missing,
  };
}

/**
 * The organic and in-conversion goods bought in a chosen period, as a PDF for
 * the organic inspection. Only for the office of a farm that documents its
 * organic certification.
 */
export default function OrganicPurchasesPrint() {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { isOffice } = useRoles();
  const { enabled } = useOrganicGate();
  const { formatDate } = useDateFormat();
  const { format, separators } = useNumberFormat();
  const { tenantName, logoUrl } = useTenant();
  const [open, setOpen] = useState(false);

  if (!isOffice || !enabled) return null;

  const downloadPdf = async ({ date_from, date_to }: DateRangeParams) => {
    // The PDF library and the document load only once they are needed, which
    // keeps them out of the page's chunk.
    const [{ pdf }, { default: OrganicPurchasesPDF }, purchases] =
      await Promise.all([
        import("@react-pdf/renderer"),
        import("@features/commissioning/pdfs/exports/OrganicPurchasesPDF"),
        commissioningOrganicPurchasesList({ date_from, date_to }),
      ]);
    const weeks = isoWeekRangeLabel(
      date_from,
      date_to,
      tenantT("commissioning.KW"),
    );
    const today = todayApiDate();
    const blob = await pdf(
      <OrganicPurchasesPDF
        purchases={purchases.map((purchase, index) => ({
          key: String(index),
          ...printedPurchase(purchase, tenantT, format),
        }))}
        tenant={{ name: tenantName, logoUrl }}
        period={`${formatDate(date_from)} – ${formatDate(date_to)} (${weeks})`}
        asOf={formatDate(today) ?? today}
        decimalChar={separators.decimalChar}
        t={tenantT}
      />,
    ).toBlob();
    const filename = generatePdfFilename([
      tenantT("commissioning.organic_purchases_pdf.title"),
      date_from,
      date_to,
    ]);
    downloadBlob(blob, `${filename}.pdf`);
  };

  return (
    <>
      <Button
        className="download-button"
        icon={<DownloadIcon />}
        onClick={() => setOpen(true)}
      >
        {t("commissioning.organic_purchases_pdf.button")}
      </Button>
      <DateRangeExportModal
        open={open}
        onClose={() => setOpen(false)}
        title={t("commissioning.organic_purchases_pdf.button")}
        onExport={downloadPdf}
      />
    </>
  );
}
