import { FormEvent, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import { ErrorBox, Field } from "../components/Form";

export default function LoginPage() {
  const { user, refresh } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(false);
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"login" | "mfa">("login");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (user) return <Navigate to={from} replace />;

  async function submitLogin(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const r = await api<{ mfa_required: boolean }>("/api/auth/login", {
        method: "POST",
        body: { email, password, remember },
      });
      if (r.mfa_required) {
        setStep("mfa");
      } else {
        await refresh();
        navigate(from, { replace: true });
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Anmeldung fehlgeschlagen.");
    } finally {
      setBusy(false);
    }
  }

  async function submitMfa(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await api("/api/auth/mfa/verify", { method: "POST", body: { code } });
      await refresh();
      navigate(from, { replace: true });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401 && err.message.startsWith("Keine ausstehende")) {
        setStep("login");
        setError("Die Anmeldung ist abgelaufen. Bitte erneut anmelden.");
      } else {
        setError(err instanceof ApiError ? err.message : "Prüfung fehlgeschlagen.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <div className="auth-brand">
          <img src="/favicon.svg" alt="" width={44} height={44} />
          <div>
            <h1>LegendenHelper</h1>
            <p>Legenden &amp; Messprotokolle für Unterverteilungen</p>
          </div>
        </div>
        {step === "login" ? (
          <form onSubmit={submitLogin}>
            <ErrorBox error={error} />
            <Field label="E-Mail" type="email" autoComplete="username" required value={email}
                   onChange={(e) => setEmail(e.target.value)} autoFocus />
            <Field label="Passwort" type="password" autoComplete="current-password" required value={password}
                   onChange={(e) => setPassword(e.target.value)} />
            <label className="checkbox">
              <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
              Angemeldet bleiben (30 Tage)
            </label>
            <button className="btn btn-primary btn-block" disabled={busy}>
              {busy ? "Anmelden …" : "Anmelden"}
            </button>
            <p className="auth-links">
              <Link to="/passwort-vergessen">Passwort vergessen?</Link>
            </p>
          </form>
        ) : (
          <form onSubmit={submitMfa}>
            <p>Bitte den 6-stelligen Code aus deiner Authenticator-App eingeben.</p>
            <ErrorBox error={error} />
            <Field label="Bestätigungscode" inputMode="numeric" pattern="[0-9]{6,8}" autoComplete="one-time-code"
                   required value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))} autoFocus />
            <button className="btn btn-primary btn-block" disabled={busy}>
              {busy ? "Prüfe …" : "Bestätigen"}
            </button>
            <p className="auth-links">
              <button type="button" className="link-btn" onClick={() => setStep("login")}>
                Zurück zur Anmeldung
              </button>
            </p>
          </form>
        )}
      </div>
    </div>
  );
}
