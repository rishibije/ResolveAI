import { useState, type FormEvent } from "react";
import { ApiError, api } from "../lib/api";
import { formatMoney, toMinorUnits } from "../lib/format";
import type { Expense, ExpenseClaim, ReceiptMetadata, ReceiptUploadResponse } from "../types";
import { Button, ErrorMessage, SectionHeading } from "../components/Common";
import { Icon } from "../components/Icon";
import { ReceiptUploader } from "../components/ReceiptUploader";

interface CreateClaimPageProps {
  onClaimChanged: () => void;
  onOpenClaim: (claim: ExpenseClaim) => void;
}

interface ExpenseDraft {
  category: string;
  vendor_name: string;
  amount: string;
  transaction_date: string;
  description: string;
  tax_amount: string;
}

function localDateString(): string {
  const date = new Date();
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 10);
}

const initialExpense: ExpenseDraft = {
  category: "",
  vendor_name: "",
  amount: "",
  transaction_date: localDateString(),
  description: "",
  tax_amount: "0.00",
};

export function CreateClaimPage({
  onClaimChanged,
  onOpenClaim,
}: CreateClaimPageProps) {
  const [step, setStep] = useState(1);
  const [currency, setCurrency] = useState("USD");
  const [claim, setClaim] = useState<ExpenseClaim | null>(null);
  const [expenseId, setExpenseId] = useState("");
  const [expenseDraft, setExpenseDraft] = useState<ExpenseDraft>(initialExpense);
  const [receipt, setReceipt] = useState<ReceiptMetadata | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  async function createClaim(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const normalizedCurrency = currency.trim().toUpperCase();
    if (!/^[A-Z]{3}$/.test(normalizedCurrency)) {
      setError("Enter a three-letter currency code, such as USD or INR.");
      return;
    }

    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await api.createClaim({
        event_id: null,
        funding_type: "PERSONAL",
        currency: normalizedCurrency,
      });
      setClaim(response);
      setCurrency(response.currency);
      setExpenseDraft((previous) => ({
        ...previous,
        transaction_date: localDateString(),
      }));
      setStep(2);
      onClaimChanged();
      setNotice("Draft created. Your claim ID is saved here while you add expense details.");
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "The draft claim could not be created.",
      );
    } finally {
      setBusy(false);
    }
  }

  function expenseMatches(candidate: Expense, draft: ExpenseDraft, claimCurrency: string) {
    return (
      candidate.category.trim().toLowerCase() === draft.category.trim().toLowerCase() &&
      candidate.vendor_name.trim().toLowerCase() === draft.vendor_name.trim().toLowerCase() &&
      toMinorUnits(candidate.amount) !== null &&
      toMinorUnits(candidate.amount) === toMinorUnits(draft.amount) &&
      candidate.currency === claimCurrency &&
      candidate.transaction_date === draft.transaction_date &&
      (candidate.description ?? "") === (draft.description.trim() || "") &&
      toMinorUnits(candidate.tax_amount) === toMinorUnits(draft.tax_amount)
    );
  }

  async function addExpense(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!claim || busy) {
      return;
    }
    if (!expenseDraft.category.trim() || !expenseDraft.vendor_name.trim()) {
      setError("Enter both an expense category and merchant.");
      return;
    }
    const amount = toMinorUnits(expenseDraft.amount);
    const taxAmount = toMinorUnits(expenseDraft.tax_amount);
    if (amount === null || amount <= 0n) {
      setError("Enter a positive amount with no more than two decimal places.");
      return;
    }
    if (taxAmount === null || taxAmount < 0n || taxAmount > amount) {
      setError("Tax must be a valid amount between zero and the expense total.");
      return;
    }
    if (!expenseDraft.transaction_date) {
      setError("Select the transaction date.");
      return;
    }

    setBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await api.createExpense(claim.id, {
        category: expenseDraft.category.trim(),
        vendor_name: expenseDraft.vendor_name.trim(),
        amount: expenseDraft.amount.trim(),
        currency: claim.currency,
        transaction_date: expenseDraft.transaction_date,
        description: expenseDraft.description.trim() || null,
        payment_method: null,
        tax_amount: expenseDraft.tax_amount.trim() || "0.00",
        invoice_number: null,
      });
      setExpenseId(response.id);
      setStep(3);
      onClaimChanged();
      setNotice("Expense added to the existing draft. You can now attach its receipt.");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 0) {
        let reconciliationMessage = "";
        try {
          const current = await api.getClaim(claim.id);
          const matched = current.expenses.find((item) =>
            expenseMatches(item, expenseDraft, claim.currency),
          );
          if (matched) {
            setExpenseId(matched.id);
            setStep(3);
            onClaimChanged();
            setNotice(
              "The expense was found on the existing claim after the response was interrupted. Continuing without creating a duplicate.",
            );
            return;
          }
        } catch (reconciliationError) {
          reconciliationMessage =
            reconciliationError instanceof ApiError
              ? ` The existing claim could not be checked: ${reconciliationError.message}`
              : " The existing claim could not be checked.";
        }
        setNotice(
          "The expense request had no confirmed response. Check the existing claim before retrying to avoid a duplicate." +
            reconciliationMessage,
        );
      }
      setError(
        caught instanceof ApiError
          ? caught.message
          : "The expense could not be added.",
      );
      setNotice((previous) =>
        previous
          ? `${previous} Draft ${claim.claim_number} is still available (${claim.id}); no second claim was created.`
          : `Draft ${claim.claim_number} is still available (${claim.id}). Retry this step or open the claim; a new claim has not been created.`,
      );
    } finally {
      setBusy(false);
    }
  }

  function onReceiptUploaded(response: ReceiptUploadResponse) {
    setReceipt(response.receipt);
    onClaimChanged();
  }

  function startAnother() {
    setStep(1);
    setCurrency("USD");
    setClaim(null);
    setExpenseId("");
    setExpenseDraft(initialExpense);
    setReceipt(null);
    setError("");
    setNotice("");
  }

  return (
    <>
      <SectionHeading
        eyebrow="New draft"
        title="Create an expense claim"
        description="Add one claim, one expense line, and an optional receipt. This workflow does not submit or approve the claim."
      />

      <div className="form-layout">
        <section className="panel form-panel">
          <div className="stepper">
            {[
              { number: 1, title: "Claim info" },
              { number: 2, title: "Expense" },
              { number: 3, title: "Receipt" },
            ].map((item) => (
              <div
                className={`stepper-item ${step === item.number ? "stepper-current" : ""} ${step > item.number ? "stepper-complete" : ""}`}
                key={item.number}
              >
                <span className="stepper-number">
                  {step > item.number ? <Icon name="check" size={14} /> : item.number}
                </span>
                <span>{item.title}</span>
              </div>
            ))}
          </div>

          {step === 1 && (
            <form className="form-content" onSubmit={createClaim}>
              <div className="form-title-block">
                <h2>Claim information</h2>
                <p>Start with the funding type and currency for this draft.</p>
              </div>
              <div className="field">
                <label htmlFor="funding-type">Funding type</label>
                <div className="readonly-field">
                  <span className="readonly-radio" />
                  <div>
                    <strong>Personal expense</strong>
                    <small>Standalone claim; no event is required.</small>
                  </div>
                  <span className="field-tag">PERSONAL</span>
                </div>
                <small className="field-hint">
                  Company-advance claims require an event, but no event-list endpoint is
                  available in this backend.
                </small>
              </div>
              <div className="field">
                <label htmlFor="claim-currency">Claim currency</label>
                <input
                  id="claim-currency"
                  value={currency}
                  onChange={(event) => setCurrency(event.target.value.toUpperCase())}
                  maxLength={3}
                  minLength={3}
                  pattern="[A-Z]{3}"
                  placeholder="USD"
                  required
                />
                <small className="field-hint">
                  The API accepts a three-letter uppercase code. This claim and its expense
                  must use the same currency.
                </small>
              </div>
              <div className="schema-note">
                <Icon name="shield" size={17} />
                <span>
                  The current claim API has no purpose/description field, so this form does
                  not collect one.
                </span>
              </div>
              {error && <ErrorMessage message={error} />}
              <div className="form-actions form-actions-end">
                <Button type="submit" disabled={busy}>
                  {busy ? "Creating draft…" : "Create draft & continue"}
                  <Icon name="arrow" size={16} />
                </Button>
              </div>
            </form>
          )}

          {step === 2 && claim && (
            <form className="form-content" onSubmit={addExpense}>
              <div className="form-title-block">
                <span className="created-claim-reference">
                  Draft {claim.claim_number} · {claim.currency}
                </span>
                <h2>Add expense details</h2>
                <p>The draft has been created. Retrying this step will not create another claim.</p>
              </div>
              <div className="form-grid">
                <div className="field">
                  <label htmlFor="expense-category">Category</label>
                  <input
                    id="expense-category"
                    value={expenseDraft.category}
                    onChange={(event) =>
                      setExpenseDraft({ ...expenseDraft, category: event.target.value })
                    }
                    placeholder="MEAL"
                    maxLength={100}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="expense-merchant">Merchant</label>
                  <input
                    id="expense-merchant"
                    value={expenseDraft.vendor_name}
                    onChange={(event) =>
                      setExpenseDraft({ ...expenseDraft, vendor_name: event.target.value })
                    }
                    placeholder="Merchant or vendor"
                    maxLength={200}
                    required
                  />
                </div>
                <div className="field">
                  <label htmlFor="expense-amount">Amount</label>
                  <div className="input-with-prefix">
                    <span>{claim.currency}</span>
                    <input
                      id="expense-amount"
                      type="text"
                      inputMode="decimal"
                      value={expenseDraft.amount}
                      onChange={(event) =>
                        setExpenseDraft({ ...expenseDraft, amount: event.target.value })
                      }
                      placeholder="0.00"
                      required
                    />
                  </div>
                </div>
                <div className="field">
                  <label htmlFor="expense-tax">Tax amount</label>
                  <div className="input-with-prefix">
                    <span>{claim.currency}</span>
                    <input
                      id="expense-tax"
                      type="text"
                      inputMode="decimal"
                      value={expenseDraft.tax_amount}
                      onChange={(event) =>
                        setExpenseDraft({ ...expenseDraft, tax_amount: event.target.value })
                      }
                      placeholder="0.00"
                      required
                    />
                  </div>
                </div>
                <div className="field">
                  <label htmlFor="expense-date">Transaction date</label>
                  <input
                    id="expense-date"
                    type="date"
                    value={expenseDraft.transaction_date}
                    onChange={(event) =>
                      setExpenseDraft({ ...expenseDraft, transaction_date: event.target.value })
                    }
                    required
                  />
                </div>
                <div className="field field-span">
                  <label htmlFor="expense-description">Description <span>Optional</span></label>
                  <textarea
                    id="expense-description"
                    value={expenseDraft.description}
                    onChange={(event) =>
                      setExpenseDraft({ ...expenseDraft, description: event.target.value })
                    }
                    rows={3}
                    placeholder="Add context for this expense"
                  />
                </div>
              </div>
              {notice && <div className="inline-success"><Icon name="check" size={15} />{notice}</div>}
              {error && <ErrorMessage message={error} />}
              <div className="form-actions">
                <Button type="button" variant="quiet" onClick={() => setStep(1)}>
                  Back
                </Button>
                <Button type="submit" disabled={busy}>
                  {busy ? "Adding expense…" : "Add expense & continue"}
                  <Icon name="arrow" size={16} />
                </Button>
              </div>
            </form>
          )}

          {step === 3 && claim && expenseId && (
            <div className="form-content">
              <div className="form-title-block">
                <span className="created-claim-reference">
                  Draft {claim.claim_number} · {formatMoney(expenseDraft.amount, claim.currency)}
                </span>
                <h2>Attach a receipt</h2>
                <p>Receipt upload uses the backend's actual file validation and manual-review status.</p>
              </div>
              <div className="receipt-help-card">
                <div className="receipt-help-icon"><Icon name="file" size={20} /></div>
                <div>
                  <strong>Supported files</strong>
                  <p>JPEG, PNG, or PDF · 10 MiB default maximum</p>
                </div>
              </div>
              {!receipt ? (
                <ReceiptUploader
                  claimId={claim.id}
                  expenseId={expenseId}
                  onUploaded={onReceiptUploaded}
                />
              ) : (
                <div className="receipt-result receipt-result-large">
                  <div className="receipt-result-icon"><Icon name="check" size={18} /></div>
                  <div className="receipt-result-copy">
                    <strong>Receipt uploaded — manual review required.</strong>
                    <span>{receipt.file_name} · {receipt.ocr_status.replaceAll("_", " ")}</span>
                  </div>
                </div>
              )}
              {notice && <div className="inline-success"><Icon name="check" size={15} />{notice}</div>}
              {error && <ErrorMessage message={error} />}
              <div className="form-actions">
                <Button type="button" variant="quiet" onClick={() => setStep(2)}>
                  Back to expense
                </Button>
                <div className="form-actions-right">
                  {!receipt && (
                    <Button type="button" variant="quiet" onClick={() => setStep(4)}>
                      Skip receipt
                    </Button>
                  )}
                  {receipt && (
                    <Button type="button" onClick={() => setStep(4)}>
                      Finish draft <Icon name="check" size={16} />
                    </Button>
                  )}
                </div>
              </div>
            </div>
          )}

          {step === 4 && claim && (
            <div className="form-content completion-state">
              <div className="completion-icon"><Icon name="check" size={26} /></div>
              <span className="eyebrow">Draft saved</span>
              <h2>{claim.claim_number}</h2>
              <p>
                The draft and expense are available in My Expense Claims. It has not been
                submitted, verified, or approved.
              </p>
              {receipt && (
                <div className="inline-success">
                  <Icon name="check" size={15} />
                  Receipt uploaded — manual review required.
                </div>
              )}
              <div className="completion-reference">
                <span>Claim ID</span>
                <code>{claim.id}</code>
              </div>
              <div className="completion-actions">
                <Button onClick={() => onOpenClaim(claim)}>
                  View claim
                </Button>
                <Button variant="secondary" onClick={startAnother}>Create another</Button>
              </div>
            </div>
          )}
        </section>

        <aside className="form-aside">
          <section className="aside-card">
            <div className="aside-card-icon"><Icon name="shield" size={18} /></div>
            <h3>Drafts stay in your control</h3>
            <p>This form creates a draft. Open its details to submit it for verification and route it to your assigned Manager. Payment is not part of this workflow.</p>
          </section>
          {claim && (
            <section className="aside-card claim-progress-card">
              <div className="eyebrow">Current draft</div>
              <strong>{claim.claim_number}</strong>
              <small>{claim.id}</small>
              <span className="aside-status"><span className="status-dot" /> Claim ID retained in this session</span>
            </section>
          )}
          <section className="aside-card">
            <div className="eyebrow">Available fields</div>
            <ul className="compact-list">
              <li>Funding type and currency</li>
              <li>Expense merchant, category, amount, date</li>
              <li>Optional receipt file</li>
            </ul>
            <p className="muted-note">Event selection and purpose are not exposed by the current API.</p>
          </section>
        </aside>
      </div>
    </>
  );
}
