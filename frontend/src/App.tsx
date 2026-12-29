import { useCallback, useEffect, useState } from "react";
import { useAuth } from "./auth/AuthContext";
import { ClaimDetailsDialog } from "./components/ClaimDetailsDialog";
import { ErrorMessage, LoadingState } from "./components/Common";
import { Shell } from "./components/Shell";
import { ApiError, api } from "./lib/api";
import { AdminUsersPage } from "./pages/AdminUsersPage";
import { ClaimsPage } from "./pages/ClaimsPage";
import { CreateClaimPage } from "./pages/CreateClaimPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { ManagerReviewsPage } from "./pages/ManagerReviewsPage";
import { PolicyAssistantPage } from "./pages/PolicyAssistantPage";
import { PolicyManagementPlaceholder } from "./pages/PolicyManagementPlaceholder";
import { RoleDashboardPage } from "./pages/RoleDashboardPage";
import type {
  AppPage,
  ExpenseClaim,
  HealthResponse,
  ReceiptMetadata,
  ReceiptUploadResponse,
  UserRole,
  VerificationResponse,
} from "./types";

const pageByRole: Record<UserRole, AppPage> = {
  EMPLOYEE: "dashboard",
  MANAGER: "manager",
  ADMIN: "users",
};

const allowedPages: Record<UserRole, AppPage[]> = {
  EMPLOYEE: ["dashboard", "claims", "create", "policy"],
  MANAGER: ["dashboard", "manager", "policy"],
  ADMIN: ["dashboard", "users", "policyAdmin"],
};

export default function App() {
  const { user, isInitializing, isBusy, logout } = useAuth();
  const [page, setPage] = useState<AppPage>("dashboard");
  const [claims, setClaims] = useState<ExpenseClaim[]>([]);
  const [claimsLoading, setClaimsLoading] = useState(false);
  const [claimsError, setClaimsError] = useState("");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [selectedClaim, setSelectedClaim] = useState<ExpenseClaim | null>(null);
  const [verificationByClaim, setVerificationByClaim] = useState<
    Record<string, VerificationResponse>
  >({});
  const [uploadedReceipts, setUploadedReceipts] = useState<
    Record<string, ReceiptMetadata[]>
  >({});

  const loadClaims = useCallback(async () => {
    setClaimsLoading(true);
    setClaimsError("");
    try {
      setClaims(await api.listClaims());
    } catch (error) {
      setClaimsError(
        error instanceof ApiError
          ? error.message
          : "The employee claim list could not be loaded.",
      );
      setClaims([]);
    } finally {
      setClaimsLoading(false);
    }
  }, []);

  const loadHealth = useCallback(async () => {
    setHealthLoading(true);
    try {
      setHealth(await api.health());
    } catch {
      setHealth(null);
    } finally {
      setHealthLoading(false);
    }
  }, []);

  useEffect(() => {
    if (user?.role === "EMPLOYEE") {
      void loadClaims();
    } else {
      setClaims([]);
      setClaimsError("");
      setClaimsLoading(false);
    }
    void loadHealth();
  }, [user?.id, user?.role, loadClaims, loadHealth]);

  useEffect(() => {
    if (user) {
      setPage(pageByRole[user.role]);
      setSelectedClaim(null);
    }
  }, [user?.id, user?.role]);

  const openClaim = useCallback((claim: ExpenseClaim) => {
    setSelectedClaim(claim);
  }, []);

  const saveVerification = useCallback((result: VerificationResponse) => {
    setVerificationByClaim((previous) => ({
      ...previous,
      [result.claim_id]: result,
    }));
  }, []);

  const saveReceipt = useCallback((response: ReceiptUploadResponse) => {
    setUploadedReceipts((previous) => ({
      ...previous,
      [response.receipt.expense_id]: [
        ...(previous[response.receipt.expense_id] ?? []),
        response.receipt,
      ],
    }));
  }, []);

  const navigate = useCallback(
    (nextPage: AppPage) => {
      if (user && allowedPages[user.role].includes(nextPage)) {
        setPage(nextPage);
      }
    },
    [user],
  );

  const handleLogout = useCallback(async () => {
    setSelectedClaim(null);
    await logout();
  }, [logout]);

  if (isInitializing) {
    return <LoadingState label="Checking your sign-in…" />;
  }
  if (!user) {
    return <LoginPage />;
  }

  return (
    <Shell
      page={page}
      user={user}
      health={health}
      healthLoading={healthLoading}
      onNavigate={navigate}
      onRefreshHealth={() => void loadHealth()}
      onLogout={() => void handleLogout()}
      logoutBusy={isBusy}
    >
      {page === "dashboard" && user.role === "EMPLOYEE" && (
        <DashboardPage
          claims={claims}
          loading={claimsLoading}
          error={claimsError}
          onRefresh={() => void loadClaims()}
          onCreate={() => navigate("create")}
          onOpenClaim={openClaim}
        />
      )}
      {page === "dashboard" && user.role !== "EMPLOYEE" && (
        <RoleDashboardPage role={user.role} onNavigate={navigate} />
      )}
      {page === "claims" && user.role === "EMPLOYEE" && (
        <ClaimsPage
          claims={claims}
          loading={claimsLoading}
          error={claimsError}
          onRefresh={() => void loadClaims()}
          onCreate={() => navigate("create")}
          onOpenClaim={openClaim}
        />
      )}
      {page === "create" && user.role === "EMPLOYEE" && (
        <CreateClaimPage
          onClaimChanged={() => void loadClaims()}
          onOpenClaim={openClaim}
        />
      )}
      {page === "policy" && (user.role === "EMPLOYEE" || user.role === "MANAGER") && (
        <PolicyAssistantPage />
      )}
      {page === "manager" && user.role === "MANAGER" && <ManagerReviewsPage />}
      {page === "users" && user.role === "ADMIN" && <AdminUsersPage />}
      {page === "policyAdmin" && user.role === "ADMIN" && (
        <PolicyManagementPlaceholder />
      )}
      {selectedClaim && user.role === "EMPLOYEE" && (
        <ClaimDetailsDialog
          claim={claims.find((claim) => claim.id === selectedClaim.id) ?? selectedClaim}
          verification={verificationByClaim[selectedClaim.id] ?? null}
          uploadedReceipts={uploadedReceipts}
          onClose={() => setSelectedClaim(null)}
          onClaimChanged={() => void loadClaims()}
          onVerify={saveVerification}
          onReceiptUploaded={saveReceipt}
        />
      )}
      {health && health.status !== "ok" && (
        <div className="health-inline" role="status">
          <ErrorMessage
            title="Backend health check is degraded"
            message={`API status: ${health.status}; database status: ${health.database ?? "not reported"}.`}
          />
        </div>
      )}
    </Shell>
  );
}
