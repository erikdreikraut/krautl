"""
IMAP-Anbindung.

WICHTIG zur Sicherheit: Dieses Modul liest ausschließlich Zugangsdaten aus
Umgebungsvariablen (siehe .env.example). Niemals Zugangsdaten hart codieren
oder in Logs/Prompts an die KI-API weitergeben.
"""
import os
import re
from dataclasses import dataclass
from email import message_from_bytes, policy

from imapclient import IMAPClient


@dataclass
class PostfachConfig:
    funktion: str  # "info", "service", "einkauf", "marketing", ...
    host: str
    user: str
    password: str


def lade_postfaecher(*, kundenabruf=False) -> list[PostfachConfig]:
    """Liest alle IMAP_<NAME>_HOST/USER/PASSWORD Tripel aus der Umgebung."""
    namen = set()
    for key in os.environ:
        if key.startswith("IMAP_") and key.endswith("_HOST"):
            namen.add(key[len("IMAP_"):-len("_HOST")])

    postfaecher = []
    for name in sorted(namen):
        host = os.environ.get(f"IMAP_{name}_HOST")
        user = os.environ.get(f"IMAP_{name}_USER")
        password = os.environ.get(f"IMAP_{name}_PASSWORD")
        if kundenabruf and user and user.strip().casefold() == "einkauf@dreikraut.de":
            continue
        if host and user and password:
            postfaecher.append(PostfachConfig(name.lower(), host, user, password))
    return postfaecher


def neue_mails_abrufen(
    config: PostfachConfig,
    ordner: str = "INBOX",
    nach_uid: int | None = None,
) -> list[dict]:
    """Holt neue Mails unabhängig von ihrem Gelesen-Status.

    Sobald Krautl für ein Postfach schon eine UID kennt, werden ausschließlich
    höhere UIDs geladen. Nur beim allerersten Abruf bleibt ``UNSEEN`` der
    vorsichtige Ausgangspunkt, damit kein vollständiges historisches Postfach
    importiert wird.
    """
    with IMAPClient(config.host, ssl=True, timeout=60) as client:
        client.login(config.user, config.password)
        client.select_folder(ordner)
        if nach_uid is None:
            uids = client.search(["UNSEEN"])
        else:
            # IMAP interpretiert n:* bei leerem/kleinerem Postfach mitunter als
            # umgekehrten Bereich. Deshalb zusätzlich lokal strikt filtern.
            neue_uids = [
                uid for uid in client.search(["UID", f"{nach_uid + 1}:*"])
                if uid > nach_uid
            ]
            # Einmalig als ungelesen markierte ältere Nachrichten dienen als
            # kontrollierter Nachholweg für Mails, die vor dieser Korrektur
            # übersehen wurden. Datenbank/Message-ID verhindern Dubletten.
            uids = sorted(set(neue_uids) | set(client.search(["UNSEEN"])))

        ergebnisse = []
        for uid in uids:
            raw = client.fetch([uid], ["RFC822", "FLAGS"])
            ergebnisse.append({
                "uid": uid,
                "postfach": config.funktion,
                "eml": raw[uid][b"RFC822"],
            })
        return ergebnisse


def mail_rohdaten_laden(config: PostfachConfig, uid: int, ordner: str = "INBOX") -> bytes:
    """Lädt eine bereits bekannte Mail erneut, etwa zur Anhangsverarbeitung."""
    with IMAPClient(config.host, ssl=True, timeout=60) as client:
        client.login(config.user, config.password)
        client.select_folder(ordner)
        daten = client.fetch([uid], ["RFC822"])
        if uid not in daten:
            raise RuntimeError(f"Mail mit UID {uid} nicht mehr im Ordner {ordner} gefunden")
        return daten[uid][b"RFC822"]


def mail_rohdaten_nach_message_id_laden(
    config: PostfachConfig, message_id: str, ordner: str = "INBOX"
) -> bytes:
    """Findet eine verschobene Mail über ihre unveränderliche Message-ID."""
    erwartete_id = message_id.strip()
    with IMAPClient(config.host, ssl=True, timeout=60) as client:
        client.login(config.user, config.password)
        client.select_folder(ordner, readonly=True)
        uids = client.search(["HEADER", "Message-ID", erwartete_id])
        for uid in reversed(uids):
            daten = client.fetch([uid], ["RFC822"])
            eml = daten.get(uid, {}).get(b"RFC822")
            if not eml:
                continue
            gefundene_id = message_from_bytes(
                eml, policy=policy.default
            ).get("Message-ID")
            if gefundene_id and gefundene_id.strip() == erwartete_id:
                return eml
        # Ersatzkennungen stehen nur in Krautl, nicht im Mail-Header.
        if re.fullmatch(r"<generiert-[0-9a-f]{64}@krautl\.local>", erwartete_id):
            from app.mail_parser import _stabile_ersatz_message_id, nachrichtentext

            kandidaten = list(reversed(client.search(["ALL"])))
            for start in range(0, len(kandidaten), 200):
                block = kandidaten[start:start + 200]
                header = client.fetch(block, ["BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)]"])
                for uid in block:
                    roh = header.get(uid, {}).get(b"BODY[HEADER.FIELDS (MESSAGE-ID)]")
                    if roh is None:
                        continue
                    kopf = message_from_bytes(roh, policy=policy.default)
                    if str(kopf.get("Message-ID") or "").strip():
                        continue
                    daten = client.fetch([uid], ["BODY.PEEK[]"])
                    eml = daten.get(uid, {}).get(b"BODY[]")
                    if not eml:
                        continue
                    msg = message_from_bytes(eml, policy=policy.default)
                    if str(msg.get("Message-ID") or "").strip():
                        continue
                    if _stabile_ersatz_message_id(msg, nachrichtentext(msg)) == erwartete_id:
                        return eml
    raise RuntimeError(
        f"Mail {erwartete_id} wurde in {config.user}/{ordner} nicht gefunden"
    )


