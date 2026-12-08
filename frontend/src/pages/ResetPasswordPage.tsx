import { FormEvent, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api";
import { ErrorBox, Field, SuccessBox } from "../components/Form";

export default function ResetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (pw !== pw2) return setError("Die Passwörter stimmen nicht überein.");
    try {
      await api("/api/auth/password/reset", { method: "POST", body: { token, new_password: pw } });
      setDone(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Fehler");
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-card">
        <h1>Neues Passwort vergeben</h1>
        {done ? (
          <SuccessBox>
            Passwort gespeichert. <Link to="/login">Jetzt anmelden</Link>
          </SuccessBox>
        ) : !token ? (
          <ErrorBox error="Der Link ist unvollständig." />
        ) : (
          <form onSubmit={submit}>
            <ErrorBox error={error} />
            <Field label="Neues Passwort" type="password" autoComplete="new-password" required value={pw}
                   onChange={(e) => setPw(e.target.value)}
                   hint="Mind. 10 Zeichen, Groß- und Kleinbuchstaben und eine Ziffer." />
            <Field label="Passwort wiederholen" type="password" autoComplete="new-password" required value={pw2}
                   onChange={(e) => setPw2(e.target.value)} />
            <button className="btn btn-primary btn-block">Speichern</button>
          </form>
        )}
      </div>
    </div>
  );
}
