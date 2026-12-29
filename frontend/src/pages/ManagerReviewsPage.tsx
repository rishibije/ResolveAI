import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "../lib/api";
import { formatDate, formatDateTime, formatMoney, sumExpenses, titleCaseStatus } from "../lib/format";
import type { ApprovalDecisionResponse, ApprovalPending, ApprovalReview } from "../types";
import { DemoNotice, EmptyState, ErrorMessage, LoadingState, SectionHeading, StatusBadge } from "../components/Common";
import { Icon } from "../components/Icon";

export function ManagerReviewsPage() {
  const [pending, setPending] = useState<ApprovalPending[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [review, setReview] = useState<ApprovalReview | null>(null);
  const [loading, setLoading] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [detailError, setDetailError] = useState("");
  const [decisionComment, setDecisionComment] = useState("");
  const [decisionBusy, setDecisionBusy] = useState(false);
  const [decisionNotice, setDecisionNotice] = useState<ApprovalDecisionResponse | null>(null);

  const loadPending = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setPending(await api.pendingApprovals());
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? `${caught.message} (${caught.status || "network error"})`
          : "Manager approval tasks could not be loaded.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadPending();
  }, [loadPending]);

  async function selectClaim(claimId: string) {
    setSelectedId(claimId);
    setDetailLoading(true);
    setDetailError("");
    setDecisionNotice(null);
    setDecisionComment("");
    try {
      setReview(await api.getApprovalReview(claimId));
    } catch (caught) {
      setReview(null);
      setDetailError(
        caught instanceof ApiError
          ? `${caught.message} (${caught.status || "network error"})`
          : "The review detail could not be loaded.",
      );
    } finally {
      setDetailLoading(false);
    }
  }

  async function decide(
    decision: "APPROVED" | "REJECTED" | "REQUEST_CLARIFICATION",
  ) {
    if (!review || !decisionComment.trim() || decisionBusy) {
      return;
    }
    const actionLabel =
      decision === "APPROVED"
        ? "approve this Manager stage"
        : decision === "REJECTED"
          ? "reject this claim"
          : "request clarification from the employee";
    if (!window.confirm(`Confirm that you want to ${actionLabel}?`)) {
      return;
    }
    setDecisionBusy(true);
    setDetailError("");
    setDecisionNotice(null);
    try {
      const response = await api.decideApproval(
        review.claim_id,
        decision,
        decisionComment.trim(),
      );
      setDecisionNotice(response);
      setDecisionComment("");
    } catch (caught) {
      setDetailError(
        caught instanceof ApiError
          ? `${caught.message} (${caught.status || "network error"})`
          : "The Manager decision could not be recorded.",
      );
      setDecisionBusy(false);
      return;
    }
    await loadPending();
    try {
      setReview(await api.getApprovalReview(review.claim_id));
    } catch (caught) {
      setDetailError(
        caught instanceof ApiError
          ? `Decision recorded, but review details could not refresh: ${caught.message}`
          : "Decision recorded, but review details could not refresh.",
      );
    }
    setDecisionBusy(false);
  }

  return (
    <>
      <SectionHeading
        eyebrow="Human-in-the-loop"
        title="Manager reviews"
        description="Inspect assigned claims and verification evidence before recording a human decision."
        action={
          <button className="button button-secondary" onClick={() => void loadPending()} disabled={loading}>
            <Icon name="refresh" size={16} />
            Refresh queue
          </button>
        }
      />
      <DemoNotice />
      {error && <ErrorMessage title="Approval queue unavailable" message={error} />}

      <div className="manager-layout">
        <section className="panel manager-queue">
          <div className="manager-queue-header">
            <div>
              <h2>Pending reviews</h2>
              <p>{loading ? "Loading assigned tasks…" : `${pending.length} assigned pending task${pending.length === 1 ? "" : "s"}`}</p>
            </div>
            <span className="queue-count">{pending.length}</span>
          </div>
          {loading ? (
            <LoadingState label="Loading approval queue…" />
          ) : error ? (
            <div className="manager-queue-error">
              <span className="queue-count"><Icon name="shield" size={14} /></span>
              <strong>Queue unavailable</strong>
              <p>The backend did not return assigned review tasks.</p>
            </div>
          ) : pending.length === 0 ? (
            <EmptyState
              icon="manager"
              title="No assigned reviews"
              description="The API returned no pending Manager tasks assigned to your account."
            />
          ) : (
            <div className="manager-queue-list">
              {pending.map((item) => (
                <button
                  className={`manager-queue-item ${selectedId === item.claim_id ? "manager-queue-item-active" : ""}`}
                  key={item.approval_id}
                  onClick={() => void selectClaim(item.claim_id)}
                >
                  <div className="manager-item-top">
                    <strong>{item.claim_number}</strong>
                    <StatusBadge status={item.verification.overall_outcome ?? item.verification.overall_status} />
                  </div>
                  <span className="manager-item-person">{item.employee.full_name}</span>
                  <span className="manager-item-meta">
                    {item.currency} · Submitted {formatDate(item.submitted_at)}
                  </span>
                  <span className="manager-item-meta">Amount is available in review details</span>
                </button>
              ))}
            </div>
          )}
        </section>

        <section className="panel manager-detail">
          {!selectedId ? (
            <EmptyState
              icon="claims"
              title="Select a review"
              description="Choose an assigned claim to inspect its expenses, receipts, verification findings, and history."
            />
          ) : detailLoading ? (
            <LoadingState label="Loading review details…" />
          ) : detailError ? (
            <ErrorMessage title="Review details unavailable" message={detailError} />
          ) : review ? (
            <ReviewDetails
              review={review}
              comment={decisionComment}
              onCommentChange={setDecisionComment}
              onDecision={decide}
              decisionBusy={decisionBusy}
              decisionNotice={decisionNotice}
              error={detailError}
            />
          ) : null}
        </section>
      </div>
    </>
  );
}

