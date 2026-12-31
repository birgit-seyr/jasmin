import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";
import { getCommissioningOrganicCertificatesListQueryOptions } from "@shared/api/generated/commissioning/commissioning";
import type { OrganicCertificate } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { rowsMatchingSearch } from "@shared/tables";
import type { EditableColumnConfig } from "@shared/tables/BasicEditableTable/types";
import { generatePdfFilename } from "@shared/utils";
import { todayApiDate } from "@shared/utils/apiDate";
import { useDateFormat, useOrganicGate, useTenant } from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import type { SellerRow } from "@features/commissioning/hooks/columns/useSellerListColumns";
import { sellerLabel } from "@features/commissioning/hooks/useSellers";
import ListPDFGenerator from "@features/commissioning/pdfs/exports/ListPDFGenerator";
import type {
  PrintedCertificate,
  PrintedSeller,
} from "@features/commissioning/pdfs/exports/SellerCertificatesPDF";

/** A seller's most recent certificate: the last one to have started, so a
 *  renewal entered ahead doesn't stand in for the one still running; before the
 *  first has started, that one. */
function mostRecentCertificate(
  certificates: OrganicCertificate[],
  sellerId: string,
  today: string,
): OrganicCertificate | undefined {
  const newestFirst = certificates
    .filter(({ reseller }) => reseller === sellerId)
    .sort((a, b) => b.valid_from.localeCompare(a.valid_from));
  return (
    newestFirst.find(({ valid_from }) => valid_from <= today) ??
    newestFirst.at(-1)
  );
}

function certificateState(
  certificate: OrganicCertificate,
  today: string,
): PrintedCertificate["state"] {
  if (certificate.valid_from > today) return "upcoming";
  return certificate.valid_until && certificate.valid_until < today
    ? "expired"
    : "valid";
}

/** How to reach a seller, a line each: the contact person where the seller is
 *  named by something else, the address, the email and the phones. */
function contactDetails(seller: SellerRow, name: string): string[] {
  const joined = (parts: (string | null | undefined)[], separator: string) =>
    parts.filter(Boolean).join(separator);
  const person = joined([seller.first_name, seller.last_name], " ");
  return [
    person === name ? "" : person,
    joined([seller.address, joined([seller.zip_code, seller.city], " ")], ", "),
    seller.email ?? "",
    joined([seller.phone, seller.phone_2], " · "),
  ].filter(Boolean);
}

interface SellerCertificatesPrintProps {
  /** The rows the page hands its table, after the list's own filters. */
  rows: SellerRow[];
  columns: EditableColumnConfig<SellerRow>[];
  /** The table's search. */
  searchText: string;
}

/**
 * The organic suppliers for the organic inspection, as a PDF: of the suppliers
 * the list shows, those with an organic control number or a certificate, each
 * with its most recent one. Only for the office of a farm that documents its
 * organic certification.
 */
export default function SellerCertificatesPrint({
  rows,
  columns,
  searchText,
}: SellerCertificatesPrintProps) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { isOffice } = useRoles();
  const { enabled } = useOrganicGate();
  const queryClient = useQueryClient();
  const { formatDate } = useDateFormat();
  const { tenantName, logoUrl } = useTenant();
  const shownRows = useMemo(
    () => rowsMatchingSearch(rows, columns, searchText),
    [rows, columns, searchText],
  );

  const loadDocumentProps = useCallback(async () => {
    const certificates = await queryClient.query(
      getCommissioningOrganicCertificatesListQueryOptions(),
    );
    const today = todayApiDate();
    const validity = ({ valid_from, valid_until }: OrganicCertificate) =>
      valid_until
        ? `${formatDate(valid_from)} – ${formatDate(valid_until)}`
        : tenantT("resellers.certificates_pdf.open_ended", {
            date: formatDate(valid_from),
          });
    const sellers: PrintedSeller[] = shownRows
      .map((seller) => {
        const name = sellerLabel(seller);
        const certificate = mostRecentCertificate(certificates, seller.id, today);
        return {
          id: seller.id,
          name,
          isActive: seller.is_active_seller !== false,
          details: contactDetails(seller, name),
          controlNumber: seller.organic_control_number?.trim() ?? "",
          certificate: certificate
            ? {
                number: certificate.certificate_number ?? "",
                link: certificate.link ?? "",
                validity: validity(certificate),
                state: certificateState(certificate, today),
              }
            : null,
        };
      })
      .filter((seller) => seller.controlNumber || seller.certificate)
      .sort((a, b) => a.name.localeCompare(b.name, "de"));
    return {
      sellers,
      tenant: { name: tenantName, logoUrl },
      asOf: formatDate(today) ?? today,
      t: tenantT,
    };
  }, [queryClient, shownRows, formatDate, tenantName, logoUrl, tenantT]);

  if (!isOffice || !enabled) return null;

  return (
    <ListPDFGenerator
      data={shownRows}
      filename={generatePdfFilename([
        tenantT("resellers.certificates_pdf.title"),
        todayApiDate(),
      ])}
      buttonText={t("resellers.certificates_pdf.button")}
      documentLoader={() =>
        import("@features/commissioning/pdfs/exports/SellerCertificatesPDF")
      }
      documentProps={loadDocumentProps}
    />
  );
}
