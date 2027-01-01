import { Button, Card } from "antd";
import { useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  getCommissioningLabelTemplatesListQueryKey,
  useCommissioningLabelTemplatesCreate,
  useCommissioningLabelTemplatesList,
  useCommissioningLabelTemplatesUpdate,
} from "@shared/api/generated/commissioning/commissioning";
import type { LabelTemplate } from "@shared/api/generated/models";
import { useLabelFarm } from "@features/commissioning/hooks";
import { LabelsPDFGenerator } from "@features/commissioning/pdfs";
import {
  DEFAULT_LAYOUT,
  MAX_LABEL_ELEMENTS,
  layoutOf,
  newElement,
  templateRequest,
  type LabelData,
  type LabelField,
  type LabelLayout,
  type PlacedElement,
} from "@features/commissioning/utils/labelLayout";
import { useDateFormat } from "@hooks/index";
import { useTenantLanguageT } from "@hooks/configuration/useTenantLanguageT";
import {
  ExplainerText,
  LoadFailedAlert,
  LoadingState,
  PageHeader,
  StatusTag,
} from "@shared/ui";
import { notify } from "@shared/utils";
import { todayApiDate } from "@shared/utils/apiDate";
import { getErrorMessage } from "@shared/utils/apiError";
import { writeIntoQuery } from "@shared/utils/writeIntoQuery";
import LabelCanvas from "../components/labels/LabelCanvas";
import LabelElementPanel from "../components/labels/LabelElementPanel";
import LabelFieldPalette from "../components/labels/LabelFieldPalette";
import LabelPrintSettings from "../components/labels/LabelPrintSettings";

/**
 * The editor of the farm's label: its size, how it is printed, and where each
 * piece of information goes on it. Changes stay a draft until saved; a test
 * print shows the draft with sample data on the printer it is set up for.
 */