function ReviewDetails({
  review,
  comment,
  onCommentChange,
  onDecision,
  decisionBusy,
  decisionNotice,
  error,
}: {
  review: ApprovalReview;
  comment: string;
  onCommentChange: (value: string) => void;
  onDecision: (
    decision: "APPROVED" | "REJECTED" | "REQUEST_CLARIFICATION",
  ) => void;
  decisionBusy: boolean;
  decisionNotice: ApprovalDecisionResponse | null;
  error: string;
}) {
  const total = sumExpenses(review.expenses);
  const pendingManagerTask = review.approval_tasks.find(
    (task) => task.approval_stage === "MANAGER" && task.status === "PENDING",
  );

  return (
    <div className="review-detail-content">
      <div className="review-detail-heading">
        <div>
          <div className="eyebrow">Assigned claim review</div>
          <h2>{review.claim_number}</h2>
          <p>
            {review.employee.full_name} · {review.employee.employee_code}
            {" · "}{review.employee.department_name}
          </p>
        </div>
        <StatusBadge status={review.claim_status} />
      </div>

      {review.event && (
        <section className="review-section">
          <h3>Event</h3>
          <div className="history-card">
            <strong>{review.event.name} · {review.event.event_code}</strong>
            <p>
              {formatDate(review.event.start_date)} – {formatDate(review.event.end_date)}
              {" · "}{titleCaseStatus(review.event.status)}
            </p>
            {review.event.description && <p>{review.event.description}</p>}
          </div>
        </section>
      )}

      <div className="review-facts">
        <div><span>Funding</span><strong>{review.funding_type.replaceAll("_", " ")}</strong></div>
        <div><span>Expense total</span><strong>{formatMoney(total, review.currency)}</strong></div>
        <div><span>Submitted</span><strong>{formatDate(review.submitted_at)}</strong></div>
        <div><span>Expenses</span><strong>{review.expenses.length}</strong></div>
      </div>

      {review.verification_runs.some((run) => run.is_demo_policy) && <DemoNotice compact />}
      <section className="review-section">
        <h3>Expenses and receipts</h3>
        {review.expenses.length === 0 ? (
          <p className="muted-note">No expense rows were returned for this claim.</p>
        ) : (
          <div className="review-expense-list">
            {review.expenses.map((expense) => (
              <article className="review-expense" key={expense.id}>
                <div className="review-expense-heading">
                  <div>
                    <strong>{expense.category} · {expense.vendor_name}</strong>
                    <span>{formatDate(expense.transaction_date)}</span>
                  </div>
                  <strong>{formatMoney(expense.amount, expense.currency)}</strong>
                </div>
                {expense.description && <p>{expense.description}</p>}
                <div className="review-receipts">
                  <strong>Receipt records</strong>
                  {expense.receipts.length === 0 ? (
                    <span className="muted-note">No receipt metadata is attached.</span>
                  ) : (
                    expense.receipts.map((receipt) => (
                      <span className="review-receipt" key={receipt.id}>
                        <Icon name="file" size={14} />
                        {receipt.file_name}
                        <StatusBadge status={receipt.ocr_status} />
                      </span>
                    ))
                  )}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="review-section">
        <h3>Verification results</h3>
        {review.verification_runs.length === 0 ? (
          <p className="muted-note">No verification runs were returned. This does not imply a pass.</p>
        ) : (
          review.verification_runs.map((run) => (
            <article className="review-verification" key={run.id}>
              <div className="review-expense-heading">
                <div>
                  <strong>Run #{run.run_number} · {run.policy_version ?? "Version unavailable"}</strong>
                  <span>{run.source_document ?? "Source unavailable"} · {formatDateTime(run.created_at)}</span>
                </div>
                <StatusBadge status={run.overall_outcome ?? run.overall_status} />
              </div>
              {run.demonstration_notice && (
                <p className="verification-disclaimer">{run.demonstration_notice}</p>
              )}
              {run.rule_results.map((rule, index) => (
                <div className="manager-rule" key={`${rule.rule_id}-${index}`}>
                  <div>
                    <strong>{rule.rule_id}</strong>
                    <span>{rule.source_document} · {rule.policy_version}{rule.section_id ? ` · ${rule.section_id}` : ""}{rule.page ? ` · page ${rule.page}` : ""}</span>
                  </div>
                  <StatusBadge status={rule.outcome} />
                  <p>{rule.explanation}</p>
                </div>
              ))}
              {run.exceptions.length > 0 && (
                <div className="exception-list">
                  <strong>Exceptions</strong>
                  {run.exceptions.map((exception) => (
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
            </article>
          ))
        )}
      </section>

      <section className="review-section">
        <h3>Manager history</h3>
        {review.approval_tasks.map((task) => (
          <div className="history-card" key={task.id}>
            <div className="history-heading">
              <strong>{task.approval_stage} stage</strong>
              <StatusBadge status={task.status} />
              {task.acted_at && <span>{formatDateTime(task.acted_at)}</span>}
            </div>
            {task.history.length === 0 ? (
              <p className="muted-note">No prior decision history.</p>
            ) : (
              task.history.map((item) => (
                <div className="history-row" key={item.id}>
                  <span className="history-marker" />
                  <div>
                    <strong>{titleCaseStatus(item.new_status)} · {item.changed_by_name}</strong>
                    <small>{formatDateTime(item.created_at)}</small>
                    {item.comments && <p>{item.comments}</p>}
                  </div>
                </div>
              ))
            )}
          </div>
        ))}
      </section>

      <section className="review-section">
        <h3>Claim audit history</h3>
        {review.audit_history.length === 0 ? (
          <p className="muted-note">No claim audit events were returned.</p>
        ) : (
          review.audit_history.map((item) => (
            <div className="history-row" key={item.id}>
              <span className="history-marker" />
              <div>
                <strong>
                  {titleCaseStatus(item.action)} · {item.actor_name ?? "System"}
                </strong>
                <small>{formatDateTime(item.created_at)}</small>
                {item.comment && <p>{item.comment}</p>}
                {item.old_status && item.new_status && (
                  <small>
                    {titleCaseStatus(item.old_status)} → {titleCaseStatus(item.new_status)}
                  </small>
                )}
              </div>
            </div>
          ))
        )}
      </section>

      {decisionNotice && (
        <div className={`decision-result ${decisionNotice.decision === "REJECTED" ? "decision-result-rejected" : ""}`}>
          <Icon name={decisionNotice.decision === "APPROVED" ? "check" : "shield"} size={18} />
          <div>
            <strong>
              {decisionNotice.decision === "REQUEST_CLARIFICATION"
                ? "Clarification requested"
                : `Manager stage ${decisionNotice.decision === "APPROVED" ? "approved" : "rejected"}`}
            </strong>
            <p>
              {decisionNotice.decision === "APPROVED"
                ? `The claim remains ${decisionNotice.claim_status.replaceAll("_", " ")}. This is not a final claim approval.`
                : `The claim status is now ${decisionNotice.claim_status.replaceAll("_", " ")}.`}
            </p>
          </div>
        </div>
      )}
      {error && <ErrorMessage title="Decision status" message={error} />}

      {pendingManagerTask ? (
        <div className="decision-form">
          <div>
            <h3>Record human decision</h3>
            <p>Verification findings are evidence only. You make the decision.</p>
          </div>
          <label htmlFor="manager-comment">
            Required comment {`(rejection or clarification requires an explanation)`}
          </label>
          <textarea
            id="manager-comment"
            value={comment}
            onChange={(event) => onCommentChange(event.target.value)}
            rows={3}
            maxLength={4000}
            placeholder="Add a required review comment"
            required
          />
          <div className="decision-actions">
            <button
              className="button button-secondary"
              type="button"
              disabled={!comment.trim() || decisionBusy}
              onClick={() => void onDecision("REQUEST_CLARIFICATION")}
            >
              Request clarification
            </button>
            <button
              className="button button-danger"
              type="button"
              disabled={!comment.trim() || decisionBusy}
              onClick={() => void onDecision("REJECTED")}
            >
              Reject claim
            </button>
            <button
              className="button button-primary"
              type="button"
              disabled={!comment.trim() || decisionBusy}
              onClick={() => void onDecision("APPROVED")}
            >
              {decisionBusy ? "Recording…" : "Approve Manager stage"}
            </button>
          </div>
        </div>
      ) : (
        <div className="decision-closed-note">
          <Icon name="check" size={16} />
          This Manager task is no longer pending. The displayed verification result does not change the recorded decision.
        </div>
      )}
    </div>
  );
}
