import { ShareTypeVariationSizeEnum } from "@shared/api/generated/models";
import { useCallback } from "react";
import { useShareTypeVariationSizeOptions } from "./useShareTypeVariationSizeOptions";

// The raw size enum values the backend bakes into ``share_type_variation_string``
// (SizeOptions.choices). XS…XXL are identity-localized (label == code), so only
// HALF/FULL/ONE_SIZE visibly change — but we handle the whole set uniformly.
const SIZE_CODES = new Set<string>(Object.values(ShareTypeVariationSizeEnum));

/**
 * Localize the size in a backend ``share_type_variation_string``.
 *
 * The backend composes it as ``"<share type name> <SIZE>"`` with the RAW size
 * enum (e.g. ``"Gemüse FULL"``), which ``getShareTypeVariationSizeLabel``
 * can't reach inside a single string — so the size would show as a code
 * ("FULL") while the edit dropdown shows the localized label ("GANZ"). This
 * hook swaps the last word, where it is a size code, for its localized label,
 * yielding ``"Gemüse GANZ"``. Other strings pass through unchanged — so does
 * a size's own name (``size_name``), which the backend puts in place of the
 * code where the row has one: ``"Gemüse Familienkiste"``. Only a name whose
 * last word is spelt exactly like a code gets that code's label.
 *
 * The preview stored with a share import can hold ``"Gemüse - FULL"``, which
 * comes out with the plain space as well.
 *
 * Use it at every place that DISPLAYS ``share_type_variation_string`` so the
 * read view matches the localized edit options.
 */
export function useVariationLabel() {
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  return useCallback(
    (variationString?: string | null): string => {
      if (!variationString) return "";
      const [, shareTypeName, size] = /^(.+?)(?: -)? (\S+)$/.exec(variationString) ?? [];
      if (!size || !SIZE_CODES.has(size)) return variationString;
      return `${shareTypeName} ${getShareTypeVariationSizeLabel(size)}`;
    },
    [getShareTypeVariationSizeLabel],
  );
}
