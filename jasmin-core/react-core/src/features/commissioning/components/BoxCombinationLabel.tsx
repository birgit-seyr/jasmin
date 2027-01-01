import { useShareTypeVariationSizeOptions } from "@hooks/index";
import type { PackingBoxesMatrixAddOn } from "@shared/api/generated/models";
import { Fragment } from "react";

interface BoxCombinationLabelProps {
  /** SizeOptions code of the base box, or null for an orphan add-on box. */
  baseSize: string | null;
  /** The base size's name, shown in place of its code where set. */
  baseSizeName?: string | null;
  addOns: (Pick<PackingBoxesMatrixAddOn, "share_type_short_name" | "size"> &
    Partial<Pick<PackingBoxesMatrixAddOn, "size_name">>)[];
  /** Shown in place of the base size when there is no base (orphan add-ons). */
  noBaseLabel?: string;
}

/**
 * Renders a box combination as its base size with one superscript badge per
 * add-on (`short_name size`), e.g. **M** with superscripts `HONIG M` `BROT L`.
 * Sizes are labelled via `useShareTypeVariationSizeOptions`: a size's name
 * where it has one, otherwise its translated code (S/M/L, HALF/FULL,
 * ONE_SIZE, …).
 *
 * Reused by the packing boxes matrix and (planned) the delivery-station member
 * matrix so both render combinations identically.
 */
export default function BoxCombinationLabel({
  baseSize,
  baseSizeName,
  addOns,
  noBaseLabel,
}: BoxCombinationLabelProps) {
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const base = baseSize
    ? getShareTypeVariationSizeLabel(baseSize, baseSizeName)
    : (noBaseLabel ?? "—");
  return (
    <span className="box-combo">
      <span className="box-combo__base">{base}</span>
      {addOns.map((addOn, index) => (
        <Fragment key={`${addOn.share_type_short_name}-${addOn.size}-${index}`}>
          {/* Where a phone's card breaks the label. */}
          <wbr />
          <sup className="box-combo__addon">
            {addOn.share_type_short_name}{" "}
            {getShareTypeVariationSizeLabel(addOn.size, addOn.size_name)}
          </sup>
        </Fragment>
      ))}
    </span>
  );
}
