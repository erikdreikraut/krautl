"""Einkauf – eigener IMAP-Leser ohne Versand oder Kundenmail-Klassifizierung."""
import asyncio
import hashlib
import logging
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo
from email import message_from_bytes, policy

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from imapclient import IMAPClient
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from .db import SessionLocal, get_session, engine
from .einkauf_drive import Ablagefehler, ORDNER, anmelden, info, reservieren, sicherstellen
from .gesendet_ablage import _ordner
from .mail_parser import nachrichtentext
from .models import Einkaufsprojekt, Einkaufsmail

ADRESSE = "einkauf@dreikraut.de"
BERLIN = ZoneInfo("Europe/Berlin")
log = logging.getLogger(__name__)


def nur_erik(request: Request):
    user = getattr(request.state, "benutzer", {}) or {}
    if user.get("benutzername") != "erik" or user.get("rolle") != "admin":
        raise HTTPException(403, "Kein Zugriff auf Einkauf")


router = APIRouter(prefix="/einkauf", dependencies=[Depends(nur_erik)])


def fehlt():
    imap = all(os.getenv("IMAP_EINKAUF_" + key) for key in ("HOST", "PASSWORD"))
    passt = os.getenv("IMAP_EINKAUF_USER", "").strip().casefold() == ADRESSE
    return ([] if imap and passt else ["IMAP"]) + [feld for feld in ("CLIENT_ID", "CLIENT_SECRET",
            "REFRESH_TOKEN", "ORDNER_ID") if not os.getenv("EINKAUF_" + feld, "").strip()]


class Projekt(BaseModel):
    name: str = Field(max_length=100)
    begriffe: list[str] = Field(max_length=50)
    startdatum: date = Field(default_factory=lambda: datetime.now(BERLIN).date(), ge=date(1900, 1, 1))


@router.get("")
async def liste(db=Depends(get_session)):
    anzahl = (select(func.count()).select_from(Einkaufsmail)
              .where(Einkaufsmail.projekt == Einkaufsprojekt.id, Einkaufsmail.abgelegt)
              .scalar_subquery())
    zeilen = await db.execute(select(Einkaufsprojekt, anzahl).order_by(Einkaufsprojekt.id))
    return {"fehlt": fehlt(), "projekte": [
        dict(id=p.id, name=p.name, begriffe=p.begriffe, aktiv=p.aktiv, anzahl=n, startdatum=p.startdatum,
             erfolg=p.erfolg, fehler=p.fehler, ordner=p.stand.get("bestaetigt"))
        for p, n in zeilen]}


@router.post("", status_code=201)
async def anlegen(daten: Projekt, db=Depends(get_session)):
    name = daten.name.strip()
    begriffe = list(dict.fromkeys(b.strip() for b in daten.begriffe if b.strip()))
    if (not name or re.search(r"[/\\\x00-\x1f]", name) or not begriffe
            or any(len(b) > 120 for b in begriffe)):
        raise HTTPException(422, "Projektname und gültige Suchbegriffe erforderlich")
    if name.casefold() in {n.casefold() for n in await db.scalars(select(Einkaufsprojekt.name))}:
        raise HTTPException(409, "Projekt existiert bereits")
    db.add(Einkaufsprojekt(name=name, begriffe=begriffe, startdatum=daten.startdatum))
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(409, "Projekt existiert bereits")
    return {"name": name}


@router.put("/{pid}/startdatum")
async def start_setzen(pid: int, startdatum: date, db=Depends(get_session)):
    if startdatum < date(1900, 1, 1):
        raise HTTPException(422, "Startdatum zu früh")
    if db.get_bind().dialect.name == "postgresql" and not await db.scalar(
        text("SELECT pg_try_advisory_xact_lock(540114824904)")
    ):
        raise HTTPException(409, "Abgleich läuft. Bitte nach Abschluss erneut speichern.")
    p = await db.get(Einkaufsprojekt, pid)
    if not p:
        raise HTTPException(404)
    if p.startdatum != startdatum:
        p.startdatum = startdatum
        p.erfolg = None
        await db.commit()
    return {"startdatum": startdatum}


@router.put("/{pid}/aktiv")
async def schalten(pid: int, aktiv: bool, db=Depends(get_session)):
    p = await db.get(Einkaufsprojekt, pid)
    if not p:
        raise HTTPException(404)
    p.aktiv = aktiv
    await db.commit()
    return {"aktiv": aktiv}


