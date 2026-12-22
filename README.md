# Krautl — Mail-Klassifikation & Backend für dreikraut

## Was hier bereits steht

- `app/models.py` — Datenbankschema (Mails, Klassifikation, Korrekturen,
  Entwürfe, Rechnungen, FAQ)
- `app/imap_client.py` — IMAP-Abruf + der aus n8n portierte Cross-Postfach-Move
  (inkl. "Schon am Ziel?"-Kurzschluss)
- `app/mail_parser.py` — parst rohe EML-Bytes in die Felder für Klassifizierung/DB
- `app/agent.py` — Klassifizierungs-Prompt + Tool-Schema für die OpenAI Responses API
  (kein Versand-Tool — Sicherheitsprinzip aus CLAUDE.md)
- `app/rechnungen.py` — wertet PDF-, XML- und Bildrechnungen aus, erkennt
  Dubletten und legt Originale nach Jahr sortiert in Dropbox ab
- `app/audio_transkription.py` — transkribiert Audioanhänge, strukturiert
  den vollständigen Text und stellt ihn samt Originalaudio als interne Mail in
  `service@dreikraut.de/INBOX` bereit
- `app/worker.py` — führt einen vollständigen Abruf aller Postfächer aus:
  ruft neue Mails aus allen konfigurierten Postfächern ab, klassifiziert sie
  und führt die `MAIL_VERSCHIEBEN`-Aktion der Klassifikation aus, sofern das
  Zielpostfach konfiguriert ist
- `app/worker_service.py` — eigenständiger dauerhaft laufender Hintergrunddienst:
  startet sofort mit Docker, ruft `app/worker.py` minütlich auf und speichert
  sein letztes Lebenszeichen in der Datenbank
- `app/main.py` — FastAPI mit den Endpunkten, die die Oberfläche braucht
- `app/auth.py` — persönliche Anmeldung mit signierten Sitzungen für Erik,
  Gursewak, Ludwig, Aneta und Micha sowie deren Rollen **Admin**, **Sachbearbeiter** und **Grafik**
- `scripts/import_klassifikationen.py` — importiert/aktualisiert die
  `klassifikation`-Tabelle aus `data/mail-klassifikationen.csv` (idempotent)
- `frontend/` — Vite+React-Oberfläche, spricht die Backend-Endpunkte über
  `/api/*` an (im Dev-Modus per Vite-Proxy, in Produktion per Caddy)
- `docker-compose.yml` — Postgres + API + Frontend/Caddy als Reverse Proxy

## WhatsApp und gemeinsamer Eingang

Der bisherige Posteingang heißt **Eingang**. E-Mails und offene WhatsApp-Chats
werden gemeinsam angezeigt: WhatsApp-Chats zuerst, danach Mails mit hoher
Priorität, anschließend übrige Mails. Innerhalb jeder Gruppe stehen neue
Nachrichten zuerst. WhatsApp erhält einen eigenen blassblauen Hintergrund,
Mails behalten Klassifikations-Tags und ihre bisherige Farbgebung; Kanalfilter, Rollenlisten,
Zuständigkeiten bleiben verfügbar. Ein Kontakt belegt genau einen
Chat je Geschäftsnummer. Nach manuell freigegebener Antwort wartet der Chat auf
den Kunden und verschwindet aus dem aktiven Eingang. Eine neue Kundennachricht
öffnet ihn wieder. **Erledigt** schließt ohne Versand. **Archiv → WhatsApp-Chats** zeigt den
suchbaren Verlauf auch nach Abschluss. **Archiv → Gesendete E-Mails** enthält
die bisherige Ansicht gesendeter Antworten.

Implementiert sind Textnachrichten, manuell freigegebene Wissensbasis-Vorschläge,
Entwürfe, interne Notizen, Zuweisung, 90-Sekunden-Reservierung,
API-Versandstatus, eingehende Medien, Sprachnachrichten-Transkription sowie
PDF-/JPG-/PNG-Versand. WhatsApp-Chats werden weder beim ersten Eingang noch bei weiteren Nachrichten KI-klassifiziert.
Es gibt keine Kategorieauswahl für Chats; die KI wird für Antwortvorschläge weiterhin auf Knopfdruck genutzt. Es werden keine
Mail-Verschiebeaktionen auf Chats ausgeführt. Vorschläge benutzen den Verlauf
und freigegebene Wissenseinträge/FAQ; Transkription benötigt den vorhandenen
OpenAI-Zugang. Versand erfolgt ausdrücklich über Enter oder „Antwort senden“;
Shift+Enter fügt einen Zeilenumbruch ein. KI-Vorschläge erfolgen auf Knopfdruck.
Nach Rückkehr zum Fenster oder Tab wird die Bearbeitungsreservierung sofort
erneuert; laufende Abfragen stehlen keinen Fokus aus anderen Eingabefeldern.

Neue Nachrichten/Transkripte machen ältere Entwürfe prüfpflichtig. Neue Eingänge
während des Sendens bleiben sichtbar. Ein dauerhafter Versandauftrag mit UUID
verhindert Wiederholung desselben Auftrags. Bei Timeout oder Serverfehler gibt
es keinen automatischen Neuversand: Unterbrochene Übergaben werden nach zwei Minuten wieder sichtbar. Den Meta-Status abwarten oder das Ergebnis anhand eines verlässlichen Nachweises
(z. B. Empfängerbestätigung oder technische Versandprüfung) explizit im Chat bestätigen.
Ein ausbleibender Zustellstatus beweist keinen Nichtversand. Nach definitiver Ablehnung kann eine neue Antwort
vorbereitet werden. Annahme, Versand, Zustellung und Lesen werden getrennt
angezeigt. Reihenfolgefehler dürfen den Zustellstatus nicht zurücksetzen.

Webhook-Ereignisse werden vor der HTTP-Bestätigung in PostgreSQL gespeichert.
Der App-Hintergrundprozess verarbeitet sie alle zwei Sekunden; wiederholte
Nachrichten werden anhand der WhatsApp-ID erkannt. Fehler bleiben im Admin-
Bereich **Archiv → WhatsApp-Chats** sichtbar und können ohne Versand erneut verarbeitet werden.
Berechtigungen gelten für Chatliste, Verlauf, Medien und sämtliche Aktionen.

### Fremdsprachen in WhatsApp

Beim Öffnen eines Chats werden eingehende Texte und vorhandene Transkripte
als deutsche Arbeitsfassung nachgeladen; Originale bleiben aufklappbar erhalten.
Das gilt auch für bestehende Chats. Keine KI-Klassifikation wird ausgelöst.
Die separate Tabelle `whatsapp_uebersetzung` wird beim App-Start automatisch
angelegt; bestehende Nachrichtentabellen benötigen keine Spaltenmigration.
Übersetzungen werden anhand des Originalinhalts wiederverwendet.
Antwortvorschläge und Entwürfe sind deutsch. Erst beim ausdrücklich ausgelösten
Versand wird in die Sprache der letzten auswertbaren Kundennachricht übersetzt;
kurze Bestätigungen und Vorlagenbuttons ändern die bisherige Sprache nicht.
Arbeitsfassung und tatsächlicher Versandtext bleiben gespeichert. KI-Fehler,
zu lange Übersetzungen, neue Nachrichten und abgelaufene Antwortfenster brechen
vor dem Versand ab. Genehmigte Meta-Vorlagen werden niemals umübersetzt.
Auch bei E-Mails ist das Original unter einem beschrifteten Aufklappbereich
neben der deutschen Arbeitsübersetzung zugänglich.

### Einrichtung: direkte Meta Cloud API (API-only)

Der gewählte Betriebsweg verbindet Krautl direkt mit Meta, ohne zusätzlichen
Anbieter und ohne parallele Nutzung der WhatsApp-Business-App für diese Nummer.
Die Anbindung bleibt bis zur Einrichtung deaktiviert. `Base.metadata.create_all`
legt nur neue WhatsApp-Tabellen an; bestehende Mailtabellen werden nicht geändert.
Die Geschäftsrufnummer ist **+4920227277835**. `WHATSAPP_PHONE_NUMBER_ID` ist eine
von Meta vergebene technische ID, nicht die Rufnummer.

