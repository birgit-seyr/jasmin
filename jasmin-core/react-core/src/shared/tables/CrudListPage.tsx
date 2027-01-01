import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { ExplainerText, HideInactiveSwitch, PageHeader } from "@shared/ui";

import EditableTable from "./BasicEditableTable";
import type {
  EditableColumnConfig,
  EditableTableProps,
  TableRecord,
} from "./BasicEditableTable/types";
import {
  useCrudListPage,
  type CrudListPageApi,
  type UseCrudListPageOptions,
} from "./useCrudListPage";

/** A slot that's either static content or a render-prop receiving the list
 *  state (so CSV buttons / modals can reach `invalidate`, `data`, …). */
type CrudSlot<TRow extends TableRecord> =
  | ReactNode
  | ((list: CrudListPageApi<TRow>) => ReactNode);

export interface CrudListPageProps<
  TRow extends TableRecord,
> extends UseCrudListPageOptions<TRow> {
  /** i18n key for the page title. */
  titleKey: string;
  /** i18n key for the line under the title (optional). */
  descriptionKey?: string;
  /** i18n key for the trailing `ExplainerText` (optional). */
  explainerKey?: string;
  columns: EditableColumnConfig<TRow>[];
  uniqueCheck?: string | string[] | null;
  uniqueCheckMessage?: string | null;
  focusIndex?: string;
  className?: string;
  customSave?: EditableTableProps<TRow>["customSave"];
  showSearchBar?: boolean;
  pagination?: boolean;
  /** Extra actions shown next to the title. Static node or a render-prop
   *  receiving the list state (for a CSV export of the rows the list shows:
   *  `filteredData` after `searchText`). */
  headerActions?: CrudSlot<TRow>;
  /** Content under the title, on the left above the table — for the page's
   *  main action. Static node or a render-prop receiving the list state. */
  toolbar?: CrudSlot<TRow>;
  /** Trailing content after the table (modals, CSV template/upload). Static
   *  node or a render-prop receiving the list state (for `invalidate`, …). */
  children?: CrudSlot<TRow>;
}

/** Resolve a slot that may be a render-prop against the list state. */
function renderSlot<TRow extends TableRecord>(
  slot: CrudSlot<TRow> | undefined,
  list: CrudListPageApi<TRow>,
): ReactNode {
  return typeof slot === "function" ? slot(list) : slot;
}

/**
 * The pure-skeleton commissioning `List*` page as a component: title +
 * (optional) description + hide-inactive switch + `EditableTable` + explainer.
 * Owns all the CRUD boilerplate via {@link useCrudListPage}; the caller supplies
 * only the resource, columns, and i18n keys. Header actions and trailing modals
 * slot in via `headerActions` / `children`, so mid-complexity pages can use it
 * too; genuinely complex pages call `useCrudListPage` directly instead.
 */
export function CrudListPage<TRow extends TableRecord>({
  titleKey,
  descriptionKey,
  explainerKey,
  columns,
  uniqueCheck,
  uniqueCheckMessage,
  focusIndex,
  className,
  customSave,
  showSearchBar,
  pagination,
  headerActions,
  toolbar,
  children,
  ...crudOptions
}: CrudListPageProps<TRow>) {
  const { t } = useTranslation();
  const list = useCrudListPage<TRow>(crudOptions);
  const resolvedHeader = renderSlot(headerActions, list);
  const resolvedToolbar = renderSlot(toolbar, list);
  const resolvedChildren = renderSlot(children, list);

  return (
    <div>
      <PageHeader
        title={t(titleKey)}
        subtitle={descriptionKey && t(descriptionKey)}
        actions={resolvedHeader}
      />
      {resolvedToolbar && <div className="mb-12">{resolvedToolbar}</div>}

      {list.showHideInactive && (
        <HideInactiveSwitch
          value={list.hideInactive}
          onChange={list.setHideInactive}
        />
      )}

      <EditableTable
        columns={columns}
        apiFunctions={list.apiFunctions}
        initialData={list.filteredData}
        savedRowLeavesList={list.savedRowLeavesList}
        loading={list.isLoading}
        loadError={list.loadError}
        onRetry={list.invalidate}
        onSaveSuccess={list.onSaveSuccess}
        onDeleteSuccess={list.onDeleteSuccess}
        customEdit={list.customEdit}
        customSave={customSave}
        permissions={list.permissions}
        uniqueCheck={uniqueCheck}
        uniqueCheckMessage={uniqueCheckMessage}
        uniqueCheckRows={list.data}
        focusIndex={focusIndex}
        showSearchBar={showSearchBar}
        searchText={list.searchText}
        onSearchTextChange={list.setSearchText}
        pagination={pagination}
        className={className}
        keyboardAddShortcut={true}
      />

      {explainerKey && (
        <ExplainerText>
          {t(explainerKey)}
        </ExplainerText>
      )}

      {/* Trailing slot AFTER the explainer — matches where pages put CSV
          upload buttons / modals (a CSV button below the info text). */}
      {resolvedChildren}
    </div>
  );
}
