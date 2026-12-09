import { Component, ErrorInfo, ReactNode } from "react";

/**
 * Fängt Abstürze der Oberfläche ab: statt einer weißen Seite erscheint ein Hinweis mit „Neu laden“.
 * `resetKey` (z. B. der Pfad) setzt den Zustand bei einem Seitenwechsel zurück.
 */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Anzeigefehler:", error, info.componentStack);
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <section className="panel" role="alert">
        <h2>Hier ist etwas schiefgelaufen</h2>
        <p>
          Die Seite konnte nicht angezeigt werden. Gespeicherte Daten sind nicht betroffen. Bitte neu laden – tritt der Fehler
          wieder auf, hilft die Meldung unten bei der Fehlersuche.
        </p>
        <div className="btn-row">
          <button className="btn btn-primary" onClick={() => window.location.reload()}>Neu laden</button>
          <button className="btn" onClick={() => this.setState({ error: null })}>Erneut versuchen</button>
        </div>
        <details className="muted small" style={{ marginTop: "1rem" }}>
          <summary>Technische Details</summary>
          <code>{this.state.error.message}</code>
        </details>
      </section>
    );
  }
}