1. Unter [Meta Business Suite](https://business.facebook.com/) ein eigenes
   Unternehmensportfolio verwenden oder einrichten. Unter
   [Meta for Developers](https://developers.facebook.com/) eine eigene App mit
   WhatsApp Cloud API anlegen und mit dem Portfolio verbinden. Ein vorhandener
   Business-App-Zugang oder die QR-Gerätekopplung ersetzt diese API-Einrichtung nicht.
2. Zuerst Metas bereitgestellte Testnummer verwenden. Im App-Dashboard einen
   Testempfänger hinterlegen. Damit Empfang, Antwort und Zustellstatus prüfen,
   bevor die bisherige Firmennummer verändert wird.
3. `.env` anhand `.env.example` ergänzen: `WHATSAPP_PROVIDER=meta`,
   `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_API_VERSION`,
   `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` und `WHATSAPP_WABA_ID`.
   Für den Dauerbetrieb einen System-User-Zugriffstoken mit Zugriff auf die eigene
   WABA und den benötigten Messaging-/Management-Berechtigungen verwenden;
   Ablauf und Widerruf berücksichtigen. Der temporäre Dashboard-Token reicht
   nur für den Test. Geheimnisse ausschließlich in der Server-Konfiguration speichern.
4. HTTPS-Callback-URL im Meta-Dashboard hinterlegen:
   `https://krautl.erikschweitzer.de/api/whatsapp/webhook`.
   `WHATSAPP_ENABLED=true` für die vorbereitete Testkonfiguration setzen und
   den App-Service neu starten. Webhook mit dem konfigurierten Verify-Token
   verifizieren, das Feld `messages` abonnieren und die App mit der WABA verbinden
   (`subscribed_apps`). Die vorhandene Caddy-Weiterleitung für `/api/*` reicht aus.
   Krautl prüft Metas HMAC-Signatur. App-Echoes sind bei API-only nicht erforderlich.
5. Erst nach erfolgreichem Test die bisherige Nummer umstellen: benötigte alte
   Chats vorher exportieren. Beim klassischen Wechsel aus der Business-App muss
   der dortige WhatsApp-Account freigegeben werden; bloßes Deinstallieren der App
   genügt nicht. Die Account-Löschung erst unmittelbar vor der vorbereiteten
   Registrierung durchführen, nicht während der Testeinrichtung. Die bisherigen
   App-Chats werden nicht in Krautl importiert; ein Export ist kein API-Import.
6. Die Festnetznummer im WhatsApp Manager hinzufügen und ihre Erreichbarkeit
   über den angebotenen Sprachanruf verifizieren. Anschließend die Nummer für
   Cloud API registrieren, einschließlich der dort verlangten Zwei-Schritt-PIN.
   Produktions-Phone-Number-ID und WABA-ID in der Server-Konfiguration setzen.
   Erforderliche Firmenprüfung und Zahlungsdaten im Meta-Dashboard abschließen.
   Die konkrete Freigabe der Nummer erfolgt bei Meta, nicht durch Krautl.
7. Eingang von einer externen Testperson, Zuweisung, manuelle Antwort,
   Zustellstatus und Wiederöffnung durch die nächste Kundennachricht prüfen.
   Danach läuft die Bearbeitung dieser Nummer über Krautl; die Business-App und
   ihre gekoppelten Geräte sind für diese Nummer nicht mehr der Arbeitsweg.

Referenz: [Metas Cloud-API-Sammlung](https://www.postman.com/meta/whatsapp-business-platform/collection/wlk6lh4/whatsapp-cloud-api)
und [Migration einer bestehenden WhatsApp-Nummer](https://developers.facebook.com/docs/whatsapp/cloud-api/get-started/migrate-existing-whatsapp-number-to-a-business-account).
Meta-Nachrichtengebühren können weiterhin anfallen. Ein zusätzlicher
Anbietervertrag ist für diesen Betriebsweg nicht erforderlich. Der optionale
360dialog-Adapter bleibt im Code erhalten, wird mit `WHATSAPP_PROVIDER=meta`
aber nicht verwendet. Neue Kontakte entstehen aus eingehenden Nachrichten;
alte Kontaktlisten und Chatverläufe werden nicht importiert.

Nach 24 Stunden seit letzter Kundennachricht ist freier API-Versand gesperrt.
Krautl lädt freigegebene Textvorlagen (BODY, optional FOOTER, positionale
Textplatzhalter), auch mit statischen Schnellantwort-Buttons, und prüft sie vor Versand erneut beim Anbieter. Die Schnellantworten werden in der Vorschau angezeigt. Ein Klick des Kunden kommt als neue Nachricht an und öffnet das Antwortfenster erneut. Medienvorlagen, andere Buttonarten (z. B. URL/Telefon) und benannte Platzhalter sind im Pilot nicht auswählbar. Es gibt
keinen automatischen Vorlagenversand und keine Kampagnen. Vorlagen können
kostenpflichtig sein; passende Kundenanfrage/Einwilligung beachten.

Pilot-Grenzen: bis 500 Chats je Liste, die letzten 300 Nachrichten je Detail,
60 Nachrichten als Vorschlagskontext. Bildversand bis 5 MB, PDF bis 10 MB,
Anhangsbeschriftung bis 1.024 Zeichen; Mediendownload bis 20 MB. Medien werden
beim Anbieter abgerufen und nicht dauerhaft in Krautl archiviert; ihre dortige
Verfügbarkeit ist zeitlich begrenzt. Texte, Versandaufträge und Transkripte
bleiben gespeichert. Gruppen, Anrufe und alte Historienimporte gehören nicht
zum Pilot. Eine deaktivierte Anbindung nimmt keine Webhooks oder Versände an;
bereits gespeicherte Chats bleiben lesbar.

Lokale Prüfung: `python -m unittest tests.test_whatsapp -q`. Tests verwenden
ausschließlich In-Memory-SQLite und simulierte Anbieter; PostgreSQL-Sperren,
Onboarding und echte Zustellwege benötigen einen separaten Produktivnachweis.

## Schritte auf dem Server (mit Claude Code)

### Einkauf

Nur das Admin-Konto `erik` kann Einkaufsprojekte anlegen, pausieren und
fortsetzen. Beim Start legt Krautl die Tabellen und einmalig Boswellia mit
Boswellia, Weihrauch, Frankincense und Shallaki an. Keine separate Migration.
Der Kundenmail-Worker übernimmt keine neuen Nachrichten aus
`einkauf@dreikraut.de` mehr, auch solange die Drive-Einrichtung fehlt.
Früher importierte Kundenmail-Datensätze und ihre Rechte bleiben unverändert.

Der separate Job im Worker nutzt `IMAP_EINKAUF_HOST`, `IMAP_EINKAUF_USER`
und `IMAP_EINKAUF_PASSWORD` mit TLS. Bei unklarer Gesendet-Erkennung
`EINKAUF_SENT_FOLDER` setzen. Er liest INBOX und Gesendet schreibgeschützt,
zuerst ab dem Startdatum je Projekt, danach fünf Minuten nach Laufende neue UIDs.
Bei neuen Projekten ist heute voreingestellt. Boswellia startet einschließlich
22.12.2026. Maßgeblich ist der frühere Berliner Kalendertag aus IMAP-Datum und
auswertbarem Versanddatum. Ohne beide Angaben keine Ablage bei gesetzter Grenze.
Auch verknüpfte Nachrichten müssen die Grenze erfüllen. Nach Datumsänderungen
werden beide Ordner neu geprüft. Vorhandene Drive-Dateien bleiben erhalten.
Beim Start ergänzt das Schema die beiden Datumsspalten und setzt einmalig den
Boswellia-Stichtag. Weitere Altprojekte behalten bis zur Auswahl den gesamten Zeitraum.
Keine lokalen Mailordner. Der Mailclient muss gesendete Kopien auf dem
Server speichern. Ein Teiltreffer in Betreff oder Nachrichtentext genügt.
Message-ID, In-Reply-To und References verbinden den Verlauf in beide
Richtungen. Kein Anhangsscan und keine KI-Verarbeitung. Der Index enthält
Hashes, Fundstellen und Treffer, keine Mailtexte. Bytegleiche Originale
werden je Projekt einmal abgelegt. Vor dem Hochladen reserviert Krautl
dauerhaft eine Drive-ID. Nach Abbruch prüft es dieselbe ID und die Prüfsumme.
Eine Pause stoppt nach dem laufenden Arbeitsschritt. Die Ablage ist kein
Spiegel, Löschungen werden nicht übertragen und abgeschlossene Uploads
nicht regelmäßig erneut geprüft.

#### Google Drive für Erik verbinden

1. In einem eigenen Google-Cloud-Projekt die Drive API aktivieren, den
   OAuth-Zustimmungsbildschirm einrichten und einen OAuth-Client vom Typ
   Desktop-App anlegen. Für den Dauerbetrieb keinen externen Testmodus
   verwenden. Client-JSON außerhalb des Repositories herunterladen.
2. Auf Eriks PC aus dem Projektverzeichnis ausführen. Im Browser Eriks
   eigenes Google-Konto wählen. Die Freigabe ist auf `drive.file` begrenzt.

   ```powershell
   .\.venv\Scripts\python.exe -m pip install "google-auth-oauthlib>=1.2,<2"
   .\.venv\Scripts\python.exe -m scripts.einkauf_drive_einrichten "$HOME\Downloads\client_secret.json"
   ```

3. Der Assistent erstellt einen privaten Ordner Einkauf in Meine Ablage.
   Diesen bei Bedarf unter einen privaten Ordner dreikraut verschieben.
   Die vier Werte aus `~/.krautl-einkauf.env` sicher in die Serverdatei
   `/opt/app/krautl/.env` übernehmen (EINKAUF_CLIENT_ID, EINKAUF_CLIENT_SECRET,
   EINKAUF_REFRESH_TOKEN und EINKAUF_ORDNER_ID). Keine Geheimnisse in
   Chat, Git oder Logs. App und Worker mit neuer Umgebung neu erstellen.
4. In Einkauf letzten Erfolg und Drive-Link prüfen. Das Ziel lautet
   `Einkauf/<Projekt>/Emails`. Beide Richtungen liegen zusammen als
   vollständige EML mit Anhängen vor. Projektordner und Emails nicht
   umbenennen oder verschieben. Der Ordner Einkauf ist für
   `wzwuppertal@googlemail.com` mit Leserechten freigegeben. Google liefert
   hierfür den Alias `wzwuppertal@gmail.com`. Unterordner,
   zukünftige Projekte und Dateien erben diese Freigabe. Krautl akzeptiert
   nur den Eigentümer und optional dieses eine Lesekonto. Andere Konten,
   Gruppen, Linkfreigaben, erweiterte oder unklare Rechte sperren die Ablage
   am geprüften Ziel. Der Abgleich erteilt selbst keine Freigaben.

### Gesendete Antworten

Der Reiter **Gesendet** zeigt versendete Antworten auch nach Abschluss der
ursprünglichen Anfrage. Die Suche erfasst Namen, Empfänger, Betreff und
Antworttext; neueste Antworten stehen zuerst. Im Aktionslog zeigt die
Mailansicht ebenfalls die gespeicherten Antworten. Die bisherigen Rollen-
und Mailzugriffsrechte gelten auch für Suche, Ansicht, Download und Ablage.

Ältere Antworten werden aus `entwurf.text_final` angezeigt. Für sie sind
vollständige Mailkopien und damalige Anhänge nicht gespeichert; Empfänger
und Betreff werden aus der Anfrage abgeleitet und entsprechend gekennzeichnet.
Es werden keine alten Antworten erneut versendet oder als vollständige EML
rekonstruiert.

Ab dieser Erweiterung speichert KRAUTL nach erfolgreicher SMTP-Übergabe die
Nachricht einschließlich Message-ID, Datum, Empfänger und Anhängen in der
neuen Tabelle `versandkopie`. Sie wird beim App-Start automatisch angelegt.
Die vollständige Nachricht lässt sich in **Gesendet** als EML herunterladen.
„An Mailserver übergeben“ bestätigt die SMTP-Annahme, nicht die Zustellung
beim Empfänger.

Ein Hintergrundjob prüft alle 30 Sekunden ausstehende Kopien und legt sie im
Gesendet-Ordner des Absenderpostfachs (ersatzweise Servicepostfach) ab.
Der Ordner wird bevorzugt über die IMAP-Markierung `\Sent` erkannt, sonst
über gängige Ordnernamen. Bei uneindeutiger Erkennung kann in `.env` der
exakte vorhandene Ordner mit `IMAP_SERVICE_SENT_FOLDER` angegeben werden.
Es werden keine neuen Mailordner angelegt.

Versand und Ablage sind getrennt: Ein IMAP-Fehler nimmt den erfolgreichen
Versand nicht zurück. KRAUTL zeigt den Ablagefehler an und versucht die Ablage
nach mindestens fünf Minuten erneut (höchstens zehn automatische Versuche).
**Kopie in Gesendet ablegen** ermöglicht einen weiteren manuellen Versuch.
Die Message-ID-Prüfung verhindert doppelte Kopien bei Wiederholung; eine
erneute Ablage verschickt niemals erneut eine Kundenmail. Ausstehende
Kopien bleiben über App-Neustarts erhalten.

Gezielte Tests: `python -m unittest tests.test_gesendete_antworten
tests.test_mail_versand tests.test_antwortentwuerfe tests.test_berechtigungen`.

### Google-Merchant-Center-FAQ-Zusatzfeed

Unter **Wissensdatenbank → Google-FAQ-Feed** stehen Feed-URL, letzte erfolgreiche
Generierung, Produkt-/Q&A-Zahlen, Warnungen und die Produktvorschau bereit.
Im FAQ-Editor wählt **„Ergänzt die Artikelbeschreibung“** einen Eintrag für diesen
Feed aus. In der FAQ-Übersicht und der Google-Produktvorschau lässt sich dieselbe
Auswahl direkt über **„Für Google ausgewählt“** ändern. Sie wird sofort gespeichert;
der Haken ist bei Auswahl grün hinterlegt. Nur dieses Feld wird dabei geändert.
Das Feld `include_in_google_product_qa` ist bei bestehenden und neuen
FAQs standardmäßig `false`. Die eigene Schemaergänzung läuft beim App-Start
idempotent; sie ändert keine vorhandenen Freigaben oder Texte.

Der Feed ist ohne Anmeldung unter
`https://krautl.erikschweitzer.de/feeds/google-product-faq.tsv` erreichbar.
Allein der Haken bestimmt die Auswahl für Google. FAQ-Status (auch `entwurf`
oder `veraltet`) sowie die Aktiv-Merkmale von FAQ und Produkt beeinflussen sie
nicht. Ohne Haken erscheint ein FAQ in der Vorschau als „Nicht ausgewählt“;
das ist keine Warnung. Ausgewählte FAQs benötigen eine Produktzuordnung und
eine gültige Artikelnummer und müssen die folgenden Google-Limits einhalten.
`id` entspricht der Artikelnummer einschließlich führender Nullen; die ID muss
im Google-Hauptfeed identisch sein. Allgemeine FAQs werden nicht exportiert.
Der bestehende JTL-HTML-Export bleibt unabhängig vom neuen Feld unverändert.

**Format und Grenzen:** UTF-8 ohne BOM, eine TSV-Zeile je Produkt, nur die Spalten
`id` und `question_and_answer`. Q&A werden als `"Frage":"Antwort","Frage":"Antwort"`
serialisiert, innere Anführungszeichen verdoppelt, Backslashes unverändert
übernommen. Keine zusätzliche CSV-Quotierung um die gesamte Q&A-Zelle.
HTML/unterstützte Markdown-Formatierung werden in Plaintext umgewandelt;
Tabs und Zeilenumbrüche werden Leerzeichen. Pro Produkt höchstens 30 Paare,
je Frage/Antwort höchstens 1.000 Unicode-Zeichen. Das Gesamtlimit von 10.000
wird vorsichtig einschließlich Gruppentrennzeichen, Quotes und deren Escaping
geprüft. Reihenfolge: FAQ-Sortierung, danach FAQ-ID. Ungültige oder überzählige
Einträge werden vollständig ausgelassen und in Warnungen/Vorschau erklärt;
Quelltexte werden niemals gekürzt oder verändert. Ohne geeignete FAQs enthält
der Feed nur die Kopfzeile und liefert HTTP 200.

Nach erfolgreichen FAQ-/Produktänderungen über die Oberfläche wird der Feed
sofort geprüft und bei Änderungen neu erzeugt. Ein Hintergrundabgleich alle
30 Sekunden erfasst zusätzlich Importskripte und direkte Datenbankänderungen.
Jeder öffentliche Abruf prüft ebenfalls den aktuellen Stand. Die Datei wird
über eine temporäre Datei im selben Verzeichnis, `fsync` und `os.replace`
atomar ausgetauscht. Docker speichert sie dauerhaft im Volume `krautl_feeds`
unter `/app/var/feeds/google-product-faq.tsv`. Standardpfad lokal: `var/feeds`;
optional per `GOOGLE_PRODUCT_QA_DIR` umstellbar (Volume dann ebenfalls anpassen).
Die Generatoren werden im bestehenden einzelnen Uvicorn-Prozess serialisiert.
Beim Neustart wird neu generiert. Bei einem Fehler bleibt die alte Datei
erhalten; der öffentliche Endpunkt liefert 503 statt möglicherweise inzwischen
zurückgezogener Inhalte. Die Oberfläche zeigt den Fehler und den letzten
erfolgreichen Stand. Es gibt weder Merchant-Center-API noch SFTP/JTL-Anbindung.

Geschützte Verwaltungsendpunkte unter `/api`:
`GET /google-product-qa`, `POST /google-product-qa/generieren`,
`GET /produkte/{id}/google-product-qa`. Nur der exakte TSV-Pfad ist öffentlich.
Google ruft den Zusatzfeed nach dem im Merchant Center eingerichteten Zeitplan
ab; die lokale Neuerzeugung stößt keinen Google-Abruf an.

Quellen (geprüft am 04.10.2026):
[Q&A-Spezifikation](https://support.google.com/merchants/answer/17085211),
[TSV-Quotierung](https://support.google.com/merchants/answer/14998273),
[ID-Spezifikation](https://support.google.com/merchants/answer/6324405).

Deployment dieser Erweiterung (Schema vor dem neuen Worker ergänzen):

```sh
cd /opt/app/krautl
git pull --ff-only origin main
docker compose build app frontend
docker compose run --rm --no-deps app python -m scripts.migrate_google_product_qa
docker compose up -d --wait app worker frontend
curl --fail --show-error https://krautl.erikschweitzer.de/feeds/google-product-faq.tsv
```

Gezielte Tests (mit `requirements.txt` sowie `aiosqlite`, `httpx` und unter
Windows `tzdata`): `python -m unittest tests.test_google_product_qa tests.test_wissensbasis`.

### Erstinstallation

1. Dieses Verzeichnis auf den Server bringen (`git clone`).
2. `cp .env.example .env` und dort die echten Werte eintragen:
   IMAP-Zugangsdaten je Postfach, `OPENAI_API_KEY`,
   `DROPBOX_ACCESS_TOKEN`,
   `POSTGRES_PASSWORD` — **niemals in den Chat einfügen, niemals committen.**
3. `docker compose up -d --build` — startet Datenbank, API und Frontend/Caddy.
4. Einmalig die Klassifikationstabelle importieren (im laufenden `app`-Container):
   `docker compose exec app python -m scripts.import_klassifikationen data/mail-klassifikationen.csv`
5. Einmalig die Zeitzonen-Migration ausführen (bestehende Zeitstempel-Spalten
   auf `timestamptz` umstellen, sonst zeigt die Oberfläche falsche Uhrzeiten):
   `docker compose exec app python -m scripts.migrate_zeitzone`
6. Einmalig die Aufgaben-Migration ausführen. Sie ergänzt geordnete
   Aufgabenlisten, setzt vor alle bisherigen `MAIL_VERSCHIEBEN`-Aufgaben eine
   Bestätigung und übernimmt offene Bestandsmails:
   `docker compose exec app python -m scripts.migrate_aufgaben`
7. Für die Rechnungsverarbeitung einmalig das Schema ergänzen und den
   Klassifikationskatalog neu importieren:
   `docker compose exec app python -m scripts.migrate_rechnungen`
   `docker compose exec app python -m scripts.import_klassifikationen data/mail-klassifikationen.csv`
   Spam-Kategorien benötigen keine Bestätigung. Nach Einführung dieser Regel
   werden bereits vorhandene Spam-Aufgaben einmalig bereinigt:
   `docker compose exec app python -m scripts.entferne_spam_bestaetigungen`
   Alle übrigen Mails benötigen eine Bestätigung; vorhandene Bestandsmails
   werden einmalig nachgezogen:
   `docker compose exec app python -m scripts.synchronisiere_bestaetigungen`
8. Einmalig die Wissensbasis anlegen. Die Migration ergänzt Produkte,
   Produktfamilien, Wissenseinträge, produktbezogene FAQ und übernimmt das
   bisherige `data/fallwissen.md` sowie die Regeln zur Erkennung von
   Vertriebskanälen aus Auftragsnummern als sichtbare, freigegebene Einträge.
   Die Migration ist wiederholbar und ergänzt dabei fehlende Einträge:
   `docker compose exec app python -m scripts.migrate_wissensbasis`
9. Einmalig die rollenbasierte Mail-Zuständigkeit ergänzen. Bestehende Mails
   werden aus der aktuellen Rollen-Matrix initialisiert:
   `docker compose run --rm app python -m scripts.migrate_mail_zustaendigkeit`
10. Der `frontend`-Dienst bindet TLS/Domain **nicht** selbst — er lauscht nur
   intern auf Host-Port `8081`. Läuft davor bereits ein eigener Reverse Proxy
   (z. B. bei Elestio), muss dessen Domain-Routing auf Port `8081` dieses
   Servers zeigen. Ohne eigenen vorgeschalteten Proxy reicht ein simpler
   Reverse Proxy (Caddy/nginx) mit eigener Domain + TLS vor Port `8081`.

Der minütliche Mail-Abruf läuft danach automatisch im separaten
`worker`-Container. Er ist weder von einem geöffneten Browser noch von
Webseitenaufrufen abhängig. Alle Container verwenden `restart: unless-stopped`
und starten daher nach einem Server-/Docker-Neustart oder Prozessabsturz
automatisch wieder.

Nach dem ersten Abruf eines Postfachs verwendet der Worker die fortlaufenden
IMAP-UIDs statt des Gelesen-Status. Eine neue Mail wird dadurch auch dann
erfasst, wenn Betterbird oder eine serverseitige Regel sie vor dem nächsten
Minutenabruf bereits als gelesen markiert.

Der aktuelle Zustand ist über `/api/health` beziehungsweise intern über
`http://127.0.0.1:8000/health` sichtbar. `mail_worker.laeuft` zeigt ein
höchstens fünf Minuten altes technisches Lebenszeichen. `mail_worker.aktiv`
ist nur nach einem ebenso aktuellen, vollständig erfolgreichen Abruf `true`;
Abruffehler erscheinen dadurch nicht mehr irreführend als grüner Zustand.

### Automatische Wiederherstellung auf dem Produktivserver

Die Docker-Restart-Policy startet abgestürzte vorhandene Container neu, kann
aber einen entfernten oder bei einem Deployment nicht angelegten Container
nicht zurückbringen. Ergänzend prüft deshalb ein systemd-Timer alle zwei
Minuten die Dienste `db`, `app`, `worker` und `frontend`. Fehlende oder
gestoppte Dienste werden mit Docker Compose wiederhergestellt; als `unhealthy`
markierte Dienste werden neu gestartet. Frontend und Mail-Worker besitzen
dafür eigene Healthchecks; ein festhängender Worker wird so ebenfalls erkannt.

Der Wächter wird auf dem Server einmalig installiert:

```bash
cd /opt/app/krautl
sudo install -m 0644 ops/krautl-guardian.service /etc/systemd/system/krautl-guardian.service
sudo install -m 0644 ops/krautl-guardian.timer /etc/systemd/system/krautl-guardian.timer
sudo systemctl daemon-reload
sudo systemctl enable --now krautl-guardian.timer
sudo systemctl start krautl-guardian.service
systemctl status krautl-guardian.timer --no-pager
journalctl -u krautl-guardian.service -n 30 --no-pager
```

Für eine geplante vollständige Abschaltung muss der Timer vorher mit
`sudo systemctl stop krautl-guardian.timer` angehalten werden. Nach der Wartung
wird er mit `sudo systemctl start krautl-guardian.timer` wieder aktiviert.

Jede sichtbare Mail kann unabhängig von ihrer Klassifikation manuell als
**Erledigt** markiert werden. Sie verschwindet dann aus der Krautl-Arbeitsliste,
bleibt im IMAP-Postfach aber unverändert erhalten; offene Krautl-Aufgaben werden
abgebrochen und der Vorgang protokolliert. **Mail löschen** ist davon klar
getrennt und versucht zusätzlich, die Nachricht dauerhaft aus IMAP zu löschen.

## Bekannt fehlend / bewusst noch nicht eingebunden

- Für das Verschieben von Rechnungen müssen `IMAP_ERIK_HOST`,
  `IMAP_ERIK_USER` und `IMAP_ERIK_PASSWORD` auf dem Server gesetzt sein.
- Antwortentwürfe können manuell aus der Mailansicht oder automatisch über die
  Klassifikationsaufgabe **Antwortvorschlag erstellen** erzeugt werden. Grundlage
  sind `data/stilprofil.md`, die passend ausgewählten freigegebenen Wissens-
  und FAQ-Einträge sowie die jeweilige Mail.
  Fehlende betriebliche Fakten werden nicht erfunden, sondern zur menschlichen
  Bearbeitung markiert.
- Wenn ein Mensch einen KI-Antwortentwurf fachlich verändert und versendet,
  prüft Krautl auf wiederverwendbaren Wissenszuwachs. Höchstens ein kompakter
  Wissens- oder FAQ-Vorschlag entsteht; er bleibt stets ein Entwurf und wird
  nie automatisch veröffentlicht.
- Vor jedem SMTP-Versand
  prüft die KI den finalen Text auf Vollständigkeit und offene Prüfhinweise.
  Die Prüfung darf denselben Entwurf höchstens zweimal blockieren; der dritte
  ausdrückliche Freigabeversuch versendet ohne eine weitere KI-Prüfung.
  Die Antwort wird ausschließlich an die Absenderadresse der Kundenmail
  gesendet. Dafür müssen `SMTP_SERVICE_HOST`, `SMTP_SERVICE_PORT`,
  `SMTP_SERVICE_USER` und
  `SMTP_SERVICE_PASSWORD` gesetzt sein.
- Alle fachlichen API-Funktionen erfordern eine persönliche Krautl-Anmeldung.
  `erik` ist Admin; `gursewak`, `ludwig`, `aneta` und `micha` gehören zur
  Sachbearbeitung.
  Passwörter stehen ausschließlich in den Elestio-Umgebungsvariablen
  `KRAUTL_PASSWORD_ERIK`, `KRAUTL_PASSWORD_GURSEWAK` und
  `KRAUTL_PASSWORD_LUDWIG`, `KRAUTL_PASSWORD_ANETA` sowie `KRAUTL_PASSWORD_MICHA`.
  `KRAUTL_SESSION_SECRET` signiert die
  Anmeldesitzungen und muss ein langes zufälliges Geheimnis sein.
- Beim Versand ergänzt Krautl abhängig vom angemeldeten Nutzer automatisch
  Name, gegebenenfalls `Auszubildender` und die gemeinsame
  dreikraut-Geschäftssignatur. Der freigebende Nutzer wird im Aktionslog
  protokolliert.
- Die Klassifikation erkennt die Hauptsprache eingehender Mails. Fremdsprachige
  Nachrichten werden im Original und zusätzlich als deutsche Arbeitsübersetzung
  angezeigt. Bereits vorhandene Mails werden beim ersten Öffnen nachgezogen.
  Antwortvorschläge und manuelle Entwürfe bleiben für die interne Bearbeitung
  immer deutsch. Erst nach der finalen Freigabe und unmittelbar vor SMTP wird
  die Antwort in die Originalsprache übersetzt. Krautl speichert sowohl die
  freigegebene deutsche als auch die tatsächlich versendete Fassung.
- Nach dem ersten Deployment dieser Fremdsprachenfunktion muss einmalig
  `python -m scripts.migrate_uebersetzungen` im App-Container ausgeführt werden,
  bevor App und Worker mit dem neuen Schema gestartet werden.
- Bestehende Klassifikationen lassen sich unter **Einstellungen →
  Mail-Klassifikationen** bearbeiten: Zielordner sowie eine geordnete Liste
  von Aufgaben. **Bestätigung einholen** ist dabei eine frei wählbare Aufgabe,
  keine fest eingebaute Pflicht. Neue Klassifikationen anlegen oder vorhandene
  löschen ist noch nicht über die Oberfläche möglich.
- **Audio transkribieren** ist als auswählbare Aufgabe implementiert. Sie muss
  vor **Mail verschieben** stehen, solange das Audio aus dem ursprünglichen
  IMAP-Posteingang geladen wird. Das Ergebnis wird als bereits gelesene Mail
  mit dem Präfix **[TRANSKRIPTION]** eingestellt und anschließend anhand des
  gesprochenen Kundenanliegens normal klassifiziert. Der technische Absender
  und das mitgesendete Originalaudio werden dabei als Klassifikationsmerkmale
  ausgeschlossen, damit weder INTERN_AUFGABEN noch eine erneute
  AUDIO_TRANSKRIBIEREN-Schleife entstehen. Bereits vom alten Schleifenschutz
  versteckte Transkripte nimmt einmalig
  `python -m scripts.klassifiziere_transkripte_nach` wieder auf.
  `OPENAI_API_KEY` ist erforderlich; das Modell kann optional mit
  `OPENAI_TRANSCRIPTION_MODEL` geändert werden. Die reine Gliederung und
  Formatierung übernimmt standardmäßig GPT-6 Luna;
  `OPENAI_FORMATTING_MODEL` kann dieses zweite Modell bei Bedarf überschreiben.
- Unter **Einstellungen → Rollen & Mailzugriff** legt ein Admin je
  Klassifikation fest, welche Mailarten Sachbearbeiter sehen und bearbeiten
  dürfen. Die Prüfung erfolgt auch im Backend für Posteingang, Bestätigungen,
  Kategoriekorrekturen, Antwortentwürfe, zugehörige Rechnungen und aus Mails
  abgeleitete Wissensvorschläge. Admins haben stets Zugriff auf alle Mailarten.
- Neue Mails aus dem IMAP-Postfach `erik@dreikraut.de` erscheinen direkt in
  Eriks Arbeitsliste. Für die übrigen Postfächer bestimmt die Rollen-Matrix
  die anfängliche Zuständigkeit. Über **Zuweisen** kann eine Mail anschließend
  exklusiv Erik als Admin oder der Sachbearbeitungsgruppe Guri, Ludwig und Aneta zugeordnet
  werden. Admins sehen standardmäßig nur ihre eigene Arbeitsliste und können
  zur Kontrolle auf **Alle Mails** wechseln. Zuweisungen werden im Aktionslog
  mit dem auslösenden Nutzer festgehalten.
- Von `dreikraut.de` selbst versendete Systemhinweise zu Lagerbeständen oder
  möglichen Adressfehlern gehören in `INTERN_AUFGABEN`. Sie warten nur auf
  Bestätigung und werden danach nach `service@dreikraut.de/Erledigt`
  verschoben. Die Kategorie wird einmalig mit
  `python -m scripts.aktualisiere_interne_aufgaben` angelegt beziehungsweise
  gezielt aktualisiert.
- Bestätiger-Ziele pro Aufgabe sind weiterhin nicht nach einzelnen Personen
  oder Rollen differenziert; innerhalb einer freigegebenen Mailart darf jeder
  Sachbearbeiter bestätigen.

Nach dem Deployment der Lieferanten-Kategorie `LIEFERANT_DIVERSES` wird die
gezielte Katalogänderung einmalig mit folgendem Befehl eingespielt. Dabei wird
`LIEFERANT_PREISAENDERUNG` entfernt, ohne die inzwischen im Frontend
bearbeiteten Aktionen anderer Kategorien anzutasten:

```bash
docker compose exec app python -m scripts.aktualisiere_lieferantenkategorien
```

Die beiden getrennten Shop-Apotheke-Kategorien für Bestellungen und wichtige
Plattformmeldungen werden nach dem entsprechenden Deployment einmalig so
eingespielt, ohne andere Klassifikationen zu überschreiben:

```bash
docker compose exec app python -m scripts.aktualisiere_shopapotheke_kategorien
```

Die feste Absenderregel für Anthropic-Systemmails und ihr Zielordner werden
gezielt und wiederholbar aktualisiert mit:

```bash
docker compose exec app python -m scripts.aktualisiere_anthropic_mailregel
```

Amazon-Mails bleiben grundsätzlich in den Amazon-Kategorien. Hinweise auf
eine nur im Seller Central bereitstehende Rechnung sind `AMAZON_STATUS`, eine
tatsächlich angehängte Rechnung bleibt in der Rechnungsverarbeitung. Nach dem
Deployment wird die Regel und die noch offene Beispielmail einmalig mit diesem
Befehl aktualisiert:

```bash
docker compose exec app python -m scripts.aktualisiere_amazon_regeln
```

Das verbindliche Ablaufwissen für normale Rücksendungen ohne Qualitätsmangel
wird gezielt und wiederholbar eingespielt mit:

```bash
docker compose exec app python -m scripts.aktualisiere_ruecksende_wissen
```

## Produktbezogene Wissensbasis und FAQ

Unter **Wissensdatenbank** werden vier Geltungsbereiche getrennt gepflegt:

1. **Allgemeines dreikraut-Wissen** — zum Beispiel Versand, Zahlung,
   Rückgabe, Bio-Zertifizierung und Unternehmensangaben.
2. **Abläufe & Fallwissen** — wiederkehrende betriebliche Fälle und die
   gewünschte Behandlung, unabhängig vom Schreibstil.
3. **Produktfamilie** — gemeinsames Rohstoffwissen, etwa zu Hagebutte,
   Weihrauch oder Kurkuma.
4. **Konkretes Produkt** — Zusammensetzung, Varianten, Herkunft,
   Verarbeitung, Anwendung, Pflichtangaben und typische Kundenfragen.

Der erste angelegte Testfall ist das Bio-Hagebuttenpulver, Artikelnummer
20810. Krautl erkennt das Produkt über Name, Artikelnummer und pflegbare
Suchbegriffe. Antwortentwurf und Versandkontrolle erhalten nur allgemeines
Wissen, Abläufe sowie das zur Mail passende Familien-/Produktwissen und FAQ.

Wissen und fertige FAQ-Formulierungen bleiben getrennt. Jeder Wissenseintrag
hat Quelle, Stand und Freigabestatus. Nur **freigegebene** Einträge gelangen in
KI-Antworten. Gesundheitsbezogene Aussagen können als sensibel markiert
werden und dürfen weder erfunden noch durch Umformulierung verstärkt werden.

FAQ werden in der Oberfläche als einfache Frage und Antwort bearbeitet. Jeder FAQ hat einen „Löschen“-Button; erst nach Bestätigung der Rückfrage wird der einzelne Eintrag dauerhaft entfernt. Der Google-Feed wird anschließend aktualisiert. Für
Absätze, Aufzählungen, `**Fettdruck**` und Weblinks ist kein HTML nötig. Für
jedes Produkt erzeugt **Aktuelles JTL-HTML kopieren** ausschließlich freigegebene,
aktive FAQ in einem vollständigen Schema.org-`FAQPage`-Accordion mit den bei dreikraut
verwendeten Bootstrap-/JTL-Attributen. Der bisherige Haken „Im aktuellen FAQ enthalten“
heißt jetzt **„In FAQ aufnehmen“**. In Übersicht und Editor gibt es nur diesen
Haken und die unabhängige Google-Auswahl; das FAQ-Status-Dropdown entfällt. Ohne
FAQ-Haken bleibt der Eintrag ein Entwurf. Intern setzt der Haken gemeinsam
`status=freigegeben` und `aktiv=true`, Abwählen setzt `entwurf` und `aktiv=false`.
Bestehende Exportauswahlen bleiben erhalten; hierfür ist keine neue Migration nötig.
Die Artikelnummer steht klein und fett ohne Präfix in Produktliste und FAQ-Überschrift.
Fehlende Nummern werden nicht als Platzhalter angezeigt. Beide Auswahlhaken stehen
links nebeneinander, „Löschen“ rechts. Der HTML-Block kann als Ganzes in JTL eingefügt werden.
Die einmalige Migration `python -m scripts.migrate_faq_freigabe` stellt bisher
aktive Entwürfe auf „freigegeben“, weil sie zur bisherigen Exportauswahl gehörten.
Inaktive und veraltete Einträge werden nicht freigegeben. Ein dauerhafter
Migrationsnachweis verhindert, dass spätere Entwürfe beim erneuten Ausführen
versehentlich freigegeben werden. Die Google-Auswahl bleibt unabhängig.
HTML muss nicht von Hand gepflegt werden.

Der JTL-Dauerabgleich läuft als separater Docker-Dienst `jtl-sync` über HTTPS.
Er prüft alle fünf Minuten den
ausgewählten FAQ-Export und überträgt nur geänderte Inhalte an gleiche Artikelnummern
und deren JTL-Varianten. Eigene ausgewählte Varianten-FAQ haben Vorrang. Unveränderte
Exporte verursachen keine JTL-Anfragen; das Entfernen der letzten FAQ leert die
beiden zuvor verwalteten deutschen Shopwerte. Sicherungen und bestätigte Stände
bleiben über Neustarts erhalten. Einrichtung, Vorschau und Fehlerbehandlung stehen
in [ops/jtl/README.md](ops/jtl/README.md).
Unter der Navigation zeigt Krautl den letzten Prüflauf und warnt bei Fehlern,
gesperrten Aufträgen oder 15 Minuten ohne abgeschlossenen Lauf. Details sind
aufklappbar; die Anzeige aktualisiert sich alle 30 Sekunden ohne Wawi-Zugriff.
Auf Nutzerwunsch erfolgt keine externe Benachrichtigung bei Serverausfall.

**Shop-Produkte aktualisieren** liest den derzeit sichtbaren Produktbestand
aus der öffentlichen JTL-Produktübersicht ein. Vorhandene Produkte werden über
Artikelnummer, Produktadresse oder Namen wiedererkannt; manuell gepflegte
Produktfamilien und Suchbegriffe bleiben erhalten. Der Abgleich verändert
keine Wissens- oder FAQ-Einträge.
Fehlt die Nummer in der Übersicht, liest der Import die eindeutige SKU aus der
Produktseite, einschließlich Bindestrichen und führenden Nullen. Bereits fehlende
Nummern lassen sich gezielt ergänzen, ohne andere Produktdaten zu ändern:
`docker compose run --rm --no-deps app python -m scripts.ergaenze_artikelnummern --anwenden`.
Ohne `--anwenden` zeigt der Befehl nur eine Vorschau. Vorhandene Nummern bleiben
erhalten; nicht eindeutige oder bereits belegte Nummern werden ausgelassen und gemeldet.

Als Test für die einmalige FAQ-Erstbefüllung können acht redaktionell zu prüfende
Entwürfe für die Chlorella-Presslinge eingespielt werden. Der Import arbeitet
nur, wenn dieses Produkt noch gar keine FAQ besitzt, lässt alle anderen
Produkte unberührt und veröffentlicht nichts automatisch:

```bash
docker compose exec app python -m scripts.importiere_chlorella_faq_entwuerfe
```

Die Fragen orientieren sich an typischen Kundenfragen und vergleichbaren
Angeboten. Die Antworten verwenden ausschließlich die dreikraut-Produktseite
und bei den allgemeinen Fragen zusätzlich ausgewiesene Verbraucherquellen.
Alle Einträge erhalten den Status **Entwurf** und müssen in Krautl einzeln
redaktionell geprüft und freigegeben werden.

Ein erneuter Lauf verändert keine vorhandenen Chlorella-FAQ. Sobald auch nur
ein FAQ-Eintrag für das Produkt vorhanden ist, wird der Import vollständig
übersprungen. Die Quellen bleiben intern im Feld **Quelle** erhalten.

Ein zweiter, davon vollständig getrennter Testimport legt acht FAQ-Entwürfe für
die **Thailändischen Riechkräuter dreikraut im Glas** an. Auch dieser Import
arbeitet nur bei einem vollständig leeren FAQ-Bestand des Produkts:

```bash
docker compose exec app python -m scripts.importiere_thailaendische_riechkraeuter_faq_entwuerfe
```

Die Konkurrenzrecherche dient hierbei ausschließlich zum Erkennen typischer
Fragen. Die sichtbaren Antworten beruhen auf den dreikraut-Produktangaben und
allgemeinen, unmittelbar produktbezogenen Anwendungshinweisen. Alle Einträge
werden als Entwurf angelegt und nicht automatisch veröffentlicht.

Nach dem Versand einer manuell veränderten Kundenantwort vergleicht Krautl
Kundenfrage, ursprünglichen KI-Entwurf, endgültige Antwort und vorhandenes
Wissen. Nur eine wirklich wiederverwendbare Ergänzung wird vorgeschlagen.
Unter **Vorschläge** kann sie verworfen oder als weiterhin unfertiger
Wissens-/FAQ-Entwurf übernommen und anschließend redaktionell freigegeben
werden.

Gruppenbezeichnungen sind produktbezogen und nicht auf ein starres Set
beschränkt. Vorhandene Gruppen werden beim Bearbeiten vorgeschlagen. Für das
Bio-Hagebuttenpulver übernimmt die Wissensbasis initial die 11 veröffentlichten
FAQ in den Gruppen **Herkunft & Qualität**, **Nährstoffe & Wirkung** und
**Anwendung & Praktisches** von der dreikraut-Produktseite. Ein erneuter Lauf
der Migration legt keine Dubletten an und überschreibt spätere redaktionelle
Änderungen nicht.

## Nächste Stabilisierungsschritte

1. Dropbox mit dauerhaft erneuerbarer Anmeldung konfigurieren
   (`DROPBOX_REFRESH_TOKEN`, `DROPBOX_APP_KEY`, `DROPBOX_APP_SECRET`) und
   einen echten Upload nach `/Rechnungen/{Jahr}/` prüfen.
2. Nach Behebung der Dropbox-Anmeldung fehlgeschlagene Rechnungsaufgaben mit
   `python -m scripts.wiederhole_rechnungen` kontrolliert wiederholen.
   Die Rechnungsauswertung liest alle Dokumentseiten und den aktuellen Mailtext.
   Aus Belegart, strukturiertem Zahlungsbefund und einem Originalzitat ergibt
   sich der Status. Das Zitat bleibt zur Erklärung sichtbar. Zahlungsoptionen,
   bloße Fälligkeit und unklare oder widersprüchliche Angaben sind kein Nachweis
   für automatischen Einzug oder bereits erfolgte Zahlung.
   Mahnungen referenzieren Nummer, Aussteller und gegebenenfalls das Datum der
   Originalrechnung. Ein Mahndatum dient höchstens zur Ablage. Eine neuere
   konkrete Mahnung kann eine angekündigte Automatik aufheben. Widerspricht sie
   einem gespeicherten Status „Bezahlt“, wird die Rechnung zur Prüfung sichtbar.
   Eine spätere manuelle Entscheidung bleibt maßgeblich. Alle Statuswerte können
   in der Rechnungsansicht korrigiert werden. **Offen** und **unklar** bleiben
   sichtbar.
3. Die korrigierte postfachübergreifende Verschiebefunktion mit echten Mails
   prüfen: genau eine Kopie im Ziel, Entfernung aus dem Ursprungsordner und
   nachvollziehbarer Eintrag im Aktionslog.
4. Einen mindestens 24-stündigen Dauerlauf beobachten: minütlicher Abruf,
   keine dauerhaft hängenden Aufgaben, keine Dubletten und keine lange
   Ladezeit der Oberfläche.
5. Die ersten Antwortvorschläge mit unterschiedlichen Mailtypen prüfen und
   daraus Prompt sowie Stilprofil behutsam verfeinern; anschließend die
   Produkt- und FAQ-Inhalte in der neuen Wissensdatenbank schrittweise füllen.

### Dropbox einmalig dauerhaft anmelden

Der in der Dropbox-App-Konsole erzeugbare `DROPBOX_ACCESS_TOKEN` ist nur ein
kurzlebiger Testzugang. Für Krautls unbeaufsichtigten Hintergrundbetrieb werden
stattdessen App Key, App Secret und ein dauerhaft wiederverwendbarer Refresh
Token verwendet.

1. In der Dropbox-App-Konsole bei der für Krautl angelegten App unter
   **Permissions** mindestens `files.content.write` und `files.content.read`
   aktivieren und die Änderung speichern. Die Schreibberechtigung wird zum
   Ablegen der Rechnungen benötigt, die Leseberechtigung für die geschützte
   Rechnungsansicht in Krautl.
2. **App key** und **App secret** aus den App-Einstellungen als
   `DROPBOX_APP_KEY` und `DROPBOX_APP_SECRET` in Elestio hinterlegen. Diese
   Werte niemals in Chat oder Git kopieren.
3. Den App-Container neu bauen/starten und darin den Anmelde-Assistenten
   ausführen:
   `docker compose exec app python -m scripts.dropbox_anmelden`
4. Den angezeigten Link im Browser öffnen, Dropbox-Zugriff erlauben und den
   einmaligen Code zurück in das Serverfenster kopieren.
5. Den danach ausgegebenen Wert in Elestio als `DROPBOX_REFRESH_TOKEN`
   hinterlegen. `DROPBOX_ACCESS_TOKEN` kann anschließend leer bleiben.
   Wird `files.content.read` erst später ergänzt, muss die Dropbox-Anmeldung
   erneut durchlaufen und der bisherige Refresh Token durch den neu
   ausgegebenen Wert ersetzt werden. Bereits gespeicherte Tokens erhalten
   nachträglich keine zusätzlichen Berechtigungen.
6. App-Container erneut starten. Danach eine fehlgeschlagene Rechnung gezielt
   wiederholen:
   `docker compose exec app python -m scripts.wiederhole_rechnungen`

Bei einer Dropbox-App mit Zugriffstyp **App folder** erscheint Krautls
`/Rechnungen/{Jahr}/` innerhalb des von Dropbox angelegten App-Ordners unter
`Apps/{Dropbox-App-Name}/Rechnungen/{Jahr}/`. Bei **Full Dropbox** liegt der
Ordner direkt im Dropbox-Hauptverzeichnis. Für Krautl genügt grundsätzlich
`App folder`; ein Vollzugriff ist nicht nötig.

### Historische Rechnungen nachholen

Der historische Rechnungslauf durchsucht ausschließlich den jeweiligen
`INBOX`-Ordner der vier operativen Postfächer `info`, `service`, `einkauf` und
`marketing`. Unterordner werden ausdrücklich nicht durchsucht. Zusätzlich zur
IMAP-Datumssuche wird das tatsächliche Eingangsdatum jeder gefundenen Nachricht
noch einmal lokal in Berliner Zeit geprüft. Die Nachrichten werden weder
verschoben noch gelöscht oder als gelesen markiert. Erkannte Rechnungen
erscheinen in Krautl, bleiben aber aus der Mail-Arbeitsliste ausgeblendet.

Für den vorbereiteten Zeitraum vom 1. Februar bis einschließlich 30. April
2026 und den Dropbox-App-Pfad `/Rechnungen/Eingang` genügt:

```bash
docker compose exec app python -m scripts.historische_rechnungen_importieren
```

Bei der Dropbox-App `krautl Elestio` entspricht das lokal dem synchronisierten
Ordner `Apps/krautl Elestio/Rechnungen/Eingang`. Der Lauf ist wiederholbar:
Message-IDs, Rechnungsmerkmale und deterministische Dateinamen verhindern
zusätzliche Rechnungsdatensätze und Dateikopien. Erfolgreiche Importe und als
Nicht-Rechnung erkannte Anhänge werden als Fortschritt gespeichert und bei
einem Fortsetzungslauf nicht erneut per KI analysiert. Mit
`--erneut-pruefen` kann diese Sperre für einen bewussten Kontrolllauf
übergangen werden. Abweichende Zeiträume und Zielordner lassen sich mit
`--start`, `--ende-einschliesslich` und `--zielordner` angeben. Nach fünf
aufeinanderfolgenden Abruf- oder Verarbeitungsfehlern bricht das Skript
kontrolliert ab, damit eine fehlerhafte Konfiguration nicht den gesamten
Posteingang mit Fehlversuchen durchläuft. Standardmäßig laufen zwei
Rechnungsanalysen gleichzeitig. `--parallelitaet 1` schaltet auf den
langsameren seriellen Betrieb zurück; Werte bis höchstens `4` sind möglich.

### FAQ aus Dokumenten übernehmen

Unter **Wissensdatenbank → FAQ → FAQ aus Dokument** können PDF, DOCX, ODT,
TXT, Markdown, CSV, JSON und HTML bis 10 MB ausgewertet werden. Andere Formate
vorher als PDF speichern. Textdateien sind auf 150.000 Zeichen begrenzt;
pro Dokument sind höchstens 100 Frage-Antwort-Paare vorgesehen. Die Auswertung
verwendet die OpenAI-Anbindung (`OPENAI_API_KEY`) und übermittelt
den Dokumentinhalt an die KI. Originaldateien werden nicht dauerhaft abgelegt.

Die Vorschau ordnet Produkte zuerst anhand der Artikelnummer zu (einschließlich
führender Nullen), nur ohne Artikelnummer anhand der ID, danach des exakten
Namens. Unbekannte oder mehrdeutige Artikelnummern erfordern manuelle Zuordnung.
Abweichende IDs/Namen werden angezeigt. Auswahl, Zuordnung, Rubrik, Frage und
Antwort sind vor dem Übernehmen bearbeitbar.

Die Übernahme legt ausschließlich Entwürfe an, zunächst mit `aktiv=false` und
`include_in_google_product_qa=false`. Nach Prüfung können sie im vorhandenen
FAQ-Editor freigegeben und damit aktiviert werden. Vorhandene Fragen desselben Produkts
(ohne Beachtung von Groß-/Kleinschreibung und äußerem Leerraum) werden übersprungen,
auch bei wiederholter Übernahme; vorhandene Antworten werden niemals überschrieben.
Die gesamte Auswahl wird vor dem Speichern validiert und in einer Transaktion
übernommen. Die Analyse selbst verändert keine FAQ.

### JTL-Cloud-Anbindung

Die eigene App-Registrierung und ein ausschließlich lesender Diagnose-Client sind
vorbereitet. Der automatische Schreibabgleich ist noch nicht implementiert oder
aktiviert. Einrichtung, bestätigte Zielattribute und offene Abnahme: siehe
[ops/jtl/README.md](ops/jtl/README.md).

### Inkasso: offene Rechnungen aus JTL-Shop und JTL-Wawi (Admins und Sachbearbeiter)

Der Hauptmenüpunkt **Inkasso** steht rechts neben **Rechnungen** Admins und Sachbearbeitern zur Verfügung. Alle Inkasso-Endpunkte prüfen diese Rollen und
antwortet mit `Cache-Control: no-store`. Die Übersicht zeigt Rechnungsdatum,
Rechnungsnummer, Kundenname aus der Rechnungsadresse, Bruttobetrag, offenen
Restbetrag, Kanal, Telefonnummern und Mahnsperre. Ein modales Pop-up in der
Bestellspalte zeigt Auftragsnummer, Datum, Auftragsbetrag sowie die zu dieser
Rechnung abgerechneten Positionen (Artikel, SKU, Menge, Einzelpreis brutto).
Bei Teilrechnungen ist dies keine vollständige Positionsliste des gesamten
Auftrags. Mehrere verknüpfte Aufträge werden einzeln angezeigt. Alle
Details stammen aus dem letzten erfolgreichen Import; Klicks fragen Wawi
nicht erneut ab. Telefonnummern aus den BillingAddress-Feldern PhoneNumber
und MobilePhoneNumber von Rechnung und Auftrag werden zusammengeführt,
Dopplungen entfernt. Mit erweitertem Lesezugang gezielter Kundenstammabruf bei fehlenden Nummern; fehlende Nummern
werden als "Keine Telefonnummer abgerufen" angezeigt. Alle vier gewünschten Spalten sind sortierbar,
standardmäßig Datum aufsteigend; 50 Zeilen pro Seite. Noch nicht fällige
Rechnungen sind enthalten. Es werden keine Mahnungen versendet und keine
Zahlungen oder Rechnungen in Wawi verändert.

Der Zahlungsartfilter bietet ausschließlich die vom Nutzer bestätigten IDs:
12 Rechnungskauf Apotheken (Standard), 14 Alliance Healthcare, 1 Bar,
2 Überweisung und 6 PayPal; dazu „Alle relevanten Zahlungsarten“.
Die IDs/Namen wurden per `GET /v1/paymentMethods` live mit HTTP 200 bestätigt.
Der Import speichert `InvoicePaymentDetails.PaymentMethodId` als
`zahlungsart_id`, ohne weitere Zahlungsarten-Abfragen. Der Dropdownfilter
wirkt lokal vor Sortierung/Paginierung und löscht keine Vorgänge aus dem
Bestand. Keine eigene Zahlungsartspalte. Bei alten Snapshots ohne diese IDs
bleibt die Liste mit Hinweis ungefiltert und der Filter bis zum nächsten
vollständigen Import deaktiviert. Bestehende Auswahl bleibt beim Polling erhalten.

**Auswahl aktualisieren:** Der Button übergibt genau die IDs des aktuellen
Zahlungsartfilters (alle Tabellenseiten, Anzahl am Button). Admins und Sachbearbeiter dürfen
`POST /inkasso/aktualisieren` verwenden. Zulässig sind ausschließlich aktuell
bekannte offene Rechnungen, maximal 5.000 IDs, doppelte IDs werden entfernt.
Die Web-App schreibt einen dauerhaften Auftrag nach `var/inkasso-auftraege/`;
sie erhält weiterhin weder Schreibzugriff auf den Rechnungsbestand noch den
Inkasso-Schlüssel. Dieser Ordner muss für App und Inkasso-Worker schreibbar sein
(0700, nur interne IDs/Status, in Git/Build ausgeschlossen).

Der dauerhafte Inkasso-Dienst prüft alle fünf Sekunden auf einen Auftrag und
arbeitet ihn unter derselben exklusiven Workersperre wie den Tageslauf ab.
Ein laufender Tageslauf wird zuerst beendet. Pro ausgewählter ID erfolgt nur
`GET /v1/invoices/{id}`; keine Rechnungslisten-, Kanal-, Positions- oder
Auftragsabfragen. Aktualisiert werden Rechnungs-/Zahlungsdaten einschließlich
Restbetrag und Zahlungsart. Bestehende Telefon-/Bestellinformationen bleiben
bei diesem gezielten Zahlungsabgleich erhalten. Gutschriften werden ausschließlich
in Wawi erfasst; der Abgleich liest den resultierenden `StillToPay`.
Ausgeglichene/stornierte Fälle verschwinden aus der offenen Liste und bleiben
im Archiv. Nicht ausgewählte Fälle bleiben unverändert. Alle Antworten werden
vor der atomaren Übernahme geprüft; ein Fehler erhält den gesamten vorherigen
Stand. Keine Änderung am globalen Datenstandsdatum oder 24-Stunden-Termin durch
Teilaktualisierungen. Der separate Auftragsstatus zeigt Zeitpunkt und Anzahl.
Nach einem Workerabbruch darf der rein lesende Auftrag wiederaufgenommen werden.
Während ein Auftrag wartet/läuft, wird kein zweiter angenommen. Der Browser
fragt dann den lokalen Status alle drei Sekunden ab, sonst weiterhin minütlich.

**Aufnahme und dauerhafter Bestand:** Neu aufgenommen werden ausschließlich offene
Rechnungen der bestätigten Kanäle dreikraut-Shop `2-2-1` und JTL-Wawi `1-1-0` mit Rechnungsdatum zwischen
heute minus zwölf Kalendermonaten und heute (jeweils einschließlich, Europe/Berlin;
29. Februar wird im Vorjahr auf den 28. Februar begrenzt). Einmal erfasste Fälle
werden unabhängig vom Alter weiter geprüft. Zahlung bzw. Storno entfernt sie
nur aus der offenen Übersicht; der Vorgang bleibt mit Abschlussstatus erhalten.
Auch abgeschlossene Fälle werden weiter gelesen, damit wieder geöffnete Beträge
nicht verloren gehen. Mahnsperren werden angezeigt und nicht als Zahlung gewertet.

**Vertrag der installierten API:** Am 21.10.2026 auf Wawi `2.1.1+Sha.6aebf42`
lesend bestätigt: `/v1/invoices`, Rechnungsdetails und `/lineitems` liefern HTTP
200 mit PascalCase-Feldern. Zahlungsfilter: `0=UnPayed`, `1=PartialPayed`,
`2=Payed`. 554 unbezahlte und 12.466 teilweise bezahlte Rechnungen wurden zu
jenem Zeitpunkt über alle Kanäle gemeldet. Diese Zahlen sind keine Shopzählung.
`/v2/sales-invoices` scheitert mit den erweiterten Leserechten dagegen an einem
serverseitigen Mappingfehler (`Error while compiling`, Request -> Query).
Die v1-Schemata stammen aus `/api/eazybusiness/swagger/v1/swagger.json`.

Der Tageslauf liest beide offenen Zahlungsgruppen vollständig, 100 pro Seite,
und prüft zusätzlich `StillToPay > 0` sowie `IsCancelled`. Der v1-Endpunkt
bietet keinen Rechnungsdatumfilter; ältere Kandidaten müssen daher technisch
mitgelesen werden, werden aber nicht neu gespeichert oder einem Shop zugeordnet.
Die Auftrags-IDs aus allen Rechnungspositionen führen über
`/v1/salesOrders/{salesOrderId}` zum `SalesChannelId`. Alle verknüpften Aufträge
müssen zu einem der beiden bestätigten Kanäle gehören. Shop und Wawi
dürfen gemeinsam vorkommen und werden beide angezeigt. Gemischte Rechnungen
mit weiteren Kanälen oder
fehlende Zuordnungen erzeugen einen Fehler statt eines geschätzten Filters.
`GET /v2/sales-channels` muss beide exakten IDs `2-2-1` und `1-1-0` je einmal mit dem live
bestätigten `type=0` liefern (Name: `JTL-Shop: dreikraut JTL-Shop`). Auch
`JTL-Wawi` hat dort `type=0`; der Typ allein ist daher kein Kanalfilter. Die
vorherige Annahme `type=1` wurde durch die Live-Ausgabe am 21.10.2026 widerlegt.
Die Live-Prüfung von RE315603 / AU433544 bestätigte eine Abweichung:
JTL-Wawi steht in der Kanalliste als `1-1-0`, der zugehörige v1-Auftrag
liefert `1-1-1`. Ausschließlich dieser explizite Alias wird auf `1-1-0`
abgebildet. Die ursprüngliche ID bleibt als `quellkanal_id` an der gespeicherten
Bestellübersicht erhalten. Keine Präfixerkennung; weitere IDs bleiben ausgeschlossen.
Kein Filter anhand von Rechnungsnummern oder `IsExternalInvoice`.

Bereits erfasste, nicht mehr in den offenen Zahlungsgruppen enthaltene Fälle
werden einzeln abgerufen. Abwesenheit oder HTTP 404 ist kein Zahlungsnachweis.
Fehlende Pflichtwerte, doppelte IDs, widersprüchliche Zahlungszustände und
unvollständige/veränderte Paginierung brechen den Lauf ab. Auftragslesungen werden
innerhalb eines Laufes wiederverwendet. Die API bietet dabei keinen transaktionalen
Snapshot: gleichzeitige Änderungen sind grundsätzlich möglich.

**Betrieb:** `inkasso-sync` (Profil `inkasso`) startet initial und danach einmal
je 24 Stunden. Ein Neustart löst innerhalb dieser Zeit keinen erneuten Abruf aus.
Ein Dateilock verhindert parallele Läufe; ein Lauf ist auf eine Stunde begrenzt.
`var/inkasso/stand.json` enthält den atomar gespeicherten Vorgangsbestand `faelle`,
die offene Liste `rechnungen` sowie Status und Zeitpunkte. Bei Fehlern bleibt der
letzte vollständige Bestand erhalten. Nach 25 Stunden warnt die Oberfläche vor
veralteten Daten. Das Archiv wird nicht an die Listen-API übertragen. Ohne ersten
Erfolg erscheint keine scheinbar leere Erfolgsliste. Keine Datenbankmigration.
Ein alter nichtleerer Snapshot ohne Vorgangsbestand wird nicht stillschweigend
verworfen; dafür wäre eine gesonderte Migration nötig. Bisher gab es keinen
bestätigten erfolgreichen produktiven Inkasso-Import.

**Separate dauerhafte App:** `krautl-inkasso`, Version `0.1.0`, nur
`invoices.read`, `salesorders.read`, `saleschannels.read`. Kein Zugriff auf den
FAQ-Key als Fallback. HTTPS-Ziel und CA werden weiterhin über `JTL_LOCAL_URL`
und `JTL_LOCAL_CA_FILE` konfiguriert. Schlüssel und Registrierungszustand liegen
unter `var/inkasso-zugang/` (Verzeichnis 0700, Dateien 0600), nur in den
Inkasso-Container eingebunden. Optionaler Containerpfad: `INKASSO_ZUGANG_DIR`.
Der gültige Zugang ist an App-ID, API-Ziel und bestätigte Scopes gebunden.
Beide Inkasso-Verzeichnisse gehören in die geschützte Serversicherung, niemals
in Git oder den Docker-Build. FAQ-App `krautl-lokal` und Werkel bleiben unverändert.
Die zwischenzeitliche Test-App `krautl-inkasso-test` bleibt bis zur erfolgreichen
Abnahme erhalten; ihre Zugangsdaten werden nicht automatisch übernommen/gelöscht.

**Bereitstellung und Registrierung (Serverkonsole):**

```bash
cd /opt/app/krautl &&
git remote set-url origin https://github.com/erikdreikraut/krautl.git &&
git switch main && git pull --ff-only origin main &&
mkdir -p var/inkasso var/inkasso-zugang var/inkasso-auftraege &&
chmod 700 var/inkasso var/inkasso-zugang var/inkasso-auftraege &&
docker compose build app frontend
```

FAQ-Dienst weiterlaufen lassen. Inkasso-Tagesdienst vor der Registrierung nicht
starten. In Wawi unter Admin -> App-Registrierung -> Hinzufügen bis
„Registrierung beginnen“ gehen und offen lassen, dann auf dem Linux-Server:

```bash
docker compose --profile inkasso run --rm --no-deps -T inkasso-sync python -m app.inkasso_zugang --anmelden
```

Nach HTTP 201 im Wawi-Assistenten die drei Leserechte bestätigen, als Benutzername
`krautl-inkasso` verwenden, Assistent abschließen. Danach:

```bash
docker compose --profile inkasso run --rm --no-deps -T inkasso-sync python -m app.inkasso_zugang --abholen &&
docker compose --profile inkasso run --rm --no-deps -T inkasso-sync python -m app.inkasso_zugang --pruefen
```

Die einmalige Schlüsselantwort wird vor jeder Auswertung dauerhaft gespeichert;
der Schlüssel erscheint nicht in der Konsole. Ein bestätigter Pending-Status
kann erneut abgefragt werden. Bei unklarem Ausgang wird kein POST/Schlüsselabruf
blind wiederholt. Fehlerantworten bleiben geschützt in den Registrierungsdateien.
Diese Dateien niemals zur Diagnose vollständig in Chat/Logs ausgeben. HTTP 409
bedeutet vorhandene App-ID. Die installierten `foreign`-PATCH/DELETE-Routen sind
als No-Op dokumentiert und dürfen nicht als erfolgreiche Rechteänderung gelten.

Nach erfolgreichen Leseprüfungen den einmaligen Import durchführen und prüfen:

```bash
docker compose stop inkasso-sync &&
docker compose --profile inkasso run --rm --no-deps -T inkasso-sync python -m app.inkasso_service --einmal
```

Nach erfolgreichem Import App und Frontend aktualisieren und Tagesdienst starten:

```bash
docker compose --profile inkasso up -d --no-deps app frontend inkasso-sync &&
docker compose logs --tail=40 inkasso-sync
```

Bisherige Serverabnahme: dauerhafte App registriert, alle drei Lesezugriffe
HTTP 200, erster Shop-Import erfolgreich (13.020 Kandidaten, zwei offene
Shoprechnungen; Nutzer hat diese Zahl bestätigt). Noch ausstehend: erweiterter
Import mit JTL-Wawi und Stichproben zu Kanal, Datum, Name, Gesamt-/Restbetrag,
Telefonnummern und Bestellübersicht. Zugriff als Admin und Sachbearbeiter sowie Ablehnung unbekannter Rollen prüfen. Lokal getesteter Code und ein Push sind kein Deployment.


### Lokale Inkasso-Hinweise

Die Hinweis-Spalte bietet ein fortlaufendes Protokoll im Popup. Vorhandene Einträge sind unveränderbar; neue Texte werden mit dem Button Hinzufügen gespeichert. Der Server ergänzt die angemeldete Nutzerkennung und einen UTC-Zeitstempel (Anzeige Europe/Berlin). Leere Einträge werden abgewiesen. Eine eindeutige Anfrage-ID verhindert doppelte Einträge beim Wiederholen derselben Speicheranfrage. Administratoren und Sachbearbeiter haben Zugriff. Bestehende Notizen bleiben unverändert erhalten und werden mangels historischer Metadaten ausdrücklich als Altbestand ohne Datum/Nutzer angezeigt. Die Wawi-Mahnsperre bleibt separat sichtbar.

Notizen liegen unabhängig vom JTL-Snapshot in `var/inkasso-notizen/notizen.sqlite3` (nur App-Mount; optional `INKASSO_NOTIZEN_DIR`). Das Verzeichnis in Backups aufnehmen; eine laufende SQLite-Datenbank mit der SQLite-Backup-Funktion sichern oder die App zuvor stoppen. Die Tabelle entsteht beim ersten Speichern, ohne separate Migration. Weder Tagesabgleich noch Auswahlaktualisierung überschreiben Hinweise; auch abgeschlossene Fälle behalten ihre Notiz. Es erfolgt kein Schreiben nach JTL.


### Erweiterter Inkasso-Lesezugang

Die Parallelregistrierung `krautl-inkasso-lesen` fordert `all.read`, `invoices.read`, `salesorders.read`, `saleschannels.read` und `customers.read` an. Die Annahme durch die installierte Wawi ist live zu bestätigen; `all.read` wird nicht als Ersatz für alle versionsabhängigen Einzelrechte vorausgesetzt. Keine Schreibrechte. FAQ und Werkel bleiben getrennt.

1. Neues App-Image bauen (`docker compose build app`). Mit `docker compose --profile inkasso run --rm --no-deps -T inkasso-sync python -m app.inkasso_zugang --erweitert --anmelden` einmalig anmelden.
2. In Wawi die neue Anwendung und deren Leserechte freigeben, Assistent abschließen.
3. Mit `docker compose --profile inkasso run --rm --no-deps -T inkasso-sync python -m app.inkasso_zugang --erweitert --abholen` den Schlüssel geschützt abholen. Dateien liegen separat unter `var/inkasso-zugang/lesezugang/`. Bei unklarem Ausgang nicht blind wiederholen.
4. `docker compose --profile inkasso run --rm --no-deps -T inkasso-sync python -m app.inkasso_zugang --aktivieren` prüft Verkaufskanäle, Rechnungen, Aufträge, eine Kundenseite und einen einzelnen Kunden. Erst nach Erfolg wird der aktive Zugang atomar ersetzt; vorher entsteht `zugang-vor-lesezugang.json` als Sicherung. Keine Kundendaten oder Schlüssel werden ausgegeben. Der alte Wawi-Zugang wird nicht gelöscht.
5. App/Frontend bauen und aktualisieren, Inkasso-Dienst mit neuem Image starten: `docker compose build app frontend` und `docker compose --profile inkasso up -d --no-deps app frontend inkasso-sync`. Danach kann Auswahl aktualisieren fehlende Telefonnummern gezielt ergänzen.

Telefon-Fallback: nur wenn Rechnung und gespeicherte Auftragsdaten keine Nummer enthalten, wird `/v1/customers/{CustomerId}` gelesen und dessen `BillingAddress` ausgewertet. Pro Lauf wird derselbe Kunde nur einmal abgefragt. Die Antwort-ID muss passen. Fehler brechen den Abgleich ohne Teilübernahme ab. Der alte Zugang bleibt kompatibel und versucht keinen unberechtigten Kundenabruf.


### Inkasso-Zuweisung an einzelne Nutzer

Die rechte Spalte Zuweisen ersetzt die Kanalspalte. Admins und Sachbearbeiter können jede erfasste Rechnung per Dropdown einem einzelnen aktiven Nutzer zuweisen oder die Zuweisung aufheben. Die Liste aller Rechnungen bleibt für beide Rollen sichtbar; die Zuordnung ist keine Zugriffssperre. Nur beim zugewiesenen Nutzer wird die Zeile blassrot markiert.

Die Tabelle `zuweisungen` in `var/inkasso-notizen/notizen.sqlite3` entsteht beim ersten Zuweisen automatisch. Wawi-Synchronisationen verändern sie nicht. Jede Zuweisung schreibt in derselben Transaktion einen Notizeintrag `Name zugewiesen` (beim Aufheben `Zuweisung aufgehoben`) mit serverseitiger Nutzerkennung und Zeitstempel. Gleichzeitige Änderungen werden durch eine Revision geschützt; bei HTTP 409 die neu geladene Zuordnung prüfen. Notizen und Zuweisungen gemeinsam sichern, wie oben für SQLite beschrieben. Keine separate Migration und keine neuen JTL-Rechte erforderlich.


### Nutzergruppe Grafik und Bilder

Micha Durst gehört zur Gruppe **Grafik**. Er startet direkt in der Wissensdatenbank
und darf dort Wissen, Produkte und FAQ weiterhin bearbeiten. Seine Navigation
enthält ausschließlich **Wissensdatenbank** und **Bilder**. Mailbasierte Vorschläge,
Eingang, Archiv, Rechnungen, Inkasso und Einstellungen sind für Grafik auch über
direkte API-Aufrufe gesperrt. Die Rolle wird bei jeder Anfrage aus der aktuellen
Nutzerkonfiguration gelesen; vorhandene Sitzungen erhalten keine alten Rechte.
Erik behält als Admin alle Bereiche einschließlich Bilder. Die Sachbearbeitung
bleibt unverändert; Micha ist dort und bei neuen Inkasso-Zuweisungen nicht mehr
wählbar. Historische Notizen und bestehende Zuweisungen bleiben erhalten.

**Bilder** enthält die unten beschriebene Shop-Bilderübersicht für Admin und Grafik.
Es ist keine Postgres-Datenmigration nötig. App und Frontend müssen mit
dem neuen Stand laufen. Die Elestio-Pipeline hat nachweislich bereits den
Dokumentationscommit `4cf9877` automatisch gebaut und ausgerollt; nach Push zuerst
Pipeline-Status prüfen und keinen parallelen manuellen Build starten.


### Shop-Bilderübersicht

Die Bilderverwaltung liest ausschließlich über die bestehende direkte Wawi-API
und den vorhandenen FAQ-Zugang (`JTL_LOCAL_*`, `krautl-lokal`). Der separate
Inkasso-Lesezugang lieferte beim Artikelabruf HTTP 403 und wird dafür nicht genutzt.
Er liest bei älteren API-Versionen ausschließlich die Verkaufskanalliste; sein
vorhandenes Zugangsverzeichnis wird dazu in die App schreibgeschützt eingebunden.
Keine Registrierung, Rechteänderung, Wawi-Schreiboperation oder fremde Bild-URL
wird automatisch ausgeführt. Artikel-/Bildleserechte müssen auf dem installierten
API-Stand verfügbar sein. Referenz: [JTL OpenAPI 2.1](https://developer.jtl-software.com/openapi/erp/2.1.json),
am 23.10.2026 gelesen: `GET /v2/items`, `GET /v2/items/{itemId}` und
`GET /v2/items/image-data/{imageId}` (JSON/Base64-Bilddaten).

- Manuell über **Aktualisieren** starten; das Öffnen und Polling der Liste liest
  ausschließlich den lokalen Stand. Keine geplanten Läufe. Innerhalb eines manuellen
  Laufs werden rein lesende Katalog-/Detailabrufe bei HTTP 500/502/503/504 oder
  Verbindungsfehlern höchstens dreimal versucht (2 und 4 Sekunden Pause).
- Vollständige paginierte Katalogprüfung; aktive Shop-Kandidaten über `isActive`
  und `isShopActive`, konkrete Aktivierung über
  `salesChannels.salesChannels[].salesChannelId=2-2-1` und `isActive=true`.
  Das bedeutet in Wawi für den Shop aktiviert, nicht eine zusätzliche Prüfung
  der aktuellen Live-Shop-Sichtbarkeit oder des Lagerbestands.
- Nur `images.saleschannelImages` für `saleschannelId=2-2-1`, nach `sortNumber`
  sortiert. Kein Ersatz durch allgemeine, Plattform- oder eBay-Bilder.
  Fehlt der Artikelblock `salesChannels` (installierter Stand vom 23.10.2026),
  prüft jeder Lauf einmal lesend `GET /v2/sales-channels`. Nur wenn `2-2-1`
  der einzige Shop ist, genügt der boolesche Katalogstatus `isShopActive`.
  Die installierte API meldet den Shop als Typ 0; daher werden Typ 1 sowie
  Kanäle mit `itemCapabilities.onlineShopActivation=true` berücksichtigt,
  außer POS (Typ 2). Mehrere Shops, unbekannte Typen oder unklare Daten brechen
  ab und erhalten den alten Bestand. Bildzuordnungen allein beweisen keine Aktivierung.
- Bildabruf: zunächst `/v2/items/image-data/{id}`; nur bei HTTP 404 die gelieferte
  Datei-URL verwenden. Erlaubt sind ausschließlich HTTPS, derselbe Host/Port wie
  die konfigurierte Wawi und `/api/eazybusiness/v2/file/{id}` mit derselben Bild-ID.
  Das am 23.10. beobachtete fehlerhafte Format
  `/v2/file/%7BblobId%7D%3Fversion=2/{id}` wird gezielt auf den Datei-Pfad
  mit Query-Parameter `version=2` normalisiert; vorhandene Abfragewerte bleiben
  erhalten. Keine Redirects, keine URL-/Token-Ausgabe oder Speicherung im Snapshot.
  Der erste Live-Dateiabruf ist bestätigt; ein späterer Abruf im Gesamtlauf
  liefert noch HTTP 400. Zur Eingrenzung alle sichtbaren Shop-Bilder lesend bis
  zum ersten Fehler prüfen: `docker compose exec -T app python -u -m scripts.pruefe_bilder_api --alle`.
  Die Diagnose nennt Artikel/Bildposition und eine begrenzte, bereinigte
  Serverantwort; sie veröffentlicht keinen Bestand und speichert keine Bilder.
- Eine Zeile je Artikelnummer, auch ohne Bilder; Varianten über `parentItemId`
  gruppieren, niemals über SKU-Präfixe. Bildvorschauen maximal 240×180 Pixel;
  Bilddateien bis 20 MB und 40 Megapixel, keine Originalbilder im Browser laden.
  Unveränderte Bilder mit bestätigter `modificationDate` aus lokalem Cache nutzen.
- **Ausblenden** im Artikel-Popup gilt für alle Admin-/Grafik-Nutzer. Die
  Einstellung wird separat vom Wawi-Snapshot mit Revision, Nutzer und Zeitpunkt
  gespeichert. **Ausgeblendete anzeigen** zeigt die gespeicherten Daten und
  erlaubt Wieder-Einblenden; aktualisiert wird erst beim nächsten manuellen Lauf.
  Der gemeinsame Katalogabruf enthält technisch weiterhin alle Katalogzeilen;
  ausgeblendete IDs erhalten keine Detail-/Bildabrufe oder Snapshot-Updates.
  Bereits laufende HTTP-Anfragen lassen sich nicht rückwirkend verhindern;
  nach Ausblendung werden deren Ergebnisse verworfen und keine Folgeabrufe gestartet.
- Einzelne nicht abrufbare Bilder (HTTP 400/404/410/422, ungültige Bilddaten oder
  überschrittene Bildgrößenlimits) bleiben mit Bildposition als Fehlerplatzhalter
  erhalten. Übrige Bilder/Artikel werden übernommen; der Lauf zeigt eine Warnung.
  Beim nächsten manuellen Aktualisieren werden fehlende Vorschauen erneut geladen,
  auch bei unveränderter Bildversion. Ausgeblendete Artikel bleiben ausgenommen.
  Rechte-, Netzwerk-, Bildserver- und Katalogfehler brechen weiterhin den Gesamtlauf ab.
  Ausnahme: Wiederholte HTTP 500/502/503/504 bei einzelnen Artikeldetails werden
  nach drei Versuchen übersprungen. Diese Artikel stehen separat unter
  „Artikel ungeprüft“; vorhandene Bilder bleiben unverändert, neue Artikel
  gelten als „Bildbestand noch unbekannt“. Der Rest des Katalogs wird verarbeitet.
  Solange ungeprüfte Artikel verbleiben, keine Bereinigung alter Artikel und
  keinen neuen vollständigen Erfolgszeitpunkt setzen. Nächster manueller Lauf
  prüft diese Artikel erneut und entfernt erledigte Hinweise.
- Ein OS-Lock verhindert parallele Aktualisierungen. Bei globalem Fehler, Versionsabweichung
  oder Unterbrechung bleiben gespeicherte Artikel und letzter vollständiger
  Erfolgszeitpunkt erhalten. Jeder vollständig verarbeitete Artikel wird
  revisionsgeschützt als sichtbarer Zwischenstand gespeichert; die Oberfläche
  kennzeichnet diesen ausdrücklich als unvollständig. Ungeprüfte alte Artikel
  bleiben erhalten, neue ungeprüfte Artikel können fehlen. Entfernte Artikel
  werden erst nach einem vollständig abgeschlossenen Lauf bereinigt.
  Ausblendungen werden nicht überschrieben. Laufzeitlimit eine Stunde.
- Lokale SQLite-Datei inklusive Vorschaubildern und Ausblendungen:
  `var/bilder/bilder.sqlite3`. Docker bindet sie dauerhaft nach `/app/var/bilder`
  ein und stellt der App das vorhandene TLS-Verzeichnis lesend bereit.
  SQLite konsistent über Backup-API oder bei gestoppter App sichern. Kein
  Löschen/Ersetzen dieses Verzeichnisses bei Deployments.

Nach abgeschlossenem automatischem Deployment einmal lesend prüfen:

```bash
cd /opt/app/krautl
docker compose exec -T app python -m scripts.pruefe_bilder_api
```

Der Befehl prüft einen nicht ausgeblendeten aktiven Shop-Artikel samt einem Bild
über den bestehenden FAQ-Zugang. Er schreibt nichts in Wawi und veröffentlicht
keinen Bilderbestand. Bei HTTP 403 keine neue Registrierung auf Verdacht: zuerst
Artikel-/Bildleserecht des vorhandenen Zugangs und installierte API-Version prüfen.
Erst danach in **Bilder → Aktualisieren** den ersten vollständigen Abruf starten.

Falls die automatische Pipeline nicht deployt und kein Lauf aktiv ist:

```bash
cd /opt/app/krautl &&
git remote set-url origin https://github.com/erikdreikraut/krautl.git &&
git checkout main &&
git pull --ff-only origin main &&
docker compose build app frontend &&
docker compose up -d --no-deps app frontend
```

Keine neue Wawi-App und keine Postgres-Migration notwendig. Neue SQLite-Tabellen
entstehen beim ersten Zugriff. Produktivnachweis steht bis zur erfolgreichen
API-Prüfung und dem ersten vollständigen manuellen Abruf aus.

Die Bilderübersicht bündelt Laufstatus, unvollständigen Bestand und die Anzahl
fehlender Bilder in einem Statusfeld. Technische Fehlermeldungen sind aufklappbar.
„Nur Artikel mit Bildfehlern“ filtert lokal, ohne einen Wawi-Abruf auszulösen;
der Filter für ausgeblendete Artikel bleibt unabhängig.

Bei einem Fehler der Artikeldetails gezielt nur die betreffende Artikelnummer
prüfen (Beispiel des am 23.10. beobachteten HTTP 500):

```bash
cd /opt/app/krautl
docker compose exec -T app python -u -m scripts.pruefe_bilder_api --artikel 20562-50
```

Die Prüfung liest den Katalog bis zum Treffer und dessen Details, keine Bilder.
Sie gibt bei Fehlern eine begrenzte, bereinigte Serverantwort aus und ändert
keinen Bestand. HTTP 500 allein erklärt die Ursache noch nicht; Bildfehler und
Artikel-Detailfehler nicht gleichsetzen.

### Ersatzvorschauen aus einem bestätigten JTL-Shop-Export

Für die ältere Wawi-API scheitern Original- und Vorschauabruf bei bestimmten
Dateinamen mit Umlauten/Sonderzeichen im Antwortheader. Wawi bleibt unverändert:
Fehlende Krautl-Vorschauen können aus einem Ameise-Export ergänzt werden.

1. In Ameise ausschließlich JTL-Shop wählen und die gewünschten Artikel mit allen
   Bildpositionen exportieren. CSV und exportierte Dateien zusammen aufbewahren.
2. Lokal vorbereiten:
   `python -m scripts.erstelle_bilder_vorschau EXPORT.csv VORSCHAU.json --jtl-shop-bestaetigt`.
   Das Werkzeug prüft Bilddateien, CSV-Dateigrößen und eindeutige Positionen;
   Originale bleiben unverändert. JPG, PNG und WebP werden unterstützt. Mehrere
   Artikel werden in einer Sammeldatei zusammengefasst; unvollständige Artikel
   werden mit Grund ausgelassen, niemals nur teilweise vorbereitet. Die Bestätigung ist erforderlich, weil die CSV
   den gewählten Verkaufskanal nicht selbst enthält.
3. Unter Bilder → „Ersatzvorschauen aus Shop-Export“ die JSON-Datei auswählen.
   Admin/Grafik dürfen importieren. Sammeldateien bis 20 MB werden im Browser
   nacheinander in Einzelartikel-Anfragen von maximal 1 MB aufgeteilt.
   Ein Ergebnisbericht nennt ergänzte Vorschauen und ausgelassene Artikel.
   Bei Verbindungs-/Serverfehlern stoppt der Import; erneutes Auswählen ist
   möglich, bereits vorhandene Vorschauen werden nicht überschrieben.
   Der Import sperrt gegen laufende Abgleiche und verlangt identische Positionsmengen.
   Ungeprüfte/ausgeblendete/unbekannte Artikel werden abgewiesen.
   Nur fehlerhafte Bilder ohne vorhandene Vorschau erhalten eine Ersatzvorschau.
   Sie wird an die aktuelle Bild-ID/Version gebunden, mit Nutzer/Zeit protokolliert
   und sichtbar als „Exportvorschau“ bezeichnet. Erfolgreiche Bilder bleiben erhalten.
4. Der nächste Abgleich versucht den normalen Download erneut. Bei erneutem
   individuellen Bildfehler bleibt die Ersatzvorschau nur bei identischer Bild-ID
   und Version erhalten. Ein erfolgreicher API-Abruf ersetzt sie. Der Import
   verändert weder den letzten vollständigen Abgleich noch die Wawi.

Testexport 23.10.2026: SKU 20810, acht Positionen, JTL-Shop-Filter vom Nutzer
bestätigt. Alle acht Dateien lokal gelesen und gegen die Größen der CSV geprüft.
Vorbereitete Datei lokal unter `var/bilder/20810-shop-vorschauen.json` (nicht in Git).
Noch kein Import in den Produktivbestand ausgeführt.

### Proforma-Belege im Rechnungseingang

Mitgesendete Proforma-Rechnungen (auch Pro-forma / Pro forma invoice) und
Vorausrechnungen gehören in Krautls Rechnungseingang. Die Dokumentauswertung
muss den konkreten Beleg bestätigen; die Bezeichnung allein bestimmt keinen
Zahlungsstatus. Reine Anfragen, Muster, Angebote und angekündigte spätere
Zusendungen bleiben davon getrennt.

Die Einkaufsschutzregel berücksichtigt eindeutige Proforma-Anhangsnamen und
darf bestätigte Rechnungsbelege nicht wegen gleichzeitiger Bestellbestätigung
zur Lieferanten-Auftragsbestätigung herabstufen. Bestehende Absenderregeln und
die Prüfung des tatsächlichen Anhangs bleiben aktiv.

Historische Fehlklassifikationen werden nicht pauschal neu verarbeitet.
Die konkrete Mail über „Ansehen“ öffnen und die Kategorie auf Rechnungseingang
korrigieren; der vorhandene Korrekturablauf legt die Rechnungsaufgabe an und
führt sie aus. Anschließend Rechnungsdatensatz und Dateiablage prüfen.
Der Screenshot vom 05.10. allein belegt die Fehlkategorie, aber nicht, ob
Modellentscheidung oder Einkaufsschutzregel im konkreten Fall ausschlaggebend war.


### Kategorien in der Bilderübersicht

Beim manuellen Bilderabgleich werden Artikel-Kategoriezuordnungen und aktive
Shop-Kategorien (`2-2-1`) lesend aus `/v2/categories` und den Kategoriedetails
übernommen. Die Überschriften zeigen Kategoriepfade (Standardnamen aus der Wawi)
in deren Sortierreihenfolge. Vater/Kinder bleiben zusammen; bei Mehrfachzuordnung
bestimmt die erste Kategorie des Vaters die Gruppe, weitere Zuordnungen stehen
beim Artikel. Ohne Vater-Kategorien dienen die Kategorien der sichtbaren Kinder.
Artikelzeilen haben keine umgebenden Boxen; Varianten bleiben eingerückt.
Bestehende Bestände erhalten Kategorien beim nächsten manuellen Abgleich.
Fehlende API-Unterstützung oder Leserechte werden als fehlende Kategoriezuordnung
angezeigt und verhindern den Bilderabruf nicht; keine automatische Rechteänderung.

Schemaquelle: https://developer.jtl-software.com/openapi/erp/2.1.json (23.10.2026).


### Großansicht und bestätigte Bildänderungen (26.10.2026)

Klick auf ein Thumbnail öffnet die Großansicht (maximal 1600×1200). Scheitert der
Originalabruf, wird ausdrücklich nur die kleine gespeicherte Vorschau angezeigt.
Das Plus am Zeilenende fügt ein Bild hinzu. JPG/PNG/WebP bis 20 MB/40 Megapixel
werden nach Vorschau und Bestätigung verlustfrei als PNG mit ASCII-Dateinamen
an die Wawi geschickt. Die aufbereitete Datei darf ebenfalls maximal 20 MB haben.

Admin/Grafik dürfen diese Aktionen auslösen. Seit 28.10.2026 gilt auf ausdrücklichen
Nutzerwunsch: „Bild austauschen“ soll die vorhandene Bilddatei in allen bisherigen
Kanälen ersetzen. Dieses Ziel ist noch nicht erreicht: Der bisherige v1 PATCH
`/v1/items/{Artikel-UUID}/images/{Bildnummer}` überträgt ImageData
und Filename mit SalesChannelId=2-2-1, ohne SortNumber. Die gesamte v1-Kanal- und
Positionsmenge einschließlich Kasse/eBay muss beim Rücklesen unverändert sein.
Die dekodierten Vorschaupixel müssen exakt passen; HTTP-Erfolg allein genügt nicht.
Die konkrete Semantik der installierten API wird beim produktiven Rücklesen geprüft;
abweichende Zuordnungen stoppen den Vorgang ohne weiteren Schreibversuch.

Vorher wird die Originaldatei in `bildsicherungen` gesichert. Der Live-Befund zeigt,
dass Wawi dabei eine andere Bildnummer im Shop zuordnet und im Standardbestand
ein zusätzliches Bild führen kann. v1-geführte Artikel verwenden lokale UUIDs als UI-Schlüssel
und zusätzlich die echte numerische `v1_id`; die lokalen Schlüssel werden niemals
als Blobkennung an Wawi geschickt. Großansicht, Aktualisierung, weitere Austausche,
Hinzufügen und Shop-Sortierung verwenden für diese Artikel v1. Die Shop-Sortierung
bleibt ausdrücklich auf den Shop beschränkt. Jeder einzelne Sortierschritt wird
vor Versand protokolliert und danach geprüft; unklare Schritte werden nicht wiederholt.

Das Plus legt weiterhin ein zusätzliches Shopbild an. Der bisherige v2-Abschluss
bleibt für noch nicht v1-geführte Artikel erhalten. Verwendet wird der bestehende
FAQ-Zugang, ohne stille Rechteänderungen. Bildschreibrechte können unabhängig vom
FAQ-Schreibrecht fehlen (403).

Alten unterbrochenen Austausch vorbereiten (nur lesen):
`docker compose exec -T app python -m scripts.repariere_bildaustausch_v1 1036`.
Mit `--ausfuehren` wird die bereits gespeicherte Datei einmalig auf das ursprüngliche
Bild übertragen. Erst nach bestätigtem Bildinhalt und unveränderten Zuordnungen darf
die pixelgenau identifizierte Zusatzkopie entfernt werden. Sie muss ausschließlich
in Shop/Standard verwendet werden und jeweils am Ende stehen. Der DELETE adressiert
nur diese Zusatzkopie, nie das gemeinsam genutzte Original. Beide Schreibversuche
werden vor Versand gesichert; Wiederholung des Befehls liest unklare Schritte nur
zurück. Bei nachgewiesener Fertigstellung wird Krautls Bestand über v1 aktualisiert.

Aufträge, aufbereitete Dateien und Vorher-/Zielzuordnungen werden dauerhaft in
`var/bilder/bilder.sqlite3` gespeichert. Dieselbe Auftrags-ID führt niemals zu
einem zweiten Schreibversuch. Bei unklarem Ausgang sperrt der Artikel weitere
Uploads; „Wawi-Stand prüfen“ liest ausschließlich. Nach unbestätigter Bildanlage
oder abweichender Zuordnung ist manuelle Prüfung erforderlich; diese erste
Version setzt mehrstufige, unterbrochene Vorgänge nicht automatisch fort.
Abgleiche/Importe und Uploads verwenden dieselbe Prozess-Dateisperre. Vor dem
Schreiben werden die Zuordnungen erneut gelesen, nachher vollständig verglichen
und die neue Vorschau geprüft. Die API bietet hier keine belegte atomare
Versionsbedingung: parallele externe Wawi-Bildbearbeitung während eines Uploads
vermeiden; es gibt kein automatisches Zurückschreiben bei Konflikten.

Status: „W“ = gespeicherter beziehungsweise durch Rücklesen bestätigter Wawi-Stand;
„…“ = Entwurf/laufend/ungeklärt; grüner Haken = Bilder und Reihenfolge zuletzt im
öffentlichen JTL-Shop geprüft. Die kleinen Tags stehen rechts unten; Details und
Prüfzeit stehen im Tooltip. Fehlende oder ungeprüfte Wawi-Vorschauen bleiben „?“.

Die App prüft automatisch lesend `https://dreikraut.de`: bis zu fünf fällige Artikel
pro Durchlauf, anschließend 30 Sekunden Pause. Nach einer in Krautl ausgelösten und
in Wawi bestätigten Änderung erfolgen Prüfungen nach 5, 10, 15 und 20 Minuten ab
Auftragserstellung; danach bei weiter ausstehender Veröffentlichung stündlich.
Eine neue Änderung startet diese Staffelung neu. Nach erfolgreicher Shop-Bestätigung
wechselt der Artikel zur täglichen Prüfung. Alle übrigen Artikel werden initial
einmal und danach alle 24 Stunden geprüft, auch bei Fehlern oder Abweichungen.
Die Taktung ist eine Fälligkeit; Warteschlange und Abrufdauer können sie verzögern.

Erledigte Änderungen bleiben dauerhaft als bestätigt vermerkt, damit eine spätere
externe Abweichung nicht erneut die schnelle Prüfung eines alten Auftrags aktiviert.
Bestätigungen sind an den exakten Bilderstand, die Positionen und das API-Ziel
gebunden und verfallen nach 24 Stunden ohne erfolgreiche Nachprüfung.
Ausgeblendete Artikel, ungeprüfte Wawi-Artikel und unklare/laufende Aufträge werden
übersprungen. Bei pausiertem Wawi-Shop-Abgleich bleibt „W“ bis zur Veröffentlichung.

Direkte Änderungen in Wawi sind erst nach Veröffentlichung im Shop als Abweichung
zum lokalen Krautl-Bestand erkennbar. Dieser Prüfer aktualisiert den Wawi-Snapshot
nicht automatisch: dafür den Bilderbestand in Krautl mit „Aktualisieren“ erneut
abrufen. Eine Shop-Abweichung beweist weder einen Wawi-Schreibfehler noch, dass die
lokal gespeicherten Bild-IDs zum veröffentlichten Shopbild gehören.

Die Zuordnung verwendet die exakte Artikelnummer auf der Shopseite; Varianten werden
über tatsächlich gefundene Variantenverweise des Vaterartikels gesucht. Canonical-URLs
allein reichen nicht. Verglichen wird nur die Hauptgalerie, inklusive Bildanzahl,
Hauptbild und Reihenfolge. Die Bildprüfung gleicht normalisierte Inhalte mit engen
Toleranzen und eindeutigem Abstand zu anderen Bildern ab. Sie ist ein konservativer
visueller Vergleich, kein byteidentischer Nachweis: ähnliche Motive, veränderte Zuschnitte
oder fehlende Vorschauen bleiben unbestätigt. Bilder werden mit frischem Cache-Schlüssel
abgerufen. Netzwerk- und Zuordnungsfehler erzeugen niemals einen grünen Haken.

Prüfergebnisse liegen in der automatisch angelegten Tabelle `shoppruefung` der
Bilder-SQLite-Datei. Eine eigene Prozesssperre verhindert parallele Shop-Prüfläufe;
öffentliche Abrufe blockieren keine Wawi-Bearbeitung. Es erfolgen keine Schreibzugriffe
auf Wawi oder Shop und kein automatischer Wawi-Gesamtabgleich.

Deployment: App und Frontend neu bauen; keine manuelle Datenmigration nötig.


### Bilderreihenfolge ändern

Thumbnails innerhalb einer Artikelzeile ziehen; alternativ den kleinen ↔-Griff
per Tab fokussieren und mit Pfeil links/rechts verschieben. Die Vorschau markiert
das erste Bild als Hauptbild. „Reihenfolge speichern“ überträgt die gesamte
Reihenfolge mit Positionen ab 1 und genau einem Hauptbild; „Verwerfen“ verwirft
den lokalen Entwurf. Zwischen verschiedenen Artikeln kann nicht verschoben werden.
Polling erhält den Entwurf; bei verändertem Bildbestand wird er gesperrt.
Während des Entwurfs sind Hinzufügen und Bildaustausch in dieser Zeile gesperrt.

POST `/bilder/{artikel_id}/reihenfolge` prüft Rolle, Artikelrevision, bisherige
Positionen/Hauptbild und exakte vollständige Bild-ID-Menge gegen lokalen und
frisch gelesenen Wawi-Stand. Der gespeicherte Auftrag schreibt ausschließlich
Bildzuordnungen per v2 PATCH, erhält alle anderen Kanäle und bestätigt durch
vollständiges Rücklesen. Keine Bilddateien werden neu hochgeladen; auch vorhandene
Exportvorschauen bleiben erhalten. Unklare Aufträge werden über die bestehende
Wawi-Prüfung nur lesend geprüft. Produktive Schreibabnahme weiterhin ausstehend.
Deployment wie Bild-Upload: App und Frontend neu bauen, keine manuelle Migration.


### Bilder: Vollständigkeit nachvollziehen

Abgleichhinweise erscheinen als kurze aufklappbare Statuszeile. Verfügbare
Exportvorschauen zählen nicht als fehlende Vorschauen. Unbestätigte Kategorien
bekommen keine pauschale Zwischenüberschrift. Einzelbild-/Reihenfolgeänderungen
verändern den Gesamtabgleichstatus nicht mehr; historische Abbrüche oder fehlende
Erfolgszeitpunkte werden nicht nachträglich ohne Nachweis korrigiert.

Rein lesende Prüfung auf dem Server:
`docker compose exec -T app python -m scripts.pruefe_bilder_vollstaendigkeit`.
Vergleicht nach Einzelshop-Prüfung den vollständigen aktuellen Katalog mit dem
lokalen Bestand, nennt fehlende Artikel, inzwischen nicht mehr aktive Artikel,
Ausblendungen und offene Detailprüfungen. Kein Bilddownload, keine Änderung am
Abgleichstatus. Artikelabdeckung beweist nicht die Vollständigkeit sämtlicher
Bilder oder deren tatsächliche Veröffentlichung im öffentlichen Shop.


### Bild-Schreibformat bei HTTP 400 eingrenzen

`scripts/pruefe_bilder_schreibformat.py` untersucht den zuletzt abgelehnten
Reihenfolgeauftrag aus dem lokalen Journal. Es liest den Quellartikel, prüft das
API-Ziel und verwendet ausschließlich eine abgeleitete Diagnose-ID mit dem
Artikel-Schlüssel 2147483647. **Vor jedem PATCH muss GET auf diese Diagnose-ID
404 oder HTTP 200 mit dem JSON-Wert `null` liefern.** Letzteres wurde für die
installierte Wawi 2.1.1 lesend bestätigt. Andere 200-Antworten bleiben gesperrt.
Liefert der leere Kontroll-PATCH weder 404 noch den beobachteten HTTP-500-Fehler
`Unknown Internal Error`, endet die Prüfung. Beim beobachteten 500-Kontrollwert
werden 400/422 und genau diese interne Fehlerantwort nur diagnostisch verglichen;
500 gilt niemals als erfolgreiche Verarbeitung. Danach werden Gesamtblock, Bildbereiche und einzelne Kanalgruppen getrennt
geprüft. Bestehende Artikel sind nie PATCH-Ziel; das Skript legt keine Artikel an
und verändert weder Krautl-Bestand noch Auftragsjournal. Es handelt sich dennoch
um API-PATCH-Requests auf eine nicht vorhandene ID, nicht um einen reinen Lesetest.
Unerwartete Antworten und Verbindungsfehler beenden den Lauf ohne Wiederholung.
Ein 404-Ergebnis ist nur ein Vergleich zum Kontrollrequest, kein Nachweis, dass
der entsprechende Body an einem echten Artikel korrekt und nebenwirkungsfrei wäre.

Nach HTTPS-Aktualisierung der Server-Arbeitskopie kann das Skript ohne Image-Neubau
im bestehenden App-Container ausgeführt werden (benötigt dessen aktuellen Bildercode):

```bash
cd /opt/app/krautl &&
docker compose exec -T app python - < scripts/pruefe_bilder_schreibformat.py
```

Falls das vermeintlich fehlende Diagnoseziel HTTP 200 liefert, die Prüfung nicht
lockern. Zunächst rein lesend die Antwortidentitäten vergleichen:
`docker compose exec -T app python - --nur-lesen < scripts/pruefe_bilder_schreibformat.py`.
Dieser Modus sendet ausschließlich GET für Quelle, bisheriges Diagnoseziel,
numerischen Schlüssel und eine zufällige UUID. Er zeigt nur Antworttyp/Feldnamen,
Artikel-ID, SKU und bereinigte Fehlerdetails, keine Bilder-URLs oder Zugangsdaten.


Bildkanal-Korrektur (27.10.2026): Der getrennte Formatvergleich isolierte
`saleschannelImages` / `9-7-8-0` (Kasse) als Auslöser des HTTP-400-Validierungsfehlers.
Der Nutzer hat diesen Kanal als irrelevant ausgeschlossen und JTL-Shop (`2-2-1`)
als Master-Bildkanal bestätigt. Der Schreibblock lässt deshalb ausschließlich
`9-7-8-0` weg; die Bestätigungsprüfung ignoriert diese Zuordnung ebenfalls, falls
Wawi sie weiterhin ausgibt. Das vollständige vorherige Bildabbild bleibt im
Auftragsjournal erhalten. Andere Kanalzuordnungen und Wawi-Standardbilder bleiben
in der Prüfung erhalten. Ob die Wawi ausgelassene Kassenzuordnungen erhält oder
entfernt, ist nicht zugesichert; diese sind ausdrücklich außerhalb des gewünschten
Bildbestands. Keine pauschale Übernahme der Shop-Reihenfolge in andere Kanäle.


### Automatischer Bilddienst (optional)

Der neue optionale Windows-Bilddienst für automatische Austauschaufträge aus
Krautl ist in [bridge/README.md](bridge/README.md) beschrieben. Er benötigt eine
einmalige Einrichtung und SQL-/Wawi-Abnahme; der Grafiker arbeitet danach nur
in Krautl. Standardmäßig bleibt die Brücke deaktiviert. Lokale Tests ersetzen
keine produktive Abnahme. Hinzufügen, Reihenfolge und Shopprüfung verwenden
weiterhin die bestehenden Abläufe.

### Einmaliger v1-Sortierversuch für einen ungeklärten Reihenfolgeauftrag

Nach dem Ausschluss des POS-Kanals wurde der v2-Bild-PATCH nicht mehr mit 400
abgelehnt, die Shop-Positionen blieben beim Rücklesen jedoch unverändert.
`scripts/repariere_bildreihenfolge_v1.py SKU` erlaubt deshalb einen gezielten
v1-PATCH **am echten Artikel**, ausschließlich für eine bereits beauftragte
Vertauschung zweier benachbarter Nebenbilder. Hauptbildwechsel und andere Änderungen
werden abgelehnt. Voraussetzungen: letzter Reihenfolgeauftrag ungeklärt, Artikel
sichtbar mit gleicher Revision, vollständiger Wawi-Bildstand entspricht noch dem
Auftrags-Ausgang, eindeutige v1-Shop-Bildkennungen an denselben Positionen.

Das Skript verwendet die gemeinsame Laufsperre und protokolliert den einmaligen
Versuch vor dem PATCH auf `/v1/items/{itemId}/images/{imageId}`. Der Body enthält
nur `SalesChannelId=2-2-1` und `SortNumber`. Keine Bilddatei wird hochgeladen oder
gelöscht. Nach der Antwort (auch bei Antwortverlust) erfolgt die vollständige
bestehende Rückleseprüfung. Nur das bestätigte Ziel übernimmt Krautl. Wiederholte
Aufrufe desselben Auftrags lesen ausschließlich nach und schreiben nie erneut.
Der lokale Test simuliert die Positionsverschiebung; die tatsächliche Wirkung der
installierten Wawi bleibt bis zum Live-Ergebnis offen.

Nach Aktualisierung der Server-Arbeitskopie ohne Container-Neubau ausführbar:

```bash
cd /opt/app/krautl &&
docker compose exec -T app python - 30501-002 < scripts/repariere_bildreihenfolge_v1.py
```

### Unterbrochener Bildaustausch: Zuordnung lesend untersuchen

Rechercheentscheidung 28.10.2026 (Konzept, noch keine Implementierung):

- Ein vorhandenes Bild 2729 ohne Bilddaten per PATCH in den bislang nicht
  zugeordneten Kanal 5-30-2 aufzunehmen, lieferte 404 und unveränderten Bestand.
  Das widerlegt diesen konkreten Weg, nicht jeden kanalweisen Bildaustausch.
  PATCH auf das dort tatsächlich vorhandene alte Bild 2488 mit neuen Bilddaten
  wäre ein anderer Ablauf; die Wirkung und Wiederverwendung der Bildnummer sind
  unbestätigt. Für vollständige Abdeckung fehlen außerdem eindeutige Plattform-
  und Kontokennungen für die mehrfachen v1-Standardzeilen.
- `zuordnungen()` bildet derzeit eine Menge. Gleiche v1-Zeilen verschwinden dabei.
  Diese Darstellung ist kein vollständiger Nachweis aller Plattformzuordnungen.
  Ein neuer Austauschplan benötigt echte Plattform-/Shop-/Kontokennungen und
  Positionen; unbekannte Zuordnungen dürfen nicht stillschweigend entfallen.
- Die native Wawi-Funktion „Ersetzen“ erhält laut JTL-Guide die Bildnummer.
  Der bisherige REST-PATCH ist nach Live-Befund nicht gleichbedeutend damit.
  Eine öffentlich dokumentierte gleichwertige Methode in JTLwawiExtern.dll wurde
  in der geprüften Dokumentation nicht gefunden; interne DLL-/SQL-Methoden sind
  deshalb keine bereits verfügbare Lösung.
- Strukturelle Alternative: Ein lokaler Windows-Helfer holt eindeutige Aufträge
  von Krautl per HTTPS, sichert den vollständigen Artikelbildbestand und bildet
  eine Zielmatrix aus Plattform/Konto, Position und Bildinhalt. In dieser Matrix
  wird nur das gewählte alte Bild durch den neuen Inhalt ersetzt. Andere Bilder,
  nicht aktivierte Kanäle und Reihenfolgen bleiben erhalten. Der Shop bleibt
  Auswahlkanal, seine gesamte Galerie wird nicht auf alle Kanäle kopiert.
- Als dokumentierter Schreibadapter kommt JTL-Ameise „Artikelbilder pro Plattform"
  mit gespeicherter Importvorlage infrage. Die CLI unterstützt Testmodus und Logs,
  ihre Verfügbarkeit hängt von der Edition ab. Das ist ein Kandidat, keine
  bestätigte Abnahme für Wawi 2.1.1 und alle angeschlossenen Kanäle. Zuerst auf
  isolierter Datenbankkopie alle Ausgabewege, eBay-Konten, SCX und Kasse prüfen.
  Die Löschoption des Imports kann alle Plattformzuordnungen des Artikels betreffen:
  niemals eine einzelne neue Datei mit pauschalem Löschen kombinieren. Vor einem
  eventuellen vollständigen Neuaufbau müssen alle Originale/Zuordnungen gesichert
  und der Wiederherstellungsweg geprüft sein; konkurrierende Abgleiche ausschließen.
- Ein möglicher Bestandsleser ist ein lokaler, versionsgeprüfter SQL-Lesezugang
  oder ein eigener Ameise-Export. Die konkrete Abfrage ist noch zu ermitteln;
  keine angenommenen Tabellen oder ungetesteten SQL-Schreibzugriffe verwenden.
- Erfolg wird anhand der Zielinhalte und Zuordnungen bestätigt, nicht allein
  anhand alter/neuer Bildnummern oder Prozess-Exitcode. Auftragsjournal und
  Wiederanlauf lesen nach unklarem Ausgang zuerst zurück. Die UI muss beobachteten
  Wawi-Stand, teilweise ausgeführten Austausch und Shopveröffentlichung trennen.
  Ein fehlgeschlagener Kanal darf nicht den bereits beobachteten Shopbildwechsel
  durch eine dauerhaft alte Vorschau verdecken.

Quellen: [Wawi-Bilder](https://guide.jtl-software.com/jtl-wawi/artikel/artikelstammdaten-bilder/),
[Ameise-Bildimport](https://guide.jtl-software.com/jtl-wawi/jtl-ameise/artikelbilder-importieren/),
[Ameise-CLI](https://guide.jtl-software.com/jtl-wawi/jtl-ameise/cmd-line-version/),
[eigene SQL-Leseexporte](https://guide.jtl-software.com/jtl-wawi/jtl-ameise/eigene-sqls-exportieren/).

Live-Befund vom 28.10.2026: Der v1-PATCH mit `ImageData` und
`SalesChannelId=2-2-1` hat beim Anchan-Auftrag nur die Shopzuordnung von Bild 2488
auf 2729 ersetzt. Andere Kanäle behalten 2488; 2729 wurde zusätzlich im
Standardkanal angelegt. Dieser Aufruf ist daher kein bestätigter Austausch über
alle Kanäle. Ein HTTP 201 bestätigt nicht den gewünschten Gesamtzustand.

`scripts/pruefe_bild_kanalzuordnung.py SKU --kanal KANAL` bereitet einen einzelnen
Zuordnungstest ohne Bilddaten vor. Mit `--ausfuehren` wird genau ein PATCH mit
der vorhandenen neuen Bildnummer, dem Zielkanal und der bisherigen Position
protokolliert und gesendet. Vorher muss der Bestand exakt zum bekannten
Shop-Austausch passen und das neue Bild pixelgleich sein. Wiederholungen lesen
nur zurück; auch Antwortverlust löst keinen weiteren PATCH aus. Das vollständige
Zuordnungsergebnis wird gegen das erwartete Ersetzen im einen Kanal geprüft.
Standardkanal `1-1-1` und eBay-Zuordnungen mit zusätzlicher Kontokennung sind
ausgeschlossen. Der Gesamtauftrag bleibt ungeklärt; keine automatische Löschung.
Das tatsächliche Anlegen/Ersetzen einer Zuordnung durch diesen PATCH ist noch
nicht live bestätigt. Das Skript kann nach Git-Aktualisierung per Python-stdin
im bestehenden Container laufen; kein Build und keine Migration erforderlich.

Nach einer manuellen Wawi-Korrektur kann `python -m scripts.setze_bildauftrag_zurueck SKU --entfernt BILDNUMMER`
den Artikel gezielt in Krautl zurücksetzen. Das Skript prüft ausschließlich per GET,
dass die angegebene v1-Bildnummer nicht mehr am Artikel zugeordnet ist, und liest
die aktuellen Shopbilder samt Vorschauen neu ein. Offene Aufträge werden mit
Reset-Vermerk beendet; Journal und Originaldateien bleiben erhalten. Die lokale
Revision steigt, alte Shopbestätigungen werden verworfen. Beendete Reset-Aufträge
erscheinen nicht mehr als Bildstatus und dürfen nicht erneut repariert werden.
Andere Artikel bleiben unverändert. Anschließend die Bilderseite neu laden und
einen neuen Austausch beginnen. Dafür die App aktualisieren; keine manuelle
Datenmigration und kein Frontend-Neubau erforderlich.

`python -m scripts.pruefe_bild_upload_zuordnung SKU` prüft den neuesten gespeicherten
Uploadauftrag ohne Wawi-Schreibzugriffe: exakte dekodierte Vorschaupixel aller
v1-Artikelbilder (auch außerhalb des Shops) vergleichen, deren Kanalzuordnungen anzeigen und bei fehlender
v2-Blobkennung alternative Kennungen sowie UUIDs aus Dateipfaden ausgeben.
Signierte URL-Parameter, Originaldateipfade und Bilddaten werden nicht ausgegeben.
UUIDs in Dateipfaden sind nur Diagnosehinweise, keine bestätigten Schreibkennungen.
Bei fehlender v2-ID keine Kennung erfinden und das gemeinsam verwendete alte Bild
nicht über den unbeschränkten v1-DELETE-Endpunkt entfernen.
Bei v1-Austauschaufträgen werden zusätzlich fehlende und hinzugekommene Zuordnungen
gegen den gespeicherten Ausgangsstand ausgegeben. Zurückgesetzte Aufträge werden
übersprungen. Ein zweiter Abruf prüft, ob der Zuordnungsstand stabil blieb.
Eine abweichende Kanalzuordnung bleibt ein ungeklärter Auftrag, auch wenn der neue
Bildinhalt bereits bestätigt ist; diese beiden Befunde werden getrennt protokolliert.

Ohne Neubau direkt im bestehenden App-Container ausführbar:

```bash
cd /opt/app/krautl &&
docker compose exec -T app python - 1036 < scripts/pruefe_bild_upload_zuordnung.py
```


### OpenAI-Umstellung vom 04.11.2026

Alle Text-/Dokumentfunktionen verwenden `app/ki.py` und die OpenAI Responses API:
Mailklassifikation, Antwortentwürfe und deren Prüfung, Rechnungsanalyse (PDF/Bild),
FAQ-Dokumentimport, Wissensvorschläge, ausdrücklich angeforderte WhatsApp-Vorschläge,
Übersetzungen und Transkriptformatierung. Die Übermittlung dieser Datenkategorien
an OpenAI wurde ausdrücklich freigegeben. Versand und fachliche Freigaben bleiben
unverändert. Die bisherige OpenAI-Audiotranskription bleibt erhalten.

- `OPENAI_API_KEY` ist der einzige erforderliche KI-Schlüssel. Kein Anthropic-Fallback;
  ein noch vorhandener Anthropic-Schlüssel wird nicht mehr verwendet.
- `OPENAI_TEXT_MODEL=gpt-6.1-sol` für bisherige Sonnet-Aufgaben;
  `OPENAI_FAST_MODEL=gpt-6-luna` für Übersetzung und Formatierung.
  Optional `OPENAI_TRANSLATION_MODEL` und `OPENAI_FORMATTING_MODEL`.
  Alte Variablen `AUDIO_FORMATTING_MODEL` / `UEBERSETZUNGS_MODELL` entfallen.
- Reasoning `low`, separates Budget von 4096 Tokens zusätzlich zum bisherigen
  Ausgabelimit; unvollständige Antworten werden nicht übernommen. Strukturierte
  Antworten müssen exakt den angeforderten Funktionsnamen und das bisherige
  JSON-Schema erfüllen. Die Funktionen sind Ausgabeformate, keine externen Aktionen.
- `store=false`, keine SDK-Wiederholungen. Cache-Modus `explicit`, TTL `30m`:
  Systemanweisungen und Tool-Schema bilden den stabilen Präfix. Individuelle
  Mail-/Dokumentinhalte erhalten keinen Cache-Schreibmarker. Kurze Präfixe können
  unter der Mindestlänge bleiben. Keine garantierte Cache-Ersparnis.
- `KI provider=openai ...` protokolliert Modell, Input-/Output-/Cache-Tokens und Status,
  keine Inhalte oder Schlüssel. Guthaben gilt für das OpenAI-Projekt des Schlüssels;
  ein Modellaufruf prüft nicht dessen Guthabenhöhe.

Deployment (zuerst laufende Elestio-Pipeline abwarten; keine Migration erforderlich):

```bash
cd /opt/app/krautl &&
git remote set-url origin https://github.com/erikdreikraut/krautl.git &&
git pull --ff-only origin main &&
docker compose build app &&
docker compose up -d --no-deps --force-recreate app worker
```

Auch den Mail-Worker neu erstellen, damit dort keine alte Anthropic-Anbindung läuft.

Opt-in-Liveprüfung mit ausschließlich synthetischen Daten, ohne Speichern oder Versand:
`python -m scripts.pruefe_openai --ausfuehren`. Dieser Aufruf verursacht API-Kosten.
Die Erstabnahme umfasste beide Modelle, alle Textfunktionen, PNG-/PDF-Rechnungen
und Cache-Wiederverwendung (2393 von 2680 Input-Tokens beim Klassifikationsbeispiel).
Das ist ein technischer Test, keine Zusage zur langfristigen Trefferrate.


### Rechnungsoriginale beim Öffnen (09.12.2026)

Bei der Auswertung speichert `rechnung.originalanhaenge` den ursprünglichen
Dateinamen und SHA-256 jedes akzeptierten Rechnungsanhangs. „Ansehen“ öffnet nur
einen damit übereinstimmenden Inhalt; gleichnamige Begleitpapiere oder ein fehlender
Nummernsuffix führen nicht mehr zur Auswahl der ersten PDF. Bei Altbelegen ohne
Zuordnung wird der Mailanhang gegen den Dropbox-Inhaltshash der tatsächlich
abgelegten Rechnung geprüft (nur Metadatenabruf, keine erneute KI-Auswertung).
Ohne bestätigte Übereinstimmung wird ein Fehler statt einer Ersatzdatei angezeigt.
Manuelle Zahlungsentscheidungen bleiben unverändert.

Die additive JSON-Spalte wird beim Start von App und Worker unter der vorhandenen
PostgreSQL-Migrationssperre ergänzt; alternativ `python -m scripts.migrate_rechnungen`.
Nach bestätigtem Pipeline-Leerlauf gelten für diesen Backend-Stand:

```bash
cd /opt/app/krautl &&
git remote set-url origin https://github.com/erikdreikraut/krautl.git &&
git pull --ff-only origin main &&
docker compose build app &&
docker compose up -d --no-deps --force-recreate app worker
```

Keine Frontend-Änderung erforderlich. Den tatsächlichen Rollout und beide Dienste
prüfen, nicht allein den Git-Push. Bei aktiver Elestio-Pipeline keinen parallelen
manuellen Rollout starten.
