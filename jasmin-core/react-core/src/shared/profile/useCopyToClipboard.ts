import { useTranslation } from "react-i18next";

import { notify } from "@shared/utils";

/** Copies a text and says whether it worked. The clipboard can refuse the
 *  write (no permission, an insecure context), so "copied" is said only once
 *  it has succeeded. */
export function useCopyToClipboard() {
  const { t } = useTranslation();

  return async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      notify.success(t("common.copied"));
    } catch {
      notify.error(t("common.copy_failed"));
    }
  };
}
