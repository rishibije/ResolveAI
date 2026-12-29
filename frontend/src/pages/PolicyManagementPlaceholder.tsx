import { Panel, SectionHeading } from "../components/Common";
import { Icon } from "../components/Icon";

export function PolicyManagementPlaceholder() {
  return (
    <>
      <SectionHeading
        eyebrow="Administrator"
        title="Policy management"
        description="Policy upload and version management are reserved for a future phase."
      />
      <Panel title="Not available yet">
        <div className="role-dashboard-action">
          <div className="role-dashboard-icon">
            <Icon name="policy" size={21} />
          </div>
          <div>
            <strong>No policy-management API is implemented</strong>
            <p>
              This placeholder cannot upload, change, or publish policy documents.
              The current policy assistant uses fictional demonstration data.
            </p>
          </div>
        </div>
      </Panel>
    </>
  );
}
