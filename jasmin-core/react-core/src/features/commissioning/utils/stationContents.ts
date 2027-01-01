import type {
  PackingModeEnum,
  StationContentsBackup,
  StationContentsShare,
} from "@shared/api/generated/models";
import type { OrganicStatus } from "@hooks/configuration/useOrganicGate";
import type { SheetDate } from "@features/commissioning/pdfs/exports/ListPDFSharedComponents";
import { formatMemberAmount } from "@shared/utils";
import { getShareSizeLabelOrEmpty, getSizeLabelOrEmpty } from "./sizeLabel";

/** An article as members read it, with the amount one share holds. */
export interface ArticleAmount {
  name: string;
  /** The article's size, or "" for the default size. */
  sizeLabel: string;
  amount: string;
  unit: string;
  /** Organic or in conversion where the farm is certified to say so; see
   *  ``useOrganicGate``. */
  organicStatus: Exclude<OrganicStatus, "conventional"> | null;
}

export interface StationContentsLine extends ArticleAmount {
  key: string;
  /** What replaces the article should it run out; null where nothing is
   *  planned. */
  backup: ArticleAmount | null;
  note: string;
  /** The name the seller shows members, where the farm shows sellers. */
  sellerName: string;
}

export interface StationContentsCard {
  key: string;
  shareTypeName: string;
  /** The share's size, or "" for a share type that comes in one size. */
  sizeLabel: string;
  /** Lies loose at the station, for members to take themselves. */
  loose: boolean;
  lines: StationContentsLine[];
}

/** The notice for one station on one delivery day. */
export interface StationContentsPage {
  key: string;
  stationName: string;
  sheetDate: SheetDate;
  /** Whether the cards say boxed or loose; see ``marksPackingKind``. */
  marksKind: boolean;
  /** The farm's organic control number, "" where it isn't certified. */
  organicControlNumber: string;
  cards: StationContentsCard[];
}

interface CardLabels {
  /** Whether the farm is certified to mark articles organic. */
  marksOrganic: boolean;
  /** Whether the notices name who sold a bought-in article. */
  showsSellers: boolean;
  /** The article's name as members read it. */
  articleName: (name: string) => string;
  shareSizeLabel: (size: string) => string;
  articleSizeLabel: (size: string) => string;
  unitLabel: (unit: string) => string;
  format: (value: number, decimals: number) => string;
}

/** Whether the station sheets say which shares are boxed and which loose:
 *  only where the farm packs both ways, as otherwise every share is the same.
 *  Whether a share lies loose is its own size's ``is_packed_bulk``, a past
 *  week's too. */
export const marksPackingKind = (packingMode: PackingModeEnum): boolean =>
  packingMode === "MIXED";

function articleAmount(
  article: StationContentsBackup,
  labels: CardLabels,
): ArticleAmount {
  const { amount, unit } = formatMemberAmount(
    Number(article.amount),
    article.unit,
    labels.format,
  );
  return {
    name: labels.articleName(article.share_article_name),
    sizeLabel: getSizeLabelOrEmpty(article.size, labels.articleSizeLabel),
    amount,
    unit: unit ? labels.unitLabel(unit) : "",
    organicStatus:
      labels.marksOrganic && article.organic_status !== "conventional"
        ? article.organic_status
        : null,
  };
}

/** One card per share, in the order the station contents list them. */
export function buildStationContentsCards(
  shares: StationContentsShare[],
  labels: CardLabels,
): StationContentsCard[] {
  return shares.map((share) => ({
    key: share.variation_id,
    shareTypeName: share.share_type_name,
    sizeLabel: getShareSizeLabelOrEmpty(
      share.size,
      labels.shareSizeLabel,
      share.size_name,
    ),
    loose: share.is_packed_bulk,
    lines: share.items.map((item) => ({
      key: item.id,
      ...articleAmount(item, labels),
      backup: item.backup ? articleAmount(item.backup, labels) : null,
      note: item.note,
      sellerName: labels.showsSellers ? item.seller_name_for_member_pages : "",
    })),
  }));
}
