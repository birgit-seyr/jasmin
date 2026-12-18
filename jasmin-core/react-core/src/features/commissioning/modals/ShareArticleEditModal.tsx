import { useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import {
  commissioningShareArticlesPartialUpdate,
  useCommissioningShareArticlesRetrieve,
} from "@shared/api/generated/commissioning/commissioning";
import type { ShareArticle } from "@shared/api/generated/models";
import { PricesIcon } from "@shared/icons";
import { RecordEditModal, wrapApiFunctions } from "@shared/tables";
import type { TableRecord } from "@shared/tables/BasicEditableTable/types";
import {
  saveAsExtraArticle,
  useExtraArticleListColumns,
} from "@features/commissioning/hooks/columns/useExtraArticleListColumns";
import { useShareArticleEditing } from "@features/commissioning/hooks/columns/useShareArticleEditing";
import ShareArticleExtraPriceModal from "./prices/ShareArticleExtraPriceModal";
import ShareArticlePriceModal from "./prices/ShareArticlePriceModal";

type ShareArticleRow = ShareArticle & TableRecord;

interface ShareArticleEditModalProps {
  shareArticleId: string;
  onClose: () => void;
}

interface ArticleDialogProps {
  article: ShareArticleRow;
  onClose: () => void;
  onChanged: () => void;
  openPrices: () => void;
}

const apiFunctions = wrapApiFunctions<ShareArticleRow>({
  update: (id, payload) => commissioningShareArticlesPartialUpdate(id, payload),
});

function PricesButton({ onClick }: { onClick: () => void }) {
  const { t } = useTranslation();
  return (
    <Button
      block
      icon={<PricesIcon />}
      className="record-modal-action"
      onClick={onClick}
    >
      {t("commissioning.manage_prices")}
    </Button>
  );
}

function RegularArticleDialog({
  article,
  onClose,
  onChanged,
  openPrices,
}: ArticleDialogProps) {
  const { columns, customSave } = useShareArticleEditing({
    activeFilter: "all",
    priceModalColumn: null,
  });
  return (
    <RecordEditModal<ShareArticleRow>
      record={article}
      columns={columns}
      apiFunctions={apiFunctions}
      customSave={customSave}
      onClose={onClose}
      onSaveSuccess={onChanged}
      extra={<PricesButton onClick={openPrices} />}
    />
  );
}

function ExtraArticleDialog({
  article,
  onClose,
  onChanged,
  openPrices,
}: ArticleDialogProps) {
  const columns = useExtraArticleListColumns(null);
  return (
    <RecordEditModal<ShareArticleRow>
      record={article}
      columns={columns}
      apiFunctions={apiFunctions}
      customSave={saveAsExtraArticle}
      onClose={onClose}
      onSaveSuccess={onChanged}
      extra={<PricesButton onClick={openPrices} />}
    />
  );
}

/**
 * A share article's edit dialog, as on its list (the extra-article list for an
 * extra), opened from a page that shows the article, with its prices a click
 * away. A change reloads the page's data, which carries the article's name.
 */
export default function ShareArticleEditModal({
  shareArticleId,
  onClose,
}: ShareArticleEditModalProps) {
  const queryClient = useQueryClient();
  const { data } = useCommissioningShareArticlesRetrieve(shareArticleId);
  const [pricesOpen, setPricesOpen] = useState(false);
  const changed = useRef(false);

  const article = useMemo(
    () => (data ? ({ ...data, key: data.id } as ShareArticleRow) : undefined),
    [data],
  );
  const markChanged = () => {
    changed.current = true;
  };
  const close = () => {
    if (changed.current) void queryClient.invalidateQueries();
    onClose();
  };

  if (!article) return null;
  const dialogProps = {
    article,
    onClose: close,
    onChanged: markChanged,
    openPrices: () => setPricesOpen(true),
  };
  const PriceModal = article.is_extra
    ? ShareArticleExtraPriceModal
    : ShareArticlePriceModal;
  return (
    <>
      {article.is_extra ? (
        <ExtraArticleDialog {...dialogProps} />
      ) : (
        <RegularArticleDialog {...dialogProps} />
      )}
      {pricesOpen && (
        <PriceModal
          visible
          onClose={() => setPricesOpen(false)}
          onSave={markChanged}
          share_article={shareArticleId}
          share_article_name={article.name}
        />
      )}
    </>
  );
}