def hashwert(wert):
    return hashlib.sha256(wert.encode() if isinstance(wert, str) else wert).hexdigest()


def mailtag(msg, intern):
    # Eine neu ins Postfach kopierte alte Mail bleibt eine alte Mail.
    tag = intern.astimezone(BERLIN).date() if intern and intern.tzinfo else None
    try:
        datum = parsedate_to_datetime(str(msg.get("Date", "")))
        if datum.tzinfo:
            versand = datum.astimezone(BERLIN).date()
            return min(tag, versand) if tag else versand
    except (ValueError, TypeError, OverflowError):
        pass
    return tag


def indexieren(raw, ort, p, intern=None):
    msg = message_from_bytes(raw, policy=policy.default)
    def ids(feld):
        return [hashwert(i) for h in msg.get_all(feld, []) for i in re.findall(r"<[^<>\s]+>", str(h))]
    eigene = ids("Message-ID")
    refs = eigene + ids("References") + ids("In-Reply-To")
    try:
        body = nachrichtentext(msg)
    except LookupError:
        body = msg.get_body(preferencelist=("plain", "html")).get_payload(decode=True).decode("utf8", "replace")
    inhalt = (str(msg.get("Subject", "")) + "\n" + body).casefold()
    return Einkaufsmail(projekt=p.id, ort=ort, schluessel=hashwert(raw), mailtag=mailtag(msg, intern),
                        referenzen=refs, treffer=any(b.casefold() in inhalt for b in p.begriffe))


def auswahl(mails, startdatum=None):
    # Gemeinsame Message-IDs verbinden auch ältere Antworten und beide Ordner.
    links = defaultdict(list)
    offen = []
    for m in mails:
        if m.treffer or m.abgelegt:
            offen.append(m)
        for ref in m.referenzen:
            links[ref].append(m)
    gefunden = set()
    while offen:
        m = offen.pop()
        if m in gefunden:
            continue
        gefunden.add(m)
        for ref in m.referenzen:
            offen.extend(links.pop(ref, []))
    return [m for m in gefunden if not m.abgelegt
            and (not startdatum or (m.mailtag and m.mailtag >= startdatum))]


def lesen(imap, ort):
    ordner, version, uid = ort
    if imap.select_folder(ordner, readonly=True)[b"UIDVALIDITY"] != version:
        raise Ablagefehler("Postfach wurde neu aufgebaut. Erneute Prüfung im nächsten Lauf.")
    return imap.fetch([uid], ["BODY.PEEK[]"]).get(uid, {}).get(b"BODY[]")


