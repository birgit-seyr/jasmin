import { Document, Page, StyleSheet, Text, View } from "@react-pdf/renderer";
import type { TFunction } from "i18next";

import type {
  PackingBoxesMatrixColumn,
  StationPickupMember,
  StationPickupMemberWeek,
} from "@shared/api/generated/models";
import {
  PICKUP_WEEKS_BOX_WIDTH,
  PICKUP_WEEKS_NAME_MIN_WIDTH,
  PICKUP_WEEKS_WEEK_WIDTH,
  memberBoxLabels,
} from "@features/commissioning/utils/pickupWeeksSheet";

import { comboSizeNames } from "./boxComboPdf";
import {
  SheetHeader,
  SheetTickBox,
  type SheetDate,
  type TenantInfo,
} from "./ListPDFSharedComponents";
import { pdfTheme } from "./pdfTheme";
import { ShareSizeText } from "./shareSizeText";
import { sheetStyles } from "./sheetBase";
import { StationSheetFooter } from "./stationSheet";

const { sheet } = pdfTheme.colors;

// The room a box's label has: beside the box column's side paddings, and
// beside a week's left rule.
const BOX_LABEL_WIDTH = PICKUP_WEEKS_BOX_WIDTH - 2 * 3;
const WEEK_BOX_LABEL_WIDTH = PICKUP_WEEKS_WEEK_WIDTH - 0.75;

const styles = StyleSheet.create({
  table: {
    borderBottomWidth: 0.75,
    borderBottomColor: sheet.accent,
  },
  headerRow: {
    flexDirection: "row",
    borderBottomWidth: 1.1,
    borderBottomColor: sheet.accent,
  },
  headerCell: {
    justifyContent: "flex-end",
    paddingBottom: 6,
  },
  nameColumn: {
    flex: 1,
    minWidth: PICKUP_WEEKS_NAME_MIN_WIDTH,
    justifyContent: "center",
  },
  boxColumn: {
    width: PICKUP_WEEKS_BOX_WIDTH,
    justifyContent: "center",
    paddingHorizontal: 3,
  },
  weekColumn: {
    width: PICKUP_WEEKS_WEEK_WIDTH,
    alignItems: "center",
    justifyContent: "center",
    borderLeftWidth: 0.75,
    borderLeftColor: sheet.groupRule,
  },
  weekNumber: {
    fontSize: 11,
    fontWeight: 700,
    color: sheet.ink,
  },
  weekDate: {
    fontSize: 6.75,
    color: sheet.secondary,
  },
  // Keeps a name's many lines off the rows' rules.
  namedCell: {
    paddingVertical: 2,
  },
  memberRow: {
    flexDirection: "row",
    minHeight: 24,
  },
  memberRowRule: {
    borderTopWidth: 0.75,
    borderTopColor: sheet.rowRule,
  },
  name: {
    paddingVertical: 3,
    paddingRight: 3,
    fontSize: 11.25,
    fontWeight: 500,
    color: sheet.ink,
  },
  box: {
    fontSize: 9.75,
    fontWeight: 600,
    color: sheet.ink,
  },
  weekBox: {
    marginBottom: 1.5,
    fontSize: 6,
    fontWeight: 600,
    color: sheet.ink,
    textAlign: "center",
  },
  skipped: {
    backgroundColor: sheet.guide,
  },
  skippedText: {
    fontSize: 7.5,
    fontWeight: 600,
    color: sheet.muted,
  },
  noBox: {
    fontSize: 9,
    color: sheet.faint,
  },
});

export interface PickupWeeksPageData {
  stationName: string;
  /** The first week, the weekday and up to which week the sheet runs. */
  sheetDate: SheetDate;
  /** The weeks' column heads: each week's number and delivery date. */
  weeks: { week: number; date: string }[];
  columns: PackingBoxesMatrixColumn[];
  rows: StationPickupMember[];
}

export interface StationPickupWeeksPDFProps {
  pages: PickupWeeksPageData[];
  tenant: TenantInfo;
  t: TFunction;
}

/** A member's week: a box to tick, labelled where it isn't their usual one,
 *  or what they do instead of collecting it. */
