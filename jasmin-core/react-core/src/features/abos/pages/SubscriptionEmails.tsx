import { DeliveryStationDaySelector } from "@/features/commissioning/selectors";
import { ShareTypeSelector } from "@shared/selectors";
import { ExplainerText, PageHeader } from "@shared/ui";
import { Card, DatePicker, Flex, Typography } from "antd";
import type { Dayjs } from "dayjs";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useCommissioningSubscriptionMemberEmailsRetrieve } from "@shared/api/generated/commissioning/commissioning";
import { useDateFormat, useDateRangePresets } from "@hooks/index";
import CopyableEmailList from "@features/abos/components/CopyableEmailList";
import "./SubscriptionEmails.css";

const { RangePicker } = DatePicker;
const { Text } = Typography;

/**
 * Email distribution lists ("Emailverteiler"): copyable recipient lists built
 * by filtering active subscriptions — by delivery-station-day, by share type,
 * or by an active-in-date-range window. Each filter lives in its own card and
 * fetches the same ``subscription_member_emails`` endpoint.
 */
export default function SubscriptionEmails() {
  const { t } = useTranslation();
  const { dateFormat, formatDateForAPI } = useDateFormat();
  const presets = useDateRangePresets();

  const [selectedDeliveryStationDay, setSelectedDeliveryStationDay] = useState<
    string | null
  >(null);
  const [selectedShareType, setSelectedShareType] = useState<string | null>(
    null,
  );
  const [range, setRange] = useState<[Dayjs, Dayjs] | null>(null);

  const byStationDay = useCommissioningSubscriptionMemberEmailsRetrieve(
    { delivery_station_day: selectedDeliveryStationDay ?? "" },
    { query: { enabled: !!selectedDeliveryStationDay } },
  );

  const byShareType = useCommissioningSubscriptionMemberEmailsRetrieve(
    { share_type: selectedShareType ?? "" },
    { query: { enabled: !!selectedShareType } },
  );

  const byDateRange = useCommissioningSubscriptionMemberEmailsRetrieve(
    {
      date_from: range ? (formatDateForAPI(range[0]) ?? "") : "",
      date_to: range ? (formatDateForAPI(range[1]) ?? "") : "",
    },
    { query: { enabled: !!range } },
  );

  return (
    <div>
      <PageHeader title={t("abos.emails")} />
      <div className="abos-emails">
        <Card
          className="dark-green-border abos-emails__card"
          title={t("abos.delivery_station_days_emails")}
        >
          <Flex vertical gap="medium" align="start">
            <Text type="secondary">{t("abos.emails_by_station_hint")}</Text>
            <DeliveryStationDaySelector
              selectedDeliveryStationDay={selectedDeliveryStationDay}
              setSelectedDeliveryStationDay={setSelectedDeliveryStationDay}
            />
            <CopyableEmailList
              recipients={byStationDay.data}
              loading={byStationDay.isFetching}
              onRetry={() => void byStationDay.refetch()}
              enabled={!!selectedDeliveryStationDay}
            />
          </Flex>
        </Card>

        <Card
          className="dark-green-border abos-emails__card"
          title={t("abos.share_type_emails")}
        >
          <Flex vertical gap="medium" align="start">
            <Text type="secondary">{t("abos.emails_by_share_type_hint")}</Text>
            <ShareTypeSelector
              selectedShareType={selectedShareType}
              setSelectedShareType={(v) => setSelectedShareType(v)}
              className="share-type-selector--outdented"
            />
            <CopyableEmailList
              recipients={byShareType.data}
              loading={byShareType.isFetching}
              onRetry={() => void byShareType.refetch()}
              enabled={!!selectedShareType}
            />
          </Flex>
        </Card>

        <Card
          className="dark-green-border abos-emails__card"
          title={t("abos.active_subscriptions_date_range_emails")}
        >
          <Flex vertical gap="medium" align="start">
            <Text type="secondary">{t("abos.emails_by_date_range_hint")}</Text>
            <RangePicker
              value={range}
              onChange={(v) =>
                setRange(v && v[0] && v[1] ? [v[0], v[1]] : null)
              }
              presets={presets}
              format={dateFormat}
            />
            <CopyableEmailList
              recipients={byDateRange.data}
              loading={byDateRange.isFetching}
              onRetry={() => void byDateRange.refetch()}
              enabled={!!range}
            />
          </Flex>
        </Card>
      </div>
      <ExplainerText marginTop="0">
        {t("explainers.abos_emails")}
      </ExplainerText>
    </div>
  );
}
