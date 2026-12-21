import dayjs, { type ConfigType } from "dayjs";

// For pages without a tenant, such as the super-admin platform, where
// ``useDateFormat`` / ``useTimeFormat`` have no tenant settings to read.
// Tenant pages use those hooks instead.

/** A date as ``DD.MM.YYYY`` in local time; null for an empty value. */
export function formatFixedDate(value: ConfigType): string | null {
  if (!value) return null;
  return dayjs(value).format("DD.MM.YYYY");
}

/** A timestamp as ``DD.MM.YYYY HH:mm`` in local time; null for an empty value. */
export function formatFixedDateTime(value: ConfigType): string | null {
  if (!value) return null;
  return dayjs(value).format("DD.MM.YYYY HH:mm");
}