function WeekCell({
  week,
  otherBox,
  otherBoxNamed,
  t,
}: {
  week: StationPickupMemberWeek;
  otherBox: string | null;
  /** Whether the label holds a size's name. */
  otherBoxNamed: boolean;
  t: TFunction;
}) {
  if (week.status === "collects") {
    return (
      <View
        style={
          otherBoxNamed ? [styles.weekColumn, styles.namedCell] : styles.weekColumn
        }
      >
        {otherBox && (
          <ShareSizeText
            text={otherBox}
            named={otherBoxNamed}
            width={WEEK_BOX_LABEL_WIDTH}
            maxFontSize={styles.weekBox.fontSize}
            style={styles.weekBox}
          />
        )}
        <SheetTickBox />
      </View>
    );
  }
  if (week.status === "none") {
    return (
      <View style={styles.weekColumn}>
        <Text style={styles.noBox}>–</Text>
      </View>
    );
  }
  return (
    <View style={[styles.weekColumn, styles.skipped]}>
      <Text style={styles.skippedText}>
        {week.status === "joker"
          ? t("commissioning.pickup_weeks_sheet.joker")
          : t("commissioning.pickup_weeks_sheet.donation_joker")}
      </Text>
    </View>
  );
}

function StationPage({
  page,
  tenant,
  t,
}: {
  page: PickupWeeksPageData;
  tenant: TenantInfo;
  t: TFunction;
}) {
  const sizeNames = page.columns.flatMap((column) => comboSizeNames(column, t));
  const isNamed = (label: string | null) =>
    sizeNames.some((sizeName) => label?.includes(sizeName));
  return (
    <Page size="A4" orientation="landscape" style={sheetStyles.page}>
      <SheetHeader
        tenant={{ name: tenant.name, logoUrl: tenant.logoUrl }}
        title={page.stationName}
        question={t("commissioning.pickup_sheet.pill")}
        sheetDate={page.sheetDate}
        t={t}
      />

      <View style={styles.table}>
        {/* Repeats on every page the list runs over. */}
        <View style={styles.headerRow} fixed>
          <View style={[styles.nameColumn, styles.headerCell]}>
            <Text style={sheetStyles.columnLabel}>
              {t("commissioning.pickup_sheet.find_your_name")}
            </Text>
          </View>
          <View style={[styles.boxColumn, styles.headerCell]}>
            <Text style={sheetStyles.columnLabel}>
              {t("commissioning.pickup_weeks_sheet.your_box")}
            </Text>
          </View>
          {page.weeks.map(({ week, date }) => (
            <View key={week} style={[styles.weekColumn, styles.headerCell]}>
              <Text style={sheetStyles.columnLabel}>
                {t("commissioning.KW")}
              </Text>
              <Text style={styles.weekNumber}>{week}</Text>
              <Text style={styles.weekDate}>{date}</Text>
            </View>
          ))}
        </View>

        {page.rows.map((member, index) => {
          const boxes = memberBoxLabels(member, page.columns, t);
          const usualNamed = isNamed(boxes.usual);
          return (
            <View
              key={member.id}
              style={
                index === 0
                  ? styles.memberRow
                  : [styles.memberRow, styles.memberRowRule]
              }
              wrap={false}
            >
              <View style={styles.nameColumn}>
                <Text style={styles.name}>{member.name || "-"}</Text>
              </View>
              <View
                style={
                  usualNamed ? [styles.boxColumn, styles.namedCell] : styles.boxColumn
                }
              >
                <ShareSizeText
                  text={boxes.usual}
                  named={usualNamed}
                  width={BOX_LABEL_WIDTH}
                  maxFontSize={styles.box.fontSize}
                  style={styles.box}
                />
              </View>
              {member.weeks.map((week, weekIndex) => {
                const otherBox = boxes.byWeek[weekIndex] ?? null;
                return (
                  <WeekCell
                    key={page.weeks[weekIndex]?.week ?? weekIndex}
                    week={week}
                    otherBox={otherBox}
                    otherBoxNamed={isNamed(otherBox)}
                    t={t}
                  />
                );
              })}
            </View>
          );
        })}
      </View>

      <StationSheetFooter
        question={t("commissioning.pickup_sheet.missing")}
        stationName={page.stationName}
        tenant={tenant}
        numbered
        t={t}
      />
    </Page>
  );
}

/** The pickup lists over several weeks: one landscape sheet per station, a
 *  row per member with their box and a column to tick for each week. */
export default function StationPickupWeeksPDF({
  pages,
  tenant,
  t,
}: StationPickupWeeksPDFProps) {
  return (
    <Document>
      {pages.map((page, index) => (
        <StationPage key={index} page={page} tenant={tenant} t={t} />
      ))}
    </Document>
  );
}
