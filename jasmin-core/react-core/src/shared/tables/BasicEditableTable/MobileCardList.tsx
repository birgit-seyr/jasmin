import { Button, Popconfirm, Space, Tag } from "antd";
import type { Key, ReactNode } from "react";
import { Fragment, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  AddIcon,
  DeleteIcon,
  EditIcon,
  FinalizedIcon,
  SelectedIcon,
} from "@shared/icons";
import { nodeText } from "@shared/utils/nodeText";
import "./MobileCardList.css";
import { canDeleteRow, canEditRow } from "./rowPermissions";
import type {
  EditableColumnConfig,
  EditableTableProps,
  SelectOption,
  TablePermissions,
  TableRecord,
} from "./types";
import LoadingState from "@shared/ui/LoadingState";
import { isNewRow } from "../newRow";

/** Shown when a column has no value for a record; the caller drops such fields. */
export const EMPTY_DISPLAY = "–";

/** Columns whose dataIndex starts with one of these prefixes are shown as tags. */
const TAG_PREFIXES = ["variation_", "offer_group_", "for_all_"];
const isTagColumn = (dataIndex: string) =>
  TAG_PREFIXES.some((p) => dataIndex.startsWith(p));

/** Flatten grouped (parent → children) columns into a flat list. */
function flattenColumns<T extends TableRecord>(
  cols: EditableColumnConfig<T>[],
): EditableColumnConfig<T>[] {
  const flat: EditableColumnConfig<T>[] = [];
  for (const col of cols) {
    if (col.children && Array.isArray(col.children)) {
      flat.push(...flattenColumns(col.children));
    } else if (col.dataIndex && col.dataIndex !== "actions") {
      flat.push(col);
    }
  }
  return flat;
}

/** Resolve a display value for a column.
 *
 * A column's own `render` wins when it has one. It is the same function the
 * desktop table cell uses, so the card shows the value the column author
 * intended — a formatted decimal with its unit, a localized date, a currency
 * amount, a status badge — instead of the raw API string.
 *
 * Without it the card would fall through to `String(raw)` and show the wire
 * value — `"0.000"` for an amount, an ISO `"2026-09-13"` for a date, a bare id
 * for a relation. The fallbacks below (foreign key, select label, checkbox tick)
 * stay as the answer for columns that have no `render`.
 */
function resolveDisplay<T extends TableRecord>(
  col: EditableColumnConfig<T>,
  record: T,
  index: number,
  trueLabel: string,
): ReactNode {
  const raw = (record as Record<string, unknown>)[col.dataIndex];

  if (col.render) {
    const rendered = col.render(raw, record, index);
    // A render that yields nothing means "no value here" — fall through so the
    // caller's `=== EMPTY_DISPLAY` check can drop the field from the card
    // rather than printing a stray "Label:" with empty content.
    if (rendered !== null && rendered !== undefined && rendered !== "") {
      return rendered;
    }
    return EMPTY_DISPLAY;
  }

  // Foreign-key → show the display field
  if (col.foreignKey) {
    const display = (record as Record<string, unknown>)[
      col.foreignKey.displayField
    ];
    if (display) return String(display);
  }

  // Select → map value to label
  if (col.inputType === "select" && col.options) {
    const opts =
      typeof col.options === "function" ? col.options(record) : col.options;
    const match = (opts as SelectOption[]).find(
      (o) => String(o.value) === String(raw),
    );
    if (match) return match.label;
  }

  // Boolean / checkbox
  if (col.inputType === "checkbox") {
    return raw ? <SelectedIcon role="img" aria-label={trueLabel} /> : "";
  }

  if (raw === null || raw === undefined || raw === "") return EMPTY_DISPLAY;
  return String(raw);
}

// ─────────────────────────────────────────────────────────────────────────────

interface MobileCardListProps<T extends TableRecord> {
  data: T[];
  columns: EditableColumnConfig<T>[];
  loading?: boolean;
  /** The page's load failed, which the table's banner says: no "no data" then. */
  loadError?: boolean;
  permissions?: TablePermissions<T>;
  onEdit: (record: T) => void;
  onAdd: () => void;
  onDelete: (key: Key) => void;
  deleteConfirmMessage?: EditableTableProps<T>["deleteConfirmMessage"];
  /** Columns whose dataIndex appears here are shown in the card summary. */
  primaryFields?: string[];
  /** Override default card rendering per record. */
  renderMobileCard?: EditableTableProps<T>["renderMobileCard"];
}

// Cards rendered at first and added per "show more": a phone scrolls a long
// list fine, but rendering hundreds of cards at once is slow on one.
const CARDS_PER_STEP = 20;

