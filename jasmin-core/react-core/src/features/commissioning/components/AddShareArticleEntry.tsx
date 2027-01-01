import { useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useState } from "react";
import type { FC } from "react";
import { useTranslation } from "react-i18next";
import { ShareArticleModal } from '@features/commissioning/modals';
import { getCommissioningShareArticlesListQueryKey } from "@shared/api/generated/commissioning/commissioning";
import { AddIcon } from "@shared/icons";

interface AddShareArticleEntryProps {
  disabled?: boolean;
  defaultValues?: Record<string, unknown>;
}

const AddShareArticleEntry: FC<AddShareArticleEntryProps> = ({
  disabled = false,
  defaultValues,
}) => {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [isOpen, setIsOpen] = useState(false);

  return (
    <>
      <ShareArticleModal
        open={isOpen}
        onClose={() => setIsOpen(false)}
        onSuccess={() => {
          setIsOpen(false);
          // Every loaded article list: the pages load them with different filters.
          void queryClient.invalidateQueries({
            queryKey: getCommissioningShareArticlesListQueryKey(),
          });
        }}
        defaultValues={defaultValues}
      />
      <Button
        type="dashed"
        icon={<AddIcon />}
        onClick={() => setIsOpen(true)}
        disabled={disabled}
        className="new-share-article-entry-button"
      >
        {t("commissioning.add_share_article")}
      </Button>
    </>
  );
};

export default AddShareArticleEntry;
