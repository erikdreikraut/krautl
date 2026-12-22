import { useCallback, useEffect, useImperativeHandle, useMemo, useState, useRef } from "react";
import {
  Search, ChevronDown, CheckCircle2, PenLine, Paperclip, X,
  Inbox as InboxIcon, Archive, Receipt, BookOpen, Check, FolderCog, Sparkles, Settings,
  LogOut, ShieldCheck, Trash2, UserRound, Eye, ArrowLeft, Lock, StickyNote, Image,
} from "lucide-react";
import { api } from "./api.js";
import { pruefhinweise } from "./pruefhinweise.js";
import { useWhatsAppEingang, WhatsAppChatPanel, WhatsAppArchiv } from "./WhatsAppView.jsx";
import logo from "./assets/krautl-logo.png";
import { WissensdatenbankViewNeu } from "./WissensdatenbankView.jsx";
import { GesendeteAntwortenView } from "./GesendeteAntwortenView.jsx";
import { InkassoView } from "./InkassoView.jsx";
import { EinkaufView } from "./EinkaufView.jsx";
import { ShoppingBag } from "lucide-react";
import { JtlSyncStatus } from "./JtlSyncStatus.jsx";
import { GrafikAnwendung } from "./GrafikAnwendung.jsx";
import { BilderView } from "./BilderView.jsx";

// Grün/Creme an den Logo-Farben ausgerichtet (#509B32 dunkelgrün,
// #FFFFD2 creme, #BEDC0F helles Blattgrün) — Amber/Rost bleiben als
// funktionale Signalfarben (Warnung/Fehler) unverändert.
const tokens = {
  paper: "#F8F6D9",
  paperRaised: "#FDFCEE",
  ink: "#242A1F",
  inkMuted: "#6C6F5F",
  line: "#DDD9C4",
  moss: "#4F9B2E",
  mossDeep: "#2C5A18",
  mossPale: "#E8F0C8",
  whatsappPale: "#E7F2FA",
  whatsappSelected: "#D5E8F5",
  whatsappBlue: "#366B8C",
  amber: "#B07B2E",
  amberPale: "#F3E7D2",
  rust: "#A5462F",
  rustPale: "#F1DED7",
  rustSelected: "#EACBC1",
};

const fontDisplay = { fontFamily: "'Source Serif 4', serif", fontWeight: 700 };
const fontSerif = { fontFamily: "'Source Serif 4', serif" };
const fontUI = { fontFamily: "'IBM Plex Sans', sans-serif" };
const fontMono = { fontFamily: "'IBM Plex Mono', monospace" };
const MAX_ANTWORTANHAENGE = 10;
const MAX_ANTWORTANHAENGE_BYTES = 18 * 1024 * 1024;
const MAIL_RESERVIERUNG_VERZOEGERUNG_MS = 3_000;
const MAIL_RESERVIERUNG_WIEDERHOLUNG_MS = [4_000, 8_000, 15_000];
const MAIL_RESERVIERUNG_HEARTBEAT_MS = 25_000;
const RESERVIERUNG_KURZNAMEN = {
  erik: "Erik",
  gursewak: "Guri",
  ludwig: "Ludwig",
  aneta: "Aneta",
  micha: "Micha",
};

