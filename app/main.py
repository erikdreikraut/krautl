import asyncio
import logging
import mimetypes
from calendar import monthrange
from contextlib import suppress
from datetime import date, datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Annotated, Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo
from fastapi import (
    FastAPI, Depends, File, Form, HTTPException, Request, Response, UploadFile,
)
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import String, and_, case, cast, delete, func, literal, or_, select, update
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_session, engine, schema_anlegen, SessionLocal
from .google_product_qa import FEED_PFAD, GoogleProductQaFeed
from .aufgaben import aufgaben_fuer_mail_anlegen, bestaetigung_erfassen, wartende_aufgaben_ausfuehren
from .antworten import (
    antwort_vor_versand_pruefen, antwortentwurf_speichern,
    ist_kundenservice_mail, manuellen_antwortentwurf_speichern,
)
from .mail_versand import antwort_mit_signatur, antwort_senden, antwortadresse
from .imap_client import lade_postfaecher, mail_loeschen as mail_imap_loeschen
from .auth import (
    BENUTZER, COOKIE_NAME, SESSION_DAUER_SEKUNDEN, anmelden, oeffentliche_daten,
    sitzung_erstellen, sitzung_lesen, darf_endpunkt_nutzen,
)
from .berechtigungen import (
    ROLLE_SACHBEARBEITER, aus_eriks_postfach, darf_klassifikation_sehen, darf_mail_sehen,
    ist_admin, mailzugriffsfilter, standard_zustaendigkeit,
    verweigerte_klassifikationen, zustaendigkeitsfilter,
)
from .models import (
    Aktionslog, Mail, MailAufgabe, MailNotiz, MailReservierung, MailWiedervorlage, Postfach, Rechnung,
    FaqEintrag, FaqVorschlag,
    Entwurf, EntwurfPrueffassung, Versandkopie, Korrektur, Klassifikation, KlassifikationAufgabe, SystemStatus,
    Produkt, Produktfamilie, RollenMailzugriff, Wissenseintrag, WissensVorschlag,
)
from .wissensbasis import (
    FAQ_STATUS, WISSENSARTEN, WISSENSSTATUS, faq_als_jtl_html,
    relevante_wissensbasis, wissenszuwachs_nach_antwort_pruefen,
)
from .shop_import import shop_katalog_laden, shop_katalog_speichern
from .rechnungen import (
    rechnungsdatei_aus_mail_laden,
)
from .mail_anhaenge import anhang_aus_mail_laden, mail_rohdaten_aus_ablage_laden
from .mail_html import mail_ansicht_aus_rohdaten
from .uebersetzungen import (
    antwort_in_originalsprache_uebersetzen, ist_deutsche_sprache,
    uebersetzung_fuer_mail_sicherstellen,
)

from .gesendete_antworten import router as gesendet_router
from .gesendet_ablage import versandkopien_ueberwachen
from .jtl_sync_status import status_laden as jtl_status_laden

app = FastAPI(title="Krautl API")
from .inkasso import router as inkasso_router
app.include_router(inkasso_router)
from .einkauf import router as einkauf_router
app.include_router(einkauf_router)
from .bilder import router as bilder_router, beenden as bilder_beenden
app.include_router(bilder_router)
from .bilder_bruecke import router as bilder_bruecke_router
app.include_router(bilder_bruecke_router)
from .bilder_einrichtung import router as bilder_einrichtung_router
app.include_router(bilder_einrichtung_router)
app.include_router(gesendet_router)
from .faq_import import router as faq_import_router
app.include_router(faq_import_router)
from .whatsapp import router as whatsapp_router, ueberwachen as whatsapp_ueberwachen
app.include_router(whatsapp_router)
logger = logging.getLogger(__name__)
google_product_qa_feed = GoogleProductQaFeed(SessionLocal)

MAX_ANTWORTANHAENGE = 10
MAX_ANTWORTANHAENGE_BYTES = 18 * 1024 * 1024
MAIL_RESERVIERUNG_ABLAUF_SEKUNDEN = 90

ERLAUBTE_AKTIONEN = {
    "BESTAETIGUNG_EINHOLEN",
    "MAIL_VERSCHIEBEN",
    "RECHNUNG_VERWALTEN",
    "ANTWORTVORSCHLAG_ERSTELLEN",
    "LIEFERANTENMAIL_BEARBEITEN",
    "MARKETINGMAIL_BEARBEITEN",
    "AUDIO_TRANSKRIBIEREN",
    "SYSTEMMELDUNG_BEARBEITEN",
    "RECHTSSACHE_BEARBEITEN",
}


class KlassifikationAenderung(BaseModel):
    beschreibung: str | None = Field(default=None, max_length=4000)
    zielpostfach: str | None = None
    zielordner: str | None = None
    aufgaben: list[str]


class EntwurfFreigabe(BaseModel):
    finaler_text: str
    ohne_weitere_pruefung: bool = False


def _sicherer_anhangname(rohname: str | None, position: int) -> str:
    name = str(rohname or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(
        zeichen for zeichen in name
        if ord(zeichen) >= 32 and ord(zeichen) != 127
    ).strip()
    return name[:180] or f"anhang-{position}"


async def _antwortanhaenge_einlesen(
    dateien: list[UploadFile],
) -> list[dict]:
    ergebnis = []
    gesamtgroesse = 0
    try:
        if len(dateien) > MAX_ANTWORTANHAENGE:
            raise HTTPException(
                status_code=413,
                detail=f"Maximal {MAX_ANTWORTANHAENGE} Anhänge pro Antwort erlaubt",
            )
        for position, datei in enumerate(dateien, start=1):
            dateiname = _sicherer_anhangname(datei.filename, position)
            verbleibend = MAX_ANTWORTANHAENGE_BYTES - gesamtgroesse
            inhalt = await datei.read(verbleibend + 1)
            if len(inhalt) > verbleibend:
                raise HTTPException(
                    status_code=413,
                    detail="Anhänge dürfen zusammen höchstens 18 MB groß sein",
                )
            if not inhalt:
                raise HTTPException(
                    status_code=422,
                    detail=f"Der Anhang „{dateiname}“ ist leer",
                )
            gesamtgroesse += len(inhalt)
            ergebnis.append({
                "dateiname": dateiname,
                "mime_type": (
                    mimetypes.guess_type(dateiname)[0]
                    or "application/octet-stream"
                ),
                "inhalt": inhalt,
            })
    finally:
        for datei in dateien:
            await datei.close()
    return ergebnis


class RechnungsstatusAenderung(BaseModel):
    zahlungsstatus: str


class RollenMailzugriffAenderung(BaseModel):
    klassifikation_ids: list[str]


class MailZuweisung(BaseModel):
    rolle: str


class MailNotizAenderung(BaseModel):
    text: str = Field(default="", max_length=10000)


class WiedervorlageEntwurf(BaseModel):
    id: int
    text: str


class WiedervorlageAenderung(BaseModel):
    dauer: Literal["12h", "1d", "2d", "3d", "1w", "1m"]
    entwurf: WiedervorlageEntwurf | None = None


class Anmeldung(BaseModel):
    benutzername: str
    passwort: str


class ProduktAenderung(BaseModel):
    name: str
    artikelnummer: str | None = None
    familie: str | None = None
    aliases: list[str] = Field(default_factory=list)
    website_url: str | None = None
    aktiv: bool = True


class WissenAenderung(BaseModel):
    wissensart: str
    titel: str
    inhalt: str
    produkt_id: int | None = None
    produktfamilie_id: int | None = None
    quelle: str | None = None
    stand: str | None = None
    status: str = "entwurf"
    sensibel: bool = False
    schlagwoerter: list[str] = Field(default_factory=list)


class FaqAenderung(BaseModel):
    produkt_id: int | None = None
    kategorie: str
    frage: str
    antwort: str
    quelle: str | None = None
    status: str = "entwurf"
    sortierung: int = 0
    aktiv: bool = True
    include_in_google_product_qa: bool = False
    include_in_faq: bool | None = Field(default=None, strict=True)


class FaqAuswahl(BaseModel):
    include_in_faq: bool = Field(strict=True)


class FaqGoogleAuswahl(BaseModel):
    include_in_google_product_qa: bool = Field(strict=True)


class FaqRubrikAenderung(BaseModel):
    produkt_id: int | None = None
    alte_kategorie: str
    neue_kategorie: str


class VorschlagUebernahme(BaseModel):
    ziel: str
    wissensart: str = "allgemein"
    produkt_id: int | None = None
    titel: str
    inhalt: str
    kategorie: str = "Kundenfragen"


@app.middleware("http")
async def anmeldung_erfordern(request: Request, call_next):
    from .bilder_bruecke import PATHS
    if request.method == 'POST' and request.url.path in PATHS:
        # These two machine routes enforce their own dedicated bearer credential.
        return await call_next(request)
    if (request.url.path == "/whatsapp/webhook" and request.method in {"GET", "POST"}) or request.url.path in {"/health", "/auth/login"} or (
        request.url.path == FEED_PFAD and request.method in {"GET", "HEAD"}
    ):
        return await call_next(request)
    try:
        benutzer = sitzung_lesen(request.cookies.get(COOKIE_NAME))
    except RuntimeError as exc:
        return JSONResponse(status_code=503, content={"detail": str(exc)})
    if benutzer is None:
        return JSONResponse(status_code=401, content={"detail": "Anmeldung erforderlich"})
    request.state.benutzer = benutzer
    if not darf_endpunkt_nutzen(benutzer, request.method, request.url.path):
        return JSONResponse(status_code=403, content={"detail": "Kein Zugriff auf diesen Bereich"})
    response = await call_next(request)
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and response.status_code < 400 and (
        request.url.path.split("/")[1] in {"faq", "faq-rubriken", "produkte", "wissensvorschlaege"}
    ):
        try:
            await google_product_qa_feed.aktualisieren()
        except Exception:
            # Die Änderung ist bereits gespeichert. Feed-Status meldet den Fehler;
            # öffentliche Abrufe liefern bei fehlender Aktualität keinen alten Feed.
            response.headers["X-Krautl-Google-Feed"] = "error"
    return response


@app.post("/auth/login")
async def login(anmeldung: Anmeldung, response: Response):
    try:
        benutzer = anmelden(anmeldung.benutzername, anmeldung.passwort)
        token = sitzung_erstellen(benutzer["benutzername"]) if benutzer else None
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if benutzer is None:
        raise HTTPException(status_code=401, detail="Benutzername oder Passwort falsch")
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_DAUER_SEKUNDEN,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )
    return oeffentliche_daten(benutzer)


@app.get("/auth/me")
async def aktueller_benutzer(request: Request):
    return oeffentliche_daten(request.state.benutzer)


@app.post("/auth/logout")
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
):
    try:
        await session.execute(
            delete(MailReservierung).where(
                MailReservierung.benutzername
                == request.state.benutzer["benutzername"]
            )
        )
        await session.commit()
    except Exception:
        await session.rollback()
        logger.warning("Mailreservierung beim Abmelden nicht freigegeben", exc_info=True)
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"status": "abgemeldet"}


def _admin_erfordern(request: Request):
    if not ist_admin(request.state.benutzer):
        raise HTTPException(status_code=403, detail="Nur für Administratoren")


async def _mailzugriff_erfordern(session, request: Request, mail: Mail | None):
    if mail is None:
        raise HTTPException(status_code=404, detail="Mail nicht gefunden")
    if not await darf_mail_sehen(session, request.state.benutzer, mail):
        raise HTTPException(status_code=403, detail="Kein Zugriff auf diese Mailart")


def _wiedervorlage_bis(jetzt: datetime, dauer: str) -> datetime:
    if dauer == "12h":
        return jetzt + timedelta(hours=12)
    lokal = jetzt.astimezone(ZoneInfo("Europe/Berlin"))
    if dauer == "1m":
        jahr = lokal.year + (lokal.month == 12)
        monat = lokal.month % 12 + 1
        ziel = lokal.replace(year=jahr, month=monat, day=min(lokal.day, monthrange(jahr, monat)[1]))
    else:
        ziel = lokal + timedelta(days={"1d": 1, "2d": 2, "3d": 3, "1w": 7}[dauer])
    return ziel.astimezone(timezone.utc)


def _aktive_wiedervorlage(mail_id, jetzt: datetime):
    return select(MailWiedervorlage.bis).where(
        MailWiedervorlage.mail_id == mail_id, MailWiedervorlage.bis > jetzt,
    )


def _sichtbarer_maileingang():
    return and_(
        Mail.im_krautl_posteingang.is_(True),
        ~_aktive_wiedervorlage(Mail.id, datetime.now(timezone.utc)).exists(),
    )


