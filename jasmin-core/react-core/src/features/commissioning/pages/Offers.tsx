/**
 * Offers page. Deliberately thin: selector/modal/selection state and
 * layout live here; the queries + derived flags are ``useOffersData``,
 * every column shape (incl. the price-tier group) is
 * ``useOffersColumns``, and the larger UI sections are components
 * under ``./components/``.
 */

import { Button, Checkbox, Flex } from "antd";
import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import {
  commissioningBulkSendOffersViaEmailCreate,
  commissioningCreateOffersCreate,
  commissioningOffersCreate,
  commissioningOffersDestroy,
  commissioningOffersPartialUpdate,
} from "@shared/api/generated/commissioning/commissioning";
import type { Offer } from "@shared/api/generated/models";
import { useRoles } from "@shared/auth";
import { GenerateIcon, SendIcon } from "@shared/icons";
import { JobProgressDrawer } from "@shared/ui/JobProgressDrawer";
import { SendOffersModal } from "@features/commissioning/modals";
// OfferPDFGenerator statically imports @react-pdf/renderer (it uses
// ``PDFDownloadLink`` for the offer-pdf download). Lazy-loading
// keeps the ~450 kB gzip PDF chunk out of Offers.tsx's eager bundle.
// The component only ever renders when an offer group is selected
// AND all offers are finalized — so the chunk loads on first
// "ready for download" state, not on page open.
const OfferPDFGenerator = lazy(
  () => import("@features/commissioning/pdfs/forResellers/OfferPDFGenerator"),
);
import { generateAndUploadOfferPDFs } from "@features/commissioning/pdfs/forResellers/generateOfferPDF";
import { WeekSelector } from "@shared/selectors";
import { OfferGroupSelector } from "@features/commissioning/selectors";
import {
  EditableTable,
  gatedByPermission,
  wrapApiFunctions,
  isNewRow,
} from "@shared/tables";
import type {
  ApiFunctions,
  TableRecord,
} from "@shared/tables/BasicEditableTable/types";
import {
  EmptyHint,
  ExplainerText,
  PastWarningMessage,
  ToolTipIcon,
  PageHeader,
} from "@shared/ui";
import { AddShareArticleEntry } from "@features/commissioning/components";
import {
  useCapability,
  useTableRowSelection,
  useTenant,
  useTenantSettingToggle,
  useYearWeekState,
} from "@hooks/index";
import { useOffersColumns, useOffersData } from "@features/commissioning/hooks";
import { useBulkEmailSend } from "@features/commissioning/hooks/useBulkEmailSend";
import { isWeekInPast, notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import OfferSendingStatusTable from "@features/commissioning/components/OfferSendingStatusTable";
import OffersBulkActions from "@features/commissioning/components/OffersBulkActions";

export default function Offers() {
  const { isOffice } = useRoles();
  const { selectedYear, setSelectedYear, selectedWeek, setSelectedWeek } =
    useYearWeekState();
  const [selectedOfferGroup, setSelectedOfferGroup] = useState<string | null>(
    null,
  );
  const isPast = useMemo(
    () => isWeekInPast(selectedYear, selectedWeek),
    [selectedYear, selectedWeek],
  );
  // A new offer is stamped with the picked offer group, so adding waits for
  // one to be picked.
  const permissions = useMemo(
    () => ({
      ...gatedByPermission(isOffice && !isPast),
      canAdd: isOffice && !isPast && selectedOfferGroup !== null,
      // The backend decides: finalized or not, an offer goes while nothing is
      // ordered from it and it hasn't been sent by email. A row without the
      // flag falls back to "nothing ordered".
      canDeleteRecord: (record: TableRecord) =>
        typeof record.can_be_deleted === "boolean"
          ? record.can_be_deleted
          : !((record.amount_ordered as number) > 0),
    }),
    [isOffice, isPast, selectedOfferGroup],
  );
  const [isSendOffersModalOpen, setIsSendOffersModalOpen] = useState(false);
  // Without email records the email holds the offers instead of a link to the
  // order page, see ``has_email_records`` in the backend.
  const offersAreLinked = useCapability("email_templates");

  const { t } = useTranslation();
  const { tenant, getSetting, logoUrl, bioLogoUrl } = useTenant();

  const { value: pricesPerPU, onChange: handlePricesPerPUChange } =
    useTenantSettingToggle("offer_prices_are_per_pu", false);

  const {
    value: usePersonalizedOffers,
    onChange: handlePersonalizedOffersChange,
  } = useTenantSettingToggle("use_personalized_offers", true);

  const {
    shareArticleFilters,
    shareArticles,
    refetchShareArticles,
    offerGroupsCount,
    currentOfferGroup,
    otherOfferGroups,
    data,
    isFetching,
    isError,
    invalidateData,
    onSaveSuccess,
    onDeleteSuccess,
    sendingStatus,
    statusLoading,
    invalidateSendingStatus,
    resellersForPdf,
    allFinalized,
  } = useOffersData({
    selectedYear,
    selectedWeek,
    selectedOfferGroup,
    usePersonalizedOffers,
  });

  const { columns } = useOffersColumns({
    shareArticleFilters,
    shareArticles,
    currentOfferGroup,
    selectedOfferGroup,
  });

  const {
    selectedRowKeys,
    onSelectedRowsChange: handleRowSelectionChange,
    rowSelection: rowSelectionConfig,
    clearSelection,
  } = useTableRowSelection(
    (record: TableRecord) => isNewRow(record) || isPast,
  );

  // No ``list`` here: the page owns the data (``useOffersData`` →
  // ``initialData``), so the table must never fetch it itself.
  const apiFunctions = useMemo<ApiFunctions>(
    () =>
      wrapApiFunctions<Offer & TableRecord>({
        create: (payload) => commissioningOffersCreate(payload),
        update: (id, payload) => commissioningOffersPartialUpdate(id, payload),
        delete: (id) => commissioningOffersDestroy(id),
      }),
    [],
  );

  const customSave = useCallback(
    (transformedData: Record<string, unknown>) => {
      return {
        ...transformedData,
        year: selectedYear,
        delivery_week: selectedWeek,
        offer_group: selectedOfferGroup,
      };
    },
    [selectedYear, selectedWeek, selectedOfferGroup],
  );

  const customEdit = useCallback(
    (
      record: TableRecord,
      form: { setFieldsValue: (values: Record<string, unknown>) => void },
    ) => {
      if (isNewRow(record)) {
        const defaultValues = { size: "M" };
        form.setFieldsValue(defaultValues);
        return { ...record, ...defaultValues };
      }
      // Orders move the available amount while the page shows it. With the
      // amount the row opened with, the server keeps the stock as it is when
      // the office left the amount alone, and refuses a new amount once orders
      // have moved the stock since. Taken now, not at the save: a refetch
      // while the row is open updates the row, but not its open form.
      return { ...record, expected_amount: record.amount };
    },
    [],
  );

  const handleSendOffers = async () => {
    if (!selectedOfferGroup) {
      notify.warning(t("commissioning.please_select_offer_group"));
      return;
    }
    setIsSendOffersModalOpen(true);
  };

  const { send: sendOffers, drawer: sendDrawer } = useBulkEmailSend(
    (resellerIds) =>
      commissioningBulkSendOffersViaEmailCreate({
        reseller_ids: resellerIds,
        year: selectedYear,
        delivery_week: selectedWeek,
        // The send modal opens only with a group picked.
        offer_group: selectedOfferGroup ?? "",
      }),
    () => {
      // Closing the drawer refreshes the sending-status table and the offers:
      // the office expects to see the "Sent ✓" markers immediately, and an
      // offer that went out may no longer be deleted.
      invalidateSendingStatus();
      invalidateData();
    },
  );

  const pageIsOpen = useRef(true);
  useEffect(() => {
    pageIsOpen.current = true;
    return () => {
      pageIsOpen.current = false;
    };
  }, []);

  // The backend attaches the uploaded PDFs, so they come before the emails.
  const uploadPdfsAndSendOffers = async (resellerIds: string[]) => {
    await generateAndUploadOfferPDFs({
      year: selectedYear,
      deliveryWeek: selectedWeek,
      offerGroupId: selectedOfferGroup ?? "",
      resellers: sendingStatus.filter(({ id }) => resellerIds.includes(id)),
      personalized: usePersonalizedOffers,
      pricesPerPU,
      tenant,
      getSetting,
      logoUrl,
      bioLogoUrl,
    });
    // Building the PDFs takes a while, and a page that was left has no drawer
    // to follow the send in.
    if (!pageIsOpen.current) {
      throw new Error(t("commissioning.offers_not_sent_page_left"));
    }
    await sendOffers(resellerIds);
  };

  const handleCreateOffer = async () => {
    // Offer creation is intentionally for ALL offer groups: ``CreateOffersView``
    // generates offers for every group and ignores any ``offer_group`` in the
    // payload, so we neither require a selection nor send one. The group
    // selector below only scopes the table/PDF/send view, not creation.
    try {
      const response = await commissioningCreateOffersCreate({
        year: selectedYear,
        delivery_week: selectedWeek,
      } as never);

      const responseData = response as unknown as Record<string, unknown>;
      if (responseData.success) {
        notify.success(
          t("commissioning.offers_created", {
            created: responseData.created_count,
          }),
        );
        invalidateData();
      } else {
        // Map the backend's English sentinel strings to translated
        // keys so the office sees a localized notification. Unknown
        // messages still flow through verbatim (covers ad-hoc
        // error strings the service may add later without a frontend
        // refresh). See ``OfferService.create_offers`` and
        // ``reseller_views.create_offers``.
        const rawMessage = responseData.message as string | undefined;
        const localized =
          rawMessage === "No offer groups found"
            ? t("commissioning.no_offer_groups_found")
            : rawMessage === "No offers created"
              ? t("commissioning.no_offers_created")
              : rawMessage || t("commissioning.no_offers_created");
        notify.info(localized);
      }
    } catch (error) {
      notify.error(
        getErrorMessage(error, t("commissioning.failed_to_create_offers")),
      );
    }
  };

  if (offerGroupsCount === 0) {
    return (
      <div>
        <PageHeader title={t("commissioning.offers")} />
        <PastWarningMessage width="60em">
          {t("commissioning.no_offer_groups_message")}{" "}
          <Link to="/commissioning/list-offer-groups">
            {t("commissioning.manage_offer_groups")}
          </Link>
        </PastWarningMessage>
      </div>
    );
  }

  return (
    <div>
      <PageHeader title={t("commissioning.offers")} />
      <WeekSelector
        selectedYear={selectedYear}
        setSelectedYear={setSelectedYear}
        selectedWeek={selectedWeek}
        setSelectedWeek={setSelectedWeek}
      />
      <div className="section-divider">
        <Button
          icon={<GenerateIcon />}
          onClick={handleCreateOffer}
          disabled={isPast}
          type="primary"
        >
          {t("commissioning.create_offer")}
        </Button>
        <ToolTipIcon title={t("tooltip.offer_creation_button")} />
      </div>
      {/* The group selector + reseller list sit BELOW the create button on
          purpose: creation is for all groups, so these only scope the table /
          PDF / send view (and individual-offer adds) below. */}
      <OfferGroupSelector
        selectedOfferGroup={selectedOfferGroup}
        setSelectedOfferGroup={setSelectedOfferGroup}
      />
      {!selectedOfferGroup && (
        <EmptyHint>{t("commissioning.pick_offer_group_hint")}</EmptyHint>
      )}
      <div className="mt-1em">
        <strong>{t("commissioning.reseller_in_this_offer_group")}</strong>{" "}
        <br />
        {currentOfferGroup?.reseller_names}
      </div>
      {!isPast && (
        <div className="bulk-actions-header">
          <strong>{t("commissioning.for_selected")}</strong>
        </div>
      )}

      <OffersBulkActions
        selectedRowKeys={selectedRowKeys}
        onClearSelection={clearSelection}
        onInvalidate={invalidateData}
        otherOfferGroups={otherOfferGroups}
        selectedYear={selectedYear}
        selectedWeek={selectedWeek}
      />
      {isPast && (
        <PastWarningMessage>{t("table.past_week_readonly")}</PastWarningMessage>
      )}
      <EditableTable
        key={`${selectedYear}-${selectedWeek}-${selectedOfferGroup}`}
        columns={columns}
        apiFunctions={apiFunctions}
        focusIndex="share_article_name"
        initialData={data}
        loading={isFetching}
        loadError={isError}
        onRetry={invalidateData}
        customSave={customSave}
        customEdit={customEdit}
        keyboardAddShortcut={true}
        onSaveSuccess={onSaveSuccess}
        onDeleteSuccess={onDeleteSuccess}
        permissions={permissions}
        rowSelection={rowSelectionConfig}
        onSelectedRowsChange={handleRowSelectionChange}
        selectedRowKeys={selectedRowKeys}
      />
      <SendOffersModal
        open={isSendOffersModalOpen}
        onClose={() => setIsSendOffersModalOpen(false)}
        resellers={sendingStatus.map((s) => ({
          id: String(s.id),
          name: String(s.name),
          sent: Boolean(s.sent),
          sent_at: s.sent_at ? String(s.sent_at) : null,
        }))}
        onSend={uploadPdfsAndSendOffers}
        year={selectedYear}
        week={selectedWeek}
        offerGroupName={currentOfferGroup?.name ?? undefined}
      />

      <JobProgressDrawer
        {...sendDrawer}
        title={t("commissioning.send_offers")}
      />
      <AddShareArticleEntry
        disabled={isPast}
        onSuccess={() => refetchShareArticles()}
      />

      <div className="flex-col gap-8 mt-16 mb-16">
        <Flex align="center" gap="8px" component="label">
          <Checkbox
            checked={pricesPerPU}
            onChange={(e) => handlePricesPerPUChange(e.target.checked)}
          />
          <span>{t("settings.reseller.offer_prices_are_per_pu")}</span>
          <ToolTipIcon title={t("tooltip.offer_prices_are_per_pu")} />
        </Flex>
        <Flex align="center" gap="8px" component="label">
          <Checkbox
            checked={usePersonalizedOffers}
            onChange={(e) => handlePersonalizedOffersChange(e.target.checked)}
          />
          <span>{t("commissioning.use_personalized_offers")}</span>
          <ToolTipIcon title={t("tooltip.use_personalized_offers")} />
        </Flex>
      </div>
      <div className="mt-16 mb-16">
        {selectedOfferGroup && data.length > 0 && allFinalized && (
          <>
            <Suspense
              fallback={<Button loading size="medium" type="primary" />}
            >
              <OfferPDFGenerator
                year={selectedYear}
                delivery_week={selectedWeek}
                offerGroupId={selectedOfferGroup}
                buttonText={t("commissioning.download_offers_pdf")}
                buttonSize="medium"
                resellerInfo={null}
                resellers={resellersForPdf}
                pricesPerPU={pricesPerPU}
              />
            </Suspense>
            <ToolTipIcon title={t("tooltip.download_offers_pdf")} />
          </>
        )}
      </div>
      <div className="mt-16 mb-16">
        <Button
          icon={<SendIcon />}
          onClick={handleSendOffers}
          disabled={isPast || data.length === 0 || !allFinalized}
          className="download-pdf-button"
          type="primary"
        >
          {t("commissioning.send_offers_via_email")}
        </Button>
        <ToolTipIcon
          title={t(
            offersAreLinked
              ? "tooltip.send_offers_button"
              : "tooltip.send_offers_button_with_list",
          )}
        />
      </div>
      <OfferSendingStatusTable
        sendingStatus={sendingStatus}
        loading={statusLoading}
      />
      <ExplainerText title={t("common.info")}>
        {t("explainers.offers")}
      </ExplainerText>
    </div>
  );
}
