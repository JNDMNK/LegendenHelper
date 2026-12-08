import { useEffect, useRef, useState } from "react";
import Modal from "../components/Modal";
import { ErrorBox, Field } from "../components/Form";

const W = 600;
const H = 200;

/** Unterschrift mit Finger, Stift oder Maus. Liefert ein PNG (transparent). */
export function SignatureModal({
  title,
  initialName,
  onClose,
  onSave,
}: {
  title: string;
  initialName: string;
  onClose: () => void;
  onSave: (v: { name: string; place: string; date: string; image: string }) => Promise<void>;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const last = useRef<{ x: number; y: number } | null>(null);
  const [empty, setEmpty] = useState(true);
  const [name, setName] = useState(initialName);
  const [place, setPlace] = useState("");
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx) return;
    ctx.lineWidth = 2.5;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "#0b2a6f";
  }, []);

  function pos(e: React.PointerEvent<HTMLCanvasElement>) {
    const r = e.currentTarget.getBoundingClientRect();
    return { x: ((e.clientX - r.left) / r.width) * W, y: ((e.clientY - r.top) / r.height) * H };
  }

  function down(e: React.PointerEvent<HTMLCanvasElement>) {
    e.currentTarget.setPointerCapture(e.pointerId);
    drawing.current = true;
    last.current = pos(e);
    const ctx = canvas.current!.getContext("2d")!;
    ctx.beginPath();
    ctx.arc(last.current.x, last.current.y, 1.2, 0, Math.PI * 2);
    ctx.fillStyle = "#0b2a6f";
    ctx.fill();
    setEmpty(false);
  }

  function move(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!drawing.current || !last.current) return;
    const p = pos(e);
    const ctx = canvas.current!.getContext("2d")!;
    ctx.beginPath();
    ctx.moveTo(last.current.x, last.current.y);
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
    last.current = p;
  }

  function up() {
    drawing.current = false;
    last.current = null;
  }

  function clear() {
    canvas.current!.getContext("2d")!.clearRect(0, 0, W, H);
    setEmpty(true);
  }

  async function save() {
    if (empty) return setError("Bitte im Feld unterschreiben.");
    if (!name.trim()) return setError("Bitte den Namen angeben.");
    setBusy(true);
    setError(null);
    try {
      await onSave({ name: name.trim(), place: place.trim(), date, image: canvas.current!.toDataURL("image/png") });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Fehler");
      setBusy(false);
    }
  }

  return (
    <Modal
      title={title}
      onClose={onClose}
      wide
      footer={
        <>
          <button className="btn" onClick={onClose}>
            Abbrechen
          </button>
          <button className="btn btn-primary" disabled={busy} onClick={save}>
            Unterschrift speichern
          </button>
        </>
      }
    >
      <ErrorBox error={error} />
      <div className="form-grid">
        <Field label="Name" value={name} onChange={(e) => setName(e.target.value)} required />
        <Field label="Ort" value={place} onChange={(e) => setPlace(e.target.value)} />
        <Field label="Datum" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
      </div>
      <div className="sig-wrap">
        <canvas
          ref={canvas}
          width={W}
          height={H}
          className="sig-canvas"
          aria-label="Unterschriftsfeld"
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={up}
          onPointerCancel={up}
        />
        <span className="sig-line">Unterschrift</span>
      </div>
      <button className="btn btn-sm btn-ghost" onClick={clear}>
        Feld leeren
      </button>
    </Modal>
  );
}
