import type { TFunction } from "i18next";
import type { ReactNode } from "react";
import { getErrorMessage } from "@shared/utils/apiError";
import { nodeText } from "@shared/utils/nodeText";
import type { EditableColumnConfig, TableRecord } from "./types";

/** The keys under which a refusal speaks about the row as a whole rather than
 *  one of its fields: DRF's `non_field_errors`, the canonical shape's `_errors`
 *  and Django's model-wide `__all__`. They name no column, so they neither
 *  border a cell nor lead the banner. */
const NON_FIELD_KEYS = ["non_field_errors", "_errors", "__all__"];

/** The field → message pairs in `source`, but for the `skip` keys: list values
 *  always, a plain string value only when `listsOnly` is off. */
function fieldMessages(
  source: Record<string, unknown>,
  skip: ReadonlySet<string>,
  listsOnly: boolean,
): Record<string, string> {
  const messages: Record<string, string> = {};
  for (const [field, value] of Object.entries(source)) {
    if (skip.has(field)) continue;
    if (Array.isArray(value) && typeof value[0] === "string") {
      messages[field] = value[0];
    } else if (!listsOnly && typeof value === "string") {
      messages[field] = value;
    }
  }
  return messages;
}

/** The form's own refusal: AntD's `validateFields` rejects with the fields
 *  whose rules failed, before anything is sent. */
interface ValidationFailure {
  errorFields: { name: (string | number)[]; errors: string[] }[];
}

function isValidationFailure(error: unknown): error is ValidationFailure {
  return Array.isArray((error as ValidationFailure | null)?.errorFields);
}

interface TitledColumn {
  dataIndex?: unknown;
  title?: ReactNode;
  children?: ReadonlyArray<TitledColumn>;
}

function findTitle(
  columns: ReadonlyArray<TitledColumn>,
  field: string,
): string {
  for (const column of columns) {
    const title =
      (column.dataIndex === field && nodeText(column.title)) ||
      findTitle(column.children ?? [], field);
    if (title) return title;
  }
  return "";
}

/** The title of the column showing `field`, inside a column group too, as
 *  text, else the field's name. */
export function columnTitle(
  columns: ReadonlyArray<TitledColumn>,
  field: string,
): string {
  return findTitle(columns, field) || field;
}

/** The banner for a row the form refused: the required fields left empty by
 *  their titles, then each other refused field with its rule's message. The
 *  required rule's own message says no more than the red border it draws, so
 *  it is recognised and replaced. The cells keep the form's red borders. */
function describeValidationFailure<T extends TableRecord>(
  failure: ValidationFailure,
  columns: EditableColumnConfig<T>[],
  t: TFunction,
): string {
  const required = t("table.required");
  const missing: string[] = [];
  const others: string[] = [];
  for (const { name, errors } of failure.errorFields) {
    const reason = errors[0];
    if (!reason) continue;
    const title = columnTitle(columns, String(name[0]));
    if (reason === required) missing.push(title);
    else others.push(`${title}: ${reason}`);
  }
  const parts = [
    ...(missing.length > 0
      ? [
          t("table.required_missing", {
            fields: missing.join(", "),
            count: missing.length,
          }),
        ]
      : []),
    ...others,
  ];
  return parts.length > 0 ? parts.join("; ") : t("table.save_failed_generic");
}

/**
 * What a failed save shows: the per-field messages behind the red borders, and
 * the banner, led by the titles of the fields at fault. A row the form refused
 * names its empty required fields. The backend speaks two shapes: DRF's
 * top-level `{field: ["msg"]}`, and the canonical `{code, message, details}`,
 * whose `details` hold per-field lists beside scalar context for the coded
 * message (an over-capacity error's `station_day_id`, `year`, `week`) — only
 * the lists name fields.
 */
export function describeSaveFailure<T extends TableRecord>(
  error: unknown,
  columns: EditableColumnConfig<T>[],
  t: TFunction,
): { fieldErrors: Record<string, string>; message: string } {
  if (isValidationFailure(error)) {
    return {
      fieldErrors: {},
      message: describeValidationFailure(error, columns, t),
    };
  }
  const body = (error as { response?: { data?: unknown } } | null)?.response
    ?.data;
  const fieldErrors: Record<string, string> = {};
  if (body && typeof body === "object") {
    const { details } = body as { details?: unknown };
    Object.assign(
      fieldErrors,
      fieldMessages(
        body as Record<string, unknown>,
        new Set([
          "code",
          "message",
          "details",
          "request_id",
          "field",
          ...NON_FIELD_KEYS,
        ]),
        false,
      ),
      details && typeof details === "object"
        ? fieldMessages(
            details as Record<string, unknown>,
            new Set(NON_FIELD_KEYS),
            true,
          )
        : {},
    );
  }
  const message = getErrorMessage(error, t("table.save_failed_generic"));
  const titles = Object.keys(fieldErrors).map((field) =>
    columnTitle(columns, field),
  );
  return {
    fieldErrors,
    message: titles.length > 0 ? `${titles.join(", ")}: ${message}` : message,
  };
}
