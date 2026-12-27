import { useTranslation } from "react-i18next";
import { useRoles } from "@shared/auth";
import { CleaningListPDFGenerator } from "@features/commissioning/pdfs";
import AdditionalTheoreticalSummaryList from "@features/commissioning/components/AdditionalTheoreticalSummaryList";

export default function CleaningList() {
  const { t } = useTranslation();
  // The crew reads the list; only the office plans cleaning amounts.
  const { isOffice } = useRoles();

  return (
    <AdditionalTheoreticalSummaryList
      model="cleanamount"
      canEdit={isOffice}
      titleKey="commissioning.cleaning_list"
      daySuffixKey="commissioning.cleaning_day"
      teamViewLabelKey="commissioning.clean_team_view"
      explainerKey="explainers.cleaning_list"
      theoreticalColumnTitleKey="commissioning.theoretical_clean_amounts"
      toProcessColumnTitleKey="commissioning.to_clean"
      additionalColumnTitleKey="commissioning.additional_theoretical_clean"
      additionalTooltipKey="tooltip.additional_theoretical_clean_amount"
      amountColumnTitleKey="commissioning.amount_cleaning_list"
      totalAmountTextField="computed_total_clean_amount_text"
      renderPdf={(data, documentProps) => (
        <CleaningListPDFGenerator
          {...documentProps}
          data={data}
          buttonText={t("download.cleaning_list")}
        />
      )}
    />
  );
}
