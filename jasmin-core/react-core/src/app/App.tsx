import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import { ReactQueryDevtools } from "@tanstack/react-query-devtools";
import { Suspense, lazy } from "react";
import { useTranslation } from "react-i18next";
import { BrowserRouter } from "react-router";
import { AuthProvider } from "@shared/contexts/AuthContext";
import { LocaleProvider } from "@shared/contexts/LocaleContext";
import { TenantProvider, isPlatformDomain } from "@shared/contexts/TenantContext";
// Every module here loads on every visit, so it imports from module paths,
// never from a barrel (``@shared/ui``, ``@shared/utils``, ``@hooks/index``):
// a barrel drags each module it re-exports that has a top-level side effect
// (a ``memo``, ``lazy`` or ``createContext`` call, a CSS import) into the
// boot bundle, and with them the Ant Design components they use.
import { IconDefaults } from "@shared/icons";
import ErrorBoundary from "@shared/ui/ErrorBoundary";
import { StepUpProvider } from "@shared/auth/StepUpProvider";
import LiveAnnouncer from "@shared/ui/LiveAnnouncer";
import NewVersionBanner from "@shared/ui/NewVersionBanner";
import OfflineBanner from "@shared/ui/OfflineBanner";
const SuperAdminApp = lazy(() => import("./SuperAdminApp"));
const JasminApp = lazy(() => import("./JasminApp"));
import i18n from "@shared/i18n";
import notify from "@shared/utils/notify";
import { getErrorMessage } from "@shared/utils/apiError";
import { clearCacheOnSessionEnd } from "./clearCacheOnSessionEnd";
import { shouldRetryQuery } from "./queryRetry";
// Registers the toasts' theme wrapper before the first toast can open.
import "./toastTheme";

// Global error fallbacks for React Query. Any useQuery/useMutation that
// doesn't handle its own error path will surface a toast with a sensible
// message. Callers that already render their own error UI (e.g. the auth
// pages, the EditableTable banner) opt out per-call with
// `meta: { silent: true }`.
const shouldSurfaceError = (
  err: unknown,
  meta: Record<string, unknown> | undefined,
): boolean => {
  if (meta?.silent) return false;
  // 401 is handled by the axios interceptor's silent-refresh flow; the
  // user is either getting transparently re-authed or being redirected to
  // /login — a toast on top would be noise.
  const status = (err as { response?: { status?: number } })?.response?.status;
  if (status === 401) return false;
  return true;
};

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Always refetch on mount: this is an internal staff tool where data
      // freshness matters more than saving the occasional network round-trip,
      // and per-mutation invalidation isn't always exhaustive across pages.
      // Cached data still paints instantly while the background refetch runs.
      staleTime: 0,
      refetchOnWindowFocus: true,
      retry: shouldRetryQuery,
    },
  },
  queryCache: new QueryCache({
    onError: (error, query) => {
      if (!shouldSurfaceError(error, query.meta)) return;
      notify.error(getErrorMessage(error, i18n.t("common.error_loading_data")));
    },
  }),
  mutationCache: new MutationCache({
    onError: (error, _vars, _ctx, mutation) => {
      if (!shouldSurfaceError(error, mutation.meta)) return;
      notify.error(getErrorMessage(error, i18n.t("common.action_failed")));
    },
  }),
});
clearCacheOnSessionEnd(queryClient);

function App() {
  const isPlatform = isPlatformDomain();
  const { t } = useTranslation();
  // Text rather than the shared LoadingState: its Ant Design spinner would
  // join the boot bundle.
  const loadingFallback = <div role="status">{t("common.loading")}</div>;

  return (
    <IconDefaults>
      <BrowserRouter>
        <QueryClientProvider client={queryClient}>
          <OfflineBanner />
          <NewVersionBanner />
          <LiveAnnouncer />
          {isPlatform ? (
            // Platform domain - no TenantProvider needed
            <ErrorBoundary context="super admin">
              <AuthProvider>
                <LocaleProvider>
                  <StepUpProvider>
                    <Suspense fallback={loadingFallback}>
                      <SuperAdminApp />
                    </Suspense>
                    {process.env.NODE_ENV === "development" && (
                      <ReactQueryDevtools initialIsOpen={false} />
                    )}
                  </StepUpProvider>
                </LocaleProvider>
              </AuthProvider>
            </ErrorBoundary>
          ) : (
            // Tenant domain - with TenantProvider
            <ErrorBoundary>
              <TenantProvider>
                <AuthProvider>
                  <LocaleProvider>
                    <StepUpProvider>
                      <Suspense fallback={loadingFallback}>
                        <JasminApp />
                      </Suspense>
                      {process.env.NODE_ENV === "development" && (
                        <ReactQueryDevtools initialIsOpen={false} />
                      )}
                    </StepUpProvider>
                  </LocaleProvider>
                </AuthProvider>
              </TenantProvider>
            </ErrorBoundary>
          )}
        </QueryClientProvider>
      </BrowserRouter>
    </IconDefaults>
  );
}

export default App;
