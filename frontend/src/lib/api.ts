import type {
  ApprovalDecisionResponse,
  ApprovalPending,
  ApprovalReview,
  AdminUser,
  AuthenticatedUser,
  ClaimWorkflowHistory,
  Department,
  Expense,
  ExpenseClaim,
  ExpenseClaimDetail,
  HealthResponse,
  LoginResponse,
  PolicyChatRequest,
  PolicyChatResponse,
  PolicyQueryResponse,
  ReceiptUploadResponse,
  UserRole,
  VerificationResponse,
} from "../types";

export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const API_PREFIX = "/api/v1";
const REQUEST_TIMEOUT_MS = 15_000;
const UPLOAD_TIMEOUT_MS = 60_000;
let accessToken: string | null = null;
let unauthorizedHandler: (() => void) | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

function handleUnauthorized(): void {
  if (accessToken) {
    accessToken = null;
    unauthorizedHandler?.();
  }
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
    readonly details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH";
  body?: unknown;
  auth?: boolean;
  timeoutMs?: number;
}

function parseErrorResponse(status: number, body: unknown): ApiError {
  if (typeof body === "object" && body !== null && "error" in body) {
    const error = body.error;
    if (typeof error === "object" && error !== null) {
      const record = error as Record<string, unknown>;
      const validationDetails = Array.isArray(record.details)
        ? record.details
            .filter(
              (item): item is Record<string, unknown> =>
                typeof item === "object" && item !== null,
            )
            .map((item) => {
              const location = Array.isArray(item.loc)
                ? item.loc.filter((part): part is string | number =>
                    typeof part === "string" || typeof part === "number",
                  ).join(".")
                : "";
              const message = typeof item.msg === "string" ? item.msg : "";
              return [location, message].filter(Boolean).join(": ");
            })
            .filter(Boolean)
            .join("; ")
        : "";
      const message =
        typeof record.message === "string" ? record.message : "The request failed.";
      return new ApiError(
        validationDetails ? `${message} ${validationDetails}` : message,
        status,
        typeof record.code === "string" ? record.code : undefined,
        record.details,
      );
    }
  }

  if (typeof body === "object" && body !== null && "detail" in body) {
    const detail = body.detail;
    return new ApiError(
      typeof detail === "string" ? detail : "The request could not be completed.",
      status,
    );
  }

  return new ApiError(`The API returned HTTP ${status}.`, status);
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const controller = new AbortController();
  const timeout = window.setTimeout(
    () => controller.abort(),
    options.timeoutMs ?? REQUEST_TIMEOUT_MS,
  );
  const headers = new Headers({ Accept: "application/json" });
  let body: BodyInit | undefined;

  if (options.auth !== false && accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.body);
  }

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method: options.method ?? "GET",
      headers,
      body,
      credentials: "omit",
      signal: controller.signal,
    });
    const responseBody: unknown = await response.json().catch(() => undefined);
    if (!response.ok) {
      const error = parseErrorResponse(response.status, responseBody);
      if (response.status === 401) {
        handleUnauthorized();
      }
      throw error;
    }
    return responseBody as T;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError("The request timed out. Please try again.", 0, "TIMEOUT");
    }
    throw new ApiError(
      `Could not reach the FastAPI service at ${API_BASE_URL}. Check the backend and VITE_API_BASE_URL.`,
      0,
      "NETWORK_ERROR",
    );
  } finally {
    window.clearTimeout(timeout);
  }
}

function uploadReceipt(
  claimId: string,
  expenseId: string,
  file: File,
  onProgress: (progress: number) => void,
): Promise<ReceiptUploadResponse> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const formData = new FormData();
    formData.append("expense_id", expenseId);
    formData.append("file", file);

    xhr.open(
      "POST",
      `${API_BASE_URL}${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}/receipts`,
    );
    xhr.timeout = UPLOAD_TIMEOUT_MS;
    xhr.setRequestHeader("Accept", "application/json");
    xhr.withCredentials = false;
    if (accessToken) {
      xhr.setRequestHeader("Authorization", `Bearer ${accessToken}`);
    }
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };
    xhr.onerror = () => {
      reject(
        new ApiError(
          `Could not reach the FastAPI service at ${API_BASE_URL}. Check the backend and VITE_API_BASE_URL.`,
          0,
          "NETWORK_ERROR",
        ),
      );
    };
    xhr.ontimeout = () => {
      reject(new ApiError("Receipt upload timed out. Please try again.", 0, "TIMEOUT"));
    };
    xhr.onabort = () => {
      reject(new ApiError("Receipt upload was cancelled.", 0, "ABORTED"));
    };
    xhr.onload = () => {
      let responseBody: unknown;
      try {
        responseBody = JSON.parse(xhr.responseText);
      } catch {
        responseBody = undefined;
      }
      if (xhr.status < 200 || xhr.status >= 300) {
        if (xhr.status === 401) {
          handleUnauthorized();
        }
        reject(parseErrorResponse(xhr.status, responseBody));
        return;
      }
      onProgress(100);
      resolve(responseBody as ReceiptUploadResponse);
    };
    xhr.send(formData);
  });
}

