import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Navigate, useLocation } from "react-router";
import { useAuth } from "@shared/contexts/AuthContext";

interface ProtectedRouteProps {
  children: ReactNode;
}

/**
 * Authentication only — it decides whether you are logged in, never what you
 * may reach.
 *
 * Authorization is ``RequireRole`` inside the route files, which reads the
 * full role list.
 */
export const ProtectedRoute = ({
  children,
}: ProtectedRouteProps): ReactNode => {
  const { t } = useTranslation();
  const { isAuthenticated, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div role="status" aria-live="polite">
        {t("app.loading")}
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return children;
};
