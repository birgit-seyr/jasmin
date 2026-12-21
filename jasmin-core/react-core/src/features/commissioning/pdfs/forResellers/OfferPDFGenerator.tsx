import { PDFDownloadLink } from "@react-pdf/renderer";
import { Button, Spin } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useCommissioningOffersList } from "@shared/api/generated/commissioning/commissioning";
import { DownloadIcon } from "@shared/icons";
import { useDateFormat, useTenant } from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import { formatWeekLabel, generatePdfFilename } from "@shared/utils";
import { resolveOfferTiers } from "@features/commissioning/hooks";
import OfferPDF from "./OfferPDF";
import { type ResellerInfo } from "./pdfBase";
import { useResellerPdfContext } from "./resellerPdfContext";

interface OfferPDFGeneratorProps {
  year: number;
  delivery_week: number;
  offerGroupId: string;
  buttonText?: string;
  buttonSize?: "small" | "medium" | "large";
  viewMode?: boolean;
  resellerInfo?: ResellerInfo | null;
  resellers?: ResellerInfo[];
  pricesPerPU?: boolean;
}

export default function OfferPDFGenerator({
  year,
  delivery_week,
  offerGroupId,
  buttonText,
  buttonSize = "medium",
  resellerInfo,
  resellers,
  pricesPerPU = false,
}: OfferPDFGeneratorProps) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { tenant, getSetting, logoUrl, bioLogoUrl } = useTenant();
  const { dateFormat } = useDateFormat();
  const { tenantSettings, footerSettings, currencySymbol, lineSettings } =
    useResellerPdfContext({
      tenant,
      getSetting,
      logoUrl,
      bioLogoUrl,
      docType: "offer",
    });

  // Single-tier mode when the tenant hasn't configured tiers: the PDF
  // shows one price column (T1) only. No silent default to [1, 3, 5].
  const finalTiers = resolveOfferTiers(
    getSetting("used_tiers_for_offers") as number[] | undefined,
  );

  // Use same translation as Offers.tsx instead of hardcoded "T1", "T3", "T5"
  const tierLabels = finalTiers.map(
    (tier) => tenantT("commissioning.tier", { tier }) || `T${tier}`,
  );

  const { data: offers, isLoading: loading, error: queryError } = useCommissioningOffersList(
    { year, delivery_week, offer_group: offerGroupId },
    { query: { enabled: !!offerGroupId } },
  );

  const error = useMemo(() => {
    if (queryError)
      return queryError.message || t("commissioning.failed_to_load_offer");
    if (offers && offers.length === 0) return t("commissioning.no_offers_for_week");
    return null;
  }, [queryError, offers, t]);

  const pdfData = useMemo(() => {
    if (!offers || offers.length === 0) return null;
    return {
      offers,
      year,
      delivery_week,
      offer_group: offerGroupId,
    };
  }, [offers, year, delivery_week, offerGroupId]);

  if (loading) return <Spin />;

  if (error) {
    return (
      <div className="text-error">
        {t("common.error")}: {error}
      </div>
    );
  }

  if (!pdfData) return null;

  const fileName = `${generatePdfFilename([tenantT("commissioning.offer"), year, formatWeekLabel(delivery_week, tenantT), `OG${offerGroupId}`])}.pdf`;

  const pdfComponent = (
    <OfferPDF
      data={pdfData as never}
      t={tenantT}
      resellerInfo={resellerInfo}
      resellers={resellers}
      tierLabels={tierLabels}
      footerSettings={footerSettings}
      lineSettings={lineSettings}
      tenantSettings={tenantSettings}
      currencySymbol={currencySymbol}
      dateFormat={dateFormat}
      pricesPerPU={pricesPerPU}
    />
  );

  return (
    <PDFDownloadLink
      document={pdfComponent}
      fileName={fileName}

      
    >
      <Button type="primary" size={buttonSize} icon={<DownloadIcon />}>
        {buttonText || t("commissioning.download_pdf")}
      </Button>
    </PDFDownloadLink>
  );
}
