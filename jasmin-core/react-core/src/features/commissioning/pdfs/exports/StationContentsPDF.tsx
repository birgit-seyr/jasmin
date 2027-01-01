import { Document, Page, StyleSheet, Text, View } from "@react-pdf/renderer";
import type { TFunction } from "i18next";

import {
  organicStatusLabel,
  type OrganicStatus,
} from "@hooks/configuration/useOrganicGate";
import type {
  ArticleAmount,
  StationContentsCard,
  StationContentsLine,
  StationContentsPage,
} from "@features/commissioning/utils/stationContents";

import { SheetHeader, type TenantInfo } from "./ListPDFSharedComponents";
import { pdfTheme } from "./pdfTheme";
import {
  estimatedTextWidth,
  fittingFontSize,
  longestWordWidth,
  printsAsName,
  ShareSizeText,
} from "./shareSizeText";
import { sheetStyles } from "./sheetBase";
import { StationSheetFooter, StationSheetLegend } from "./stationSheet";

const { colors } = pdfTheme;
const { sheet } = colors;

// Two cards side by side across the A4 page's 515 pt between its margins.
const CARD_GAP = 24;
const CARD_WIDTH = 245;
const CARD_HEAD_GAP = 7.5;
// What a size's name gets in a card's head even beside a very long title.
const MIN_SIZE_NAME_ROOM = CARD_WIDTH / 4;
// How far below a line's top Inter's baseline is, in parts of the font size.
const INTER_ASCENT = 0.97;

type Certified = Exclude<OrganicStatus, "conventional">;

const styles = StyleSheet.create({
  cards: {
    flexDirection: "row",
    flexWrap: "wrap",
    columnGap: CARD_GAP,
    rowGap: 18,
    alignItems: "flex-start",
  },
  card: {
    width: CARD_WIDTH,
  },
  cardHead: {
    flexDirection: "row",
    alignItems: "flex-end",
    gap: CARD_HEAD_GAP,
    paddingBottom: 4.5,
    borderBottomWidth: 1.1,
    borderBottomColor: sheet.accent,
  },
  size: {
    fontSize: 21,
    fontWeight: 700,
    lineHeight: 1.15,
    color: sheet.ink,
  },
  // A size's name stands beside the share type's as its equal.
  sizeName: {
    flexShrink: 0,
    fontWeight: 700,
    color: sheet.ink,
  },
  besideSizeName: {
    alignSelf: "flex-start",
  },
  cardTitleColumn: {
    flex: 1,
  },
  cardTitle: {
    fontSize: 12,
    fontWeight: 700,
    color: sheet.ink,
  },
  articleCount: {
    fontSize: 9,
    color: sheet.secondary,
  },
  kind: {
    fontSize: 7.5,
    letterSpacing: 0.9,
    lineHeight: 1.6,
  },
  line: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: 6,
    paddingVertical: 2.25,
  },
  lineRule: {
    borderTopWidth: 0.75,
    borderTopColor: sheet.rowRule,
  },
  tick: {
    marginTop: 1.5,
  },
  lineName: {
    flex: 1,
  },
  articleName: {
    fontSize: 11.25,
    fontWeight: 500,
    color: sheet.ink,
  },
  aside: {
    fontSize: 9,
    fontWeight: 400,
    color: sheet.secondary,
  },
  note: {
    fontSize: 9,
    fontStyle: "italic",
    color: sheet.muted,
  },
  amount: {
    flexDirection: "row",
    alignItems: "baseline",
  },
  // The amount set flush right in a box of its own, so the amounts and the
  // units of a card stand in columns.
  amountBox: {
    minWidth: 30,
    flexShrink: 0,
    alignItems: "flex-end",
  },
  amountText: {
    fontSize: 11.25,
    fontWeight: 700,
    color: sheet.ink,
  },
  unit: {
    minWidth: 24,
    flexShrink: 0,
    paddingLeft: 3,
    fontSize: 9,
    fontWeight: 500,
    color: sheet.secondary,
  },
  organicTag: {
    fontSize: 7.5,
    fontWeight: 700,
    letterSpacing: 0.75,
    textTransform: "uppercase",
  },
  organicNote: {
    marginTop: 12,
    gap: 1.5,
  },
  organicNoteLine: {
    flexDirection: "row",
    alignItems: "baseline",
    gap: 6,
  },
  organicNoteText: {
    fontSize: 9,
    color: sheet.muted,
  },
});