export default function ConfigurationLabels() {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const queryClient = useQueryClient();
  const { formatDate } = useDateFormat();
  const { farm, logoUrl, bioLogoUrl } = useLabelFarm();

  const {
    data: templates,
    isLoading,
    isError,
    refetch,
  } = useCommissioningLabelTemplatesList();
  const stored = templates?.[0];
  const storedLayout = useMemo(
    () => (stored ? layoutOf(stored) : DEFAULT_LAYOUT),
    [stored],
  );
  const [draft, setDraft] = useState<LabelLayout | null>(null);
  const layout = draft ?? storedLayout;
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selected = layout.elements.find((element) => element.id === selectedId);

  const edit = (change: Partial<LabelLayout>) => setDraft({ ...layout, ...change });
  const editElement = (id: string, change: Partial<PlacedElement>) =>
    edit({
      elements: layout.elements.map((element) =>
        element.id === id ? { ...element, ...change } : element,
      ),
    });
  const removeElement = (id: string) => {
    edit({ elements: layout.elements.filter((element) => element.id !== id) });
    setSelectedId(null);
  };
  const addElement = (field: LabelField, at?: { x: number; y: number }) => {
    const element = newElement(field, layout, at);
    edit({ elements: [...layout.elements, element] });
    setSelectedId(element.id);
  };

  // save() shows the error itself, so the app-wide toast stays silent.
  const create = useCommissioningLabelTemplatesCreate({
    mutation: { meta: { silent: true } },
  });
  const update = useCommissioningLabelTemplatesUpdate({
    mutation: { meta: { silent: true } },
  });
  const saving = create.isPending || update.isPending;
  const save = async () => {
    const savedDraft = draft;
    const data = templateRequest(
      layout,
      stored?.name ?? t("commissioning.labels.template_name"),
    );
    try {
      const saved = stored
        ? await update.mutateAsync({ id: stored.id, data })
        : await create.mutateAsync({ data });
      // Kept as the farm's template at once, so neither a refetch that fails nor
      // one that was read before the save makes the next save create a second one.
      writeIntoQuery<LabelTemplate[]>(
        queryClient,
        getCommissioningLabelTemplatesListQueryKey(),
        (cached) => [
          saved,
          ...(cached ?? []).filter((template) => template.id !== saved.id),
        ],
      );
      // An edit made while the save was on its way stays a draft.
      setDraft((current) => (current === savedDraft ? null : current));
      notify.success(t("commissioning.labels.saved"));
    } catch (error) {
      notify.error(getErrorMessage(error, t("common.action_failed")));
    }
  };

  const sample = useMemo<LabelData>(
    () => ({
      resellerName: tenantT("commissioning.labels.sample.reseller"),
      resellerAddress: tenantT("commissioning.labels.sample.address"),
      resellerCity: tenantT("commissioning.labels.sample.city"),
      article: tenantT("commissioning.labels.sample.article"),
      isOrganic: true,
      isCertified: true,
      sort: tenantT("commissioning.labels.sample.sort"),
      size: "",
      amountPerPu: tenantT("commissioning.labels.sample.amount"),
      deliveryDate: formatDate(todayApiDate()) ?? "",
      orderNumber: tenantT("commissioning.labels.sample.order_number"),
    }),
    [tenantT, formatDate],
  );
  // A sheet is tried out whole, so its alignment on the paper shows.
  const testLabels = useMemo(
    () =>
      Array.from(
        {
          length:
            layout.printMode === "sheet"
              ? layout.sheet.columns * layout.sheet.rows
              : 1,
        },
        () => sample,
      ),
    [layout.printMode, layout.sheet.columns, layout.sheet.rows, sample],
  );

  if (isLoading) {
    return <LoadingState />;
  }
  // A failed load is shown as such, never as a farm without a template: a
  // save from the default would create a second one.
  if (isError && !templates) {
    return <LoadFailedAlert onRetry={() => void refetch()} />;
  }

  return (
    <div>
      <PageHeader title={t("commissioning.labels.template_title")} />
      <div className="labels-editor__actions">
        <Button type="primary" onClick={save} loading={saving} disabled={!draft && !!stored}>
          {t("commissioning.labels.save")}
        </Button>
        <LabelsPDFGenerator
          layout={layout}
          labels={testLabels}
          farm={farm}
          logoUrl={logoUrl}
          bioLogoUrl={bioLogoUrl}
          filename={tenantT("commissioning.labels.test_print_file")}
          buttonText={t("commissioning.labels.test_print")}
        />
        {(draft || !stored) && (
          <StatusTag state="warning">{t("commissioning.labels.unsaved")}</StatusTag>
        )}
      </div>

      {/* Top to bottom: how it prints, the label at its real size, the
          fields to put on it, then the selected field's details. */}
      <div className="labels-editor">
        <Card size="small" title={t("commissioning.labels.print_settings")}>
          <LabelPrintSettings layout={layout} onChange={edit} />
        </Card>
        <LabelCanvas
          layout={layout}
          sample={sample}
          farm={farm}
          logoUrl={logoUrl}
          bioLogoUrl={bioLogoUrl}
          selectedId={selectedId}
          onSelect={setSelectedId}
          onChange={editElement}
          onRemove={removeElement}
          onAdd={addElement}
        />
        <LabelFieldPalette
          onAdd={addElement}
          hiddenFields={farm.organicEnabled ? [] : ["organic_logo", "control_number"]}
          full={layout.elements.length >= MAX_LABEL_ELEMENTS}
        />
        {selected ? (
          <LabelElementPanel
            element={selected}
            onChange={(change) => editElement(selected.id, change)}
            onRemove={() => removeElement(selected.id)}
          />
        ) : (
          <p className="labels-editor__hint">{t("commissioning.labels.select_hint")}</p>
        )}
      </div>

      <ExplainerText>
        {t("explainers.labels_editor")}
      </ExplainerText>
    </div>
  );
}
