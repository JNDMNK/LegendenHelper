# LegendenHelper

Web-App zur Dokumentation von Elektro-Unterverteilungen: **Verteilerpläne, Legenden und Messprotokolle**
(angelehnt an DIN VDE 0100-600 / ZVEH). Mandantenfähig, responsiv (PC, Tablet, Handy) und als PWA installierbar.

> **Stand:** alle 8 Meilensteine umgesetzt: Grundgerüst, Sicherheit, Mandanten und Rollen, Stammdaten-Oberfläche,
> Legenden-Editor, StriePlan-Import, Import aus PDF/Scan/Foto mit Texterkennung und optionaler KI, Messprotokoll,
> PDF-Export, Offline-Erfassung, Export/Import von Firmen und Projekten. Details in [docs/ROADMAP.md](docs/ROADMAP.md).

---

## Inhalt

1. [Architektur](#architektur)
2. [Installation auf Unraid](#installation-auf-unraid)
3. [Nginx Proxy Manager einrichten](#nginx-proxy-manager-einrichten)
4. [Erster Login](#erster-login)
5. [Update](#update)
6. [Backup und Wiederherstellung](#backup-und-wiederherstellung)
6a. [Kundendatenbank](#kundendatenbank)
6b. [Legende und StriePlan-Import](#legende-und-strieplan-import)
6c. [Messprotokoll](#messprotokoll)
6d. [PDF-Export](#pdf-export)
6e. [Offline-Erfassung](#offline-erfassung)
6f. [Fotos, Mängel, Prüffristen, QR-Aufkleber](#fotos-mängel-prüffristen-qr-aufkleber)
6g. [Beschriftungsstreifen, Vorlagen, Phasen, Diktieren, Kalender](#beschriftungsstreifen-vorlagen-phasen-diktieren-kalender)
7. [Rollen und Berechtigungen](#rollen-und-berechtigungen)
8. [Sicherheit](#sicherheit)
9. [Build-Pipeline (GitHub Actions)](#build-pipeline-github-actions)
10. [Entwicklung und Tests](#entwicklung-und-tests)

---

## Architektur

| Teil | Technik |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Alembic |
| Frontend | React 18 + TypeScript (Vite), TanStack Query, PWA (Workbox) |
| Datenbank | PostgreSQL 16 (eigener Container) |
| Auslieferung | **ein** App-Container (API unter `/api`, Frontend unter `/`) + DB-Container |

**Warum PostgreSQL und nicht SQLite?**

- **Viele gleichzeitige Schreibzugriffe:** Autosave, mehrere Monteure gleichzeitig und später die Offline-Synchronisierung schreiben parallel.
- **Mandantentrennung direkt in der Datenbank:** Row-Level-Security sorgt dafür, dass jede Abfrage nur Daten der eigenen Firma sieht. Das wirkt auch, wenn im Programmcode ein Filter vergessen wurde.
- **JSONB** für den Änderungsverlauf und für Import-Rohdaten.
- **Backups im laufenden Betrieb** mit `pg_dump`.

```
backend/
  app/
    api/          REST-Endpunkte (auth, companies, projects …)
    core/         Sicherheit, Berechtigungen, Middleware, Rate-Limit
    models/       Datenmodell
    services/     Audit-Log, Mail, Bootstrap/Seed
  alembic/        Datenbank-Migrationen (inkl. RLS-Policies)
  tests/          pytest (Berechtigungen, Mandantentrennung, Auth)
frontend/         React-App (wird beim Docker-Build nach backend/static gebaut)
docker/           Entrypoint
docker-compose.yml, Dockerfile, .env.example
```

---

## Installation auf Unraid

Voraussetzung: Docker ist auf Unraid aktiv. Für `docker compose` gibt es zwei Wege:
- das Plugin **„Docker Compose Manager“** aus den Community Applications, oder
- die Konsole des Unraid-Servers (`docker compose` ist ab Unraid 6.12 enthalten).

### 1. Dateien auf den Server bringen

Das Docker-Image wird automatisch von **GitHub Actions** gebaut und in der GitHub Container Registry veröffentlicht
(`ghcr.io/jndmnk/legendenhelper`). Auf dem Server brauchst du nur `docker-compose.yml` und `.env.example`:

```bash
mkdir -p /mnt/user/appdata/legendenhelper/app
cd /mnt/user/appdata/legendenhelper/app
wget https://raw.githubusercontent.com/JNDMNK/LegendenHelper/claude/elektro-unterverteilungen-app-si4wdp/docker-compose.yml
wget https://raw.githubusercontent.com/JNDMNK/LegendenHelper/claude/elektro-unterverteilungen-app-si4wdp/.env.example
```

> Alternativ das ganze Repository klonen (`git clone https://github.com/JNDMNK/LegendenHelper.git app`). Dann kannst
> du mit `docker compose up -d --build` auch selbst bauen.

### 2. Konfiguration anlegen

```bash
cp .env.example .env
nano .env
```

Mindestens diese Werte setzen:

| Variable | Bedeutung |
|---|---|
| `SECRET_KEY` | langer Zufallswert, z. B. `openssl rand -hex 32`. **Danach nicht mehr ändern** (sonst sind Sitzungen und 2FA ungültig). |
| `POSTGRES_PASSWORD` | Datenbank-Passwort |
| `PUBLIC_BASE_URL` | spätere öffentliche Adresse, z. B. `https://legenden.meinefirma.de` |
| `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` | Zugang des ersten Superadmins |
| `APP_PORT` | HTTP-Port der App (Standard `8083`) |
| `APP_MEM_LIMIT` / `DB_MEM_LIMIT` | RAM-Grenzen: App `768m` + Datenbank `256m` = **1 GB insgesamt** |
| `PUID` / `PGID` | Benutzer/Gruppe für die Dateien in `data/` (Unraid-Standard `99`/`100` = nobody:users) |

Persistente Daten liegen unter `APPDATA_DIR` (Standard `/mnt/user/appdata/legendenhelper`):

```
/mnt/user/appdata/legendenhelper/
  postgres/      Datenbank
  data/uploads/  Originaldateien (Verteilerpläne, Strieplan-Dateien) – versioniert
  data/templates/ Logos und Vorlagen
```

### 3. Starten

```bash
docker compose pull
docker compose up -d
docker compose logs -f app      # Start verfolgen (Strg+C beendet nur die Anzeige)
```

Beim Start werden automatisch die Datenbank-Migrationen ausgeführt und, beim ersten Mal, der Superadmin angelegt.
Die App ist danach im LAN unter `http://<unraid-ip>:8083` erreichbar.

> **Nur im LAN testen ohne HTTPS?** Dann vorübergehend `COOKIE_SECURE=false` setzen, sonst funktioniert der Login über
> `http://` nicht. Hinter NPM mit SSL immer `COOKIE_SECURE=true`.

---

### Alternative: Unraid-Vorlagen (ohne Docker Compose)

Für den Docker-Reiter von Unraid liegen zwei Vorlagen im Ordner `unraid/` (App und Datenbank). Im Unraid-Terminal:

```bash
cd /boot/config/plugins/dockerMan/templates-user
wget -O my-LegendenHelper-DB.xml https://raw.githubusercontent.com/JNDMNK/LegendenHelper/claude/elektro-unterverteilungen-app-si4wdp/unraid/legendenhelper-db.xml
wget -O my-LegendenHelper.xml https://raw.githubusercontent.com/JNDMNK/LegendenHelper/claude/elektro-unterverteilungen-app-si4wdp/unraid/legendenhelper.xml
```

Danach im Docker-Reiter **„Container hinzufügen“** → bei *Vorlage* zuerst **LegendenHelper-DB** wählen,
`POSTGRES_PASSWORD` setzen, anwenden. Dann **LegendenHelper** wählen und ausfüllen:
`DATABASE_URL` (Passwort und IP des Unraid-Servers einsetzen), `SECRET_KEY` (`openssl rand -hex 32`),
`INITIAL_ADMIN_EMAIL`/`-PASSWORD`, `PUBLIC_BASE_URL`. RAM-Grenzen: App 768 MB + Datenbank 256 MB = 1 GB.

---

## Nginx Proxy Manager einrichten

Die App spricht selbst nur HTTP. SSL übernimmt der Nginx Proxy Manager (NPM).

1. In NPM: **Hosts → Proxy Hosts → Add Proxy Host**
   - **Domain Names:** `legenden.meinefirma.de`
   - **Scheme:** `http`
   - **Forward Hostname / IP:** IP des Unraid-Servers (oder Containername, wenn NPM im selben Docker-Netz läuft)
   - **Forward Port:** `8083` (bzw. `APP_PORT`)
   - **Block Common Exploits:** an
   - **Websockets Support:** an (für spätere Live-Funktionen)
2. Tab **SSL:** Let's-Encrypt-Zertifikat anfordern, **Force SSL** und **HTTP/2** aktivieren, HSTS nach Wunsch.
3. Tab **Advanced**, unter *Custom Nginx Configuration*:

   ```nginx
   # Upload-Größe: mindestens so groß wie MAX_UPLOAD_MB in der .env
   client_max_body_size 50M;
   proxy_read_timeout 300s;   # Import/PDF-Erzeugung kann etwas dauern
   proxy_send_timeout 300s;
   ```

NPM setzt `X-Forwarded-For` und `X-Forwarded-Proto` von sich aus. Die App wertet diese Header aus. Dadurch stehen im
Audit-Log und beim Login-Rate-Limit die echten Client-IPs, und die Cookies werden als `Secure` gesetzt.
Steht der App-Port **nicht** offen im Internet, ist `FORWARDED_ALLOW_IPS=*` in Ordnung. Sonst dort die IP des
NPM-Containers eintragen.

---

## Erster Login

1. `https://legenden.meinefirma.de` öffnen.
2. Mit `INITIAL_ADMIN_EMAIL` / `INITIAL_ADMIN_PASSWORD` anmelden. Das ist der **Superadmin** für die gesamte Instanz.
3. Unter **Mein Konto** sofort das Passwort ändern und am besten **2FA** aktivieren.
4. Unter **Verwaltung → Firmen** eine Firma anlegen. Dabei wird gleich ihr Firmen-Admin angelegt. Die App zeigt einen
   Einladungslink an, über den er sein Passwort setzt. Ist SMTP eingerichtet, kommt der Link zusätzlich per E-Mail.
5. Der Firmen-Admin pflegt unter **Firmendaten** Adresse und Logo und legt unter **Nutzer** sein Team an.
   Projektleiter legen danach Projekte und Verteilungen an und weisen Monteure und Leser zu.

**Demo-Daten:** Mit `SEED_DEMO=true` wird beim Start die Firma „Demo Elektro GmbH“ mit einem Projekt und einer UV angelegt.
Das Passwort aller Demo-Nutzer ist `Demo-Passwort1`:

| E-Mail | Rolle |
|---|---|
| `admin@demo.local` | Firmen-Admin |
| `leitung@demo.local` | Projektleiter |
| `monteur@demo.local` | Monteur/Prüfer |
| `leser@demo.local` | Leser |

> Für den Produktivbetrieb `SEED_DEMO=false` lassen oder die Demo-Firma später deaktivieren.

---

## Update

Jeder Push auf den Standard-Branch erzeugt ein neues Image `:latest` mit einer **Versionsnummer** wie `0.8.3`.
Die Nummer steht unten in der Seitenleiste der App und in `/api/health`.

- `0.8` = Haupt- und Unterversion (steht in der Datei `VERSION`; wird bei größeren Neuerungen erhöht)
- `.3` = Anzahl der Änderungen seit dem letzten Erhöhen (zählt automatisch hoch, beginnt bei `.0`)

```bash
cd /mnt/user/appdata/legendenhelper/app
docker compose exec -T db pg_dump -U legendenhelper -Fc legendenhelper > ../backup-vor-update.dump   # Sicherheit zuerst
docker compose pull
docker compose up -d
docker compose logs -f app
```

Nach dem Update laden sich offene Browser-Tabs und die installierte App **selbst neu**, sobald sie die neue Version
bemerken: beim nächsten Neuladen, beim Zurückkehren zum Tab oder spätestens nach 15 Minuten. Wird gerade in ein Feld
getippt, erscheint stattdessen ein Hinweis und die neue Version kommt beim nächsten Seitenwechsel. Strg+F5 ist nicht
nötig. (Ab 0.8.10; wer von einer älteren Version kommt, muss einmal normal neu laden.)

Einen festen Stand bekommst du, wenn du in der `.env` `APP_IMAGE` auf eine Version setzt, z. B.
`APP_IMAGE=ghcr.io/jndmnk/legendenhelper:0.8.3` (oder `:0.8` für alle Updates innerhalb von 0.8). In der
Unraid-Vorlage entsprechend unter *Repository*. Unter **Docker → Check for Updates** zeigt Unraid neue Images an.

Datenbank-Migrationen laufen beim Containerstart automatisch. Der Ordner `data/` und die Datenbank bleiben erhalten.

---

## Backup und Wiederherstellung

### Datenbank sichern

```bash
cd /mnt/user/appdata/legendenhelper/app
docker compose exec -T db pg_dump -U legendenhelper -Fc legendenhelper \
  > /mnt/user/backups/legendenhelper-$(date +%F).dump
```

Zusätzlich den Ordner `/mnt/user/appdata/legendenhelper/data` sichern; dort liegen Uploads, Logos und Vorlagen.
Das kann z. B. das Unraid-Plugin **„Appdata Backup“** übernehmen. Für einen konsistenten Stand der Datenbank ist der
`pg_dump` oben aber die sichere Variante.

**Automatisch (Unraid „User Scripts“-Plugin)**, z. B. täglich:

```bash
#!/bin/bash
cd /mnt/user/appdata/legendenhelper/app
docker compose exec -T db pg_dump -U legendenhelper -Fc legendenhelper \
  > /mnt/user/backups/legendenhelper-$(date +%F).dump
find /mnt/user/backups -name 'legendenhelper-*.dump' -mtime +30 -delete
```

### Wiederherstellen

```bash
docker compose stop app
docker compose exec -T db dropdb -U legendenhelper legendenhelper
docker compose exec -T db createdb -U legendenhelper legendenhelper
docker compose exec -T db pg_restore -U legendenhelper -d legendenhelper < /mnt/user/backups/legendenhelper-2026-12-08.dump
docker compose start app
```

### Export und Import in der App (Firma oder Projekt)

Ergänzend zum Datenbank-Backup lassen sich Firmen und einzelne Projekte als **ZIP-Datei** sichern, auf einen anderen
Server umziehen oder als Kopie einspielen.

| Was | Wo | Wer |
| --- | --- | --- |
| Projekt exportieren | Projekt → **„Exportieren“** | Projektleitung, Firmen-Admin |
| Projekt importieren | Projekte → **„Projekt importieren“** | wer Projekte anlegen darf |
| Firma exportieren | Verwaltung → Firma → **„Firma exportieren (ZIP)“** | Firmen-Admin, Superadmin |
| Firma importieren | Verwaltung → Firmen → **„Firma importieren“** | nur Superadmin |

- **Inhalt:** Projekte mit Verteilungen, Reihen, Stromkreisen, Prüfprotokollen (inkl. Unterschriften und
  Abschluss-Stand), Messwerten, Änderungsverlauf und den Original-Plandateien der Importe. Der Firmenexport enthält
  zusätzlich Firmendaten, Logo, Einstellungen (Grenzwerte, Leitungs-Vorbelegung), Kunden, Messgeräte und die Nutzerliste.
- **Nicht enthalten:** Passwörter, 2FA-Schlüssel, der KI-API-Schlüssel und das Audit-Log.
- **Beim Import** bekommen alle Datensätze neue IDs. Ein Archiv kann also mehrfach eingespielt werden, ohne etwas zu
  überschreiben. Gibt es in der Zielfirma schon ein Projekt mit gleichem Namen und gleicher Nummer, wird der Name
  um „(Import TT.MM.JJJJ)“ ergänzt.
- **Nutzer** werden über die E-Mail-Adresse zugeordnet. Beim Projektimport zählen nur Nutzer der Zielfirma;
  Projektrechte anderer Personen entfallen. Beim Firmenimport werden Nutzer neu angelegt, sofern ihre E-Mail-Adresse
  auf dem Server noch frei ist. Sie haben zunächst **kein bekanntes Passwort**: Der Admin erzeugt unter *Nutzer* einen
  Link zum Passwort-Setzen. Eine 2FA richtet jede Person danach neu ein. Ist eine E-Mail-Adresse bereits vergeben,
  wird die Person nicht angelegt; das Ergebnis des Imports listet sie auf.
- **Größe:** Für den Import gilt `MAX_UPLOAD_MB` (Standard 50 MB). Bei vielen Plandateien den Wert in der `.env`
  bzw. Unraid-Vorlage erhöhen.
- Archive aus einer neueren Programmversion werden abgelehnt. Erst LegendenHelper aktualisieren, dann importieren.

---

## Kundendatenbank

Unter *Verwaltung → Kunden* legen Firmen-Admin und Projektleitung Kunden einmal an (Name, Kunden-Nr., Adresse,
Ansprechpartner, Telefon, E-Mail, Bemerkung). Beim **Anlegen oder Bearbeiten eines Projekts** genügt es, im Feld
„Kunde“ ein paar Buchstaben (Name, Kunden-Nr., Ort oder Ansprechpartner) zu tippen und den Vorschlag zu wählen –
Name, Kunden-Nr. und Adresse werden übernommen und das Projekt ist mit dem Kunden verknüpft. Ein noch unbekannter
Kunde wird beim Speichern des Projekts automatisch in die Kundendatenbank aufgenommen (Häkchen „Als neuen Kunden …
speichern“).

- Das Projekt behält eine eigene Kopie der Kundendaten. Wird ein Kunde geändert, lassen sich die Änderungen auf
  Wunsch in alle verknüpften Projekte übernehmen. Löschen eines Kunden entfernt nur die Verknüpfung.
- Die Kunden-Nr. erscheint im Prüfprotokoll unter „Kunden Nr.“.
- Kunden sind im Firmenexport enthalten, nicht im Projektexport.

## Legende und StriePlan-Import

**Legenden-Editor** (UV → „Legende“): Zeilen je Reihe/Hutschiene anlegen, duplizieren, löschen und per Drag & Drop
sortieren (Maus, Touch über den Griff ⠿, Tastatur: Leertaste aufnehmen, Pfeile, Leertaste ablegen). Änderungen werden
automatisch gespeichert. Der Verlauf zeigt, wer wann was geändert hat. „Enter“ springt in dasselbe Feld der
nächsten Zeile. **Leitungstyp und Querschnitt** stehen als eigene Spalten in jeder Zeile (auf dem Handy unten in der
Karte); sie erscheinen im Prüfprotokoll unter „Typ“ und „Leiter“. Vorgeschlagene Leitungstypen (z. B. aus dem
Import) sind kursiv und grau, bis sie bestätigt oder geändert werden. Weitere Felder (IΔn, RCD-Typ, Raum …) öffnet ▾.

**StriePlan-Import** (Projekt → „Verteilerplan importieren“ oder UV → Kachel „Verteilerplan importieren“):

1. `.e-design`-Datei hochladen. Alle Verteiler der Datei werden angezeigt; jeder wird einer neuen oder bestehenden UV
   zugeordnet (Zuordnung wird beim nächsten Import wiedererkannt).
2. In der **Prüfansicht** stehen alle erkannten Geräte mit Status *neu / geändert / Konflikt / entfällt*. Unter
   „Optionen“ lässt sich festlegen, welche Gerätearten übernommen und welche in der Legende sichtbar sind
   (Standard: Schutzorgane und Schalter sichtbar; Überspannungsableiter, Meldeleuchten und Taster ausgeblendet;
   Klemmen nicht übernommen).
3. „Import übernehmen“. Die Originaldatei hängt als Version an der UV und bleibt herunterladbar.

Beim **erneuten Import** werden Zeilen über ihr BMK zugeordnet und *aktualisiert statt ersetzt* – erfasste
Messwerte bleiben dadurch erhalten. Von Hand angelegte Zeilen werden nie angefasst. Hat jemand ein Feld in der App
geändert und der neue Plan ändert dasselbe Feld, ist das ein **Konflikt**: Standardmäßig bleibt der App-Wert, pro
Zeile kann der Planwert gewählt werden.

Hinweise:
- Der Leitungstyp steht nicht im StriePlan-Projekt. Er wird mit `NYM-J` vorbelegt und als „vorgeschlagen“ markiert.
- Die Reihen ergeben sich aus den Abschnitten des Stromlaufplans (Einspeisung, FI1, FI2 …). Die tatsächliche
  Belegung der Hutschienen lässt sich im Editor per Drag & Drop nachziehen.
- Fehlersuche: `docker compose exec app python -m scripts.strieplan_dump /pfad/datei.e-design` zeigt, was erkannt wird.

### Import aus PDF, Scan oder Foto

Liegt keine `.e-design`-Datei vor, nimmt derselbe Import-Dialog auch **PDF, PNG und JPEG** an (max. Größe wie beim
Upload eingestellt). Wählbare Wege:

| Weg | Wofür | Hinweise |
|---|---|---|
| **Automatisch** | Standard | PDF-Textebene; enthält das PDF nur Bilder, wird automatisch auf Texterkennung umgeschaltet. |
| **PDF-Textebene** | aus StriePlan (u. ä.) exportierte PDFs | schnell und genau; erkennt BMK, Bemessung, Pole, Zielbezeichnung, Querschnitt, Abgangsverweise (FI-Zuordnung über Blätter hinweg). |
| **Texterkennung (OCR)** | Scans und Fotos | Tesseract (Deutsch) läuft lokal im Container. Waagerechte Beschriftungen werden gut erkannt; **senkrecht gedruckte Gerätebeschriftungen meist nicht** – dafür die KI verwenden oder nacharbeiten. |
| **KI-Auswertung** | schwierige Pläne, Fotos, Handskizzen | optional, siehe unten. |

Die Auswertung läuft im Hintergrund (OCR ca. 1–3 s je Seite, KI bis zu einigen Minuten). Danach öffnet sich die
**Prüfansicht neben dem Plan**: links die Planseite mit markierten Fundstellen, rechts die erkannten Zeilen. Ein
Klick auf eine Zeile zeigt die Stelle im Plan, ein Klick auf eine Markierung springt zur Zeile. Zeilen können
korrigiert, ergänzt oder gelöscht werden; unsichere Erkennungen (OCR-Konfidenz) sind markiert und filterbar.
Erst nach dem Speichern geht es wie beim StriePlan-Import weiter (Abgleich, Optionen, Übernehmen). Das Original wird
auch hier als Version an der UV abgelegt.

Hinweise zur PDF-Textebene:
- Auch Pläne, die über einen PDF-Drucker (z. B. „Microsoft Print To PDF“) ausgegeben wurden, werden erkannt. Dort liegt
  die Seite im Querformat und die Schrift ist gedreht; die App dreht die Seite intern zurück. Verteiler-, Projektname
  und Projekt-Nr. kommen aus dem Schriftfeld („Verteilung:“, „Projekt:“, „Projekt-Nr.:“).
- Eine Vorsicherung, die im selben Zielfeld wie ein FI steht („Vorsicherung FI/1“), kommt in dessen Reihe vor den FI,
  ohne FI-Bezug. Querverweis-Symbole (◇ „FI/1“ über „S. 3/8“) sind keine eigenen Geräte.
- Strommesser und Wandler (Kennung P…) landen in der Kategorie „Messgeräte / Wandler“ und werden standardmäßig nicht
  übernommen.

**KI-Auswertung einschalten** (Firmen-Admin → Firma → „Import“):
1. Bei Anthropic ein API-Konto anlegen und einen API-Schlüssel erzeugen (console.anthropic.com).
2. Schlüssel eintragen, Modell wählen, „KI-Auswertung verwenden“ einschalten, speichern.

Der Schlüssel wird verschlüsselt in der Datenbank gespeichert (`SECRET_KEY` als Grundlage) und nie wieder
angezeigt. **Datenschutz:** Bei der KI-Auswertung wird die Plan-Datei an Anthropic übertragen. Das Ergebnis ist immer
nur ein Vorschlag und läuft durch die Prüfansicht. Der Container braucht dafür ausgehenden Zugriff auf
`api.anthropic.com`. Ohne Schlüssel oder ausgeschaltet bleibt alles lokal.

Unraid: Tesseract ist im Image enthalten, es ist nichts zusätzlich zu installieren.

---

## Automatische Aktualisierung

Offene Seiten holen sich Änderungen anderer selbst, ohne dass man Seiten wechseln oder neu laden muss:

- **Projektliste, Projekt, Verteilung, Protokoll-Liste, Import-Verlauf:** alle 30 s, sofort beim Zurückkehren in
  die App (z. B. nach dem Entsperren des Handys) und wenn die Verbindung wieder da ist.
- **Legende und Messprotokoll:** ebenfalls alle 30 s bzw. beim Zurückkehren, aber nur, solange keine eigene Eingabe
  ungespeichert ist. Was gerade getippt wird, wird nie überschrieben; der Abgleich folgt nach dem Speichern.
  Beim Öffnen wird der zwischengespeicherte Stand sofort angezeigt und gleich durch den aktuellen ersetzt.
- Ist die Seite im Hintergrund (anderer Tab, Handy gesperrt), wird nicht abgefragt – das spart Akku und Datenvolumen.

Für schnellen Start auf dem Handy werden die einzelnen Seiten erst bei Bedarf geladen (Start-Paket ca. 80 kB statt
136 kB gepackt); offline stehen sie über den Service Worker trotzdem vollständig bereit.

---

## Helle und dunkle Ansicht

Oben rechts schaltet ☾/☀ zwischen heller und dunkler Ansicht um. Unter *Mein Konto → Darstellung* gibt es zusätzlich
„Wie System“ (folgt der Einstellung von Windows, macOS, Android oder iOS; Standard). Die Wahl gilt je Gerät bzw.
Browser. PDFs, Unterschriftenfeld und Planvorschau bleiben immer hell.

## Messprotokoll

UV → Kachel **„Messprotokoll“** → „Neues Protokoll“ (oder „Wiederholungsprüfung“: übernimmt die Kopfdaten des
letzten Protokolls). Die Stromkreise kommen aus der Legende (ausgeblendete Zeilen nicht).

- **Messwerte:** *Tabelle* für PC/Tablet (Enter/Pfeiltasten springen zur nächsten Zeile derselben Spalte) oder
  *Schnelleingabe* fürs Handy (ein Stromkreis pro Seite, große Felder, Zahlentastatur, „Weiter“). Erfasst werden Riso
  ohne/mit Verbraucher, RPE, Zs/Ik L-PE, Zi/Ik L-N, RCD IΔn/Auslösestrom/tA/UL, RCD-Test, Drehfeld, Bewertung,
  Bemerkung. Wird nur Zs (oder nur Ik) gemessen, rechnet die App den anderen Wert aus (**Ik = U₀ / Zs**).
  Speichern erfolgt automatisch.
- **Grenzwertprüfung:** grün = eingehalten, rot = nicht eingehalten (Grenzwert als Tooltip bzw. unter dem Feld).
  Zs: U₀ / Ia (LS: 5/10/20 × In für B/C/D; gG-Sicherungen: Ia in 0,4 s) × Korrekturfaktor; bei Stromkreisen hinter
  einem RCD alternativ UL / IΔn. Riso ≥ 1 MΩ, RPE ≤ 1 Ω, RCD-Auslösestrom 0,5–1 × IΔn, tA ≤ 300 ms, UL ≤ 50 V.
  Alle Werte stellt der Firmen-Admin unter *Firma → Grenzwerte Messprotokoll* ein. Die Prüfung ist eine Hilfe und
  ersetzt nicht die Bewertung durch die Prüfperson.
- **Kopfdaten, Besichtigen/Erproben, Potentialausgleich** wie in der Vorlage (i. O. / n. i. O., „Alle i. O.“).
  Ein neues Protokoll öffnet mit den Kopfdaten. Kunden-Nr., Auftraggeber, Auftrag-Nr. (= Projektnummer), Objekt und
  Objektadresse kommen aus dem Projekt, der „Beauftragte des Auftraggebers“ aus den Firmendaten. Leere Felder werden
  auch in bestehenden Entwürfen ergänzt; „Aus Projekt übernehmen“ setzt sie nach Änderungen am Projekt neu. Die Netzform blendet die passende Spalte aus: bei TN-Netzen
  „Netz L-N · TT-Netz“, bei TT „Schleife L-PE · TN-Netz“; IT zeigt beide.
- **Absicherung im Protokoll abweichend von der Legende:** Steht in der Legende z. B. beim Hauptschalter „63“ (max.
  Bemessungsstrom), im Protokoll soll aber die vorgeschaltete Sicherung (z. B. 35 A gG) stehen: in der Spalte *Schutz*
  auf ✎ klicken, Nennstrom 35 eintragen, Art leer lassen (= gG) oder B/C/D für einen LS. Alternativ im
  Legenden-Editor unter ▾ „Absicherung Protokoll (A)“ / „Art Protokoll“. Die Legende bleibt bei 63; Protokoll-Tabelle,
  Grenzwertprüfung (Zs) und Protokoll-PDF verwenden 35 A gG. „Wie Legende“ entfernt die Abweichung. Ändern darf, wer
  die Legende bearbeiten darf; bei RCDs nicht möglich.
- **Messgeräte:** unter *Verwaltung → Messgeräte* legen Firmen-Admin und Projektleitung die Geräte der Firma an
  (Fabrikat, Typ, Seriennummer, „Kalibriert bis“, Bemerkung; nicht mehr genutzte als „ausgemustert“ markieren).
  In den Kopfdaten werden Messgerät 1 und 2 per Auswahlliste gesetzt; Geräte mit abgelaufener Kalibrierung sind
  markiert. Fabrikat und Typ werden ins Protokoll übernommen, spätere Änderungen am Gerät ändern bestehende
  Protokolle nicht. „Anderes Gerät“ erlaubt freie Eingabe (z. B. Leihgerät).
- **Ergebnis & Unterschrift:** Prüfergebnis, Plakette, nächster Termin, Erklärung der Prüfperson; Unterschrift von
  Prüfer und Auftraggeber mit Finger/Stift. „Abschließen“ (braucht Ergebnis, Erklärung und Prüfer-Unterschrift)
  sperrt das Protokoll und friert den Stand der Stromkreise ein. Wieder öffnen kann nur die Projektleitung; die
  Unterschriften verfallen dann.
- Zeilen mit Messwerten werden beim erneuten Plan-Import nie gelöscht. Alle Änderungen stehen im Verlauf der UV.

## PDF-Export

Die PDFs entstehen auf dem Server (ReportLab, Schriften eingebettet). Sie haben das Layout der Firmenvorlagen:
DIN A4 hochformat mit Firmenname und Logo (*Firma → Logo*) und den Kopfdaten aus Projekt und UV.

- **Legende:** Legenden-Editor → **„Legende als PDF“** (⤓ lädt die Datei herunter). Spalten FI, F, Bezeichnung,
  pol., Typ, max. A. Blatt 1 hat 22 Zeilen, Folgeblätter 30, „Blatt x / Ges.“ wird automatisch gesetzt.
  Ausgeblendete Zeilen fehlen. Typ ist bei LS die Charakteristik, bei RCDs z. B. „Typ A 30mA“.
- **Prüfprotokoll:** im Protokoll **„PDF-Vorschau (Entwurf)“** bzw. **„Protokoll als PDF“**, in der Liste der Button
  „PDF“. Seite 1 wie die Vorlage (Kopf, Prüfung nach, Besichtigen/Erproben, Potentialausgleich, Messgeräte, 10
  Stromkreise, Ergebnis, Erklärungen und Unterschriften). Weitere Stromkreise stehen auf Folgeblättern mit je 32
  Zeilen. Es werden genau die Spalten der Vorlage gedruckt (Ik L-PE/L-N, Riso, RCD). Die übrigen Messwerte (RPE, Zs …)
  bleiben in der App. Solange das Protokoll nicht abgeschlossen ist, trägt jedes Blatt den Hinweis „ENTWURF“.
- Offene Änderungen werden vor dem Export gespeichert. Jeder Export steht im Audit-Log.
- Exportieren dürfen alle Rollen mit Leserecht im Projekt (auch „Leser“).

### Per E-Mail versenden

Neben den PDF-Knöpfen in der Legende und im Prüfprotokoll gibt es **„✉ Per E-Mail“**. Der Dialog ist vorausgefüllt:

- **An:** E-Mail-Adresse des verknüpften Kunden aus der Kundendatenbank (änderbar; mehrere Adressen mit Komma, max. 10).
- **Kopie (CC)** und **„Kopie an mich“** (Standard: an).
- **Betreff und Nachricht** mit Anrede (Ansprechpartner des Kunden), UV, Objekt und Signatur aus Name des Nutzers und
  Firmendaten (Adresse, Telefon, E-Mail, Website). Alles frei änderbar.
- Beim Prüfprotokoll optional **„Legende der UV zusätzlich anhängen“**. Ist das Protokoll noch nicht abgeschlossen,
  weist der Dialog darauf hin, dass der Entwurf versendet wird.

Offene Änderungen werden vor dem Versand gespeichert. Absender ist `SMTP_FROM` mit dem Firmennamen als Anzeigename,
**Antworten gehen an den sendenden Nutzer** (Reply-To). Versenden darf, wer PDFs exportieren darf; pro Nutzer höchstens
30 E-Mails pro Stunde. Jeder Versand steht mit Empfängern und Anhängen im Audit-Log. Voraussetzung sind die
SMTP-Angaben in der `.env` (siehe `.env.example`); ohne sie zeigt der Dialog einen Hinweis und sendet nicht.

## Offline-Erfassung

Für Keller, Technikräume und Baustellen ohne Netz:

- **Vorher online öffnen:** Projekte, Verteilungen, Legenden und Protokolle, die man einmal geöffnet hat, speichert die
  App auf dem Gerät (bis zu 14 Tage). Ohne Verbindung lassen sie sich weiter anzeigen, auch nach einem Neustart des
  Browsers. Die App selbst funktioniert offline, wenn sie einmal geladen wurde (PWA: „Zum Home-Bildschirm“).
- **Messwerte und Kopfdaten** eines Prüfprotokolls (inkl. Besichtigen/Erproben) lassen sich offline weiter eintragen.
  Die Änderungen landen in einer Warteschlange auf dem Gerät. Oben erscheint **„Keine Verbindung … N Änderungen
  warten“**. Sobald wieder Netz da ist, werden sie der Reihe nach automatisch übertragen („… übertragen ✓“).
- **Gleichzeitige Änderungen:** Hat jemand anderes in der Zwischenzeit im selben Feld einen *anderen* Wert
  eingetragen, bleibt der Wert auf dem Server erhalten. Die App meldet das als Hinweis. Felder, die nur auf dem
  Gerät geändert wurden, werden immer übernommen.
- Die Grenzwertprüfung (grün/rot) erscheint für offline erfasste Werte erst nach der Übertragung.
- **Legende:** Feldänderungen an vorhandenen Zeilen und am Legendenkopf landen ebenfalls in der Warteschlange
  (Anzeige „Offline gespeichert · N Zeilen warten“). Hat jemand anderes dieselbe Zeile inzwischen geändert, gilt der
  Serverstand und die App meldet das.
- **Nur online:** Zeilen anlegen, löschen, sortieren, Reihen ändern, Plan-Import, Fotos, PDF-Export, Unterschreiben
  und Abschließen eines Protokolls. Abschließen ist erst möglich, wenn die Warteschlange leer ist.
- Die Warteschlange gehört der angemeldeten Person. Beim Abmelden mit wartenden Änderungen fragt die App nach.
  Die Änderungen bleiben auf dem Gerät und werden nach der nächsten Anmeldung derselben Person gesendet.
  Meldet sich eine andere Person an, verwirft die App die zwischengespeicherten Daten der vorherigen Person.

## Fotos, Mängel, Prüffristen, QR-Aufkleber

- **Startseite:** Über der Projektliste stehen die offenen Aufgaben: Protokoll-Entwürfe, Verteilungen mit offenen
  Mängeln und fällige oder überfällige Prüfungen.
- **Fotos:** Auf der Seite einer Verteilung „📷 Foto aufnehmen“ (Kamera am Handy) oder „Aus Galerie“. Die Fotos werden
  auf max. 2000 px verkleinert und ohne Metadaten (GPS) gespeichert, unter `UPLOAD_DIR/<Firma>/photos`. Ein Foto kann
  beschriftet, einem Stromkreis zugeordnet und mit „Im Prüfprotokoll anhängen“ markiert werden; markierte Fotos
  erscheinen im Protokoll-PDF als Anhang „Fotodokumentation“. Fotos sind im Firmen- und Projekt-Export enthalten.
- **Mängelliste** (Kachel „Mängel“ einer Verteilung): Beim Abschließen eines Protokolls werden Grenzwertverletzungen,
  „nicht in Ordnung“ beim Besichtigen/Erproben und der Freitext „Festgestellte Mängel“ übernommen. Weitere Mängel
  können manuell erfasst werden. Jeder Mangel lässt sich auf „behoben“ setzen (mit Bemerkung). Die Liste gibt es als
  PDF und per E-Mail an den Kunden, wahlweise nur mit den offenen Mängeln.
- **Prüffristen:** Der nächste Prüftermin wird nur mit Monat und Jahr geführt. In neuen Protokollen wird er mit dem
  Prüfintervall der Firma vorbelegt (Verwaltung → Firma → Prüffristen, Vorgabe 48 Monate). Maßgeblich ist der Termin
  im zuletzt abgeschlossenen Protokoll; er steht bei der Verteilung und in der Projektübersicht. Optional verschickt
  die App einmal im Monat eine E-Mail mit den fälligen Prüfungen (SMTP muss eingerichtet sein).
- **QR-Aufkleber:** Auf einer Verteilung oder für alle Verteilungen eines Projekts. Formate: A4-Bogen mit 24 Etiketten
  70 × 37 mm, A4-Bogen mit 8 Etiketten 105 × 74 mm, Etikettendrucker 62 × 40 mm. Bei angebrochenen Bögen lassen sich
  Felder überspringen. Der QR-Code führt auf `PUBLIC_BASE_URL/verteilungen/<id>`, darum muss `PUBLIC_BASE_URL`
  stimmen. Zum Öffnen ist eine Anmeldung nötig.
- **Alle Dokumente** (Projektseite → „Dokumente“): alle Legenden und Prüfprotokolle (das jeweils letzte, alle oder
  keine) plus Mängellisten als ZIP mit einem Ordner je Verteilung oder als ein zusammenhängendes PDF.

## Beschriftungsstreifen, Vorlagen, Phasen, Diktieren, Kalender

- **Beschriftungsstreifen** (Legende → „⋯ Mehr“ → „Beschriftungsstreifen drucken“): PDF im A4-Querformat mit einem
  Streifen je Hutschiene. Jedes Gerät bekommt ein Feld mit BMK, Bezeichnung und optional dem Bemessungswert (z. B.
  „B16“, „40A 30mA A“). Die Feldbreite ergibt sich aus der Breite in Teilungseinheiten (TE); ohne Angabe nimmt die App
  einen Wert aus Gerätetyp und Polzahl (z. B. LS 1+N = 2 TE). Die Breite lässt sich in den Details eines Stromkreises
  ändern. Teilung 18 mm oder 17,5 mm, Höhe 9–18 mm. Lange Schienen werden auf mehrere Streifen verteilt. In
  Originalgröße drucken („Tatsächliche Größe“, nicht „An Seite anpassen“).
- **Vorlagen:** „⋯ Mehr“ → „Als Vorlage speichern“ legt die Schienen und Stromkreise einer Legende als Vorlage der
  Firma ab. Mit „Aus Vorlage / anderer Verteilung übernehmen“ werden die Zeilen einer Vorlage oder einer anderen
  Verteilung an die Legende angehängt; vorhandene Zeilen bleiben. Vorlagen sind im Firmen-Export enthalten.
- **Phasenverteilung** (Legende, unter den Schienen): Jedem Stromkreis lässt sich L1, L2, L3 oder Drehstrom zuordnen.
  Die App summiert die Nennströme je Außenleiter und warnt bei mehr als 30 % Unterschied (ab 16 A). Das ist ein
  Anhaltspunkt, keine Lastberechnung. FI-Schalter, Klemmen, Haupt- und Lasttrennschalter sowie Überspannungsschutz
  zählen nicht mit.
- **Messwert-Verlauf:** Im Messprotokoll steht unter jedem Feld klein der Wert aus dem letzten abgeschlossenen
  Protokoll derselben Verteilung. Orange markiert eine deutliche Verschlechterung: Riso unter die Hälfte, Zs, Zn, RPE,
  tA oder UL um mehr als 30 %.
- **Diktieren** (Messprotokoll → „🎤 Diktieren“), z. B. „F3 Zs 0,42 Riso größer 999 in Ordnung“ oder „Zs 0,8 weiter“.
  Erkannt werden BMK, Feldnamen, Zahlen (auch als Wort), „größer“/„über“ als „>“, „in Ordnung“ / „nicht in Ordnung“
  und „weiter“ (nächster Stromkreis). Ohne BMK gilt der gerade gewählte Stromkreis. Die Spracherkennung macht der
  Browser: Chrome und Edge schicken die Aufnahme an Google bzw. Microsoft, Safari an Apple. Dafür ist eine
  Internetverbindung nötig; offline ist Diktieren nicht möglich, die Eingabe von Hand schon. Firefox unterstützt es
  nicht.
- **Prüftermine als Kalender-Abo** (Mein Konto → „Prüftermine im Kalender“): Die App erzeugt einen persönlichen Link
  (`PUBLIC_BASE_URL/api/calendar/<token>.ics`), den Google Kalender, Outlook oder das iPhone abonnieren. Jeder fällige
  Prüftermin der für diese Person sichtbaren Projekte erscheint als ganztägiger Eintrag am Monatsersten. Der Link
  funktioniert ohne Anmeldung; wer ihn kennt, sieht die Termine. Darum kann er jederzeit neu erzeugt oder beendet
  werden. Der Kalender muss die Adresse aus dem Internet erreichen können, `PUBLIC_BASE_URL` muss also stimmen und
  der Pfad `/api/calendar/` über den Proxy erreichbar sein. Kalender aktualisieren Abos in eigenem Takt (Google:
  mehrere Stunden).

## Rollen und Berechtigungen

| Rolle | Darf |
|---|---|
| **Superadmin** | alles, in allen Firmen; Firmen anlegen und deaktivieren |
| **Firmen-Admin** | Nutzer verwalten, Firmendaten, Vorlagen, Kunden und Messgeräte pflegen, Audit-Log einsehen, alle Projekte der Firma inkl. Löschen |
| **Projektleiter** | Projekte anlegen; alle Projekte der Firma bearbeiten, UVs anlegen, Nutzer zuweisen, Kunden und Messgeräte verwalten |
| **Monteur/Prüfer** | nur zugewiesene Projekte: Legende bearbeiten, importieren, messen, unterschreiben |
| **Leser** | nur zugewiesene Projekte: ansehen und PDFs herunterladen |

Rollen lassen sich auch **pro Projekt** vergeben, z. B. ein Leser, der in einem Projekt Monteur ist.
Es gilt immer die höhere der beiden Rollen.

---

## Sicherheit

- **Passwörter:** argon2id-Hash, Mindestanforderungen an die Passwortstärke.
- **Sitzungen:** serverseitig gespeichert. Das Cookie ist `HttpOnly`, `Secure` und `SameSite=Lax`; in der Datenbank steht nur ein HMAC des Tokens.
- **2FA (TOTP):** optional pro Nutzer. Das Geheimnis ist verschlüsselt gespeichert.
- **CSRF-Schutz:** Double-Submit-Cookie (`X-CSRF-Token`), zusammen mit `SameSite`-Cookies.
- **Rate-Limiting:** bei Login, 2FA und Passwort-Reset, getrennt nach IP und E-Mail.
- **Passwort-Reset:** Einmal-Link, 2 Stunden gültig. Danach werden alle Sitzungen beendet. Die Antwort verrät nicht, ob ein Konto existiert.
- **Mandantentrennung doppelt:** Berechtigungsprüfung in der App plus PostgreSQL Row-Level-Security (`FORCE`).
- **Uploads:** Begrenzung der Request-Größe (`MAX_UPLOAD_MB`). Der Dateityp wird am Inhalt erkannt, nicht an der Endung. Logos werden geprüft und als PNG neu kodiert, damit keine eingebetteten Inhalte durchrutschen.
- **Header:** strenge Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff` und weitere.
- **Audit-Log:** Logins, Fehlversuche, Rechteänderungen, Änderungen an Projekten und UVs.

---

## Build-Pipeline (GitHub Actions)

`.github/workflows/ci.yml` läuft bei jedem Push und Pull-Request:

1. **Backend-Tests** (pytest gegen PostgreSQL 16)
2. **Frontend-Build** (TypeScript-Prüfung und Vite-Build)
3. **Docker-Image** für `linux/amd64` und `linux/arm64`, veröffentlicht unter `ghcr.io/jndmnk/legendenhelper`.
   Das passiert nur, wenn die Tests grün sind, und nicht bei Pull-Requests.

| Tag | Wann |
|---|---|
| `latest` | jeder Build des Standard-Branches |
| `0.8.3` | genau diese Version |
| `0.8` | jeweils neueste Version 0.8.x |
| `1.2.3` | Git-Tag `v1.2.3` (feste Freigabe) |

> Neue Pakete auf ghcr.io sind zunächst **privat**. Einmalig auf GitHub unter **Packages → legendenhelper →
> Package settings → Change visibility → Public** umstellen. Alternativ meldest du dich auf dem Server mit einem
> Personal Access Token (Recht `read:packages`) an: `docker login ghcr.io -u <github-name>`.

---

## Entwicklung und Tests

```bash
# Backend
cd backend
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
export DATABASE_URL=postgresql+psycopg://USER:PASS@localhost:5432/legendenhelper
export SECRET_KEY=dev COOKIE_SECURE=false ENVIRONMENT=development SEED_DEMO=true \
       INITIAL_ADMIN_EMAIL=super@example.de INITIAL_ADMIN_PASSWORD=Super-Passwort1 DATA_DIR=./data
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8080     # API-Doku: http://localhost:8080/api/docs

# Frontend (zweites Terminal, mit Proxy auf :8080)
cd frontend && npm install && npm run dev               # http://localhost:5173
```

**Tests** brauchen wegen RLS eine echte PostgreSQL-Datenbank. Der Datenbank-Nutzer muss Superuser sein, wie im
offiziellen Container:

```bash
docker run -d --name lh-testdb -e POSTGRES_USER=lh -e POSTGRES_PASSWORD=lh -e POSTGRES_DB=lh_test -p 5433:5432 postgres:16-alpine
cd backend
TEST_DATABASE_URL=postgresql+psycopg://lh:lh@localhost:5433/lh_test .venv/bin/pytest
```
