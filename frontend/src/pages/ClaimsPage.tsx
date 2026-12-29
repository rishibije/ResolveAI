import type { ExpenseClaim } from "../types";
import { formatDate } from "../lib/format";
import { Button, EmptyState, ErrorMessage, LoadingState, SectionHeading, StatusBadge } from "../components/Common";
import { Icon } from "../components/Icon";

interface ClaimsPageProps {
  claims: ExpenseClaim[];
  loading: boolean;
  error: string;
  onRefresh: () => void;
  onCreate: () => void;
  onOpenClaim: (claim: ExpenseClaim) => void;
}

export function ClaimsPage({
  claims,
  loading,
  error,
  onRefresh,
  onCreate,
  onOpenClaim,
}: ClaimsPageProps) {
  return (
    <>
      <SectionHeading
        eyebrow="Employee workspace"
        title="My expense claims"
        description="Your claim list is loaded directly from the FastAPI employee endpoint."
        action={
          <>
            <Button variant="secondary" onClick={onRefresh} disabled={loading}>
              <Icon name="refresh" size={16} />
              Refresh
            </Button>
            <Button onClick={onCreate}>
              <Icon name="create" size={16} />
              Create claim
            </Button>
          </>
        }
      />

      {error && <ErrorMessage title="Claims unavailable" message={error} />}

      <section className="panel table-panel">
        <div className="table-toolbar">
          <div>
            <strong>Claim records</strong>
            <span>{loading ? "Loading…" : `${claims.length} returned`}</span>
          </div>
          <span className="table-toolbar-note">Maximum 100 records per request</span>
        </div>
        {loading ? (
          <LoadingState label="Loading your claims…" />
        ) : error ? (
          <EmptyState
            title="Claim list unavailable"
            description="The API did not return claim data. Check the backend connection and configured development identity."
          />
        ) : claims.length === 0 ? (
          <EmptyState
            title="No expense claims yet"
            description="Create a draft claim to start organizing an expense. The table will show only records returned by your API."
            action={<Button onClick={onCreate}>Create a claim</Button>}
          />
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Claim</th>
                  <th>Funding</th>
                  <th>Currency</th>
                  <th>Created</th>
                  <th>Submitted</th>
                  <th>Status</th>
                  <th className="table-action-head">Details</th>
                </tr>
              </thead>
              <tbody>
                {claims.map((claim) => (
                  <tr key={claim.id}>
                    <td>
                      <div className="claim-cell">
                        <span className="claim-cell-icon"><Icon name="claims" size={15} /></span>
                        <div>
                          <strong>{claim.claim_number}</strong>
                          <small>{claim.event_id ? `Event ${claim.event_id.slice(0, 8)}…` : "No event linked"}</small>
                        </div>
                      </div>
                    </td>
                    <td>{claim.funding_type.replaceAll("_", " ")}</td>
                    <td><span className="currency-label">{claim.currency}</span></td>
                    <td>{formatDate(claim.created_at)}</td>
                    <td>{formatDate(claim.submitted_at)}</td>
                    <td><StatusBadge status={claim.status} /></td>
                    <td className="table-action-cell">
                      <button
                        className="icon-button table-open-button"
                        aria-label={`View ${claim.claim_number}`}
                        onClick={() => onOpenClaim(claim)}
                      >
                        <Icon name="chevron" size={18} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="table-footnote">
          Claim list responses do not include expense totals. Open a claim to view the
          expense lines and calculate the total using its currency.
        </div>
      </section>
    </>
  );
}
