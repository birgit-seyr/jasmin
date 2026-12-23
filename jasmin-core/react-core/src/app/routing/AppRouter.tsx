import { Suspense } from "react";
import { Navigate, Route, Routes } from "react-router";
// Deep import rather than the ``@features/commissioning/components``
// barrel: that barrel re-exports OrderInfoPanel, which reaches the pdfs
// barrel and its static PDF templates, pulling @react-pdf into the app
// shell chunk every authenticated user loads.
import MissingWorkDaysBanner from "@features/commissioning/components/MissingWorkDaysBanner";
import TenantDashboardPage from "@features/platform/pages/TenantDashboard";
import LoadingState from "@shared/ui/LoadingState";
import UnauthorizedPage from "../UnauthorizedPage";
import { ProtectedRoute } from "./ProtectedRoute";
import { routeGroups } from "./routeConfig";
import { useRouteTitle } from "./useRouteTitle";

interface AppRouterProps {
  defaultRedirect?: string;
}

export const AppRouter = ({ defaultRedirect = "/" }: AppRouterProps) => {
  // No auth checks here - JasminApp handles that
  // This component only handles routing for authenticated staff users

  useRouteTitle();

  return (
    <Suspense fallback={<LoadingState />}>
      <Routes>
        <Route
          path="/"
          element={
            defaultRedirect === "/" ? (
              <TenantDashboardPage />
            ) : (
              <Navigate to={defaultRedirect} replace />
            )
          }
        />
        <Route path="/unauthorized" element={<UnauthorizedPage />} />

        {/* All your tenant route groups */}
        {routeGroups.map(({ path: groupPath, routes }) => {
          const groupRoutes = (
            <Routes>
              {routes.map(({ path, element }) => (
                <Route
                  key={path}
                  path={path.replace(groupPath, "")}
                  element={
                    <ProtectedRoute>{element}</ProtectedRoute>
                  }
                />
              ))}
            </Routes>
          );

          return (
            <Route
              key={groupPath}
              path={`${groupPath}/*`}
              element={
                <>
                  {groupPath === "/commissioning" && <MissingWorkDaysBanner />}
                  {/* Configuration pages get a primary-coloured border on
                      every card via this scoping wrapper (see
                      card-headers.css). */}
                  {groupPath === "/configuration" ? (
                    <div className="configuration-page">{groupRoutes}</div>
                  ) : (
                    groupRoutes
                  )}
                </>
              }
            />
          );
        })}

        <Route path="*" element={<Navigate to={defaultRedirect} replace />} />
      </Routes>
    </Suspense>
  );
};
