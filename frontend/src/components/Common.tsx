import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export function Button({
  variant = "primary",
  className = "",
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "quiet" | "danger";
}) {
  return (
    <button
      className={`button button-${variant} ${className}`.trim()}
      {...props}
    >
      {children}
    </button>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();
  const tone =
    normalized.includes("pass") ||
    normalized === "approved" ||
    normalized === "resolved"
      ? "success"
      : normalized.includes("fail") ||
          normalized === "rejected" ||
          normalized === "critical"
        ? "danger"
        : normalized.includes("review") ||
            normalized.includes("clarification") ||
            normalized.includes("pending") ||
            normalized.includes("warning")
          ? "warning"
          : "neutral";

  return (
    <span className={`status-badge status-${tone}`}>
      <span className="status-dot" />
      {status.replaceAll("_", " ")}
    </span>
  );
}

export function SectionHeading({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="section-heading">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {description && <p className="section-description">{description}</p>}
      </div>
      {action && <div className="heading-actions">{action}</div>}
    </div>
  );
}

export function Panel({
  title,
  subtitle,
  action,
  children,
  className = "",
}: {
  title?: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`.trim()}>
      {(title || subtitle || action) && (
        <header className="panel-header">
          <div>
            {title && <h2>{title}</h2>}
            {subtitle && <p>{subtitle}</p>}
          </div>
          {action && <div className="panel-action">{action}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function EmptyState({
  icon = "claims",
  title,
  description,
  action,
}: {
  icon?: IconName;
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <div className="empty-icon">
        <Icon name={icon} size={22} />
      </div>
      <h3>{title}</h3>
      <p>{description}</p>
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

export function LoadingState({ label = "Loading..." }: { label?: string }) {
  return (
    <div className="loading-state" role="status">
      <span className="spinner" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorMessage({
  title = "We couldn't complete that request",
  message,
  action,
}: {
  title?: string;
  message: string;
  action?: ReactNode;
}) {
  return (
    <div className="error-message" role="alert">
      <div className="error-icon">
        <Icon name="shield" size={18} />
      </div>
      <div className="error-copy">
        <strong>{title}</strong>
        <p>{message}</p>
        {action && <div className="error-action">{action}</div>}
      </div>
    </div>
  );
}

export function DemoNotice({ compact = false }: { compact?: boolean }) {
  return (
    <div className={`demo-notice ${compact ? "demo-notice-compact" : ""}`}>
      <span className="demo-notice-icon">
        <Icon name="shield" size={17} />
      </span>
      <div>
        <strong>Demonstration policy — fictional and not approved</strong>
        {!compact && (
          <p>
            Policy retrieval and compliance checks use fictional sample data.
            Results are not real-company policy decisions or human approvals.
          </p>
        )}
      </div>
    </div>
  );
}
