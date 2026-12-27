import { Tag, Typography } from "antd";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import type { ShareDelivery } from "@shared/api/generated/models";
import {
  organicStatusLabel,
  organicStatusTagColor,
  type OrganicStatus,
  useDateFormat,
  useNumberFormat,
  useOrganicGate,
  useShareTypeVariationSizeOptions,
  useTenant,
  useUnitOptions,
  useTenantLanguageT,
} from "@hooks/index";
import { formatMemberAmount, removePurchasedSuffix } from "@shared/utils";
import { withoutFloatNoise } from "@shared/utils/amountFormat";
import { DELIVERY_DAY_SHORT_KEYS } from "@shared/utils/weekdayNames";
import DeliveryOptinSwitch from "./DeliveryOptinSwitch";
import { deliveryDate, orderedShareName } from "../utils/memberDeliveries";

const { Text } = Typography;

interface ArticleItem {
  name: string;
  amount: number;
  unit: string;
  size: string;
  sellerName: string | null;
  organicStatus: OrganicStatus | undefined;
}

interface VariationGroup {
  orderedVariation: string;
  isVirtual: boolean;
  physicalVariations: string[];
  articles: ArticleItem[];
  jokerTaken: boolean;
  donationJokerTaken: boolean;
  /** The group's first delivery: its day, and the opt-in it asks for. */
  delivery: ShareDelivery;
}

interface CurrentWeekDeliveryProps {
  shareDeliveries: ShareDelivery[];
  currentWeek: number;
  currentYear: number;
  onToggleOptin?: (delivery: ShareDelivery, optIn: boolean) => void;
  /** Id of the delivery whose opt-in toggle is mid-flight (spinner). */
  togglingOptinId?: string | null;
}

/** Adds a delivery's share contents to its group, summing repeated articles. */
function addArticles(group: VariationGroup, delivery: ShareDelivery) {
  for (const item of delivery.share_content ?? []) {
    const existing = group.articles.find(
      (article) =>
        article.name === item.share_article_name &&
        article.unit === item.unit &&
        article.size === item.size,
    );
    if (existing) {
      existing.amount = withoutFloatNoise(
        existing.amount + Number(item.amount || 0),
      );
      continue;
    }
    group.articles.push({
      name: item.share_article_name ?? "",
      amount: Number(item.amount || 0),
      unit: item.unit,
      size: item.size ?? "",
      sellerName: item.seller_name_for_member_pages ?? null,
      // Targeted narrow: the schema types ``organic_status`` as a free
      // string; the backend only ever emits the OrganicStatus choices.
      organicStatus: (item.organic_status as OrganicStatus | null) ?? undefined,
    });
  }
}

function ArticleList({
  articles,
  showSellerName,
}: {
  articles: ArticleItem[];
  showSellerName: boolean;
}) {
  const { t } = useTranslation();
  const tenantT = useTenantLanguageT();
  const { getUnitLabel } = useUnitOptions();
  const { format } = useNumberFormat();
  const { enabled: organicGateEnabled } = useOrganicGate();

  const amountText = (item: ArticleItem) => {
    const shown = formatMemberAmount(item.amount, item.unit, format);
    return [shown.amount, shown.unit && getUnitLabel(shown.unit)]
      .filter(Boolean)
      .join(" ");
  };

  return (
    <ul className="current-week__articles">
      {articles.map((item) => (
        <li
          key={`${item.name}-${item.unit}-${item.size}`}
          className="current-week__article"
        >
          <span>
            {removePurchasedSuffix(item.name, tenantT)}
            {showSellerName && item.sellerName && (
              <Text type="secondary"> ({item.sellerName})</Text>
            )}
            {organicGateEnabled && organicStatusTagColor(item.organicStatus) && (
              <Tag
                color={organicStatusTagColor(item.organicStatus)}
                className="current-week__organic-tag"
              >
                {organicStatusLabel(t, item.organicStatus)}
              </Tag>
            )}
          </span>
          <span className="current-week__amount">
            {amountText(item)}
          </span>
        </li>
      ))}
    </ul>
  );
}

