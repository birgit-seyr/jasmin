import { Document, Page, StyleSheet, Text, View } from "@react-pdf/renderer";
import type { Styles } from "@react-pdf/renderer";
import type { TFunction } from "i18next";
import type { ReactNode } from "react";

import type { PackingBoxesMatrixColumn } from "@shared/api/generated/models";
import {
  backupCellText,
  rowBackups,
  type RowBackup,
} from "@features/commissioning/utils/packingBackups";
import { splitAtDecimalMark } from "@features/commissioning/utils/splitNumber";

import {
  ComboGroupRow,
  ComboAddOn,
  ComboBaseSize,
  comboColumnWidth,
  comboEdge,
  formatComboCount,
  groupComboColumns,
  groupFirstKeys,
  pickComboOrientation,
} from "./boxComboPdf";
import {
  SheetFigures,
  SheetFooter,
  SheetHeader,
  SheetTickBox,
  type TenantInfo,
} from "./ListPDFSharedComponents";
import { pdfTheme } from "./pdfTheme";
import { sheetStyles } from "./sheetBase";

const { sheet } = pdfTheme.colors;

// Fixed pt column widths; the note column takes the rest, and each
// combination column a width of its own (see comboColumnWidth), never more
// than COMBO_IDEAL.
const ARTICLE_WIDTH = 102;
const UNIT_WIDTH = 39;
const SIZE_WIDTH = 39;
const DONE_WIDTH = 54;
const NOTE_MIN_WIDTH = 55;
const COMBO_IDEAL = 42;

const styles = StyleSheet.create({
  table: {
    borderBottomWidth: 0.75,
    borderBottomColor: sheet.accent,
  },
  row: { flexDirection: "row" },
  article: { width: ARTICLE_WIDTH, paddingRight: 6 },
  unit: { width: UNIT_WIDTH, alignItems: "center" },
  size: { width: SIZE_WIDTH, alignItems: "center" },
  rest: { flex: 1, minWidth: NOTE_MIN_WIDTH },
  note: {
    flex: 1,
    minWidth: NOTE_MIN_WIDTH,
    paddingLeft: 9,
    borderLeftWidth: 0.75,
    borderLeftColor: sheet.groupRule,
  },
  noteCell: {
    alignSelf: "stretch",
    justifyContent: "center",
    paddingVertical: 3,
  },
  done: { width: DONE_WIDTH, alignItems: "center" },

  columnLabels: {
    flexDirection: "row",
    borderBottomWidth: 1.1,
    borderBottomColor: sheet.accent,
  },
  label: {
    justifyContent: "flex-end",
    paddingBottom: 6,
  },
  combo: {
    alignItems: "center",
    paddingVertical: 6,
    paddingHorizontal: 1.5,
  },
  comboSize: {
    fontSize: 13.5,
    fontWeight: 700,
    color: sheet.ink,
  },
  addOns: {
    minHeight: 10.5,
    alignItems: "center",
  },
  addOn: {
    fontSize: 7.5,
    fontWeight: 500,
    color: sheet.muted,
    textAlign: "center",
  },

  articleRow: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 22.5,
  },
  rowRule: {
    borderTopWidth: 0.75,
    borderTopColor: sheet.rowRule,
  },
  articleName: {
    paddingVertical: 3,
    fontSize: 10.5,
    fontWeight: 500,
    color: sheet.ink,
  },
  quiet: {
    fontSize: 9,
    color: sheet.secondary,
  },
  noteText: {
    fontSize: 9,
    lineHeight: 1.25,
    color: sheet.muted,
  },
  // An amount's cell, its figures centred in the column.
  cell: {
    alignSelf: "stretch",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
  amount: {
    fontSize: 10.5,
    fontWeight: 500,
    color: sheet.ink,
  },

  backupRow: {
    flexDirection: "row",
    alignItems: "center",
    minHeight: 16.5,
  },
  backupName: {
    paddingBottom: 3,
    fontSize: 8.25,
    color: sheet.secondary,
  },
  backupText: {
    paddingBottom: 3,
    fontSize: 9,
    color: sheet.secondary,
  },
  backupVaries: {
    paddingBottom: 3,
    fontSize: 7.5,
    color: sheet.secondary,
  },

  countRow: {
    flexDirection: "row",
    minHeight: 27,
    borderTopWidth: 1.1,
    borderTopColor: sheet.accent,
  },
  countLabel: {
    justifyContent: "center",
  },
  countLabelText: {
    fontSize: 9.75,
    fontWeight: 700,
    color: sheet.ink,
  },
  count: {
    alignItems: "center",
    justifyContent: "center",
  },
  countText: {
    fontSize: 12,
    fontWeight: 700,
    color: sheet.ink,
  },
});

export interface PackingBoxesMatrixItem {
  id?: string | number;
  share_article_name?: string;
  unit_label?: string;
  size_label?: string;
  note?: string;
  backups?: RowBackup[];
  [key: string]: unknown;
}

