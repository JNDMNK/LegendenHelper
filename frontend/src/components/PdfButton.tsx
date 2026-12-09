/** Öffnet einen PDF-Export in neuem Tab; speichert vorher offene Änderungen. */
export function PdfButton({ href, flush, label = "PDF", shortLabel, className = "btn" }: {
  href: string;
  /** kürzere Beschriftung fürs Handy */
  shortLabel?: string;
  flush?: () => Promise<unknown>;
  label?: string;
  className?: string;
}) {
  const open = async (e: React.MouseEvent) => {
    if (!flush) return; // normaler Link
    e.preventDefault();
    // Tab sofort öffnen (sonst blockiert der Popup-Blocker), Ziel nach dem Speichern setzen
    const w = window.open("about:blank", "_blank");
    try {
      await flush();
    } finally {
      if (w) w.location.href = href;
      else window.location.href = href;
    }
  };
  return (
    <span className="btn-group">
      <a className={className} href={href} target="_blank" rel="noopener" onClick={(e) => void open(e)}>
        {shortLabel ? (
          <>
            <span className="hide-mobile">{label}</span>
            <span className="only-mobile">{shortLabel}</span>
          </>
        ) : (
          label
        )}
      </a>
      <a className={className} href={`${href}${href.includes("?") ? "&" : "?"}download=true`} title="PDF herunterladen" aria-label="PDF herunterladen"
        onClick={(e) => {
          if (!flush) return;
          e.preventDefault();
          void flush().finally(() => (window.location.href = `${href}${href.includes("?") ? "&" : "?"}download=true`));
        }}>
        ⤓
      </a>
    </span>
  );
}
