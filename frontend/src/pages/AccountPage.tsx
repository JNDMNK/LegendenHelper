import { FormEvent, useEffect, useState } from "react";
import { api, ApiError, ROLE_LABELS } from "../api";
import { useAuth } from "../auth";
import { ErrorBox, Field, SuccessBox } from "../components/Form";
import { ThemeSelect } from "../components/ThemeToggle";
import CopyLink from "../components/CopyLink";

function PasswordSection() {
  const [current, setCurrent] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setMsg(null);
    if (pw !== pw2) return setError("Die Passwörter stimmen nicht überein.");
    try {
      await api("/api/auth/password/change", { method: "POST", body: { current_password: current, new_password: pw } });
      setMsg("Passwort geändert. Andere Geräte wurden abgemeldet.");
      setCurrent("");
      setPw("");
      setPw2("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Fehler");
    }
  }

  return (
    <section className="panel">
      <h2>Passwort ändern</h2>
      <form onSubmit={submit} className="form-narrow">
        <ErrorBox error={error} />
        {msg && <SuccessBox>{msg}</SuccessBox>}
        <Field label="Aktuelles Passwort" type="password" autoComplete="current-password" required value={current}
               onChange={(e) => setCurrent(e.target.value)} />
        <Field label="Neues Passwort" type="password" autoComplete="new-password" required value={pw}
               onChange={(e) => setPw(e.target.value)}
               hint="Mind. 10 Zeichen, Groß- und Kleinbuchstaben und eine Ziffer." />
        <Field label="Neues Passwort wiederholen" type="password" autoComplete="new-password" required value={pw2}
               onChange={(e) => setPw2(e.target.value)} />
        <button className="btn btn-primary">Passwort ändern</button>
      </form>
    </section>
  );
}

function MfaSection() {
  const { user, refresh } = useAuth();
  const [setup, setSetup] = useState<{ secret: string; qr_svg: string } | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setError(null);
    try {
      setSetup(await api("/api/auth/mfa/setup", { method: "POST" }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Fehler");
    }
  }

  async function confirm(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api(user?.totp_enabled ? "/api/auth/mfa/disable" : "/api/auth/mfa/enable", {
        method: "POST",
        body: { code },
      });
      setSetup(null);
      setCode("");
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Fehler");
    }
  }

  return (
    <section className="panel">
      <h2>Zwei-Faktor-Anmeldung (2FA)</h2>
      <ErrorBox error={error} />
      {user?.totp_enabled ? (
        <form onSubmit={confirm} className="form-narrow">
          <p>
            <span className="status status-abgeschlossen">Aktiv</span> Zum Deaktivieren einen aktuellen Code eingeben.
          </p>
          <Field label="Code" inputMode="numeric" required value={code} onChange={(e) => setCode(e.target.value)} />
          <button className="btn btn-danger">2FA deaktivieren</button>
        </form>
      ) : setup ? (
        <form onSubmit={confirm} className="form-narrow">
          <p>QR-Code mit einer Authenticator-App (z. B. Google Authenticator, Aegis, 1Password) scannen:</p>
          <div className="qr" dangerouslySetInnerHTML={{ __html: setup.qr_svg }} />
          <p className="small muted">
            Manuelle Eingabe: <code>{setup.secret}</code>
          </p>
          <Field label="Code aus der App" inputMode="numeric" required value={code}
                 onChange={(e) => setCode(e.target.value)} autoFocus />
          <button className="btn btn-primary">2FA aktivieren</button>
        </form>
      ) : (
        <>
          <p>Schützt dein Konto zusätzlich mit einem Einmalcode aus einer Authenticator-App.</p>
          <button className="btn" onClick={start}>
            2FA einrichten
          </button>
        </>
      )}
    </section>
  );
}

export default function AccountPage() {
  const { user } = useAuth();
  return (
    <div>
      <div className="page-head">
        <h1>Mein Konto</h1>
      </div>
      <section className="panel">
        <dl className="kv">
          <dt>Name</dt>
          <dd>{user?.name || "—"}</dd>
          <dt>E-Mail</dt>
          <dd>{user?.email}</dd>
          <dt>Rolle</dt>
          <dd>{user?.is_superadmin ? "Superadmin" : ROLE_LABELS[user?.role ?? ""]}</dd>
          <dt>Firma</dt>
          <dd>{user?.company_name ?? "—"}</dd>
        </dl>
      </section>
      <section className="panel">
        <h2>Darstellung</h2>
        <p className="muted small">Helle oder dunkle Ansicht für dieses Gerät. „Wie System“ folgt der Einstellung des
          Betriebssystems. Auch über ☾/☀ oben rechts umschaltbar.</p>
        <ThemeSelect />
      </section>
      {user?.company_id && <CalendarSection />}
      <PasswordSection />
      <MfaSection />
    </div>
  );
}

/** Kalender-Abo: persönlicher Link mit den fälligen Prüfterminen (ICS). */
function CalendarSection() {
  const [active, setActive] = useState<boolean | null>(null);
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<{ active: boolean }>("/api/account/calendar").then((r) => setActive(r.active), () => setActive(false));
  }, []);
  const run = async (method: "POST" | "DELETE") => {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ active: boolean; url?: string }>("/api/account/calendar", { method });
      setActive(r.active);
      setUrl(r.url ?? null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Fehler");
    } finally {
      setBusy(false);
    }
  };
  const webcal = url?.replace(/^https?:/, "webcal:");
  return (
    <section className="panel">
      <h2>Prüftermine im Kalender</h2>
      <p className="muted small">
        Fällige Wiederholungsprüfungen deiner Projekte als Kalender-Abo (Outlook, Google Kalender, iPhone). Jede
        Verteilung erscheint als ganztägiger Termin am Ersten des Fälligkeitsmonats. Der Kalender aktualisiert sich
        automatisch (je nach Kalender-App alle paar Stunden bis einmal täglich).
      </p>
      <ErrorBox error={error} />
      {url ? (
        <>
          <CopyLink link={url} label="Dein persönlicher Abo-Link – nur jetzt sichtbar, bitte gleich übernehmen:" />
          <div className="btn-row">
            <a className="btn btn-primary" href={webcal}>Im Kalender abonnieren</a>
          </div>
          <p className="muted small">
            Google Kalender: „Weitere Kalender → Per URL“ und den Link einfügen. Outlook: „Kalender hinzufügen → Aus dem
            Internet abonnieren“. iPhone: „Im Kalender abonnieren“ antippen. Wer den Link kennt, sieht die Termine – nicht
            weitergeben.
          </p>
        </>
      ) : (
        <p className="small">{active === null ? "Lade …" : active ? "Ein Abo-Link ist aktiv." : "Kein Abo-Link aktiv."}</p>
      )}
      <div className="btn-row">
        <button className={url ? "btn" : "btn btn-primary"} disabled={busy || active === null} onClick={() => void run("POST")}>
          {active ? "Neuen Link erzeugen" : "Abo-Link erzeugen"}
        </button>
        {active && (
          <button className="btn btn-danger-outline" disabled={busy} onClick={() => void run("DELETE")}>
            Abo beenden
          </button>
        )}
      </div>
      {active && !url && (
        <p className="muted small">Ein neuer Link macht den bisherigen ungültig (z. B. wenn er versehentlich weitergegeben wurde).</p>
      )}
    </section>
  );
}