function lesbareDateigroesse(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

// Feste Hauptkategorien-Namen kennen wir erst nach dem CSV-Import in die
// klassifikation-Tabelle — deshalb Farbe deterministisch aus dem Namen
// ableiten statt eine feste Zuordnungstabelle zu pflegen.
const FARB_ZYKLUS = [tokens.moss, tokens.amber, tokens.rust, tokens.inkMuted, tokens.mossDeep];
function farbeFuerKategorie(name) {
  if (!name) return tokens.inkMuted;
  let hash = 0;
  for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
  return FARB_ZYKLUS[hash % FARB_ZYKLUS.length];
}

// Immer Berlin anzeigen — dreikraut sitzt dort, unabhängig davon, wessen
// Rechner/Zeitzone gerade auf die Oberfläche zugreift.
const ZEITZONE = "Europe/Berlin";

function formatZeit(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", timeZone: ZEITZONE });
}

const BERLIN_TAG_FORMAT = new Intl.DateTimeFormat("de-DE", {
  timeZone: ZEITZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

function berlinTag(datum) {
  const teile = Object.fromEntries(
    BERLIN_TAG_FORMAT.formatToParts(datum)
      .filter((teil) => teil.type !== "literal")
      .map((teil) => [teil.type, Number(teil.value)])
  );
  return {
    jahr: teile.year,
    wert: Date.UTC(teile.year, teile.month - 1, teile.day),
  };
}

function formatMailZeit(iso, jetzt = new Date()) {
  if (!iso) return "";
  const datum = new Date(iso);
  if (Number.isNaN(datum.getTime())) return "";
  const mailTag = berlinTag(datum);
  const heute = berlinTag(jetzt);
  const tageAbstand = Math.round((heute.wert - mailTag.wert) / 86_400_000);
  const uhrzeit = formatZeit(iso);
  if (tageAbstand === 0) return uhrzeit;
  if (tageAbstand === 1) return `Gestern, ${uhrzeit}`;
  const datumsOptionen = {
    day: "2-digit",
    month: "2-digit",
    ...(mailTag.jahr === heute.jahr ? {} : { year: "numeric" }),
    timeZone: ZEITZONE,
  };
  return `${datum.toLocaleDateString("de-DE", datumsOptionen)}, ${uhrzeit}`;
}

function istDeutscheSprache(sprache) {
  const wert = String(sprache || "").trim().toLowerCase().replace("_", "-");
  return ["de", "de-de", "de-at", "de-ch", "deutsch", "german"].includes(wert);
}

function formatDatum(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString("de-DE", { timeZone: ZEITZONE });
}

function formatZeitpunkt(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", timeZone: ZEITZONE });
}

function formatRechnungseingang(iso) {
  if (!iso) return "–";
  return new Date(iso).toLocaleString("de-DE", {
    day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit", timeZone: ZEITZONE,
  });
}

function formatBetrag(wert, waehrung = "EUR") {
  if (wert == null) return "";
  return wert.toLocaleString("de-DE", { style: "currency", currency: waehrung || "EUR" });
}

// Festes Set von Aktion_IDs (siehe data/mail-klassifikationen.csv). Neue
// Aktionen brauchen jeweils eigenen Code in app/aufgaben.py — dies ist nur die
// Anzeige, welche davon aktuell tatsächlich etwas auslösen.
const AKTION_LABEL = {
  BESTAETIGUNG_EINHOLEN: "Erledigt-Klick verpflichtend",
  MAIL_VERSCHIEBEN: "Mail verschieben",
  RECHNUNG_VERWALTEN: "Rechnung verwalten",
  ANTWORTVORSCHLAG_ERSTELLEN: "Antwortvorschlag erstellen",
  LIEFERANTENMAIL_BEARBEITEN: "Lieferantenmail bearbeiten",
  MARKETINGMAIL_BEARBEITEN: "Marketingmail bearbeiten",
  AUDIO_TRANSKRIBIEREN: "Audio transkribieren",
  SYSTEMMELDUNG_BEARBEITEN: "Systemmeldung bearbeiten",
  RECHTSSACHE_BEARBEITEN: "Rechtssache bearbeiten",
};
const AKTIVE_AKTIONEN = new Set([
  "BESTAETIGUNG_EINHOLEN",
  "MAIL_VERSCHIEBEN",
  "RECHNUNG_VERWALTEN",
  "ANTWORTVORSCHLAG_ERSTELLEN",
  "AUDIO_TRANSKRIBIEREN",
]);
const EDITIERBARE_AKTIONEN = Object.keys(AKTION_LABEL).filter((aktion) =>
  AKTIVE_AKTIONEN.has(aktion)
);

const EREIGNIS_LABEL = {
  klassifiziert: "Klassifiziert",
  bestaetigt: "Erledigt (Pflichtschritt)",
  posteingang_bereinigt: "Posteingang bereinigt",
  verschoben: "Verschoben",
  verschieben_fehlgeschlagen: "Verschieben fehlgeschlagen",
  rechnung_mahnung_zugeordnet: "Mahnung einer Rechnung zugeordnet",
  rechnung_mahnung_widerspruch: "Mahnung widerspricht Zahlungsstatus",
  rechnung_verarbeitet: "Rechnung verarbeitet",
  rechnung_fehlgeschlagen: "Rechnung fehlgeschlagen",
  antwortvorschlag_erstellt: "Antwortvorschlag erstellt",
  antwortentwurf_erstellt: "Antwort begonnen",
  antwortvorschlag_fehlgeschlagen: "Antwortvorschlag fehlgeschlagen",
  antwort_pruefung_noetig: "Antwort noch nicht versandbereit",
  antwort_pruefung_uebersprungen: "KI-Prüfung übersprungen",
  antwort_versendet_test: "Testantwort an Mailserver übergeben",
  antwort_versendet: "Antwort an Mailserver übergeben",
  antwort_gesendet_abgelegt: "Kopie in Gesendet abgelegt",
  antwort_ablage_fehlgeschlagen: "Kopie in Gesendet fehlgeschlagen",
  antwort_versand_fehlgeschlagen: "Antwortversand fehlgeschlagen",
  wissensvorschlag_erstellt: "Wissensvorschlag erstellt",
  wissenspruefung_fehlgeschlagen: "Wissensprüfung fehlgeschlagen",
  audio_transkribiert: "Audio transkribiert",
  audio_transkription_fehlgeschlagen: "Audiotranskription fehlgeschlagen",
  rollenzugriff_geaendert: "Rollenzugriff geändert",
  klassifikation_geaendert: "Mail-Klassifikation geändert",
  klassifikation_korrigiert: "Kategorie korrigiert",
  rechnungsstatus_geaendert: "Rechnungsstatus geändert",
  antwortvorschlag_verworfen: "Antwortvorschlag verworfen",
  mail_uebersetzt: "Deutsche Arbeitsübersetzung erstellt",
  antwort_uebersetzung_fehlgeschlagen: "Antwortübersetzung fehlgeschlagen",
  mail_manuell_erledigt: "Manuell erledigt",
  mail_wiedervorlage: "Auf Wiedervorlage",
  mail_notiz_gespeichert: "Mailnotiz gespeichert",
  mail_notiz_geloescht: "Mailnotiz gelöscht",
  mail_geloescht: "Mail gelöscht",
  mail_loeschen_fehlgeschlagen: "Mail-Löschung fehlgeschlagen",
  mail_zugewiesen: "Mail zugewiesen",
};
function farbeFuerEreignis(ereignis) {
  if (ereignis.endsWith("fehlgeschlagen")) return tokens.rust;
  if (ereignis === "mail_geloescht") return tokens.rust;
  if (["verschoben", "bestaetigt", "rechnung_verarbeitet", "antwortvorschlag_erstellt", "antwortentwurf_erstellt", "antwort_versendet_test", "antwort_versendet", "audio_transkribiert", "wissensvorschlag_erstellt", "mail_uebersetzt", "mail_manuell_erledigt"].includes(ereignis)) return tokens.moss;
  return tokens.inkMuted;
}

function Badge({ label, color }) {
  return (
    <span className="inline-flex items-center pl-2 pr-2.5 py-1 text-xs shrink-0"
      style={{ ...fontMono, background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderLeft: `4px solid ${color}`, color: tokens.ink, letterSpacing: "0.02em" }}>
      {label}
    </span>
  );
}

function Konfidenz({ value }) {
  const color = value >= 0.85 ? tokens.moss : value >= 0.65 ? tokens.amber : tokens.rust;
  return (
    <div className="flex items-center gap-1.5">
      <div className="w-10 h-1.5 rounded-full overflow-hidden" style={{ background: tokens.line }}>
        <div className="h-full rounded-full" style={{ width: `${value * 100}%`, background: color }} />
      </div>
      <span style={{ ...fontMono, color: tokens.inkMuted, fontSize: "11px" }}>{Math.round(value * 100)}%</span>
    </div>
  );
}

function MailAnzahlTag({ anzahl, aktiv }) {
  if (!anzahl) return null;
  return (
    <span
      aria-label={`${anzahl} offene ${anzahl === 1 ? "Mail" : "Mails"}`}
      className="inline-flex items-center justify-center rounded-full"
      style={{
        minWidth: "17px",
        height: "17px",
        padding: "0 4px",
        ...fontMono,
        fontSize: "9px",
        fontWeight: 700,
        lineHeight: 1,
        background: aktiv ? "rgba(255, 255, 255, 0.22)" : tokens.mossPale,
        color: aktiv ? "#fff" : tokens.mossDeep,
        border: `1px solid ${aktiv ? "rgba(255, 255, 255, 0.38)" : tokens.moss}`,
      }}
    >
      {anzahl}
    </span>
  );
}

function formatMonatsauswahl(wert) {
  if (!/^\d{4}-\d{2}$/.test(wert || "")) return wert || "";
  const datum = new Date(`${wert}-01T12:00:00Z`);
  return datum.toLocaleDateString("de-DE", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}

function MailReservierungsTag({ reservierung, benutzername }) {
  if (!reservierung || reservierung.benutzername === benutzername) return null;
  const name = RESERVIERUNG_KURZNAMEN[reservierung.benutzername]
    || reservierung.name
    || "ANDERE PERSON";
  const hinweis = `Wird gerade von ${name} bearbeitet`;
  return (
    <span
      role="status"
      aria-label={hinweis}
      title={hinweis}
      className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full whitespace-nowrap"
      style={{
        ...fontMono,
        fontSize: "9px",
        fontWeight: 700,
        letterSpacing: "0.02em",
        color: tokens.rust,
        background: tokens.rustPale,
        border: `1px solid ${tokens.rust}`,
      }}
    >
      <Lock size={9} aria-hidden="true" />
      GESPERRT · {String(name).toUpperCase()}
    </span>
  );
}

function NavTab({ icon: Icon, label, mobileLabel = label, count, active, onClick, accent }) {
  return (
    <button onClick={onClick} className="flex items-center gap-2 px-3.5 py-2.5 relative"
      style={{ ...fontUI, fontSize: "13.5px", fontWeight: active ? 600 : 500, color: active ? tokens.mossDeep : tokens.inkMuted }}>
      <Icon size={15} />
      <span className="nav-label-desktop">{label}</span>
      <span className="nav-label-mobile">{mobileLabel}</span>
      {count != null && (
        <span className="px-1.5 rounded-full" style={{ ...fontMono, fontSize: "10.5px", background: accent ? tokens.amberPale : tokens.mossPale, color: accent ? tokens.amber : tokens.mossDeep }}>
          {count}
        </span>
      )}
      {active && <span className="absolute left-0 right-0" style={{ bottom: "-1px", height: "2px", background: tokens.mossDeep }} />}
    </button>
  );
}

const AUSWAHL_BUTTON_STIL = {
  ...fontUI,
  fontSize: "11.5px",
  color: tokens.inkMuted,
  border: `1px solid ${tokens.line}`,
  borderRadius: "6px",
  background: tokens.paperRaised,
};

function AuswahlMenue({ label, title, icon: Icon, wert, optionen, onWaehlen, deaktiviert, breite = "280px" }) {
  const [offen, setOffen] = useState(false);
  const container = useRef(null);

  useEffect(() => {
    if (!offen) return undefined;
    const ausserhalbSchliessen = (ereignis) => {
      if (!container.current?.contains(ereignis.target)) setOffen(false);
    };
    document.addEventListener("pointerdown", ausserhalbSchliessen);
    return () => document.removeEventListener("pointerdown", ausserhalbSchliessen);
  }, [offen]);

  useEffect(() => {
    if (deaktiviert) setOffen(false);
  }, [deaktiviert]);

  return (
    <div ref={container} className="relative">
      <button
        type="button"
        onClick={() => setOffen((alt) => !alt)}
        disabled={deaktiviert}
        title={title}
        aria-haspopup="menu"
        aria-expanded={offen}
        className="flex items-center gap-1.5 px-2.5 py-1.5 disabled:opacity-50"
        style={AUSWAHL_BUTTON_STIL}
      >
        {Icon && <Icon size={12} />}
        {label}
        <ChevronDown size={12} />
      </button>
      {offen && !deaktiviert && (
        <div
          role="menu"
          className="absolute right-0 top-full mt-1 py-1 overflow-y-auto auswahl-menue"
          style={{ width: breite, maxWidth: "calc(100vw - 24px)", maxHeight: "320px", zIndex: 50, background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "7px", boxShadow: "0 8px 22px rgba(36, 42, 31, 0.14)" }}
        >
          {optionen.map((option) => (
            <button
              type="button"
              role="menuitem"
              key={option.value}
              onClick={() => {
                setOffen(false);
                if (option.value !== wert) onWaehlen(option.value);
              }}
              className="w-full flex items-center justify-between gap-3 px-3 py-2 text-left hover:bg-[#E8F0C8]"
              style={{ ...fontUI, fontSize: "12px", color: tokens.ink }}
            >
              <span>{option.label}</span>
              {option.value === wert && <Check size={13} style={{ color: tokens.moss }} />}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

const WIEDERVORLAGE_OPTIONEN = [
  { value: "12h", label: "12 Stunden" },
  { value: "1d", label: "1 Tag" },
  { value: "2d", label: "2 Tage" },
  { value: "3d", label: "3 Tage" },
  { value: "1w", label: "1 Woche" },
  { value: "1m", label: "1 Monat" },
];

function KategorieKorrektur({ mail, katalog, onKorrigiert, onMeldung, deaktiviert = false }) {
  const [wird_gesendet, setWirdGesendet] = useState(false);

  async function korrigieren(neueId) {
    if (!neueId || neueId === mail.klassifikation_id) return;
    setWirdGesendet(true);
    try {
      await api.korrigiereKlassifikation(mail.id, neueId);
      await onKorrigiert();
    } catch (e) {
      onMeldung(`Kategorie konnte nicht geändert werden: ${e.message}`);
    } finally {
      setWirdGesendet(false);
    }
  }

  return (
    <AuswahlMenue
      label={wird_gesendet ? "Wird geändert …" : "Kategorie ändern"}
      title={deaktiviert ? "Mail wird gerade von einer anderen Person bearbeitet" : "Mail einer anderen Kategorie zuordnen"}
      wert={mail.klassifikation_id ?? ""}
      deaktiviert={deaktiviert || wird_gesendet}
      breite="390px"
      optionen={katalog.map((k) => ({
        value: k.klassifikation_id,
        label: `${k.klassifikation_id} — ${k.hauptkategorie} / ${k.unterkategorie}`,
      }))}
      onWaehlen={korrigieren}
    />
  );
}

function fehlenderRechnungsbeleg(aufgabenTyp, detail) {
  return aufgabenTyp === "RECHNUNG_VERWALTEN" && (
    detail === "Kein unterstützter Rechnungsanhang gefunden"
    || detail === "Anhänge enthalten laut Auswertung keine Rechnung"
  );
}

function ErledigtButton({ mail, onErledigt, onMeldung, deaktiviert = false }) {
  const [laeuft, setLaeuft] = useState(false);

  async function erledigen() {
    setLaeuft(true);
    try {
      const ergebnis = mail.bestaetigungErforderlich
        ? await api.mailBestaetigen(mail.id)
        : await api.mailErledigen(mail.id);
      if (ergebnis.status === "fehlgeschlagen" && !fehlenderRechnungsbeleg(ergebnis.aufgabe_typ, ergebnis.detail)) {
        onMeldung(`Automatik fehlgeschlagen: ${ergebnis.detail || "Unbekannter Fehler"}`);
      }
      await onErledigt(mail.id);
    } catch (e) {
      onMeldung(`Mail konnte nicht als erledigt markiert werden: ${e.message}`);
    } finally {
      setLaeuft(false);
    }
  }

  return (
    <button
      onClick={erledigen}
      disabled={deaktiviert || laeuft}
      title={
        deaktiviert
          ? "Mail wird gerade von einer anderen Person bearbeitet"
          : mail.bestaetigungErforderlich
          ? "Pflichtschritt bestätigen und vorgesehenen Ablauf fortsetzen"
          : "Mail in Krautl als erledigt markieren"
      }
      className="flex items-center gap-1.5 px-3 py-2 disabled:opacity-60"
      style={{ ...fontUI, fontSize: "13px", fontWeight: 600, color: "#fff", background: tokens.moss, borderRadius: "6px" }}
    >
      <Check size={14} /> {laeuft ? "Wird erledigt …" : "Erledigt"}
    </button>
  );
}

function StatusMeldung({ text, onSchliessen }) {
  if (!text) return null;
  return (
    <div
      role="alert"
      aria-live="assertive"
      className="status-meldung"
      style={{
        position: "fixed",
        right: "18px",
        bottom: "18px",
        zIndex: 1000,
        display: "flex",
        alignItems: "flex-start",
        gap: "12px",
        width: "min(430px, calc(100vw - 36px))",
        padding: "12px 14px",
        color: tokens.rust,
        background: tokens.rustPale,
        border: `1px solid ${tokens.rust}`,
        borderRadius: "8px",
        boxShadow: "0 8px 28px rgba(36, 42, 31, 0.18)",
        ...fontUI,
        fontSize: "12.5px",
        lineHeight: 1.45,
      }}
    >
      <span className="flex-1">{text}</span>
      <button
        type="button"
        onClick={onSchliessen}
        aria-label="Meldung schließen"
        title="Meldung schließen"
        style={{ color: tokens.rust, flexShrink: 0 }}
      >
        <X size={15} />
      </button>
    </div>
  );
}

function MailLoeschenButton({ mail, onGeloescht, deaktiviert = false }) {
  const [laeuft, setLaeuft] = useState(false);
  const [fehler, setFehler] = useState("");

  async function loeschen() {
    const bestaetigt = window.confirm(
      `Mail „${mail.betreff}“ wirklich dauerhaft aus dem Postfach löschen?\n\nDiese Aktion kann nicht rückgängig gemacht werden.`
    );
    if (!bestaetigt) return;
    setLaeuft(true);
    setFehler("");
    try {
      await api.mailLoeschen(mail.id);
      await onGeloescht(mail.id);
    } catch (e) {
      setFehler(e.message);
    } finally {
      setLaeuft(false);
    }
  }

  return (
    <div className="flex items-center gap-1.5">
      {fehler && <span title={fehler} style={{ ...fontUI, fontSize: "11px", color: tokens.rust }}>Löschen fehlgeschlagen</span>}
      <button
        onClick={loeschen}
        disabled={deaktiviert || laeuft}
        title={deaktiviert
          ? "Mail wird gerade von einer anderen Person bearbeitet"
          : laeuft ? "Mail wird gelöscht …" : "Mail dauerhaft aus dem Postfach löschen"}
        aria-label="Mail löschen"
        className="flex items-center justify-center w-8 h-8 disabled:opacity-50"
        style={{ color: tokens.rust, border: `1px solid ${tokens.rust}`, borderRadius: "6px", background: tokens.rustPale }}
      >
        <Trash2 size={13} />
      </button>
    </div>
  );
}

function ZuweisenButton({ mail, onZugewiesen, deaktiviert = false }) {
  const [laeuft, setLaeuft] = useState(false);
  const [fehler, setFehler] = useState("");

  async function zuweisen(rolle) {
    if (!rolle) return;
    setLaeuft(true);
    setFehler("");
    try {
      await api.mailZuweisen(mail.id, rolle);
      await onZugewiesen();
    } catch (e) {
      setFehler(e.message);
    } finally {
      setLaeuft(false);
    }
  }

  const aktuelleRolle = mail.zustaendigAdmin !== mail.zustaendigSachbearbeiter
    ? (mail.zustaendigAdmin ? "admin" : "sachbearbeiter")
    : "";
  return (
    <div className="flex items-center gap-1.5">
      {fehler && <span title={fehler} style={{ ...fontUI, fontSize: "11px", color: tokens.rust }}>Zuweisung fehlgeschlagen</span>}
      <AuswahlMenue
        label={laeuft ? "Wird zugewiesen …" : "Zuweisen"}
        title={`Derzeit zuständig: ${mail.zustaendigkeitLabel}`}
        icon={UserRound}
        wert={aktuelleRolle}
        deaktiviert={deaktiviert || laeuft}
        optionen={[
          ...(mail.zuweisbareRollen.includes("admin")
            ? [{ value: "admin", label: "Erik (Admin)" }]
            : []),
          ...(mail.zuweisbareRollen.includes("sachbearbeiter")
            ? [{ value: "sachbearbeiter", label: "Guri, Ludwig, Aneta (Sachbearbeitung)" }]
            : []),
        ]}
        onWaehlen={zuweisen}
      />
    </div>
  );
}

function MailNotizButton({ mail, onGespeichert, deaktiviert = false }) {
  const [offen, setOffen] = useState(false);
  const [text, setText] = useState(mail.notiz?.text || "");
  const [speichert, setSpeichert] = useState(false);
  const [fehler, setFehler] = useState("");
  const container = useRef(null);
  const notizVorhanden = Boolean(mail.notiz?.text);
  const ursprungstext = mail.notiz?.text || "";

  useEffect(() => {
    setOffen(false);
    setText(ursprungstext);
    setFehler("");
  }, [mail.id, ursprungstext]);

  useEffect(() => {
    if (!offen) return undefined;
    const ausserhalbSchliessen = (ereignis) => {
      if (!container.current?.contains(ereignis.target)) {
        setText(ursprungstext);
        setFehler("");
        setOffen(false);
      }
    };
    document.addEventListener("pointerdown", ausserhalbSchliessen);
    return () => document.removeEventListener("pointerdown", ausserhalbSchliessen);
  }, [offen, ursprungstext]);

  async function speichern(neuerText = text) {
    setSpeichert(true);
    setFehler("");
    try {
      const ergebnis = await api.mailNotizSpeichern(mail.id, neuerText);
      setText(ergebnis.notiz?.text || "");
      setOffen(false);
      await onGespeichert();
    } catch (e) {
      setFehler(e.message || "Notiz konnte nicht gespeichert werden.");
    } finally {
      setSpeichert(false);
    }
  }

  async function loeschen() {
    if (!window.confirm("Diese interne Notiz wirklich löschen?")) return;
    await speichern("");
  }

  function schliessen() {
    setText(ursprungstext);
    setFehler("");
    setOffen(false);
  }

  return (
    <div ref={container} className="relative">
      <button
        type="button"
        onClick={() => setOffen((alt) => !alt)}
        title={
          notizVorhanden
            ? "Interne Notiz zu dieser Mail anzeigen"
            : "Interne Notiz zu dieser Mail anlegen"
        }
        aria-haspopup="dialog"
        aria-expanded={offen}
        className="flex items-center gap-1.5 px-2.5 py-1.5"
        style={{
          ...AUSWAHL_BUTTON_STIL,
          color: notizVorhanden ? "#fff" : tokens.inkMuted,
          background: notizVorhanden ? "#D9251D" : tokens.paperRaised,
          border: `1px solid ${notizVorhanden ? "#B51D17" : tokens.line}`,
          fontWeight: notizVorhanden ? 700 : 400,
        }}
      >
        <StickyNote size={12} />
        Notizen
      </button>
      {offen && (
        <div
          role="dialog"
          aria-label="Interne Mailnotiz"
          className="absolute right-0 top-full mt-1 p-3 overflow-y-auto auswahl-menue"
          style={{
            width: "420px",
            maxWidth: "calc(100vw - 24px)",
            zIndex: 60,
            background: tokens.paperRaised,
            border: `1px solid ${tokens.line}`,
            borderRadius: "7px",
            boxShadow: "0 8px 22px rgba(36, 42, 31, 0.14)",
          }}
        >
          <div style={{ ...fontUI, fontSize: "12.5px", fontWeight: 700, color: tokens.ink }}>
            Interne Notiz zu dieser Mail
          </div>
          <textarea
            autoFocus={!deaktiviert}
            value={text}
            onChange={(e) => setText(e.target.value)}
            readOnly={deaktiviert}
            disabled={speichert}
            maxLength={10000}
            placeholder="Freitextnotiz eingeben …"
            className="block w-full mt-2 p-2.5 resize-y disabled:opacity-70"
            style={{
              minHeight: "150px",
              ...fontUI,
              fontSize: "13px",
              lineHeight: 1.45,
              color: tokens.ink,
              background: tokens.paper,
              border: `1px solid ${tokens.line}`,
              borderRadius: "6px",
            }}
          />
          <div className="flex items-center justify-between gap-2 mt-1" style={{ ...fontUI, fontSize: "10.5px", color: tokens.inkMuted }}>
            <span>
              {mail.notiz?.bearbeitetVon
                ? `Zuletzt von ${mail.notiz.bearbeitetVon} bearbeitet`
                : "Nur intern sichtbar"}
            </span>
            <span>{text.length}/10.000</span>
          </div>
          {deaktiviert && (
            <div className="mt-2" style={{ ...fontUI, fontSize: "11.5px", color: tokens.rust }}>
              Die Notiz ist lesbar, kann während der Bearbeitung durch eine andere Person aber nicht geändert werden.
            </div>
          )}
          {fehler && (
            <div className="mt-2" role="alert" style={{ ...fontUI, fontSize: "11.5px", color: tokens.rust }}>
              {fehler}
            </div>
          )}
          <div className="flex items-center justify-between gap-3 mt-3">
            <div>
              {notizVorhanden && !deaktiviert && (
                <button
                  type="button"
                  onClick={loeschen}
                  disabled={speichert}
                  className="px-2.5 py-1.5 disabled:opacity-50"
                  style={{ ...fontUI, fontSize: "11.5px", color: tokens.rust }}
                >
                  Notiz löschen
                </button>
              )}
            </div>
            <div className="flex items-center gap-2">
              <button type="button" onClick={schliessen} className="px-2.5 py-1.5" style={AUSWAHL_BUTTON_STIL}>
                {deaktiviert ? "Schließen" : "Abbrechen"}
              </button>
              {!deaktiviert && (
                <button
                  type="button"
                  onClick={() => speichern()}
                  disabled={speichert || text === ursprungstext}
                  className="px-3 py-1.5 disabled:opacity-50"
                  style={{ ...fontUI, fontSize: "11.5px", fontWeight: 600, color: "#fff", background: tokens.moss, borderRadius: "6px" }}
                >
                  {speichert ? "Speichert …" : "Speichern"}
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function AntwortAktionen({ mail, onErzeugt, deaktiviert = false }) {
  const [laufendeAktion, setLaufendeAktion] = useState("");
  const [fehler, setFehler] = useState("");
  const istKundenservice = String(mail.kat || "").toUpperCase() === "KUNDENSERVICE";

  async function ausfuehren(aktion) {
    setLaufendeAktion(aktion);
    setFehler("");
    try {
      if (aktion === "vorschlag") await api.antwortentwurfErzeugen(mail.id);
      else await api.antwortBeginnen(mail.id);
      await onErzeugt();
    } catch (e) {
      setFehler(e.message);
    } finally {
      setLaufendeAktion("");
    }
  }

  return (
    <div className="flex flex-wrap items-center justify-center gap-2">
      {fehler && <span title={fehler} style={{ ...fontUI, fontSize: "11px", color: tokens.rust }}>Entwurf konnte nicht geöffnet werden</span>}
      {istKundenservice && (
        <button
          onClick={() => ausfuehren("vorschlag")}
          disabled={deaktiviert || Boolean(laufendeAktion) || Boolean(mail.entwurf)}
          title="Antwortvorschlag mit dem dreikraut-Stilprofil erstellen"
          className="flex items-center gap-1.5 px-3 py-2 disabled:opacity-50"
          style={{ ...fontUI, fontSize: "13px", fontWeight: 600, color: tokens.mossDeep, border: `1px solid ${tokens.moss}`, borderRadius: "6px" }}
        >
          <Sparkles size={14} /> {laufendeAktion === "vorschlag" ? "Wird erstellt …" : "Vorschlag generieren"}
        </button>
      )}
      <button
        onClick={() => ausfuehren("antwort")}
        disabled={deaktiviert || Boolean(laufendeAktion) || Boolean(mail.entwurf)}
        title="Leeren Antwortentwurf ohne KI-Vorschlag öffnen"
        className="flex items-center gap-1.5 px-3 py-2 disabled:opacity-50"
        style={{ ...fontUI, fontSize: "13px", fontWeight: 600, color: "#fff", background: tokens.moss, borderRadius: "6px" }}
      >
        <PenLine size={14} /> {laufendeAktion === "antwort" ? "Wird geöffnet …" : "Antworten"}
      </button>
    </div>
  );
}

function Kalendertermine({ termine }) {
  return termine.map((termin) => {
    const zeitformat = new Intl.DateTimeFormat("de-DE", {
      dateStyle: "full",
      ...(termin.ganztag ? {} : {timeStyle: "short"}),
      timeZone: termin.ganztag || termin.zeitzone ? "UTC" : "Europe/Berlin",
    });
    const beginn = new Date(termin.zeitzone ? termin.beginn + "Z" : termin.beginn);
    const ende = termin.ende && new Date(termin.zeitzone ? termin.ende + "Z" : termin.ende);
    const datum = ende && ende > beginn ? zeitformat.formatRange(beginn, ende) : zeitformat.format(beginn);
    return (
      <div key={JSON.stringify(termin)} className="px-6 py-3" style={{ ...fontUI, borderBottom: `1px solid ${tokens.line}` }}>
        <div style={{ fontSize: "11px", color: tokens.inkMuted }}>
          {termin.abgesagt ? "Abgesagter Kalendertermin" : "Kalendertermin"}
        </div>
        <div style={{ fontSize: "14px", fontWeight: 600 }}>
          {datum}{termin.ganztag ? " · Ganztägig" : ` · ${termin.zeitzone || "Berliner Zeit"}`}
        </div>
      </div>
    );
  });
}

function MailInhalt({ mail, originalsprache, children }) {
  const [ansicht, setAnsicht] = useState(null);
  const [textAnsicht, setTextAnsicht] = useState(false);
  const html = ansicht?.html;

  useEffect(() => {
    let aktiv = true;
    setAnsicht(null);
    setTextAnsicht(false);

    api.mailHtml(mail.id)
      .then((ergebnis) => {
        if (aktiv) setAnsicht(ergebnis);
      })
      .catch(() => {
        // Die gespeicherte Textansicht bleibt ein belastbarer Fallback, wenn
        // die Originalmail nicht mehr per IMAP auffindbar ist.
        if (aktiv) setAnsicht(null);
      });

    return () => { aktiv = false; };
  }, [mail.id]);

  const inhalt = !html || textAnsicht ? (
    <div style={{ borderBottom: `1px solid ${tokens.line}` }}>
      {html && (
        <div className="px-6 pt-3 flex justify-end">
          <button
            type="button"
            onClick={() => setTextAnsicht(false)}
            className="px-2.5 py-1"
            style={AUSWAHL_BUTTON_STIL}
          >
            HTML-ANSICHT
          </button>
        </div>
      )}
      <div
        className="px-6 py-4 mail-body"
        style={{ ...fontSerif, fontSize: "15px", lineHeight: 1.65, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
      >
        {mail.snippet}
      </div>
    </div>
  ) : (
    <div style={{ borderBottom: `1px solid ${tokens.line}` }}>
      <div className="px-6 pt-3 flex items-center justify-between gap-3">
        <span
          title="Aktive Inhalte und externe Bilder sind zum Schutz vor Tracking blockiert."
          style={{ ...fontUI, fontSize: "11px", color: tokens.inkMuted }}
        >
          Sichere HTML-Ansicht
        </span>
        <button
          type="button"
          onClick={() => setTextAnsicht(true)}
          className="px-2.5 py-1"
          style={AUSWAHL_BUTTON_STIL}
        >
          TEXTANSICHT
        </button>
      </div>
      <div className="px-6 py-3">
        <iframe
          title={`HTML-Inhalt: ${mail.betreff}`}
          sandbox="allow-popups allow-popups-to-escape-sandbox"
          referrerPolicy="no-referrer"
          srcDoc={html}
          style={{
            display: "block",
            width: "100%",
            height: "min(680px, 65vh)",
            minHeight: "420px",
            border: `1px solid ${tokens.line}`,
            borderRadius: "6px",
            background: tokens.paperRaised,
          }}
        />
      </div>
    </div>
  );
  return (
    <>
      <Kalendertermine termine={ansicht?.kalendertermine || []} />
      {children}
      {originalsprache ? (
        <details className="mail-original-label">
          <summary className="px-6 py-3 cursor-pointer" style={{...fontUI, fontSize: "12px", color: tokens.inkMuted}}>Deutsche Übersetzung · Originaltext ({originalsprache}) anzeigen</summary>
          {inhalt}
        </details>
      ) : inhalt}
    </>
  );
}

async function mailAnhangHerunterladen(mailId, index, listenname) {
  const {datei, dateiname} = await api.mailAnhangLaden(mailId, index);
  const url = URL.createObjectURL(datei);
  const link = document.createElement("a");
  link.href = url;
  link.download = (dateiname || listenname || "Anhang").split(/[\\/]/).pop() || "Anhang";
  document.body.append(link);
  try {
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }
}

function nachrichtNebenAlterAuswahl(vorherigeIds, selectedId, sichtbareMails) {
  const index = vorherigeIds.indexOf(selectedId);
  if (index === -1) return null;
  const sichtbarNachId = new Map(sichtbareMails.map((mail) => [mail.id, mail]));
  for (let i = index + 1; i < vorherigeIds.length; i++) {
    if (sichtbarNachId.has(vorherigeIds[i])) return sichtbarNachId.get(vorherigeIds[i]);
  }
  for (let i = index - 1; i >= 0; i--) {
    if (sichtbarNachId.has(vorherigeIds[i])) return sichtbarNachId.get(vorherigeIds[i]);
  }
  return null;
}

export function PosteingangView({ mails: emailMails, katalog, benutzer, alleMails, mailZaehler, onAlleMailsAendern, onReload: emailReload }) {
  const whatsapp = useWhatsAppEingang(alleMails, emailReload);
  const onReload = whatsapp.neuLaden;
  const [kanal, setKanal] = useState("alle");
  const mails = useMemo(() => [...emailMails, ...whatsapp.chats.map(c => {
    return {id: `wa-${c.id}`, chatId: c.id, kanal: "whatsapp", kat: "WhatsApp", katId: "WhatsApp", absender: c.name, absenderAdresse: `+${c.kontakt_id}`, betreff: c.vorschau, snippet: c.vorschau, zeit: formatMailZeit(c.aktualisiert_am), empfangenAm: c.aktualisiert_am, anhaenge: [], aufgaben: [], felder: {}, konfidenz: 0, prioritaet: "normal", reservierung: c.reserviert_von ? {benutzername: c.reserviert_von, name: c.reserviert_von} : null};
  })].sort((a, b) => {
    const kanalRang = Number(b.kanal === "whatsapp") - Number(a.kanal === "whatsapp");
    if (kanalRang) return kanalRang;
    if (a.kanal !== "whatsapp") {
      const prioRang = Number(b.prioritaet === "hoch") - Number(a.prioritaet === "hoch");
      if (prioRang) return prioRang;
    }
    const zeitRang = new Date(b.empfangenAm || 0) - new Date(a.empfangenAm || 0);
    return zeitRang || (a.kanal === "whatsapp" ? b.chatId - a.chatId : b.id - a.id);
  }), [emailMails, whatsapp.chats]);
  const [filter, setFilter] = useState(null);
  const [suchbegriff, setSuchbegriff] = useState("");
  const [selectedId, setSelectedId] = useState(mails[0]?.id ?? null);
  const [versandbestaetigungen, setVersandbestaetigungen] = useState({});
  const [uebersetzungsstatus, setUebersetzungsstatus] = useState({});
  const [lokalAusgeblendeteMailIds, setLokalAusgeblendeteMailIds] = useState(() => new Set());
  const [mobileDetailOffen, setMobileDetailOffen] = useState(false);
  const [statusMeldung, setStatusMeldung] = useState("");
  const [istMobil, setIstMobil] = useState(
    () => window.matchMedia("(max-width: 767px)").matches
  );
  const [fensterAktiv, setFensterAktiv] = useState(
    () => document.visibilityState === "visible" && document.hasFocus()
  );
  const [lokaleReservierung, setLokaleReservierung] = useState(null);
  const gemeldeteAufgabenfehler = useRef(new Set());
  const eigeneReservierungMailId = useRef(null);
  const aktiveMailId = useRef(null);
  const entwurfstand = useRef(null);
  const [wiedervorlageMailId, setWiedervorlageMailId] = useState(null);

  useEffect(() => {
    const media = window.matchMedia("(max-width: 767px)");
    const aktualisieren = () => setIstMobil(media.matches);
    media.addEventListener("change", aktualisieren);
    return () => media.removeEventListener("change", aktualisieren);
  }, []);

  useEffect(() => {
    const aktualisieren = () => setFensterAktiv(
      document.visibilityState === "visible" && document.hasFocus()
    );
    document.addEventListener("visibilitychange", aktualisieren);
    window.addEventListener("focus", aktualisieren);
    window.addEventListener("blur", aktualisieren);
    return () => {
      document.removeEventListener("visibilitychange", aktualisieren);
      window.removeEventListener("focus", aktualisieren);
      window.removeEventListener("blur", aktualisieren);
    };
  }, []);

  const verfuegbareMails = useMemo(
    () => mails.filter((mail) => !lokalAusgeblendeteMailIds.has(mail.id) && (kanal === "alle" || (mail.kanal || "email") === kanal)),
    [mails, lokalAusgeblendeteMailIds, kanal],
  );
  const kategorien = useMemo(
    () => [...new Set(verfuegbareMails.map((m) => m.kat))],
    [verfuegbareMails],
  );
  const kategorieGefiltert = filter
    ? verfuegbareMails.filter((m) => m.kat === filter)
    : verfuegbareMails;
  const suchtreffer = suchbegriff.trim().toLowerCase();
  const sichtbar = suchtreffer
    ? kategorieGefiltert.filter((m) => {
        const felderText = Object.values(m.felder || {}).join(" ");
        const text = [
          m.betreff, m.betreffDeutsch, m.absender, m.absenderAdresse,
          m.snippet, m.uebersetzung, m.katId, felderText,
        ]
          .filter(Boolean).join(" ").toLowerCase();
        return text.includes(suchtreffer);
      })
    : kategorieGefiltert;
  const vorherigeMailIds = useRef([]);
  const selected = verfuegbareMails.find((mail) => mail.id === selectedId)
    ?? nachrichtNebenAlterAuswahl(vorherigeMailIds.current, selectedId, sichtbar)
    ?? sichtbar[0]
    ?? null;
  const detailSichtbar = Boolean(selected && (!istMobil || mobileDetailOffen));
  const aktuelleReservierung = lokaleReservierung?.mailId === selected?.id
    ? lokaleReservierung
    : selected?.reservierung;
  const vonAnderemReserviert = Boolean(
    aktuelleReservierung
    && aktuelleReservierung.benutzername !== benutzer.benutzername
  );
  const reserviertVon = RESERVIERUNG_KURZNAMEN[
    aktuelleReservierung?.benutzername
  ] || aktuelleReservierung?.name || "einer anderen Person";

  const reservierungFreigeben = useCallback((mailId, perBeacon = false) => {
    if (eigeneReservierungMailId.current !== mailId) return;
    eigeneReservierungMailId.current = null;
    setLokaleReservierung((aktuell) => (
      aktuell?.mailId === mailId ? null : aktuell
    ));
    if (perBeacon) {
      api.mailReservierungFreigebenBeacon(mailId);
    } else {
      api.mailReservierungFreigeben(mailId).catch(() => {});
    }
  }, []);

  useEffect(() => {
    const mailId = selected?.id ?? null;
    aktiveMailId.current = mailId;
    setLokaleReservierung(null);
    return () => {
      if (mailId != null) reservierungFreigeben(mailId);
    };
  }, [selected?.id, reservierungFreigeben]);

  useEffect(() => {
    if (!selected || selected.kanal === "whatsapp" || !detailSichtbar || !fensterAktiv) return undefined;
    const mailId = selected.id;
    let aktiv = true;
    let timer = window.setTimeout(reservieren, MAIL_RESERVIERUNG_VERZOEGERUNG_MS);

    async function reservieren(versuch = 0) {
      if (!aktiv || aktiveMailId.current !== mailId) return;
      try {
        const ergebnis = await api.mailReservieren(mailId);
        if (aktiveMailId.current !== mailId) {
          if (ergebnis.eigene) {
            api.mailReservierungFreigeben(mailId).catch(() => {});
          }
          return;
        }
        setLokaleReservierung({ mailId, ...ergebnis });
        eigeneReservierungMailId.current = ergebnis.eigene ? mailId : null;
      } catch (fehler) {
        if (!aktiv || aktiveMailId.current !== mailId || fehler.status === 409) return;
        const kurzzeitig = [502, 503, 504].includes(fehler.status);
        const wartezeit = MAIL_RESERVIERUNG_WIEDERHOLUNG_MS[versuch];
        if (kurzzeitig && wartezeit) {
          timer = window.setTimeout(() => reservieren(versuch + 1), wartezeit);
          return;
        }
        setStatusMeldung(kurzzeitig
          ? "Krautl ist beim Reservieren vorübergehend nicht erreichbar. Die Mail ist noch nicht für dich reserviert."
          : `Bearbeitungsreservierung konnte nicht aktiviert werden: ${fehler.message}`);
      }
    }

    return () => {
      aktiv = false;
      window.clearTimeout(timer);
    };
  }, [selected?.id, detailSichtbar, fensterAktiv]);

  useEffect(() => {
    const mailId = selected?.id;
    if (
      !mailId
      || !detailSichtbar
      || !fensterAktiv
      || eigeneReservierungMailId.current !== mailId
      || !lokaleReservierung?.eigene
    ) return undefined;

    const intervall = window.setInterval(async () => {
      try {
        const ergebnis = await api.mailReservieren(mailId);
        if (aktiveMailId.current !== mailId) return;
        setLokaleReservierung({ mailId, ...ergebnis });
        if (!ergebnis.eigene) eigeneReservierungMailId.current = null;
      } catch {
        // Ohne Lebenszeichen läuft die Reservierung serverseitig nach 90 s aus.
      }
    }, MAIL_RESERVIERUNG_HEARTBEAT_MS);
    return () => window.clearInterval(intervall);
  }, [
    selected?.id,
    detailSichtbar,
    fensterAktiv,
    lokaleReservierung?.mailId,
    lokaleReservierung?.eigene,
  ]);

  useEffect(() => {
    const beimSchliessen = () => {
      const mailId = eigeneReservierungMailId.current;
      if (mailId != null) reservierungFreigeben(mailId, true);
    };
    window.addEventListener("pagehide", beimSchliessen);
    return () => window.removeEventListener("pagehide", beimSchliessen);
  }, [reservierungFreigeben]);

  // Den Nachbarn bereits oben im Render wählen, damit beim Erledigen keine
  // andere Mail vorübergehend geladen oder reserviert wird.
  useEffect(() => {
    vorherigeMailIds.current = verfuegbareMails.map((mail) => mail.id);
    const sichtbareAuswahl = selected?.id ?? null;
    if (sichtbareAuswahl !== selectedId) setSelectedId(sichtbareAuswahl);
  }, [verfuegbareMails, selected?.id, selectedId]);

  useEffect(() => {
    const idsVomServer = new Set(mails.map((mail) => mail.id));
    setLokalAusgeblendeteMailIds((alt) => {
      const verbleibend = new Set(
        [...alt].filter((mailId) => idsVomServer.has(mailId))
      );
      return verbleibend.size === alt.size ? alt : verbleibend;
    });
  }, [mails]);

  useEffect(() => {
    if (filter && !kategorien.includes(filter)) setFilter(null);
  }, [filter, kategorien]);

  useEffect(() => {
    if (!selected) setMobileDetailOffen(false);
  }, [selected]);

  useEffect(() => {
    const fehlgeschlagen = selected?.aufgaben?.find(
      (aufgabe) => aufgabe.status === "fehlgeschlagen"
        && !fehlenderRechnungsbeleg(aufgabe.aufgabe_typ, aufgabe.fehler)
    );
    if (!fehlgeschlagen) return;
    const schluessel = [
      selected.id,
      fehlgeschlagen.id,
      fehlgeschlagen.fehler || "",
    ].join(":");
    if (gemeldeteAufgabenfehler.current.has(schluessel)) return;
    gemeldeteAufgabenfehler.current.add(schluessel);
    const bezeichnung = AKTION_LABEL[fehlgeschlagen.aufgabe_typ]
      || fehlgeschlagen.aufgabe_typ
      || "Automatik";
    setStatusMeldung(
      `Automatik fehlgeschlagen – ${bezeichnung}: ${fehlgeschlagen.fehler || "Unbekannter Fehler"}`
    );
  }, [selected]);

  const uebersetzungStarten = useCallback(async (mail) => {
    if (!mail || uebersetzungsstatus[mail.id]?.status === "laeuft") return;
    setUebersetzungsstatus((alt) => ({
      ...alt,
      [mail.id]: { status: "laeuft", fehler: "" },
    }));
    try {
      await api.mailUebersetzen(mail.id);
      setUebersetzungsstatus((alt) => ({
        ...alt,
        [mail.id]: { status: "fertig", fehler: "" },
      }));
      await onReload();
    } catch (fehler) {
      setUebersetzungsstatus((alt) => ({
        ...alt,
        [mail.id]: {
          status: "fehler",
          fehler: fehler.message || "Übersetzung fehlgeschlagen",
        },
      }));
    }
  }, [onReload, uebersetzungsstatus]);

  useEffect(() => {
    if (
      selected?.uebersetzungFehlt
      && !uebersetzungsstatus[selected.id]
    ) {
      uebersetzungStarten(selected);
    }
  }, [selected, uebersetzungsstatus, uebersetzungStarten]);

  function mailOeffnen(id) {
    if (selected?.id != null && selected.id !== id) {
      reservierungFreigeben(selected.id);
    }
    setSelectedId(id);
    setMobileDetailOffen(true);
  }

  function detailSchliessen() {
    if (selected?.id != null) reservierungFreigeben(selected.id);
    setMobileDetailOffen(false);
  }

  async function aktionAbschliessen() {
    if (selected?.id != null) reservierungFreigeben(selected.id);
    setMobileDetailOffen(false);
    await onReload();
  }

  async function mailAusblenden(mailId) {
    reservierungFreigeben(mailId);
    setLokalAusgeblendeteMailIds((alt) => new Set([...alt, mailId]));
    setMobileDetailOffen(false);
    await onReload();
  }

  async function wiedervorlegen(mailId, dauer) {
    const stand = entwurfstand.current;
    if (stand?.prueft || stand?.hatAnhaenge) {
      setStatusMeldung(stand.prueft
        ? "Bitte warte, bis die Antwortverarbeitung abgeschlossen ist."
        : "Bitte entferne die noch nicht gespeicherten Antwortanhänge vor der Wiedervorlage.");
      return;
    }
    setWiedervorlageMailId(mailId);
    try {
      await api.mailWiedervorlegen(mailId, dauer, stand?.geaenderterEntwurf);
      await mailAusblenden(mailId);
    } catch (e) {
      setStatusMeldung(`Wiedervorlage konnte nicht gespeichert werden: ${e.message}`);
    } finally {
      setWiedervorlageMailId(null);
    }
  }

  async function anhangHerunterladen(mailId, index, dateiname) {
    try {
      await mailAnhangHerunterladen(mailId, index, dateiname);
    } catch (fehler) {
      setStatusMeldung(fehler.message || "Anhang konnte nicht heruntergeladen werden.");
    }
  }

  return (
    <div className="flex flex-1 min-h-0 mail-layout">
      <div className={`flex flex-col mail-list-panel ${mobileDetailOffen ? "mobile-hidden" : ""}`} style={{ width: "380px", borderRight: `1px solid ${tokens.line}` }}>
        <div className="flex items-center gap-2 px-4 py-3" style={{ borderBottom: `1px solid ${tokens.line}` }}>
          <Search size={14} style={{ color: tokens.inkMuted, flexShrink: 0 }} />
          <input
            type="text"
            value={suchbegriff}
            onChange={(e) => setSuchbegriff(e.target.value)}
            placeholder="Eingang durchsuchen …"
            className="flex-1 min-w-0"
            style={{ ...fontUI, fontSize: "13px", color: tokens.ink, background: "transparent", border: "none", outline: "none" }}
          />
          {suchbegriff && (
            <button onClick={() => setSuchbegriff("")} aria-label="Suche zurücksetzen" style={{ color: tokens.inkMuted, flexShrink: 0 }}>
              <X size={13} />
            </button>
          )}
          <div className="flex items-center rounded-md overflow-hidden" style={{ border: `1px solid ${tokens.line}` }}>
            <button
              onClick={() => onAlleMailsAendern(false)}
              className="flex items-center gap-1.5 px-2 py-1"
              style={{ ...fontMono, fontSize: "9.5px", background: !alleMails ? tokens.mossDeep : tokens.paperRaised, color: !alleMails ? "#fff" : tokens.inkMuted }}
            >
              <span>MEINE</span>
              <MailAnzahlTag anzahl={(mailZaehler?.meine ?? 0) + whatsapp.meine} aktiv={!alleMails} />
            </button>
            <button
              onClick={() => onAlleMailsAendern(true)}
              className="flex items-center gap-1.5 px-2 py-1"
              style={{ ...fontMono, fontSize: "9.5px", background: alleMails ? tokens.mossDeep : tokens.paperRaised, color: alleMails ? "#fff" : tokens.inkMuted, borderLeft: `1px solid ${tokens.line}` }}
            >
              <span>ALLE</span>
              <MailAnzahlTag anzahl={(mailZaehler?.alle ?? 0) + whatsapp.alle} aktiv={alleMails} />
            </button>
          </div>
        </div>
        <div className="flex gap-2 px-4 py-2" aria-label="Nachrichtenkanal">
          {[["alle", "Alle Kanäle"], ["email", "E-Mail"], ["whatsapp", "WhatsApp"]].map(([wert, label]) => <button key={wert} onClick={() => setKanal(wert)} style={{...AUSWAHL_BUTTON_STIL, padding: "4px 8px", background: kanal === wert ? tokens.mossPale : "transparent"}}>{label}</button>)}
        </div>
        {whatsapp.fehler && <div role="alert" className="px-4 py-2 text-xs" style={{color: tokens.rust}}>WhatsApp-Eingang konnte nicht geladen werden: {whatsapp.fehler}</div>}
        <div className="flex items-center gap-1.5 px-4 py-2 overflow-x-auto" style={{ borderBottom: `1px solid ${tokens.line}` }}>
            <button onClick={() => setFilter(null)} className="px-2 py-1 rounded-full shrink-0"
              style={{ ...fontMono, fontSize: "11px", background: !filter ? tokens.mossDeep : "transparent", color: !filter ? "#fff" : tokens.inkMuted, border: `1px solid ${!filter ? tokens.mossDeep : tokens.line}` }}>
              ALLE
            </button>
            {kategorien.map((k) => (
              <button key={k} onClick={() => setFilter(k)} className="px-2 py-1 rounded-full shrink-0"
                style={{ ...fontMono, fontSize: "11px", background: filter === k ? tokens.mossDeep : "transparent", color: filter === k ? "#fff" : tokens.inkMuted, border: `1px solid ${filter === k ? tokens.mossDeep : tokens.line}` }}>
                {k.toUpperCase()}
              </button>
            ))}
        </div>
        <div className="flex-1 overflow-y-auto">
          {sichtbar.map((m) => (
            <button key={m.id} onClick={() => mailOeffnen(m.id)} aria-current={selected?.id === m.id ? "true" : undefined} className="w-full text-left px-4 py-3 flex flex-col gap-1.5"
              style={{
                borderBottom: `1px solid ${tokens.line}`,
                background: m.kanal === "whatsapp"
                  ? selected?.id === m.id ? tokens.whatsappSelected : tokens.whatsappPale
                  : m.prioritaet === "hoch"
                    ? selected?.id === m.id ? tokens.rustSelected : tokens.rustPale
                    : selected?.id === m.id ? tokens.mossPale : tokens.paper,
                boxShadow: selected?.id === m.id
                  ? `inset 3px 0 0 ${m.kanal === "whatsapp" ? tokens.whatsappBlue : m.prioritaet === "hoch" ? tokens.rust : tokens.moss}`
                  : "none",
              }}>
              <div className="flex items-center justify-between gap-2">
                <Badge label={m.kanal === "whatsapp" ? "WhatsApp" : m.katId} color={m.kanal === "whatsapp" ? tokens.whatsappBlue : farbeFuerKategorie(m.kat)} />
                <span className="whitespace-nowrap" style={{ ...fontMono, fontSize: "11px", color: tokens.inkMuted }}>{m.zeit}</span>
              </div>
              <div className="flex items-center gap-1.5">
                <span style={{ ...fontSerif, fontSize: "14px", fontWeight: 600 }}>{m.absender}</span>
                {m.anhaenge.length > 0 && (
                  <Paperclip size={11} style={{ color: tokens.inkMuted, flexShrink: 0 }} />
                )}
              </div>
              <div style={{ ...fontSerif, fontSize: "13.5px" }}>{m.betreffDeutsch || m.betreff}</div>
              <div className="flex items-center justify-between gap-2">
                {m.kanal !== "whatsapp" && <Konfidenz value={m.konfidenz} />}
                <MailReservierungsTag
                  reservierung={
                    lokaleReservierung?.mailId === m.id
                      ? lokaleReservierung
                      : m.reservierung
                  }
                  benutzername={benutzer.benutzername}
                />
              </div>
            </button>
          ))}
          {verfuegbareMails.length === 0 && (
            <div className="px-5 py-10 text-center" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
              {alleMails
                ? "Keine Nachrichten im Krautl-Eingang."
                : "Der Eingang für Deine Rolle ist leer."}
            </div>
          )}
        </div>
      </div>

      <div className={`flex-1 flex flex-col overflow-y-auto mail-detail-panel ${mobileDetailOffen ? "mobile-visible" : ""}`}>
        {selected?.kanal === "whatsapp" && detailSichtbar && <WhatsAppChatPanel key={selected.id} id={selected.chatId} benutzer={benutzer} onReload={onReload} onZurueck={detailSchliessen} />}
        {selected && selected.kanal !== "whatsapp" && (
          <>
            <div className="px-6 pt-5 pb-4 mail-detail-header" style={{ borderBottom: `1px solid ${tokens.line}` }}>
              <button type="button" onClick={detailSchliessen} className="mobile-back-button items-center gap-1.5 mb-3 px-2.5 py-1.5" style={AUSWAHL_BUTTON_STIL}>
                <ArrowLeft size={14} /> Zur Mail-Liste
              </button>
              <div className="flex items-center justify-between gap-3 mail-detail-toolbar">
                <div className="flex items-center gap-3 mail-detail-meta">
                  <Badge label={selected.katId} color={farbeFuerKategorie(selected.kat)} />
                  <span style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
                    {selected.zielhinweis}
                  </span>
                  <span className="flex items-center gap-1" style={{ ...fontUI, fontSize: "11.5px", color: tokens.inkMuted }}>
                    <UserRound size={12} /> {selected.zustaendigkeitLabel}
                  </span>
                </div>
                <div className="flex flex-wrap items-center justify-end gap-2 mail-detail-actions">
                  <ErledigtButton
                    mail={selected}
                    onErledigt={mailAusblenden}
                    onMeldung={setStatusMeldung}
                    deaktiviert={vonAnderemReserviert}
                  />
                  <ZuweisenButton mail={selected} onZugewiesen={aktionAbschliessen} deaktiviert={vonAnderemReserviert} />
                  <MailNotizButton mail={selected} onGespeichert={onReload} deaktiviert={vonAnderemReserviert} />
                  <KategorieKorrektur
                    mail={selected}
                    katalog={katalog}
                    onKorrigiert={onReload}
                    onMeldung={setStatusMeldung}
                    deaktiviert={vonAnderemReserviert}
                  />
                  <AuswahlMenue
                    label="Wiedervorlage"
                    title="Mail bis zur Wiedervorlage aus dem Eingang ausblenden"
                    optionen={WIEDERVORLAGE_OPTIONEN}
                    onWaehlen={(dauer) => wiedervorlegen(selected.id, dauer)}
                    deaktiviert={vonAnderemReserviert || wiedervorlageMailId !== null}
                    breite="150px"
                  />
                  <MailLoeschenButton mail={selected} onGeloescht={mailAusblenden} deaktiviert={vonAnderemReserviert} />
                </div>
              </div>
              <h2 style={{ ...fontDisplay, fontSize: "19px", marginTop: "12px" }}>{selected.betreffDeutsch || selected.betreff}</h2>
              {selected.betreffDeutsch && selected.betreffDeutsch !== selected.betreff && (
                <div style={{ ...fontUI, fontSize: "11.5px", color: tokens.inkMuted, marginTop: "3px" }}>
                  Originalbetreff: {selected.betreff}
                </div>
              )}
              <div style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted, marginTop: "4px" }}>
                {selected.absender}
                {selected.absenderAdresse && selected.absenderAdresse !== selected.absender
                  ? ` <${selected.absenderAdresse}>`
                  : ""}
                {` · ${selected.zeit}`}
              </div>
              {selected.antwortAnAdresse && (
                <div style={{ ...fontUI, fontSize: "12px", color: tokens.amber, marginTop: "2px", fontWeight: 600 }}>
                  Antworten gehen an: {selected.antwortAnAdresse} (abweichend vom Absender)
                </div>
              )}
            </div>
            {vonAnderemReserviert && (
              <div
                className="px-6 py-3 flex items-center gap-2"
                role="status"
                style={{
                  ...fontUI,
                  fontSize: "12.5px",
                  color: tokens.rust,
                  background: tokens.rustPale,
                  borderBottom: `1px solid ${tokens.line}`,
                }}
              >
                <UserRound size={14} />
                <strong>Wird gerade von {reserviertVon} bearbeitet.</strong>
                <span>Du kannst die Mail ansehen, aber nicht bearbeiten.</span>
              </div>
            )}
            {selected.entwurf ? (
              <EntwurfPanel
                key={selected.entwurf.id}
                entwurf={selected.entwurf}
                kiPruefung={String(selected.kat || "").toUpperCase() === "KUNDENSERVICE"}
                originalsprache={selected.originalsprache}
                onErledigt={aktionAbschliessen}
                onGeprueft={() => emailReload({imHintergrund: true, nachLaufendemAbruf: true})}
                onVersendet={(ergebnis) => setVersandbestaetigungen((alt) => ({
                  ...alt,
                  [selected.id]: ergebnis,
                }))}
                deaktiviert={vonAnderemReserviert || wiedervorlageMailId === selected.id}
                entwurfstand={entwurfstand}
              />
            ) : versandbestaetigungen[selected.id] ? (
              <div className="px-6 py-4" style={{ borderBottom: `1px solid ${tokens.line}` }}>
                <div className="px-3 py-2.5" style={{ background: tokens.mossPale, border: `1px solid ${tokens.moss}`, borderRadius: "6px" }}>
                  <div style={{ ...fontUI, fontSize: "12.5px", fontWeight: 600, color: tokens.mossDeep }}>
                    Antwort an den Mailserver übergeben
                  </div>
                  <div style={{ ...fontUI, fontSize: "12px", color: tokens.inkMuted, marginTop: "3px" }}>
                    Empfänger: {versandbestaetigungen[selected.id].empfaenger}<br />
                    SMTP-Nachrichten-ID: {versandbestaetigungen[selected.id].messageId}
                  </div>
                </div>
              </div>
            ) : (
              <div className="px-6 py-4 flex flex-wrap items-center justify-between gap-3 antwort-bereich" style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted, borderBottom: `1px solid ${tokens.line}` }}>
                <span>Noch keine Antwort begonnen.</span>
                <AntwortAktionen mail={selected} onErzeugt={onReload} deaktiviert={vonAnderemReserviert} />
              </div>
            )}
            <MailInhalt key={selected.id} mail={selected} originalsprache={selected.uebersetzung ? selected.originalsprache : null}>
              {selected.uebersetzung ? (
                <div className="px-6 py-4 mail-uebersetzung" style={{ background: tokens.mossPale, borderBottom: `1px solid ${tokens.line}` }}>
                  <div style={{ ...fontMono, fontSize: "10.5px", color: tokens.mossDeep, letterSpacing: "0.05em" }}>
                    DEUTSCHE ARBEITSÜBERSETZUNG · ORIGINALSPRACHE: {selected.originalsprache.toUpperCase()}
                  </div>
                  <div style={{ ...fontSerif, fontSize: "15px", lineHeight: 1.65, whiteSpace: "pre-wrap", overflowWrap: "anywhere", marginTop: "8px" }}>
                    {selected.uebersetzung}
                  </div>
                </div>
              ) : selected.uebersetzungFehlt ? (
                <div className="px-6 py-3 flex flex-wrap items-center justify-between gap-3 mail-uebersetzung" style={{ background: tokens.amberPale, borderBottom: `1px solid ${tokens.line}` }}>
                  <div style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
                    {uebersetzungsstatus[selected.id]?.status === "fehler"
                      ? uebersetzungsstatus[selected.id].fehler
                      : "Deutsche Arbeitsübersetzung wird erstellt …"}
                  </div>
                  {uebersetzungsstatus[selected.id]?.status === "fehler" && (
                    <button type="button" onClick={() => uebersetzungStarten(selected)} disabled={vonAnderemReserviert} className="px-2.5 py-1.5 disabled:opacity-50" style={AUSWAHL_BUTTON_STIL}>
                      Erneut versuchen
                    </button>
                  )}
                </div>
              ) : null}
            </MailInhalt>
            {Object.keys(selected.felder).length > 0 && (
              <div className="px-6 py-4 grid grid-cols-2 gap-3 mail-fields" style={{ borderBottom: `1px solid ${tokens.line}` }}>
                {Object.entries(selected.felder).map(([k, v]) => (
                  <div key={k}>
                    <div style={{ ...fontMono, fontSize: "10.5px", color: tokens.inkMuted, letterSpacing: "0.05em" }}>{k.toUpperCase()}</div>
                    <div style={{ ...fontUI, fontSize: "13.5px", fontWeight: 600, marginTop: "2px" }}>{v}</div>
                  </div>
                ))}
              </div>
            )}
            {selected.anhaenge.length > 0 && (
              <div className="px-6 py-4 flex flex-wrap gap-2 mail-anhaenge" style={{ borderBottom: `1px solid ${tokens.line}` }}>
                {selected.anhaenge.map((dateiname, index) => (
                  <button key={`${dateiname}-${index}`} onClick={() => anhangHerunterladen(selected.id, index, dateiname)} title={`${dateiname} herunterladen`}
                    className="flex items-center gap-1.5 px-2.5 py-1.5" style={{ ...fontUI, fontSize: "12.5px", color: tokens.ink, background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}>
                    <Paperclip size={12} style={{ color: tokens.inkMuted, flexShrink: 0 }} />
                    {dateiname}
                  </button>
                ))}
              </div>
            )}
          </>
        )}
        {!selected && (
          <div className="flex-1 flex items-center justify-center" style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted }}>
            {alleMails
              ? "Keine Nachrichten im Krautl-Eingang."
              : "Für Deine Rolle wartet gerade keine Nachricht."}
          </div>
        )}
      </div>
      <StatusMeldung
        text={statusMeldung}
        onSchliessen={() => setStatusMeldung("")}
      />
    </div>
  );
}

export function EntwurfPanel({
  entwurf, kiPruefung, originalsprache, onErledigt, onVersendet, onGeprueft,
  deaktiviert = false, entwurfstand,
}) {
  const [lokalerText, setText] = useState(null);
  const [anhaenge, setAnhaenge] = useState([]);
  const [prueft, setPrueft] = useState(false);
  const [pruefergebnis, setPruefergebnis] = useState(null);
  const [fehler, setFehler] = useState("");
  const [versanderfolg, setVersanderfolg] = useState(null);
  const dateiEingabe = useRef(null);
  const text = lokalerText ?? entwurf.text;
  useImperativeHandle(entwurfstand, () => ({
    prueft,
    hatAnhaenge: anhaenge.length > 0,
    geaenderterEntwurf: text === entwurf.text ? undefined : { id: entwurf.id, text },
  }), [prueft, anhaenge.length, entwurf.id, entwurf.text, text]);
  const probleme = pruefhinweise(pruefergebnis?.probleme ?? entwurf.pruefprobleme ?? []);
  const naechsterOhnePruefung = kiPruefung && Boolean(
    pruefergebnis?.naechster_versuch_ohne_pruefung ?? entwurf.naechsterOhnePruefung,
  );

  function anhaengeAuswaehlen(event) {
    const neueDateien = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (neueDateien.length === 0) return;
    const auswahl = [...anhaenge, ...neueDateien];
    if (auswahl.length > MAX_ANTWORTANHAENGE) {
      setFehler(`Maximal ${MAX_ANTWORTANHAENGE} Anhänge pro Antwort erlaubt.`);
      return;
    }
    const gesamtgroesse = auswahl.reduce((summe, datei) => summe + datei.size, 0);
    if (gesamtgroesse > MAX_ANTWORTANHAENGE_BYTES) {
      setFehler("Anhänge dürfen zusammen höchstens 18 MB groß sein.");
      return;
    }
    setFehler("");
    setAnhaenge(auswahl);
  }

  function anhangEntfernen(index) {
    setAnhaenge((aktuell) => aktuell.filter((_, position) => position !== index));
  }

  async function freigeben() {
    setPrueft(true);
    setFehler("");
    setVersanderfolg(null);
    try {
      const ergebnis = await api.entwurfFreigeben(entwurf.id, text, anhaenge, naechsterOhnePruefung);
      if (ergebnis.status === "pruefung_noetig") {
        setPruefergebnis(ergebnis);
        onGeprueft();
      } else {
        setVersanderfolg({
          empfaenger: ergebnis.empfaenger,
          messageId: ergebnis.message_id,
          anhaenge: ergebnis.anhaenge ?? [],
        });
        onVersendet({
          empfaenger: ergebnis.empfaenger,
          messageId: ergebnis.message_id,
          anhaenge: ergebnis.anhaenge ?? [],
        });
        await onErledigt();
      }
    } catch (e) {
      setFehler(e.message);
      onGeprueft();
    } finally {
      setPrueft(false);
    }
  }
  async function verwerfen() {
    await api.entwurfVerwerfen(entwurf.id);
    await onErledigt();
  }

  return (
    <div className="px-6 py-4 flex flex-col entwurf-panel" style={{ borderBottom: `1px solid ${tokens.line}` }}>
      <div style={{ ...fontMono, fontSize: "10.5px", color: tokens.amber, letterSpacing: "0.05em" }}>ANTWORTENTWURF · DEUTSCHE ARBEITSFASSUNG · WARTET AUF FREIGABE</div>
      <textarea value={text} onChange={(e) => setText(e.target.value)} disabled={deaktiviert || prueft} className="mt-2 p-3 resize-y disabled:opacity-70"
        style={{ ...fontSerif, fontSize: "14.5px", background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "6px", minHeight: "320px" }} />
      <div className="flex items-center gap-2 mt-3 flex-wrap">
        <input
          ref={dateiEingabe}
          type="file"
          multiple
          onChange={anhaengeAuswaehlen}
          disabled={deaktiviert || prueft || Boolean(versanderfolg)}
          style={{ display: "none" }}
        />
        <button
          type="button"
          onClick={() => dateiEingabe.current?.click()}
          disabled={deaktiviert || prueft || Boolean(versanderfolg)}
          className="flex items-center gap-1.5 px-3 py-2 disabled:opacity-60"
          style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted, border: `1px solid ${tokens.line}`, borderRadius: "6px", background: tokens.paperRaised }}
        >
          <Paperclip size={13} /> Anhänge hinzufügen
        </button>
        <span style={{ ...fontUI, fontSize: "11.5px", color: tokens.inkMuted }}>
          Maximal 10 Dateien, zusammen 18 MB
        </span>
      </div>
      {anhaenge.length > 0 && (
        <div className="mt-2 flex flex-col gap-1.5">
          {anhaenge.map((datei, index) => (
            <div key={`${datei.name}-${datei.lastModified}-${index}`} className="flex items-center justify-between gap-3 px-3 py-2" style={{ background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}>
              <div className="flex items-center gap-2 min-w-0">
                <Paperclip size={13} color={tokens.mossDeep} />
                <span title={datei.name} className="truncate" style={{ ...fontUI, fontSize: "12.5px", color: tokens.ink }}>
                  {datei.name}
                </span>
                <span style={{ ...fontUI, fontSize: "11.5px", color: tokens.inkMuted, whiteSpace: "nowrap" }}>
                  {lesbareDateigroesse(datei.size)}
                </span>
              </div>
              <button type="button" onClick={() => anhangEntfernen(index)} disabled={deaktiviert || prueft} title="Anhang entfernen" className="p-1 disabled:opacity-60" style={{ color: tokens.rust }}>
                <X size={14} />
              </button>
            </div>
          ))}
        </div>
      )}
      {!prueft && probleme.length > 0 && (
        <div className="mt-3 px-3 py-2.5" style={{ background: tokens.amberPale, border: `1px solid ${tokens.amber}`, borderRadius: "6px" }}>
          <div style={{ ...fontUI, fontSize: "12.5px", fontWeight: 600, color: tokens.ink }}>
            Vor dem Versand bitte noch bearbeiten:
          </div>
          <ul className="mt-2 pl-5 space-y-2" style={{ ...fontUI, fontSize: "12.5px", lineHeight: 1.5, color: tokens.ink, listStyle: "disc" }}>
            {probleme.map((problem, index) => <li key={index}>{problem}</li>)}
          </ul>
        </div>
      )}
      {naechsterOhnePruefung && (
        <div className="mt-3 px-3 py-2.5" style={{ background: tokens.rustPale, border: `1px solid ${tokens.rust}`, borderRadius: "6px" }}>
          <div style={{ ...fontUI, fontSize: "12.5px", fontWeight: 600, color: tokens.rust }}>
            Die Kontroll-KI hat diesen Entwurf zweimal blockiert.
          </div>
          <div style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted, marginTop: "3px" }}>
            Der nächste Klick versendet die Antwort ohne eine weitere KI-Prüfung.
          </div>
        </div>
      )}
      {fehler && (
        <div className="mt-3" style={{ ...fontUI, fontSize: "12px", color: tokens.rust }}>{fehler}</div>
      )}
      {versanderfolg && (
        <div className="mt-3 px-3 py-2.5" style={{ background: tokens.mossPale, border: `1px solid ${tokens.moss}`, borderRadius: "6px" }}>
          <div style={{ ...fontUI, fontSize: "12.5px", fontWeight: 600, color: tokens.mossDeep }}>
            Antwort an den Mailserver übergeben
          </div>
          <div style={{ ...fontUI, fontSize: "12px", color: tokens.inkMuted, marginTop: "3px" }}>
            Empfänger: {versanderfolg.empfaenger}<br />
            {versanderfolg.anhaenge.length > 0 && <>Anhänge: {versanderfolg.anhaenge.join(", ")}<br /></>}
            SMTP-Nachrichten-ID: {versanderfolg.messageId}
          </div>
        </div>
      )}
      <div className="flex items-center gap-2 mt-3">
        <button onClick={freigeben} disabled={deaktiviert || prueft || Boolean(versanderfolg)} className="flex items-center gap-1.5 px-3 py-2 disabled:opacity-60" style={{ ...fontUI, fontSize: "13px", fontWeight: 600, color: "#fff", background: tokens.moss, borderRadius: "6px" }}>
          <Check size={13} /> {prueft
            ? (!kiPruefung || naechsterOhnePruefung ? "Antwort wird versendet …" : "Antwort wird geprüft …")
            : (versanderfolg
              ? "An Mailserver übergeben"
              : (naechsterOhnePruefung ? "Trotzdem senden" : "Antwort freigeben"))}
        </button>
        <button onClick={verwerfen} disabled={deaktiviert} className="flex items-center gap-1.5 px-3 py-2 disabled:opacity-60" style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}>
          <X size={13} /> Verwerfen
        </button>
      </div>
      <div style={{ ...fontUI, fontSize: "11.5px", color: tokens.inkMuted, marginTop: "8px" }}>
        {kiPruefung
          ? "Vor dem Versand prüft die KI die Antwort auf offene Punkte. Die Antwort geht an den Absender der Kundenmail."
          : "Diese Antwort wird ohne inhaltliche KI-Prüfung an den Absender versendet."}
        {originalsprache && !istDeutscheSprache(originalsprache)
          ? ` Du bearbeitest ausschließlich die deutsche Arbeitsfassung. Unmittelbar vor dem Versand übersetzt Krautl sie automatisch in ${originalsprache}.`
          : ""}
      </div>
    </div>
  );
}

function RechnungenView({ rechnungen, onReload }) {
  const offen = rechnungen.filter((r) => ["offen", "unklar"].includes(r.zahlungsstatus));
  const erledigt = rechnungen.filter((r) => !["offen", "unklar"].includes(r.zahlungsstatus));

  const statusTexte = {
    offen: "Offen – Überweisung nötig",
    unklar: "Unklar – bitte prüfen",
    automatisch: "Automatisch / verrechnet",
    bezahlt: "Bezahlt",
    gutschrift: "Gutschrift",
  };

  async function statusAendern(id, zahlungsstatus) {
    await api.rechnungStatusAendern(id, zahlungsstatus);
    await onReload();
  }

  const statusAuswahl = (rechnung) => <select
    value={rechnung.zahlungsstatus}
    onChange={(e) => statusAendern(rechnung.id, e.target.value)}
    className="px-2 py-1.5"
    style={{ ...fontUI, width: "100%", minWidth: 0, fontSize: "12px", color: tokens.mossDeep, background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}
  >{Object.entries(statusTexte).map(([wert, text]) => <option key={wert} value={wert}>{text}</option>)}</select>;

  const ansichtButton = (rechnung) => <a
    href={api.rechnungDateiUrl(rechnung.id)}
    target="_blank"
    rel="noopener noreferrer"
    className="flex shrink-0 items-center gap-1 px-2 py-1.5"
    style={{ ...fontUI, fontSize: "12px", color: tokens.mossDeep, background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "6px", textDecoration: "none" }}
    title="Rechnungsoriginal in einem neuen Tab ansehen"
  >
    <Eye size={13} /> Ansehen
  </a>;

  return (
    <div className="flex-1 overflow-y-auto px-8 py-6 content-view rechnungen-view">
      <h2 style={{ ...fontDisplay, fontSize: "20px", color: tokens.mossDeep, marginBottom: "4px" }}>Offene Rechnungen</h2>
      <div className="flex items-center gap-1.5 mb-5" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
        <FolderCog size={13} />
        Rechnungsoriginale werden automatisch abgelegt unter <span style={{ ...fontMono, fontSize: "11.5px" }}>/Rechnungen/{"{Jahr}"}/</span>. Automatisch bezahlte Rechnungen und Gutschriften erscheinen hier nicht.
      </div>

      <div className="invoice-table" style={{ border: `1px solid ${tokens.line}`, borderRadius: "8px", overflow: "hidden", background: tokens.paperRaised }}>
        <div className="grid px-4 py-2.5 invoice-table-head" style={{ gridTemplateColumns: "1fr 1.4fr .9fr .8fr .8fr 1.45fr", ...fontMono, fontSize: "10.5px", color: tokens.inkMuted, letterSpacing: "0.05em", borderBottom: `1px solid ${tokens.line}` }}>
          <div>EINGEGANGEN</div><div>AUSSTELLER</div><div>RECHNUNG-NR.</div><div>BETRAG</div><div>FÄLLIG AM</div><div>ZAHLUNGSSTATUS</div>
        </div>
        {offen.map((r) => (
          <div key={r.id} className="grid items-center px-4 py-3 invoice-row" style={{ gridTemplateColumns: "1fr 1.4fr .9fr .8fr .8fr 1.45fr", borderBottom: `1px solid ${tokens.line}` }}>
            <div className="invoice-date" style={{ ...fontMono, fontSize: "11.5px", color: tokens.inkMuted }}>{formatRechnungseingang(r.eingegangen_am)}</div>
            <div>
              <div style={{ ...fontSerif, fontSize: "14.5px", fontWeight: 600 }}>{r.aussteller}</div>
              <span title={r.zahlungshinweis || "Kein Zahlungshinweis erkannt"} style={{ ...fontUI, fontSize: "11px", color: r.zahlungsstatus === "unklar" ? tokens.rust : tokens.inkMuted }}>{r.zahlungshinweis || "Kein Zahlungshinweis erkannt"}</span>
            </div>
            <div style={{ ...fontMono, fontSize: "12.5px", color: tokens.inkMuted }}>{r.rechnungsnummer}</div>
            <div style={{ ...fontMono, fontSize: "13px" }}>{formatBetrag(r.bruttobetrag, r.waehrung)}</div>
            <div style={{ ...fontUI, fontSize: "13px", color: tokens.amber, fontWeight: 600 }}>{formatDatum(r.faellig_am)}</div>
            <div className="flex items-center gap-2 invoice-actions">
              {statusAuswahl(r)}
              {ansichtButton(r)}
            </div>
          </div>
        ))}
        {offen.length === 0 && (
          <div className="px-4 py-6 text-center" style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted }}>Keine offenen Rechnungen.</div>
        )}
      </div>

      <h3 className="mt-7 mb-3" style={{ ...fontDisplay, fontSize: "15px", color: tokens.inkMuted }}>Erledigt / kein manueller Zahlungsvorgang</h3>
      <div className="invoice-table" style={{ border: `1px solid ${tokens.line}`, borderRadius: "8px", overflow: "hidden", background: tokens.paperRaised }}>
        <div className="grid px-3 py-2.5 invoice-table-head" style={{ gridTemplateColumns: "1fr 1.8fr .9fr .8fr 1.55fr", ...fontMono, fontSize: "10.5px", color: tokens.inkMuted, letterSpacing: "0.05em", borderBottom: `1px solid ${tokens.line}` }}>
          <div>EINGEGANGEN</div><div>RECHNUNG</div><div>STATUS</div><div>BETRAG</div><div>ZAHLUNGSSTATUS</div>
        </div>
        {erledigt.map((r) => (
          <div key={r.id} className="grid items-center px-3 py-2 invoice-row invoice-row-done" style={{ gridTemplateColumns: "1fr 1.8fr .9fr .8fr 1.55fr", ...fontUI, fontSize: "13px", color: tokens.inkMuted, borderBottom: `1px solid ${tokens.line}` }}>
            <span className="invoice-date" style={{ ...fontMono, fontSize: "11.5px" }}>{formatRechnungseingang(r.eingegangen_am)}</span>
            <span className="flex items-center gap-2"><CheckCircle2 size={14} style={{ color: tokens.moss }} />{r.aussteller} · {r.rechnungsnummer}</span>
            <span title={r.zahlungshinweis || ""} style={{ fontSize: "11px" }}>{statusTexte[r.zahlungsstatus] || r.zahlungsstatus}</span>
            <span style={{ ...fontMono, fontSize: "12px" }}>{formatBetrag(r.bruttobetrag, r.waehrung)}</span>
            <div className="flex items-center gap-2 invoice-actions">
              {statusAuswahl(r)}
              {ansichtButton(r)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function WissensdatenbankView({ faqEintraege, faqVorschlaege, onReload }) {
  const gruppen = [...new Set(faqEintraege.map((f) => f.kategorie))];

  async function uebernehmen(id) {
    await api.faqVorschlagUebernehmen(id);
    await onReload();
  }
  async function verwerfen(id) {
    await api.faqVorschlagVerwerfen(id);
    await onReload();
  }

  return (
    <div className="flex-1 overflow-y-auto px-8 py-6">
      <div className="flex items-center gap-2 mb-1">
        <Sparkles size={16} style={{ color: tokens.amber }} />
        <h2 style={{ ...fontDisplay, fontSize: "20px", color: tokens.mossDeep }}>Vorschläge aus Kundenanfragen</h2>
      </div>
      <p className="mb-4" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
        Fragen, die im FAQ noch nicht behandelt sind — nichts wird ohne Bestätigung veröffentlicht.
      </p>
      <div className="flex flex-col gap-3 mb-8">
        {faqVorschlaege.map((v) => (
          <div key={v.id} className="p-4" style={{ background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderLeft: `4px solid ${tokens.amber}`, borderRadius: "6px" }}>
            <div className="flex items-center justify-between mb-2">
              <Badge label={v.kategorie.toUpperCase()} color={tokens.amber} />
              <span style={{ ...fontMono, fontSize: "11px", color: tokens.inkMuted }}>Quelle: {v.quelle}</span>
            </div>
            <div style={{ ...fontSerif, fontSize: "15px", fontWeight: 600, marginBottom: "6px" }}>{v.frage}</div>
            <div style={{ ...fontSerif, fontSize: "14px", color: tokens.ink, lineHeight: 1.55 }}>{v.entwurf}</div>
            <div className="flex items-center gap-2 mt-3">
              <button onClick={() => uebernehmen(v.id)} className="flex items-center gap-1.5 px-3 py-1.5" style={{ ...fontUI, fontSize: "12.5px", fontWeight: 600, color: "#fff", background: tokens.moss, borderRadius: "6px" }}>
                <Check size={12} /> Ins FAQ übernehmen
              </button>
              <button onClick={() => verwerfen(v.id)} className="flex items-center gap-1.5 px-3 py-1.5" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}>
                <X size={12} /> Verwerfen
              </button>
            </div>
          </div>
        ))}
        {faqVorschlaege.length === 0 && (
          <div style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted }}>Keine offenen Vorschläge.</div>
        )}
      </div>

      <h2 style={{ ...fontDisplay, fontSize: "17px", marginBottom: "12px" }}>Bestehendes FAQ</h2>
      {gruppen.map((g) => (
        <div key={g} className="mb-4">
          <div style={{ ...fontMono, fontSize: "10.5px", color: tokens.inkMuted, letterSpacing: "0.05em", marginBottom: "6px" }}>{g.toUpperCase()}</div>
          {faqEintraege.filter((f) => f.kategorie === g).map((f) => (
            <div key={f.id} className="py-2.5" style={{ borderBottom: `1px solid ${tokens.line}` }}>
              <div style={{ ...fontSerif, fontSize: "14.5px", fontWeight: 600 }}>{f.frage}</div>
              <div style={{ ...fontSerif, fontSize: "14px", color: tokens.inkMuted, marginTop: "2px" }}>{f.antwort}</div>
            </div>
          ))}
        </div>
      ))}
      {faqEintraege.length === 0 && (
        <div style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted }}>Noch keine FAQ-Einträge.</div>
      )}
    </div>
  );
}

function RollenMailzugriffView({ konfiguration, onReload }) {
  const sachbearbeiter = konfiguration.rollen.find((r) => r.id === "sachbearbeiter");
  const admin = konfiguration.rollen.find((r) => r.id === "admin");
  const [auswahl, setAuswahl] = useState(() => new Set(sachbearbeiter?.klassifikation_ids || []));
  const [speichert, setSpeichert] = useState(false);
  const [meldung, setMeldung] = useState("");
  const gruppen = useMemo(() => {
    const ergebnis = {};
    for (const k of konfiguration.klassifikationen) {
      (ergebnis[k.hauptkategorie] ||= []).push(k);
    }
    return ergebnis;
  }, [konfiguration]);

  useEffect(() => {
    setAuswahl(new Set(sachbearbeiter?.klassifikation_ids || []));
  }, [sachbearbeiter?.klassifikation_ids?.join("|")]);

  function umschalten(id) {
    setAuswahl((alt) => {
      const neu = new Set(alt);
      if (neu.has(id)) neu.delete(id); else neu.add(id);
      return neu;
    });
    setMeldung("");
  }

  function gruppeSetzen(klassifikationen, erlaubt) {
    setAuswahl((alt) => {
      const neu = new Set(alt);
      for (const k of klassifikationen) {
        if (erlaubt) neu.add(k.klassifikation_id); else neu.delete(k.klassifikation_id);
      }
      return neu;
    });
  }

  async function speichern() {
    setSpeichert(true); setMeldung("");
    try {
      await api.rollenMailzugriffSpeichern("sachbearbeiter", [...auswahl]);
      setMeldung("Mailzugriff gespeichert.");
      await onReload();
    } catch (fehler) {
      setMeldung(`Speichern fehlgeschlagen: ${fehler.message}`);
    } finally { setSpeichert(false); }
  }

  const nutzerNamen = (rolle) => (rolle?.benutzer || []).map((b) => b.name).join(", ");
  return <div className="flex-1 overflow-y-auto px-8 py-6 content-view rollen-view">
    <h2 style={{ ...fontDisplay, fontSize: "20px", color: tokens.mossDeep }}>Rollen & Mailzugriff</h2>
    <p className="mb-5" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
      Admins sehen und bearbeiten alle Mailarten. Für Sachbearbeiter legen Sie die sichtbaren Klassifikationen fest.
    </p>
    <div className="grid grid-cols-2 gap-3 mb-6 rollen-summary">
      <div className="p-4" style={{ background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderLeft: `4px solid ${tokens.moss}`, borderRadius: "7px" }}>
        <div className="flex items-center gap-2"><ShieldCheck size={15} color={tokens.moss}/><b style={fontSerif}>Admin</b></div>
        <div className="mt-1" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>{nutzerNamen(admin)} · alle Mailarten</div>
      </div>
      <div className="p-4" style={{ background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderLeft: `4px solid ${tokens.amber}`, borderRadius: "7px" }}>
        <div className="flex items-center gap-2"><UserRound size={15} color={tokens.amber}/><b style={fontSerif}>Sachbearbeiter</b></div>
        <div className="mt-1" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>{nutzerNamen(sachbearbeiter)} · {auswahl.size} von {konfiguration.klassifikationen.length} Mailarten</div>
      </div>
    </div>
    <div className="p-4 mb-6" style={{ background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "7px" }}>
      <b style={fontSerif}>Grafik</b>
      <div style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>{nutzerNamen(konfiguration.rollen.find(r => r.id === "grafik"))} · Wissensdatenbank und Bilder · kein Mailzugriff</div>
    </div>
    <div className="grid grid-cols-2 gap-4 rollen-grid">
      {Object.entries(gruppen).map(([gruppe, klassifikationen]) => {
        const alle = klassifikationen.every((k) => auswahl.has(k.klassifikation_id));
        return <div key={gruppe} className="p-4" style={{ background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "7px" }}>
          <div className="flex items-center justify-between mb-2">
            <b style={{ ...fontUI, fontSize: "12.5px", color: tokens.mossDeep }}>{gruppe}</b>
            <button onClick={() => gruppeSetzen(klassifikationen, !alle)} style={{ ...fontUI, fontSize: "11px", color: tokens.moss }}>{alle ? "Gruppe abwählen" : "Gruppe auswählen"}</button>
          </div>
          {klassifikationen.map((k) => <label key={k.klassifikation_id} className="flex items-start gap-2 py-1.5" style={{ ...fontUI, fontSize: "12px", color: tokens.ink }} title={k.beschreibung}>
            <input type="checkbox" checked={auswahl.has(k.klassifikation_id)} onChange={() => umschalten(k.klassifikation_id)} />
            <span><span style={fontMono}>{k.klassifikation_id}</span>{k.beschreibung && <span className="block" style={{ fontSize: "11px", color: tokens.inkMuted }}>{k.beschreibung}</span>}</span>
          </label>)}
        </div>;
      })}
    </div>
    <div className="flex items-center gap-3 mt-5">
      <button onClick={speichern} disabled={speichert} className="px-4 py-2" style={{ ...fontUI, fontSize: "12.5px", fontWeight: 600, color: "#fff", background: tokens.moss, borderRadius: "6px", opacity: speichert ? 0.6 : 1 }}>{speichert ? "Speichert …" : "Mailzugriff speichern"}</button>
      {meldung && <span style={{ ...fontUI, fontSize: "12.5px", color: tokens.mossDeep }}>{meldung}</span>}
    </div>
  </div>;
}

function EinstellungenMenu({ active, onWaehlen, istAdmin }) {
  const [offen, setOffen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    function aussenKlick(e) {
      if (ref.current && !ref.current.contains(e.target)) setOffen(false);
    }
    document.addEventListener("mousedown", aussenKlick);
    return () => document.removeEventListener("mousedown", aussenKlick);
  }, []);

  return (
    <div className="relative settings-menu" ref={ref}>
      <button onClick={() => setOffen((o) => !o)} className="flex items-center gap-2 px-3.5 py-2.5 relative"
        style={{ ...fontUI, fontSize: "13.5px", fontWeight: active ? 600 : 500, color: active ? tokens.mossDeep : tokens.inkMuted }}>
        <Settings size={15} /> <span className="nav-label-desktop">Einstellungen</span><span className="nav-label-mobile">Mehr</span> <ChevronDown size={12} />
        {active && <span className="absolute left-0 right-0" style={{ bottom: "-1px", height: "2px", background: tokens.mossDeep }} />}
      </button>
      {offen && (
        <div className="absolute z-10 py-1 settings-dropdown" style={{ top: "100%", left: 0, minWidth: "200px", background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "6px", boxShadow: "0 4px 12px rgba(0,0,0,0.08)" }}>
          <button onClick={() => { onWaehlen("klassifikationen"); setOffen(false); }} className="w-full text-left px-3.5 py-2"
            style={{ ...fontUI, fontSize: "13px", color: tokens.ink }}>
            Mail-Klassifikationen
          </button>
          <button onClick={() => { onWaehlen("aktionslog"); setOffen(false); }} className="w-full text-left px-3.5 py-2"
            style={{ ...fontUI, fontSize: "13px", color: tokens.ink }}>
            Aktionslog
          </button>
          {istAdmin && (
            <button onClick={() => { onWaehlen("rollen"); setOffen(false); }} className="w-full text-left px-3.5 py-2"
              style={{ ...fontUI, fontSize: "13px", color: tokens.ink }}>
              Rollen & Mailzugriff
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function KlassifikationZeile({ klassifikation: k, onGespeichert }) {
  const fachlicheAufgaben = (k.aufgaben ?? []).map((a) => a.aufgabe_typ);
  const [beschreibung, setBeschreibung] = useState(k.beschreibung ?? "");
  const [zielpostfach, setZielpostfach] = useState(k.zielpostfach ?? "");
  const [zielordner, setZielordner] = useState(k.zielordner ?? "");
  const [aufgaben, setAufgaben] = useState(fachlicheAufgaben);
  const [speichert, setSpeichert] = useState(false);
  const [meldung, setMeldung] = useState("");

  function aufgabeAendern(index, wert) {
    setAufgaben((alt) => alt.map((a, i) => i === index ? wert : a));
    setMeldung("");
  }

  function aufgabeEntfernen(index) {
    setAufgaben((alt) => alt.filter((_, i) => i !== index));
    setMeldung("");
  }

  function aufgabeHinzufuegen(wert) {
    if (!wert) return;
    setAufgaben((alt) => [...alt, wert]);
    setMeldung("");
  }

  async function speichern() {
    setSpeichert(true);
    setMeldung("");
    try {
      await api.klassifikationSpeichern(k.klassifikation_id, {
        beschreibung,
        zielpostfach,
        zielordner,
        aufgaben,
      });
      setMeldung("Gespeichert");
      await onGespeichert();
    } catch (e) {
      setMeldung(e.message);
    } finally {
      setSpeichert(false);
    }
  }

  return (
    <div className="grid items-start px-4 py-3 classification-row" style={{ gridTemplateColumns: "1.3fr 1.8fr .65fr 1.25fr 2.2fr", borderBottom: `1px solid ${tokens.line}` }}>
      <div>
        <Badge label={k.klassifikation_id} color={farbeFuerKategorie(k.hauptkategorie)} />
      </div>
      <div>
        <div style={{ ...fontSerif, fontSize: "14px", fontWeight: 600 }}>{k.hauptkategorie} · {k.unterkategorie}</div>
        <textarea
          value={beschreibung}
          onChange={(e) => { setBeschreibung(e.target.value); setMeldung(""); }}
          maxLength={4000}
          rows={4}
          aria-label={`Beschreibung für ${k.klassifikation_id}`}
          style={{ ...fontSerif, fontSize: "13px", lineHeight: 1.4, color: tokens.ink, width: "100%", marginTop: "5px", padding: "7px 8px", resize: "vertical", background: tokens.paper, border: `1px solid ${tokens.line}`, borderRadius: "5px" }}
        />
      </div>
      <div style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>{k.standard_prio}</div>
      <div className="pr-3 flex flex-col gap-1.5">
        <input
          value={zielpostfach}
          onChange={(e) => { setZielpostfach(e.target.value); setMeldung(""); }}
          placeholder="Zielpostfach"
          style={{ ...fontUI, fontSize: "12.5px", width: "100%", padding: "6px 7px", background: tokens.paper, border: `1px solid ${tokens.line}`, borderRadius: "5px" }}
        />
        <input
          value={zielordner}
          onChange={(e) => { setZielordner(e.target.value); setMeldung(""); }}
          placeholder="Zielordner"
          style={{ ...fontUI, fontSize: "12.5px", width: "100%", padding: "6px 7px", background: tokens.paper, border: `1px solid ${tokens.line}`, borderRadius: "5px" }}
        />
      </div>
      <div className="flex flex-col gap-2">
        {aufgaben.map((aufgabe, index) => (
          <div key={index} className="flex items-center gap-2">
            <select
              value={aufgabe}
              onChange={(e) => aufgabeAendern(index, e.target.value)}
              style={{ ...fontUI, fontSize: "12.5px", flex: 1, padding: "6px 7px", background: tokens.paper, border: `1px solid ${tokens.line}`, borderRadius: "5px" }}
            >
              {!EDITIERBARE_AKTIONEN.includes(aufgabe) && (
                <option value={aufgabe} disabled>
                  {AKTION_LABEL[aufgabe] ?? aufgabe} (noch nicht implementiert)
                </option>
              )}
              {EDITIERBARE_AKTIONEN.map((aktion) => (
                <option key={aktion} value={aktion}>{AKTION_LABEL[aktion]}</option>
              ))}
            </select>
            <button
              onClick={() => aufgabeEntfernen(index)}
              title="Aktion entfernen"
              className="p-1.5"
              style={{ color: tokens.rust, border: `1px solid ${tokens.line}`, borderRadius: "5px" }}
            >
              <X size={13} />
            </button>
          </div>
        ))}
        <select
          value=""
          onChange={(e) => aufgabeHinzufuegen(e.target.value)}
          style={{ ...fontUI, fontSize: "12.5px", padding: "6px 7px", color: tokens.inkMuted, background: tokens.paperRaised, border: `1px dashed ${tokens.line}`, borderRadius: "5px" }}
        >
          <option value="">Aktion hinzufügen …</option>
          {EDITIERBARE_AKTIONEN.map((aktion) => (
            <option key={aktion} value={aktion}>{AKTION_LABEL[aktion]}</option>
          ))}
        </select>
        <div className="flex items-center gap-2">
          <button
            onClick={speichern}
            disabled={speichert}
            className="flex items-center gap-1.5 px-2.5 py-1.5"
            style={{ ...fontUI, fontSize: "12.5px", color: "#fff", background: tokens.moss, borderRadius: "5px", opacity: speichert ? .6 : 1 }}
          >
            <Check size={13} /> {speichert ? "Speichert …" : "Speichern"}
          </button>
          {meldung && (
            <span style={{ ...fontUI, fontSize: "11.5px", color: meldung === "Gespeichert" ? tokens.mossDeep : tokens.rust }}>
              {meldung}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

function KlassifikationenView({ katalog, onReload }) {
  return (
    <div className="flex-1 overflow-y-auto px-8 py-6 content-view classifications-view">
      <h2 style={{ ...fontDisplay, fontSize: "20px", color: tokens.mossDeep, marginBottom: "4px" }}>Mail-Klassifikationen</h2>
      <p className="mb-5" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
        Legt fest, wie eingehende Mails eingeordnet werden und was danach automatisch passiert.
        Zielordner und Aufgaben gelten für künftig klassifizierte Mails. {katalog.length} Einträge.
      </p>

      <div className="classification-table" style={{ border: `1px solid ${tokens.line}`, borderRadius: "8px", overflow: "hidden", background: tokens.paperRaised }}>
        <div className="grid px-4 py-2.5 classification-head" style={{ gridTemplateColumns: "1.3fr 1.8fr .65fr 1.25fr 2.2fr", ...fontMono, fontSize: "10.5px", color: tokens.inkMuted, letterSpacing: "0.05em", borderBottom: `1px solid ${tokens.line}` }}>
          <div>ID</div><div>BESCHREIBUNG</div><div>PRIO</div><div>POSTFACH / ORDNER</div><div>AKTIONEN IN REIHENFOLGE</div>
        </div>
        {katalog.map((k) => (
          <KlassifikationZeile
            key={k.klassifikation_id}
            klassifikation={k}
            onGespeichert={onReload}
          />
        ))}
        {katalog.length === 0 && (
          <div className="px-4 py-6 text-center" style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted }}>
            Noch keine Klassifikationen importiert.
          </div>
        )}
      </div>
    </div>
  );
}

function AktionslogMailDialog({ mailId, onSchliessen }) {
  const [mail, setMail] = useState(null);
  const [laedt, setLaedt] = useState(true);
  const [fehler, setFehler] = useState("");
  const [anhangFehler, setAnhangFehler] = useState("");

  useEffect(() => {
    let aktiv = true;
    setMail(null);
    setLaedt(true);
    setFehler("");
    setAnhangFehler("");
    api.aktionslogMail(mailId)
      .then((daten) => {
        if (aktiv) setMail(daten);
      })
      .catch((error) => {
        if (aktiv) setFehler(error.message);
      })
      .finally(() => {
        if (aktiv) setLaedt(false);
      });
    return () => { aktiv = false; };
  }, [mailId]);

  useEffect(() => {
    const tastePruefen = (ereignis) => {
      if (ereignis.key === "Escape") onSchliessen();
    };
    document.addEventListener("keydown", tastePruefen);
    return () => document.removeEventListener("keydown", tastePruefen);
  }, [onSchliessen]);

  async function anhangHerunterladen(index, dateiname) {
    setAnhangFehler("");
    try {
      await mailAnhangHerunterladen(mail.id, index, dateiname);
    } catch (error) {
      setAnhangFehler(error.message || "Anhang konnte nicht heruntergeladen werden.");
    }
  }

  return (
    <div
      className="fixed inset-0 flex items-center justify-center p-4"
      role="presentation"
      onMouseDown={(ereignis) => {
        if (ereignis.target === ereignis.currentTarget) onSchliessen();
      }}
      style={{ zIndex: 1200, background: "rgba(36, 42, 31, 0.48)" }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Mail aus dem Aktionslog"
        className="w-full flex flex-col overflow-hidden"
        style={{
          maxWidth: "980px",
          maxHeight: "92vh",
          background: tokens.paper,
          border: `1px solid ${tokens.line}`,
          borderRadius: "10px",
          boxShadow: "0 18px 55px rgba(36, 42, 31, 0.3)",
        }}
      >
        <div className="flex items-start justify-between gap-4 px-5 py-4" style={{ background: tokens.paperRaised, borderBottom: `1px solid ${tokens.line}` }}>
          <div>
            <div style={{ ...fontMono, fontSize: "10.5px", color: tokens.inkMuted, letterSpacing: "0.05em" }}>
              MAIL-WIEDERANSICHT · NUR LESEN
            </div>
            <h3 style={{ ...fontDisplay, fontSize: "19px", marginTop: "4px" }}>
              {mail?.betreff_deutsch || mail?.betreff || "Mail wird geladen …"}
            </h3>
            {mail && (
              <div style={{ ...fontUI, fontSize: "12px", color: tokens.inkMuted, marginTop: "3px" }}>
                {mail.absender_name || mail.absender_adresse}
                {mail.absender_adresse && mail.absender_adresse !== mail.absender_name
                  ? ` <${mail.absender_adresse}>`
                  : ""}
                {` · ${formatZeitpunkt(mail.empfangen_am)}`}
              </div>
            )}
          </div>
          <button type="button" onClick={onSchliessen} aria-label="Mailansicht schließen" className="p-2" style={{ color: tokens.inkMuted }}>
            <X size={18} />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto">
          {laedt && (
            <div className="px-5 py-8 text-center" style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted }}>
              Mail wird geladen …
            </div>
          )}
          {fehler && (
            <div className="m-4 px-4 py-3" role="alert" style={{ ...fontUI, fontSize: "12.5px", color: tokens.rust, background: tokens.rustPale, border: `1px solid ${tokens.rust}`, borderRadius: "6px" }}>
              {fehler}
            </div>
          )}
          {mail && (
            <>
              <div className="flex flex-wrap items-center gap-2 px-5 py-3" style={{ borderBottom: `1px solid ${tokens.line}` }}>
                <Badge label={mail.klassifikation_id || "UNKLASSIFIZIERT"} color={tokens.moss} />
                <span style={{ ...fontUI, fontSize: "11.5px", color: mail.im_krautl_posteingang ? tokens.mossDeep : tokens.inkMuted }}>
                  {mail.im_krautl_posteingang ? "Noch im Krautl-Posteingang" : "Bereits aus dem Krautl-Posteingang entfernt"}
                </span>
                {mail.quellpostfach && (
                  <span style={{ ...fontUI, fontSize: "11.5px", color: tokens.inkMuted }}>
                    · {mail.quellpostfach}
                  </span>
                )}
              </div>
              {mail.notiz && (
                <div className="mx-5 mt-4 p-3" style={{ background: tokens.rustPale, border: `1px solid ${tokens.rust}`, borderRadius: "7px" }}>
                  <div className="flex items-center gap-1.5" style={{ ...fontUI, fontSize: "12px", fontWeight: 700, color: tokens.rust }}>
                    <StickyNote size={13} /> Interne Notiz
                  </div>
                  <div className="mt-2" style={{ ...fontSerif, fontSize: "14px", lineHeight: 1.55, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                    {mail.notiz.text}
                  </div>
                  <div className="mt-2" style={{ ...fontUI, fontSize: "10.5px", color: tokens.inkMuted }}>
                    Zuletzt von {mail.notiz.bearbeitet_von} bearbeitet · {formatZeitpunkt(mail.notiz.geaendert_am)}
                  </div>
                </div>
              )}
              {mail.text_deutsch && (
                <div className="mx-5 mt-4 p-3" style={{ background: tokens.mossPale, border: `1px solid ${tokens.line}`, borderRadius: "7px" }}>
                  <div style={{ ...fontMono, fontSize: "10px", color: tokens.mossDeep, letterSpacing: "0.05em" }}>
                    DEUTSCHE ARBEITSÜBERSETZUNG
                  </div>
                  <div className="mt-2" style={{ ...fontSerif, fontSize: "14px", lineHeight: 1.55, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                    {mail.text_deutsch}
                  </div>
                </div>
              )}
              {(mail.abgelehnte_prueffassungen || []).map(fassung => <details key={fassung.id} className="m-5 p-4" style={{ background: tokens.amberPale, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}>
                <summary style={{ cursor: "pointer", fontWeight: 600 }}>Abgelehnter Antwortentwurf #{fassung.entwurf_id} · {formatZeitpunkt(fassung.geprueft_am)}</summary>
                <div className="mt-2" style={{ ...fontSerif, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{fassung.text}</div>
              </details>)}
              {(mail.offene_entwuerfe || []).map(entwurf => <details key={entwurf.id} className="m-5 p-4" style={{ background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}>
                <summary style={{ cursor: "pointer", fontWeight: 600 }}>{entwurf.ist_vorschlag ? "Ursprünglicher Antwortvorschlag" : "Gespeicherte Arbeitsfassung"} · Entwurf #{entwurf.id}</summary>
                <div className="mt-2" style={{ ...fontSerif, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{entwurf.text}</div>
              </details>)}
              {(mail.gesendete_antworten || []).map(antwort => <section key={antwort.id} className="m-5 p-4" style={{ background: tokens.mossPale, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}>
                <h4 style={{ ...fontUI, fontWeight: 600 }}>Gesendete Antwort · {formatZeitpunkt(antwort.versendet_am)}</h4>
                <div className="mt-2" style={{ ...fontSerif, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{antwort.text || "Kein Antworttext gespeichert."}</div>
                {antwort.text_deutsch && antwort.text_deutsch !== antwort.text && <details className="mt-3"><summary>Deutsche Fassung</summary><div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{antwort.text_deutsch}</div></details>}
              </section>)}
              <MailInhalt
                key={mail.id}
                mail={{ id: mail.id, betreff: mail.betreff, snippet: mail.text_auszug }}
              />
              {anhangFehler && <p role="alert" className="px-5 py-2" style={{ color: tokens.rust }}>{anhangFehler}</p>}
              {(mail.anhang_dateinamen || []).length > 0 && (
                <div className="px-5 py-4 flex flex-wrap gap-2" style={{ borderTop: `1px solid ${tokens.line}` }}>
                  {mail.anhang_dateinamen.map((dateiname, index) => (
                    <button
                      type="button"
                      key={`${dateiname}-${index}`}
                      onClick={() => anhangHerunterladen(index, dateiname)}
                      title={`${dateiname} herunterladen`}
                      className="flex items-center gap-1.5 px-2.5 py-1.5"
                      style={{ ...fontUI, fontSize: "12px", color: tokens.ink, background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "6px" }}
                    >
                      <Paperclip size={12} /> {dateiname}
                    </button>
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

function AktionslogView() {
  const [monat, setMonat] = useState("");
  const [tagImMonat, setTagImMonat] = useState("");
  const [ereignis, setEreignis] = useState("");
  const [klassifikation, setKlassifikation] = useState("");
  const [suchbegriff, setSuchbegriff] = useState("");
  const [aktiveSuche, setAktiveSuche] = useState("");
  const [seite, setSeite] = useState(1);
  const [proSeite, setProSeite] = useState(50);
  const [antwort, setAntwort] = useState({ eintraege: [], gesamt: 0, seite: 1, seiten: 1, monate: [], ereignisse: [], klassifikationen: [] });
  const [laedt, setLaedt] = useState(true);
  const [fehler, setFehler] = useState("");
  const [ausgewaehlteMailId, setAusgewaehlteMailId] = useState(null);

  const tageImMonat = useMemo(() => {
    if (!monat) return 0;
    const [jahr, monatsnummer] = monat.split("-").map(Number);
    return new Date(jahr, monatsnummer, 0).getDate();
  }, [monat]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setAktiveSuche(suchbegriff.trim());
      setSeite(1);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [suchbegriff]);

  useEffect(() => {
    let aktiv = true;
    setLaedt(true);
    setFehler("");
    const tag = monat && tagImMonat
      ? `${monat}-${String(tagImMonat).padStart(2, "0")}`
      : "";
    api.aktionslog({ monat, tag, ereignis, klassifikation, suche: aktiveSuche, seite, proSeite })
      .then((daten) => {
        if (aktiv) setAntwort(daten);
      })
      .catch((error) => {
        if (aktiv) setFehler(error.message);
      })
      .finally(() => {
        if (aktiv) setLaedt(false);
      });
    return () => { aktiv = false; };
  }, [monat, tagImMonat, ereignis, klassifikation, aktiveSuche, seite, proSeite]);

  const eintraege = antwort.eintraege ?? [];
  const ersterEintrag = antwort.gesamt === 0 ? 0 : (antwort.seite - 1) * antwort.pro_seite + 1;
  const letzterEintrag = Math.min(antwort.gesamt, antwort.seite * antwort.pro_seite);

  return (
    <div className="flex-1 overflow-y-auto px-8 py-6 content-view action-log-view">
      <h2 style={{ ...fontDisplay, fontSize: "20px", color: tokens.mossDeep, marginBottom: "4px" }}>Aktionslog</h2>
      <p className="mb-4" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
        Was Krautl tatsächlich getan hat — Klassifizierungen, Bestätigungen und Verschiebe-Versuche,
        neueste zuerst.
      </p>

      <div className="action-log-filter flex items-end gap-3 mb-4" style={{ flexWrap: "wrap" }}>
        <label style={{ ...fontUI, fontSize: "11px", color: tokens.inkMuted }}>
          <span className="block mb-1">SUCHE</span>
          <div className="flex items-center" style={{ minWidth: "290px", border: `1px solid ${tokens.line}`, borderRadius: "6px", background: tokens.paperRaised }}>
            <Search size={14} style={{ marginLeft: "9px", flexShrink: 0 }} />
            <input
              type="search"
              value={suchbegriff}
              onChange={(event) => setSuchbegriff(event.target.value)}
              placeholder="Name, Mailadresse oder Betreff …"
              aria-label="Aktionslog durchsuchen"
              style={{ flex: 1, minWidth: 0, border: 0, outline: 0, background: "transparent", padding: "8px 7px", color: tokens.ink }}
            />
            {suchbegriff && (
              <button
                type="button"
                onClick={() => { setSuchbegriff(""); setAktiveSuche(""); setSeite(1); }}
                aria-label="Suche löschen"
                title="Suche löschen"
                style={{ padding: "7px", color: tokens.inkMuted }}
              >
                <X size={13} />
              </button>
            )}
          </div>
        </label>
        <label style={{ ...fontUI, fontSize: "11px", color: tokens.inkMuted }}>
          <span className="block mb-1">MONAT</span>
          <select
            value={monat}
            onChange={(event) => {
              setMonat(event.target.value);
              setTagImMonat("");
              setSeite(1);
            }}
            style={{ minWidth: "165px", border: `1px solid ${tokens.line}`, borderRadius: "6px", background: tokens.paperRaised, padding: "8px 9px", color: tokens.ink }}
          >
            <option value="">Alle Monate</option>
            {(antwort.monate || []).map((wert) => (
              <option key={wert} value={wert}>{formatMonatsauswahl(wert)}</option>
            ))}
          </select>
        </label>
        <label style={{ ...fontUI, fontSize: "11px", color: tokens.inkMuted }}>
          <span className="block mb-1">EREIGNIS</span>
          <select
            value={ereignis}
            onChange={(event) => { setEreignis(event.target.value); setSeite(1); }}
            style={{ minWidth: "215px", border: `1px solid ${tokens.line}`, borderRadius: "6px", background: tokens.paperRaised, padding: "8px 9px", color: tokens.ink }}
          >
            <option value="">Alle Ereignisse</option>
            {(antwort.ereignisse || []).map((wert) => (
              <option key={wert} value={wert}>{EREIGNIS_LABEL[wert] ?? wert}</option>
            ))}
          </select>
        </label>
        <label style={{ ...fontUI, fontSize: "11px", color: tokens.inkMuted }}>
          <span className="block mb-1">MAIL-KLASSIFIKATION</span>
          <select
            value={klassifikation}
            onChange={(event) => { setKlassifikation(event.target.value); setSeite(1); }}
            style={{ minWidth: "230px", border: `1px solid ${tokens.line}`, borderRadius: "6px", background: tokens.paperRaised, padding: "8px 9px", color: tokens.ink }}
          >
            <option value="">Alle Klassifikationen</option>
            {(antwort.klassifikationen || []).map((wert) => (
              <option key={wert} value={wert}>{wert}</option>
            ))}
          </select>
        </label>
        <label style={{ ...fontUI, fontSize: "11px", color: tokens.inkMuted }}>
          <span className="block mb-1">TAG (OPTIONAL)</span>
          <select
            value={tagImMonat}
            disabled={!monat}
            onChange={(event) => { setTagImMonat(event.target.value); setSeite(1); }}
            style={{ minWidth: "105px", border: `1px solid ${tokens.line}`, borderRadius: "6px", background: tokens.paperRaised, padding: "8px 9px", color: tokens.ink }}
          >
            <option value="">Alle Tage</option>
            {Array.from({ length: tageImMonat }, (_, index) => index + 1).map((tag) => (
              <option key={tag} value={tag}>{tag}.</option>
            ))}
          </select>
        </label>
        <label style={{ ...fontUI, fontSize: "11px", color: tokens.inkMuted }}>
          <span className="block mb-1">EINTRÄGE PRO SEITE</span>
          <select
            value={proSeite}
            onChange={(event) => { setProSeite(Number(event.target.value)); setSeite(1); }}
            style={{ minWidth: "90px", border: `1px solid ${tokens.line}`, borderRadius: "6px", background: tokens.paperRaised, padding: "8px 9px", color: tokens.ink }}
          >
            {[25, 50, 100, 200].map((anzahl) => <option key={anzahl} value={anzahl}>{anzahl}</option>)}
          </select>
        </label>
        {(monat || tagImMonat || ereignis || klassifikation || suchbegriff || aktiveSuche) && (
          <button
            type="button"
            onClick={() => { setMonat(""); setTagImMonat(""); setEreignis(""); setKlassifikation(""); setSuchbegriff(""); setAktiveSuche(""); setSeite(1); }}
            style={{ ...fontUI, fontSize: "12px", border: `1px solid ${tokens.line}`, borderRadius: "6px", padding: "8px 11px", background: tokens.paperRaised, color: tokens.inkMuted }}
          >
            Filter löschen
          </button>
        )}
      </div>

      {fehler && (
        <div className="mb-4 px-4 py-3" style={{ ...fontUI, fontSize: "12.5px", color: tokens.rust, background: tokens.rustPale, border: `1px solid ${tokens.rust}`, borderRadius: "6px" }}>
          Aktionslog konnte nicht geladen werden: {fehler}
        </div>
      )}

      <div className="action-log-table" style={{ border: `1px solid ${tokens.line}`, borderRadius: "8px", overflow: "hidden", background: tokens.paperRaised }}>
        <div className="grid px-4 py-2.5 action-log-head" style={{ gridTemplateColumns: "0.75fr 1.1fr 1.2fr 1.25fr 1fr 0.7fr 2fr", ...fontMono, fontSize: "10.5px", color: tokens.inkMuted, letterSpacing: "0.05em", borderBottom: `1px solid ${tokens.line}` }}>
          <div>ZEIT</div><div>EREIGNIS</div><div>MAIL VON</div><div>KLASSIFIKATION</div><div>AUSGELÖST VON</div><div>MAIL</div><div>DETAIL</div>
        </div>
        {eintraege.map((e) => (
          <div key={e.id} className="grid items-start px-4 py-3 action-log-row" style={{ gridTemplateColumns: "0.75fr 1.1fr 1.2fr 1.25fr 1fr 0.7fr 2fr", borderBottom: `1px solid ${tokens.line}` }}>
            <div style={{ ...fontMono, fontSize: "12px", color: tokens.inkMuted }}>{formatZeitpunkt(e.erstellt_am)}</div>
            <div>
              <Badge label={(EREIGNIS_LABEL[e.ereignis] ?? e.ereignis).toUpperCase()} color={farbeFuerEreignis(e.ereignis)} />
            </div>
            <div>
              <div style={{ ...fontSerif, fontSize: "13.5px" }}>
                {e.mail_absender_name || e.mail_absender_adresse || "—"}
              </div>
              {e.mail_absender_adresse && e.mail_absender_adresse !== e.mail_absender_name && (
                <div style={{ ...fontMono, fontSize: "10px", color: tokens.inkMuted, marginTop: "2px", overflowWrap: "anywhere" }}>
                  {e.mail_absender_adresse}
                </div>
              )}
            </div>
            <div>
              {e.mail_klassifikation
                ? <Badge label={e.mail_klassifikation} color={farbeFuerKategorie(e.mail_klassifikation)} />
                : <span style={{ ...fontUI, fontSize: "12px", color: tokens.inkMuted }}>—</span>}
            </div>
            <div style={{ ...fontUI, fontSize: "12.5px", color: tokens.ink }}>{e.ausgeloest_von || "Krautl"}</div>
            <div className="flex items-center gap-1.5">
              {e.mail_verfuegbar ? (
                <button
                  type="button"
                  onClick={() => setAusgewaehlteMailId(e.mail_id)}
                  title={`Mail ansehen${e.mail_betreff ? `: ${e.mail_betreff}` : ""}`}
                  className="inline-flex items-center gap-1 px-2 py-1"
                  style={{ ...fontUI, fontSize: "11px", color: tokens.mossDeep, background: tokens.mossPale, border: `1px solid ${tokens.moss}`, borderRadius: "5px" }}
                >
                  <Eye size={11} /> Ansehen
                </button>
              ) : (
                <span style={{ ...fontUI, fontSize: "12px", color: tokens.inkMuted }}>—</span>
              )}
              {e.hat_notiz && (
                <button
                  type="button"
                  onClick={() => setAusgewaehlteMailId(e.mail_id)}
                  title="Mail mit interner Notiz anzeigen"
                  aria-label="Interne Notiz vorhanden; Mail und Notiz anzeigen"
                  className="inline-flex items-center justify-center rounded-full"
                  style={{ width: "24px", height: "24px", color: "#fff", background: "#D9251D" }}
                >
                  <StickyNote size={11} />
                </button>
              )}
            </div>
            <div style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted, wordBreak: "break-word" }}>{e.detail}</div>
          </div>
        ))}
        {!laedt && !fehler && eintraege.length === 0 && (
          <div className="px-4 py-6 text-center" style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted }}>
            Für diesen Zeitraum wurden keine Aktionen protokolliert.
          </div>
        )}
        {laedt && (
          <div className="px-4 py-6 text-center" style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted }}>
            Aktionslog wird geladen …
          </div>
        )}
      </div>

      <div className="flex items-center justify-between gap-3 mt-4" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted, flexWrap: "wrap" }}>
        <span>{ersterEintrag}–{letzterEintrag} von {antwort.gesamt} Einträgen</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={seite <= 1 || laedt}
            onClick={() => setSeite((wert) => Math.max(1, wert - 1))}
            style={{ border: `1px solid ${tokens.line}`, borderRadius: "6px", padding: "7px 11px", background: tokens.paperRaised, color: tokens.ink, opacity: seite <= 1 || laedt ? 0.45 : 1 }}
          >
            Zurück
          </button>
          <span>Seite {antwort.seite} von {antwort.seiten}</span>
          <button
            type="button"
            disabled={seite >= antwort.seiten || laedt}
            onClick={() => setSeite((wert) => wert + 1)}
            style={{ border: `1px solid ${tokens.line}`, borderRadius: "6px", padding: "7px 11px", background: tokens.paperRaised, color: tokens.ink, opacity: seite >= antwort.seiten || laedt ? 0.45 : 1 }}
          >
            Weiter
          </button>
        </div>
      </div>
      {ausgewaehlteMailId != null && (
        <AktionslogMailDialog
          mailId={ausgewaehlteMailId}
          onSchliessen={() => setAusgewaehlteMailId(null)}
        />
      )}
    </div>
  );
}

function verwendeKrautlDaten(onNichtAngemeldet, benutzer, alleMails) {
  const [daten, setDaten] = useState(null);
  const [fehler, setFehler] = useState(null);
  const laufenderAbruf = useRef(null);

  const laden = useCallback(async ({
    imHintergrund = false,
    nachLaufendemAbruf = false,
  } = {}) => {
    while (laufenderAbruf.current) {
      if (imHintergrund && !nachLaufendemAbruf) return laufenderAbruf.current;
      await laufenderAbruf.current;
    }

    const abruf = (async () => {
      try {
        const istAdmin = benutzer?.rolle === "admin";
        const [health, mails, mailZaehler, katalog, rechnungen, faq, faqVorschlaege, wissensbasis, wissensvorschlaege, entwuerfe, rollenMailzugriff] = await Promise.all([
          api.health(), api.mails(alleMails), api.mailZaehler(), api.klassifikationen(), api.rechnungen(), api.faq(), api.faqVorschlaege(), api.wissensbasis(), api.wissensvorschlaege(), api.entwuerfe(alleMails),
          istAdmin ? api.rollenMailzugriff() : Promise.resolve(null),
        ]);
        setDaten({ health, mails, mailZaehler, katalog, rechnungen, faq, faqVorschlaege, wissensbasis, wissensvorschlaege, entwuerfe, rollenMailzugriff });
        setFehler(null);
      } catch (e) {
        if (e.status === 401) {
          onNichtAngemeldet();
          return;
        }
        // Ein vorübergehender Hintergrundfehler soll die bereits sichtbare
        // Oberfläche nicht durch eine Fehlerseite ersetzen.
        if (!imHintergrund) setFehler(e.message);
      }
    })();
    laufenderAbruf.current = abruf;
    try {
      await abruf;
    } finally {
      if (laufenderAbruf.current === abruf) laufenderAbruf.current = null;
    }
  }, [onNichtAngemeldet, benutzer, alleMails]);

  const mailspalteLaden = useCallback(async () => {
    if (document.visibilityState !== "visible") return undefined;
    if (laufenderAbruf.current) return laufenderAbruf.current;

    const abruf = (async () => {
      try {
        const [mails, mailZaehler] = await Promise.all([
          api.mails(alleMails),
          api.mailZaehler(),
        ]);
        setDaten((aktuell) => (
          aktuell ? { ...aktuell, mails, mailZaehler } : aktuell
        ));
      } catch (e) {
        if (e.status === 401) onNichtAngemeldet();
        // Ein fehlgeschlagener Kurzabruf lässt die vorhandene Liste stehen.
        // Der vollständige 30-Sekunden-Abruf versucht es erneut.
      }
    })();
    laufenderAbruf.current = abruf;
    try {
      await abruf;
    } finally {
      if (laufenderAbruf.current === abruf) laufenderAbruf.current = null;
    }
    return undefined;
  }, [onNichtAngemeldet, alleMails]);

  useEffect(() => {
    laden();

    const vollstaendigesIntervall = window.setInterval(
      () => {
        if (document.visibilityState === "visible") {
          laden({ imHintergrund: true, nachLaufendemAbruf: true });
        }
      },
      30_000,
    );
    const mailspaltenIntervall = window.setInterval(
      () => mailspalteLaden(),
      10_000,
    );
    const beiRueckkehr = () => {
      if (document.visibilityState === "visible") {
        laden({ imHintergrund: true, nachLaufendemAbruf: true });
      }
    };
    document.addEventListener("visibilitychange", beiRueckkehr);
    window.addEventListener("focus", beiRueckkehr);

    return () => {
      window.clearInterval(vollstaendigesIntervall);
      window.clearInterval(mailspaltenIntervall);
      document.removeEventListener("visibilitychange", beiRueckkehr);
      window.removeEventListener("focus", beiRueckkehr);
    };
  }, [laden, mailspalteLaden]);

  return { daten, fehler, neuLaden: laden };
}

function LoginView({ onAngemeldet }) {
  const [benutzername, setBenutzername] = useState("");
  const [passwort, setPasswort] = useState("");
  const [laeuft, setLaeuft] = useState(false);
  const [fehler, setFehler] = useState("");

  async function absenden(e) {
    e.preventDefault();
    setLaeuft(true);
    setFehler("");
    try {
      const benutzer = await api.login(benutzername, passwort);
      onAngemeldet(benutzer);
    } catch (error) {
      setFehler(
        error.status === 401
          ? "Benutzername oder Passwort ist nicht richtig."
          : error.message
      );
    } finally {
      setLaeuft(false);
    }
  }

  return (
    <div className="w-full h-full min-h-screen flex items-center justify-center p-6" style={{ background: tokens.paper }}>
      <form onSubmit={absenden} className="w-full p-7" style={{ maxWidth: "390px", background: tokens.paperRaised, border: `1px solid ${tokens.line}`, borderRadius: "10px" }}>
        <img src={logo} alt="Krautl" style={{ height: "48px", width: "auto", margin: "0 auto 24px" }} />
        <h1 style={{ ...fontDisplay, fontSize: "22px", color: tokens.mossDeep }}>Bei Krautl anmelden</h1>
        <p style={{ ...fontUI, fontSize: "13px", color: tokens.inkMuted, marginTop: "5px", marginBottom: "20px" }}>
          Bitte mit Deinem persönlichen Konto anmelden.
        </p>
        <label style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
          Benutzername
          <input
            autoFocus
            autoComplete="username"
            value={benutzername}
            onChange={(e) => setBenutzername(e.target.value)}
            className="block w-full mt-1.5 px-3 py-2.5"
            style={{ ...fontUI, fontSize: "14px", background: tokens.paper, border: `1px solid ${tokens.line}`, borderRadius: "6px", color: tokens.ink }}
          />
        </label>
        <label className="block mt-4" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>
          Passwort
          <input
            type="password"
            autoComplete="current-password"
            value={passwort}
            onChange={(e) => setPasswort(e.target.value)}
            className="block w-full mt-1.5 px-3 py-2.5"
            style={{ ...fontUI, fontSize: "14px", background: tokens.paper, border: `1px solid ${tokens.line}`, borderRadius: "6px", color: tokens.ink }}
          />
        </label>
        {fehler && <div className="mt-3" style={{ ...fontUI, fontSize: "12.5px", color: tokens.rust }}>{fehler}</div>}
        <button
          type="submit"
          disabled={laeuft || !benutzername || !passwort}
          className="w-full mt-5 px-3 py-2.5 disabled:opacity-50"
          style={{ ...fontUI, fontSize: "13.5px", fontWeight: 600, color: "#fff", background: tokens.moss, borderRadius: "6px" }}
        >
          {laeuft ? "Anmeldung läuft …" : "Anmelden"}
        </button>
      </form>
    </div>
  );
}

export default function KrautlUI() {
  const [benutzer, setBenutzer] = useState(undefined);

  useEffect(() => {
    api.angemeldeterBenutzer()
      .then(setBenutzer)
      .catch(() => setBenutzer(null));
  }, []);

  if (benutzer === undefined) {
    return (
      <div className="w-full h-full min-h-screen flex items-center justify-center" style={{ ...fontUI, background: tokens.paper, color: tokens.inkMuted }}>
        Anmeldung wird geprüft …
      </div>
    );
  }
  if (!benutzer) {
    return <LoginView onAngemeldet={setBenutzer} />;
  }
  const Anwendung = benutzer.rolle === "grafik" ? GrafikAnwendung : KrautlAnwendung;
  return (
    <Anwendung
      benutzer={benutzer}
      onAbmelden={async () => {
        try {
          await api.logout();
        } finally {
          setBenutzer(null);
        }
      }}
    />
  );
}

function KrautlAnwendung({ benutzer, onAbmelden }) {
  const [tab, setTab] = useState("posteingang");
  const [archivBereich, setArchivBereich] = useState("whatsapp");
  const [alleMails, setAlleMails] = useState(true);
  const { daten, fehler, neuLaden } = verwendeKrautlDaten(onAbmelden, benutzer, alleMails);

  const abgeleitet = useMemo(() => {
    if (!daten) return null;
    const katalogNachId = Object.fromEntries(daten.katalog.map((k) => [k.klassifikation_id, k]));
    const entwurfNachMailId = Object.fromEntries(daten.entwuerfe.map((e) => [e.mail_id, e]));
    const mailsNachId = Object.fromEntries(daten.mails.map((m) => [m.id, m]));

    const mails = daten.mails.map((m) => {
      const klass = katalogNachId[m.klassifikation_id];
      const felder = {};
      if (m.kundennummer) felder["Kundennummer"] = m.kundennummer;
      if (m.bestellnummer) felder["Bestellnummer"] = m.bestellnummer;
      if (m.rechnungsnummer) felder["Rechnungsnummer"] = m.rechnungsnummer;
      if (m.spam_score != null) felder["Spam-Score"] = m.spam_score;
      const entwurfRoh = entwurfNachMailId[m.id];
      return {
        id: m.id,
        empfangenAm: m.empfangen_am,
        klassifikation_id: m.klassifikation_id,
        kat: klass?.hauptkategorie ?? "Unklassifiziert",
        katId: m.klassifikation_id ?? "UNKLASSIFIZIERT",
        absender: m.absender_name || m.absender_adresse,
        absenderAdresse: m.absender_adresse,
        antwortAnAdresse: m.antwort_an_adresse,
        betreff: m.betreff,
        snippet: m.text_auszug,
        originalsprache: m.originalsprache,
        prioritaet: String(klass?.standard_prio || "normal").toLowerCase(),
        betreffDeutsch: m.betreff_deutsch,
        uebersetzung: m.text_deutsch,
        istFremdsprache: Boolean(m.originalsprache && !istDeutscheSprache(m.originalsprache)),
        uebersetzungFehlt: !m.originalsprache || Boolean(
          m.originalsprache
          && !istDeutscheSprache(m.originalsprache)
          && !m.text_deutsch
        ),
        zeit: formatMailZeit(m.empfangen_am),
        konfidenz: m.konfidenz,
        aufgaben: m.aufgaben ?? [],
        bestaetigungErforderlich: Boolean(m.bestaetigung_erforderlich),
        zustaendigAdmin: Boolean(m.zustaendig_admin),
        zustaendigSachbearbeiter: Boolean(m.zustaendig_sachbearbeiter),
        zuweisbareRollen: m.zuweisbare_rollen ?? ["admin", "sachbearbeiter"],
        zustaendigkeitLabel: (() => {
          if (m.zustaendig_admin && m.zustaendig_sachbearbeiter) return "Erik, Guri, Ludwig und Aneta";
          if (m.zustaendig_admin) return "Erik (Admin)";
          if (m.zustaendig_sachbearbeiter) return "Guri, Ludwig, Aneta (Sachbearbeitung)";
          return "nicht zugewiesen";
        })(),
        zielhinweis: (() => {
          const zielpostfach = klass?.zielpostfach;
          const zielordner = klass?.zielordner;
          const quelle = m.quellpostfach;
          const bleibt = !zielpostfach
            || (zielpostfach === quelle && (!zielordner || zielordner.toUpperCase() === "INBOX"));
          if (bleibt) {
            return `bleibt in ${quelle ?? "seinem Postfach"}${zielordner ? ` / ${zielordner}` : ""}`;
          }
          return `wird verschoben nach ${zielpostfach}${zielordner ? ` / ${zielordner}` : ""}`;
        })(),
        felder,
        anhaenge: m.anhang_dateinamen ?? [],
        notiz: m.notiz ? {
          text: m.notiz.text,
          bearbeitetVon: m.notiz.bearbeitet_von,
          erstelltAm: m.notiz.erstellt_am,
          geaendertAm: m.notiz.geaendert_am,
        } : null,
        reservierung: m.reservierung ? {
          benutzername: m.reservierung.benutzername,
          name: m.reservierung.name,
          letzterKontakt: m.reservierung.letzter_kontakt,
          laeuftAb: m.reservierung.laeuft_ab,
        } : null,
        entwurf: entwurfRoh ? {
          id: entwurfRoh.id,
          text: entwurfRoh.arbeitsfassung ?? entwurfRoh.text_ki,
          pruefprobleme: entwurfRoh.pruefprobleme,
          naechsterOhnePruefung: entwurfRoh.naechster_versuch_ohne_pruefung,
        } : null,
      };
    });

    const faqVorschlaege = daten.faqVorschlaege.map((v) => {
      const quelleMail = mailsNachId[v.quelle_mail_id];
      return {
        id: v.id,
        kategorie: v.kategorie,
        frage: v.frage,
        entwurf: v.entwurf_antwort,
        quelle: quelleMail
          ? `${quelleMail.absender_name || quelleMail.absender_adresse}, ${formatZeit(quelleMail.empfangen_am)}`
          : `Mail #${v.quelle_mail_id}`,
      };
    });

    return { mails, faqVorschlaege };
  }, [daten]);

  if (fehler) {
    return (
      <div className="w-full h-full flex items-center justify-center p-8" style={{ ...fontUI, background: tokens.paper, color: tokens.rust }}>
        Verbindung zum Krautl-Backend fehlgeschlagen: {fehler}
      </div>
    );
  }

  if (!daten || !abgeleitet) {
    return (
      <div className="w-full h-full flex items-center justify-center" style={{ ...fontUI, background: tokens.paper, color: tokens.inkMuted }}>
        Lade Daten …
      </div>
    );
  }

  const entwuerfeOffen = daten.entwuerfe.length;
  const offeneRechnungen = daten.rechnungen.filter((r) => ["offen", "unklar"].includes(r.zahlungsstatus)).length;
  const workerAnzeige = (() => {
    const worker = daten.health.mail_worker;
    if (worker.aktiv) {
      return {
        text: `Mailabruf aktiv · ${formatZeit(worker.letzter_lauf)} Uhr`,
        farbe: tokens.mossDeep,
        punkt: tokens.moss,
      };
    }
    if (worker.laeuft && ["fehler", "teilweise_fehlerhaft"].includes(worker.status)) {
      return {
        text: `Mailabruf gestört · ${formatZeit(worker.letzter_lauf)} Uhr`,
        farbe: tokens.rust,
        punkt: tokens.rust,
      };
    }
    if (worker.laeuft) {
      return {
        text: `Mailabruf läuft · ${formatZeit(worker.letzter_lauf)} Uhr`,
        farbe: tokens.amber,
        punkt: tokens.amber,
      };
    }
    return {
      text: worker.letzter_lauf
        ? `Mailabruf nicht aktiv · ${formatZeit(worker.letzter_lauf)} Uhr`
        : "Mailabruf nicht aktiv",
      farbe: tokens.rust,
      punkt: tokens.rust,
    };
  })();

  return (
    <div className="w-full h-full flex flex-col krautl-app" style={{ background: tokens.paper, minHeight: "640px", color: tokens.ink }}>
      <header className="flex items-center px-5 krautl-header" style={{ borderBottom: `1px solid ${tokens.line}`, background: tokens.paperRaised }}>
        <div className="flex items-center gap-2.5 pr-5 py-2 krautl-logo" style={{ borderRight: `1px solid ${tokens.line}`, marginRight: "8px" }}>
          <img src={logo} alt="Krautl" style={{ height: "34px", width: "auto" }} />
        </div>
        <nav className="flex items-center krautl-nav">
          <NavTab icon={InboxIcon} label="Eingang" mobileLabel="Eingang" active={tab === "posteingang"} onClick={() => setTab("posteingang")} />
          <NavTab icon={Archive} label="Archiv" active={tab === "archiv"} onClick={() => setTab("archiv")} />
          <NavTab icon={Receipt} label="Rechnungen" count={offeneRechnungen} accent active={tab === "rechnungen"} onClick={() => setTab("rechnungen")} />
          {["admin", "sachbearbeiter"].includes(benutzer.rolle) && <NavTab icon={Receipt} label="Inkasso" active={tab === "inkasso"} onClick={() => setTab("inkasso")} />}
          {benutzer.benutzername === "erik" && benutzer.rolle === "admin" && <NavTab icon={ShoppingBag} label="Einkauf" active={tab === "einkauf"} onClick={() => setTab("einkauf")} />}
          <NavTab icon={BookOpen} label="Wissensdatenbank" mobileLabel="Wissen" count={daten.wissensvorschlaege.length} accent active={tab === "wissen"} onClick={() => setTab("wissen")} />
          {benutzer.rolle === "admin" && <NavTab icon={Image} label="Bilder" active={tab === "bilder"} onClick={() => setTab("bilder")} />}
          <EinstellungenMenu
            active={["klassifikationen", "aktionslog", "rollen"].includes(tab)}
            onWaehlen={setTab}
            istAdmin={benutzer.rolle === "admin"}
          />
        </nav>
        <div className="ml-auto flex items-center gap-2 krautl-header-meta">
          <span
            className="flex items-center gap-1.5 pr-3 mr-1 header-worker"
            title={daten.health.mail_worker.detail || ""}
            style={{
              ...fontUI,
              fontSize: "12px",
              color: workerAnzeige.farbe,
              borderRight: `1px solid ${tokens.line}`,
            }}
          >
            <span
              className="inline-block w-2 h-2 rounded-full"
              style={{ background: workerAnzeige.punkt }}
            />
            {workerAnzeige.text}
          </span>
          <JtlSyncStatus />
          <PenLine className="header-drafts-icon" size={13} style={{ color: tokens.amber }} />
          <span className="header-drafts-text" style={{ ...fontUI, fontSize: "12.5px", color: tokens.inkMuted }}>{entwuerfeOffen} Entwürfe warten auf Freigabe</span>
          <div className="flex items-center gap-1.5 pl-3 ml-1 header-user" style={{ borderLeft: `1px solid ${tokens.line}` }}>
            <UserRound size={13} style={{ color: tokens.mossDeep }} />
            <span className="header-user-name" style={{ ...fontUI, fontSize: "12.5px", color: tokens.ink }}>{benutzer.name} · {benutzer.rolle === "admin" ? "Admin" : "Sachbearbeiter"}</span>
            <button
              onClick={onAbmelden}
              title="Abmelden"
              className="p-1.5 ml-1"
              style={{ color: tokens.inkMuted, borderRadius: "5px" }}
            >
              <LogOut size={13} />
            </button>
          </div>
        </div>
      </header>

      {tab === "posteingang" && <PosteingangView
        mails={abgeleitet.mails}
        katalog={daten.katalog}
        benutzer={benutzer}
        alleMails={alleMails}
        mailZaehler={daten.mailZaehler}
        onAlleMailsAendern={setAlleMails}
        onReload={neuLaden}
      />}
      {tab === "inkasso" && ["admin", "sachbearbeiter"].includes(benutzer.rolle) && <InkassoView />}
      {tab === "einkauf" && benutzer.benutzername === "erik" && benutzer.rolle === "admin" && <EinkaufView />}
      {tab === "rechnungen" && <RechnungenView rechnungen={daten.rechnungen} onReload={neuLaden} />}
      {tab === "wissen" && <WissensdatenbankViewNeu basis={daten.wissensbasis} faqEintraege={daten.faq} vorschlaege={daten.wissensvorschlaege} onReload={neuLaden} />}
      {tab === "bilder" && benutzer.rolle === "admin" && <BilderView />}
      {tab === "klassifikationen" && <KlassifikationenView katalog={daten.katalog} onReload={neuLaden} />}
      {tab === "aktionslog" && <AktionslogView />}
      {tab === "archiv" && <div className="flex flex-col flex-1 min-h-0">
        <div role="tablist" aria-label="Archiv" className="flex gap-1 px-4 pt-3 shrink-0" style={{borderBottom: `1px solid ${tokens.line}`}}>
          {[["whatsapp", "WhatsApp-Chats"], ["gesendet", "Gesendete E-Mails"]].map(([bereich, label], index) => <button
            key={bereich} type="button" role="tab" id={`archiv-tab-${bereich}`} aria-selected={archivBereich === bereich}
            aria-controls={`archiv-panel-${bereich}`} tabIndex={archivBereich === bereich ? 0 : -1}
            className="px-3 py-2" style={{...fontUI, color: archivBereich === bereich ? tokens.mossDeep : tokens.inkMuted,
              fontWeight: archivBereich === bereich ? 600 : 400, borderBottom: `2px solid ${archivBereich === bereich ? tokens.mossDeep : "transparent"}`}}
            onClick={() => setArchivBereich(bereich)}
            onKeyDown={e => {
              if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
              e.preventDefault();
              const ziel = e.key === "Home" ? "whatsapp" : e.key === "End" ? "gesendet" : index === 0 ? "gesendet" : "whatsapp";
              setArchivBereich(ziel);
              document.getElementById(`archiv-tab-${ziel}`)?.focus();
            }}
          >{label}</button>)}
        </div>
        <div role="tabpanel" id={`archiv-panel-${archivBereich}`} aria-labelledby={`archiv-tab-${archivBereich}`} className="flex flex-1 min-h-0">
          {archivBereich === "whatsapp" ? <WhatsAppArchiv benutzer={benutzer} /> : <GesendeteAntwortenView />}
        </div>
      </div>}
      {tab === "rollen" && daten.rollenMailzugriff && <RollenMailzugriffView konfiguration={daten.rollenMailzugriff} onReload={neuLaden} />}
    </div>
  );
}
