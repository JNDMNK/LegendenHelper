# Roadmap und Entscheidungen

## Meilensteine

| # | Inhalt | Status |
|---|---|---|
| 1 | Grundgerüst: Docker/Compose, DB/Migrationen, Login (argon2), Passwort-Reset, TOTP, CSRF, Rate-Limit, Proxy-Header, Mandanten + Rollen (inkl. RLS), Audit-Log, Seed, Berechtigungstests | ✅ |
| 2 | Stammdaten-UI: Firmen, Nutzer, Projekte, UVs, Projektrechte, Firmendaten + Logo, Audit-Log; responsives Layout | ✅ |
| 3 | Legenden-Editor: Reihen/Hutschienen, Drag & Drop, Duplizieren, Autosave, Änderungsverlauf | ✅ |
| 4 | StriePlan-Import (`.e-design`): Auswahl mehrerer Verteiler, Prüfansicht, Diff beim Re-Import (Messwerte bleiben erhalten), Versionierung der Originale | ✅ |
| 5 | Fallback-Import: PDF-Textebene (StriePlan-Layout), Tesseract-OCR, optional KI; Prüfansicht neben dem Plan | ✅ |
| 6 | Messprotokoll: Kopfdaten, Messwerte, Grenzwertprüfung (einstellbar), Besichtigen/Erproben, Unterschrift, Schnelleingabe | ✅ |
| 7 | PDF-Export im Layout der Firmenvorlagen (serverseitig mit ReportLab, eingebettete Schriften): Legende und Prüfprotokoll | ✅ |
| 8 | Offline-Erfassung (Lesecache + Sync-Queue für Messprotokolle), Export/Import von Firma/Projekt (ZIP), Abschluss der Doku | ✅ |

## Fachliche Entscheidungen (mit dem Auftraggeber abgestimmt)

### Legende
- Es gibt **eine** Legenden-Vorlage für alle Projekte.
- Spalten im PDF: **FI | F | Bezeichnung | pol. | Typ | max. A**. Kopf: Objekt/Adresse, AG/Adresse, HV/UV, Proj.-Nr.,
  Zähler-Nr., Zählerstand, Standort, Raum, Monteur, Blatt/Ges., Datum, Zusatzbemerkung.
  Blatt 1 hat 22 Zeilen, jedes Folgeblatt 30 Zeilen.
- **Spalte FI** = Nummer bzw. Beschriftung des vorgeschalteten FI (RCD), so wie im Plan (z. B. „FI1“, „FI/8.1“).
- In die Legende kommen nur Schutzorgane und Schalter mit BMK (Q, F, FI, K, S, t). Klemmen, Überspannungsableiter,
  Meldeleuchten und Taster werden beim Import ausgeblendet, lassen sich aber zuschalten.

- Editor: Zeilen werden je Reihe (Hutschiene) geführt und per Drag & Drop (Maus, Touch, Tastatur) zwischen Reihen
  verschoben. Autosave nach 0,6 s pro Zeile mit optimistischer Sperre (`version`); bei gleichzeitiger Änderung
  durch eine andere Person wird der Serverstand übernommen und ein Hinweis angezeigt.
- Änderungsverlauf: jede Änderung mit Nutzer, Zeit und Feldern alt → neu. Autosave-Schritte desselben Nutzers an
  derselben Zeile werden innerhalb von 5 Minuten zu einem Eintrag zusammengefasst.
- Zeilen-IDs dürfen vom Client vergeben werden (idempotentes Anlegen) – Vorbereitung für die Offline-Erfassung.
- Neue Zeilen übernehmen BMK (+1), FI und Absicherung der vorherigen Zeile als Vorschlag.

### Messprotokoll
- Layout nach Firmenvorlage „Prüfung elektrischer Anlagen – Prüfprotokoll“. Blatt 1 hat 10 Messzeilen, jedes
  Folgeblatt 32. Enthalten sind Prüfung nach (VDE 0100-600, 0105-100, DGUV V3, BetrSichV, E-Check), Prüfanlass,
  Netz und Netzform, Besichtigen/Erproben, Potentialausgleich, Messgeräte, Prüfergebnis und Unterschriften.
- Die App **erfasst alle Messwerte** (Riso ohne/mit Verbraucher, RPE/Rlo, Zs, Ik L-PE/L-N, RCD IΔn/Imess/tA, UL,
  Drehfeld, Bewertung, Bemerkung). Das **PDF zeigt genau die Spalten der Vorlage**.
- Zs und Ik werden ineinander umgerechnet (Ik = U₀ / Zs), egal welcher der beiden Werte gemessen wurde.
- Die Spalte „Fehlercode“ wird **nicht** befüllt; im PDF bleibt sie leer, damit das Layout erhalten bleibt.

### Import aus PDF/Scan/Foto (M5)
- Ein Adapter je Weg (`importers/document.py` für Textebene und OCR, `importers/ai.py` für die KI). Alle liefern
  dasselbe `ImportResult` wie der StriePlan-Import; Abgleich und Übernahme sind gemeinsam.
- Die Auswertung läuft in einem Hintergrund-Thread; der Status steht am Import (`processing/ready/error`).
  Nach einem Neustart werden hängende Auswertungen als abgebrochen markiert.
- Ergebnisse werden als JSON neben dem Original abgelegt und können in der Prüfansicht bearbeitet werden.
- Grenzen: OCR liest senkrechte Gerätebeschriftungen (gedrehte StriePlan-Blätter als Scan) kaum; die KI ist optional
  und pro Firma mit eigenem Schlüssel abschaltbar.

