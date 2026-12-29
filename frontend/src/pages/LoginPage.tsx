import { useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthContext";
import { Button, ErrorMessage } from "../components/Common";
import { Icon } from "../components/Icon";
import { ApiError } from "../lib/api";

export function LoginPage() {
  const { isBusy, login, notice } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isBusy) {
      return;
    }
    setError("");
    try {
      await login(email.trim(), password);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "Sign-in could not be completed.",
      );
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="login-title">
        <div className="auth-brand">
          <div className="brand-mark">R</div>
          <div>
            <strong>ResolveAI</strong>
            <span>Expense workspace</span>
          </div>
        </div>
        <div className="auth-heading">
          <div className="eyebrow">Secure access</div>
          <h1 id="login-title">Sign in</h1>
          <p>Use your ResolveAI account to continue.</p>
        </div>
        {notice && <p className="auth-notice" role="status">{notice}</p>}
        {error && <ErrorMessage title="Sign-in failed" message={error} />}
        <form className="auth-form" onSubmit={(event) => void submit(event)}>
          <label htmlFor="login-email">Email</label>
          <input
            id="login-email"
            type="email"
            autoComplete="username"
            maxLength={255}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
          <label htmlFor="login-password">Password</label>
          <input
            id="login-password"
            type="password"
            autoComplete="current-password"
            maxLength={256}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
          <Button type="submit" disabled={isBusy}>
            <Icon name="lock" size={16} />
            {isBusy ? "Signing in…" : "Sign in"}
          </Button>
        </form>
        <p className="auth-footnote">
          Access and role permissions are verified by the backend.
        </p>
      </section>
    </main>
  );
}