export const api = {
  health: () => request<HealthResponse>("/health?check_db=true"),
  login: (email: string, password: string) =>
    request<LoginResponse>(`${API_PREFIX}/auth/login`, {
      method: "POST",
      body: { email, password },
      auth: false,
    }),
  currentUser: () =>
    request<AuthenticatedUser>(`${API_PREFIX}/auth/me`),
  logout: () =>
    request<void>(`${API_PREFIX}/auth/logout`, { method: "POST" }),
  listAdminUsers: () =>
    request<AdminUser[]>(`${API_PREFIX}/admin/users`),
  listDepartments: () =>
    request<Department[]>(`${API_PREFIX}/admin/departments`),
  createAdminUser: (body: {
    employee_code: string;
    full_name: string;
    email: string;
    department_id: string;
    manager_id?: string | null;
    role: UserRole;
    password: string;
  }) =>
    request<AdminUser>(`${API_PREFIX}/admin/users`, {
      method: "POST",
      body,
    }),
  updateAdminUser: (
    userId: string,
    body: { role?: UserRole; is_active?: boolean; manager_id?: string | null },
  ) =>
    request<AdminUser>(
      `${API_PREFIX}/admin/users/${encodeURIComponent(userId)}`,
      { method: "PATCH", body },
    ),
  listClaims: () =>
    request<ExpenseClaim[]>(`${API_PREFIX}/expense-claims?limit=100&offset=0`),
  getClaim: (claimId: string) =>
    request<ExpenseClaimDetail>(
      `${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}`,
    ),
  submitClaim: (claimId: string) =>
    request<ExpenseClaim>(
      `${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}/submit`,
      { method: "POST" },
    ),
  routeClaimToManager: (claimId: string) =>
    request<ExpenseClaim>(
      `${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}/route-to-manager`,
      { method: "POST" },
    ),
  respondToClarification: (claimId: string, comment: string) =>
    request<ClaimWorkflowHistory>(
      `${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}/clarification-response`,
      { method: "POST", body: { comment } },
    ),
  resubmitClaim: (claimId: string) =>
    request<ExpenseClaim>(
      `${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}/resubmit`,
      { method: "POST" },
    ),
  createClaim: (body: {
    event_id: null;
    funding_type: "PERSONAL";
    currency: string;
  }) =>
    request<ExpenseClaim>(`${API_PREFIX}/expense-claims`, {
      method: "POST",
      body,
    }),
  createExpense: (claimId: string, body: Omit<Expense, "id">) =>
    request<Expense>(
      `${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}/expenses`,
      { method: "POST", body },
    ),
  updateExpense: (claimId: string, expenseId: string, body: Partial<Omit<Expense, "id">>) =>
    request<Expense>(
      `${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}/expenses/${encodeURIComponent(expenseId)}`,
      { method: "PATCH", body },
    ),
  uploadReceipt,
  queryPolicy: (question: string) =>
    request<PolicyQueryResponse>(`${API_PREFIX}/policies/query`, {
      method: "POST",
      body: { question },
    }),
  chatPolicy: (body: PolicyChatRequest) =>
    request<PolicyChatResponse>(`${API_PREFIX}/policies/chat`, {
      method: "POST",
      body,
      timeoutMs: 45_000,
    }),
  verifyClaim: (claimId: string) =>
    request<VerificationResponse>(
      `${API_PREFIX}/expense-claims/${encodeURIComponent(claimId)}/verify`,
      { method: "POST", body: {} },
    ),
  pendingApprovals: () =>
    request<ApprovalPending[]>(`${API_PREFIX}/approvals/pending`),
  getApprovalReview: (claimId: string) =>
    request<ApprovalReview>(
      `${API_PREFIX}/approvals/${encodeURIComponent(claimId)}`,
    ),
  decideApproval: (
    claimId: string,
    decision: "APPROVED" | "REJECTED" | "REQUEST_CLARIFICATION",
    comment: string,
  ) =>
    request<ApprovalDecisionResponse>(
      `${API_PREFIX}/approvals/${encodeURIComponent(claimId)}/decision`,
      { method: "POST", body: { decision, comment } },
    ),
};
