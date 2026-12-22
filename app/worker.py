"""Mail-Abruf und Klassifizierung für den separaten Worker-Container."""
import asyncio
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import func, select

from .agent import klassifiziere
from .aufgaben import aufgaben_fuer_mail_anlegen, wartende_aufgaben_ausfuehren
from .berechtigungen import standard_zustaendigkeit
from .db import SessionLocal
from .imap_client import PostfachConfig, lade_postfaecher, neue_mails_abrufen
from .mail_parser import parse_eml
from .models import Aktionslog, Klassifikation, Korrektur, Mail, Postfach
from .uebersetzungen import mail_ins_deutsche_uebersetzen

logger = logging.getLogger("krautl.worker")

MAX_BEISPIELE = 20
TRANSKRIPT_AUSGESCHLOSSENE_KLASSIFIKATIONEN = {
    "AUDIO_ANRUFBEANTWORTER",
    "INTERN_AUFGABEN",
}


def klassifizierungsdaten_fuer_transkript(
    mail: dict, katalog: list[dict]
) -> tuple[dict, list[dict]]:
    """Entfernt nur Schleifenmerkmale, nicht den eigentlichen Transkripttext."""
    if not mail.get("krautl_generiert"):
        return mail, katalog
    klassifizierungs_mail = {
        **mail,
        # Das Originalaudio bleibt an der sichtbaren Mail erhalten, darf aber
        # nicht erneut die Klasse AUDIO_ANRUFBEANTWORTER auslösen.
        "anhang_dateinamen": [],
    }
    klassifizierungs_katalog = [
        eintrag for eintrag in katalog
        if eintrag.get("klassifikation_id")
        not in TRANSKRIPT_AUSGESCHLOSSENE_KLASSIFIKATIONEN
    ]
    return klassifizierungs_mail, klassifizierungs_katalog


async def _postfach_holen_oder_anlegen(session, config: PostfachConfig) -> Postfach:
    result = await session.execute(select(Postfach).where(Postfach.adresse == config.user))
    postfach = result.scalar_one_or_none()
    if postfach is None:
        postfach = Postfach(adresse=config.user, funktion=config.funktion, imap_host=config.host)
        session.add(postfach)
        await session.flush()
    return postfach


async def _katalog_laden(session) -> list[dict]:
    result = await session.execute(select(Klassifikation))
    return [
        {
            "klassifikation_id": k.klassifikation_id,
            "hauptkategorie": k.hauptkategorie,
            "unterkategorie": k.unterkategorie,
            "beschreibung": k.beschreibung,
            "standard_prio": k.standard_prio,
        }
        for k in result.scalars().all()
    ]


async def _beispiele_laden(session) -> list[dict]:
    result = await session.execute(
        select(Korrektur, Mail)
        .join(Mail, Korrektur.mail_id == Mail.id)
        .order_by(Korrektur.erstellt_am.desc())
        .limit(MAX_BEISPIELE)
    )
    return [
        {
            "betreff": mail.betreff,
            "absender_adresse": mail.absender_adresse,
            "text_auszug": mail.text_auszug,
            "korrekte_klassifikation_id": korrektur.neue_klassifikation_id,
        }
        for korrektur, mail in result.all()
    ]


async def _mail_existiert(session, message_id: str) -> bool:
    result = await session.execute(select(Mail.id).where(Mail.message_id == message_id))
    return result.scalar_one_or_none() is not None