function MobileCardList<T extends TableRecord>({
  data,
  columns,
  loading = false,
  loadError = false,
  permissions = {},
  onEdit,
  onAdd,
  onDelete,
  deleteConfirmMessage,
  primaryFields,
  renderMobileCard,
}: MobileCardListProps<T>) {
  const { t } = useTranslation();
  const trueLabel = t("table.yes");
  const flat = useMemo(() => flattenColumns(columns), [columns]);
  const [visibleCount, setVisibleCount] = useState(CARDS_PER_STEP);

  // Determine which columns are "primary" (shown in card body)
  // and which are "tags" (boolean flags shown as small tags).
  const { primary, tags } = useMemo(() => {
    if (primaryFields) {
      return {
        primary: flat.filter(
          (c) =>
            primaryFields.includes(c.dataIndex) && !isTagColumn(c.dataIndex),
        ),
        tags: flat.filter((c) => isTagColumn(c.dataIndex)),
      };
    }
    // Auto-detect: first select/FK column is the title, then amount/unit/size
    return {
      primary: flat.filter(
        (c) =>
          !isTagColumn(c.dataIndex) &&
          c.inputType !== "checkbox" &&
          !c.hidden &&
          !c.hideInModal,
      ),
      tags: flat.filter((c) => isTagColumn(c.dataIndex)),
    };
  }, [flat, primaryFields]);

  if (loading) {
    return <LoadingState />;
  }

  const activeData = data.filter(
    (r) => !isNewRow(r) && r.key !== "summary-row",
  );

  return (
    <div className="mobile-card-list">
      {/* Add button */}
      {permissions.canAdd && (
        <Button
          type="primary"
          icon={<AddIcon />}
          onClick={onAdd}
          block
          className="mobile-card-add-btn"
        >
          {t("table.add_record")}
        </Button>
      )}

      {activeData.length === 0 ? (
        <div className="mobile-card-empty">
          {!loadError && t("table.no_data")}
        </div>
      ) : (
        <>
        {activeData.slice(0, visibleCount).map((record, index) => {
          if (renderMobileCard) {
            return (
              <Fragment key={String(record.key)}>
                {renderMobileCard(
                  record,
                  canEditRow(permissions, record) ? onEdit : undefined,
                )}
              </Fragment>
            );
          }

          const canEditRecord = canEditRow(permissions, record);
          const canDeleteRecord = canDeleteRow(permissions, record);

          // First primary field is the "title"
          const titleCol = primary[0];
          const titleValue = titleCol
            ? resolveDisplay(titleCol, record, index, trueLabel)
            : String(record.key);

          // Is finalized?
          const isFinalized = !!record.is_finalized;

          // Active boolean tags
          const activeTags = tags.filter(
            (c) => !!(record as Record<string, unknown>)[c.dataIndex],
          );

          return (
            <div
              key={String(record.key)}
              className={`mobile-card-item ${isFinalized ? "mobile-card-finalized" : ""}`}
            >
              {/* Left: content. The "edit" button role lives HERE (not on the
                  outer card) so it has no interactive descendants — the action
                  buttons are a sibling column, keeping the ARIA valid. role +
                  tabIndex + onKeyDown are set together when editable. */}
              <div
                className="mobile-card-content"
                role={canEditRecord ? "button" : undefined}
                tabIndex={canEditRecord ? 0 : undefined}
                onClick={() => canEditRecord && onEdit(record)}
                onKeyDown={
                  canEditRecord
                    ? (e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onEdit(record);
                        }
                      }
                    : undefined
                }
              >
                <div className="mobile-card-title">
                  {/* The finalized check, named for screen readers. */}
                  {isFinalized && (
                    <FinalizedIcon
                      className="mobile-card-finalized-icon"
                      role="img"
                      aria-label={t("commissioning.finalized")}
                    />
                  )}
                  {titleValue}
                </div>

                {/* Secondary fields */}
                <div className="mobile-card-details">
                  {primary.slice(1, 4).map((col) => {
                    const val = resolveDisplay(col, record, index, trueLabel);
                    if (val === EMPTY_DISPLAY) return null;
                    return (
                      <span key={col.dataIndex} className="mobile-card-detail">
                        <span className="mobile-card-detail-label">
                          {nodeText(col.title)}:
                        </span>{" "}
                        {val}
                      </span>
                    );
                  })}
                </div>

                {/* Tag pills */}
                {activeTags.length > 0 && (
                  <div className="mobile-card-tags">
                    {activeTags.map((c) => (
                      <Tag key={c.dataIndex} className="mobile-card-tag">
                        {nodeText(c.title)}
                      </Tag>
                    ))}
                  </div>
                )}
              </div>

              {/* Right: actions. Wrapper only stops the card's click/keydown
                  (edit) from firing when an inner action is activated — not a
                  control itself. */}
              {/* eslint-disable-next-line jsx-a11y/no-static-element-interactions -- propagation boundary around interactive children */}
              <div
                className="mobile-card-actions"
                onClick={(e) => e.stopPropagation()}
                onKeyDown={(e) => e.stopPropagation()}
              >
                <Space orientation="vertical" size={8}>
                  <Button
                    className="mobile-card-action-btn"
                    type="text"
                    icon={<EditIcon />}
                    onClick={() => onEdit(record)}
                    disabled={!canEditRecord}
                    aria-label={t("table.edit")}
                  />
                  {canDeleteRecord && (
                    <Popconfirm
                      title={
                        deleteConfirmMessage?.(record) ?? t("table.delete_confirm")
                      }
                      onConfirm={() => onDelete(record.key)}
                      okText={t("table.yes")}
                      cancelText={t("table.no")}
                      icon={null}
                    >
                      <Button
                        className="mobile-card-action-btn"
                        type="text"
                        danger
                        icon={<DeleteIcon />}
                        aria-label={t("table.delete")}
                      />
                    </Popconfirm>
                  )}
                </Space>
              </div>
            </div>
          );
        })}
        {activeData.length > visibleCount && (
          <Button
            block
            className="mobile-card-more-btn"
            onClick={() => setVisibleCount((count) => count + CARDS_PER_STEP)}
          >
            {t("table.show_more", {
              count: Math.min(CARDS_PER_STEP, activeData.length - visibleCount),
            })}
          </Button>
        )}
        </>
      )}
    </div>
  );
}

export default MobileCardList;
