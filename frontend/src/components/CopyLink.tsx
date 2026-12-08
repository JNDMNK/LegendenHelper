import { useState } from "react";

export default function CopyLink({ link, label }: { link: string; label?: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="copy-link">
      {label && <p>{label}</p>}
      <div className="copy-row">
        <input readOnly value={link} onFocus={(e) => e.target.select()} />
        <button
          type="button"
          className="btn"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(link);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            } catch {
              /* Zwischenablage nicht verfügbar (z. B. ohne HTTPS) */
            }
          }}
        >
          {copied ? "Kopiert ✓" : "Kopieren"}
        </button>
      </div>
    </div>
  );
}
