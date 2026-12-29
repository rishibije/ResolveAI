import { Button, Panel, SectionHeading } from "../components/Common";
import { Icon } from "../components/Icon";
import type { AppPage, UserRole } from "../types";

export function RoleDashboardPage({
  role,
  onNavigate,
}: {
  role: Exclude<UserRole, "EMPLOYEE">;
  onNavigate: (page: AppPage) => void;
}) {
  const isManager = role === "MANAGER";
  return (
    <>
      <SectionHeading
        eyebrow={`${role} workspace`}
        title={isManager ? "Review workspace" : "Administration workspace"}
        description={
          isManager
            ? "Inspect assigned claims and make human review decisions."
            : "Manage ResolveAI accounts and prepare for future policy administration."
        }
      />
      <Panel
        title={isManager ? "Manager review" : "User access"}
        subtitle={
          isManager
            ? "Only claims assigned to your authenticated manager account are shown."
            : "Create and maintain employee, manager, and administrator accounts."
        }
      >
        <div className="role-dashboard-action">
          <div className="role-dashboard-icon">
            <Icon name={isManager ? "manager" : "users"} size={21} />
          </div>
          <div>
            <strong>{isManager ? "Assigned approval queue" : "Account directory"}</strong>
            <p>
              {isManager
                ? "Compliance results are evidence; only you can record the human decision."
                : "Role checks are enforced by the API, not by navigation visibility."}
            </p>
          </div>
          <Button
            onClick={() => onNavigate(isManager ? "manager" : "users")}
          >
            {isManager ? "Open reviews" : "Manage users"}
            <Icon name="arrow" size={15} />
          </Button>
        </div>
      </Panel>
      {isManager && (
        <Panel
          title="Policy evidence"
          subtitle="The assistant returns citations from fictional demonstration policy data."
        >
          <div className="role-dashboard-action">
            <div className="role-dashboard-icon">
              <Icon name="policy" size={21} />
            </div>
            <div>
              <strong>Policy assistant</strong>
              <p>Retrieval evidence does not approve or reject a claim.</p>
            </div>
            <Button variant="secondary" onClick={() => onNavigate("policy")}>
              Ask a question
              <Icon name="arrow" size={15} />
            </Button>
          </div>
        </Panel>
      )}
    </>
  );
}
