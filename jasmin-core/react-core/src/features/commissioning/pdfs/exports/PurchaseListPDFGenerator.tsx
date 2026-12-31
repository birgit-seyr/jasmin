import ListPDFGenerator from "./ListPDFGenerator";
import type { PurchaseListPDFProps } from "./PurchaseListPDF";

// ``PurchaseListPDF`` is NOT statically imported — see ListPDFGenerator's
// docstring. The lazy factory keeps @react-pdf/renderer + the PDF template
// out of PurchaseList's eager bundle.

type PurchaseListPDFGeneratorProps = PurchaseListPDFProps & {
  filename: string;
  buttonText: string;
  isReady?: boolean;
};

export default function PurchaseListPDFGenerator({
  filename,
  buttonText,
  isReady,
  ...documentProps
}: PurchaseListPDFGeneratorProps) {
  return (
    <ListPDFGenerator
      data={documentProps.rows}
      isReady={isReady}
      filename={filename}
      buttonText={buttonText}
      documentLoader={() => import("./PurchaseListPDF")}
      documentProps={documentProps}
    />
  );
}
