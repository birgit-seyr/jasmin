import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningPlotsCreate,
  commissioningPlotsDestroy,
  commissioningPlotsPartialUpdate,
  getCommissioningPlotsListQueryKey,
  useCommissioningPlotsList,
} from "@shared/api/generated/commissioning/commissioning";
import type { Plot } from "@shared/api/generated/models";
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
import { isFieldDisabled } from "@shared/utils";
import { useIsActiveColumn } from "@hooks/index";

type PlotRow = Plot & TableRecord;

const plotsResource: CrudResource<PlotRow> = {
  useList: useCommissioningPlotsList,
  create: commissioningPlotsCreate,
  update: commissioningPlotsPartialUpdate,
  delete: commissioningPlotsDestroy,
  getListQueryKey: getCommissioningPlotsListQueryKey,
};

export default function ListPlots() {
  const { t } = useTranslation();
  // Writes here are office-only on the backend (PlotViewSet, IsOffice);
  // `canEdit` would offer gardener/staff a save the API refuses.
  const { isOffice } = useRoles();
  const isActiveColumn = useIsActiveColumn();
  const permissions = useMemo(
    () => permissionsWithDeletable(isOffice),
    [isOffice],
  );

  const columns = useMemo<EditableColumnConfig<PlotRow>[]>(
    () => [
      isActiveColumn,
      {
        title: <>{t("commissioning.name")}</>,
        dataIndex: "name",
        key: "name",
        inputType: "text",
        required: true,
        width: "16em",
        align: "left",
        // A forecast shows its plot by name, so the name stays while one uses it.
        disabled: isFieldDisabled,
      },
    ],
    [isActiveColumn, t],
  );

  return (
    <CrudListPage<PlotRow>
      titleKey="commissioning.list_plots"
      descriptionKey="commissioning.plots_description"
      explainerKey="explainers.list_plots"
      resource={plotsResource}
      permissions={permissions}
      columns={columns}
      focusIndex="name"
      showSearchBar
      className="w-max custom-jasmin-table"
    />
  );
}
