import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button, ErrorMessage, LoadingState, Panel, SectionHeading } from "../components/Common";
import { Icon } from "../components/Icon";
import { ApiError, api } from "../lib/api";
import type { AdminUser, Department, UserRole } from "../types";

const roles: UserRole[] = ["EMPLOYEE", "MANAGER", "ADMIN"];

interface AccountForm {
  employee_code: string;
  full_name: string;
  email: string;
  department_id: string;
  manager_id: string;
  role: UserRole;
  password: string;
}

const emptyForm: AccountForm = {
  employee_code: "",
  full_name: "",
  email: "",
  department_id: "",
  manager_id: "",
  role: "EMPLOYEE",
  password: "",
};

function requestMessage(error: unknown, fallback: string): string {
  return error instanceof ApiError
    ? `${error.message} (${error.status || "network error"})`
    : fallback;
}

export function AdminUsersPage() {
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [form, setForm] = useState<AccountForm>(emptyForm);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [nextUsers, nextDepartments] = await Promise.all([
        api.listAdminUsers(),
        api.listDepartments(),
      ]);
      setUsers(nextUsers);
      setDepartments(nextDepartments);
      setForm((current) => ({
        ...current,
        department_id: current.department_id || nextDepartments[0]?.id || "",
      }));
    } catch (caught) {
      setError(requestMessage(caught, "The account directory could not be loaded."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function createAccount(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) {
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await api.createAdminUser({
        employee_code: form.employee_code.trim(),
        full_name: form.full_name.trim(),
        email: form.email.trim(),
        department_id: form.department_id,
        manager_id: form.manager_id || null,
        role: form.role,
        password: form.password,
      });
      setForm({ ...emptyForm, department_id: form.department_id });
      setNotice("The account was created.");
      await load();
    } catch (caught) {
      setError(requestMessage(caught, "The account could not be created."));
    } finally {
      setSaving(false);
    }
  }

  async function updateAccount(
    user: AdminUser,
    changes: { role?: UserRole; is_active?: boolean; manager_id?: string | null },
  ) {
    setError("");
    setNotice("");
    try {
      const updated = await api.updateAdminUser(user.id, changes);
      setUsers((current) =>
        current.map((item) => item.id === updated.id ? updated : item),
      );
      setNotice(`Updated access for ${updated.full_name}.`);
    } catch (caught) {
      setError(requestMessage(caught, "The account could not be updated."));
    }
  }

  const managers = users.filter(
    (user) => user.role === "MANAGER" && user.is_active,
  );

  return (
    <>
      <SectionHeading
        eyebrow="Administrator"
        title="User management"
        description="Create accounts and manage active status and role assignments."
        action={
          <Button variant="secondary" onClick={() => void load()} disabled={loading}>
            <Icon name="refresh" size={16} />
            Refresh
          </Button>
        }
      />
      {error && <ErrorMessage title="User management unavailable" message={error} />}
      {notice && <p className="auth-notice" role="status">{notice}</p>}

      <Panel title="Create account" subtitle="Passwords are hashed by the backend and never returned.">
        <form className="admin-user-form" onSubmit={(event) => void createAccount(event)}>
          <label>
            Employee code
            <input
              value={form.employee_code}
              onChange={(event) => setForm({ ...form, employee_code: event.target.value })}
              maxLength={50}
              required
            />
          </label>
          <label>
            Full name
            <input
              value={form.full_name}
              onChange={(event) => setForm({ ...form, full_name: event.target.value })}
              maxLength={200}
              required
            />
          </label>
          <label>
            Email
            <input
              type="email"
              autoComplete="off"
              value={form.email}
              onChange={(event) => setForm({ ...form, email: event.target.value })}
              maxLength={255}
              required
            />
          </label>
          <label>
            Department
            <select
              value={form.department_id}
              onChange={(event) => setForm({ ...form, department_id: event.target.value })}
              required
              disabled={departments.length === 0}
            >
              {departments.map((department) => (
                <option key={department.id} value={department.id}>
                  {department.name} ({department.code})
                </option>
              ))}
            </select>
          </label>
          <label>
            Manager (optional)
            <select
              value={form.manager_id}
              onChange={(event) => setForm({ ...form, manager_id: event.target.value })}
            >
              <option value="">No manager assigned</option>
              {managers.map((manager) => (
                <option key={manager.id} value={manager.id}>{manager.full_name}</option>
              ))}
            </select>
          </label>
          <label>
            Role
            <select
              value={form.role}
              onChange={(event) => setForm({ ...form, role: event.target.value as UserRole })}
            >
              {roles.map((role) => <option key={role} value={role}>{role}</option>)}
            </select>
          </label>
          <label className="admin-password-field">
            Initial password
            <input
              type="password"
              autoComplete="new-password"
              minLength={12}
              maxLength={256}
              value={form.password}
              onChange={(event) => setForm({ ...form, password: event.target.value })}
              required
            />
            <small>Use at least 12 characters. Passwords are not displayed after creation.</small>
          </label>
          <div className="admin-form-action">
            <Button type="submit" disabled={saving || departments.length === 0}>
              <Icon name="users" size={16} />
              {saving ? "Creating…" : "Create account"}
            </Button>
          </div>
        </form>
      </Panel>

      <Panel title="Accounts" subtitle="Existing FINANCE records are legacy data and cannot sign in through this application.">
        {loading ? (
          <LoadingState label="Loading accounts…" />
        ) : users.length === 0 ? (
          <p className="muted-note">No accounts were returned.</p>
        ) : (
          <div className="admin-users-list">
            {users.map((user) => (
              <article className="admin-user-row" key={user.id}>
                <div className="admin-user-identity">
                  <strong>{user.full_name}</strong>
                  <span>{user.email} · {user.employee_code}</span>
                  <small>Updated {new Date(user.updated_at).toLocaleDateString()}</small>
                </div>
                <label className="admin-role-control">
                  Role
                  <select
                    value={user.role}
                    onChange={(event) => {
                      const nextRole = event.target.value;
                      if (roles.includes(nextRole as UserRole)) {
                        void updateAccount(user, { role: nextRole as UserRole });
                      }
                    }}
                  >
                    {user.role === "FINANCE" && (
                      <option value="FINANCE" disabled>FINANCE · legacy</option>
                    )}
                    {roles.map((role) => <option key={role} value={role}>{role}</option>)}
                  </select>
                </label>
                <label className="admin-role-control">
                  Reports to
                  <select
                    value={user.manager_id ?? ""}
                    onChange={(event) => {
                      void updateAccount(user, {
                        manager_id: event.target.value || null,
                      });
                    }}
                  >
                    <option value="">No manager assigned</option>
                    {managers
                      .filter((manager) => manager.id !== user.id)
                      .map((manager) => (
                        <option key={manager.id} value={manager.id}>
                          {manager.full_name}
                        </option>
                      ))}
                    {user.manager_id &&
                      !managers.some((manager) => manager.id === user.manager_id) && (
                        <option value={user.manager_id} disabled>
                          Current manager unavailable
                        </option>
                      )}
                  </select>
                </label>
                <span className={`admin-account-status ${user.is_active ? "is-active" : ""}`}>
                  {user.is_active ? "Active" : "Inactive"}
                </span>
                <Button
                  variant="secondary"
                  onClick={() => void updateAccount(user, { is_active: !user.is_active })}
                  disabled={saving}
                >
                  {user.is_active ? "Deactivate" : "Activate"}
                </Button>
              </article>
            ))}
          </div>
        )}
      </Panel>
    </>
  );
}
