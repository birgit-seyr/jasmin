import dayjs from "dayjs";
import { useCallback, useMemo } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningOfferGroupsCreate,
  commissioningOfferGroupsDestroy,
  commissioningOfferGroupsPartialUpdate,
  getCommissioningOfferGroupsListQueryKey,
  useCommissioningOfferGroupsList,
} from "@shared/api/generated/commissioning/commissioning";
import type { OfferGroup } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { ToolTipIcon } from "@shared/ui";
import {
  CrudListPage,
  type CrudResource,
  permissionsWithDeletable,
} from "@shared/tables";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import { useDateFormat } from "@hooks/index";
import {
  useNumberColumn,
  useOfferTiers,
} from "@features/commissioning/hooks";

type OfferGroupRow = OfferGroup & TableRecord;

const offerGroupsResource: CrudResource<OfferGroupRow> = {
  useList: useCommissioningOfferGroupsList,
  create: commissioningOfferGroupsCreate,
  update: commissioningOfferGroupsPartialUpdate,
  delete: commissioningOfferGroupsDestroy,
  getListQueryKey: getCommissioningOfferGroupsListQueryKey,
};

// A group has no active flag, so a new row starts empty. Module-level, since
// the list hook needs a stable object to keep its edit callback stable.
const NEW_ROW_DEFAULTS: Record<string, unknown> = {};

export default function ListOfferGroups() {
  const { t } = useTranslation();
  const { isOffice } = useRoles();
  const { formatDateForAPI } = useDateFormat();
  // Same tier source as the offers price columns, so these tier-rabatt columns
  // always match the tiers the tenant actually has.
  const finalTiers = useOfferTiers();
  const numberColumn = useNumberColumn({ title: "#", required: true });
  const permissions = useMemo(
    () => permissionsWithDeletable(isOffice),
    [isOffice],
  );

  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => ({
      ...transformedData,
      valid_from: formatDateForAPI(dayjs()),
    }),
    [formatDateForAPI],
  );

  const columns = useMemo<any[]>(
    () => [
      numberColumn,
      {
        title: <>{t("commissioning.name")}</>,
        dataIndex: "name",
        key: "name",
        inputType: "text",
        required: false,
        width: "16em",
        align: "left",
        // The seeded default group can't be deleted (its delete icon is hidden
        // via can_be_deleted) — flag it so the office knows why.
        render: (value: unknown, record: TableRecord) =>
          record.is_default ? (
            <span>
              {(value as string) ?? ""}
              <ToolTipIcon title={t("commissioning.offer_group_default_hint")} />
            </span>
          ) : (
            ((value as string) ?? "")
          ),
      },
      // One rabatt column per active tier beyond the first (the base price has
      // no rabatt). The model carries tier 2 + 3, so cap at the 2nd/3rd tier.
      ...finalTiers.slice(1, 3).map((tierThreshold, index) => {
        const ordinal = index + 2;
        return {
          title: (
            <>{t("commissioning.rabatt_price_tier", { tier: tierThreshold })}</>
          ),
          dataIndex: `rabatt_price_tier_${ordinal}`,
          key: `rabatt_price_tier_${ordinal}`,
          inputType: "positive_integer",
          required: false,
          suffix: "%",
          width: "12em",
          align: "center",
          render: (value: unknown) => (value ? `${value} %` : ""),
        };
      }),
    ],
    [numberColumn, t, finalTiers],
  );

  return (
    <CrudListPage<OfferGroupRow>
      titleKey="commissioning.list_offer_groups"
      explainerKey="explainers.list_offer_groups"
      resource={offerGroupsResource}
      permissions={permissions}
      withHideInactive={false}
      newRowDefaults={NEW_ROW_DEFAULTS}
      columns={columns}
      customSave={customSave}
      focusIndex="number"
      uniqueCheck={["number"]}
      uniqueCheckMessage={t("validation.unique.number")}
      showSearchBar
      className="w-max custom-jasmin-table"
    />
  );
}