// Organic in the sheets' green, in conversion in amber, both as capitals.
const organicTagColor = (status: Certified) => ({
  color: status === "organic" ? sheet.accent : colors.organic.inConversion,
});

/** The EU 2018/848 disclosure for the organic marks on the page; nothing
 *  where the page carries none. */
function OrganicNote({ page, t }: { page: StationContentsPage; t: TFunction }) {
  const statuses = new Set(
    page.cards.flatMap((card) =>
      card.lines.flatMap((line) => [
        line.organicStatus,
        line.backup?.organicStatus,
      ]),
    ),
  );
  const shown = (["organic", "in_conversion"] as const).filter((status) =>
    statuses.has(status),
  );
  if (shown.length === 0) return null;
  const footer: Record<Certified, string> = {
    organic: t("commissioning.organic.organic_footer"),
    in_conversion: t("commissioning.organic.in_conversion_footer"),
  };
  return (
    <View style={styles.organicNote} wrap={false}>
      {shown.map((status) => (
        <View key={status} style={styles.organicNoteLine}>
          <Text style={[styles.organicTag, organicTagColor(status)]}>
            {organicStatusLabel(t, status)}
          </Text>
          <Text style={styles.organicNoteText}>
            {`${footer[status]}, ${page.organicControlNumber}`}
          </Text>
        </View>
      ))}
    </View>
  );
}

/** The mark behind an article's name; nothing for a conventional one. */
function OrganicTag({ status, t }: { status: Certified | null; t: TFunction }) {
  if (!status) return null;
  return (
    <Text
      style={[styles.organicTag, organicTagColor(status)]}
    >{`  ${organicStatusLabel(t, status)}`}</Text>
  );
}

/** What to take instead once the article runs out. Its amount stands in the
 *  text, not in the column of the amounts a share holds, so it doesn't read as
 *  one more article to take. */
function backupText(
  { name, sizeLabel, amount, unit }: ArticleAmount,
  t: TFunction,
): string {
  const article = sizeLabel ? `${name} · ${sizeLabel}` : name;
  // A no-break space, so a line never ends between an amount and its unit.
  const taken = unit ? `${amount}\u00a0${unit}` : amount;
  return `${t("commissioning.station_contents.backup")}: ${article}, ${taken}`;
}

function ContentsLine({
  line,
  first,
  loose,
  t,
}: {
  line: StationContentsLine;
  first: boolean;
  loose: boolean;
  t: TFunction;
}) {
  return (
    <View style={first ? styles.line : [styles.line, styles.lineRule]}>
      {loose && <View style={[sheetStyles.tickBox, styles.tick]} />}
      <View style={styles.lineName}>
        <Text style={styles.articleName}>
          {line.name}
          {line.sizeLabel && (
            <Text style={styles.aside}>{` · ${line.sizeLabel}`}</Text>
          )}
          {line.sellerName && (
            <Text style={styles.aside}>{` (${line.sellerName})`}</Text>
          )}
          <OrganicTag status={line.organicStatus} t={t} />
        </Text>
        {line.note ? <Text style={styles.note}>{line.note}</Text> : null}
        {line.backup && (
          <Text style={styles.aside}>
            {backupText(line.backup, t)}
            <OrganicTag status={line.backup.organicStatus} t={t} />
          </Text>
        )}
      </View>
      <View style={styles.amount}>
        <View style={styles.amountBox}>
          <Text style={styles.amountText}>{line.amount}</Text>
        </View>
        <Text style={styles.unit}>{line.unit}</Text>
      </View>
    </View>
  );
}

/** The width a card's head leaves a size's name, beside the share type's
 *  longest word, the article count under it, and the packing kind. */
function sizeNameRoom(
  shareTypeName: string,
  articleCount: string,
  kind: string,
): number {
  const { fontSize, letterSpacing } = styles.kind;
  const titleWidth = Math.max(
    longestWordWidth(shareTypeName, styles.cardTitle.fontSize),
    estimatedTextWidth(articleCount, styles.articleCount.fontSize),
  );
  const kindWidth = kind
    ? CARD_HEAD_GAP +
      estimatedTextWidth(kind.toUpperCase(), fontSize) +
      kind.length * letterSpacing
    : 0;
  return Math.max(
    MIN_SIZE_NAME_ROOM,
    CARD_WIDTH - CARD_HEAD_GAP - titleWidth - kindWidth,
  );
}

