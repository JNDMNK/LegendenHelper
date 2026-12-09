import { FormEvent, useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../../api";
import { parseAddresses } from "../../components/MailButton";
import { ErrorBox, Field, FormGrid, SuccessBox } from "../../components/Form";

interface Reminders {
  interval_months: number;
  enabled: boolean;
  recipients: string[];
  lead_months: number;
  mail_enabled: boolean;
  last_sent: string;
}

/** Prüffristen: Vorgabe für den nächsten Prüftermin und monatliche E-Mail-Erinnerung. */
export function RemindersSection({ companyId }: { companyId: string }) {
  const qc = useQueryClient();
  const key = ["reminders", companyId];
  const q = useQuery({ queryKey: key, queryFn: () => api<Reminders>(`/api/companies/${companyId}/reminders`) });
  const [interval, setIntervalMonths] = useState(48);
  const [lead, setLead] = useState(1);
  const [enabled, setEnabled] = useState(false);
  const [recipients, setRecipients] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!q.data) return;
    setIntervalMonths(q.data.interval_months);
    setLead(q.data.lead_months);
    setEnabled(q.data.enabled);
    setRecipients(q.data.recipients.join(", "));
  }, [q.data]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSaved(false);
    const { ok, bad } = parseAddresses(recipients);
    if (bad.length) return setError(`Ungültige Adresse: ${bad.join(", ")}`);
    if (enabled && !ok.length) return setError("Für die Erinnerung mindestens einen Empfänger angeben.");
    setBusy(true);
    try {
      const res = await api<Reminders>(`/api/companies/${companyId}/reminders`, {
        method: "PUT",
        body: { interval_months: interval, lead_months: lead, enabled, recipients: ok },
      });
      qc.setQueryData(key, res);
      setSaved(true);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  if (!q.data) return q.error ? <ErrorBox error={errorMessage(q.error)} /> : null;
  return (
    <section className="panel">
      <h2>Prüffristen</h2>
      <p className="muted small">
        Der nächste Prüftermin (Monat/Jahr) wird in neuen Prüfprotokollen mit diesem Abstand vorbelegt und kann je Protokoll
        angepasst werden. Maßgeblich ist der Termin im zuletzt abgeschlossenen Protokoll einer Verteilung.
      </p>
      <form onSubmit={submit}>
        <ErrorBox error={error} />
        {saved && <SuccessBox>Gespeichert.</SuccessBox>}
        <FormGrid>
          <Field label="Prüfintervall (Monate)" type="number" min={1} max={240} value={interval}
            onChange={(e) => setIntervalMonths(Number(e.target.value) || 1)}
            hint="z. B. 48 = 4 Jahre (Wohngebäude), 12 = jährlich (gewerblich, je nach Gefährdungsbeurteilung)" />
        </FormGrid>
        <h3 className="form-section">E-Mail-Erinnerung</h3>
        {!q.data.mail_enabled && (
          <p className="err-text small">Der E-Mail-Versand ist auf dem Server nicht eingerichtet (SMTP).</p>
        )}
        <label className="lg-check">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          Einmal im Monat eine Liste der fälligen und überfälligen Prüfungen senden
        </label>
        <FormGrid>
          <Field label="Empfänger" value={recipients} onChange={(e) => setRecipients(e.target.value)} inputMode="email"
            placeholder="buero@firma.de" hint="Mehrere Adressen mit Komma trennen (max. 10)" />
          <Field label="Vorlauf (Monate)" type="number" min={0} max={12} value={lead}
            onChange={(e) => setLead(Math.max(0, Number(e.target.value) || 0))}
            hint="Prüfungen, die in so vielen Monaten fällig werden, sind bereits enthalten." />
        </FormGrid>
        {q.data.last_sent && <p className="muted small">Zuletzt gesendet für {q.data.last_sent}.</p>}
        <div className="btn-row">
          <button className="btn btn-primary" disabled={busy}>Speichern</button>
        </div>
      </form>
    </section>
  );
}
