import { useEffect, useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";
import { formatDate, formatDateTime, formatMoney, sumExpenses } from "../lib/format";
import type {
  ClaimWorkflowHistory,
  Expense,
  ExpenseClaim,
  ExpenseClaimDetail,
  ReceiptMetadata,
  ReceiptUploadResponse,
  VerificationResponse,
} from "../types";
import { DemoNotice, ErrorMessage, LoadingState, StatusBadge } from "./Common";
import { Icon } from "./Icon";
import { ReceiptUploader } from "./ReceiptUploader";

interface ClaimDetailsDialogProps {
  claim: ExpenseClaim;
  verification: VerificationResponse | null;
  uploadedReceipts: Record<string, ReceiptMetadata[]>;
  onClose: () => void;
  onClaimChanged: () => void;
  onVerify: (result: VerificationResponse) => void;
  onReceiptUploaded: (response: ReceiptUploadResponse) => void;
}

function canRespondToLatestClarification(history: ClaimWorkflowHistory[]): boolean {
  let requestIndex = -1;
  let responseIndex = -1;
  history.forEach((item, index) => {
    if (item.action === "CLARIFICATION_REQUESTED") {
      requestIndex = index;
    } else if (item.action === "CLARIFICATION_RESPONDED") {
      responseIndex = index;
    }
  });
  return requestIndex >= 0 && requestIndex > responseIndex;
}

export function ClaimDetailsDialog({
  claim,
  verification,
  uploadedReceipts,
  onClose,
  onClaimChanged,
  onVerify,
  onReceiptUploaded,
}: ClaimDetailsDialogProps) {
  const [detail, setDetail] = useState<ExpenseClaimDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [verifyError, setVerifyError] = useState("");
  const [workflowComment, setWorkflowComment] = useState("");
  const [workflowBusy, setWorkflowBusy] = useState(false);
  const [workflowNotice, setWorkflowNotice] = useState("");
  const [verifiedAfterResponse, setVerifiedAfterResponse] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError("");
    api
      .getClaim(claim.id)
      .then((response) => {
        if (active) {
          setDetail(response);
        }
      })
      .catch((error: unknown) => {
        if (active) {
          setLoadError(
            error instanceof ApiError ? error.message : "Claim details could not be loaded.",
          );
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [claim.id]);

  useEffect(() => {
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  async function verify() {
    setVerifying(true);
    setVerifyError("");
    let verificationCompleted = false;
    try {
      const response = await api.verifyClaim(claim.id);
      onVerify(response);
      verificationCompleted = true;
      if (detail?.status === "SUBMITTED") {
        const routed = await api.routeClaimToManager(claim.id);
        setDetail((current) => current ? { ...current, status: routed.status } : current);
        setWorkflowNotice("Verification is complete and the claim is assigned to your Manager.");
        onClaimChanged();
      } else if (detail?.status === "NEEDS_CLARIFICATION") {
        setVerifiedAfterResponse(true);
        setWorkflowNotice("Updated verification is ready. Resubmit when your changes are complete.");
      }
    } catch (error) {
      if (verificationCompleted && detail?.status === "SUBMITTED") {
        setVerifyError(
          error instanceof ApiError
            ? `Verification was saved, but Manager routing failed: ${error.message}`
            : "Verification was saved, but the claim could not be routed to your Manager.",
        );
      } else if (error instanceof ApiError && error.status === 503) {
        setVerifyError(
          "Verification is implemented, but the configured demo database is not provisioned with the required policy data and permissions. No verification decision was recorded.",
        );
      } else {
        setVerifyError(
          error instanceof ApiError
            ? error.message
            : "Verification could not be completed.",
        );
      }
    } finally {
      setVerifying(false);
    }
  }

  async function submitClaim() {
    if (!detail || workflowBusy) {
      return;
    }
    setWorkflowBusy(true);
    setVerifyError("");
    setWorkflowNotice("");
    try {
      const submitted = await api.submitClaim(detail.id);
      setDetail((current) => current ? {
        ...current,
        status: submitted.status,
        submitted_at: submitted.submitted_at,
      } : current);
      setWorkflowNotice("Claim submitted. Run verification next to route it to your assigned Manager.");
      onClaimChanged();
    } catch (error) {
      setVerifyError(error instanceof ApiError ? error.message : "The claim could not be submitted.");
    } finally {
      setWorkflowBusy(false);
    }
  }

  async function sendClarificationResponse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!detail || !workflowComment.trim() || workflowBusy) {
      return;
    }
    setWorkflowBusy(true);
    setVerifyError("");
    setWorkflowNotice("");
    try {
      await api.respondToClarification(detail.id, workflowComment.trim());
      setWorkflowComment("");
      setVerifiedAfterResponse(false);
      setDetail(await api.getClaim(detail.id));
      setWorkflowNotice("Your clarification response was recorded.");
    } catch (error) {
      setVerifyError(error instanceof ApiError ? error.message : "Your response could not be recorded.");
    } finally {
      setWorkflowBusy(false);
    }
  }

  async function resubmitClaim() {
    if (!detail || workflowBusy || !verifiedAfterResponse) {
      return;
    }
    setWorkflowBusy(true);
    setVerifyError("");
    setWorkflowNotice("");
    try {
      const resubmitted = await api.resubmitClaim(detail.id);
      setDetail((current) => current ? {
        ...current,
        status: resubmitted.status,
        submitted_at: resubmitted.submitted_at,
      } : current);
      setWorkflowNotice("Updated claim resubmitted to your assigned Manager.");
      setVerifiedAfterResponse(false);
      onClaimChanged();
    } catch (error) {
      setVerifyError(error instanceof ApiError ? error.message : "The claim could not be resubmitted.");
    } finally {
      setWorkflowBusy(false);
    }
  }

  async function saveExpenseCorrection(
    expenseId: string,
    changes: Partial<Omit<Expense, "id">>,
  ): Promise<Expense> {
    const updated = await api.updateExpense(detail!.id, expenseId, changes);
    setDetail((current) => current ? {
      ...current,
      expenses: current.expenses.map((expense) =>
        expense.id === updated.id ? updated : expense,
      ),
    } : current);
    setVerifiedAfterResponse(false);
    onClaimChanged();
    return updated;
  }

  const currentClaim = detail ?? claim;
  const editable = ["DRAFT", "NEEDS_CLARIFICATION"].includes(currentClaim.status);

  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => {
      if (event.currentTarget === event.target) {
        onClose();
      }
    }}>
      <section
        className="claim-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="claim-dialog-title"
      >
        <header className="dialog-header">
          <div>
            <div className="eyebrow">Claim details</div>
            <h2 id="claim-dialog-title">{claim.claim_number}</h2>
          </div>
          <button className="icon-button" aria-label="Close claim details" onClick={onClose}>
            <Icon name="close" />
          </button>
        </header>
        {loading ? (
          <LoadingState label="Loading claim details…" />
        ) : loadError ? (
          <ErrorMessage title="Claim details unavailable" message={loadError} />
        ) : detail ? (
          <div className="dialog-body">
            <div className="detail-summary-grid">
              <div className="detail-summary-item">
                <span>Status</span>
                <StatusBadge status={detail.status} />
              </div>
              <div className="detail-summary-item">
                <span>Funding type</span>
                <strong>{detail.funding_type.replaceAll("_", " ")}</strong>
              </div>
              <div className="detail-summary-item">
                <span>Currency</span>
                <strong>{detail.currency}</strong>
              </div>
              <div className="detail-summary-item">
                <span>Submitted</span>
                <strong>{formatDate(detail.submitted_at)}</strong>
              </div>
              <div className="detail-summary-item detail-total">
                <span>Expense total</span>
                <strong>
                  {formatMoney(sumExpenses(detail.expenses), detail.currency)}
                </strong>
              </div>
            </div>
            {detail.status === "DRAFT" && (
              <div className="decision-form">
                <h3>Submit claim</h3>
                <p>Submission requires at least one expense and an active Manager assignment.</p>
                <button
                  className="button button-primary"
                  type="button"
                  onClick={() => void submitClaim()}
                  disabled={workflowBusy || detail.expenses.length === 0}
                >
                  {workflowBusy ? "Submitting…" : "Submit for verification"}
                </button>
              </div>
            )}

            <div className="detail-section">
              <div className="detail-section-heading">
                <div>
                  <h3>Expenses</h3>
                  <p>{detail.expenses.length} line item{detail.expenses.length === 1 ? "" : "s"}</p>
                </div>
              </div>
              {detail.expenses.length === 0 ? (
                <div className="inline-empty">No expenses are attached to this claim.</div>
              ) : (
                <div className="expense-detail-list">
                  {detail.expenses.map((expense) => {
                    const receipts = uploadedReceipts[expense.id] ?? [];
                    return (
                      <article className="expense-detail-card" key={expense.id}>
                        <div className="expense-detail-top">
                          <div>
                            <span className="expense-category">{expense.category}</span>
                            <h4>{expense.vendor_name}</h4>
                            <p>{expense.description || "No description provided"}</p>
                          </div>
                          <strong className="expense-amount">
                            {formatMoney(expense.amount, expense.currency)}
                          </strong>
                        </div>
                        <div className="expense-meta-row">
                          <span><Icon name="calendar" size={14} /> {formatDate(expense.transaction_date)}</span>
                          <span>Tax {formatMoney(expense.tax_amount, expense.currency)}</span>
                          {expense.payment_method && <span>{expense.payment_method}</span>}
                        </div>
                        <div className="receipt-metadata-block">
                          <div className="receipt-metadata-title">
                            <Icon name="file" size={15} />
                            <strong>Receipt metadata</strong>
                          </div>
                          {receipts.length > 0 ? (
                            receipts.map((receipt) => (
                              <div className="receipt-meta-line" key={receipt.id}>
                                <span>{receipt.file_name}</span>
                                <StatusBadge status={receipt.ocr_status} />
                                <span>{formatDateTime(receipt.uploaded_at)}</span>
                              </div>
                            ))
                          ) : (
                            <p className="muted-note">
                              The employee claim-detail API does not return stored receipt records.
                              Upload results are shown here for this session only.
                            </p>
                          )}
                          {editable && (
                            <ReceiptUploader
                              claimId={detail.id}
                              expenseId={expense.id}
                              onUploaded={onReceiptUploaded}
                            />
                          )}
                        </div>
                        {detail.status === "NEEDS_CLARIFICATION" && (
                          <ExpenseCorrectionForm
                            expense={expense}
                            onSave={(changes) => saveExpenseCorrection(expense.id, changes)}
                          />
                        )}
                      </article>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="detail-section">
              <div className="detail-section-heading">
                <div>
                  <h3>Policy verification</h3>
                  <p>Deterministic checks are separate from human approval.</p>
                </div>
                <button
                  className="button button-secondary"
                  onClick={verify}
                  disabled={
                    verifying ||
                    detail.expenses.length === 0 ||
                    !["DRAFT", "SUBMITTED", "NEEDS_CLARIFICATION"].includes(detail.status)
                  }
                >
                  <Icon name="shield" size={16} />
                  {verifying ? "Verifying…" : "Verify claim"}
                </button>
              </div>
              <DemoNotice compact />
              {verifyError && <ErrorMessage message={verifyError} />}
              {verification ? (
                <VerificationPanel result={verification} />
              ) : (
                <div className="inline-empty">
                  No verification result is available in this session. The employee API does
                  not expose historical verification runs.
                </div>
              )}
              {detail.status === "SUBMITTED" && (
                <p className="muted-note">
                  A verification run must complete before this claim can enter the Manager queue.
                </p>
              )}
              {detail.status === "PENDING_APPROVAL" && (
                <p className="muted-note">This claim is assigned to your Manager for human review.</p>
              )}
            </div>

            <div className="detail-section">
              <h3>Claim workflow history</h3>
              <WorkflowHistory history={detail.workflow_history} />
              {detail.status === "NEEDS_CLARIFICATION" && (
                <div className="decision-form">
                  {canRespondToLatestClarification(detail.workflow_history) ? (
                    <form onSubmit={(event) => void sendClarificationResponse(event)}>
                      <label htmlFor="employee-clarification-response">Response to your Manager</label>
                      <textarea
                        id="employee-clarification-response"
                        value={workflowComment}
                        onChange={(event) => setWorkflowComment(event.target.value)}
                        rows={3}
                        maxLength={4000}
                        required
                        placeholder="Explain or provide the requested details"
                      />
                      <button
                        className="button button-primary"
                        type="submit"
                        disabled={workflowBusy || !workflowComment.trim()}
                      >
                        {workflowBusy ? "Sending…" : "Send clarification response"}
                      </button>
                    </form>
                  ) : (
                    <p className="muted-note">Your response is recorded. You can revise expenses, verify again, and resubmit.</p>
                  )}
                  {verifiedAfterResponse && (
                    <button
                      className="button button-secondary"
                      type="button"
                      onClick={() => void resubmitClaim()}
                      disabled={workflowBusy}
                    >
                      Resubmit to Manager
                    </button>
                  )}
                </div>
              )}
              {workflowNotice && <p className="auth-notice" role="status">{workflowNotice}</p>}
              {verifyError && <ErrorMessage title="Claim workflow" message={verifyError} />}
            </div>
          </div>
        ) : null}
      </section>
    </div>
  );
}

function WorkflowHistory({ history }: { history: ClaimWorkflowHistory[] }) {
  if (history.length === 0) {
    return <p className="muted-note">No workflow history is available yet.</p>;
  }
  return (
    <div className="claim-workflow-history">
      {history.map((item) => (
        <article className="history-card" key={item.id}>
          <strong>
            {item.decision === "APPROVED"
              ? "Manager stage approved"
              : item.decision === "REJECTED"
                ? "Claim rejected"
                : item.decision === "REQUEST_CLARIFICATION"
                  ? "Clarification requested"
                  : item.action.replaceAll("_", " ")}
            {" · "}{item.actor_name ?? "System"}
          </strong>
          <small>{formatDateTime(item.created_at)}</small>
          {item.decision === "APPROVED" ? (
            <p>The claim remains pending approval; this is not a final claim approval.</p>
          ) : item.old_status && item.new_status ? (
            <StatusBadge status={`${item.old_status} → ${item.new_status}`} />
          ) : null}
          {item.comment && <p>{item.comment}</p>}
        </article>
      ))}
    </div>
  );
}

function ExpenseCorrectionForm({
  expense,
  onSave,
}: {
  expense: Expense;
  onSave: (changes: Partial<Omit<Expense, "id">>) => Promise<Expense>;
}) {
  const [fields, setFields] = useState({
    category: expense.category,
    vendor_name: expense.vendor_name,
    amount: expense.amount,
    transaction_date: expense.transaction_date,
    description: expense.description ?? "",
  });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    setFields({
      category: expense.category,
      vendor_name: expense.vendor_name,
      amount: expense.amount,
      transaction_date: expense.transaction_date,
      description: expense.description ?? "",
    });
  }, [expense]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await onSave(fields);
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "Expense changes could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <details className="clarification-expense-edit">
      <summary>Edit expense details</summary>
      <form className="form-grid" onSubmit={(event) => void save(event)}>
        <label>
          Category
          <input value={fields.category} onChange={(event) => setFields({ ...fields, category: event.target.value })} required />
        </label>
        <label>
          Vendor
          <input value={fields.vendor_name} onChange={(event) => setFields({ ...fields, vendor_name: event.target.value })} required />
        </label>
        <label>
          Amount
          <input type="number" min="0.01" step="0.01" value={fields.amount} onChange={(event) => setFields({ ...fields, amount: event.target.value })} required />
        </label>
        <label>
          Transaction date
          <input type="date" value={fields.transaction_date} onChange={(event) => setFields({ ...fields, transaction_date: event.target.value })} required />
        </label>
        <label>
          Description
          <textarea value={fields.description} onChange={(event) => setFields({ ...fields, description: event.target.value })} rows={2} />
        </label>
        {error && <ErrorMessage message={error} />}
        <button className="button button-secondary" type="submit" disabled={saving}>
          {saving ? "Saving…" : "Save expense corrections"}
        </button>
      </form>
    </details>
  );
}

export function VerificationPanel({ result }: { result: VerificationResponse }) {
  return (
    <div className="verification-panel">
      <div className="verification-overview">
        <div>
          <span className="eyebrow">Demo verification · {result.policy_version}</span>
          <h4>{result.overall_outcome.replaceAll("_", " ")}</h4>
          <p>Run #{result.run_number} · {result.source_document}</p>
        </div>
        <StatusBadge status={result.overall_outcome} />
      </div>
      <div className="notice-inline">
        {result.demonstration_notice}
      </div>
      {result.rule_results.length > 0 && (
        <div className="rule-list">
          {result.rule_results.map((rule, index) => (
            <div className="rule-row" key={`${rule.rule_id}-${index}`}>
              <div className="rule-row-top">
                <strong>{rule.rule_id}</strong>
                <StatusBadge status={rule.outcome} />
              </div>
              <p>{rule.explanation}</p>
              <small>
                {rule.source_document} · {rule.policy_version}
                {rule.section_id ? ` · ${rule.section_id}` : ""}
                {rule.page ? ` · page ${rule.page}` : ""}
              </small>
            </div>
          ))}
        </div>
      )}
      {result.exceptions.length > 0 && (
        <div className="exception-list">
          <strong>Exceptions</strong>
          {result.exceptions.map((exception) => (
            <div className="exception-item" key={exception.id}>
              <StatusBadge status={exception.severity} />
              <div>
                <strong>{exception.rule_id}</strong>
                <p>{exception.description}</p>
              </div>
            </div>
          ))}
        </div>
      )}
      <p className="disclaimer">
        This result is not an approval, rejection, or reimbursement decision.
      </p>
    </div>
  );
}
