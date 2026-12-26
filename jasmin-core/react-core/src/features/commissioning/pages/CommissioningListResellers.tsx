import { Alert, Button, Card } from "antd";
import type { TableColumnsType } from "antd";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  useCommissioningCommissioningListsResellersList,
  useCommissioningDaysWithOrdersRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type {
  CommissioningCommissioningListsResellersListParams,
  CommissioningDaysWithOrdersRetrieveParams,
  CommissioningListResellersEntry,
} from "@shared/api/generated/models";
import { LoadingState, PageHeader, PastWarningMessage } from "@shared/ui";
import { ReadOnlyReportTable } from "@shared/tables";
import OpenResellerButton from "@features/commissioning/components/OpenResellerButton";
import OpenShareArticleButton from "@features/commissioning/components/OpenShareArticleButton";
import { ResellerOrderMobileCards } from "@features/commissioning/components/mobileCards";
import { CommissioningListResellersPDFGenerator } from "@features/commissioning/pdfs";
import { openingDeliveryDay } from "@features/commissioning/utils/openingDeliveryDay";
import { orderLineArticleLabel } from "@features/commissioning/utils/orderLineLabel";
import { DaySelector, WeekSelector } from "@shared/selectors";
import { ExplainerText, MobileStack } from "@shared/ui";
import {
  useIsMobile,
  useNoteColumn,
  useNumberFormat,
  useTenant,
  useVegetableSizeOptions,
  useUnitOptions,
  useYearWeekState,
} from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import {
  formatAmountForUnit,
  formatDayLabel,
  formatPuCount,
  formatWeekLabel,
  generatePdfFilename,
  getDayName,
} from "@shared/utils";

// Derived straight from the generated client — the ``commissioning_lists_resellers``
// endpoint is fully serializer-typed, so there's no parallel interface to keep
// in sync (a hand-written one silently drifts).
type Reseller = CommissioningListResellersEntry;
type OrderContent = Reseller["order"]["contents"][number];