def _reservierung_ist_aktiv(
    reservierung: MailReservierung,
    jetzt: datetime | None = None,
) -> bool:
    jetzt = jetzt or datetime.now(timezone.utc)
    letzter_kontakt = reservierung.letzter_kontakt
    if letzter_kontakt.tzinfo is None:
        letzter_kontakt = letzter_kontakt.replace(tzinfo=timezone.utc)
    return letzter_kontakt >= jetzt - timedelta(
        seconds=MAIL_RESERVIERUNG_ABLAUF_SEKUNDEN
    )


def _reservierungsdaten(reservierung: MailReservierung) -> dict:
    letzter_kontakt = reservierung.letzter_kontakt
    if letzter_kontakt.tzinfo is None:
        letzter_kontakt = letzter_kontakt.replace(tzinfo=timezone.utc)
    return {
        "benutzername": reservierung.benutzername,
        "name": reservierung.bearbeiter_name,
        "letzter_kontakt": letzter_kontakt,
        "laeuft_ab": letzter_kontakt + timedelta(
            seconds=MAIL_RESERVIERUNG_ABLAUF_SEKUNDEN
        ),
    }


async def _eigene_mailreservierung_freigeben(
    session: AsyncSession,
    mail_id: int,
    benutzername: str,
) -> None:
    await session.execute(
        delete(MailReservierung).where(
            MailReservierung.mail_id == mail_id,
            MailReservierung.benutzername == benutzername,
        )
    )


@app.on_event("startup")
async def on_startup():
    # Für den Start reicht create_all. Sobald das Schema sich weiterentwickelt,
    # auf Alembic-Migrationen umsteigen (siehe README).
    async with engine.begin() as conn:
        await schema_anlegen(conn)
        from scripts.migrate_google_product_qa import migriere
        await migriere(conn)
    try:
        await google_product_qa_feed.aktualisieren(erzwingen=True)
    except Exception:
        pass  # Oberfläche bleibt für die Fehlerbehebung verfügbar.
    app.state.google_qa_task = asyncio.create_task(google_product_qa_feed.ueberwachen())
    app.state.gesendet_task = asyncio.create_task(versandkopien_ueberwachen(SessionLocal))
    app.state.whatsapp_task = asyncio.create_task(whatsapp_ueberwachen(SessionLocal))


@app.on_event("shutdown")
async def google_qa_beenden():
    await bilder_beenden()
    for name in ("google_qa_task", "gesendet_task", "whatsapp_task"):
        task = getattr(app.state, name, None)
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


@app.api_route(FEED_PFAD, methods=["GET", "HEAD"])
async def google_qa_datei(request: Request):
    try:
        snapshot = await google_product_qa_feed.aktualisieren()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="FAQ-Feed vorübergehend nicht verfügbar") from exc
    inhalt = snapshot["tsv"].encode("utf-8")
    return Response(
        content=inhalt if request.method == "GET" else b"",
        media_type="text/tab-separated-values; charset=utf-8",
        headers={"Cache-Control": "no-store", "Content-Length": str(len(inhalt)),
                 "Content-Disposition": 'inline; filename="google-product-faq.tsv"'},
    )


@app.get("/google-product-qa")
async def google_qa_status():
    try:
        await google_product_qa_feed.aktualisieren()
    except Exception:
        pass
    return google_product_qa_feed.status()


@app.post("/google-product-qa/generieren")
async def google_qa_generieren():
    try:
        await google_product_qa_feed.aktualisieren(erzwingen=True)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=google_product_qa_feed.fehler) from exc
    return google_product_qa_feed.status()


@app.get("/produkte/{produkt_id}/google-product-qa")
async def google_qa_vorschau(produkt_id: int, session: AsyncSession = Depends(get_session)):
    produkt = await session.get(Produkt, produkt_id)
    if produkt is None:
        raise HTTPException(status_code=404, detail="Produkt nicht gefunden")
    try:
        snapshot = await google_product_qa_feed.aktualisieren()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=google_product_qa_feed.fehler) from exc
    return next((p for p in snapshot["produkte"] if p["produkt_id"] == produkt_id), {
        "produkt_id": produkt_id, "name": produkt.name, "artikelnummer": produkt.artikelnummer,
        "anzahl_qa": 0, "zeichen": 0, "faq": [],
    })

@app.get("/health")
async def health(session: AsyncSession = Depends(get_session)):
    worker = await session.get(SystemStatus, "mail_worker")
    jetzt = datetime.now(timezone.utc)
    letzter_lauf = worker.letzter_lauf if worker else None
    if letzter_lauf and letzter_lauf.tzinfo is None:
        letzter_lauf = letzter_lauf.replace(tzinfo=timezone.utc)
    alter = (jetzt - letzter_lauf).total_seconds() if letzter_lauf else None
    lebenszeichen_aktuell = alter is not None and alter < 300
    worker_status = worker.status if worker else "noch_nicht_gestartet"
    return {
        "status": "ok",
        "datenbank": "ok",
        "mail_worker": {
            # "laeuft" beschreibt nur das technische Lebenszeichen. "aktiv"
            # ist absichtlich strenger und darf nur nach einem vollständig
            # erfolgreichen Abruf grün in der Oberfläche erscheinen.
            "laeuft": lebenszeichen_aktuell,
            "aktiv": lebenszeichen_aktuell and worker_status == "ok",
            "status": worker_status,
            "letzter_lauf": letzter_lauf,
            "letzter_erfolg": worker.letzter_erfolg if worker else None,
            "letzter_fehler": worker.letzter_fehler if worker else None,
            "detail": worker.detail if worker else None,
        },
    }


@app.get("/jtl-sync/status")
async def jtl_sync_status():
    # Normal session authentication applies; no public business details.
    return jtl_status_laden()


@app.get("/mails")
async def liste_mails(
    request: Request,
    session: AsyncSession = Depends(get_session),
    alle: bool = False,
):
    benutzer = request.state.benutzer
    verweigert = await verweigerte_klassifikationen(session, request.state.benutzer)
    if "*" in verweigert:
        return []
    ablaufgrenze = datetime.now(timezone.utc) - timedelta(
        seconds=MAIL_RESERVIERUNG_ABLAUF_SEKUNDEN
    )
    abfrage = (
        select(Mail, MailReservierung)
        .outerjoin(MailReservierung, and_(
            MailReservierung.mail_id == Mail.id,
            MailReservierung.letzter_kontakt >= ablaufgrenze,
        ))
        .outerjoin(
            Klassifikation,
            Mail.klassifikation_id == Klassifikation.klassifikation_id,
        )
        .options(
            selectinload(Mail.aufgaben),
            selectinload(Mail.postfach),
            selectinload(Mail.notiz),
        )
        .where(_sichtbarer_maileingang())
        .order_by(
            case(
                (func.lower(Klassifikation.standard_prio) == "hoch", 0),
                else_=1,
            ),
            Mail.empfangen_am.desc(),
            Mail.id.desc(),
        )
    )
    if verweigert:
        abfrage = abfrage.where(or_(
            Mail.klassifikation_id.is_(None),
            ~Mail.klassifikation_id.in_(verweigert),
        ))
    zustand = zustaendigkeitsfilter(benutzer, alle=alle)
    if zustand is not None:
        abfrage = abfrage.where(zustand)
    mails = (await session.execute(abfrage)).all()
    fuer_sachbearbeiter_verweigert = await verweigerte_klassifikationen(
        session, {"rolle": ROLLE_SACHBEARBEITER}
    )
    return [
        {
            **{spalte.name: getattr(mail, spalte.name) for spalte in Mail.__table__.columns},
            "quellpostfach": mail.postfach.adresse if mail.postfach else None,
            "aufgaben": [
                {spalte.name: getattr(aufgabe, spalte.name) for spalte in MailAufgabe.__table__.columns}
                for aufgabe in mail.aufgaben
            ],
            "bestaetigung_erforderlich": any(
                a.aufgabe_typ == "BESTAETIGUNG_EINHOLEN" and a.status == "wartet"
                for a in mail.aufgaben
            ),
            "reservierung": _reservierungsdaten(reservierung) if reservierung else None,
            "notiz": (
                {
                    "text": mail.notiz.text,
                    "bearbeitet_von": mail.notiz.bearbeitet_von,
                    "erstellt_am": mail.notiz.erstellt_am,
                    "geaendert_am": mail.notiz.geaendert_am,
                }
                if mail.notiz is not None
                else None
            ),
            "zuweisbare_rollen": [
                "admin",
                *(
                    [ROLLE_SACHBEARBEITER]
                    if mail.klassifikation_id not in fuer_sachbearbeiter_verweigert
                    else []
                ),
            ],
        }
        for mail, reservierung in mails
    ]


@app.get("/mails/zaehler")
async def mail_zaehler(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Liefert beide Posteingangszahlen unabhängig vom gewählten Schalter."""
    benutzer = request.state.benutzer
    verweigert = await verweigerte_klassifikationen(session, benutzer)
    if "*" in verweigert:
        return {"meine": 0, "alle": 0}

    bedingungen = [_sichtbarer_maileingang()]
    if verweigert:
        bedingungen.append(or_(
            Mail.klassifikation_id.is_(None),
            ~Mail.klassifikation_id.in_(verweigert),
        ))

    async def anzahl(*zusaetzliche_bedingungen) -> int:
        abfrage = select(func.count(Mail.id)).where(
            *bedingungen, *zusaetzliche_bedingungen
        )
        return int((await session.execute(abfrage)).scalar_one())

    alle_filter = zustaendigkeitsfilter(benutzer, alle=True)
    alle = await anzahl(*([alle_filter] if alle_filter is not None else []))
    if ist_admin(benutzer):
        meine = await anzahl(Mail.zustaendig_admin.is_(True))
    elif benutzer.get("rolle") == ROLLE_SACHBEARBEITER:
        meine = await anzahl(Mail.zustaendig_sachbearbeiter.is_(True))
    else:
        meine = alle
    return {"meine": meine, "alle": alle}


@app.post("/mails/{mail_id}/reservierung")
async def mail_reservieren(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Reserviert eine drei Sekunden lang geöffnete Mail bzw. erneuert sie."""
    # Gleichzeitige Reservierungsversuche müssen denselben Stand prüfen.
    mail = await session.get(Mail, mail_id, with_for_update=True)
    await _mailzugriff_erfordern(session, request, mail)
    if not mail.im_krautl_posteingang:
        raise HTTPException(status_code=409, detail="Mail ist bereits erledigt")

    jetzt = datetime.now(timezone.utc)
    if await session.scalar(_aktive_wiedervorlage(mail_id, jetzt)) is not None:
        raise HTTPException(status_code=409, detail="Mail ist auf Wiedervorlage")
    benutzer = request.state.benutzer
    reservierung = await session.get(MailReservierung, mail_id)
    if (
        reservierung is not None
        and _reservierung_ist_aktiv(reservierung, jetzt)
        and reservierung.benutzername != benutzer["benutzername"]
    ):
        return {
            "status": "reserviert",
            "eigene": False,
            **_reservierungsdaten(reservierung),
        }

    if reservierung is None:
        reservierung = MailReservierung(
            mail_id=mail_id,
            benutzername=benutzer["benutzername"],
            bearbeiter_name=benutzer["name"],
            letzter_kontakt=jetzt,
        )
        session.add(reservierung)
    else:
        reservierung.benutzername = benutzer["benutzername"]
        reservierung.bearbeiter_name = benutzer["name"]
        reservierung.letzter_kontakt = jetzt

    await session.commit()
    return {
        "status": "reserviert",
        "eigene": True,
        **_reservierungsdaten(reservierung),
    }


@app.post("/mails/{mail_id}/reservierung/freigeben")
async def mail_reservierung_freigeben(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Gibt ausschließlich die eigene Reservierung frei; der Aufruf ist idempotent."""
    await _eigene_mailreservierung_freigeben(
        session,
        mail_id,
        request.state.benutzer["benutzername"],
    )
    await session.commit()
    return {"status": "freigegeben"}


@app.put("/mails/{mail_id}/wiedervorlage")
async def mail_wiedervorlegen(
    mail_id: int,
    aenderung: WiedervorlageAenderung,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    # Wie die Freigabe zuerst den Entwurf sperren, falls eine neue Fassung mitkommt.
    entwurf = None
    if aenderung.entwurf is not None:
        entwurf = await session.scalar(select(Entwurf).where(
            Entwurf.id == aenderung.entwurf.id, Entwurf.mail_id == mail_id,
        ).with_for_update())
    mail = await session.get(Mail, mail_id, with_for_update=True)
    await _mailzugriff_erfordern(session, request, mail)
    if not mail.im_krautl_posteingang:
        raise HTTPException(status_code=409, detail="Mail ist bereits erledigt")

    jetzt = datetime.now(timezone.utc)
    benutzer = request.state.benutzer
    reservierung = await session.get(MailReservierung, mail_id)
    if (
        reservierung is not None
        and _reservierung_ist_aktiv(reservierung, jetzt)
        and reservierung.benutzername != benutzer["benutzername"]
    ):
        raise HTTPException(status_code=409, detail="Mail wird gerade von einer anderen Person bearbeitet")

    aktiv_bis = await session.scalar(_aktive_wiedervorlage(mail_id, jetzt))
    if aenderung.entwurf is not None:
        if entwurf is None or entwurf.status != "wartet":
            raise HTTPException(status_code=409, detail="Antwortentwurf ist nicht mehr offen")
        letzte_fassung = await session.scalar(select(EntwurfPrueffassung.text).where(
            EntwurfPrueffassung.id == _neueste_prueffassung_id(entwurf.id).scalar_subquery(),
        ))
        bisheriger_text = entwurf.text_ki if letzte_fassung is None else letzte_fassung
        if aenderung.entwurf.text != bisheriger_text:
            if aktiv_bis is not None:
                raise HTTPException(status_code=409, detail="Mail liegt bereits auf Wiedervorlage")
            session.add(EntwurfPrueffassung(entwurf_id=entwurf.id, text=aenderung.entwurf.text))
    if aktiv_bis is not None:
        return {"bis": aktiv_bis if aktiv_bis.tzinfo else aktiv_bis.replace(tzinfo=timezone.utc)}

    bis = _wiedervorlage_bis(jetzt, aenderung.dauer)
    vormerkung = await session.get(MailWiedervorlage, mail_id)
    if vormerkung is None:
        session.add(MailWiedervorlage(mail_id=mail_id, bis=bis))
    else:
        vormerkung.bis = bis
    await _eigene_mailreservierung_freigeben(session, mail_id, benutzer["benutzername"])
    lokal = bis.astimezone(ZoneInfo("Europe/Berlin"))
    session.add(Aktionslog(
        mail_id=mail_id,
        ereignis="mail_wiedervorlage",
        ausgeloest_von=benutzer["name"],
        detail=f"Auf Wiedervorlage bis {lokal:%d.%m.%Y, %H:%M} Uhr",
    ))
    await session.commit()
    return {"bis": bis}


@app.put("/mails/{mail_id}/notiz")
async def mail_notiz_speichern(
    mail_id: int,
    aenderung: MailNotizAenderung,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Speichert oder entfernt die dauerhafte interne Notiz einer Mail."""
    mail = (await session.execute(
        select(Mail).where(Mail.id == mail_id).with_for_update()
    )).scalar_one_or_none()
    await _mailzugriff_erfordern(session, request, mail)

    text = aenderung.text.strip()
    notiz = await session.get(MailNotiz, mail_id)
    benutzername = request.state.benutzer["name"]
    jetzt = datetime.now(timezone.utc)

    if not text:
        if notiz is not None:
            await session.delete(notiz)
            session.add(Aktionslog(
                mail_id=mail.id,
                ereignis="mail_notiz_geloescht",
                ausgeloest_von=benutzername,
                detail=f"Interne Mailnotiz entfernt; durch {benutzername}",
            ))
        await session.commit()
        return {"status": "geloescht", "notiz": None}

    if notiz is None:
        notiz = MailNotiz(
            mail_id=mail.id,
            text=text,
            bearbeitet_von=benutzername,
            geaendert_am=jetzt,
        )
        session.add(notiz)
    else:
        notiz.text = text
        notiz.bearbeitet_von = benutzername
        notiz.geaendert_am = jetzt
    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis="mail_notiz_gespeichert",
        ausgeloest_von=benutzername,
        detail=f"Interne Mailnotiz gespeichert; durch {benutzername}",
    ))
    await session.commit()
    return {
        "status": "gespeichert",
        "notiz": {
            "text": notiz.text,
            "bearbeitet_von": notiz.bearbeitet_von,
            "geaendert_am": notiz.geaendert_am,
        },
    }


