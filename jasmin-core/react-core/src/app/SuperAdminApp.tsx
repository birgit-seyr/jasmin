import { ConfigProvider, theme } from "antd";
import { useEffect, useMemo } from "react";
import { Navigate, Route, Routes } from "react-router";
import SuperAdminDashboard from "@features/platform/pages/SuperAdminDashboard";
import SuperAdminLoginPage from "@features/platform/pages/SuperAdminLoginPage";
import SuperAdminOpsChecklist from "@features/platform/pages/SuperAdminOpsChecklist";
import SuperAdminSupportTickets from "@features/platform/pages/SuperAdminSupportTickets";
import TenantDetail from "@features/platform/pages/TenantDetail";
import { useAuth } from "@shared/contexts/AuthContext";
import { useIsDarkTheme } from "@shared/contexts/LocaleContext";
import LoadingState from "@shared/ui/LoadingState";
import { setToastTheme } from "./toastTheme";

export default function SuperAdminApp() {
  const isDark = useIsDarkTheme();
  const antdTheme = useMemo(
    () => ({
      algorithm: isDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
      token: { fontFamily: "var(--font-family)" },
    }),
    [isDark],
  );

  useEffect(() => {
    setToastTheme({ theme: antdTheme });
  }, [antdTheme]);

  return (
    <ConfigProvider theme={antdTheme}>
      <SuperAdminRoutes />
    </ConfigProvider>
  );
}

function SuperAdminRoutes() {
  // AuthContext performs a silent /refresh on boot. While that's in flight we
  // show a loading splash; once it settles we route on the real auth state.
  // Gate on ``bootstrapping`` (initial boot only), NOT the per-action
  // ``loading`` — the latter would remount the login page on every submit and
  // drop the 2FA step.
  const { isAuthenticated, isSuperAdmin, bootstrapping } = useAuth();
  const isSuperAdminLoggedIn = isAuthenticated && isSuperAdmin;

  if (bootstrapping) {
    return <LoadingState />;
  }

  if (!isSuperAdminLoggedIn) {
    return (
      <Routes>
        <Route path="/login" element={<SuperAdminLoginPage />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  }

  return (
    <Routes>
      <Route path="/" element={<SuperAdminDashboard />} />
      <Route path="/tenants/:id" element={<TenantDetail />} />
      <Route path="/ops-checklist" element={<SuperAdminOpsChecklist />} />
      <Route path="/support-tickets" element={<SuperAdminSupportTickets />} />
      <Route path="/login" element={<Navigate to="/" replace />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
