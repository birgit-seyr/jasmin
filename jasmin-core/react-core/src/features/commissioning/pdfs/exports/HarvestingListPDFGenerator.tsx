import type { HarvestingListPDFProps } from "./HarvestingListPDF";
import ListPDFGenerator from "./ListPDFGenerator";

// ``HarvestingListPDF`` is NOT statically imported — see
// ListPDFGenerator's docstring. The lazy factory keeps
// @react-pdf/renderer + the PDF template out of the eager bundle.

type HarvestingListPDFGeneratorProps = HarvestingListPDFProps & {
  filename: string;
  buttonText: string;
  isReady?: boolean;
};

export default function HarvestingListPDFGenerator({
  filename,
  buttonText,
  isReady,
  ...documentProps
}: HarvestingListPDFGeneratorProps) {
  return (
    <ListPDFGenerator
      data={documentProps.rows}
      isReady={isReady}
      filename={filename}
      buttonText={buttonText}
      documentLoader={() => import("./HarvestingListPDF")}
      documentProps={documentProps}
    />
  );
}