@app.post("/mails/{mail_id}/uebersetzung")
async def mail_uebersetzung_erstellen(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Ergänzt die deutsche Arbeitsübersetzung, auch für bereits vorhandene Mails."""
    mail = await session.get(Mail, mail_id)
    await _mailzugriff_erfordern(session, request, mail)
    try:
        geaendert = await uebersetzung_fuer_mail_sicherstellen(mail)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Mailübersetzung konnte nicht erstellt werden: {exc}",
        ) from exc
    if geaendert and not ist_deutsche_sprache(mail.originalsprache):
        session.add(Aktionslog(
            mail_id=mail.id,
            ereignis="mail_uebersetzt",
            ausgeloest_von=request.state.benutzer["name"],
            detail=f"Deutsche Arbeitsübersetzung aus {mail.originalsprache} erstellt",
        ))
    await session.commit()
    return {
        "originalsprache": mail.originalsprache,
        "betreff_deutsch": mail.betreff_deutsch,
        "text_deutsch": mail.text_deutsch,
    }


@app.put("/mails/{mail_id}/zustaendigkeit")
async def mail_zustaendigkeit_aendern(
    mail_id: int,
    zuweisung: MailZuweisung,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    mail = (await session.execute(
        select(Mail).where(Mail.id == mail_id).with_for_update()
    )).scalar_one_or_none()
    await _mailzugriff_erfordern(session, request, mail)
    if zuweisung.rolle not in {"admin", ROLLE_SACHBEARBEITER}:
        raise HTTPException(status_code=422, detail="Unbekannte Zuständigkeitsrolle")
    if zuweisung.rolle == ROLLE_SACHBEARBEITER and not await darf_klassifikation_sehen(
        session, {"rolle": ROLLE_SACHBEARBEITER}, mail.klassifikation_id
    ):
        raise HTTPException(
            status_code=422,
            detail="Sachbearbeiter dürfen diese Mailart laut Rollen-Matrix nicht bearbeiten",
        )

    mail.zustaendig_admin = zuweisung.rolle == "admin"
    mail.zustaendig_sachbearbeiter = zuweisung.rolle == ROLLE_SACHBEARBEITER
    mail.zustaendigkeit_manuell = True
    ziel = (
        "Erik (Admin)"
        if zuweisung.rolle == "admin"
        else "Guri, Ludwig und Aneta (Sachbearbeitung)"
    )
    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis="mail_zugewiesen",
        ausgeloest_von=request.state.benutzer["name"],
        detail=f"Zugewiesen an {ziel}",
    ))
    await session.commit()
    return {"status": "zugewiesen", "rolle": zuweisung.rolle, "ziel": ziel}


@app.get("/klassifikationen")
async def liste_klassifikationen(request: Request, session: AsyncSession = Depends(get_session)):
    result = await session.execute(
        select(Klassifikation)
        .options(selectinload(Klassifikation.aufgaben))
        .order_by(Klassifikation.hauptkategorie)
    )
    klassifikationen = result.scalars().all()
    verweigert = await verweigerte_klassifikationen(session, request.state.benutzer)
    if "*" in verweigert:
        return []
    return [
        {
            **{spalte.name: getattr(k, spalte.name) for spalte in Klassifikation.__table__.columns},
            "aufgaben": [
                {spalte.name: getattr(a, spalte.name) for spalte in a.__table__.columns}
                for a in k.aufgaben
            ],
        }
        for k in klassifikationen
        if k.klassifikation_id not in verweigert
    ]


@app.get("/rollen-mailzugriff")
async def rollen_mailzugriff_laden(
    request: Request, session: AsyncSession = Depends(get_session)
):
    _admin_erfordern(request)
    klassifikationen = (await session.execute(
        select(Klassifikation).order_by(
            Klassifikation.hauptkategorie, Klassifikation.klassifikation_id
        )
    )).scalars().all()
    rechte = {
        zeile.klassifikation_id: zeile.darf_sehen
        for zeile in (await session.execute(select(RollenMailzugriff).where(
            RollenMailzugriff.rolle == ROLLE_SACHBEARBEITER
        ))).scalars().all()
    }
    return {
        "rollen": [
            {
                "id": "grafik",
                "name": "Grafik",
                "benutzer": [oeffentliche_daten(b) for b in BENUTZER.values() if b["rolle"] == "grafik"],
                "klassifikation_ids": [],
            },
            {
                "id": "admin",
                "name": "Admin",
                "benutzer": [
                    oeffentliche_daten(b) for b in BENUTZER.values()
                    if b["rolle"] == "admin"
                ],
                "alle_mailarten": True,
            },
            {
                "id": ROLLE_SACHBEARBEITER,
                "name": "Sachbearbeiter",
                "benutzer": [
                    oeffentliche_daten(b) for b in BENUTZER.values()
                    if b["rolle"] == ROLLE_SACHBEARBEITER
                ],
                "klassifikation_ids": [
                    k.klassifikation_id for k in klassifikationen
                    if rechte.get(k.klassifikation_id, True)
                ],
            },
        ],
        "klassifikationen": [
            {
                "klassifikation_id": k.klassifikation_id,
                "hauptkategorie": k.hauptkategorie,
                "beschreibung": k.beschreibung,
            }
            for k in klassifikationen
        ],
    }


@app.put("/rollen-mailzugriff/{rolle}")
async def rollen_mailzugriff_speichern(
    rolle: str,
    aenderung: RollenMailzugriffAenderung,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    _admin_erfordern(request)
    if rolle != ROLLE_SACHBEARBEITER:
        raise HTTPException(status_code=422, detail="Diese Rolle ist nicht editierbar")
    klassifikation_ids = set((await session.execute(
        select(Klassifikation.klassifikation_id)
    )).scalars().all())
    ausgewaehlt = set(aenderung.klassifikation_ids)
    unbekannt = ausgewaehlt - klassifikation_ids
    if unbekannt:
        raise HTTPException(
            status_code=422,
            detail=f"Unbekannte Klassifikation: {sorted(unbekannt)[0]}",
        )
    vorhanden = {
        zeile.klassifikation_id: zeile
        for zeile in (await session.execute(select(RollenMailzugriff).where(
            RollenMailzugriff.rolle == rolle
        ))).scalars().all()
    }
    for klassifikation_id in klassifikation_ids:
        zeile = vorhanden.get(klassifikation_id)
        if zeile is None:
            zeile = RollenMailzugriff(
                rolle=rolle, klassifikation_id=klassifikation_id
            )
            session.add(zeile)
        zeile.darf_sehen = klassifikation_id in ausgewaehlt
    # Noch nicht manuell zugewiesene Bestandsmails folgen weiterhin der
    # Matrix. Persönliche Zuweisungen bleiben davon unberührt.
    await session.execute(
        update(Mail)
        .where(
            Mail.zustaendigkeit_manuell.is_(False),
            ~aus_eriks_postfach(),
            or_(
                Mail.klassifikation_id.is_(None),
                Mail.klassifikation_id.in_(ausgewaehlt),
            ),
        )
        .values(zustaendig_sachbearbeiter=True)
    )
    await session.execute(
        update(Mail)
        .where(
            Mail.zustaendigkeit_manuell.is_(False),
            ~aus_eriks_postfach(),
            Mail.klassifikation_id.is_not(None),
            ~Mail.klassifikation_id.in_(ausgewaehlt),
        )
        .values(zustaendig_sachbearbeiter=False)
    )
    session.add(Aktionslog(
        mail_id=None,
        ereignis="rollenzugriff_geaendert",
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            f"Sachbearbeiter: {len(ausgewaehlt)} von {len(klassifikation_ids)} "
            f"Mailarten freigegeben; durch {request.state.benutzer['name']}"
        ),
    ))
    await session.commit()
    return {"status": "gespeichert", "freigegeben": len(ausgewaehlt)}


@app.put("/klassifikationen/{klassifikation_id}")
async def klassifikation_aktualisieren(
    klassifikation_id: str,
    aenderung: KlassifikationAenderung,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    klassifikation = await session.get(Klassifikation, klassifikation_id)
    if klassifikation is None:
        raise HTTPException(status_code=404, detail="Klassifikation nicht gefunden")
    if not await darf_klassifikation_sehen(
        session, request.state.benutzer, klassifikation_id
    ):
        raise HTTPException(status_code=403, detail="Kein Zugriff auf diese Mailart")

    ungueltig = [a for a in aenderung.aufgaben if a not in ERLAUBTE_AKTIONEN]
    if ungueltig:
        raise HTTPException(
            status_code=422,
            detail=f"Unbekannte Aktion: {ungueltig[0]}",
        )

    beschreibung_geaendert = aenderung.beschreibung is not None
    if beschreibung_geaendert:
        beschreibung = aenderung.beschreibung.strip()
        if not beschreibung:
            raise HTTPException(
                status_code=422,
                detail="Die Beschreibung darf nicht leer sein",
            )
        klassifikation.beschreibung = beschreibung

    zielpostfach = (aenderung.zielpostfach or "").strip() or None
    zielordner = (aenderung.zielordner or "").strip() or None
    klassifikation.zielpostfach = zielpostfach
    klassifikation.zielordner = zielordner
    # Das alte Einzelaktionsfeld bleibt für CSV-Kompatibilität erhalten.
    klassifikation.aktion_id = (
        aenderung.aufgaben[0] if aenderung.aufgaben else "KEINE_AKTION"
    )

    await session.execute(
        delete(KlassifikationAufgabe).where(
            KlassifikationAufgabe.klassifikation_id == klassifikation_id
        )
    )
    await session.flush()

    for position, aufgabe_typ in enumerate(aenderung.aufgaben, start=1):
        session.add(KlassifikationAufgabe(
            klassifikation_id=klassifikation_id,
            position=position,
            aufgabe_typ=aufgabe_typ,
            parameter={
                "zielpostfach": zielpostfach,
                "zielordner": zielordner,
            },
            bestaetiger_typ="alle",
        ))

    session.add(Aktionslog(
        mail_id=None,
        ereignis="klassifikation_geaendert",
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            f"{klassifikation_id}: "
            + (
                "Beschreibung, Ziel und Aufgabenplan aktualisiert"
                if beschreibung_geaendert
                else "Ziel und Aufgabenplan aktualisiert"
            )
        ),
    ))
    await session.commit()
    return {"status": "gespeichert"}


@app.post("/mails/{mail_id}/bestaetigen")
async def mail_bestaetigen(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    mail = await session.get(Mail, mail_id)
    await _mailzugriff_erfordern(session, request, mail)
    ergebnis = await bestaetigung_erfassen(
        mail_id, request.state.benutzer["name"]
    )
    if ergebnis["status"] == "mail_nicht_gefunden":
        raise HTTPException(status_code=404, detail="Mail nicht gefunden")
    if ergebnis["status"] == "keine_bestaetigung_offen":
        raise HTTPException(status_code=409, detail="Für diese Mail wartet keine Bestätigung")
    await _eigene_mailreservierung_freigeben(
        session, mail_id, request.state.benutzer["benutzername"]
    )
    await session.commit()
    return ergebnis


@app.post("/mails/{mail_id}/erledigen")
async def mail_erledigen(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Entfernt eine Mail nur aus der Krautl-Arbeitsliste, nicht aus IMAP."""
    mail = (await session.execute(
        select(Mail).where(Mail.id == mail_id).with_for_update()
    )).scalar_one_or_none()
    await _mailzugriff_erfordern(session, request, mail)
    if not mail.im_krautl_posteingang:
        raise HTTPException(status_code=409, detail="Mail ist bereits erledigt")

    jetzt = datetime.now(timezone.utc)
    mail.im_krautl_posteingang = False
    await session.execute(
        update(MailAufgabe)
        .where(
            MailAufgabe.mail_id == mail.id,
            MailAufgabe.status.in_(["wartet", "blockiert"]),
        )
        .values(
            status="abgebrochen",
            fehler="Mail manuell in Krautl erledigt",
            erledigt_am=jetzt,
        )
    )
    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis="mail_manuell_erledigt",
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            "Aus Krautl-Posteingang entfernt; Mail im IMAP-Postfach "
            f"unverändert; durch {request.state.benutzer['name']}"
        ),
    ))
    await _eigene_mailreservierung_freigeben(
        session, mail.id, request.state.benutzer["benutzername"]
    )
    await session.commit()
    return {"status": "erledigt", "imap_unveraendert": True}


