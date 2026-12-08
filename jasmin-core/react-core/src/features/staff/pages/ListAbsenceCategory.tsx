import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  getStaffAbsenceCategoriesListQueryKey,
  staffAbsenceCategoriesCreate,
  staffAbsenceCategoriesDestroy,
  staffAbsenceCategoriesPartialUpdate,
  useStaffAbsenceCategoriesList,
} from "@shared/api/generated/staff/staff";
import type { AbsenceCategory } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import {
  CrudListPage,
  type CrudResource,
  permissionsWithDeletable,
} from "@shared/tables";
import type {
  EditableColumnConfig,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import { useIsActiveColumn } from "@hooks/index";

type AbsenceCategoryRow = AbsenceCategory & TableRecord;

const absenceCategoriesResource: CrudResource<AbsenceCategoryRow> = {
  useList: useStaffAbsenceCategoriesList,
  create: staffAbsenceCategoriesCreate,
  update: staffAbsenceCategoriesPartialUpdate,
  delete: staffAbsenceCategoriesDestroy,
  getListQueryKey: getStaffAbsenceCategoriesListQueryKey,
};

// The default category takes every absence without a category of its own, so
// it stays switched on; the backend refuses otherwise.
const isDefaultLocked = (record: TableRecord) => Boolean(record.is_default);

export default function ListAbsenceCategory() {
  const { t } = useTranslation();
  // Writes here are office-only on the backend (AbsenceCategoryViewSet,
  // IsOffice); `canEdit` would offer gardener/staff a save the API refuses.
  const { isOffice } = useRoles();
  const isActiveOptions = useMemo(
    () => ({
      disabled: isDefaultLocked,
      tooltipTitle: t("tooltip.is_active_absence_categories"),
    }),
    [t],
  );
  const isActiveColumn = useIsActiveColumn(isActiveOptions);
  const permissions = useMemo(
    () => permissionsWithDeletable(isOffice),
    [isOffice],
  );

  const columns = useMemo<EditableColumnConfig<AbsenceCategoryRow>[]>(
    () => [
      isActiveColumn,
      {
        title: <>{t("staff.name")}</>,
        dataIndex: "name",
        key: "name",
        inputType: "text",
        required: true,
        width: "16em",
        align: "left",
        render: (value, record) =>
          record.is_default
            ? t("staff.absence_category_default", { name: value })
            : (value as string),
      },
    ],
    [isActiveColumn, t],
  );

  return (
    <CrudListPage<AbsenceCategoryRow>
      titleKey="staff.absence_categories"
      descriptionKey="staff.absence_categories_description"
      explainerKey="explainers.list_absence_categories"
      resource={absenceCategoriesResource}
      permissions={permissions}
      columns={columns}
      uniqueCheck={["name"]}
      uniqueCheckMessage={t("staff.absence_category_name_unique")}
      focusIndex="name"
      className="w-max custom-jasmin-table"
    />
  );
}