type CellText = (value: unknown, item: PackingBoxesMatrixItem) => string;

export interface PackingBoxesMatrixPDFProps {
  columns: PackingBoxesMatrixColumn[];
  data: PackingBoxesMatrixItem[];
  tenant: TenantInfo;
  year: number;
  week: number;
  dayName: string;
  /** The tour or delivery station the boxes are for, where the day's amounts
   *  differ between them; printed under the title. */
  scope?: string;
  /** Hide the size column when the tenant's ``show_size_column`` is off. */
  showSize?: boolean;
  /** Render the trailing per-combination count row. On for the packing boxes
   *  matrix (box count); off for the per-share matrix of a farm that uploads
   *  its weekly share amounts (no box count). */
  showCountRow?: boolean;
  /** A cell's text, as the page shows it — an amount in the tenant's number
   *  format. Defaults to a plain box count. */
  cellText?: CellText;
  /** The tenant's decimal mark, at which the amounts of a column line up. */
  decimalMark?: string;
  t: TFunction;
}

interface TableLayout {
  columns: PackingBoxesMatrixColumn[];
  comboWidth: number;
  firstOfShareType: Set<string>;
  showSize: boolean;
}

const comboCell = (layout: TableLayout, column: PackingBoxesMatrixColumn) =>
  [
    comboEdge(layout.firstOfShareType.has(column.key)),
    { width: layout.comboWidth },
  ];

/** The cells before the combinations: the article, its unit and its size. */
function LeadingCells({
  layout,
  article,
  unit,
  size,
}: {
  layout: TableLayout;
  article: ReactNode;
  unit: ReactNode;
  size: ReactNode;
}) {
  return (
    <>
      <View style={[styles.article, styles.label]}>{article}</View>
      <View style={[styles.unit, styles.label]}>{unit}</View>
      {layout.showSize && <View style={[styles.size, styles.label]}>{size}</View>}
    </>
  );
}

function ColumnLabels({ layout, t }: { layout: TableLayout; t: TFunction }) {
  const label = (text: string) => (
    <Text style={sheetStyles.columnLabel}>{text}</Text>
  );
  return (
    <View style={styles.columnLabels} fixed>
      <LeadingCells
        layout={layout}
        article={label(t("commissioning.vegetables_and_fruits"))}
        unit={label(t("commissioning.unit"))}
        size={label(t("commissioning.size"))}
      />
      {layout.columns.map((column) => (
        <View key={column.key} style={[styles.combo, ...comboCell(layout, column)]}>
          <ComboBaseSize
            column={column}
            comboWidth={layout.comboWidth}
            style={styles.comboSize}
            t={t}
          />
          <View style={styles.addOns}>
            {column.add_ons.map((addOn) => (
              <ComboAddOn
                key={addOn.variation_id}
                addOn={addOn}
                comboWidth={layout.comboWidth}
                style={styles.addOn}
                t={t}
              />
            ))}
          </View>
        </View>
      ))}
      <View style={[styles.note, styles.label]}>
        {label(t("commissioning.note"))}
      </View>
      <View style={[styles.done, styles.label]}>
        {label(t("commissioning.done"))}
      </View>
    </View>
  );
}

/** An amount's figures, in boxes wide enough for three decimals. */
function AmountCell({
  text,
  decimalMark,
  style = styles.amount,
}: {
  text: string;
  decimalMark: string;
  style?: Styles[string];
}) {
  const { whole, fraction } = splitAtDecimalMark(text, decimalMark);
  return (
    <SheetFigures
      whole={whole}
      fraction={fraction}
      wholeWidth={13.5}
      fractionWidth={23}
      style={style}
    />
  );
}

/** The article planned to replace the row's own, under it in smaller type. */
function BackupRow({
  backup,
  layout,
  cellText,
  decimalMark,
  t,
}: {
  backup: RowBackup;
  layout: TableLayout;
  cellText: CellText;
  decimalMark: string;
  t: TFunction;
}) {
  return (
    <View style={styles.backupRow}>
      <View style={styles.article}>
        <Text style={styles.backupName}>
          {`${t("commissioning.backup")}: ${backup.share_article_name}`}
        </Text>
      </View>
      <View style={styles.unit}>
        <Text style={styles.backupText}>{backup.unit_label || ""}</Text>
      </View>
      {layout.showSize && (
        <View style={styles.size}>
          <Text style={styles.backupText}>{backup.size_label || ""}</Text>
        </View>
      )}
      {layout.columns.map((column) => {
        const text = backupCellText(backup, column.key, cellText, t);
        return (
          <View key={column.key} style={[styles.cell, ...comboCell(layout, column)]}>
            {backup.amounts?.[column.key] === null ? (
              <Text style={styles.backupVaries}>{text}</Text>
            ) : (
              <AmountCell
                text={text}
                decimalMark={decimalMark}
                style={styles.backupText}
              />
            )}
          </View>
        );
      })}
      <View style={[styles.note, styles.noteCell]} />
      <View style={styles.done} />
    </View>
  );
}

