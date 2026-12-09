import { FormEvent, useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "../api";
import Modal from "./Modal";
import { ErrorBox, Field, SuccessBox, TextArea } from "./Form";

interface MailDefaults {
  enabled: boolean;
  to: string[];
  subject: string;
  message: string;
  reply_to: string;
  from_name: string;
  attachments: string[];
  legend_attachment?: string;
  closed?: boolean;
  open_only_option?: boolean;
}

interface MailResult {
  to: string[];
  cc: string[];
  attachments: string[];
}

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** „a@b.de; c@d.de, e@f.de“ → Liste; ungültige Einträge separat. */
export function parseAddresses(text: string): { ok: string[]; bad: string[] } {
  const parts = text.split(/[;,\s]+/).map((x) => x.trim()).filter(Boolean);
  return { ok: parts.filter((x) => EMAIL_RE.test(x)), bad: parts.filter((x) => !EMAIL_RE.test(x)) };
}

/** Knopf „Per E-Mail“ mit Dialog. `endpoint` liefert per GET die Vorbelegung und versendet per POST. */
export function MailButton({ endpoint, flush, className = "btn" }: {
  endpoint: string;
  flush?: () => Promise<unknown>;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className={className} type="button" onClick={() => setOpen(true)} title="PDF per E-Mail versenden"
        aria-label="Per E-Mail versenden">
        ✉<span className="hide-mobile"> Per E-Mail</span>
      </button>
      {open && <MailDialog endpoint={endpoint} flush={flush} onClose={() => setOpen(false)} />}
    </>
  );
}

function MailDialog({ endpoint, flush, onClose }: {
  endpoint: string;
  flush?: () => Promise<unknown>;
  onClose: () => void;
}) {
  const defaults = useQuery({
    queryKey: ["mail-defaults", endpoint],
    queryFn: () => api<MailDefaults>(endpoint),
    staleTime: 0,
    gcTime: 0,
  });
  const [to, setTo] = useState("");
  const [cc, setCc] = useState("");
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [copyToMe, setCopyToMe] = useState(true);
  const [attachLegend, setAttachLegend] = useState(false);
  const [openOnly, setOpenOnly] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<MailResult | null>(null);

  const d = defaults.data;
  useEffect(() => {
    if (!d) return;
    setTo(d.to.join(", "));
    setSubject(d.subject);
    setMessage(d.message);
  }, [d]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const t = parseAddresses(to);
    const c = parseAddresses(cc);
    const bad = [...t.bad, ...c.bad];
    if (bad.length) return setError(`Ungültige E-Mail-Adresse: ${bad.join(", ")}`);
    if (!t.ok.length) return setError("Bitte mindestens einen Empfänger angeben.");
    if (t.ok.length > 10 || c.ok.length > 10) return setError("Höchstens 10 Empfänger und 10 Kopie-Empfänger.");
    setBusy(true);
    try {
      if (flush) await flush(); // offene Änderungen zuerst speichern, damit das PDF aktuell ist
      const r = await api<MailResult>(endpoint, {
        method: "POST",
        body: { to: t.ok, cc: c.ok, subject, message, copy_to_me: copyToMe, attach_legend: attachLegend,
          open_only: openOnly },
      });
      setResult(r);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "E-Mail konnte nicht gesendet werden.");
    } finally {
      setBusy(false);
    }
  };

  const attachments = d ? [...d.attachments, ...(attachLegend && d.legend_attachment ? [d.legend_attachment] : [])] : [];

  if (result) {
    return (
      <Modal title="E-Mail gesendet" onClose={onClose}
        footer={<button className="btn btn-primary" onClick={onClose}>Schließen</button>}>
        <SuccessBox>
          Gesendet an {result.to.join(", ")}
          {result.cc.length > 0 && <> · Kopie an {result.cc.join(", ")}</>}
        </SuccessBox>
        <p className="muted small">Anhang: {result.attachments.join(", ")}</p>
      </Modal>
    );
  }

  return (
    <Modal
      title="Per E-Mail versenden"
      onClose={onClose}
      wide
      footer={
        <>
          <button className="btn" type="button" onClick={onClose}>Abbrechen</button>
          <button className="btn btn-primary" form="mail-form" disabled={busy || !d?.enabled}>
            {busy ? "Sendet …" : "Senden"}
          </button>
        </>
      }
    >
      {defaults.isLoading && <p className="muted">Lädt …</p>}
      <ErrorBox error={defaults.error ? (defaults.error as Error).message : null} />
      {d && (
        <form id="mail-form" className="mail-form" onSubmit={(e) => void submit(e)}>
          {!d.enabled && (
            <div className="alert alert-error">
              E-Mail-Versand ist nicht eingerichtet. Der Administrator muss in der <code>.env</code> die SMTP-Angaben
              (SMTP_HOST, SMTP_USER, SMTP_PASSWORD, SMTP_FROM) setzen und den Container neu starten.
            </div>
          )}
          {d.closed === false && (
            <div className="alert alert-info">
              Das Protokoll ist noch nicht abgeschlossen – versendet wird der aktuelle Entwurf.
            </div>
          )}
          <ErrorBox error={error} />
          <Field label="An" required value={to} onChange={(e) => setTo(e.target.value)} autoFocus={!d.to.length}
            placeholder="kunde@example.de" hint="Mehrere Adressen mit Komma trennen" inputMode="email" />
          <Field label="Kopie (CC)" value={cc} onChange={(e) => setCc(e.target.value)} inputMode="email" />
          <Field label="Betreff" required maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />
          <TextArea label="Nachricht" rows={10} maxLength={10000} value={message}
            onChange={(e) => setMessage(e.target.value)} />
          {d.open_only_option && (
            <label className="checkbox">
              <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} />
              Nur offene Mängel
            </label>
          )}
          {d.legend_attachment && (
            <label className="checkbox">
              <input type="checkbox" checked={attachLegend} onChange={(e) => setAttachLegend(e.target.checked)} />
              Legende der UV zusätzlich anhängen
            </label>
          )}
          <label className="checkbox">
            <input type="checkbox" checked={copyToMe} onChange={(e) => setCopyToMe(e.target.checked)} />
            Kopie an mich ({d.reply_to})
          </label>
          <p className="muted small mail-meta">
            📎 {attachments.join(", ")}
            <br />
            Absender: {d.from_name ? `${d.from_name} · ` : ""}Antworten gehen an {d.reply_to}
          </p>
        </form>
      )}
    </Modal>
  );
}
