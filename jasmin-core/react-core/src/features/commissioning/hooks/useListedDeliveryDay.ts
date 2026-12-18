import { useState } from "react";

/**
 * The delivery day picked on a page, kept on one of the listed days: a listed
 * pick stays, anything else becomes the first listed day. While no day is
 * listed — the week's days still loading, or none — the pick stays as it is.
 */
export function useListedDeliveryDay(
  dayNumbers: readonly number[],
  initialDay: number | null = null,
) {
  const [selectedDay, setSelectedDay] = useState<number | null>(initialDay);
  const firstDay = dayNumbers[0];
  if (
    firstDay !== undefined &&
    !dayNumbers.some((day) => day === selectedDay)
  ) {
    setSelectedDay(firstDay);
  }
  return [selectedDay, setSelectedDay] as const;
}