### Leitungen
- StriePlan speichert Querschnitte (Feld „qmm“), aber keinen Leitungstyp. Der Typ (z. B. NYM-J) wird über eine
  einstellbare Vorbelegung vorgeschlagen und als Vorschlag markiert.

## Formatanalyse ABB StriePlan (`.e-design`, StriePlan 5.x)

```
<projekt>.e-design            ZIP
├── xml                        <ABB_LP_Design_SW> v2.0 – Projekt, Kunde, Auftragnehmer,
│                              Switchboard → Column → Cell → Device (Stückliste, ohne BMK)
└── pdc                        ZIP
    ├── <projekt>.ini          [PROJECT] PrjName/PrjNumber/PrjDate/Cust_*, SwitchBoards=<liste>,
    │                          je Verteiler eine Sektion [<UV>] mit SB_* Feldern
    ├── <projekt>.mdb          Access-DB (vermutlich Artikelkatalog; für den Import nicht nötig)
    ├── <projekt>.str          Binär (Projektkopf)
    ├── <projekt>_<UV>.slp     Stromlaufplan je Verteiler – MFC-CArchive-Serialisierung
    │                          (CPage, CSchiene, CCircuit, CSymbol, CStriText …)
    └── <projekt>_<UV>.cad     Aufbauplan je Verteiler (Felder/Module, Gerätepositionen mit BMK)
```

Strings sind MFC-`CString`s mit Längenpräfix (1 Byte, bei Bedarf 0xFF + 2 Byte). Ein Symbolsatz im `.slp` enthält
der Reihe nach:
1. angezeigte Texte (BMK und Bemessungswerte)
2. Beschreibung, z. B. „Sicherungsautomat 3 pol.“
3. Symbolkennung, z. B. `F3SLS`
4. Kategorie
5. Bemessungswerte, z. B. `C16`, `B16`/`0,03`, `40/0,03`, `NH00`/`160A`
6. Symboldatei `*.sym`
7. BMK
8. Artikel, Bestellnummer, Hersteller und Kurzname

Die Zielbeschriftung (Verbraucher) steht in `ZIELPOS`-Symbolen.

Wichtige Symbolkennungen:

| Kennung | Bedeutung |
|---|---|
| `F1SLS`/`F3SLS` | Leitungsschutzschalter 1-/3-polig |
| `Q2SFILS` | RCBO (FI/LS) 2-polig |
| `Q4SFI`/`Q2SFI` | RCD 4-/2-polig |
| `Q3HSLTS` | Sicherungslasttrenner (NH/D0) |
| `F3HSE` | Sicherungselement |
| `Q4HLASD` | Hauptschalter/Lastschalter |
| `F1USPA` | Überspannungsableiter |
| `X…` | Klemmen |
| `ZIELPOS` | Zielbeschriftung |

### Umsetzung des Imports (Meilenstein 4)

- Adapter-Modul `backend/app/importers/`: jeder Adapter erkennt seine Datei und liefert Verteiler mit Zeilen.
  Vorschau, Diff und Übernahme sind adapterunabhängig (`services/importing.py`).
- Symbolsätze werden über die Norm-Kennung `DIN` gefunden (Beschreibung und Kennung rückwärts, Rest vorwärts).
  Seiten werden am Rücksprung der x-Koordinate erkannt. Ein Zielfeld (`ZIELPOS`) gehört zu den Geräten, die horizontal
  darüber liegen; seine Texte sind Querschnitt, Str.-Nr. und Zielbezeichnung.
- Vorgeschalteter FI: FI auf derselben Seite oberhalb, sonst der eingehende Anschlusspunkt der Seite (z. B. „FI1“ →
  BMK „FI/1“ des FI). Folgeseiten ohne Anschlusspunkt setzen den Abschnitt fort.
- Re-Import als Drei-Wege-Abgleich: letzter Importwert (in `source_data.imported`), aktueller Wert, neuer Importwert.
- Die `.cad` enthält Artikelliste und Modulbelegung, aber keine leicht lesbaren Reihenkoordinaten. Die Reihen werden
  daher aus den Abschnitten des Stromlaufplans gebildet. Eine Auswertung der Modulbelegung ist als Ausbaustufe möglich,
  sobald ein passender Aufbauplan zum Abgleich vorliegt.
- Synthetische Testdateien erzeugt `backend/tests/strieplan_factory.py` (gleiche Binärstruktur, erfundene Inhalte).

## PDF-Exporte aus StriePlan (Fallback-Import)

StriePlan-PDFs haben eine Textebene. Auf jeder Stromlaufplan-Seite liegt rechts ein Schriftfeld mit den Spalten
„qmm | Symb | Str.-Nr. | Zielbezeichnung“. BMK, Bemessungswerte und Querschnitt stehen in derselben Spalte bzw. auf
derselben Höhe wie der Stromkreis. Der PDF-Adapter liest die Wörter mit Koordinaten (PyMuPDF), dreht sie in die
Leserichtung des Plans und ordnet sie den Stromkreisen zu. OCR ist nur für Scans und Fotos nötig.

## Datenschutz

Das Repository ist öffentlich. Echte Beispieldateien von Kunden werden **nicht** eingecheckt. Tests verwenden
synthetische bzw. anonymisierte Testdateien.
