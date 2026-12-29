import type { ExpenseClaim } from "../types";
import { formatDate } from "../lib/format";
import { Button, EmptyState, ErrorMessage, LoadingState, Panel, SectionHeading, StatusBadge } from "../components/Common";
import { Icon } from "../components/Icon";

interface DashboardPageProps {
  claims: ExpenseClaim[];
  loading: boolean;
  error: string;
  onRefresh: () => void;
  onCreate: () => void;
  onOpenClaim: (claim: ExpenseClaim) => void;
}

export function DashboardPage({
  claims,
  loading,
  error,
  onRefresh,
  onCreate,
  onOpenClaim,
}: DashboardPageProps) {
  const countStatus = (status: string) =>
    claims.filter((claim) => claim.status === status).length;
  const recentClaims = [...claims]
    .sort((left, right) => right.created_at.localeCompare(left.created_at))
    .slice(0, 5);

  return (
    <>
      <SectionHeading
        eyebrow="Workspace overview"
        title="Good to see you"
        description="Track your expense drafts and see what needs your attention."
        action={
          <>
            <Button variant="secondary" onClick={onRefresh} disabled={loading}>
              <Icon name="refresh" size={16} />
              Refresh
            </Button>
            <Button onClick={onCreate}>
              <Icon name="create" size={16} />
              Create a claim
            </Button>
          </>
        }
      />

      <div className="hero-strip">
        <div className="hero-icon">
          <Icon name="claims" size={22} />
        </div>
        <div>
          <strong>A simpler way to manage expenses</strong>
          <p>Keep receipts, policy evidence, and human review in one workspace.</p>
        </div>
        <div className="hero-workflow">
          <span>Draft</span>
          <i />
          <span>Review</span>
          <i />
          <span>Decision</span>
        </div>
      </div>

      {error && <ErrorMessage title="Claims could not be loaded" message={error} />}

      <div className="stats-grid">
        <SummaryCard
          label="Claims returned"
          value={loading ? "—" : String(claims.length)}
          detail="Up to 100 records from the API"
          icon="claims"
          tone="blue"
        />
        <SummaryCard
          label="Draft"
          value={loading ? "—" : String(countStatus("DRAFT"))}
          detail="Not yet submitted"
          icon="file"
          tone="violet"
        />
        <SummaryCard
          label="Pending approval"
          value={loading ? "—" : String(countStatus("PENDING_APPROVAL"))}
          detail="Current claim status"
          icon="clock"
          tone="amber"
        />
        <SummaryCard
          label="Needs clarification"
          value={loading ? "—" : String(countStatus("NEEDS_CLARIFICATION"))}
          detail="Check the claim details"
          icon="shield"
          tone="rose"
        />
      </div>

      <div className="dashboard-grid">
        <Panel
          title="Recent claims"
          subtitle="Latest claims returned by the employee API."
          action={
            <button className="text-button" onClick={() => onRefresh()}>
              Refresh list <Icon name="arrow" size={14} />
            </button>
          }
          className="recent-panel"
        >
          {loading ? (
            <LoadingState label="Loading your claims…" />
          ) : error ? (
            <EmptyState
              title="Claims unavailable"
              description="The API did not return claim data. Refresh after the backend identity and database are available."
            />
          ) : recentClaims.length === 0 ? (
            <EmptyState
              title="No claims to show"
              description="Create a draft claim to begin. No sample transactions are displayed."
              action={<Button onClick={onCreate}>Create a claim</Button>}
            />
          ) : (
            <div className="recent-list">
              {recentClaims.map((claim) => (
                <button
                  className="recent-item"
                  key={claim.id}
                  onClick={() => onOpenClaim(claim)}
                >
                  <span className="recent-icon">
                    <Icon name="claims" size={17} />
                  </span>
                  <span className="recent-info">
                    <strong>{claim.claim_number}</strong>
                    <small>
                      {claim.funding_type.replaceAll("_", " ")} · {claim.currency} ·{" "}
                      {formatDate(claim.created_at)}
                    </small>
                  </span>
                  <StatusBadge status={claim.status} />
                  <Icon name="chevron" size={17} className="recent-chevron" />
                </button>
              ))}
            </div>
          )}
          <p className="panel-footnote">
            The list endpoint does not include expense totals. Open a claim to calculate its
            total from the returned expense lines.
          </p>
        </Panel>

        <Panel
          title="How the workflow works"
          subtitle="A transparent path from draft to human review."
          className="workflow-panel"
        >
          <ol className="workflow-list">
            <WorkflowStep number="01" title="Create a draft" text="Add claim details and expense lines." tone="blue" />
            <WorkflowStep number="02" title="Attach a receipt" text="Files are stored with manual review fallback." tone="violet" />
            <WorkflowStep number="03" title="Review policy evidence" text="Fictional demo policy with cited passages." tone="amber" />
            <WorkflowStep number="04" title="Human decision" text="Manager review is separate from verification." tone="green" />
          </ol>
          <div className="workflow-foot">
            <Icon name="shield" size={16} />
            <span>AI does not approve or reject claims.</span>
          </div>
        </Panel>
      </div>
    </>
  );
}

function SummaryCard({
  label,
  value,
  detail,
  icon,
  tone,
}: {
  label: string;
  value: string;
  detail: string;
  icon: "claims" | "file" | "clock" | "shield";
  tone: string;
}) {
  return (
    <article className="summary-card">
      <div className={`summary-icon summary-icon-${tone}`}>
        <Icon name={icon} size={19} />
      </div>
      <div className="summary-label">{label}</div>
      <div className="summary-value">{value}</div>
      <div className="summary-detail">{detail}</div>
    </article>
  );
}

function WorkflowStep({
  number,
  title,
  text,
  tone,
}: {
  number: string;
  title: string;
  text: string;
  tone: string;
}) {
  return (
    <li className="workflow-step">
      <span className={`workflow-number workflow-number-${tone}`}>{number}</span>
      <div>
        <strong>{title}</strong>
        <p>{text}</p>
      </div>
    </li>
  );
}
