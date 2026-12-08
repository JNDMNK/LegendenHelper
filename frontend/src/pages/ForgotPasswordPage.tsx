import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { ErrorBox, Field, SuccessBox } from "../components/Form";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const r = await api<{ message: string }>("/api/auth/password/forgot", { method: "POST", body: { email } });
      setDone(r.message);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Fehler");
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <h1>Passwort vergessen</h1>
        {done ? (
          <SuccessBox>{done}</SuccessBox>
        ) : (
          <form onSubmit={submit}>
            <p>Gib deine E-Mail-Adresse ein. Du erhältst einen Link zum Zurücksetzen.</p>
            <ErrorBox error={error} />
            <Field label="E-Mail" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
            <button className="btn btn-primary btn-block">Link anfordern</button>
          </form>
        )}
        <p className="auth-links">
          <Link to="/login">Zur Anmeldung</Link>
        </p>
        <p className="muted small">Ist kein E-Mail-Versand eingerichtet, kann dein Firmen-Admin einen Link erzeugen.</p>
      </div>
    </div>
  );
}