async def postfach_abrufen_und_klassifizieren(
    config: PostfachConfig,
    fortschritt: Callable[[str], Awaitable[None]] | None = None,
) -> int:
    """Ruft neue Mails eines Postfachs ab, klassifiziert und speichert sie.
    Legt den geordneten Aufgabenplan der Klassifikation an. Blockierende
    Bestätigungen werden später über die Oberfläche erledigt."""
    # IMAP und die KI verwenden synchrone Bibliotheken. Sie dürfen deshalb
    # nicht direkt im FastAPI-Ereignisloop laufen, sonst friert während eines
    # größeren Mail-Rückstaus auch die Weboberfläche ein.
    # Nicht der Gelesen-Status entscheidet, sondern die fortlaufende IMAP-UID.
    # So gehen Mails nicht verloren, wenn ein Mailprogramm oder eine
    # serverseitige Regel sie vor Krautls nächstem Minutenabruf als gelesen
    # markiert.
    async with SessionLocal() as session:
        vorhandenes_postfach = (await session.execute(
            select(Postfach).where(Postfach.adresse == config.user)
        )).scalar_one_or_none()
        letzte_uid = None
        if vorhandenes_postfach is not None:
            letzte_uid = (await session.execute(
                select(func.max(Mail.imap_uid)).where(
                    Mail.postfach_id == vorhandenes_postfach.id
                )
            )).scalar_one_or_none()

    rohmails = await asyncio.to_thread(neue_mails_abrufen, config, "INBOX", letzte_uid)
    if fortschritt:
        await fortschritt(f"{config.funktion}: Postfach abgerufen")
    if not rohmails:
        return 0

    gespeichert = 0
    neue_mail_ids = []
    async with SessionLocal() as session:
        postfach = await _postfach_holen_oder_anlegen(session, config)
        katalog = await _katalog_laden(session)
        if not katalog:
            logger.warning(
                "Klassifikationskatalog ist leer — neue Mails aus %s werden "
                "ohne Klassifikation gespeichert (siehe README: Import-Skript).",
                config.funktion,
            )
        gueltige_ids = {k["klassifikation_id"] for k in katalog}
        beispiele = await _beispiele_laden(session)

        for position, roh in enumerate(rohmails, start=1):
            if fortschritt:
                await fortschritt(
                    f"{config.funktion}: Mail {position} von {len(rohmails)} wird verarbeitet"
                )
            geparst = parse_eml(roh["eml"])
            if await _mail_existiert(session, geparst["message_id"]):
                continue

            klass: dict = {}
            gueltige_ids_fuer_mail = gueltige_ids
            if katalog:
                klassifizierungs_mail, klassifizierungs_katalog = (
                    klassifizierungsdaten_fuer_transkript(geparst, katalog)
                )
                gueltige_ids_fuer_mail = {
                    eintrag["klassifikation_id"]
                    for eintrag in klassifizierungs_katalog
                }
                if klassifizierungs_katalog:
                    try:
                        klass = await asyncio.to_thread(
                            klassifiziere,
                            klassifizierungs_mail,
                            klassifizierungs_katalog,
                            beispiele,
                        )
                    except Exception:
                        logger.exception(
                            "Klassifizierung fehlgeschlagen für %s",
                            geparst["message_id"],
                        )

            klassifikation_id = klass.get("klassifikation_id")
            if klassifikation_id not in gueltige_ids_fuer_mail:
                if klassifikation_id is not None:
                    logger.warning(
                        "Agent lieferte für diese Mail unzulässige oder unbekannte "
                        "Klassifikation_ID %r — speichere als unklassifiziert.",
                        klassifikation_id,
                    )
                klassifikation_id = None

            zustaendig_admin, zustaendig_sachbearbeiter = await standard_zustaendigkeit(
                session, klassifikation_id, postfach.adresse,
            )

            sprachdaten = {
                "originalsprache": klass.get("originalsprache"),
                "betreff_deutsch": None,
                "text_deutsch": None,
            }
            try:
                sprachdaten = await mail_ins_deutsche_uebersetzen(
                    geparst["betreff"],
                    geparst["text_auszug"],
                    klass.get("originalsprache"),
                )
            except Exception:
                # Die Mail darf wegen einer Übersetzungsstörung nicht verloren
                # gehen. Die Oberfläche kann die Übersetzung später erneut anstoßen.
                logger.exception(
                    "Übersetzung fehlgeschlagen für %s", geparst["message_id"]
                )

            mail = Mail(
                message_id=geparst["message_id"],
                imap_uid=roh["uid"],
                postfach_id=postfach.id,
                absender_name=geparst["absender_name"],
                absender_adresse=geparst["absender_adresse"],
                antwort_an_adresse=geparst.get("antwort_an_adresse"),
                betreff=geparst["betreff"],
                text_auszug=geparst["text_auszug"],
                originalsprache=sprachdaten["originalsprache"],
                betreff_deutsch=sprachdaten["betreff_deutsch"],
                text_deutsch=sprachdaten["text_deutsch"],
                empfangen_am=geparst["empfangen_am"],
                spam_score=geparst["spam_score"],
                klassifikation_id=klassifikation_id,
                konfidenz=klass.get("sicherheit", 0.0),
                aktion_erforderlich=klass.get("aktion_erforderlich", False),
                kundennummer=klass.get("kundennummer"),
                bestellnummer=klass.get("bestellnummer"),
                rechnungsnummer=klass.get("rechnungsnummer"),
                anhang_dateinamen=geparst.get("anhang_dateinamen") or None,
                zustaendig_admin=zustaendig_admin,
                zustaendig_sachbearbeiter=zustaendig_sachbearbeiter,
            )
            session.add(mail)
            await session.flush()  # weist mail.id zu, fürs Aktionslog gebraucht
            gespeichert += 1
            neue_mail_ids.append(mail.id)

            session.add(Aktionslog(
                mail_id=mail.id,
                ereignis="klassifiziert",
                detail=f"{klassifikation_id or 'UNKLASSIFIZIERT'} (Konfidenz {mail.konfidenz:.2f})",
            ))

            await aufgaben_fuer_mail_anlegen(session, mail)

        await session.commit()

    # Nicht blockierende Aufgaben (derzeit Rechnungsverarbeitung) beginnen
    # direkt nach dem sicheren Speichern der Mail. Bestätigungen bleiben stehen.
    for position, mail_id in enumerate(neue_mail_ids, start=1):
        if fortschritt:
            await fortschritt(
                f"{config.funktion}: Automatik {position} von {len(neue_mail_ids)} wird ausgeführt"
            )
        try:
            await wartende_aufgaben_ausfuehren(mail_id)
        except Exception:
            logger.exception("Automatische Aufgabe für Mail %s fehlgeschlagen", mail_id)

    return gespeichert


async def alle_postfaecher_abrufen(
    fortschritt: Callable[[str], Awaitable[None]] | None = None,
) -> dict:
    gesamt = 0
    fehler = []
    erfolgreiche_postfaecher = 0
    configs = lade_postfaecher(kundenabruf=True)
    if not configs:
        return {
            "mails": 0,
            "fehler": ["Keine vollständigen IMAP-Postfächer konfiguriert"],
            "postfaecher": 0,
            "erfolgreiche_postfaecher": 0,
        }
    for config in configs:
        try:
            if fortschritt:
                await fortschritt(f"{config.funktion}: Abruf beginnt")
            anzahl = await postfach_abrufen_und_klassifizieren(config, fortschritt)
            gesamt += anzahl
            erfolgreiche_postfaecher += 1
            if anzahl:
                logger.info("%s: %d neue Mail(s) klassifiziert", config.funktion, anzahl)
        except Exception as exc:
            fehler.append(f"{config.funktion}: {exc}")
            logger.exception("Abruf für Postfach %s fehlgeschlagen", config.funktion)
    return {
        "mails": gesamt,
        "fehler": fehler,
        "postfaecher": len(configs),
        "erfolgreiche_postfaecher": erfolgreiche_postfaecher,
    }
