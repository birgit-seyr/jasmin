import { useQueryClient } from "@tanstack/react-query";
import { Checkbox, Modal, Space, Typography } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { ModalCancelSaveFooter } from "@shared/modals/shared";
import NumberInput from "@shared/ui/NumberInput";
import {
  commissioningVirtualVariationComponentsCreate,
  getCommissioningVirtualVariationComponentsListQueryKey,
  useCommissioningShareTypeVariationsList,
  useCommissioningVirtualVariationComponentsList,
} from "@shared/api/generated/commissioning/commissioning";
import { notify } from '@shared/utils';
import { getErrorMessage } from "@shared/utils/apiError";
import { getShareTypeVariationSizeLabelPure } from "@hooks/index";
import { LoadFailedAlert, LoadingState } from "@shared/ui";
import { possibleComponents } from "@features/commissioning/utils/shareSizeComposition";

import "./VirtualComponentModal.css";

const { Text } = Typography;

interface VirtualComponentModalProps {
  open: boolean;
  onClose: () => void;
  share_type: string | number | null;
  share_type_variation: string | number | null;
  /** The size it packs, which names it. */
  share_type_variation_size?: string | null;
  /** The size's own name, shown in its place where it has one. */
  share_type_variation_size_name?: string | null;
  onSave?: (data: {
    share_type_variation: string | number | null;
    components: { physical_variation: string; quantity: number }[];
  }) => void;
  /** Always opened from inside ShareTypeVariationModal (a sibling modal with
   *  no AntD nesting auto-lift), so default above the parent's 1000. */
  zIndex?: number;
}

