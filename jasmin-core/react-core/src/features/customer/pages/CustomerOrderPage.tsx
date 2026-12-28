import { useQueryClient } from "@tanstack/react-query";
import {
  Card,
  Col,
  ConfigProvider,
  Row,
  Segmented,
  Space,
  Typography,
} from "antd";
import type { ThemeConfig } from "antd";
import { ReadOnlyReportTable } from "@shared/tables";
import { ExplainerText, LoadFailedAlert } from "@shared/ui";
import dayjs from "dayjs";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router";
import {
  getCommissioningOffersListQueryKey,
  getCommissioningOrderContentsListQueryKey,
  useCommissioningOffersList,
  useCommissioningOrderContentsList,
  useCommissioningOrdersDeliveryDaysList,
  useCommissioningResellersRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningOffersListParams,
  CommissioningOrderContentsListParams,
  OrderContentListItem,
} from "@shared/api/generated/models";
import type {
  CustomerOrderRow,
  CustomerOrderTableRow,
  OfferRow,
  OtherArticleRow,
} from "@features/customer/types";
import { DaySelector, WeekSelector } from "@shared/selectors";
import { useRoles } from "@shared/auth";
import { useAuth } from "@shared/contexts/AuthContext";
import { useDateFormat, useTenant, useYearWeekState } from "@hooks/index";
import { dateForWeekDayNumber } from "@shared/utils";
import { computeLineNetto, roundHalfUp } from "@shared/utils/lineNetto";
import { useOfferTiers } from "@features/commissioning/hooks/useOfferTiers";
import CustomerOrderHeader from "../components/CustomerOrderHeader";
import CustomerOrderStatus from "../components/CustomerOrderStatus";
import CustomerOrderSummaryCard from "../components/CustomerOrderSummaryCard";
import { findOrderDocuments } from "../utils/orderDocuments";
import { useCustomerOrderColumns } from "@features/customer/hooks/useCustomerOrderColumns";
import { useOtherArticleColumns } from "@features/customer/hooks/useOtherArticleColumns";
import {
  hasPendingChange,
  useCustomerOrderMutations,
} from "@features/customer/hooks/useCustomerOrderMutations";
import { useOrderingDeadline } from "@features/customer/hooks/useOrderingDeadline";
import { useDiscardPendingGuard } from "@features/customer/hooks/useDiscardPendingGuard";

const { Text } = Typography;

// The order tables, flush in their cards: a square, tinted head without rules
// between its cells, and roomy cells. A module constant, so the provider's
// theme keeps its identity across renders.
const ORDER_TABLE_THEME: ThemeConfig = {
  components: {
    Table: {
      headerBg: "var(--color-primary-light)",
      headerColor: "var(--color-text-primary)",
      headerSplitColor: "transparent",
      headerBorderRadius: 0,
      cellPaddingBlockSM: 10,
      cellPaddingInlineSM: 12,
    },
  },
};

/** Whether the customer has ordered some of the offer. */
const isOrdered = (row: CustomerOrderTableRow) =>
  (row.ordered_amount_num ?? 0) > 0;

