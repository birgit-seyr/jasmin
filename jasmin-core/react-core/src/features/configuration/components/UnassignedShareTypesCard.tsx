import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Flex, Select } from "antd";
import { useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  commissioningShareTypesPartialUpdate,
  getCommissioningShareOptionsActiveRetrieveQueryKey,
  getCommissioningShareTypesListQueryKey,
} from "@shared/api/generated/commissioning/commissioning";
import type { ShareType } from "@shared/api/generated/models";
import { ShareTypeEnum } from "@shared/api/generated/models";
import { getShareOptionLabel, notify } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import "./UnassignedShareTypesCard.css";

interface UnassignedShareTypesCardProps {
  shareTypes: ShareType[];
}

/**
 * The share types a host application synced in without a share option. The
 * office picks one for each; until then they show on no planning page.
 */
export default function UnassignedShareTypesCard({
  shareTypes,
}: UnassignedShareTypesCardProps) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [picked, setPicked] = useState<Record<string, ShareTypeEnum>>({});
  const [saving, setSaving] = useState(false);

  const options = useMemo(
    () =>
      Object.values(ShareTypeEnum).map((value) => ({
        value,
        label: getShareOptionLabel(value, t),
      })),
    [t],
  );

  const save = useCallback(async () => {
    setSaving(true);
    // One after another, so two share types picked for the same option meet
    // the backend's overlap check rather than racing into its constraint.
    const failed: Record<string, ShareTypeEnum> = {};
    for (const [id, shareOption] of Object.entries(picked)) {
      try {
        await commissioningShareTypesPartialUpdate(id, {
          share_option: shareOption,
        });
      } catch (error) {
        failed[id] = shareOption;
        notify.error(
          getErrorMessage(
            error,
            t("configuration.unassigned_share_types.save_error"),
          ),
        );
      }
    }
    setPicked(failed);
    setSaving(false);
    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: getCommissioningShareTypesListQueryKey(),
      }),
      queryClient.invalidateQueries({
        queryKey: getCommissioningShareOptionsActiveRetrieveQueryKey(),
      }),
    ]);
  }, [picked, queryClient, t]);

  return (
    <Alert
      type="warning"
      showIcon
      className="mb-16"
      title={t("configuration.unassigned_share_types.title")}
      description={
        <>
          <div className="mb-12">
            {t("configuration.unassigned_share_types.intro")}
          </div>
          <Flex vertical gap={8}>
            {shareTypes.map((shareType) => (
              <Flex key={shareType.id} align="center" gap={12}>
                <span className="unassigned-share-type-name">
                  {shareType.name}
                </span>
                <Select
                  aria-label={t(
                    "configuration.unassigned_share_types.option_for",
                    { name: shareType.name },
                  )}
                  className="unassigned-share-type-select"
                  placeholder={t(
                    "configuration.unassigned_share_types.placeholder",
                  )}
                  options={options}
                  value={picked[shareType.id]}
                  onChange={(value: ShareTypeEnum) =>
                    setPicked((previous) => ({
                      ...previous,
                      [shareType.id]: value,
                    }))
                  }
                />
              </Flex>
            ))}
          </Flex>
          <Button
            type="primary"
            className="mt-12"
            loading={saving}
            disabled={Object.keys(picked).length === 0}
            onClick={save}
          >
            {t("common.save")}
          </Button>
        </>
      }
    />
  );
}