@app.get("/mails/{mail_id}/html")
async def mail_html_ansehen(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    mail = await session.get(Mail, mail_id)
    await _mailzugriff_erfordern(session, request, mail)

    quellpostfach = await session.get(Postfach, mail.postfach_id)
    klassifikation = (
        await session.get(Klassifikation, mail.klassifikation_id)
        if mail.klassifikation_id else None
    )
    verschiebe_aufgabe = (await session.execute(
        select(MailAufgabe).where(
            MailAufgabe.mail_id == mail.id,
            MailAufgabe.aufgabe_typ == "MAIL_VERSCHIEBEN",
        ).order_by(MailAufgabe.position.desc())
    )).scalars().first()
    verschiebe_parameter = (verschiebe_aufgabe.parameter if verschiebe_aufgabe else {}) or {}
    zielpostfach = (
        verschiebe_parameter.get("zielpostfach")
        or (klassifikation.zielpostfach if klassifikation else None)
    )
    zielordner = (
        verschiebe_parameter.get("zielordner")
        or (klassifikation.zielordner if klassifikation else None)
    )

    try:
        eml = await mail_rohdaten_aus_ablage_laden(
            mail,
            quellpostfach.adresse if quellpostfach else None,
            zielpostfach,
            zielordner,
        )
        ansicht = await asyncio.to_thread(mail_ansicht_aus_rohdaten, eml)
    except RuntimeError as exc:
        logger.warning("HTML-Teil von Mail %s nicht abrufbar: %s", mail_id, exc)
        raise HTTPException(
            status_code=404,
            detail=(
                "Die Originalmail konnte nicht geladen werden. "
                "Krautl zeigt stattdessen die gespeicherte Textansicht."
            ),
        ) from exc

    return JSONResponse(
        content=ansicht,
        headers={"Cache-Control": "private, no-store"},
    )


@app.get("/mails/{mail_id}/anhaenge/{index}")
async def mail_anhang_ansehen(
    mail_id: int,
    index: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    mail = await session.get(Mail, mail_id)
    await _mailzugriff_erfordern(session, request, mail)

    quellpostfach = await session.get(Postfach, mail.postfach_id)
    klassifikation = (
        await session.get(Klassifikation, mail.klassifikation_id)
        if mail.klassifikation_id else None
    )
    verschiebe_aufgabe = (await session.execute(
        select(MailAufgabe).where(
            MailAufgabe.mail_id == mail.id,
            MailAufgabe.aufgabe_typ == "MAIL_VERSCHIEBEN",
        ).order_by(MailAufgabe.position.desc())
    )).scalars().first()
    verschiebe_parameter = (verschiebe_aufgabe.parameter if verschiebe_aufgabe else {}) or {}
    zielpostfach = (
        verschiebe_parameter.get("zielpostfach")
        or (klassifikation.zielpostfach if klassifikation else None)
    )
    zielordner = (
        verschiebe_parameter.get("zielordner")
        or (klassifikation.zielordner if klassifikation else None)
    )

    try:
        dateiname, inhalt = await anhang_aus_mail_laden(
            mail, index,
            quellpostfach.adresse if quellpostfach else None,
            zielpostfach, zielordner,
        )
    except (RuntimeError, IndexError) as exc:
        logger.exception("Anhang %s von Mail %s nicht abrufbar: %s", index, mail_id, exc)
        raise HTTPException(
            status_code=404,
            detail=(
                "Der Anhang konnte nicht aus der zugehörigen Mail geladen werden. "
                "Die Mail wurde möglicherweise inzwischen verschoben oder gelöscht."
            ),
        ) from exc

    medientyp = mimetypes.guess_type(dateiname)[0] or "application/octet-stream"
    return Response(
        content=inhalt,
        media_type=medientyp,
        headers={
            "Content-Disposition": (
                "attachment; filename*=UTF-8''" + quote(dateiname, safe="")
            ),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.delete("/mails/{mail_id}")
async def mail_loeschen(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    mail = (await session.execute(
        select(Mail).where(Mail.id == mail_id).with_for_update()
    )).scalar_one_or_none()
    await _mailzugriff_erfordern(session, request, mail)
    if not mail.im_krautl_posteingang:
        raise HTTPException(status_code=409, detail="Mail ist nicht mehr im Krautl-Posteingang")

    postfach = await session.get(Postfach, mail.postfach_id)
    configs = {config.user.casefold(): config for config in lade_postfaecher()}
    config = configs.get(postfach.adresse.casefold()) if postfach else None
    imap_fehler = None
    if config is None or mail.imap_uid is None:
        imap_fehler = "Quellpostfach oder IMAP-UID ist nicht konfiguriert"
    else:
        try:
            await asyncio.to_thread(
                mail_imap_loeschen, config, mail.imap_uid, mail.message_id
            )
        except Exception as exc:
            imap_fehler = str(exc)

    jetzt = datetime.now(timezone.utc)
    mail.im_krautl_posteingang = False
    await session.execute(
        update(MailAufgabe)
        .where(
            MailAufgabe.mail_id == mail.id,
            MailAufgabe.status.in_(["wartet", "blockiert"]),
        )
        .values(
            status="abgebrochen",
            fehler=(
                "Mail manuell gelöscht"
                if imap_fehler is None
                else "IMAP-Löschversuch fehlgeschlagen; manuell aus Krautl entfernt"
            ),
            erledigt_am=jetzt,
        )
    )
    postfachname = postfach.adresse if postfach else "unbekanntes Postfach"
    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis=(
            "mail_geloescht" if imap_fehler is None
            else "mail_loeschen_fehlgeschlagen"
        ),
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            f"Dauerhaft aus {postfachname}/INBOX gelöscht; "
            f"durch {request.state.benutzer['name']}"
            if imap_fehler is None
            else (
                f"Löschversuch in {postfachname}/INBOX fehlgeschlagen: "
                f"{imap_fehler}; trotzdem aus Krautl-Posteingang entfernt; "
                f"durch {request.state.benutzer['name']}"
            )
        ),
    ))
    await _eigene_mailreservierung_freigeben(
        session, mail.id, request.state.benutzer["benutzername"]
    )
    await session.commit()
    if imap_fehler is not None:
        return {
            "status": "ausgeblendet",
            "imap_geloescht": False,
            "detail": imap_fehler,
        }
    return {"status": "geloescht", "imap_geloescht": True}


@app.get("/aktionslog")
async def liste_aktionslog(
    request: Request,
    session: AsyncSession = Depends(get_session),
    monat: str | None = None,
    tag: str | None = None,
    ereignis: str | None = None,
    klassifikation: str | None = None,
    suche: str | None = None,
    seite: int = 1,
    pro_seite: int = 50,
):
    if seite < 1:
        raise HTTPException(status_code=422, detail="Seite muss mindestens 1 sein")
    if pro_seite not in {25, 50, 100, 200}:
        raise HTTPException(
            status_code=422,
            detail="Einträge pro Seite müssen 25, 50, 100 oder 200 sein",
        )
    suchtext = (suche or "").strip()
    if len(suchtext) > 200:
        raise HTTPException(
            status_code=422, detail="Der Suchbegriff darf höchstens 200 Zeichen lang sein"
        )

    berlin = ZoneInfo("Europe/Berlin")
    start: datetime | None = None
    ende: datetime | None = None
    if tag:
        try:
            ausgewaehlter_tag = date.fromisoformat(tag)
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail="Tag muss im Format YYYY-MM-DD angegeben werden"
            ) from exc
        if monat and tag[:7] != monat:
            raise HTTPException(status_code=422, detail="Tag liegt nicht im gewählten Monat")
        start = datetime.combine(ausgewaehlter_tag, datetime.min.time(), tzinfo=berlin)
        ende = start + timedelta(days=1)
    elif monat:
        try:
            jahr_text, monat_text = monat.split("-", 1)
            jahr, monatsnummer = int(jahr_text), int(monat_text)
            start = datetime(jahr, monatsnummer, 1, tzinfo=berlin)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=422, detail="Monat muss im Format YYYY-MM angegeben werden"
            ) from exc
        if monatsnummer == 12:
            ende = datetime(jahr + 1, 1, 1, tzinfo=berlin)
        else:
            ende = datetime(jahr, monatsnummer + 1, 1, tzinfo=berlin)

    basisbedingungen = []
    verweigert = await verweigerte_klassifikationen(
        session, request.state.benutzer
    )
    if "*" in verweigert:
        return {
            "eintraege": [],
            "gesamt": 0,
            "seite": seite,
            "pro_seite": pro_seite,
            "seiten": 1,
            "monat": monat,
            "tag": tag,
            "ereignis": ereignis,
            "klassifikation": klassifikation,
            "suche": suchtext,
            "monate": [],
            "ereignisse": [],
            "klassifikationen": [],
        }
    sichtbare_mail_bedingungen = []
    if verweigert:
        sichtbare_mail_bedingungen.append(or_(
            Mail.klassifikation_id.is_(None),
            ~Mail.klassifikation_id.in_(verweigert),
        ))
    zustand = mailzugriffsfilter(request.state.benutzer)
    if zustand is not None:
        sichtbare_mail_bedingungen.append(zustand)
    if sichtbare_mail_bedingungen:
        sichtbare_mail_ids = select(Mail.id).where(*sichtbare_mail_bedingungen)
        basisbedingungen.append(or_(
            Aktionslog.mail_id.is_(None),
            Aktionslog.mail_id.in_(sichtbare_mail_ids),
        ))

    ereignisse = list((await session.execute(
        select(Aktionslog.ereignis)
        .where(*basisbedingungen)
        .distinct()
        .order_by(Aktionslog.ereignis)
    )).scalars().all())
    klassifikationen = list((await session.execute(
        select(Mail.klassifikation_id)
        .join(Aktionslog, Aktionslog.mail_id == Mail.id)
        .where(
            *basisbedingungen,
            Mail.klassifikation_id.is_not(None),
        )
        .distinct()
        .order_by(Mail.klassifikation_id)
    )).scalars().all())
    fruehestes, spaetestes = (await session.execute(
        select(
            func.min(Aktionslog.erstellt_am),
            func.max(Aktionslog.erstellt_am),
        ).where(*basisbedingungen)
    )).one()
    monate = []
    if fruehestes is not None and spaetestes is not None:
        if fruehestes.tzinfo is None:
            fruehestes = fruehestes.replace(tzinfo=timezone.utc)
        if spaetestes.tzinfo is None:
            spaetestes = spaetestes.replace(tzinfo=timezone.utc)
        erster_monat = fruehestes.astimezone(berlin).date().replace(day=1)
        laufender_monat = spaetestes.astimezone(berlin).date().replace(day=1)
        while laufender_monat >= erster_monat:
            monate.append(laufender_monat.strftime("%Y-%m"))
            if laufender_monat.month == 1:
                laufender_monat = laufender_monat.replace(
                    year=laufender_monat.year - 1, month=12
                )
            else:
                laufender_monat = laufender_monat.replace(
                    month=laufender_monat.month - 1
                )

    filterbedingungen = list(basisbedingungen)
    if start is not None and ende is not None:
        filterbedingungen.extend([
            Aktionslog.erstellt_am >= start.astimezone(timezone.utc),
            Aktionslog.erstellt_am < ende.astimezone(timezone.utc),
        ])
    if ereignis:
        filterbedingungen.append(Aktionslog.ereignis == ereignis)
    if klassifikation:
        passende_klassifikation_ids = select(Mail.id).where(
            Mail.klassifikation_id == klassifikation
        )
        filterbedingungen.append(
            Aktionslog.mail_id.in_(passende_klassifikation_ids)
        )
    if suchtext:
        # Prozent- und Unterstrichzeichen sollen als normale Suchzeichen gelten,
        # nicht als SQL-Wildcards. Der Unterselect hält die Zählabfrage schlank.
        suchmuster = "%{}%".format(
            suchtext
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        passende_mail_ids = select(Mail.id).where(or_(
            Mail.absender_name.ilike(suchmuster, escape="\\"),
            Mail.absender_adresse.ilike(suchmuster, escape="\\"),
            Mail.betreff.ilike(suchmuster, escape="\\"),
        ))
        filterbedingungen.append(Aktionslog.mail_id.in_(passende_mail_ids))

    gesamt = (await session.execute(
        select(func.count(Aktionslog.id)).where(*filterbedingungen)
    )).scalar_one()
    seiten = max(1, (gesamt + pro_seite - 1) // pro_seite)
    result = await session.execute(
        select(
            Aktionslog,
            Mail.id,
            Mail.absender_name,
            Mail.absender_adresse,
            Mail.betreff,
            Mail.klassifikation_id,
            MailNotiz.mail_id,
        )
        .outerjoin(Mail, Aktionslog.mail_id == Mail.id)
        .outerjoin(MailNotiz, MailNotiz.mail_id == Mail.id)
        .where(*filterbedingungen)
        .order_by(Aktionslog.erstellt_am.desc())
        .offset((seite - 1) * pro_seite)
        .limit(pro_seite)
    )
    return {
        "eintraege": [
            {
                **{
                    spalte.name: getattr(eintrag, spalte.name)
                    for spalte in Aktionslog.__table__.columns
                },
                "mail_absender": absender_name or absender_adresse,
                "mail_absender_name": absender_name,
                "mail_absender_adresse": absender_adresse,
                "mail_betreff": betreff,
                "mail_klassifikation": mail_klassifikation,
                "mail_verfuegbar": vorhandene_mail_id is not None,
                "hat_notiz": notiz_mail_id is not None,
            }
            for (
                eintrag,
                vorhandene_mail_id,
                absender_name,
                absender_adresse,
                betreff,
                mail_klassifikation,
                notiz_mail_id,
            ) in result.all()
        ],
        "gesamt": gesamt,
        "seite": seite,
        "pro_seite": pro_seite,
        "seiten": seiten,
        "monat": monat,
        "tag": tag,
        "ereignis": ereignis,
        "klassifikation": klassifikation,
        "suche": suchtext,
        "monate": monate,
        "ereignisse": ereignisse,
        "klassifikationen": klassifikationen,
    }


def _neueste_prueffassung_id(entwurf_id):
    return (select(EntwurfPrueffassung.id)
            .where(EntwurfPrueffassung.entwurf_id == entwurf_id)
            .order_by(EntwurfPrueffassung.id.desc()).limit(1).correlate(Entwurf))


def _anzahl_antwortblockierungen(mail_id, entwurf_id):
    # Eine konkrete ID wird schon in Python formatiert. CAST auf VARCHAR
    # bleibt der ID-Spalte vorbehalten, damit asyncpg keine Zahl als Text bindet.
    if isinstance(entwurf_id, int):
        muster = f"Entwurf #{entwurf_id}:%"
    else:
        muster = literal("Entwurf #") + cast(entwurf_id, String) + ":%"
    return select(func.count(Aktionslog.id)).where(
        Aktionslog.mail_id == mail_id,
        Aktionslog.ereignis == "antwort_pruefung_noetig",
        Aktionslog.detail.like(muster),
    ).correlate(Entwurf)


@app.get("/aktionslog/mails/{mail_id}")
async def aktionslog_mail_ansehen(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Liefert eine historische Mail, gesendete Antworten und Entwurfsfassungen."""
    mail = (await session.execute(
        select(Mail)
        .options(selectinload(Mail.notiz), selectinload(Mail.postfach))
        .where(Mail.id == mail_id)
    )).scalar_one_or_none()
    await _mailzugriff_erfordern(session, request, mail)
    prueffassungen = (await session.execute(select(EntwurfPrueffassung, Aktionslog.erstellt_am)
        .join(Aktionslog, Aktionslog.id == EntwurfPrueffassung.aktionslog_id)
        .where(Aktionslog.mail_id == mail.id, Aktionslog.ereignis == "antwort_pruefung_noetig")
        .order_by(EntwurfPrueffassung.id.desc()))).all()
    offene_entwuerfe = (await session.execute(select(Entwurf, EntwurfPrueffassung)
        .outerjoin(EntwurfPrueffassung, EntwurfPrueffassung.id == _neueste_prueffassung_id(Entwurf.id).scalar_subquery())
        .where(Entwurf.mail_id == mail.id, Entwurf.status == "wartet")
        .order_by(Entwurf.id.desc()))).all()
    return {
        "id": mail.id,
        "message_id": mail.message_id,
        "absender_name": mail.absender_name,
        "absender_adresse": mail.absender_adresse,
        "antwort_an_adresse": mail.antwort_an_adresse,
        "betreff": mail.betreff,
        "text_auszug": mail.text_auszug,
        "originalsprache": mail.originalsprache,
        "betreff_deutsch": mail.betreff_deutsch,
        "text_deutsch": mail.text_deutsch,
        "empfangen_am": mail.empfangen_am,
        "klassifikation_id": mail.klassifikation_id,
        "im_krautl_posteingang": mail.im_krautl_posteingang,
        "quellpostfach": mail.postfach.adresse if mail.postfach else None,
        "abgelehnte_prueffassungen": [
            {"id": f.id, "entwurf_id": f.entwurf_id, "text": f.text, "geprueft_am": zeit}
            for f, zeit in prueffassungen
        ],
        "offene_entwuerfe": [
            {"id": e.id, "text": f.text if f else e.text_ki, "ist_vorschlag": f is None}
            for e, f in offene_entwuerfe
            if (f and not f.aktionslog_id) or (not f and e.text_ki)
        ],
        "gesendete_antworten": [
            {"id": e.id, "versendet_am": e.versendet_am, "text": e.text_final,
             "text_deutsch": e.text_final_deutsch}
            for e in (await session.execute(select(Entwurf).where(
                Entwurf.mail_id == mail.id, Entwurf.status == "versendet"
            ).order_by(Entwurf.versendet_am.desc(), Entwurf.id.desc()))).scalars().all()
        ],
        "anhang_dateinamen": mail.anhang_dateinamen or [],
        "notiz": (
            {
                "text": mail.notiz.text,
                "bearbeitet_von": mail.notiz.bearbeitet_von,
                "erstellt_am": mail.notiz.erstellt_am,
                "geaendert_am": mail.notiz.geaendert_am,
            }
            if mail.notiz is not None
            else None
        ),
    }


@app.post("/mails/{mail_id}/korrektur")
async def korrigiere_klassifikation(
    mail_id: int, request: Request, neue_klassifikation_id: str, notiz: str | None = None,
    session: AsyncSession = Depends(get_session),
):
    mail = await session.get(Mail, mail_id)
    await _mailzugriff_erfordern(session, request, mail)
    if not await session.get(Klassifikation, neue_klassifikation_id):
        raise HTTPException(status_code=404, detail="Klassifikation nicht gefunden")
    if not await darf_klassifikation_sehen(
        session, request.state.benutzer, neue_klassifikation_id
    ):
        raise HTTPException(status_code=403, detail="Kein Zugriff auf die neue Mailart")
    korrektur = Korrektur(
        mail_id=mail_id,
        alte_klassifikation_id=mail.klassifikation_id,
        neue_klassifikation_id=neue_klassifikation_id,
        notiz=notiz,
    )
    alte_klassifikation_id = mail.klassifikation_id
    mail.klassifikation_id = neue_klassifikation_id
    mail.pruefstatus = "geprueft"
    if not mail.zustaendigkeit_manuell:
        postfach = await session.get(Postfach, mail.postfach_id)
        (
            mail.zustaendig_admin,
            mail.zustaendig_sachbearbeiter,
        ) = await standard_zustaendigkeit(
            session, neue_klassifikation_id, postfach.adresse if postfach else None,
        )
    elif mail.zustaendig_sachbearbeiter and not await darf_klassifikation_sehen(
        session, {"rolle": ROLLE_SACHBEARBEITER}, neue_klassifikation_id
    ):
        # Eine manuelle Zuweisung darf nicht die Rollen-Matrix umgehen.
        mail.zustaendig_sachbearbeiter = False
        mail.zustaendig_admin = True
    session.add(korrektur)
    await session.execute(delete(MailAufgabe).where(MailAufgabe.mail_id == mail_id))
    await session.flush()
    await aufgaben_fuer_mail_anlegen(session, mail)
    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis="klassifikation_korrigiert",
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            f"{alte_klassifikation_id or 'UNKLASSIFIZIERT'} → "
            f"{neue_klassifikation_id}"
        ),
    ))
    await session.commit()
    await wartende_aufgaben_ausfuehren(
        mail_id, ausgeloest_von=request.state.benutzer["name"]
    )
    return {"status": "ok"}


@app.get("/rechnungen")
async def liste_rechnungen(request: Request, session: AsyncSession = Depends(get_session)):
    verweigert = await verweigerte_klassifikationen(session, request.state.benutzer)
    if "*" in verweigert:
        return []
    abfrage = select(
        Rechnung,
        Mail.empfangen_am.label("eingegangen_am"),
    ).outerjoin(Mail, Rechnung.mail_id == Mail.id).order_by(
        Mail.empfangen_am.desc().nulls_last(),
        Rechnung.id.desc(),
    )
    if not ist_admin(request.state.benutzer):
        abfrage = abfrage.where(Rechnung.mail_id.is_not(None))
    if verweigert:
        abfrage = abfrage.where(or_(
            Mail.klassifikation_id.is_(None),
            ~Mail.klassifikation_id.in_(verweigert),
        ))
    zustand = mailzugriffsfilter(request.state.benutzer)
    if zustand is not None:
        abfrage = abfrage.where(zustand)
    result = await session.execute(abfrage)
    return [
        {
            **{
                spalte.name: getattr(rechnung, spalte.name)
                for spalte in Rechnung.__table__.columns
            },
            "eingegangen_am": eingegangen_am,
        }
        for rechnung, eingegangen_am in result.all()
    ]


@app.put("/rechnungen/{rechnung_id}/zahlungsstatus")
async def rechnungsstatus_aendern(
    rechnung_id: int,
    aenderung: RechnungsstatusAenderung,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    erlaubte_stati = {"offen", "automatisch", "bezahlt", "gutschrift", "unklar"}
    if aenderung.zahlungsstatus not in erlaubte_stati:
        raise HTTPException(status_code=422, detail="Unbekannter Zahlungsstatus")
    rechnung = await session.get(Rechnung, rechnung_id)
    if rechnung is None:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden")
    if rechnung.mail_id:
        await _mailzugriff_erfordern(
            session, request, await session.get(Mail, rechnung.mail_id)
        )
    elif not ist_admin(request.state.benutzer):
        raise HTTPException(status_code=403, detail="Kein Zugriff auf diese Rechnung")
    vorher = rechnung.zahlungsstatus
    rechnung.zahlungsstatus = aenderung.zahlungsstatus
    session.add(Aktionslog(
        mail_id=rechnung.mail_id,
        ereignis="rechnungsstatus_geaendert",
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            f"Rechnung {rechnung.rechnungsnummer or rechnung.id}: {vorher} → "
            f"{aenderung.zahlungsstatus}; durch {request.state.benutzer['name']}"
        ),
    ))
    await session.commit()
    return rechnung


@app.get("/rechnungen/{rechnung_id}/datei")
async def rechnungsdatei_ansehen(
    rechnung_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    rechnung = await session.get(Rechnung, rechnung_id)
    if rechnung is None:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden")
    mail = await session.get(Mail, rechnung.mail_id) if rechnung.mail_id else None
    if mail:
        await _mailzugriff_erfordern(session, request, mail)
    elif not ist_admin(request.state.benutzer):
        raise HTTPException(status_code=403, detail="Kein Zugriff auf diese Rechnung")
    if mail is None:
        raise HTTPException(
            status_code=404,
            detail="Zu dieser Rechnung ist keine Ursprungsmail mehr hinterlegt",
        )
    quellpostfach = await session.get(Postfach, mail.postfach_id) if mail else None
    klassifikation = (
        await session.get(Klassifikation, mail.klassifikation_id)
        if mail and mail.klassifikation_id else None
    )
    verschiebe_aufgabe = (await session.execute(
        select(MailAufgabe).where(
            MailAufgabe.mail_id == mail.id,
            MailAufgabe.aufgabe_typ == "MAIL_VERSCHIEBEN",
        ).order_by(MailAufgabe.position.desc())
    )).scalars().first() if mail else None
    verschiebe_parameter = verschiebe_aufgabe.parameter if verschiebe_aufgabe else {}
    verschiebe_parameter = verschiebe_parameter or {}
    zielpostfach = (
        verschiebe_parameter.get("zielpostfach")
        or (klassifikation.zielpostfach if klassifikation else None)
    )
    zielordner = (
        verschiebe_parameter.get("zielordner")
        or (klassifikation.zielordner if klassifikation else None)
    )

    try:
        dateiname, inhalt = await rechnungsdatei_aus_mail_laden(
            rechnung,
            mail,
            quellpostfach.adresse if quellpostfach else None,
            zielpostfach,
            zielordner,
        )
    except RuntimeError as exc:
        logger.exception(
            "Rechnungsdatei %s nicht aus der zugehörigen Mail abrufbar: %s",
            rechnung_id,
            exc,
        )
        raise HTTPException(
            status_code=404,
            detail=(
                "Die Rechnungsdatei konnte nicht aus der zugehörigen Mail "
                "geladen werden. Die Mail wurde möglicherweise inzwischen "
                "verschoben oder gelöscht."
            ),
        ) from exc

    medientyp = mimetypes.guess_type(dateiname)[0] or "application/octet-stream"
    downloadname = (
        PurePosixPath(rechnung.dateipfad).name
        if rechnung.dateipfad
        else dateiname
    )
    return Response(
        content=inhalt,
        media_type=medientyp,
        headers={
            "Content-Disposition": (
                "inline; filename=\"rechnung.pdf\"; filename*=UTF-8''"
                + quote(downloadname, safe="")
            ),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/rechnungen/{rechnung_id}/als-bezahlt")
async def rechnung_als_bezahlt(
    rechnung_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    rechnung = await session.get(Rechnung, rechnung_id)
    if rechnung is None:
        raise HTTPException(status_code=404, detail="Rechnung nicht gefunden")
    if rechnung.mail_id:
        await _mailzugriff_erfordern(
            session, request, await session.get(Mail, rechnung.mail_id)
        )
    elif not ist_admin(request.state.benutzer):
        raise HTTPException(status_code=403, detail="Kein Zugriff auf diese Rechnung")
    rechnung.zahlungsstatus = "bezahlt"
    session.add(Aktionslog(
        mail_id=rechnung.mail_id,
        ereignis="rechnungsstatus_geaendert",
        ausgeloest_von=request.state.benutzer["name"],
        detail=f"Rechnung {rechnung.rechnungsnummer or rechnung.id}: als bezahlt markiert",
    ))
    await session.commit()
    return {"status": "ok"}


@app.get("/faq")
async def liste_faq(session: AsyncSession = Depends(get_session)):
    result = await session.execute(select(FaqEintrag).order_by(
        FaqEintrag.produkt_id, FaqEintrag.sortierung, FaqEintrag.id
    ))
    return result.scalars().all()


@app.get("/wissensbasis")
async def wissensbasis_laden(session: AsyncSession = Depends(get_session)):
    familien = (await session.execute(
        select(Produktfamilie).order_by(Produktfamilie.name)
    )).scalars().all()
    produkte = (await session.execute(
        select(Produkt).order_by(Produkt.name)
    )).scalars().all()
    eintraege = (await session.execute(
        select(Wissenseintrag).order_by(Wissenseintrag.wissensart, Wissenseintrag.titel)
    )).scalars().all()
    return {"familien": familien, "produkte": produkte, "eintraege": eintraege}


async def _familie_holen_oder_anlegen(session, name: str | None):
    name = (name or "").strip()
    if not name:
        return None
    familie = (await session.execute(
        select(Produktfamilie).where(func.lower(Produktfamilie.name) == name.lower())
    )).scalar_one_or_none()
    if familie is None:
        familie = Produktfamilie(name=name, aktiv=True)
        session.add(familie)
        await session.flush()
    return familie


@app.post("/produkte")
async def produkt_anlegen(aenderung: ProduktAenderung, session: AsyncSession = Depends(get_session)):
    familie = await _familie_holen_oder_anlegen(session, aenderung.familie)
    produkt = Produkt(
        produktfamilie_id=familie.id if familie else None,
        name=aenderung.name.strip(), artikelnummer=(aenderung.artikelnummer or "").strip() or None,
        aliases=[a.strip() for a in aenderung.aliases if a.strip()],
        website_url=(aenderung.website_url or "").strip() or None, aktiv=aenderung.aktiv,
    )
    if not produkt.name:
        raise HTTPException(status_code=422, detail="Produktname fehlt")
    session.add(produkt)
    await session.commit()
    await session.refresh(produkt)
    return produkt


@app.post("/produkte/shop-import")
async def produkte_aus_shop_importieren(session: AsyncSession = Depends(get_session)):
    try:
        katalog = await asyncio.to_thread(shop_katalog_laden)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Produktbestand konnte nicht aus dem Shop gelesen werden: {exc}",
        ) from exc
    return await shop_katalog_speichern(session, katalog)


@app.put("/produkte/{produkt_id}")
async def produkt_aktualisieren(
    produkt_id: int, aenderung: ProduktAenderung, session: AsyncSession = Depends(get_session)
):
    produkt = await session.get(Produkt, produkt_id)
    if produkt is None:
        raise HTTPException(status_code=404, detail="Produkt nicht gefunden")
    if not aenderung.name.strip():
        raise HTTPException(status_code=422, detail="Produktname fehlt")
    familie = await _familie_holen_oder_anlegen(session, aenderung.familie)
    produkt.produktfamilie_id = familie.id if familie else None
    produkt.name = aenderung.name.strip()
    produkt.artikelnummer = (aenderung.artikelnummer or "").strip() or None
    produkt.aliases = [a.strip() for a in aenderung.aliases if a.strip()]
    produkt.website_url = (aenderung.website_url or "").strip() or None
    produkt.aktiv = aenderung.aktiv
    await session.commit()
    return produkt


def _wissen_validieren(aenderung: WissenAenderung):
    if aenderung.wissensart not in WISSENSARTEN:
        raise HTTPException(status_code=422, detail="Unbekannte Wissensart")
    if aenderung.status not in WISSENSSTATUS:
        raise HTTPException(status_code=422, detail="Unbekannter Wissensstatus")
    if not aenderung.titel.strip() or not aenderung.inhalt.strip():
        raise HTTPException(status_code=422, detail="Titel und Inhalt sind erforderlich")


async def _wissen_daten(session, aenderung: WissenAenderung) -> dict:
    """Normalisiert den Geltungsbereich, damit widersprüchliche Zuordnungen
    nicht unbemerkt in der Wissensbasis landen."""
    _wissen_validieren(aenderung)
    daten = aenderung.model_dump()
    if aenderung.wissensart in {"allgemein", "ablauf"}:
        daten["produkt_id"] = None
        daten["produktfamilie_id"] = None
    elif aenderung.wissensart == "produktfamilie":
        if not aenderung.produktfamilie_id or not await session.get(
            Produktfamilie, aenderung.produktfamilie_id
        ):
            raise HTTPException(status_code=422, detail="Produktfamilie fehlt")
        daten["produkt_id"] = None
    elif aenderung.wissensart == "produkt":
        if not aenderung.produkt_id or not await session.get(Produkt, aenderung.produkt_id):
            raise HTTPException(status_code=422, detail="Produkt fehlt")
        daten["produktfamilie_id"] = None
    return daten


@app.post("/wissen")
async def wissen_anlegen(aenderung: WissenAenderung, session: AsyncSession = Depends(get_session)):
    eintrag = Wissenseintrag(**await _wissen_daten(session, aenderung))
    session.add(eintrag)
    await session.commit()
    await session.refresh(eintrag)
    return eintrag


@app.put("/wissen/{eintrag_id}")
async def wissen_aktualisieren(
    eintrag_id: int, aenderung: WissenAenderung, session: AsyncSession = Depends(get_session)
):
    daten = await _wissen_daten(session, aenderung)
    eintrag = await session.get(Wissenseintrag, eintrag_id)
    if eintrag is None:
        raise HTTPException(status_code=404, detail="Wissenseintrag nicht gefunden")
    for name, wert in daten.items():
        setattr(eintrag, name, wert)
    await session.commit()
    return eintrag


def _faq_validieren(aenderung: FaqAenderung):
    if aenderung.status not in FAQ_STATUS:
        raise HTTPException(status_code=422, detail="Unbekannter FAQ-Status")
    if not aenderung.kategorie.strip() or not aenderung.frage.strip() or not aenderung.antwort.strip():
        raise HTTPException(status_code=422, detail="Kategorie, Frage und Antwort sind erforderlich")


async def _faq_daten(session, aenderung: FaqAenderung) -> dict:
    _faq_validieren(aenderung)
    if aenderung.produkt_id and not await session.get(Produkt, aenderung.produkt_id):
        raise HTTPException(status_code=422, detail="Produkt nicht gefunden")
    daten = aenderung.model_dump()
    auswahl = daten.pop("include_in_faq")
    if auswahl is not None:
        daten["status"] = "freigegeben" if auswahl else "entwurf"
    daten["aktiv"] = daten["status"] == "freigegeben"
    return daten


@app.post("/faq")
async def faq_anlegen(aenderung: FaqAenderung, session: AsyncSession = Depends(get_session)):
    eintrag = FaqEintrag(**await _faq_daten(session, aenderung))
    session.add(eintrag)
    await session.commit()
    await session.refresh(eintrag)
    return eintrag


@app.put("/faq-rubriken")
async def faq_rubrik_umbenennen(
    aenderung: FaqRubrikAenderung, session: AsyncSession = Depends(get_session)
):
    alte_kategorie = aenderung.alte_kategorie.strip()
    neue_kategorie = aenderung.neue_kategorie.strip()
    if not alte_kategorie or not neue_kategorie:
        raise HTTPException(status_code=422, detail="Alter und neuer Rubrikname sind erforderlich")
    if aenderung.produkt_id is not None and not await session.get(Produkt, aenderung.produkt_id):
        raise HTTPException(status_code=422, detail="Produkt nicht gefunden")

    produkt_bedingung = (
        FaqEintrag.produkt_id == aenderung.produkt_id
        if aenderung.produkt_id is not None
        else FaqEintrag.produkt_id.is_(None)
    )
    ergebnis = await session.execute(
        update(FaqEintrag)
        .where(produkt_bedingung, FaqEintrag.kategorie == alte_kategorie)
        .values(kategorie=neue_kategorie)
    )
    if not ergebnis.rowcount:
        raise HTTPException(status_code=404, detail="FAQ-Rubrik nicht gefunden")
    await session.commit()
    return {"kategorie": neue_kategorie, "aktualisiert": ergebnis.rowcount}


@app.put("/faq/{faq_id}")
async def faq_aktualisieren(
    faq_id: int, aenderung: FaqAenderung, session: AsyncSession = Depends(get_session)
):
    daten = await _faq_daten(session, aenderung)
    eintrag = await session.get(FaqEintrag, faq_id)
    if eintrag is None:
        raise HTTPException(status_code=404, detail="FAQ-Eintrag nicht gefunden")
    for name, wert in daten.items():
        setattr(eintrag, name, wert)
    await session.commit()
    return eintrag


@app.delete("/faq/{faq_id}", status_code=204)
async def faq_loeschen(faq_id: int, session: AsyncSession = Depends(get_session)):
    # Protected by anmeldung_erfordern, like FAQ creation and editing.
    eintrag = await session.get(FaqEintrag, faq_id)
    if eintrag is None:
        raise HTTPException(status_code=404, detail="FAQ-Eintrag nicht gefunden")
    await session.delete(eintrag)
    await session.commit()
    return Response(status_code=204)


@app.patch("/faq/{faq_id}/auswahl")
async def faq_auswahl(
    faq_id: int, aenderung: FaqAuswahl, session: AsyncSession = Depends(get_session)
):
    eintrag = await session.get(FaqEintrag, faq_id)
    if eintrag is None:
        raise HTTPException(status_code=404, detail="FAQ-Eintrag nicht gefunden")
    eintrag.aktiv = aenderung.include_in_faq
    eintrag.status = "freigegeben" if aenderung.include_in_faq else "entwurf"
    await session.commit()
    return eintrag


@app.patch("/faq/{faq_id}/google-product-qa")
async def faq_google_auswahl(
    faq_id: int, aenderung: FaqGoogleAuswahl, session: AsyncSession = Depends(get_session)
):
    eintrag = await session.get(FaqEintrag, faq_id)
    if eintrag is None:
        raise HTTPException(status_code=404, detail="FAQ-Eintrag nicht gefunden")
    eintrag.include_in_google_product_qa = aenderung.include_in_google_product_qa
    await session.commit()
    return eintrag


@app.get("/produkte/{produkt_id}/faq-export")
async def faq_export(produkt_id: int, session: AsyncSession = Depends(get_session)):
    produkt = await session.get(Produkt, produkt_id)
    if produkt is None:
        raise HTTPException(status_code=404, detail="Produkt nicht gefunden")
    faq = (await session.execute(select(FaqEintrag).where(
        FaqEintrag.produkt_id == produkt_id,
        FaqEintrag.aktiv.is_(True),
        FaqEintrag.status == "freigegeben",
    ))).scalars().all()
    entwuerfe = sum(eintrag.status == "entwurf" for eintrag in faq)
    return {
        "produkt": produkt.name,
        "html": faq_als_jtl_html(produkt, faq),
        "anzahl": len(faq),
        "entwuerfe": entwuerfe,
    }


@app.get("/wissensvorschlaege")
async def wissensvorschlaege_laden(
    request: Request, session: AsyncSession = Depends(get_session)
):
    verweigert = await verweigerte_klassifikationen(session, request.state.benutzer)
    if "*" in verweigert:
        return []
    abfrage = select(WissensVorschlag).join(
        Mail, WissensVorschlag.quelle_mail_id == Mail.id
    ).where(
        WissensVorschlag.status == "offen"
    ).order_by(WissensVorschlag.erstellt_am.desc())
    if verweigert:
        abfrage = abfrage.where(or_(
            Mail.klassifikation_id.is_(None),
            ~Mail.klassifikation_id.in_(verweigert),
        ))
    zustand = mailzugriffsfilter(request.state.benutzer)
    if zustand is not None:
        abfrage = abfrage.where(zustand)
    return (await session.execute(abfrage)).scalars().all()


@app.post("/wissensvorschlaege/{vorschlag_id}/uebernehmen")
async def wissensvorschlag_uebernehmen(
    vorschlag_id: int, aenderung: VorschlagUebernahme,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    vorschlag = await session.get(WissensVorschlag, vorschlag_id)
    if vorschlag is None:
        raise HTTPException(status_code=404, detail="Vorschlag nicht gefunden")
    await _mailzugriff_erfordern(
        session, request, await session.get(Mail, vorschlag.quelle_mail_id)
    )
    if vorschlag.status != "offen":
        raise HTTPException(status_code=409, detail="Vorschlag wurde bereits bearbeitet")
    if aenderung.ziel not in {"wissen", "faq"}:
        raise HTTPException(status_code=422, detail="Unbekanntes Vorschlagsziel")
    if not aenderung.titel.strip() or not aenderung.inhalt.strip():
        raise HTTPException(status_code=422, detail="Titel und Inhalt sind erforderlich")
    if aenderung.ziel == "faq":
        if not aenderung.kategorie.strip():
            raise HTTPException(status_code=422, detail="FAQ-Kategorie fehlt")
        if aenderung.produkt_id and not await session.get(Produkt, aenderung.produkt_id):
            raise HTTPException(status_code=422, detail="Produkt nicht gefunden")
        session.add(FaqEintrag(
            produkt_id=aenderung.produkt_id, kategorie=aenderung.kategorie.strip(),
            frage=aenderung.titel.strip(), antwort=aenderung.inhalt.strip(),
            quelle=f"Kundenmail #{vorschlag.quelle_mail_id}", status="entwurf", aktiv=False,
        ))
    else:
        if aenderung.wissensart not in WISSENSARTEN:
            raise HTTPException(status_code=422, detail="Unbekannte Wissensart")
        produkt = await session.get(Produkt, aenderung.produkt_id) if aenderung.produkt_id else None
        produkt_id = produkt.id if produkt and aenderung.wissensart == "produkt" else None
        familie_id = (
            produkt.produktfamilie_id
            if produkt and aenderung.wissensart == "produktfamilie"
            else None
        )
        session.add(Wissenseintrag(
            wissensart=aenderung.wissensart,
            produkt_id=produkt_id,
            produktfamilie_id=familie_id,
            titel=aenderung.titel.strip(), inhalt=aenderung.inhalt.strip(),
            quelle=f"Kundenmail #{vorschlag.quelle_mail_id}", status="entwurf",
        ))
    vorschlag.status = "uebernommen"
    await session.commit()
    return {"status": "uebernommen"}


@app.post("/wissensvorschlaege/{vorschlag_id}/verwerfen")
async def wissensvorschlag_verwerfen(
    vorschlag_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    vorschlag = await session.get(WissensVorschlag, vorschlag_id)
    if vorschlag is None:
        raise HTTPException(status_code=404, detail="Vorschlag nicht gefunden")
    await _mailzugriff_erfordern(
        session, request, await session.get(Mail, vorschlag.quelle_mail_id)
    )
    vorschlag.status = "verworfen"
    await session.commit()
    return {"status": "verworfen"}


@app.get("/faq/vorschlaege")
async def liste_faq_vorschlaege(
    request: Request, session: AsyncSession = Depends(get_session)
):
    verweigert = await verweigerte_klassifikationen(session, request.state.benutzer)
    if "*" in verweigert:
        return []
    abfrage = select(FaqVorschlag).join(
        Mail, FaqVorschlag.quelle_mail_id == Mail.id
    ).where(FaqVorschlag.status == "offen")
    if verweigert:
        abfrage = abfrage.where(or_(
            Mail.klassifikation_id.is_(None),
            ~Mail.klassifikation_id.in_(verweigert),
        ))
    zustand = mailzugriffsfilter(request.state.benutzer)
    if zustand is not None:
        abfrage = abfrage.where(zustand)
    result = await session.execute(abfrage)
    return result.scalars().all()


@app.post("/faq/vorschlaege/{vorschlag_id}/uebernehmen")
async def faq_vorschlag_uebernehmen(
    vorschlag_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    vorschlag = await session.get(FaqVorschlag, vorschlag_id)
    if vorschlag is None:
        raise HTTPException(status_code=404, detail="Vorschlag nicht gefunden")
    await _mailzugriff_erfordern(
        session, request, await session.get(Mail, vorschlag.quelle_mail_id)
    )
    eintrag = FaqEintrag(
        kategorie=vorschlag.kategorie,
        frage=vorschlag.frage,
        antwort=vorschlag.entwurf_antwort,
    )
    vorschlag.status = "uebernommen"
    session.add(eintrag)
    await session.commit()
    return {"status": "uebernommen"}


@app.post("/faq/vorschlaege/{vorschlag_id}/verwerfen")
async def faq_vorschlag_verwerfen(
    vorschlag_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    vorschlag = await session.get(FaqVorschlag, vorschlag_id)
    if vorschlag is None:
        raise HTTPException(status_code=404, detail="Vorschlag nicht gefunden")
    await _mailzugriff_erfordern(
        session, request, await session.get(Mail, vorschlag.quelle_mail_id)
    )
    vorschlag.status = "verworfen"
    await session.commit()
    return {"status": "verworfen"}


@app.get("/entwuerfe")
async def liste_entwuerfe(
    request: Request,
    session: AsyncSession = Depends(get_session),
    alle: bool = False,
):
    benutzer = request.state.benutzer
    verweigert = await verweigerte_klassifikationen(session, request.state.benutzer)
    if "*" in verweigert:
        return []
    abfrage = (select(Entwurf, EntwurfPrueffassung, _anzahl_antwortblockierungen(
        Entwurf.mail_id, Entwurf.id).scalar_subquery())
        .join(Mail, Entwurf.mail_id == Mail.id)
        .outerjoin(EntwurfPrueffassung, EntwurfPrueffassung.id == _neueste_prueffassung_id(Entwurf.id).scalar_subquery())
        .where(Entwurf.status == "wartet", _sichtbarer_maileingang()))
    if verweigert:
        abfrage = abfrage.where(or_(
            Mail.klassifikation_id.is_(None),
            ~Mail.klassifikation_id.in_(verweigert),
        ))
    zustand = zustaendigkeitsfilter(benutzer, alle=alle)
    if zustand is not None:
        abfrage = abfrage.where(zustand)
    result = await session.execute(abfrage)
    return [
        {**{spalte.name: getattr(entwurf, spalte.name) for spalte in Entwurf.__table__.columns},
         "arbeitsfassung": fassung.text if fassung else None,
         "pruefprobleme": (fassung.probleme or []) if fassung else [],
         "naechster_versuch_ohne_pruefung": blockierungen >= 2}
        for entwurf, fassung, blockierungen in result.all()
    ]


@app.post("/mails/{mail_id}/antwortentwurf")
async def mail_antwortentwurf_erzeugen(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    mail = await session.get(Mail, mail_id)
    await _mailzugriff_erfordern(session, request, mail)

    if not await ist_kundenservice_mail(session, mail):
        raise HTTPException(
            status_code=422,
            detail="KI-Antwortvorschläge sind nur für Kundendienst-Mails vorgesehen",
        )

    try:
        entwurf, erzeugt = await antwortentwurf_speichern(session, mail)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Antwortvorschlag konnte nicht erzeugt werden: {exc}",
        ) from exc

    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis="antwortvorschlag_erstellt",
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            f"Entwurf #{entwurf.id} manuell angefordert"
            if erzeugt else f"Vorhandenen Entwurf #{entwurf.id} aufgerufen"
        ),
    ))
    await session.commit()
    return {
        "status": "erzeugt" if erzeugt else "vorhanden",
        "entwurf_id": entwurf.id,
    }


@app.post("/mails/{mail_id}/antwort")
async def mail_antwort_beginnen(
    mail_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Öffnet für jede sichtbare Mail einen leeren Entwurf ohne KI-Aufruf."""
    mail = await session.get(Mail, mail_id)
    await _mailzugriff_erfordern(session, request, mail)

    entwurf, erzeugt = await manuellen_antwortentwurf_speichern(session, mail)
    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis="antwortentwurf_erstellt",
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            f"Leeren Entwurf #{entwurf.id} geöffnet"
            if erzeugt else f"Vorhandenen Entwurf #{entwurf.id} aufgerufen"
        ),
    ))
    await session.commit()
    return {
        "status": "erzeugt" if erzeugt else "vorhanden",
        "entwurf_id": entwurf.id,
    }


