import { useEffect, useState } from "react";
import { anfrage } from "./api.js";

const feld = "border rounded-md px-3 py-2 bg-white text-sm";
const aktion = "rounded-md px-3 py-2 text-sm bg-emerald-800 text-white disabled:opacity-50";

export function EinkaufView() {
  const [daten, setDaten] = useState(null);
  const [fehler, setFehler] = useState("");
  const [laden, setLaden] = useState(false);
  const [neu, setNeu] = useState(false);

  useEffect(() => {
    let aktiv = true;
    async function abrufen() {
      try {
        const d = await anfrage("/einkauf");
        if (aktiv) setDaten(d);
      } catch (e) {
        if (aktiv) setFehler(e.message);
      }
    }
    abrufen();
    const timer = setInterval(abrufen, 30000);
    return () => { aktiv = false; clearInterval(timer); };
  }, []);

  async function speichern(pfad, optionen) {
    setLaden(true);
    setFehler("");
    try {
      await anfrage("/einkauf" + pfad, optionen);
      if (!pfad) setNeu(false);
      setDaten(await anfrage("/einkauf"));
    } catch (e) {
      setFehler(e.message);
    } finally {
      setLaden(false);
    }
  }

  function anlegen(e) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    speichern("", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: form.get("name"), begriffe: form.get("begriffe").split(","),
        startdatum: form.get("startdatum") }) });
  }

  return <main className="flex-1 overflow-auto p-6 text-sm text-stone-800">
    <div className="max-w-4xl mx-auto space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Einkauf</h1>
        <button className={aktion} onClick={() => setNeu(!neu)}>{neu ? "Abbrechen" : "+ Projekt anlegen"}</button>
      </div>
      <p>einkauf@dreikraut.de · Eingang und Gesendet · Prüfung alle 5 Minuten</p>
      {!!daten?.fehlt.length && <div className="bg-amber-50 border border-amber-200 rounded-lg p-4">
        Ablage noch nicht eingerichtet. Auf dem Server fehlt die Konfiguration für
        {" "}{[daten.fehlt.some(k => k.startsWith("IMAP")) && "IMAP",
          daten.fehlt.some(k => !k.startsWith("IMAP")) && "Google Drive"].filter(Boolean).join(" und ")}.
      </div>}
      {fehler && <p role="alert" className="text-red-700">{fehler}</p>}
      {neu && <form className="grid gap-3 rounded-lg bg-white border p-5" onSubmit={anlegen}>
        <label className="grid gap-1">Projektname<input className={feld} name="name" required maxLength={100} /></label>
        <label className="grid gap-1">Suchbegriffe, durch Kommas getrennt<input className={feld} name="begriffe" required /></label>
        <label className="grid gap-1">Startdatum (einschließlich, Berlin)
          <input className={feld} type="date" name="startdatum" min="1900-01-01" required
            defaultValue={new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Berlin" })} />
        </label>
        <p>Ab diesem Tag werden passende Mails und verknüpfte Antworten mit Anhängen in „Projektname / Emails“ abgelegt.</p>
        <button className={aktion + " justify-self-start"} disabled={laden}>Projekt anlegen und aktivieren</button>
      </form>}
      {daten?.projekte.map(p => <section key={p.id} className="rounded-lg border bg-white p-5 space-y-3">
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-semibold text-lg break-all">{p.name}</h2>
          <button className={feld} disabled={laden} onClick={() => speichern("/" + p.id + "/aktiv?aktiv=" + !p.aktiv, {method:"PUT"})}>
            {p.aktiv ? "Pausieren" : "Fortsetzen"}
          </button>
        </div>
        <div className="flex flex-wrap gap-2">{p.begriffe.map(b => <span key={b} className="rounded bg-stone-100 px-2 py-1 break-all">{b}</span>)}</div>
        <form key={p.startdatum || "alle"} className="flex flex-wrap items-center gap-2" onSubmit={e => {
          e.preventDefault();
          const ab = new FormData(e.currentTarget).get("ab");
          speichern("/" + p.id + "/startdatum?startdatum=" + encodeURIComponent(ab), {method:"PUT"});
        }}>
          <label>Startdatum (einschließlich, Berlin) <input className={feld} type="date" name="ab"
            min="1900-01-01" defaultValue={p.startdatum || ""} required /></label>
          <button className={feld} disabled={laden}>Startdatum speichern</button>
          <p className="w-full text-xs text-stone-600">Gilt auch für verknüpfte Antworten. Bereits abgelegte Dateien bleiben erhalten.</p>
        </form>
        <p>{p.anzahl} abgelegt · {p.aktiv ? (daten.fehlt.length ? "Wartet auf Einrichtung" : "Aktiv") : "Pausiert"}
          {p.ordner && <> · <a className="underline text-emerald-800" target="_blank" rel="noreferrer" href={"https://drive.google.com/drive/folders/" + p.ordner}>Emails in Drive öffnen ↗</a></>}
        </p>
        <p className="text-stone-600">Letzte erfolgreiche Prüfung · {p.erfolg ? new Date(p.erfolg).toLocaleString("de-DE") : "Noch keine"}</p>
        {p.fehler && <p role="alert" className="text-red-700">{p.fehler}</p>}
      </section>)}
    </div>
  </main>;
}
