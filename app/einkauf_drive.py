"""Private Drive-Ablage mit vor dem Upload reservierten IDs."""
import hashlib
import json
import os
import uuid

import httpx

API = "https://www.googleapis.com/drive/v3/files"
ORDNER = "application/vnd.google-apps.folder"
# Google liefert für die Freigabe an die googlemail-Adresse den gmail-Alias.
LESEKONTO = ("wzwuppertal@googlemail.com", "wzwuppertal@gmail.com")


class Ablagefehler(Exception):
    pass


def anmelden(client):
    antwort = client.post("https://oauth2.googleapis.com/token", data={
        "grant_type": "refresh_token",
        **{key: os.environ["EINKAUF_" + key.upper()] for key in
           ("client_id", "client_secret", "refresh_token")},
    })
    client.headers["Authorization"] = "Bearer " + antwort.raise_for_status().json()["access_token"]


def reservieren(client):
    return client.get(API + "/generateIds", params={"count": 1}).raise_for_status().json()["ids"][0]


def zugriff_erlaubt(daten):
    if daten.get("ownedByMe") is not True or daten.get("trashed") is not False:
        return False
    rechte = daten.get("permissions")
    if not isinstance(rechte, list) or not rechte:
        return False
    eigentuemer = leser = 0
    for recht in rechte:
        if (not isinstance(recht, dict) or recht.get("type") != "user"
                or recht.get("deleted") or recht.get("pendingOwner")):
            return False
        if recht.get("role") == "owner":
            eigentuemer += 1
        elif recht.get("role") == "reader" and recht.get("emailAddress") in LESEKONTO:
            leser += 1
        else:
            return False
    return eigentuemer == 1 and leser <= 1 and daten.get("shared") is bool(leser)


def info(client, fid):
    antwort = client.get(f"{API}/{fid}", params={
        "fields": ("id,name,parents,mimeType,shared,ownedByMe,trashed,md5Checksum,"
                   "permissions(type,role,emailAddress,deleted,pendingOwner)")})
    if antwort.status_code == 404:
        return None
    daten = antwort.raise_for_status().json()
    if not zugriff_erlaubt(daten):
        raise Ablagefehler("Drive-Ziel prüfen. Eigentum, Papierkorb oder Freigaben unzulässig oder unklar.")
    return daten


def sicherstellen(client, fid, parent, name, raw=None):
    typ = ORDNER if raw is None else "message/rfc822"
    meta = {"name": name, "id": fid, "parents": [parent], "mimeType": typ}
    daten = info(client, fid)
    if not daten:
        if raw is None:
            antwort = client.post(API, json=meta)
        else:
            grenze = uuid.uuid4().hex
            body = (f"--{grenze}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                    f"{json.dumps(meta)}\r\n--{grenze}\r\nContent-Type: {typ}\r\n\r\n").encode()
            antwort = client.post("https://www.googleapis.com/upload/drive/v3/files",
                params={"uploadType": "multipart"},
                headers={"Content-Type": f"multipart/related; boundary={grenze}"},
                content=body + raw + f"\r\n--{grenze}--\r\n".encode())
        if antwort.status_code != 409:
            antwort.raise_for_status()
        daten = info(client, fid)
    if (not daten or daten.get("parents") != [parent] or daten.get("mimeType") != typ
            or daten.get("name") != name):
        raise Ablagefehler("Drive-Ziel fehlt, wurde umbenannt oder verschoben.")
    if raw is not None and daten.get("md5Checksum") != hashlib.md5(raw, usedforsecurity=False).hexdigest():
        raise Ablagefehler("Drive hat die Originaldatei nicht bestätigt.")
