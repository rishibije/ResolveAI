import { useState, type ReactNode } from "react";
import type { AppPage, AuthenticatedUser, HealthResponse, UserRole } from "../types";
import { Icon, type IconName } from "./Icon";
import { Button } from "./Common";

interface NavItem {
  id: AppPage;
  label: string;
  icon: IconName;
}

const navigation: Record<UserRole, NavItem[]> = {
  EMPLOYEE: [
    { id: "dashboard", label: "Dashboard", icon: "overview" },
    { id: "claims", label: "My expense claims", icon: "claims" },
    { id: "create", label: "Create a claim", icon: "create" },
    { id: "policy", label: "Policy assistant", icon: "policy" },
  ],
  MANAGER: [
    { id: "dashboard", label: "Dashboard", icon: "overview" },
    { id: "manager", label: "Manager reviews", icon: "manager" },
    { id: "policy", label: "Policy assistant", icon: "policy" },
  ],
  ADMIN: [
    { id: "dashboard", label: "Dashboard", icon: "overview" },
    { id: "users", label: "User management", icon: "users" },
    { id: "policyAdmin", label: "Policy management", icon: "policy" },
  ],
};

const titles: Record<AppPage, { title: string; caption: string }> = {
  dashboard: {
    title: "Expense overview",
    caption: "Your claims and review activity, in one place.",
  },
  claims: {
    title: "My expense claims",
    caption: "Review your drafts and expense details.",
  },
  create: {
    title: "Create a claim",
    caption: "Start a draft and add supporting expense details.",
  },
  policy: {
    title: "Policy assistant",
    caption: "Search the fictional demonstration policy with citations.",
  },
  manager: {
    title: "Manager reviews",
    caption: "Review assigned claims and record a human decision.",
  },
  users: {
    title: "User management",
    caption: "Create accounts and manage access for the three application roles.",
  },
  policyAdmin: {
    title: "Policy management",
    caption: "Policy administration is planned for a future phase.",
  },
};

interface ShellProps {
  page: AppPage;
  user: AuthenticatedUser;
  health: HealthResponse | null;
  healthLoading: boolean;
  onNavigate: (page: AppPage) => void;
  onRefreshHealth: () => void;
  onLogout: () => void;
  logoutBusy: boolean;
  children: ReactNode;
}

export function Shell({
  page,
  user,
  health,
  healthLoading,
  onNavigate,
  onRefreshHealth,
  onLogout,
  logoutBusy,
  children,
}: ShellProps) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const current = titles[page];
  const roleNavigation = navigation[user.role];

  function navigate(nextPage: AppPage) {
    onNavigate(nextPage);
    setSidebarOpen(false);
  }

  return (
    <div className="app-shell">
      {sidebarOpen && (
        <button
          className="mobile-backdrop"
          aria-label="Close navigation"
          onClick={() => setSidebarOpen(false)}
        />
      )}
      <aside className={`sidebar ${sidebarOpen ? "sidebar-open" : ""}`}>
        <div className="brand-lockup">
          <div className="brand-mark">R</div>
          <div className="brand-copy">
            <strong>ResolveAI</strong>
            <span>Expense workspace</span>
          </div>
          <button
            className="icon-button mobile-close"
            aria-label="Close navigation"
            onClick={() => setSidebarOpen(false)}
          >
            <Icon name="close" />
          </button>
        </div>

        <div className="nav-section-label">Workspace</div>
        <nav className="side-nav" aria-label="Main navigation">
          {roleNavigation.map((item) => (
            <button
              key={item.id}
              className={`nav-item ${page === item.id ? "nav-item-active" : ""}`}
              onClick={() => navigate(item.id)}
              aria-current={page === item.id ? "page" : undefined}
            >
              <Icon name={item.icon} size={18} />
              <span>{item.label}</span>
            </button>
          ))}
        </nav>

        <div className="sidebar-bottom">
          <div className="sidebar-demo-card">
            <div className="sidebar-demo-icon">
              <Icon name="shield" size={17} />
            </div>
            <div>
              <strong>Signed in</strong>
              <span>{user.role}</span>
            </div>
          </div>
          <div className="sidebar-footer">
            <span className="sidebar-footer-dot" />
            Authenticated session
          </div>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-left">
            <button
              className="icon-button mobile-menu"
              aria-label="Open navigation"
              onClick={() => setSidebarOpen(true)}
            >
              <Icon name="menu" />
            </button>
            <div className="topbar-page">
              <div className="breadcrumb">
                Workspace <span>/</span> {current.title}
              </div>
              <strong>{current.title}</strong>
            </div>
          </div>
          <div className="topbar-right">
            <button
              className="api-indicator"
              onClick={onRefreshHealth}
              disabled={healthLoading}
              title="Refresh API and database health"
            >
              <span
                className={`api-indicator-dot ${health?.status === "ok" ? "api-online" : healthLoading ? "api-checking" : "api-offline"}`}
              />
              <span>
                {healthLoading
                  ? "Checking API"
                  : health?.status === "ok"
                    ? "API connected"
                    : "API unavailable"}
              </span>
              <Icon name="refresh" size={14} />
            </button>
            <div className="identity-chip" title="Role supplied by the authenticated account">
              <div className="identity-avatar">
                {user.full_name.slice(0, 1).toUpperCase()}
              </div>
              <div className="identity-copy">
                <strong>{user.full_name}</strong>
                <span>{user.role}</span>
              </div>
            </div>
            <Button
              variant="secondary"
              className="logout-button"
              onClick={onLogout}
              disabled={logoutBusy}
              title="Sign out"
            >
              <Icon name="logout" size={16} />
              {logoutBusy ? "Signing out…" : "Sign out"}
            </Button>
          </div>
        </header>
        <main className="main-content" aria-label={current.title}>
          <div className="main-content-inner">
            <div className="page-caption">{current.caption}</div>
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
