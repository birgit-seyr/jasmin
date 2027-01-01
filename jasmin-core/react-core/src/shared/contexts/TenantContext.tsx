import type { ReactNode } from "react";
import {
  createContext,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { Tenant, TenantSettingsToDict } from "@shared/api/generated/models";
import { isSuperAdminHostname } from "@shared/auth/superAdminHost";
import {
  tenantsCurrentRetrieve,
  tenantsTenantsRetrieve,
} from "@shared/api/generated/tenants/tenants";
import {
  getAccessToken,
  subscribeAccessToken,
} from "@shared/services/tokenStore";

/**
 * Local extension of the orval-generated ``Tenant`` type:
 *
 *   - **``slug``** — derived from the subdomain on the client, not on the
 *     wire. We attach it after every fetch.
 *   - **``settings`` / ``current_settings``** — widened to a free-form
 *     ``Record`` because ``getSetting(key)`` does dotted-key lookups
 *     against arbitrary ``TenantSettings`` columns that the generated
 *     ``TenantSettingsProperty`` enumerates more strictly than we use.
 *   - **``Partial``** — the context first holds the anonymous
 *     ``/tenants/current/`` payload, a subset of the row, until the full
 *     one arrives after sign-in (and a stand-in when the API is blocked).
 *   - **Index signature** — accepts ad-hoc fields that exist on the
 *     backend response but aren't yet in the orval schema (i.e. the gap
 *     between a backend field addition and the next ``make
 *     generate-frontend-api`` run). Without it, every new ``Tenant``
 *     column would require a typing patch before the frontend could
 *     even read it.
 *
 * The net effect: every backend field auto-flows in via ``Tenant``; we
 * only maintain the *frontend-only* additions here.
 */
type TenantData = Partial<Omit<Tenant, "settings" | "current_settings">> & {
  slug?: string;
  settings?: Record<string, unknown>;
  current_settings?: Record<string, unknown>;
  [key: string]: unknown;
};

/**
 * The ``TenantSettings`` overlay exactly as the backend's ``to_dict()``
 * ships it. ``used_tiers_for_offers`` is a JSONField on the wire (the
 * generated alias is ``unknown``); the backend stores a list of tier
 * numbers, so it is narrowed here.
 */
type TenantOverlaySettings = Omit<
  TenantSettingsToDict,
  "used_tiers_for_offers"
> & {
  used_tiers_for_offers?: number[] | null;
};

/**
 * Every key ``getSetting`` can resolve with a KNOWN type: the tenant
 * scalars the backend merges into ``settings`` (mirrors
 * ``_merged_settings_dict`` in the tenants serializers) plus the full
 * ``TenantSettings`` overlay, which wins on key collisions.
 */
type TenantSettingMap = Pick<
  Tenant,
  | "currency"
  | "timezone"
  | "tenant_language"
  | "date_format"
  | "time_format"
  | "csv_format"
  | "number_locale"
  | "navigation"
  | "ai"
  | "allow_upload_for_data_lists"
  | "uses_hr_system"
> &
  TenantOverlaySettings;

/**
 * Overloaded setting getter: a literal known key returns its declared
 * type (``| null`` because the tenant payload may not have loaded yet
 * and the default value defaults to ``null``); any other string —
 * dotted paths like ``"navigation.show_members"`` included — stays on
 * the untyped ``unknown`` overload.
 */
interface TenantSettingGetter<SettingMap> {
  <K extends keyof SettingMap & string>(
    key: K,
    defaultValue?: SettingMap[K],
  ): SettingMap[K] | null;
  (key: string, defaultValue?: unknown): unknown;
}

interface TenantContextValue {
  tenant: TenantData | null;
  loading: boolean;
  error: string | null;
  tenantName: string | undefined;
  /** Read a merged tenant setting (tenant scalars + ``TenantSettings``
   * overlay). Known keys come back typed; dotted / dynamic keys fall
   * through to the ``unknown`` overload. */
  getSetting: TenantSettingGetter<TenantSettingMap>;
  /** Resolved absolute URL for ``tenant.logo``; ``null`` when the tenant has
   * uploaded none — the nav bar, login and page headers then show no logo. */
  logoUrl: string | null;
  /** Resolved absolute URL for ``tenant.bio_logo`` (EU organic
   * certification mark). Same shape as ``logoUrl``: ``null`` when the
   * tenant has no bio logo uploaded. Used by invoice / delivery-note
   * PDFs to render the organic mark above the control-number
   * disclosure. */
  bioLogoUrl: string | null;
  /** Re-fetch the current tenant + settings from the API. Use after a
   * save that mutates a Tenant column or a TenantSettings overlay value
   * so the next ``getSetting(...)`` returns the new value. */
  refreshTenant: () => Promise<void>;
  /** Fetch the full (auth-gated) tenant payload — IBAN/BIC, contact
   * info, and the ``settings`` / ``current_settings`` overlays that
   * ``getSetting(...)`` reads. The mount-time fetch hits the
   * anonymous ``/api/tenants/current/`` endpoint which only carries
   * the branding allowlist (login-page bootstrap). After login
   * completes, ``AuthContext`` ``await``s this to enrich the tenant
   * state with operational fields before redirecting.
   * No-op on the super-admin / platform domain. */
  refreshTenantFull: () => Promise<void>;
}

/* eslint-disable-next-line react-refresh/only-export-components --
   useTenant and the auth and locale providers read the context directly */
export const TenantContext = createContext<TenantContextValue | undefined>(
  undefined,
);

/* eslint-disable-next-line react-refresh/only-export-components --
   the provider and App both branch on this host check */
export function isPlatformDomain() {
  // Single source of truth for platform/super-admin host detection — the
  // env-driven leftmost-label check in ``superAdminHost.ts``. Both dev
  // (``<sub>.localhost``) and prod (``<sub>.domain.com``) collapse to that
  // one rule; a non-leftmost match (``tenant.<sub>.domain.com``) is a tenant.
  return isSuperAdminHostname(window.location.hostname);
}

export const TenantProvider = ({ children }: { children: ReactNode }) => {
  const [currentTenant, setCurrentTenant] = useState<TenantData | null>(null);
  // The platform domain loads no tenant.
  const [loading, setLoading] = useState(() => !isPlatformDomain());
  const [error, setError] = useState<string | null>(null);

  // Get tenant from subdomain
  const getTenantFromDomain = useCallback(() => {
    const hostname = window.location.hostname;
    const subdomain = hostname.split(".")[0];

    // Handle specific subdomains
    if (hostname === "test.localhost" || hostname === "test_tenant.localhost") {
      return "test"; // Maps to test_tenant schema
    }

    // For other subdomains, use the subdomain as tenant slug
    return subdomain;
  }, []);

  useEffect(() => {
    if (isPlatformDomain()) return;

    let cancelled = false;
    const initTenant = async () => {
      try {
        setLoading(true);
        const tenantSlug = getTenantFromDomain();

        // Get tenant data from API
        const data = await tenantsCurrentRetrieve();
        if (cancelled) return;

        setCurrentTenant({
          ...(data as unknown as TenantData),
          slug: tenantSlug,
        });
      } catch (err) {
        if (cancelled) return;
        console.error("Failed to load tenant:", err);
        setError((err as Error).message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    void initTenant();

    return () => {
      cancelled = true;
    };
  }, [getTenantFromDomain]);

  const fullFetchedForIdRef = useRef<string | null>(null);

  // The anonymous branding payload, as initTenant loads it but without the
  // loading flag (callers shouldn't see a spinner because they saved a
  // setting). It also carries the tenant ``id`` that every auth-gated fetch
  // needs.
  const loadSlimTenant = useCallback(async () => {
    const data = await tenantsCurrentRetrieve();
    const tenantData = {
      ...(data as unknown as TenantData),
      slug: getTenantFromDomain(),
    };
    // Only called while no tenant is known, and several tries may overlap: a
    // late answer must not replace a tenant that already has its settings.
    setCurrentTenant((prev) => prev ?? tenantData);
    setError(null);
    return tenantData;
  }, [getTenantFromDomain]);

  // Post-login enrichment: fetch the full (auth-gated) tenant row
  // from ``GET /api/tenants/tenants/<id>/`` and MERGE it into the
  // existing branding-only state. AuthContext ``await``s this after
  // ``setSession`` so any page rendered post-redirect has the full
  // tenant payload available (IBAN / BIC for invoice PDFs, ``settings``
  // overlays for ``getSetting(...)``, contact info for PDF headers,
  // etc.).
  //
  // The merge preserves the pre-login branding fields verbatim — the
  // full payload is a strict superset, but keeping the spread order
  // explicit makes the dependency obvious and tolerates future
  // divergence (e.g. a field that only the branding endpoint computes).
  const refreshTenantFull = useCallback(async () => {
    if (isPlatformDomain()) return;
    let tenantId = currentTenant?.id;
    if (!tenantId) {
      // The start-up fetch failed (no connection then): load the tenant
      // first, so a sign-in after the connection is back gets its settings.
      try {
        tenantId = (await loadSlimTenant()).id;
      } catch (err) {
        console.error("Failed to load tenant:", err);
        return;
      }
      if (!tenantId) return;
      fullFetchedForIdRef.current = tenantId;
    }
    try {
      const fullData = await tenantsTenantsRetrieve(tenantId);
      setCurrentTenant((prev) => {
        const next: TenantData = {
          ...(prev ?? {}),
          ...(fullData as unknown as TenantData),
          // Preserve the slug we computed from the subdomain (server
          // response carries ``schema_name`` not ``slug``).
          slug: prev?.slug,
        };
        // Keep the previous object when nothing changed, so a refresh that
        // finds the same payload re-renders no tenant consumer.
        return prev && JSON.stringify(prev) === JSON.stringify(next)
          ? prev
          : next;
      });
    } catch (err) {
      // Non-fatal — the user is logged in either way. Sidebars that
      // depend on ``getSetting(...)`` will fall back to their default
      // values until the next refresh succeeds.
      console.error("Failed to refresh full tenant:", err);
    }
  }, [currentTenant?.id, loadSlimTenant]);

  // Boot-time race: ``initTenant`` (anonymous slim fetch) and
  // ``AuthContext``'s silent refresh run concurrently, so the access token
  // can arrive before ``currentTenant?.id`` is known, and nothing else
  // would load the ``settings`` overlay (footer text, entry lines, etc.).
  //
  // This effect deterministically runs the full fetch once per
  // tenant id, regardless of which boot path won the race. The ref
  // guard prevents the effect from re-firing on the state update
  // that ``refreshTenantFull`` itself causes (merge into
  // ``currentTenant``).
  useEffect(() => {
    if (!currentTenant?.id) return;
    if (fullFetchedForIdRef.current === currentTenant.id) return;

    // Hard-reload race: the anonymous slim tenant fetch can complete
    // BEFORE the silent JWT refresh seeds the access token. Firing
    // ``refreshTenantFull()`` here without a token produced an
    // immediate 401 → silent-refresh → retry path that worked
    // functionally but littered the devtools console with red 401s.
    // Defer until the token is present; subscribe so we re-run the
    // effect's body the moment the silent refresh lands.
    if (!getAccessToken()) {
      const unsubscribe = subscribeAccessToken((token) => {
        if (!token) return;
        // ``currentTenant.id`` is ``string | undefined`` on the
        // generated ``Tenant`` model; the ref is ``string | null``.
        // Capture into a local + null-coalesce so the type narrows
        // and the assignment is sound. The ``return`` above already
        // guarantees ``currentTenant`` is non-null.
        const tenantId = currentTenant.id ?? null;
        if (fullFetchedForIdRef.current === tenantId) return;
        fullFetchedForIdRef.current = tenantId;
        void refreshTenantFull();
        unsubscribe();
      });
      return unsubscribe;
    }

    fullFetchedForIdRef.current = currentTenant.id;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- refreshTenantFull sets state only once its fetch resolves, never synchronously
    void refreshTenantFull();
    // ``refreshTenantFull`` reads ``currentTenant?.id`` from its own
    // closure; the ref guard above is what prevents the effect from
    // re-firing on every state update.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the ref guard keeps it to one fetch per tenant
  }, [currentTenant?.id]);

  // Tenant settings can change outside this tab: another office user or
  // another tab flips a setting such as ``onboarding_mode``, which the server
  // already applies. Re-read the full tenant whenever this tab becomes visible
  // again, so ``getSetting`` doesn't serve the old value until a reload. Only
  // while logged in (the full payload is auth-gated); an unchanged payload
  // leaves the state untouched.
  useEffect(() => {
    if (isPlatformDomain() || !currentTenant?.id) return;
    const handleVisibilityChange = () => {
      if (document.visibilityState !== "visible" || !getAccessToken()) return;
      void refreshTenantFull();
    };
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () =>
      document.removeEventListener("visibilitychange", handleVisibilityChange);
  }, [currentTenant?.id, refreshTenantFull]);

  // Re-fetch after a mutation that may have changed any tenant field.
  // When we already know the tenant id (i.e. we're past the pre-login
  // bootstrap) the auth-gated full payload is the authoritative source
  // — it carries the ``settings`` / ``current_settings`` overlays that
  // ``getSetting(...)`` reads. Calling the anonymous slim endpoint here
  // instead REPLACES the tenant state with the branding allow-list and
  // silently wipes the settings overlay, so a subsequent
  // ``getSetting("use_personalized_offers", true)`` (or any other
  // overlay key) would fall back to its hard-coded default and look
  // like a "save didn't take" bug to office users.
  //
  // Pre-id bootstrap (no auth, no tenant resolved yet): fall through to
  // the slim anonymous endpoint just to pull branding for the login
  // page.
  const refreshTenant = useCallback(async () => {
    if (isPlatformDomain()) return;
    if (currentTenant?.id) {
      await refreshTenantFull();
      return;
    }
    try {
      await loadSlimTenant();
    } catch (err) {
      console.error("Failed to refresh tenant:", err);
    }
  }, [currentTenant?.id, refreshTenantFull, loadSlimTenant]);

  // A failed start leaves no tenant, and without one every setting reads as its
  // default: try again shortly after, when the tab is shown again and as soon
  // as the browser is back online.
  useEffect(() => {
    if (isPlatformDomain() || currentTenant || !error) return;
    const retry = () => void refreshTenant();
    const retryWhenVisible = () => {
      if (document.visibilityState === "visible") retry();
    };
    const timers = [2_000, 5_000, 15_000].map((delay) =>
      window.setTimeout(retry, delay),
    );
    window.addEventListener("online", retry);
    document.addEventListener("visibilitychange", retryWhenVisible);
    return () => {
      timers.forEach((timer) => window.clearTimeout(timer));
      window.removeEventListener("online", retry);
      document.removeEventListener("visibilitychange", retryWhenVisible);
    };
  }, [currentTenant, error, refreshTenant]);

  // Get tenant setting. One directional cast to the overloaded getter:
  // the dynamic dotted-key walk is inherently untyped, the overload
  // re-attaches the known-key types at the call sites.
  const getSetting = useCallback(
    (key: string, defaultValue: unknown = null) => {
      if (!currentTenant?.settings) return defaultValue;

      // Support nested keys like 'members.allows_trial_members'
      const keys = key.split(".");
      let value: unknown = currentTenant.settings;

      for (const k of keys) {
        if (value && typeof value === "object" && k in value) {
          value = (value as Record<string, unknown>)[k];
        } else {
          return defaultValue;
        }
      }

      return value;
    },
    [currentTenant],
  ) as TenantSettingGetter<TenantSettingMap>;

  const logoUrl = useMemo(() => {
    const logo = currentTenant?.logo;
    if (!logo) return null;

    if (logo.startsWith("http://") || logo.startsWith("https://")) {
      return logo;
    }

    const backendUrl = import.meta.env.VITE_API_URL || "";
    return `${backendUrl}${logo}`;
  }, [currentTenant?.logo]);

  // Same resolver as ``logoUrl`` for the organic-certification mark.
  const bioLogoUrl = useMemo(() => {
    const bioLogo = currentTenant?.bio_logo;
    if (!bioLogo) return null;

    if (bioLogo.startsWith("http://") || bioLogo.startsWith("https://")) {
      return bioLogo;
    }

    const backendUrl = import.meta.env.VITE_API_URL || "";
    return `${backendUrl}${bioLogo}`;
  }, [currentTenant?.bio_logo]);

  // NB: we do NOT <link rel="preload"> the logo: the login <img> already sets
  // `fetchpriority="high"`, the correct LCP signal, so a preload adds nothing.

  // The tenant logo doubles as the browser tab icon: modern browsers accept
  // any image format (PNG, SVG, ...) and scale it down to favicon size. It
  // goes into a live <link rel="icon"> in the document head, since the
  // static one in index.html is a placeholder that every tenant would
  // otherwise share.
  useEffect(() => {
    if (!logoUrl) return;
    let link = document.querySelector<HTMLLinkElement>('link[rel="icon"]');
    if (!link) {
      link = document.createElement("link");
      link.rel = "icon";
      document.head.appendChild(link);
    }
    const previousHref = link.href;
    link.href = logoUrl;
    return () => {
      link.href = previousHref;
    };
  }, [logoUrl]);

  // Same trick for the iOS home-screen icon. iOS ignores the manifest's icons
  // for "Add to Home Screen" and reads <link rel="apple-touch-icon"> from the
  // live DOM at the moment the user taps it — long after load — which is what
  // makes runtime injection correct here, unlike for the manifest itself.
  //
  // Keyed on the VERSION STAMP, not on a file URL from the payload: the
  // anonymous and authenticated tenant responses emit file URLs in different
  // shapes (relative vs absolute), so keying on one would re-fire this effect
  // on every refreshTenantFull() for no visual change. The stamp is carried by
  // all three tenant serializers and changes when the icon does, so a freshly
  // uploaded icon replaces the tag immediately instead of after a reload — and
  // the ?v= keeps the route's day-long cache from serving the previous icon.
  //
  // Empty stamp means no icon uploaded. The route would 404 and iOS would fall
  // back to a screenshot of the page, so leave index.html's static platform
  // icon in place rather than point at a dead URL.
  const appIconVersion = currentTenant?.app_icon_version ?? "";

  useEffect(() => {
    if (isPlatformDomain()) return; // Platform host is not installable
    if (!appIconVersion) return;
    let link = document.querySelector<HTMLLinkElement>(
      'link[rel="apple-touch-icon"]',
    );
    if (!link) {
      link = document.createElement("link");
      link.rel = "apple-touch-icon";
      document.head.appendChild(link);
    }
    const previousHref = link.href;
    link.href = `/api/tenants/app-icon.png?v=${appIconVersion}`;
    return () => {
      link.href = previousHref;
    };
  }, [appIconVersion]);

  const value = useMemo<TenantContextValue>(
    () => ({
      // Current tenant data
      tenant: currentTenant,
      loading,
      error,

      // Tenant info
      tenantName: currentTenant?.name,

      // Settings
      getSetting,
      logoUrl,
      bioLogoUrl,

      // Actions
      refreshTenant,
      refreshTenantFull,
    }),
    [
      currentTenant,
      loading,
      error,
      getSetting,
      logoUrl,
      bioLogoUrl,
      refreshTenant,
      refreshTenantFull,
    ],
  );

  return (
    <TenantContext.Provider value={value}>{children}</TenantContext.Provider>
  );
};