export default function VirtualComponentModal({
  open,
  onClose,
  share_type,
  share_type_variation,
  share_type_variation_size,
  share_type_variation_size_name,
  onSave,
  zIndex = 1100,
}: VirtualComponentModalProps) {
  const [saving, setSaving] = useState(false);
  // A null quantity is a field cleared mid-edit; it stays empty while the user
  // types and is saved as 1.
  const [selectedVariations, setSelectedVariations] = useState<
    Record<string, number | null>
  >({});
  // Whether selectedVariations holds the stored composition of this opening.
  const [seeded, setSeeded] = useState(false);

  const { t } = useTranslation();
  const queryClient = useQueryClient();

  const queryEnabled = open && !!share_type && !!share_type_variation;

  const {
    data: variationsData,
    isLoading: variationsLoading,
    isError: variationsError,
    refetch: refetchVariations,
  } = useCommissioningShareTypeVariationsList(
    queryEnabled ? { share_type: String(share_type) } : undefined,
    { query: { enabled: queryEnabled } },
  );

  const {
    data: existingComponents,
    isFetching: componentsFetching,
    isError: componentsError,
    refetch: refetchComponents,
  } = useCommissioningVirtualVariationComponentsList(
    queryEnabled
      ? { virtual_variation: String(share_type_variation) }
      : undefined,
    { query: { enabled: queryEnabled } },
  );

  // Saving replaces the whole composition, so the list and Save wait until the
  // stored one is seeded. A refetch that fails after that hides nothing.
  const loadFailed =
    (variationsError && !variationsData) || (componentsError && !seeded);
  const loading = !loadFailed && (variationsLoading || !seeded);

  // A component it already has stays listed even where it is composed itself,
  // so it can be taken out.
  const availableVariations = useMemo(() => {
    const variations = variationsData ?? [];
    const packed = variations.find(
      (variation) => variation.id === String(share_type_variation),
    );
    const listed = new Set([
      ...(existingComponents ?? []).map(
        (component) => component.physical_variation,
      ),
      ...(packed ? possibleComponents(variations, packed) : []).map(
        (variation) => variation.id,
      ),
    ]);
    return variations.filter((variation) => listed.has(variation.id));
  }, [variationsData, existingComponents, share_type_variation]);

  // Seed selectedVariations ONCE per open, when the components data first
  // arrives. The ``seeded`` guard stops a background refetch (existingComponents
  // getting a new reference) from re-seeding and clobbering the user's
  // in-progress checkbox / quantity edits. Reset on close so the next open
  // re-seeds. Data cached from an earlier opening can predate the last save, so
  // the seed waits for the opening's own fetch.
  const [wasVisible, setWasVisible] = useState(open);
  if (open !== wasVisible) {
    setWasVisible(open);
    if (!open) {
      setSelectedVariations({});
      setSeeded(false);
    }
  }
  if (
    open &&
    !seeded &&
    existingComponents &&
    !componentsFetching &&
    !componentsError
  ) {
    const selections: Record<string, number> = {};
    existingComponents.forEach((component) => {
      selections[component.physical_variation] = component.quantity;
    });
    setSelectedVariations(selections);
    setSeeded(true);
  }

  const handleCheckboxChange = useCallback(
    (variationId: string | number, checked: boolean) => {
      setSelectedVariations((prev) => {
        if (checked) {
          return { ...prev, [variationId]: 1 };
        } else {
          const newState = { ...prev };
          delete newState[variationId];
          return newState;
        }
      });
    },
    [],
  );

  const handleQuantityChange = useCallback(
    (variationId: string | number, quantity: number | null) => {
      setSelectedVariations((prev) => ({
        ...prev,
        [variationId]: quantity,
      }));
    },
    [],
  );

  // Integers only: block the keystroke itself for anything that isn't a digit —
  // no comma, dot, "e", or sign. Control/navigation keys (length > 1: Backspace,
  // arrows, Tab, …) and copy/paste shortcuts still pass through.
  const handleQuantityKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLInputElement>) => {
      if (event.ctrlKey || event.metaKey || event.key.length > 1) return;
      if (!/^\d$/.test(event.key)) event.preventDefault();
    },
    [],
  );

  const handleSave = async () => {
    setSaving(true);
    try {
      const components = Object.entries(selectedVariations).map(
        ([physical_variation, quantity]) => ({
          physical_variation,
          quantity: quantity ?? 1,
        }),
      );

      await commissioningVirtualVariationComponentsCreate({
        virtual_variation: String(share_type_variation),
        components: components.map(({ physical_variation, quantity }) => ({
          physical_variation,
          quantity: String(quantity),
        })),
      });

      void queryClient.invalidateQueries({
        queryKey: getCommissioningVirtualVariationComponentsListQueryKey({
          virtual_variation: String(share_type_variation),
        }),
      });

      notify.success(t("common.saved_successfully"));
      onSave?.({
        share_type_variation,
        components,
      });
      onClose();
    } catch (error) {
      notify.error(getErrorMessage(error, t("common.error_saving")));
    } finally {
      setSaving(false);
    }
  };

  const isSelected = (variationId: string | number) =>
    variationId in selectedVariations;

  return (
    <Modal
      title={
        <div>
          {t("commissioning.virtual_components_for")}{" "}
          {getShareTypeVariationSizeLabelPure(
            share_type_variation_size ?? "",
            t,
            share_type_variation_size_name,
          )}
        </div>
      }
      open={open}
      onCancel={onClose}
      width={400}
      zIndex={zIndex}
      footer={
        <ModalCancelSaveFooter
          onCancel={onClose}
          onPrimary={handleSave}
          loading={saving}
          primaryDisabled={loading || loadFailed}
        />
      }
    >
      {loading ? (
        <LoadingState />
      ) : loadFailed ? (
        <LoadFailedAlert
          onRetry={() => {
            void refetchVariations();
            void refetchComponents();
          }}
        />
      ) : (
        <div>
          <p className="modal-intro">
            {t("commissioning.virtual_components_intro")}
          </p>
          {availableVariations.length === 0 ? (
            <Text type="warning">
              {t("commissioning.no_other_variations")}
            </Text>
          ) : (
            <>
              <div className="virtual-components-list">
                {availableVariations.map((variation) => (
                  <div
                    key={String(variation.id)}
                    className="flex-between virtual-components-row"
                  >
                    <Checkbox
                      checked={isSelected(variation.id!)}
                      onChange={(e) =>
                        handleCheckboxChange(variation.id!, e.target.checked)
                      }
                    >
                      <Text strong>
                        {getShareTypeVariationSizeLabelPure(
                          variation.size,
                          t,
                          variation.size_name,
                        )}
                      </Text>
                    </Checkbox>

                    {isSelected(variation.id!) ? (
                      <Space size="small">
                        <Text type="secondary" className="text-label-sm">
                          {t("commissioning.quantity")}:
                        </Text>
                        <NumberInput
                          min={1}
                          max={5}
                          step={1}
                          precision={0}
                          value={selectedVariations[variation.id!]}
                          onChange={(value) =>
                            handleQuantityChange(variation.id!, value)
                          }
                          onKeyDown={handleQuantityKeyDown}
                          className="virtual-components-quantity"
                          size="small"
                        />
                      </Space>
                    ) : null}
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </Modal>
  );
}
