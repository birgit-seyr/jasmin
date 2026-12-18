import {
  useActiveStatusColumn,
  useCapability,
  useCurrency,
  useDateFormat,
  useDefaultTaxRates,
  useTenant,
  useTimeBoundColumns,
} from "@hooks/index";
import {
  commissioningShareTypeVariationPriceCreate,
  commissioningShareTypeVariationPriceDestroy,
  commissioningShareTypeVariationPricePartialUpdate,
  getCommissioningShareTypeVariationPriceListQueryKey,
  useCommissioningShareTypeVariationPriceList,
} from "@shared/api/generated/commissioning/commissioning";
import type { ShareTypeVariationGrossPrice } from "@shared/api/generated/models/shareTypeVariationGrossPrice";
import { useTenantsSettingsUpdateCurrentSettingsUpdate } from "@shared/api/generated/tenants/tenants";
import type { EditableColumnConfig, TableRecord } from "@shared/tables/BasicEditableTable/types";
import { ToolTipIcon } from "@shared/ui";
import { formatApiDate, notify, todayApiDate } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import { parseDateLoose } from "@shared/utils/endOfTerm";
import { roundHalfUp } from "@shared/utils/lineNetto";
import type { ValidityWindow } from "@shared/utils/validityRange";
import { Checkbox } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import TimeBoundEditorModal, { type TimeBoundModalApi } from "../TimeBoundEditorModal";
import { buildCurrencyPriceColumn, buildTaxRateColumn } from "./priceColumns";

// Module-level so the editor's table keeps the same API functions across
// renders. Each call reads the generated client only when it runs, so loading
// this module never touches it.
const SHARE_TYPE_VARIATION_PRICE_API: TimeBoundModalApi<ShareTypeVariationGrossPrice> =
  {
    create: (price) => commissioningShareTypeVariationPriceCreate(price),
    partialUpdate: (id, price) =>
      commissioningShareTypeVariationPricePartialUpdate(id, price),
    destroy: (id) => commissioningShareTypeVariationPriceDestroy(id),
  };

interface ShareTypeVariationPriceModalProps {
  visible: boolean;
  onClose: () => void;
  share_type_variation: string | null;
  share_type_variation_name: string;
  /** The size's validity, which the pickers keep its prices in. */
  sizeValidity?: ValidityWindow | null;
  onSave?: () => void;
}