function ArticleRow({
  item,
  first,
  layout,
  cellText,
  decimalMark,
  t,
}: {
  item: PackingBoxesMatrixItem;
  first: boolean;
  layout: TableLayout;
  cellText: CellText;
  decimalMark: string;
  t: TFunction;
}) {
  return (
    <View wrap={false}>
      <View style={first ? styles.articleRow : [styles.articleRow, styles.rowRule]}>
        <View style={styles.article}>
          <Text style={styles.articleName}>{item.share_article_name || ""}</Text>
        </View>
        <View style={styles.unit}>
          <Text style={styles.quiet}>{item.unit_label || ""}</Text>
        </View>
        {layout.showSize && (
          <View style={styles.size}>
            <Text style={styles.quiet}>{item.size_label || ""}</Text>
          </View>
        )}
        {layout.columns.map((column) => (
          <View key={column.key} style={[styles.cell, ...comboCell(layout, column)]}>
            <AmountCell
              text={cellText(item[column.key], item)}
              decimalMark={decimalMark}
            />
          </View>
        ))}
        <View style={[styles.note, styles.noteCell]}>
          <Text style={styles.noteText}>{item.note || ""}</Text>
        </View>
        <View style={styles.done}>
          <SheetTickBox />
        </View>
      </View>
      {rowBackups(item).map((backup, index) => (
        <BackupRow
          key={index}
          backup={backup}
          layout={layout}
          cellText={cellText}
          decimalMark={decimalMark}
          t={t}
        />
      ))}
    </View>
  );
}

function CountRow({ layout, t }: { layout: TableLayout; t: TFunction }) {
  const leadingWidth =
    ARTICLE_WIDTH + UNIT_WIDTH + (layout.showSize ? SIZE_WIDTH : 0);
  return (
    <View style={styles.countRow} wrap={false}>
      <View style={[styles.countLabel, { width: leadingWidth }]}>
        <Text style={styles.countLabelText}>{t("commissioning.box_count")}</Text>
      </View>
      {layout.columns.map((column) => (
        <View key={column.key} style={[styles.count, ...comboCell(layout, column)]}>
          <Text style={styles.countText}>{formatComboCount(column.count)}</Text>
        </View>
      ))}
      <View style={styles.note} />
      <View style={styles.done} />
    </View>
  );
}

/** The packing list of the boxes: a row per article with its amount in one
 *  box of each combination, and under them how many boxes of each to pack. */
const PackingBoxesMatrixPDF = ({
  columns,
  data,
  tenant,
  year,
  week,
  dayName,
  scope,
  showSize = true,
  showCountRow = true,
  cellText = (value) => formatComboCount(value),
  decimalMark = "",
  t,
}: PackingBoxesMatrixPDFProps) => {
  const groups = groupComboColumns(columns, t);
  const fixedWidth =
    ARTICLE_WIDTH + UNIT_WIDTH + (showSize ? SIZE_WIDTH : 0) + DONE_WIDTH;
  const orientation = pickComboOrientation({
    maxComboCount: columns.length,
    fixedWidth,
    flexMinWidth: NOTE_MIN_WIDTH,
  });
  const layout: TableLayout = {
    columns,
    comboWidth: comboColumnWidth({
      orientation,
      comboCount: columns.length,
      fixedWidth,
      flexMinWidth: NOTE_MIN_WIDTH,
      comboIdeal: COMBO_IDEAL,
    }),
    firstOfShareType: groupFirstKeys(groups),
    showSize,
  };
  const listName = t("commissioning.packing_list_boxes");
  return (
    <Document>
      <Page size="A4" orientation={orientation} style={sheetStyles.page}>
        <SheetHeader
          tenant={{ name: tenant.name, logoUrl: tenant.logoUrl }}
          title={listName}
          subtitle={scope}
          sheetDate={{ week, weekday: dayName, date: String(year) }}
          t={t}
        />
        <View style={styles.table}>
          <ComboGroupRow
            groups={groups}
            comboWidth={layout.comboWidth}
            leading={<View style={{ width: fixedWidth - DONE_WIDTH }} />}
            trailing={<View style={styles.rest} />}
          />
          <ColumnLabels layout={layout} t={t} />
          {data.map((item, index) => (
            <ArticleRow
              key={item.id ?? index}
              item={item}
              first={index === 0}
              layout={layout}
              cellText={cellText}
              decimalMark={decimalMark}
              t={t}
            />
          ))}
          {showCountRow && <CountRow layout={layout} t={t} />}
        </View>
        <SheetFooter
          text={`${listName} · ${t("commissioning.KW")} ${week}/${year} · ${dayName}`}
          pages="document"
          t={t}
        />
      </Page>
    </Document>
  );
};

export default PackingBoxesMatrixPDF;