@app.post("/entwuerfe/{entwurf_id}/freigeben")
async def entwurf_freigeben(
    entwurf_id: int,
    freigabe: EntwurfFreigabe,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    return await _entwurf_freigeben(
        entwurf_id, freigabe, request, session, []
    )


@app.post("/entwuerfe/{entwurf_id}/freigeben-mit-anhaengen")
async def entwurf_mit_anhaengen_freigeben(
    entwurf_id: int,
    request: Request,
    finaler_text: str = Form(...),
    anhaenge: list[UploadFile] | None = File(default=None),
    session: AsyncSession = Depends(get_session),
    ohne_weitere_pruefung: Annotated[bool, Form()] = False,
):
    versand_anhaenge = await _antwortanhaenge_einlesen(anhaenge or [])
    return await _entwurf_freigeben(
        entwurf_id,
        EntwurfFreigabe(finaler_text=finaler_text, ohne_weitere_pruefung=ohne_weitere_pruefung),
        request,
        session,
        versand_anhaenge,
    )


async def _entwurf_freigeben(
    entwurf_id: int,
    freigabe: EntwurfFreigabe,
    request: Request,
    session: AsyncSession,
    versand_anhaenge: list[dict],
):
    entwurf = (await session.execute(
        select(Entwurf)
        .where(Entwurf.id == entwurf_id)
        .with_for_update()
    )).scalar_one_or_none()
    if entwurf is None:
        raise HTTPException(status_code=404, detail="Entwurf nicht gefunden")
    mail = await session.get(Mail, entwurf.mail_id)
    await _mailzugriff_erfordern(session, request, mail)
    if entwurf.status == "versendet":
        try:
            empfaenger = antwortadresse(mail)
        except RuntimeError:
            empfaenger = mail.absender_adresse
        return {
            "status": "bereits_versendet",
            "empfaenger": empfaenger,
        }

    if entwurf.status != "wartet":
        raise HTTPException(status_code=409, detail="Entwurf ist nicht mehr offen")

    finaler_text = freigabe.finaler_text.strip()
    if not finaler_text:
        raise HTTPException(status_code=422, detail="Die Antwort ist leer")
    prueffassung = EntwurfPrueffassung(entwurf_id=entwurf_id, text=finaler_text)
    session.add(prueffassung)
    await session.flush()
    await session.commit()  # Der Text übersteht Abbruch oder Navigation während der Prüfung.

    entwurf = await session.get(Entwurf, entwurf_id, populate_existing=True, with_for_update=True)
    if entwurf is None or entwurf.status != "wartet":
        raise HTTPException(status_code=409, detail="Entwurf wurde inzwischen abgeschlossen")
    if await session.scalar(_neueste_prueffassung_id(entwurf_id)) != prueffassung.id:
        raise HTTPException(status_code=409, detail="Es liegt bereits eine neuere Fassung zur Freigabe vor")
    mail = await session.get(Mail, entwurf.mail_id, populate_existing=True)
    await _mailzugriff_erfordern(session, request, mail)
    try:
        await uebersetzung_fuer_mail_sicherstellen(mail)
        await session.flush()
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Originalsprache konnte nicht sicher bestimmt werden: {exc}",
        ) from exc
    kundenservice = await ist_kundenservice_mail(session, mail)
    bisherige_blockierungen = 0
    pruefung_uebersprungen = False

    if kundenservice:
        bisherige_blockierungen = await session.scalar(_anzahl_antwortblockierungen(mail.id, entwurf.id))
        if bisherige_blockierungen >= 2 and not freigabe.ohne_weitere_pruefung:
            return {
                "status": "pruefung_noetig",
                "probleme": [],
                "blockierungen": bisherige_blockierungen,
                "naechster_versuch_ohne_pruefung": True,
            }
        pruefung_uebersprungen = bisherige_blockierungen >= 2 and freigabe.ohne_weitere_pruefung

    if kundenservice and not pruefung_uebersprungen:
        _produkt, _wissen, faq = await relevante_wissensbasis(session, mail)
        try:
            pruefung = await antwort_vor_versand_pruefen(
                mail, finaler_text, faq, _wissen
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"KI-Prüfung konnte nicht durchgeführt werden: {exc}",
            ) from exc

        if not pruefung["freigabefaehig"]:
            neue_anzahl = bisherige_blockierungen + 1
            log = Aktionslog(
                mail_id=mail.id,
                ereignis="antwort_pruefung_noetig",
                ausgeloest_von=request.state.benutzer["name"],
                detail=(
                    f"Entwurf #{entwurf.id}: geprüft durch "
                    f"{request.state.benutzer['name']}; "
                    + (
                        "; ".join(pruefung["probleme"])
                        or "Antwort noch nicht freigabefähig"
                    )
                ),
            )
            session.add(log)
            await session.flush()
            prueffassung.aktionslog_id = log.id
            prueffassung.probleme = pruefung["probleme"]
            await session.commit()
            return {
                "status": "pruefung_noetig",
                "probleme": pruefung["probleme"],
                "blockierungen": neue_anzahl,
                "naechster_versuch_ohne_pruefung": neue_anzahl >= 2,
            }
    elif kundenservice:
        session.add(Aktionslog(
            mail_id=mail.id,
            ereignis="antwort_pruefung_uebersprungen",
            ausgeloest_von=request.state.benutzer["name"],
            detail=(
                "Nach zwei KI-Blockierungen auf ausdrücklichen dritten "
                f"Freigabeversuch durch {request.state.benutzer['name']} verzichtet"
            ),
        ))

    versand_text = finaler_text
    if not ist_deutsche_sprache(mail.originalsprache):
        try:
            versand_text = await antwort_in_originalsprache_uebersetzen(
                finaler_text, mail.originalsprache
            )
        except Exception as exc:
            session.add(Aktionslog(
                mail_id=mail.id,
                ereignis="antwort_uebersetzung_fehlgeschlagen",
                ausgeloest_von=request.state.benutzer["name"],
                detail=(
                    f"Entwurf #{entwurf.id}: Übersetzung in "
                    f"{mail.originalsprache} fehlgeschlagen: {exc}"
                ),
            ))
            await session.commit()
            raise HTTPException(
                status_code=502,
                detail=f"Antwort konnte nicht in {mail.originalsprache} übersetzt werden: {exc}",
            ) from exc

    try:
        versandergebnis = await antwort_senden(
            mail, versand_text, request.state.benutzer, versand_anhaenge
        )
    except Exception as exc:
        try:
            ziel_fuer_log = antwortadresse(mail)
        except RuntimeError:
            ziel_fuer_log = mail.absender_adresse
        session.add(Aktionslog(
            mail_id=mail.id,
            ereignis="antwort_versand_fehlgeschlagen",
            ausgeloest_von=request.state.benutzer["name"],
            detail=(
                f"Freigabe durch {request.state.benutzer['name']}; "
                f"Versand an {ziel_fuer_log}: {exc}"
            ),
        ))
        await session.commit()
        raise HTTPException(
            status_code=502,
            detail=f"Antwortversand fehlgeschlagen: {exc}",
        ) from exc

    entwurf.text_final = antwort_mit_signatur(
        versand_text, request.state.benutzer
    )
    entwurf.text_final_deutsch = antwort_mit_signatur(
        finaler_text, request.state.benutzer
    )
    entwurf.status = "versendet"
    entwurf.versendet_am = datetime.now(timezone.utc)
    # Die versendete Fassung ist bereits gespeichert. Nur im Aktionslog
    # belegte Ablehnungen als zusätzliche Textfassungen aufbewahren.
    await session.execute(delete(EntwurfPrueffassung).where(
        EntwurfPrueffassung.entwurf_id == entwurf_id,
        EntwurfPrueffassung.aktionslog_id.is_(None),
    ))
    # Eine erfolgreich versendete Antwort schließt die Bearbeitung in Krautl ab.
    # Das Ausblenden geschieht unabhängig davon, ob die anschließende IMAP-Aktion
    # erfolgreich ist: Der Versand selbst darf nicht durch einen Verschiebefehler
    # wieder als offen erscheinen.
    mail.im_krautl_posteingang = False
    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis="antwort_versendet",
        ausgeloest_von=request.state.benutzer["name"],
        detail=(
            f"Durch {request.state.benutzer['name']} "
            + (
                "ohne weitere KI-Prüfung "
                if pruefung_uebersprungen
                else "nach KI-Prüfung "
                if kundenservice
                else "ohne inhaltliche KI-Prüfung "
            )
            + f"an den Mailserver für {versandergebnis['empfaenger']} übergeben; "
            + (
                f"Antwort unmittelbar zuvor in {mail.originalsprache} übersetzt; "
                if not ist_deutsche_sprache(mail.originalsprache)
                else ""
            )
            + (
                f"Anhänge ({len(versand_anhaenge)}): "
                + ", ".join(
                    anhang["dateiname"] for anhang in versand_anhaenge
                )
                + "; "
                if versand_anhaenge
                else ""
            )
            + f"Message-ID {versandergebnis['message_id']}"
        ),
    ))
    if versandergebnis.get("eml"):
        session.add(Versandkopie(
            entwurf_id=entwurf.id, message_id=versandergebnis["message_id"],
            absender=versandergebnis["absender"], empfaenger=versandergebnis["empfaenger"],
            betreff=versandergebnis["betreff"], gesendet_von=request.state.benutzer["name"],
            anhaenge=[a["dateiname"] for a in versand_anhaenge], eml=versandergebnis["eml"],
        ))
    # Nach erfolgreichem SMTP keine Antwort verlieren, wenn die spätere
    # Wissensprüfung oder IMAP-Ablage scheitert. Der Hintergrundjob legt nur ab.
    await session.commit()
    if kundenservice:
        try:
            vorschlag = await wissenszuwachs_nach_antwort_pruefen(
                session, mail, entwurf, finaler_text
            )
            if vorschlag is not None:
                session.add(Aktionslog(
                    mail_id=mail.id,
                    ereignis="wissensvorschlag_erstellt",
                    ausgeloest_von=request.state.benutzer["name"],
                    detail=(
                        f"Nach Antwortfreigabe Vorschlag #{vorschlag.id} "
                        f"für {vorschlag.ziel} erstellt"
                    ),
                ))
        except Exception as exc:
            # Der Versand ist zu diesem Zeitpunkt bereits erfolgt. Eine optionale
            # Wissensprüfung darf ihn weder zurücknehmen noch als Fehler darstellen.
            session.add(Aktionslog(
                mail_id=mail.id,
                ereignis="wissenspruefung_fehlgeschlagen",
                ausgeloest_von=request.state.benutzer["name"],
                detail=f"Antwort wurde versendet; Wissensprüfung nicht möglich: {exc}",
            ))
    await session.commit()

    # Bei Mailarten mit Bestätigung ist die versendete Antwort zugleich die
    # Bestätigung. Dadurch wird die nächste Aufgabe (meist MAIL_VERSCHIEBEN)
    # freigegeben und ausgeführt. Ohne offene Bestätigungsaufgabe bleibt die Mail
    # trotzdem wie oben festgelegt aus dem Krautl-Posteingang ausgeblendet.
    abschlussstatus = None
    try:
        abschluss = await bestaetigung_erfassen(
            mail.id, request.state.benutzer["name"]
        )
        abschlussstatus = abschluss.get("status")
    except Exception:
        # Die Mail wurde unwiderruflich versendet. Ein nachgelagerter Fehler darf
        # deshalb nicht fälschlich einen Versandfehler an die Oberfläche melden.
        logger.exception(
            "Nachbearbeitung nach Antwortversand fehlgeschlagen für Mail %s",
            mail.id,
        )
    return {
        "status": "versendet",
        "empfaenger": versandergebnis["empfaenger"],
        "message_id": versandergebnis["message_id"],
        "pruefung_uebersprungen": pruefung_uebersprungen,
        "ki_pruefung": kundenservice,
        "versandsprache": mail.originalsprache,
        "abschlussstatus": abschlussstatus,
        "anhaenge": [
            anhang["dateiname"] for anhang in versand_anhaenge
        ],
    }


@app.post("/entwuerfe/{entwurf_id}/verwerfen")
async def entwurf_verwerfen(
    entwurf_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    entwurf = await session.get(Entwurf, entwurf_id, with_for_update=True)
    if entwurf is None:
        raise HTTPException(status_code=404, detail="Entwurf nicht gefunden")
    mail = await session.get(Mail, entwurf.mail_id)
    await _mailzugriff_erfordern(session, request, mail)
    if entwurf.status != "wartet":
        raise HTTPException(status_code=409, detail="Entwurf ist nicht mehr offen")
    entwurf.status = "verworfen"
    session.add(Aktionslog(
        mail_id=mail.id,
        ereignis="antwortvorschlag_verworfen",
        ausgeloest_von=request.state.benutzer["name"],
        detail=f"Entwurf #{entwurf.id} verworfen",
    ))
    await session.commit()
    return {"status": "verworfen"}