export default function ShareTypeVariationPriceModal({
  visible,
  onClose,
  share_type_variation,
  share_type_variation_name,
  sizeValidity,
  onSave,
}: ShareTypeVariationPriceModalProps) {
  const { t } = useTranslation();
  const { currencySymbol } = useCurrency();
  const { dateFormat } = useDateFormat();
  const { getSetting, refreshTenant } = useTenant();
  const { shares: defaultTaxRateShares } = useDefaultTaxRates();
  // A host syncs the prices along with the sizes; only the sum of article
  // prices, which the planning compares with, stays the office's to set.
  const pricesFromHost = !useCapability("share_types");
  const newRowDefaults = useMemo(
    () => ({ tax_rate: defaultTaxRateShares }),
    [defaultTaxRateShares],
  );

  // ``allows_solidarity_pricing`` is a TENANT-WIDE setting, edited right here
  // so the office can flip it while setting a variation's prices. Local state
  // mirrors the setting for INSTANT column reveal on toggle; the change is
  // persisted to the tenant and the context refreshed so every other reader
  // (subscriptions, dashboards) agrees.
  const [allowsSolidarity, setAllowsSolidarity] = useState(() =>
    Boolean(getSetting("allows_solidarity_pricing", false)),
  );
  const [
    trialSubscriptionsHaveDifferentPrices,
    setTrialSubscriptionsHaveDifferentPrices,
  ] = useState(() =>
    Boolean(getSetting("trial_subscriptions_have_different_prices", false)),
  );

  // Re-seed when the modal (re)opens or the tenant setting loads/changes, so a
  // value set elsewhere is reflected. While the modal is open the local state
  // stays authoritative: ``getSetting``'s identity only changes once the
  // refetched tenant lands, so an optimistic toggle isn't clobbered mid-save.
  const [seededFrom, setSeededFrom] = useState({ visible, getSetting });
  if (seededFrom.visible !== visible || seededFrom.getSetting !== getSetting) {
    setSeededFrom({ visible, getSetting });
    if (visible) {
      setAllowsSolidarity(
        Boolean(getSetting("allows_solidarity_pricing", false)),
      );
      setTrialSubscriptionsHaveDifferentPrices(
        Boolean(getSetting("trial_subscriptions_have_different_prices", false)),
      );
    }
  }

  const updateSettings = useTenantsSettingsUpdateCurrentSettingsUpdate({
    mutation: { meta: { silent: true } },
  });

  const handleToggleSolidarity = (checked: boolean) => {
    setAllowsSolidarity(checked); // instant: reveal/hide the solidarity column
    updateSettings.mutate(
      { data: { settings: { allows_solidarity_pricing: checked } } },
      {
        onSuccess: () => {
          void refreshTenant();
        },
        onError: (error) => {
          setAllowsSolidarity(!checked); // revert the optimistic toggle
          notify.error(getErrorMessage(error, t("common.error")));
        },
      },
    );
  };

  const handleToggleTrialPrices = (checked: boolean) => {
    setTrialSubscriptionsHaveDifferentPrices(checked); // instant column reveal
    updateSettings.mutate(
      {
        data: {
          settings: { trial_subscriptions_have_different_prices: checked },
        },
      },
      {
        onSuccess: () => {
          void refreshTenant();
        },
        onError: (error) => {
          setTrialSubscriptionsHaveDifferentPrices(!checked); // revert
          notify.error(getErrorMessage(error, t("common.error")));
        },
      },
    );
  };

  const activeStatusColumn = useActiveStatusColumn({
    defaultSortOrder: "descend",
  });
  const { validFromColumn, validUntilColumn } = useTimeBoundColumns({
    overlapGroup: ["share_type_variation"],
    withinPeriod: sizeValidity,
  });

  const columns = useMemo<EditableColumnConfig<TableRecord>[]>(() => {
    const taxRateColumn = buildTaxRateColumn(t, {
      title: t("commissioning.tax_rate"),
      inputType: "positive_integer",
      renderDecimals: 0,
      width: "5em",
    });
    const priceSumArticlesColumn: EditableColumnConfig<TableRecord> = {
      title: (
        <>
          {t("commissioning.price_sum_articles")}
          <ToolTipIcon title={t("tooltip.price_sum_articles")} />
        </>
      ),
      dataIndex: "price_sum_articles",
      key: "price_sum_articles",
      inputType: "positive_decimal2",
      required: false,
      // A row that ended before today stays as it was planned.
      disabled: (record) => {
        const until = parseDateLoose(record.valid_until, dateFormat);
        return until !== null && formatApiDate(until) < todayApiDate();
      },
      width: "9em",
      align: "center",
      render: buildCurrencyPriceColumn({
        title: "",
        dataIndex: "price_sum_articles",
        currencySymbol,
      }).render,
    };

    if (pricesFromHost) {
      // The host's prices are gross; the farm plans with net prices, so the
      // net price is shown, worked out from the gross one and its tax rate.
      const netPriceColumn = buildCurrencyPriceColumn({
        title: t("commissioning.price_netto"),
        dataIndex: "price_per_delivery",
        currencySymbol,
      });
      const formatPrice = netPriceColumn.render;
      return [
        activeStatusColumn,
        validFromColumn,
        validUntilColumn,
        {
          ...netPriceColumn,
          render: (value: unknown, record: TableRecord, index: number) => {
            const gross = parseFloat(String(value ?? ""));
            if (Number.isNaN(gross)) return null;
            const taxRate = parseFloat(String(record.tax_rate ?? "")) || 0;
            const net = roundHalfUp((gross * 100) / (100 + taxRate)).toFixed(2);
            return formatPrice?.(net, record, index);
          },
        },
        priceSumArticlesColumn,
        taxRateColumn,
      ].map((column) =>
        column === priceSumArticlesColumn
          ? column
          : { ...column, disabled: true },
      );
    }

    return [
      activeStatusColumn,
      validFromColumn,
      validUntilColumn,
      buildCurrencyPriceColumn({
        // The brutto price is only a *reference* ("Richtpreis") when
        // solidarity pricing is on — members then choose their own price
        // around it. With solidarity off it is the fixed price, so the
        // hint would be misleading; only show it when solidarity is on.
        title: (
          <>
            {t("commissioning.price_brutto")}
            {allowsSolidarity && (
              <ToolTipIcon
                title={t("tooltip.share_type_variation_price_brutto")}
              />
            )}
          </>
        ),
        dataIndex: "price_per_delivery",
        currencySymbol,
        width: "6em",
        required: true,
      }),
      // Solidarity floor — only when the tenant enables solidarity pricing.
      // Optional (null = no explicit floor; the reference price is the floor).
      ...(allowsSolidarity
        ? [
            buildCurrencyPriceColumn({
              title: (
                <>
                  {t("commissioning.solidarity_min_price")}
                  <ToolTipIcon title={t("tooltip.solidarity_min_price")} />
                </>
              ),
              dataIndex: "solidarity_min_price_per_delivery",
              currencySymbol,
              width: "7em",
              required: false,
            }),
          ]
        : []),
      // Trial prices — only when the tenant charges trial subscriptions
      // differently (``trial_subscriptions_have_different_prices``).
      ...(trialSubscriptionsHaveDifferentPrices
        ? [
            buildCurrencyPriceColumn({
              title: t("commissioning.price_brutto_if_trial"),
              dataIndex: "price_per_delivery_if_trial",
              currencySymbol,
              width: "7em",
              required: false,
            }),
          ]
        : []),
      // Trial solidarity floor — needs BOTH trial prices AND solidarity on
      // (a floor only means something when members set their own price).
      ...(trialSubscriptionsHaveDifferentPrices && allowsSolidarity
        ? [
            buildCurrencyPriceColumn({
              title: (
                <>
                  {t("commissioning.solidarity_min_price_if_trial")}
                  <ToolTipIcon title={t("tooltip.solidarity_min_price")} />
                </>
              ),
              dataIndex: "solidarity_min_price_per_delivery_if_trial",
              currencySymbol,
              width: "8em",
              required: false,
            }),
          ]
        : []),
      taxRateColumn,
      priceSumArticlesColumn,
    ];
  }, [
    t,
    currencySymbol,
    dateFormat,
    activeStatusColumn,
    validFromColumn,
    validUntilColumn,
    allowsSolidarity,
    trialSubscriptionsHaveDifferentPrices,
    pricesFromHost,
  ]);

  return (
    <TimeBoundEditorModal<ShareTypeVariationGrossPrice>
      visible={visible}
      onClose={onClose}
      intro={
        pricesFromHost ? undefined : (
          <div className="mb-1em">
            <p className="modal-intro">{t("commissioning.prices_intro")}</p>
            <div>
              <Checkbox
                checked={allowsSolidarity}
                disabled={updateSettings.isPending}
                onChange={(e) => handleToggleSolidarity(e.target.checked)}
                aria-label={t("settings.payments.allows_solidarity_pricing")}
              >
                {t("settings.payments.allows_solidarity_pricing")}
              </Checkbox>
              <ToolTipIcon
                title={t("settings.payments.allows_solidarity_pricing_desc")}
              />
            </div>
            <div>
              <Checkbox
                checked={trialSubscriptionsHaveDifferentPrices}
                disabled={updateSettings.isPending}
                onChange={(e) => handleToggleTrialPrices(e.target.checked)}
                aria-label={t(
                  "settings.subscriptions.trial_subscriptions_have_different_prices",
                )}
              >
                {t(
                  "settings.subscriptions.trial_subscriptions_have_different_prices",
                )}
              </Checkbox>
              <ToolTipIcon
                title={t(
                  "settings.subscriptions.trial_subscriptions_have_different_prices_desc",
                )}
              />
            </div>
          </div>
        )
      }
      title={
        <div>
          {t("commissioning.prices_for_size")} {share_type_variation_name}
        </div>
      }
      width={800}
      fkField="share_type_variation"
      fkValue={share_type_variation}
      newRowDefaults={newRowDefaults}
      columns={columns}
      editOnly={pricesFromHost}
      listHook={useCommissioningShareTypeVariationPriceList}
      getListQueryKey={getCommissioningShareTypeVariationPriceListQueryKey}
      api={SHARE_TYPE_VARIATION_PRICE_API}
      onSave={onSave}
    />
  );
}
