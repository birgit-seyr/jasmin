import type { TFunction } from "i18next";
import { useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { TenantContext } from "@shared/contexts/TenantContext";
import i18n, { loadLanguageBundle } from "@shared/i18n";

type TenantWithLanguage = { tenant_language?: unknown } | null | undefined;

const tenantLanguage = (tenant: TenantWithLanguage): string =>
  ((tenant?.tenant_language as string | null | undefined) || "de")
    .toLowerCase()
    .split(/[-_]/)[0] ?? "de";

/**
 * The farm's ``t`` for a PDF the server keeps, as ``useTenantLanguageT`` gives
 * it for everything else, except that it rejects instead of speaking German
 * when the farm's language can't be loaded, or isn't known because the farm's
 * own data didn't load. A finalized document's PDF is stored once and can't be
 * made again, so await this before the request that finalizes it, too.
 */
export async function loadTenantLanguageT(
  tenant: TenantWithLanguage,
): Promise<TFunction> {
  const language = tenantLanguage(tenant);
  await loadLanguageBundle(language);
  if (
    tenant?.tenant_language === undefined ||
    !i18n.hasResourceBundle(language, "translation")
  ) {
    throw new Error(i18n.t("common.pdf_language_not_loaded"));
  }
  return i18n.getFixedT(language);
}

/**
 * A ``t`` in the farm's language instead of the reader's, for words that must
 * read the same whoever wrote them and whoever reads them: those the app writes
 * into stored data (the purchased suffix of an article's name) and everything in
 * a PDF. German until the farm's language has loaded, and outside a farm (the
 * platform domain has no TenantProvider).
 */
export function useTenantLanguageT(): TFunction {
  const language = tenantLanguage(useContext(TenantContext)?.tenant);
  // The language whose bundle has loaded, so a change of the farm's language
  // waits for the new bundle instead of reading the old flag.
  const [loadedLanguage, setLoadedLanguage] = useState(() =>
    i18n.hasResourceBundle(language, "translation") ? language : "de",
  );

  useEffect(() => {
    let cancelled = false;
    void loadLanguageBundle(language).then(() => {
      if (!cancelled && i18n.hasResourceBundle(language, "translation")) {
        setLoadedLanguage(language);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [language]);

  return useTranslation(undefined, {
    lng: loadedLanguage === language ? language : "de",
  }).t;
}
