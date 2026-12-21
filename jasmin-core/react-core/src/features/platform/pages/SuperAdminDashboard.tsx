import { useQuery } from "@tanstack/react-query";
import type { TableColumnsType } from "antd";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import axiosService from "@shared/services/api";
import { SUPER_ADMIN_ENDPOINTS } from "@features/platform/services/superAdmin";
import { useAuth } from "@shared/contexts/AuthContext";
import { ReadOnlyReportTable } from "@shared/tables";
import { formatFixedDate } from "@shared/utils";
import { getErrorMessage } from "@shared/utils/apiError";
import CreateTenantModal from "@features/platform/modals/CreateTenantModal";

interface Tenant {
  id: number;
  schema_name: string;
  name: string;
  domain?: string;
  is_active?: boolean;
  created_on?: string;
  user_count?: number;
}

export default function SuperAdminDashboard() {
  const [showCreateModal, setShowCreateModal] = useState(false);
  const navigate = useNavigate();
  const { t } = useTranslation();
  const {
    isAuthenticated,
    isSuperAdmin,
    loading: authLoading,
    logout,
  } = useAuth();

  // Only authorized super-admins may hit these endpoints; gate the
  // queries on the same condition the redirect effect uses so we don't
  // fire requests we know will 403.
  const authorized = !authLoading && isAuthenticated && isSuperAdmin;

  useEffect(() => {
    // Wait for AuthContext to finish its boot-time silent refresh before
    // deciding whether to bounce to login.
    if (authLoading) return;
    if (!isAuthenticated || !isSuperAdmin) {
      void navigate("/login");
    }
  }, [authLoading, isAuthenticated, isSuperAdmin, navigate]);

  // The super-admin endpoints aren't part of the tenant-scoped orval
  // schema, so we hit them through ``axiosService`` directly while
  // letting TanStack Query handle caching, dedup, and post-mutation
  // refetch.
  const tenantsQuery = useQuery<Tenant[]>({
    queryKey: ["super-admin", "tenants"],
    enabled: authorized,
    queryFn: async () => {
      const response = await axiosService.get(SUPER_ADMIN_ENDPOINTS.tenants);
      return response.data as Tenant[];
    },
  });

  const tenants = tenantsQuery.data ?? [];
  const loading = tenantsQuery.isPending;
  const error = tenantsQuery.isError
    ? getErrorMessage(tenantsQuery.error, "Failed to load tenants")
    : null;

  const refetchTenants = () => {
    void tenantsQuery.refetch();
  };

  const handleLogout = async () => {
    // AuthContext.logout() POSTs to /api/super-admin/auth/logout/ with an
    // empty body (the HttpOnly sa_refresh_token cookie carries the token),
    // clears the in-memory access token, wipes user metadata, and navigates.
    await logout();
  };

  const columns: TableColumnsType<Tenant> = [
    {
      title: "status",
      key: "status",
      render: (_, tenant) => {
        const isActive = tenant.is_active !== false;
        const label = isActive ? "Active" : "Inactive";
        return (
          <span
            className={`sa-badge ${isActive ? "sa-badge--active" : "sa-badge--inactive"}`}
            title={label}
          >
            <span className="sr-only">{label}</span>
          </span>
        );
      },
    },
    { title: "schema name", dataIndex: "schema_name", key: "schema_name" },
    { title: "name", dataIndex: "name", key: "name" },
    {
      title: "domain",
      key: "domain",
      render: (_, tenant) => tenant.domain || "No domain",
    },
    {
      title: "created",
      key: "created",
      render: (_, tenant) => formatFixedDate(tenant.created_on) ?? "N/A",
    },
    {
      title: "duration",
      key: "duration",
      render: (_, tenant) =>
        tenant.created_on ? formatDuration(tenant.created_on) : "N/A",
    },
    {
      title: "users",
      key: "users",
      render: (_, tenant) => tenant.user_count || 0,
    },
    {
      title: "",
      key: "action",
      render: (_, tenant) => (
        <button
          onClick={() => navigate(`/tenants/${tenant.id}`)}
          className="sa-btn sa-btn--detail"
        >
          Details
        </button>
      ),
    },
  ];

  if (loading) {
    return <div className="sa-fullscreen-state">Loading tenants...</div>;
  }

  if (error) {
    return (
      <div className="sa-fullscreen-error">
        <div className="text-18 text-error">{error}</div>
        <button onClick={refetchTenants} className="sa-btn sa-btn--info">
          Retry
        </button>
        <button onClick={handleLogout} className="sa-btn sa-btn--danger">
          Logout
        </button>
      </div>
    );
  }

  return (
    <div className="sa-page">
      <header className="sa-app-header">
        <button
          onClick={() => navigate("/ops-checklist")}
          className="sa-btn sa-btn--header sa-header-nav-btn"
        >
          Ops Checklist
        </button>
        <button
          onClick={() => navigate("/support-tickets")}
          className="sa-btn sa-btn--header sa-header-nav-btn"
        >
          Support Tickets
        </button>
        <button onClick={handleLogout} className="sa-btn sa-btn--header">
          Logout
        </button>
      </header>
      <div className="sa-hero-band"></div>

      <div className="sa-page-content">
        <div className="sa-stats-grid">
          <div className="sa-card">
            <h3 className="sa-stat-label">Total Tenants</h3>
            <p className="sa-stat-value">
              {tenants.length}
            </p>
          </div>

          <div className="sa-card">
            <h3 className="sa-stat-label">Active Tenants</h3>
            <p className="sa-stat-value sa-stat-value--success">
              {tenants.filter((t) => t.is_active !== false).length}
            </p>
          </div>
        </div>

        <div className="sa-section">
          <div className="sa-section-header">
            <h2 className="sa-section-title">All Tenants</h2>
            <button
              onClick={() => setShowCreateModal(true)}
              className="sa-btn sa-btn--primary"
            >
              + Create Tenant
            </button>
          </div>

          <ReadOnlyReportTable<Tenant>
            rowKey="id"
            dataSource={tenants}
            columns={columns}
            pagination={false}
            emptyText="No tenants yet. Create your first tenant to get started."
          />
        </div>

        {/* The backup sidecar owns the backups; the backend container can
            neither see nor make them, so the dashboard only says where they are. */}
        <div className="sa-section sa-section--spaced">
          <div className="sa-section-header">
            <h2 className="sa-section-title">{t("platform.backups.title")}</h2>
          </div>
          <p className="sa-section-note">{t("platform.backups.note")}</p>
        </div>
      </div>

      {showCreateModal && (
        <CreateTenantModal
          onClose={() => setShowCreateModal(false)}
          onSuccess={() => {
            setShowCreateModal(false);
            refetchTenants();
          }}
        />
      )}
    </div>
  );
}

function formatDuration(dateStr: string): string {
  const createdDate = new Date(dateStr);
  const today = new Date();
  const diffTime = Math.abs(today.getTime() - createdDate.getTime());
  const diffDays = Math.floor(diffTime / (1000 * 60 * 60 * 24));

  if (diffDays === 0) return "Today";
  if (diffDays === 1) return "1 day";
  if (diffDays < 30) return `${diffDays} days`;
  if (diffDays < 365) {
    const months = Math.floor(diffDays / 30);
    return months === 1 ? "1 month" : `${months} months`;
  }
  const years = Math.floor(diffDays / 365);
  return years === 1 ? "1 year" : `${years} years`;
}