function GroupArticles({
  group,
  showSellerName,
}: {
  group: VariationGroup;
  showSellerName: boolean;
}) {
  const { t } = useTranslation();

  if (group.articles.length === 0) {
    return <Text type="secondary">{t("members.no_share_content_yet")}</Text>;
  }
  if (!showSellerName) {
    return <ArticleList articles={group.articles} showSellerName={false} />;
  }

  // With seller names on, the farm's own articles and the purchased ones are
  // listed apart.
  const own = group.articles.filter((article) => !article.sellerName);
  const purchased = group.articles.filter((article) => !!article.sellerName);
  return (
    <>
      {own.length > 0 && (
        <>
          <div className="current-week__source">
            {t("members.from_own_fields")}
          </div>
          <ArticleList articles={own} showSellerName />
        </>
      )}
      {purchased.length > 0 && (
        <>
          <div className="current-week__source">{t("members.purchased")}</div>
          <ArticleList articles={purchased} showSellerName />
        </>
      )}
    </>
  );
}

/**
 * This week's delivery, one block per ordered share: the day it is handed out
 * and what is in it. Renders nothing when the member gets nothing this week.
 */
const CurrentWeekDelivery = ({
  shareDeliveries,
  currentWeek,
  currentYear,
  onToggleOptin,
  togglingOptinId,
}: CurrentWeekDeliveryProps) => {
  const { t } = useTranslation();
  const { formatDate, mobileDateFormat } = useDateFormat();
  const { getSetting } = useTenant();
  const usesJokers = getSetting("uses_jokers", true);
  const { getShareTypeVariationSizeLabel } = useShareTypeVariationSizeOptions();
  const showSellerName = Boolean(
    getSetting("show_seller_name_of_share_article_in_share_for_member_on_page"),
  );

  const groups = useMemo(() => {
    const grouped = new Map<string, VariationGroup>();
    for (const delivery of shareDeliveries) {
      if (
        delivery.year !== currentYear ||
        delivery.delivery_week !== currentWeek
      ) {
        continue;
      }
      const orderedName = orderedShareName(
        delivery,
        getShareTypeVariationSizeLabel,
      );
      let group = grouped.get(orderedName);
      if (!group) {
        group = {
          orderedVariation: orderedName,
          isVirtual:
            (delivery.ordered_variation_type ||
              delivery.share_type_variation_type) === "virtual",
          physicalVariations: [],
          articles: [],
          jokerTaken: false,
          donationJokerTaken: false,
          delivery,
        };
        grouped.set(orderedName, group);
      }
      const physicalName = getShareTypeVariationSizeLabel(
        delivery.share_type_variation_size,
        delivery.share_type_variation_size_name,
      );
      if (!group.physicalVariations.includes(physicalName)) {
        group.physicalVariations.push(physicalName);
      }
      group.jokerTaken ||= Boolean(delivery.joker_taken);
      group.donationJokerTaken ||= Boolean(delivery.donation_joker_taken);
      addArticles(group, delivery);
    }
    return [...grouped.values()];
  }, [shareDeliveries, currentYear, currentWeek, getShareTypeVariationSizeLabel]);

  if (groups.length === 0) return null;

  const shortWeekday = (dayNumber: number) => {
    const dayKey = DELIVERY_DAY_SHORT_KEYS[dayNumber];
    return dayKey ? t(dayKey) : "";
  };

  return (
    <section className="current-week">
      <h3 className="member-deliveries__heading">
        {t("members.this_week_heading", { week: currentWeek })}
      </h3>
      {groups.map((group) => (
        <div key={group.orderedVariation} className="current-week__group">
          <div className="current-week__date">
            <span className="current-week__weekday">
              {shortWeekday(group.delivery.delivery_day_number)}
            </span>
            <span className="current-week__day">
              {formatDate(deliveryDate(group.delivery), mobileDateFormat)}
            </span>
          </div>
          <div className="current-week__body">
            <div className="current-week__title">
              <Text strong>{group.orderedVariation}</Text>
              {group.isVirtual && (
                <Tag color="purple">{group.physicalVariations.join(" + ")}</Tag>
              )}
              {usesJokers && group.jokerTaken && (
                <Tag className="joker-tag">Joker</Tag>
              )}
              {group.donationJokerTaken && (
                <Tag className="joker-tag">{t("members.donation_joker_tag")}</Tag>
              )}
              {group.articles.length > 0 && (
                <Text type="secondary">
                  {t("members.articles_count", {
                    count: group.articles.length,
                  })}
                </Text>
              )}
              {group.delivery.requires_optin && onToggleOptin && (
                <DeliveryOptinSwitch
                  delivery={group.delivery}
                  isPast={false}
                  onToggle={onToggleOptin}
                  toggling={togglingOptinId === group.delivery.id}
                />
              )}
            </div>
            <GroupArticles group={group} showSellerName={showSellerName} />
          </div>
        </div>
      ))}
    </section>
  );
};

export default CurrentWeekDelivery;
