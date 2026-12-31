import { useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { useCommissioningSharesDeliveryDaysList } from '@shared/api/generated/commissioning/commissioning';
import type { SharesDeliveryDay, CommissioningSharesDeliveryDaysListParams } from '@shared/api/generated/models';
import { toOptions, type Option } from '@hooks/internal/toOptions';
import { DELIVERY_DAY_SHORT_KEYS } from '@shared/utils/weekdayNames';

export type ShareDeliveryDayOption = Option<SharesDeliveryDay>;

// currently and future available delivery_days
export const useShareDeliveryDays = (params: CommissioningSharesDeliveryDaysListParams = {}) => {
  const { t } = useTranslation();

  const { data, isLoading, isPending, isError, error, refetch } = useCommissioningSharesDeliveryDaysList(params);

  const shareDeliveryDays: ShareDeliveryDayOption[] = useMemo(() => {
    let filteredData = data ?? [];

    // Filter out options with empty delivery stations if get_delivery_stations param is present
    if (params.get_delivery_stations) {
      filteredData = filteredData.filter(day =>
        day.delivery_stations &&
        Array.isArray(day.delivery_stations) &&
        day.delivery_stations.length > 0
      );
    }

    return toOptions(filteredData, (day) =>
      t(DELIVERY_DAY_SHORT_KEYS[day.day_number]),
    );
  }, [data, params.get_delivery_stations, t]);

  const dayNumbers = useMemo(() => {
    return shareDeliveryDays.map(day => day.day_number);
  }, [shareDeliveryDays]);

  // The listed day of a weekday, such as the one a day selector picked.
  const shareDeliveryDayOf = useCallback(
    (dayNumber: number | null) =>
      dayNumber === null
        ? undefined
        : shareDeliveryDays.find(day => day.day_number === dayNumber),
    [shareDeliveryDays],
  );

  const toursByDay = useMemo(() => {
    const toursMap: Record<string, number> = {};
    shareDeliveryDays.forEach(day => {
      toursMap[day.id!] = day.number_of_tours || 1;
    });
    return toursMap;
  }, [shareDeliveryDays]);

  return {
    shareDeliveryDays,
    dayNumbers,
    shareDeliveryDayOf,
    shareDeliveryDaysCount: shareDeliveryDays.length,
    // A day has several tours when its stations sit on several. The list
    // carries them (``used_tours``) only when asked with ``need_info_on_tours``
    // and ``active_at_date``.
    toursExist: shareDeliveryDays.some(day => (day.used_tours?.length ?? 0) > 1),
    toursByDay,
    loading: isLoading,
    // True until the list is in, also while the request waits offline for
    // the network, when `loading` is false. Until then an empty list says
    // nothing about the days.
    pending: isPending,
    // The list is in and holds no day. A list that failed to load is not
    // taken for one without days.
    noDaysListed: !isPending && !error && shareDeliveryDays.length === 0,
    error,
    // The list failed to load; a failed refetch keeps the list it has.
    failed: isError && data === undefined,
    refetch,
  };
};