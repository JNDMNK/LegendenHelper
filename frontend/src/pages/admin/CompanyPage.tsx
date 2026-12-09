import { FormEvent, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ExportCompanySection } from "../../components/Backup";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, Company, errorMessage } from "../../api";
import { useAuth } from "../../auth";
import { useCompanyContext } from "../../companyContext";
import { ErrorBox, Field, FormGrid, SuccessBox } from "../../components/Form";
import { ImportSettingsSection } from "./ImportSettingsSection";
import { ProtocolLimitsSection } from "./ProtocolLimitsSection";
import { RemindersSection } from "./RemindersSection";

type Values = Pick<Company, "name" | "street" | "zip_code" | "city" | "phone" | "fax" | "email" | "website">;

function LogoSection({ company }: { company: Company }) {
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [version, setVersion] = useState(Date.now());
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function upload(file: File) {
    setError(null);
    setBusy(true);
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api(`/api/companies/${company.id}/logo`, { method: "POST", body: fd });
      await qc.invalidateQueries({ queryKey: ["company", company.id] });
      setVersion(Date.now());
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <section className="panel">
      <h2>Firmenlogo</h2>
      <p className="muted small">Erscheint im Kopf von Legende und Messprotokoll. PNG, JPG oder WebP, max. 5 MB.</p>
      <ErrorBox error={error} />
      <div className="logo-row">
        <div className="logo-preview">
          {company.has_logo ? (
            <img src={`/api/companies/${company.id}/logo?v=${version}`} alt="Firmenlogo" />
          ) : (
            <span className="muted">Kein Logo</span>
          )}
        </div>
        <div className="btn-col">
          <input
            ref={input}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            hidden
            onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
          />
          <button className="btn" disabled={busy} onClick={() => input.current?.click()}>
            {busy ? "Lade hoch …" : company.has_logo ? "Logo ersetzen" : "Logo hochladen"}
          </button>
          {company.has_logo && (
            <button
              className="btn btn-ghost"
              onClick={async () => {
                await api(`/api/companies/${company.id}/logo`, { method: "DELETE" });
                await qc.invalidateQueries({ queryKey: ["company", company.id] });
              }}
            >
              Entfernen
            </button>
          )}
        </div>
      </div>
    </section>
  );
}

export default function CompanyPage() {
  const { user } = useAuth();
  const { companyId } = useCompanyContext();
  const qc = useQueryClient();
  const { data: c } = useQuery({
    queryKey: ["company", companyId],
    queryFn: () => api<Company>(`/api/companies/${companyId}`),
    enabled: !!companyId,
  });
  const [v, setV] = useState<Values | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (c) setV({ name: c.name, street: c.street, zip_code: c.zip_code, city: c.city, phone: c.phone, fax: c.fax, email: c.email, website: c.website });
  }, [c]);

  if (user?.is_superadmin && !companyId)
    return (
      <div className="empty">
        Bitte zuerst unter <Link to="/verwaltung/firmen">Firmen</Link> eine Firma wählen.
      </div>
    );
  if (!c || !v) return <p>Lade …</p>;
  const set = (k: keyof Values) => (e: { target: { value: string } }) => {
    setSaved(false);
    setV({ ...v, [k]: e.target.value });
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api(`/api/companies/${c!.id}`, { method: "PATCH", body: v });
      await qc.invalidateQueries({ queryKey: ["company", c!.id] });
      await qc.invalidateQueries({ queryKey: ["me"] });
      setSaved(true);
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <div>
      <div className="page-head">
        <h1>Firmendaten</h1>
      </div>
      <section className="panel">
        <p className="muted small">Diese Angaben erscheinen als Auftragnehmer im Messprotokoll.</p>
        <form onSubmit={submit}>
          <ErrorBox error={error} />
          {saved && <SuccessBox>Gespeichert.</SuccessBox>}
          <FormGrid>
            <Field label="Firmenname" required value={v.name} onChange={set("name")} />
            <Field label="Straße" value={v.street} onChange={set("street")} />
            <Field label="PLZ" value={v.zip_code} onChange={set("zip_code")} inputMode="numeric" />
            <Field label="Ort" value={v.city} onChange={set("city")} />
            <Field label="Telefon" type="tel" value={v.phone} onChange={set("phone")} />
            <Field label="Fax" type="tel" value={v.fax} onChange={set("fax")} />
            <Field label="E-Mail" type="email" value={v.email} onChange={set("email")} />
            <Field label="Webseite" value={v.website} onChange={set("website")} />
          </FormGrid>
          <button className="btn btn-primary">Speichern</button>
        </form>
      </section>
      <LogoSection company={c} />
      <ImportSettingsSection companyId={c.id} />
      <ProtocolLimitsSection companyId={c.id} />
      <RemindersSection companyId={c.id} />
      <ExportCompanySection companyId={c.id} />
    </div>
  );
}
