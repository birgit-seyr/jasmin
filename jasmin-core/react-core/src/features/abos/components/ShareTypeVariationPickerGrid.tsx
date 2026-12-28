import { Badge, Card, Col, Flex, Row, Typography } from "antd";
import { toDisplayHtml } from "@shared/richText/storedHtml";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { useCurrency, useShareTypeVariationSizeOptions } from "@hooks/index";
import type { ShareTypeVariationOption } from "@hooks/useAllShareTypeVariations";
import { SelectedIcon } from "@shared/icons";
import { StatusTag } from "@shared/ui";

const { Title, Text } = Typography;

// Office-authored rich text often glues words with &nbsp; — swap to normal
// spaces so it wraps at word boundaries, and sanitise (this renders HTML).
const cleanDescriptionHtml = (html: string): string =>
  toDisplayHtml(html)
    .replace(/&nbsp;/gi, " ")
    .replace(/\u00a0/g, " ");

interface ShareTypeVariationPickerGridProps {
  variations: ShareTypeVariationOption[];
  onSelect: (variation: ShareTypeVariationOption) => void;
  /** Variation value → active quantity: drives the "N×" already-subscribed badge. */
  activeQuantityByVariation?: Record<string, number>;
  /** When set, the matching card is highlighted (pick-then-confirm flows). */
  selectedValue?: string | number;
  /** Variation values that are full for the term — dimmed with a sold-out tag. */
  soldOutValues?: Set<string>;
}

/**
 * The share-type-variation picker grid: variations grouped by share type, each
 * a rich card (picture/size, price per delivery, office description, the
 * "already subscribed" badge). Shared by ``NewSubscriptionModal`` and the
 * public registration wizard, so both show the SAME cards + info. The modal
 * advances on select; registration passes ``selectedValue`` to highlight the
 * pick and confirm with a quantity afterwards.
 */
export default function ShareTypeVariationPickerGrid({
  variations,
  onSelect,
  activeQuantityByVariation = {},
  selectedValue,
  soldOutValues,
}: ShareTypeVariationPickerGridProps) {
  const { t } = useTranslation();
  const { currencySymbol } = useCurrency();
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();

  const variationsByType = useMemo(() => {
    const groups: Record<
      string,
      { typeName: string; variations: ShareTypeVariationOption[] }
    > = {};
    for (const variation of variations) {
      const key = variation.share_type;
      if (!groups[key]) {
        groups[key] = {
          typeName: variation.share_type_name ?? "",
          variations: [],
        };
      }
      groups[key].variations.push(variation);
    }
    for (const group of Object.values(groups)) {
      group.variations.sort(
        (a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0),
      );
    }
    return Object.values(groups);
  }, [variations]);

  return (
    <div>
      {variationsByType.map((group) => (
        <div key={group.typeName} className="mb-24">
          <Title level={5} className="mb-12">
            {group.typeName}
          </Title>
          <Row gutter={[12, 12]}>
            {group.variations.map((variation) => {
              const activeQty = activeQuantityByVariation[variation.value] ?? 0;
              const selected =
                selectedValue != null &&
                String(selectedValue) === String(variation.value);
              const soldOut =
                soldOutValues?.has(String(variation.value)) ?? false;
              return (
                <Col xs={24} sm={12} key={variation.value}>
                  <Badge
                    count={activeQty > 0 ? `${activeQty}×` : 0}
                    color="var(--color-primary-solid)"
                    offset={[-8, 8]}
                  >
                    <Card
                      hoverable
                      onClick={() => onSelect(variation)}
                      // AntD Card is a plain div — give it button semantics so
                      // keyboard/SR users can select a variation. aria-pressed
                      // exposes the selection that's otherwise border-colour only.
                      // Named by what it shows, so it can be addressed by
                      // any of it.
                      role="button"
                      tabIndex={0}
                      aria-pressed={selected}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onSelect(variation);
                        }
                      }}
                      styles={{ body: { padding: 12 } }}
                      style={{
                        height: "100%",
                        opacity: soldOut ? 0.6 : 1,
                        borderColor: selected
                          ? "var(--color-primary)"
                          : undefined,
                        borderWidth: selected ? 2 : undefined,
                      }}
                    >
                      {/* The share type stands in the heading above the
                          cards; a screen reader reads it with the card. */}
                      <span className="sr-only">{group.typeName}</span>
                      <Flex gap={12} align="flex-start">
                        {/* The picture only shows the variation the share
                            type and the size beside it name. */}
                        {variation.picture ? (
                          <img
                            src={variation.picture}
                            alt=""
                            className="new-subscription-card-image"
                          />
                        ) : (
                          <div className="new-subscription-card-placeholder">
                            {/* A name is too long for the tile and stands
                                beside it in full. */}
                            {!variation.size_name &&
                              getShareTypeVariationSizeLabel(variation.size)}
                          </div>
                        )}
                        <div className="flex-min">
                          <Text strong className="text-14">
                            {getShareTypeVariationSizeLabel(
                              variation.size,
                              variation.size_name,
                            )}
                          </Text>
                          {variation.active_price_per_delivery && (
                            <div>
                              <Text type="secondary" className="text-13">
                                {variation.active_price_per_delivery}{" "}
                                {currencySymbol} / {t("abos.delivery")}
                              </Text>
                            </div>
                          )}
                          {soldOut && (
                            <div className="mt-4">
                              <StatusTag state="failed">
                                {t("abos.sold_out")}
                              </StatusTag>
                            </div>
                          )}
                          {variation.description && (
                            <div
                              className="variation-picker-description"
                              dangerouslySetInnerHTML={{
                                __html: cleanDescriptionHtml(
                                  variation.description,
                                ),
                              }}
                            />
                          )}
                        </div>
                        <SelectedIcon
                          style={{
                            color: "var(--color-primary)",
                            fontSize: 20,
                            opacity: selected || activeQty > 0 ? 1 : 0.15,
                          }}
                        />
                      </Flex>
                    </Card>
                  </Badge>
                </Col>
              );
            })}
          </Row>
        </div>
      ))}
    </div>
  );
}