export default function CommissioningListResellers() {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();

  // Read once when the page opens, so the first request already asks for the
  // opening day's week.
  const [openingDay] = useState(openingDeliveryDay);
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState({
      initialYear: openingDay.year,
      initialWeek: openingDay.week,
    });
  const [selectedDay, setSelectedDay] = useState<number | null>(
    openingDay.day,
  );

  const { getUnitLabel } = useUnitOptions();
  const { getVegetableSizeLabel } = useVegetableSizeOptions();
  const { format } = useNumberFormat();
  const { tenantName, logoUrl } = useTenant();
  const isMobile = useIsMobile();

  const listParams = useMemo<CommissioningCommissioningListsResellersListParams>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek,
      day_number: selectedDay!,
    }),
    [selectedYear, selectedWeek, selectedDay],
  );

  const daysParams = useMemo<CommissioningDaysWithOrdersRetrieveParams>(
    () => ({
      year: selectedYear,
      delivery_week: selectedWeek,
    }),
    [selectedYear, selectedWeek],
  );

  const {
    data: resellersData,
    isLoading: loadingResellers,
    isError: ordersFailed,
    refetch: refetchOrders,
  } = useCommissioningCommissioningListsResellersList(listParams, {
      query: {
        enabled: selectedWeek != null && selectedDay != null,
      },
    });

  const { data: daysData } = useCommissioningDaysWithOrdersRetrieve(
    daysParams,
    {
      query: {
        enabled: selectedWeek != null,
      },
    },
  );

  // Only the resellers with something to pack get a card and a page.
  const resellers = useMemo(
    () =>
      (resellersData ?? []).filter(
        (reseller) => reseller.order.contents.length > 0,
      ),
    [resellersData],
  );
  const daysWithOrders = daysData?.days ?? [];

  const { noteColumn } = useNoteColumn();

  const columns: TableColumnsType<OrderContent> = useMemo(
    () => [
      {
        title: t("commissioning.amount"),
        dataIndex: "amount_pu",
        key: "amount_pu",
        width: "12em",
        render: (_, record) => {
          const amount = Number(record.amount);
          const amountPerPu = Number(record.amount_per_pu);

          if (isNaN(amount) || isNaN(amountPerPu) || amountPerPu === 0) {
            return "-";
          }

          const puCount = formatPuCount(amount / amountPerPu, format);
          const formattedAmount = formatAmountForUnit(amount, record.unit, format);

          return (
            <>
              {puCount} {t("commissioning.pu")}{" "}
              <span className="text-bold">
                ({formattedAmount} {getUnitLabel(record.unit)})
              </span>
            </>
          );
        },
      },
      {
        title: t("commissioning.share_article"),
        dataIndex: "share_article_name",
        key: "share_article_name",
        width: "18em",
        align: "left",
        render: (_, record) => (
          <>
            {orderLineArticleLabel(record, getVegetableSizeLabel)}
            <OpenShareArticleButton shareArticleId={record.share_article_id} />
          </>
        ),
      },
      {
        title: t("commissioning.per_pu"),
        dataIndex: "share_article_amount_per_pu",
        key: "share_article_amount_per_pu",
        width: "10em",
        align: "center",
        render: (_, record) => (
          <>
            ({format(Number(record.amount_per_pu), 2)}{" "}
            {getUnitLabel(record.unit)}/{t("commissioning.pu")})
          </>
        ),
      },
      noteColumn as TableColumnsType<OrderContent>[number],
    ],
    [t, getUnitLabel, getVegetableSizeLabel, noteColumn, format],
  );

  const generateFilename = useMemo(() => {
    return generatePdfFilename([
      tenantT("commissioning.commissioning_list_reseller"),
      selectedYear,
      formatWeekLabel(selectedWeek, tenantT),
      formatDayLabel(selectedDay, tenantT),
    ]);
  }, [selectedYear, selectedWeek, selectedDay, tenantT]);

  return (
    <div>
      <PageHeader title={t("commissioning.commissioning_list_reseller")} />
      <MobileStack>
        <WeekSelector
          selectedYear={selectedYear}
          setSelectedYear={setSelectedYear}
          selectedWeek={selectedWeek}
          setSelectedWeek={setSelectedWeek}
        />
        <DaySelector
          selectedDay={selectedDay}
          setSelectedDay={setSelectedDay}
          selectedWeek={selectedWeek}
          selectedYear={selectedYear}
          days={[0, 1, 2, 3, 4, 5, 6]}
          suffix={t("commissioning.delivery_day")}
          usesDaysWithOrders={true}
          daysWithOrders={daysWithOrders}
        />
      </MobileStack>
      {!isMobile && (
        <div className="section-divider">
          <CommissioningListResellersPDFGenerator
            data={resellers.length > 0 ? resellers : null}
            tenant={{ name: tenantName, logoUrl }}
            year={selectedYear}
            week={selectedWeek}
            dayName={getDayName(selectedDay, tenantT)}
            filename={generateFilename}
            buttonText={t("download.commissioning_list")}
            t={tenantT}
          />
        </div>
      )}
      <div
        style={{ marginTop: isMobile ? "1em" : "4em", marginBottom: "2em" }}
      ></div>
      <div>
        {loadingResellers ? (
          <LoadingState />
        ) : ordersFailed ? (
          // A failed load is shown as such, never as a day without orders.
          <Alert
            type="error"
            showIcon
            title={t("table.load_failed_title")}
            description={t("table.load_failed_hint")}
            action={
              <Button size="small" onClick={() => refetchOrders()}>
                {t("table.retry")}
              </Button>
            }
            className="editable-table-banner"
          />
        ) : resellers.length === 0 ? (
          <PastWarningMessage>
            <div className="text-center p-0">
              {t("commissioning.no_orders_title")}
            </div>
          </PastWarningMessage>
        ) : (
          resellers.map((reseller) => (
            <Card
              key={reseller.id}
              className="reseller-order-card"
              // Trim Ant Design's Card chrome on both slots so the
              // pink reseller-card-header chip starts at the same
              // left edge as the table below it. Without this, the
              // header sits inside .ant-card-head's default 24px
              // horizontal padding while the body is at 8px — they
              // look misaligned.
              styles={{
                body: { padding: 8 },
                header: { padding: 8 },
              }}
              title={
                <div className="reseller-card-header">
                  <span>
                    {reseller.name}
                    <OpenResellerButton resellerId={reseller.id} />
                  </span>
                  {reseller.order.note && (
                    <span className="reseller-card-header-note">
                      — {reseller.order.note}
                    </span>
                  )}
                </div>
              }
            >
              {isMobile ? (
                <ResellerOrderMobileCards lines={reseller.order.contents} />
              ) : (
                <ReadOnlyReportTable
                  columns={columns}
                  dataSource={reseller.order.contents}
                  rowKey="id"
                  pagination={false}
                  emptyText={t("common.no_orders_available")}
                />
              )}
            </Card>
          ))
        )}
      </div>
      {!isMobile && (
        <ExplainerText title={t("common.info")}>
          {t("explainers.commissioning_lists")}
        </ExplainerText>
      )}
    </div>
  );
}