def mail_einstellen(
    ziel: PostfachConfig,
    eml: bytes,
    ordner: str = "INBOX",
    message_id: str | None = None,
) -> bool:
    """Stellt eine interne Mail idempotent und als gelesen in einen Ordner ein.

    Rückgabe ``True`` bedeutet neu eingestellt, ``False`` bereits vorhanden.
    Das Seen-Flag verhindert, dass der Krautl-Worker seine eigene Mail erneut
    als eingehende Nachricht verarbeitet.
    """
    with IMAPClient(ziel.host, ssl=True, timeout=60) as client:
        client.login(ziel.user, ziel.password)
        client.select_folder(ordner)
        treffer = client.search(["HEADER", "Message-ID", message_id]) if message_id else []
        if treffer:
            return False
        client.append(ordner, eml, flags=[b"\\Seen"])
        return True


def mail_loeschen(
    config: PostfachConfig,
    uid: int,
    erwartete_message_id: str,
    ordner: str = "INBOX",
) -> None:
    """Löscht eine eindeutig geprüfte Mail dauerhaft aus einem IMAP-Ordner.

    Vor dem Löschen wird die Message-ID kontrolliert. Damit kann eine veraltete
    UID niemals versehentlich eine andere Nachricht treffen.
    """
    with IMAPClient(config.host, ssl=True, timeout=60) as client:
        client.login(config.user, config.password)
        client.select_folder(ordner)
        daten = client.fetch([uid], ["RFC822"])
        if uid not in daten:
            raise RuntimeError(f"Mail mit UID {uid} nicht mehr im Ordner {ordner} gefunden")
        eml = daten[uid].get(b"RFC822")
        if not eml:
            raise RuntimeError("Mail konnte vor dem Löschen nicht geprüft werden")
        tatsaechliche_message_id = message_from_bytes(
            eml, policy=policy.default
        ).get("Message-ID")
        if not tatsaechliche_message_id or (
            tatsaechliche_message_id.strip() != erwartete_message_id.strip()
        ):
            raise RuntimeError(
                "Sicherheitsabbruch: Die IMAP-Mail stimmt nicht mit dem "
                "Krautl-Eintrag überein"
            )
        client.delete_messages([uid])
        client.expunge()


def mail_verschieben(
    quelle: PostfachConfig,
    quell_uid: int,
    ziel: PostfachConfig,
    ziel_ordner: str,
    quell_ordner: str = "INBOX",
) -> None:
    """
    Verschiebt eine Mail zwischen unterschiedlichen IMAP-Konten.

    IMAP kennt kein natives Verschieben zwischen verschiedenen Konten — daher,
    wie im ursprünglichen n8n-Workflow MAIL_VERSCHIEBEN gelöst:
    EML herunterladen -> im Zielpostfach als Entwurf anlegen -> Draft-Flag
    entfernen -> im Quellpostfach löschen.
    """
    if quelle.user == ziel.user and quell_ordner == ziel_ordner:
        # Wie im n8n-Workflow ("Schon am Ziel?"): nichts zu tun, wenn Quelle
        # und Ziel identisch sind — verhindert unnötiges Download/Delete.
        return

    with IMAPClient(quelle.host, ssl=True, timeout=60) as q:
        q.login(quelle.user, quelle.password)
        q.select_folder(quell_ordner)
        eml = q.fetch([quell_uid], ["RFC822"])[quell_uid][b"RFC822"]

    # append() liefert nur die rohe Server-Antwort zurück, keine UID (siehe
    # imapclient-Quelltext) — die neue UID muss über die Message-ID gesucht
    # werden, sonst schickt remove_flags() einen unsinnigen Wert als uidset
    # ("UID command error: BAD ... Invalid uidset").
    message_id = message_from_bytes(eml, policy=policy.default).get("Message-ID")

    with IMAPClient(ziel.host, ssl=True, timeout=60) as z:
        z.login(ziel.user, ziel.password)
        z.select_folder(ziel_ordner)
        treffer = z.search(["HEADER", "Message-ID", message_id]) if message_id else []

        # Ein früherer Versuch kann die Mail bereits angehängt haben und erst
        # danach gescheitert sein. In diesem Fall nicht noch einmal anhängen.
        if not treffer:
            z.append(ziel_ordner, eml, flags=[b"\\Draft"])
            # STORE erfordert eine ausgewählte Mailbox. Nach APPEND erneut
            # auswählen, damit auch eigenwillige Serverzustände sauber sind.
            z.select_folder(ziel_ordner)
            treffer = z.search(["HEADER", "Message-ID", message_id]) if message_id else []
            if not treffer:
                # Nur direkt nach unserem APPEND auf die neueste UID
                # zurückfallen. Bei einem Wiederholungsversuch ohne Message-ID
                # wäre ein blindes Wiederverwenden einer fremden Mail riskant.
                alle = z.search(["ALL"])
                treffer = [max(alle)] if alle else []
        if treffer:
            # Signatur von IMAPClient: remove_flags(messages, flags).
            # Der Ordnername gehört hier nicht hinein; genau das verursachte
            # "expected str instance, int found".
            z.remove_flags(treffer, [b"\\Draft"])
        else:
            raise RuntimeError("Mail konnte im Zielordner nicht wiedergefunden werden")

    with IMAPClient(quelle.host, ssl=True, timeout=60) as q:
        q.login(quelle.user, quelle.password)
        q.select_folder(quell_ordner)
        q.delete_messages([quell_uid])
        q.expunge()
