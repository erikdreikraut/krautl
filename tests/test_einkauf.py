import os
import unittest
from email.message import EmailMessage
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite://")
from app import einkauf as e
from app.db import schema_anlegen
from app.einkauf_drive import Ablagefehler, info, sicherstellen, zugriff_erlaubt

OWNER = {"type": "user", "role": "owner"}
READER = {"type": "user", "role": "reader", "emailAddress": "wzwuppertal@googlemail.com"}
from app.imap_client import lade_postfaecher


def mail(i, text, ref=None):
    msg = EmailMessage()
    msg["Message-ID"] = f"<{i}@lieferant.de>"
    if ref:
        msg["In-Reply-To"] = f"<{ref}@lieferant.de>"
    msg.set_content(text)
    msg.add_attachment(b"Angebot", maintype="application", subtype="pdf", filename="Preis.pdf")
    return msg.as_bytes()


class EinkaufTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://")
        async with self.engine.begin() as conn:
            await schema_anlegen(conn)
            await schema_anlegen(conn)
        self.session = async_sessionmaker(self.engine, expire_on_commit=False)

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_thread_beide_richtungen_und_wiederanlauf(self):
        imap = Mock()
        imap.list_folders.return_value = [([b"\\Sent"], b"/", "Sent")]
        daten = {"INBOX": {1: mail(1, "Anfrage"), 2: mail(3, "Preis", 2),
                           3: mail(4, "Privat")}, "Sent": {1: mail(2, "WEIHRAUCH", 1)}}
        def waehlen(fach, readonly):
            self.assertTrue(readonly)
            imap.fach = fach
            return {b"UIDVALIDITY": 7}
        def holen(uids, felder):
            self.assertEqual(felder, ["BODY.PEEK[]"])
            return {uid: {b"BODY[]": daten[imap.fach][uid]} for uid in uids}
        imap.select_folder.side_effect = waehlen
        imap.fetch.side_effect = holen
        imap.search.side_effect = lambda _: list(daten[imap.fach])
        with (patch.dict(os.environ, EINKAUF_ORDNER_ID="root"),
              patch.object(e, "info", return_value={"mimeType": e.ORDNER}),
              patch.object(e, "reservieren", side_effect=["projekt", "emails", "a", "b", "c", "d"]),
              patch.object(e, "sicherstellen") as upload):
            async with self.session() as db:
                p = await db.get(e.Einkaufsprojekt, 1)
                upload.side_effect = [None, None, TimeoutError()]
                with self.assertRaises(TimeoutError):
                    await e.pruefen(db, p, imap, None)
                self.assertEqual(upload.call_args.args[1], "a")
            upload.reset_mock(side_effect=True)
            async with self.session() as db:
                p = await db.get(e.Einkaufsprojekt, 1)
                await e.pruefen(db, p, imap, None)
                self.assertEqual(upload.call_args_list[1].args[1:], ("emails", "projekt", "Emails"))
                self.assertEqual({c.args[-1] for c in upload.call_args_list[2:]},
                                 {daten["INBOX"][1], daten["INBOX"][2], daten["Sent"][1]})
                daten["INBOX"][4] = mail(5, "Noch eine Antwort", 3)
                daten["INBOX"][5] = daten["INBOX"][1]
                await e.pruefen(db, p, imap, None)
                await e.pruefen(db, p, imap, None)
                self.assertEqual((await e.liste(db))["projekte"][0]["anzahl"], 4)
                self.assertEqual(upload.call_count, 10)

    def test_nur_erik(self):
        app = FastAPI()
        app.include_router(e.router)
        @app.middleware("http")
        async def user(req, call_next):
            req.state.benutzer = {"benutzername": req.headers["name"], "rolle": "admin"}
            return await call_next(req)
        async def session():
            async with self.session() as db:
                yield db
        app.dependency_overrides[e.get_session] = session
        with TestClient(app) as client:
            for verb, pfad in [("GET", ""), ("POST", ""), ("PUT", "/1/aktiv?aktiv=false")]:
                self.assertEqual(client.request(verb, "/einkauf"+pfad, headers={"name":"anderer"},
                                                json={}).status_code, 403)
            client.headers["name"] = "erik"
            self.assertEqual(len(client.get("/einkauf").json()["projekte"]), 1)
            self.assertEqual(client.post("/einkauf", json={"name":"Test","begriffe":["A"]}).status_code, 201)
            self.assertEqual(client.put("/einkauf/1/aktiv?aktiv=false").json(), {"aktiv":False})

    def test_kein_kundenpostfach(self):
        with patch.dict(os.environ, {"IMAP_X_HOST":"h", "IMAP_X_USER":e.ADRESSE,
                                     "IMAP_X_PASSWORD":"test"}, clear=True):
            self.assertEqual(lade_postfaecher(kundenabruf=True), [])
            self.assertEqual(lade_postfaecher()[0].user, e.ADRESSE)

    def test_drive_upload_mit_originalbytes(self):
        import hashlib
        raw = mail(1, "Boswellia")
        uploads = []
        def drive(req):
            if req.method == "POST":
                self.assertIn(raw, req.content)
                self.assertIn(b'"id": "reserviert"', req.content)
                uploads.append(req)
                return httpx.Response(200, json={})
            if not uploads:
                return httpx.Response(404)
            return httpx.Response(200, json=dict(shared=True, ownedByMe=True, trashed=False,
                permissions=[OWNER, READER],
                parents=["emails"], name="mail.eml", mimeType="message/rfc822",
                md5Checksum=hashlib.md5(raw, usedforsecurity=False).hexdigest()))
        with httpx.Client(transport=httpx.MockTransport(drive)) as c:
            for _ in range(2):
                sicherstellen(c, "reserviert", "emails", "mail.eml", raw)
        self.assertEqual(len(uploads), 1)

    def test_nur_festgelegtes_lesekonto(self):
        meta = dict(shared=True, ownedByMe=True, trashed=False, permissions=[READER, OWNER])
        self.assertTrue(zugriff_erlaubt(meta))
        alias = dict(READER, emailAddress="wzwuppertal@gmail.com")
        self.assertTrue(zugriff_erlaubt(meta | dict(permissions=[OWNER, alias])))
        self.assertFalse(zugriff_erlaubt(meta | dict(permissions=[OWNER, alias, READER])))
        for feld in (dict(ownedByMe=False), dict(trashed=True), dict(shared=False),
                     dict(permissions=None), dict(permissions=[OWNER]), dict(permissions=[READER]),
                     dict(permissions=[OWNER, READER, dict(READER, emailAddress="fremd@example.org")])):
            self.assertFalse(zugriff_erlaubt(meta | feld), feld)
        for abweichung in (dict(type="group"), dict(type="domain"), dict(type="anyone"),
                           dict(emailAddress="fremd@example.org"), dict(role="writer"),
                           dict(role="commenter"), dict(pendingOwner=True), dict(deleted=True)):
            self.assertFalse(zugriff_erlaubt(meta | dict(permissions=[OWNER, READER | abweichung])))

    def test_drive_privatsphaere_und_duplikate(self):
        meta = dict(shared=True, ownedByMe=True, parents=["root"], name="Emails", mimeType=e.ORDNER,
                    trashed=False, permissions=[OWNER])
        with httpx.Client(transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json=meta) if req.method == "GET" else self.fail())) as c:
            with self.assertRaises(Ablagefehler):
                info(c, "id")
            meta["shared"] = False
            sicherstellen(c, "id", "root", "Emails")