function ShareCard({
  card,
  marksKind,
  t,
}: {
  card: StationContentsCard;
  marksKind: boolean;
  t: TFunction;
}) {
  const articleCount = t("commissioning.station_contents.article_count", {
    count: card.lines.length,
  });
  const kind = card.loose
    ? t("commissioning.station_contents.take_yourself")
    : t("commissioning.station_contents.in_box");
  const named = printsAsName(card.sizeLabel, t);
  const nameRoom = sizeNameRoom(
    card.shareTypeName,
    articleCount,
    marksKind ? kind : "",
  );
  // Sets a smaller name on the share type's baseline.
  const { fontSize } = styles.cardTitle;
  const nameDrop =
    (fontSize - fittingFontSize(card.sizeLabel, nameRoom, fontSize)) * INTER_ASCENT;
  return (
    <View style={styles.card} wrap={false}>
      <View
        style={[
          styles.cardHead,
          { borderBottomStyle: card.loose ? "dashed" : "solid" },
        ]}
      >
        {card.sizeLabel ? (
          <ShareSizeText
            text={card.sizeLabel}
            named={named}
            width={nameRoom}
            maxFontSize={styles.cardTitle.fontSize}
            style={
              named
                ? [styles.sizeName, styles.besideSizeName, { marginTop: nameDrop }]
                : styles.size
            }
          />
        ) : null}
        <View
          style={
            named
              ? [styles.cardTitleColumn, styles.besideSizeName]
              : styles.cardTitleColumn
          }
        >
          <Text style={styles.cardTitle}>{card.shareTypeName}</Text>
          <Text style={styles.articleCount}>{articleCount}</Text>
        </View>
        {marksKind && (
          <Text style={[sheetStyles.groupLabel, styles.kind]}>{kind}</Text>
        )}
      </View>
      {card.lines.map((line, index) => (
        <ContentsLine
          key={line.key}
          line={line}
          first={index === 0}
          loose={card.loose}
          t={t}
        />
      ))}
    </View>
  );
}

function NoticeLegend({
  page,
  t,
}: {
  page: StationContentsPage;
  t: TFunction;
}) {
  return (
    <StationSheetLegend
      boxed={
        page.cards.some((card) => !card.loose)
          ? {
              label: t("commissioning.station_contents.in_box"),
              hint: t("commissioning.station_contents.in_box_hint"),
              rule: "solid",
            }
          : null
      }
      loose={
        page.cards.some((card) => card.loose)
          ? {
              label: t("commissioning.station_contents.take_yourself"),
              hint: t("commissioning.station_contents.take_yourself_hint"),
              rule: "dashed",
            }
          : null
      }
    />
  );
}

export interface StationContentsPDFProps {
  pages: StationContentsPage[];
  tenant: TenantInfo;
  t: TFunction;
}

/** The notice members read at their station: one page per station and
 *  delivery day, a card per share collected there. */
export default function StationContentsPDF({
  pages,
  tenant,
  t,
}: StationContentsPDFProps) {
  return (
    <Document>
      {pages.map((page) => (
        <Page key={page.key} size="A4" style={sheetStyles.page}>
          <SheetHeader
            tenant={{ name: tenant.name, logoUrl: tenant.logoUrl }}
            title={page.stationName}
            question={t("commissioning.station_contents.pill")}
            sheetDate={page.sheetDate}
            t={t}
          />
          {page.marksKind && <NoticeLegend page={page} t={t} />}
          <View style={styles.cards}>
            {page.cards.map((card) => (
              <ShareCard
                key={card.key}
                card={card}
                marksKind={page.marksKind}
                t={t}
              />
            ))}
          </View>
          <OrganicNote page={page} t={t} />
          <StationSheetFooter
            question={t("commissioning.station_contents.missing")}
            stationName={page.stationName}
            tenant={tenant}
            t={t}
          />
        </Page>
      ))}
    </Document>
  );
}
