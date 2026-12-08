import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import ToolTipIcon from "@shared/ui/ToolTipIcon";

interface NoteColumnOptions {
  /** i18n key of the title, for a page whose note is a note of something
   *  else. Defaults to "commissioning.note". */
  titleKey?: string;
  /** A hint beside the title, for a page where the note does more than
   *  record a remark. */
  tooltipTitle?: string;
  /** Leaves the width open, so the note takes the rest of a short row, with
   *  its text at the left rather than centered in that width. */
  fillRow?: boolean;
  disabled?: EditableColumnConfig<TableRecord>["disabled"];
  className?: string;
  render?: EditableColumnConfig<TableRecord>["render"];
}

/**
 * The free-text `note` column every table shares, at one width. A caller sets
 * what differs through the options rather than by spreading the column, so
 * every note looks alike.
 */
export const useNoteColumn = ({
  titleKey = "commissioning.note",
  tooltipTitle,
  fillRow = false,
  disabled,
  className,
  render,
}: NoteColumnOptions = {}) => {
  const { t } = useTranslation();

  // Destructured primitives/refs are individually compared by React, so this
  // memo only re-runs when something the caller actually changed differs.
  // Don't depend on the whole options object: a caller's options literal is a
  // fresh object every render, which would invalidate the memo every render.
  const noteColumn = useMemo<EditableColumnConfig<TableRecord>>(
    () => ({
      title: (
        <>
          {t(titleKey)}
          {tooltipTitle !== undefined && <ToolTipIcon title={tooltipTitle} />}
        </>
      ),
      dataIndex: "note",
      key: "note",
      inputType: "text",
      required: false,
      ...(fillRow ? { align: "left" as const } : { width: "25em" }),
      ...(disabled !== undefined ? { disabled } : {}),
      ...(className !== undefined ? { className } : {}),
      ...(render !== undefined ? { render } : {}),
    }),
    [t, titleKey, tooltipTitle, fillRow, disabled, className, render],
  );

  return { noteColumn };
};