async def pruefen(db, p, imap, drive):
    root = os.environ["EINKAUF_ORDNER_ID"]
    basis = await asyncio.to_thread(info, drive, root)
    if not basis or basis["mimeType"] != ORDNER:
        raise Ablagefehler("Einkaufsordner fehlt.")
    if not p.ordner:
        p.ordner = await asyncio.to_thread(reservieren, drive)
        p.stand = {"emails": await asyncio.to_thread(reservieren, drive)}
        await db.commit()
    await asyncio.to_thread(sicherstellen, drive, p.ordner, root, p.name)
    ziel = p.stand["emails"]
    await asyncio.to_thread(sicherstellen, drive, ziel, p.ordner, "Emails")
    p.stand = {**p.stand, "bestaetigt": ziel}
    await db.commit()
    try:
        sent = await asyncio.to_thread(_ordner, imap, os.getenv("EINKAUF_SENT_FOLDER"))
    except RuntimeError:
        raise Ablagefehler("Gesendet-Ordner prüfen und EINKAUF_SENT_FOLDER setzen.")
    if sent.casefold() == "inbox":
        raise Ablagefehler("Gesendet darf nicht der Posteingang sein.")
    mails = {m.schluessel: m for m in await db.scalars(
        select(Einkaufsmail).where(Einkaufsmail.projekt == p.id))}
    imap.normalise_times = False
    if p.startdatum and p.stand.get("ab") != p.startdatum.isoformat():
        # Bei einer Änderung beide Ordner neu sichten, reservierte Drive-IDs behalten.
        p.stand = {k: v for k, v in p.stand.items() if not k.startswith("uid:")}
        p.stand["ab"] = p.startdatum.isoformat()
        await db.commit()
    for fach in ("INBOX", sent):
        version = (await asyncio.to_thread(imap.select_folder, fach, readonly=True))[b"UIDVALIDITY"]
        alt, letzte = p.stand.get("uid:" + fach, [None, 0])
        letzte = letzte if alt == version else 0
        suche = ["UID", f"{letzte+1}:*"]
        if p.startdatum:
            # IMAP SINCE ignoriert die Zeitzone. Den Randtag in Berlin nachprüfen.
            suche.extend(["SINCE", p.startdatum - timedelta(days=1)])
        uids = await asyncio.to_thread(imap.search, suche)
        neu = sorted(u for u in uids if u > letzte)
        for start in range(0, len(neu), 10):
            block = neu[start:start+10]
            daten = await asyncio.to_thread(imap.fetch, block, ["BODY.PEEK[]", "INTERNALDATE"])
            for uid in block:
                ort = [fach, version, uid]
                raw = daten.get(uid, {}).get(b"BODY[]")
                if raw is None:
                    raise Ablagefehler("Mail beim Abruf nicht verfügbar.")
                key = hashwert(raw)
                intern = daten[uid].get(b"INTERNALDATE")
                if key in mails:
                    mails[key].ort = ort
                    mails[key].mailtag = mailtag(message_from_bytes(raw, policy=policy.default), intern)
                else:
                    mails[key] = await asyncio.to_thread(indexieren, raw, ort, p, intern)
                    db.add(mails[key])
            p.stand = {**p.stand, "uid:" + fach: [version, block[-1]]}
            await db.commit()
            await db.refresh(p, ["aktiv"])
            if not p.aktiv:
                return
        await db.commit()
    fehlend = 0
    for m in auswahl(mails.values(), p.startdatum):
        await db.refresh(p, ["aktiv"])
        if not p.aktiv:
            return
        if m.ort[0] not in ("INBOX", sent) or p.stand["uid:" + m.ort[0]][0] != m.ort[1]:
            fehlend += 1
            continue
        raw = await asyncio.to_thread(lesen, imap, m.ort)
        if not raw or hashwert(raw) != m.schluessel:
            fehlend += 1
            continue
        if not m.datei:
            m.datei = await asyncio.to_thread(reservieren, drive)
            await db.commit()
        richtung = "Eingang" if m.ort[0] == "INBOX" else "Ausgang"
        name = f"{richtung}-{m.schluessel[:20]}.eml"
        await asyncio.to_thread(sicherstellen, drive, m.datei, ziel, name, raw)
        m.abgelegt = True
        await db.commit()
    if fehlend:
        raise Ablagefehler(f"{fehlend} passende Originalmails nicht mehr abrufbar.")
    p.erfolg = datetime.now(timezone.utc).isoformat()
    p.fehler = None
    await db.commit()


async def lauf():
    if fehlt():
        return
    async with SessionLocal() as db:
        ids = list(await db.scalars(select(Einkaufsprojekt.id).where(Einkaufsprojekt.aktiv)))
    for pid in ids:
        async with SessionLocal() as db:
            p = await db.get(Einkaufsprojekt, pid)
            if not p or not p.aktiv:
                continue
            try:
                with httpx.Client(timeout=90) as drive:
                    await asyncio.to_thread(anmelden, drive)
                    imap = await asyncio.to_thread(IMAPClient, os.environ["IMAP_EINKAUF_HOST"],
                                                   ssl=True, timeout=60)
                    try:
                        await asyncio.to_thread(imap.login, ADRESSE, os.environ["IMAP_EINKAUF_PASSWORD"])
                        await pruefen(db, p, imap, drive)
                    finally:
                        await asyncio.to_thread(imap.shutdown)
            except Exception as exc:
                await db.rollback()
                p = await db.get(Einkaufsprojekt, pid)
                p.fehler = (str(exc) if isinstance(exc, Ablagefehler)
                            else f"Abruf oder Ablage fehlgeschlagen ({type(exc).__name__})")
                await db.commit()


async def einkauf_loop():
    while True:
        try:
            if not fehlt():
                # Auch während überlappender Worker-Neustarts nur ein Schreiber.
                async with engine.begin() as conn:
                    if conn.dialect.name != "postgresql" or await conn.scalar(
                        text("SELECT pg_try_advisory_xact_lock(540114824904)")
                    ):
                        await lauf()
        except Exception as exc:
            log.error("Einkauf fehlgeschlagen (%s)", type(exc).__name__)
        await asyncio.sleep(300)