export default function CustomerOrderPage() {
  const { t } = useTranslation();
  const { user } = useAuth();
  const { logoUrl } = useTenant();
  const { formatDate, dateFormat } = useDateFormat();
  const queryClient = useQueryClient();

  const { resellerId: resellerIdParam } = useParams<{ resellerId: string }>();
  const resellerId =
    resellerIdParam || (user?.reseller_id as string | undefined);

  const {
    selectedYear,
    setSelectedYear,
    selectedWeek,
    setSelectedWeek,
  } = useYearWeekState();
  const currentDay = dayjs().isoWeekday();
  const [selectedDay, setSelectedDay] = useState(
    currentDay - 1 === 6 ? 5 : currentDay - 1,
  );
  const [offerFilter, setOfferFilter] = useState<"all" | "ordered">("all");
  const { data: reseller } = useCommissioningResellersRetrieve(resellerId!, {
    query: { enabled: !!resellerId },
  });

  const { data: orderDeliveryDays } = useCommissioningOrdersDeliveryDaysList();
  const orderDayNumbers = useMemo(() => {
    const list = orderDeliveryDays ?? [];
    return list.map((odd) => odd.day_number as number).sort();
  }, [orderDeliveryDays]);

  const firstOrderDay = orderDayNumbers[0];
  if (firstOrderDay !== undefined && !orderDayNumbers.includes(selectedDay)) {
    setSelectedDay(firstOrderDay);
  }

  const offersParams = useMemo<CommissioningOffersListParams>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek,
      reseller: resellerId!,
    }),
    [selectedYear, selectedWeek, resellerId],
  );

  const {
    data: fetchedOffers,
    isFetching: offersFetching,
    isError: offersFailed,
    refetch: refetchOffers,
  } = useCommissioningOffersList(offersParams, {
    query: { enabled: !!resellerId },
  });
  const offers = useMemo(() => fetchedOffers ?? [], [fetchedOffers]);

  const orderParams = useMemo<CommissioningOrderContentsListParams>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek,
      day_number: selectedDay,
      reseller: resellerId!,
    }),
    [selectedYear, selectedWeek, selectedDay, resellerId],
  );

  const {
    data: rawOrderContents,
    isFetching: orderFetching,
    isError: orderFailed,
    refetch: refetchOrder,
  } = useCommissioningOrderContentsList(orderParams, {
    query: { enabled: !!resellerId },
  });
  const loading = offersFetching || orderFetching;
  // A failed refetch keeps the rows it already has; only a week never loaded
  // has nothing to show.
  const loadFailed =
    !loading &&
    ((offersFailed && !fetchedOffers) || (orderFailed && !rawOrderContents));

  const orderContents = useMemo(
    () => rawOrderContents?.items ?? [],
    [rawOrderContents],
  );

  const oddDefaults = useMemo(
    () => rawOrderContents?.orders_delivery_day_defaults ?? null,
    [rawOrderContents],
  );

  const { orderingDeadline, isOrderingClosed } = useOrderingDeadline(
    oddDefaults,
    selectedYear,
    selectedWeek,
    selectedDay,
  );

  const invalidateOrders = useCallback(
    () =>
      Promise.all([
        queryClient.invalidateQueries({
          queryKey: getCommissioningOrderContentsListQueryKey(orderParams),
        }),
        queryClient.invalidateQueries({
          queryKey: getCommissioningOffersListQueryKey(offersParams),
        }),
      ]),
    [queryClient, orderParams, offersParams],
  );

  const isPastWeek = useMemo(() => {
    // Evaluate "now" inside the memo so it can't go stale if the page
    // outlives a week boundary; its only inputs are the selection.
    const now = dayjs();
    const nowYear = now.isoWeekYear();
    const nowWeek = now.isoWeek();
    const week = selectedWeek ?? nowWeek;
    return (
      selectedYear < nowYear || (selectedYear === nowYear && week < nowWeek)
    );
  }, [selectedYear, selectedWeek]);

  const isReadOnly = isPastWeek || isOrderingClosed;

  // The roles the backend takes a line's price from (office, admin,
  // management); it prices a customer's lines itself. Office users may also
  // change every offer line, the customer's or their own.
  const { isOffice } = useRoles();

  // The offers the customer may order this week, the finalized ones of their
  // offer group; null until the offers have loaded.
  const orderableOfferIds = useMemo(
    () =>
      fetchedOffers
        ? new Set(
            fetchedOffers
              .filter((offer) => offer.is_finalized)
              .map((offer) => offer.id),
          )
        : null,
    [fetchedOffers],
  );
  const isOrderable = useCallback(
    (offerId: string) =>
      isOffice || !orderableOfferIds || orderableOfferIds.has(offerId),
    [isOffice, orderableOfferIds],
  );

  // Rows of an orderable offer feed the offers table. The lines the office
  // added, without an offer or, for a customer, on one they can't order, go to
  // the read-only "other articles" table below: only the office may change
  // them.
  const offerRows = useMemo(
    () =>
      orderContents.filter(
        (item): item is OrderContentListItem & { offer: string } =>
          !!item.offer && isOrderable(item.offer),
      ),
    [orderContents, isOrderable],
  );
  const otherArticleRows = useMemo<OtherArticleRow[]>(
    () =>
      orderContents
        .filter(
          (item) =>
            item.order_id && (!item.offer || !isOrderable(item.offer)),
        )
        .map((item) => ({
          ...item,
          // Real persisted order-content rows always carry an id.
          id: item.id as string,
          order_is_finalized: Boolean(item.order_is_finalized),
        })),
    [orderContents, isOrderable],
  );

  // The order contents response already merges ordered items with unused
  // offers from the backend. Until it is in, the bare offers would show
  // without the amounts already ordered.
  const tableData = useMemo<CustomerOrderTableRow[]>(() => {
    if (!rawOrderContents) return [];
    if (orderContents.length > 0) {
      return offerRows.map((item): CustomerOrderRow => {
        const hasOrder = !!item.order_id;
        return {
          ...item,
          id: item.offer,
          ordered_amount_num: hasOrder ? Number(item.ordered_amount) : null,
          order_content_id: hasOrder ? item.id : null,
          order_price: hasOrder ? Number(item.price_per_unit) : null,
          order_is_finalized: hasOrder ? item.order_is_finalized : false,
        };
      });
    }
    return offers
      .filter((offer) => offer.is_finalized === true)
      .map(
        (offer): OfferRow => ({
          ...offer,
          // Orval marks the server-assigned id readonly-optional; fetched
          // offers always carry one.
          id: offer.id as string,
          ordered_amount_num: null,
          order_content_id: null,
          order_price: null,
          order_is_finalized: false,
        }),
      );
  }, [rawOrderContents, orderContents, offerRows, offers]);

  const orderedCount = useMemo(
    () => tableData.filter(isOrdered).length,
    [tableData],
  );
  const shownRows = useMemo(
    () => (offerFilter === "ordered" ? tableData.filter(isOrdered) : tableData),
    [tableData, offerFilter],
  );

  // Single-tier mode when the tenant hasn't configured tiers — only
  // ``price_1`` is ever picked, no quantity-based escalation.
  const finalTiers = useOfferTiers();

  // Once anything is ordered every row for this reseller/week/day shares one
  // Order, so the first row with an ``order_id`` carries the order number and
  // locked state. ``isLocked`` reflects a finalized order OR an existing
  // delivery note.
  const orderInfo = useMemo(() => {
    const withOrder = orderContents.find((item) => item.order_id);
    if (!withOrder) return null;
    const { order_number: number, order_number_prefix: prefix } = withOrder;
    return {
      number: number && prefix ? `${prefix}-${number}` : number,
      isLocked: withOrder.order_is_finalized || !!withOrder.delivery_note_id,
    };
  }, [orderContents]);

  const documents = useMemo(
    () => findOrderDocuments(orderContents),
    [orderContents],
  );

  const {
    orderAmounts,
    saving,
    stockErrors,
    handleAmountChange,
    discardChanges,
    handleSaveAll,
  } = useCustomerOrderMutations({
    resellerId,
    selectedYear,
    selectedWeek: selectedWeek,
    selectedDay,
    finalTiers,
    setsPrice: isOffice,
    invalidateOrders,
  });

  // Every row is saved, also those the "ordered" filter hides.
  const saveAll = useCallback(() => {
    void handleSaveAll(tableData);
  }, [handleSaveAll, tableData]);

  const columns = useCustomerOrderColumns({
    finalTiers,
    orderAmounts,
    saving,
    isReadOnly,
    orderLocked: Boolean(orderInfo?.isLocked),
    stockErrors,
    onAmountChange: handleAmountChange,
    onSubmit: saveAll,
  });

  const otherArticleColumns = useOtherArticleColumns();

  // The order's saved lines, the other articles included.
  const { lineCount, netTotal } = useMemo(() => {
    const lines = orderContents.filter((item) => item.order_id);
    return {
      lineCount: lines.filter((item) => Number(item.amount) > 0).length,
      netTotal: roundHalfUp(
        lines.reduce((sum, item) => sum + computeLineNetto(item), 0),
      ),
    };
  }, [orderContents]);

  const pendingCount = useMemo(
    () => tableData.filter((row) => hasPendingChange(row, orderAmounts)).length,
    [tableData, orderAmounts],
  );
  const { guard, contextHolder } = useDiscardPendingGuard(pendingCount);

  if (!resellerId) {
    return (
      <div className="customer-order-no-reseller">
        <h1>{t("customer.no_reseller_linked")}</h1>
        <Text type="secondary">{t("customer.contact_admin")}</Text>
      </div>
    );
  }

  const deliveryDate = formatDate(
    dateForWeekDayNumber(selectedYear, selectedWeek, selectedDay),
    `dddd, ${dateFormat}`,
  );

  return (
    <div className="customer-order-page">
      {contextHolder}
      <CustomerOrderHeader reseller={reseller} logoUrl={logoUrl} />

      <div className="mb-16">
        <WeekSelector
          selectedYear={selectedYear}
          setSelectedYear={guard(setSelectedYear)}
          selectedWeek={selectedWeek}
          setSelectedWeek={guard(setSelectedWeek)}
        />
        <DaySelector
          selectedYear={selectedYear}
          selectedWeek={selectedWeek}
          selectedDay={selectedDay}
          setSelectedDay={guard((v: number | null) => {
            if (v !== null) setSelectedDay(v);
          })}
          days={
            orderDayNumbers.length > 0 ? orderDayNumbers : [0, 1, 2, 3, 4, 5]
          }
          suffix={t("commissioning.delivery_day")}
        />
      </div>

      <CustomerOrderStatus
        order={orderInfo}
        deadline={orderingDeadline}
        isClosed={isReadOnly}
        documents={documents}
      />

      <Row gutter={[24, 24]}>
        <Col xs={24} lg={16}>
          <ConfigProvider theme={ORDER_TABLE_THEME}>
            <Card
              className="section-card customer-order-table-card"
              title={t("customer.offer_for", { date: deliveryDate })}
              extra={
                <Space wrap>
                  <Text type="secondary">
                    {t("customer.prices_are_netto")}
                  </Text>
                  <Segmented
                    size="small"
                    aria-label={t("customer.filter_label")}
                    value={offerFilter}
                    onChange={setOfferFilter}
                    options={[
                      {
                        value: "all",
                        label: t("customer.filter_all", {
                          count: tableData.length,
                        }),
                      },
                      {
                        value: "ordered",
                        label: t("customer.filter_ordered", {
                          count: orderedCount,
                        }),
                      },
                    ]}
                  />
                </Space>
              }
            >
              {loadFailed ? (
                <LoadFailedAlert
                  onRetry={() => {
                    void refetchOffers();
                    void refetchOrder();
                  }}
                />
              ) : (
                <ReadOnlyReportTable
                  dataSource={shownRows}
                  columns={columns}
                  rowKey="id"
                  pagination={false}
                  loading={loading}
                  rowClassName={(row) =>
                    isOrdered(row) ? "customer-order-row--ordered" : ""
                  }
                  className="customer-order-table compact-table"
                  scroll={{ x: "max-content" }}
                  emptyText={
                    loading
                      ? ""
                      : offerFilter === "ordered"
                        ? t("customer.no_items")
                        : t("customer.no_offers")
                  }
                />
              )}
            </Card>

            {/* The lines the office added (``otherArticleRows``) — only when
                present, so the table is invisible otherwise. Own columns:
                amount + unit, per-unit price, rabatt, line total. */}
            {otherArticleRows.length > 0 && (
              <Card
                title={t("customer.other_articles")}
                className="section-card customer-order-table-card mt-24"
              >
                <ReadOnlyReportTable
                  dataSource={otherArticleRows}
                  columns={otherArticleColumns}
                  rowKey="id"
                  pagination={false}
                  className="customer-order-table compact-table"
                  scroll={{ x: "max-content" }}
                />
              </Card>
            )}
          </ConfigProvider>
        </Col>
        <Col xs={24} lg={8}>
          <CustomerOrderSummaryCard
            order={orderInfo}
            lineCount={lineCount}
            netTotal={netTotal}
            editable={!isReadOnly && !orderInfo?.isLocked}
            pendingCount={pendingCount}
            saving={saving}
            onSave={saveAll}
            onDiscard={discardChanges}
            documents={documents}
          />
        </Col>
      </Row>
      {isOffice && (
        <ExplainerText title={t("common.info")}>
          {t("explainers.customer_order")}
        </ExplainerText>
      )}
    </div>
  );
}
