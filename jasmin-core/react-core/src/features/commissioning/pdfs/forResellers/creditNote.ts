import { DocumentTypeEnum } from "@shared/api/generated/models";

/**
 * A storno or correction is a credit note (ZUGFeRD TypeCode 381, positive
 * amounts, and a reference back to the original invoice). The single predicate
 * for the reseller-document credit-note rule so the visible PDF, the stored
 * filename, and the embedded XML never disagree.
 *
 * In a module of its own, without ``@react-pdf``, so the download button can
 * name a file without loading the PDF stack.
 */
export function isCreditNote(documentType?: string | null): boolean {
  return (
    documentType === DocumentTypeEnum.storno ||
    documentType === DocumentTypeEnum.correction
  );
}
