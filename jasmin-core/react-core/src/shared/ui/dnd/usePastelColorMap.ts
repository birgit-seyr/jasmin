import { useMemo } from "react";

/** A soft, readable palette for tagging entities by identity so one entity is
 *  visually trackable across a grid. Kept light enough that dark text stays
 *  legible on top. */
export const PASTEL_PALETTE = [
  "#FFE5E5",
  "#E5F3FF",
  "#E5FFE5",
  "#FFF5E5",
  "#F0E5FF",
  "#E5FFFF",
  "#FFFFE5",
  "#FFE5F5",
  "#F5FFE5",
  "#E5F0FF",
  "#FFE5CC",
  "#E5CCFF",
] as const;

export function pastelColorForIndex(index: number): string {
  return PASTEL_PALETTE[index % PASTEL_PALETTE.length]!;
}

/** Stable ``id → colour`` map: the i-th distinct id gets the i-th palette
 *  colour. Recomputes only when the id list's CONTENT changes, so callers may
 *  pass a freshly-mapped array each render without churning the map. */
export function usePastelColorMap(ids: string[]): Map<string, string> {
  const key = ids.join("\0");
  return useMemo(() => {
    const map = new Map<string, string>();
    ids.forEach((id, index) => map.set(id, pastelColorForIndex(index)));
    return map;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- key stands for the content of ids
  }, [key]);
}
