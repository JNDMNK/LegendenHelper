import { useEffect, useRef, useState } from "react";
import type { InspectionCtl } from "./useInspection";
import { ProtoRow, relevantCols } from "./types";
import { createRecognizer, parseVoice, speechSupported, VoiceResult } from "./voice";

const LABELS: Record<string, string> = {
  zs: "Zs", zn: "Zi", rpe: "RPE", riso_wo: "Riso", riso_w: "Riso (mit V.)", riso_u: "U Riso", rcd_ta: "tA",
  rcd_imess: "IΔ", rcd_ul: "UL",
};

/**
 * Mikrofon-Knopf: Diktat wie „F3 Zs 0,42 Riso größer 999 in Ordnung“. Ohne Stromkreis-Angabe gilt der aktuelle
 * (Schnelleingabe). „weiter“ springt zum nächsten Stromkreis.
 */
export function VoiceButton({ ctl, rows, current, onSelect, onNext }: {
  ctl: InspectionCtl;
  rows: ProtoRow[];
  current?: ProtoRow;
  onSelect?: (circuitId: string) => void;
  onNext?: () => void;
}) {
  const [listening, setListening] = useState(false);
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const rec = useRef<ReturnType<typeof createRecognizer>>(null);
  useEffect(() => () => rec.current?.stop(), []);
  if (!speechSupported()) return null;

  const apply = (res: VoiceResult) => {
    const row = res.bmk ? rows.find((r) => r.circuit.bmk === res.bmk) : current;
    if (!row || !row.circuit.id) {
      setMsg({ text: `„${res.heard}“ – Stromkreis nicht erkannt. Bitte mit BMK sprechen, z. B. „F3 Zs 0,42“.`, ok: false });
      return;
    }
    const cid = row.circuit.id;
    const allowed = new Set(relevantCols(row.circuit).map((c) => c.key));
    const set: string[] = [];
    const skipped: string[] = [];
    for (const [k, v] of Object.entries(res.values)) {
      if (!allowed.has(k)) {
        skipped.push(LABELS[k] ?? k);
        continue;
      }
      ctl.setValue(cid, k, v);
      set.push(`${LABELS[k] ?? k} ${v}`);
    }
    if (res.result) {
      ctl.setValue(cid, "result", res.result, true);
      set.push(res.result === "io" ? "i. O." : "n. i. O.");
    }
    if (res.bmk && onSelect && row !== current) onSelect(cid);
    if (!set.length && !res.next) {
      setMsg({ text: `„${res.heard}“ – kein Messwert erkannt.`, ok: false });
      return;
    }
    void ctl.flushAll();
    setMsg({
      text: `${row.circuit.bmk || row.circuit.description}: ${set.join(" · ") || "—"}${skipped.length
        ? ` (nicht zutreffend: ${skipped.join(", ")})` : ""}`,
      ok: true,
    });
    if (res.next && onNext) onNext();
  };

  const start = () => {
    if (listening) {
      rec.current?.stop();
      return;
    }
    const r = createRecognizer();
    if (!r) return;
    rec.current = r;
    r.onresult = (e) => {
      const text = Array.from(e.results).map((x) => x[0]?.transcript ?? "").join(" ");
      apply(parseVoice(text, rows.map((x) => x.circuit.bmk)));
    };
    r.onerror = (e) => {
      const m: Record<string, string> = {
        "not-allowed": "Mikrofon nicht erlaubt – bitte in den Browser-Einstellungen freigeben.",
        "no-speech": "Nichts gehört – bitte nochmal.",
        network: "Spracherkennung braucht eine Internetverbindung.",
      };
      setMsg({ text: m[e.error] ?? `Spracherkennung: ${e.error}`, ok: false });
    };
    r.onend = () => setListening(false);
    setMsg(null);
    setListening(true);
    try {
      r.start();
    } catch {
      setListening(false);
    }
  };

  return (
    <div className="voice">
      <button type="button" className={`btn voice-btn ${listening ? "on" : ""}`} onClick={start}
        aria-pressed={listening} title="Messwerte diktieren, z. B. „F3 Zs 0,42 Riso größer 999 in Ordnung“">
        🎤 {listening ? "Hört zu …" : "Diktieren"}
      </button>
      {msg && <span className={`small voice-msg ${msg.ok ? "ok-text" : "err-text"}`} aria-live="polite">{msg.text}</span>}
    </div>
  );
}
