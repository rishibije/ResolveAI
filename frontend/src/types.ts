export type AppPage =
  | "dashboard"
  | "claims"
  | "create"
  | "policy"
  | "manager"
  | "users"
  | "policyAdmin";
export type UserRole = "EMPLOYEE" | "MANAGER" | "ADMIN";

export interface AuthenticatedUser {
  id: string;
  employee_code: string;
  full_name: string;
  email: string;
  department_id: string;
  role: UserRole;
}

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: AuthenticatedUser;
}

export interface AdminUser extends Omit<AuthenticatedUser, "role"> {
  role: UserRole | "FINANCE";
  manager_id: string | null;
  is_active: boolean;
  updated_at: string;
}

export interface Department {
  id: string;
  name: string;
  code: string;
}

export interface ExpenseClaim {
  id: string;
  claim_number: string;
  event_id: string | null;
  funding_type: "COMPANY_ADVANCE" | "PERSONAL" | string;
  status: string;
  currency: string;
  submitted_at: string | null;
  created_at: string;
}

export interface Expense {
  id: string;
  category: string;
  vendor_name: string;
  amount: string;
  currency: string;
  transaction_date: string;
  description: string | null;
  payment_method: string | null;
  tax_amount: string;
  invoice_number: string | null;
}

export interface ExpenseClaimDetail extends ExpenseClaim {
  expenses: Expense[];
  workflow_history: ClaimWorkflowHistory[];
}

export interface ClaimWorkflowHistory {
  id: string;
  action: string;
  decision: "APPROVED" | "REJECTED" | "REQUEST_CLARIFICATION" | null;
  actor_name: string | null;
  comment: string | null;
  old_status: string | null;
  new_status: string | null;
  created_at: string;
}

export interface ReceiptMetadata {
  id: string;
  expense_id: string;
  file_name: string;
  mime_type: string;
  file_hash: string;
  uploaded_at: string;
  ocr_status: string;
}

export interface ReceiptExtraction {
  engine_name: string;
  merchant_name: string | null;
  transaction_date: string | null;
  total_amount: string | null;
  confidence_score: string | null;
  validation_status: string;
  manual_review_required: boolean;
  note: string | null;
}

export interface ReceiptUploadResponse {
  receipt: ReceiptMetadata;
  extraction: ReceiptExtraction;
}

export interface PolicyPassage {
  text: string;
  source_document: string;
  version: string;
  section_id: string;
  section_title: string;
  page: number;
  citation: string;
  relevance_score: number;
}

export interface PolicyQueryResponse {
  answer: string;
  passages: PolicyPassage[];
  insufficient_evidence: boolean;
  retrieval_method: "tfidf_cosine";
  is_demo_policy: boolean;
}

export interface PolicyChatRequest {
  question: string;
}

export interface PolicyChatResponse {
  answer: string;
  passages: PolicyPassage[];
  insufficient_evidence: boolean;
  retrieval_method: "semantic_faiss";
  is_demo_policy: boolean;
}

export interface VerificationRuleResult {
  expense_id: string;
  rule_id: string;
  outcome: "PASS" | "FAIL" | "NEEDS_REVIEW";
  explanation: string;
  rule_severity: string;
  source_document: string;
  policy_version: string;
  section_id: string | null;
  page: number | null;
}

export interface VerificationException {
  id: string;
  expense_id: string;
  rule_id: string;
  severity: string;
  status: string;
  description: string;
}

export interface VerificationResponse {
  claim_id: string;
  verification_run_id: string;
  policy_version_id: string;
  run_number: number;
  overall_outcome: "PASS" | "FAIL" | "NEEDS_REVIEW";
  persisted_status: "PASSED" | "FAILED" | "NEEDS_REVIEW";
  is_demo_policy: true;
  policy_name: string;
  policy_version: string;
  source_document: string;
  rule_results: VerificationRuleResult[];
  exceptions: VerificationException[];
  demonstration_notice: string;
}

export interface ApprovalEmployee {
  id: string;
  employee_code: string;
  full_name: string;
  department_id: string;
  department_name: string;
}

export interface ApprovalEvent {
  id: string;
  event_code: string;
  name: string;
  description: string | null;
  start_date: string;
  end_date: string;
  status: string;
}

export interface ApprovalAudit {
  id: string;
  action: string;
  actor_id: string | null;
  actor_name: string | null;
  comment: string | null;
  old_status: string | null;
  new_status: string | null;
  created_at: string;
}

export interface ApprovalException {
  id: string;
  expense_id: string | null;
  rule_id: string;
  severity: string;
  description: string;
  status: string;
}

export interface ApprovalRuleResult {
  expense_id: string;
  rule_id: string;
  outcome: string;
  explanation: string;
  rule_severity: string;
  source_document: string;
  policy_version: string;
  section_id: string | null;
  page: number | null;
}

export interface ApprovalVerification {
  id: string;
  policy_version_id: string;
  run_number: number;
  overall_status: string;
  created_at: string;
  is_demo_policy: boolean;
  policy_name: string | null;
  policy_version: string | null;
  source_document: string | null;
  overall_outcome: string | null;
  demonstration_notice: string | null;
  rule_results: ApprovalRuleResult[];
  exceptions: ApprovalException[];
}

export interface ApprovalPending {
  approval_id: string;
  claim_id: string;
  claim_number: string;
  claim_status: string;
  employee: ApprovalEmployee;
  currency: string;
  submitted_at: string;
  verification: ApprovalVerification;
}

export interface ApprovalReceipt {
  id: string;
  file_name: string;
  mime_type: string;
  ocr_status: string;
  uploaded_at: string;
}

export interface ApprovalExpense {
  id: string;
  category: string;
  vendor_name: string;
  amount: string;
  currency: string;
  transaction_date: string;
  description: string | null;
  tax_amount: string;
  receipts: ApprovalReceipt[];
}

export interface ApprovalHistory {
  id: string;
  previous_status: string | null;
  new_status: string;
  changed_by: string;
  changed_by_name: string;
  comments: string | null;
  created_at: string;
}

export interface ApprovalTask {
  id: string;
  verification_run_id: string;
  approval_stage: string;
  status: string;
  comments: string | null;
  acted_at: string | null;
  history: ApprovalHistory[];
}

export interface ApprovalReview {
  claim_id: string;
  claim_number: string;
  claim_status: string;
  funding_type: string;
  currency: string;
  event_id: string | null;
  submitted_at: string | null;
  employee: ApprovalEmployee;
  event: ApprovalEvent | null;
  expenses: ApprovalExpense[];
  verification_runs: ApprovalVerification[];
  approval_tasks: ApprovalTask[];
  audit_history: ApprovalAudit[];
}

export interface ApprovalDecisionResponse {
  approval_id: string;
  claim_id: string;
  approval_stage: "MANAGER";
  decision: "APPROVED" | "REJECTED" | "REQUEST_CLARIFICATION";
  comment: string;
  acted_at: string;
  claim_status: string;
  claim_decision_final: boolean;
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  database?: string;
}
