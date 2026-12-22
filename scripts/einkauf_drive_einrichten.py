"""Einmalig auf Eriks Rechner ausführen. Keine Geheimnisse im Terminal ausgeben."""
import argparse
import os
from pathlib import Path

import httpx
from google_auth_oauthlib.flow import InstalledAppFlow

from app.einkauf_drive import API, ORDNER, info, reservieren


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("desktop_json", type=Path)
    args = parser.parse_args()
    ziel = Path.home() / ".krautl-einkauf.env"
    if ziel.exists():
        raise SystemExit("Vorhandene Zugangsdaten zuerst sicher verwahren.")
    flow = InstalledAppFlow.from_client_secrets_file(
        str(args.desktop_json), scopes=["https://www.googleapis.com/auth/drive.file"])
    creds = flow.run_local_server(host="127.0.0.1", port=0, prompt="consent",
                                  authorization_prompt_message="Google-Anmeldung im Browser abschließen.")
    if not creds.refresh_token:
        raise SystemExit("Keine dauerhafte Freigabe erhalten.")
    with httpx.Client(headers={"Authorization": "Bearer " + creds.token}) as client:
        treffer = client.get(API, params={
            "q": f"trashed=false and mimeType='{ORDNER}' and appProperties has {{ key='krautl' and value='einkauf' }}",
            "fields": "files(id),nextPageToken",
        }).raise_for_status().json()
        ids = treffer["files"]
        if len(ids) > 1 or treffer.get("nextPageToken"):
            raise SystemExit("Einkaufsordner nicht eindeutig.")
        if ids:
            fid = ids[0]["id"]
        else:
            fid = reservieren(client)
            client.post(API, json={"name":"Einkauf", "mimeType":ORDNER, "id":fid,
                                   "appProperties":{"krautl":"einkauf"}}).raise_for_status()
        if not info(client, fid):
            raise SystemExit("Einkaufsordner nicht bestätigt.")
    with os.fdopen(os.open(ziel, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
                   "w", encoding="utf-8", newline="\n") as datei:
        for name, wert in (("CLIENT_ID", creds.client_id), ("CLIENT_SECRET", creds.client_secret),
                           ("REFRESH_TOKEN", creds.refresh_token), ("ORDNER_ID", fid)):
            datei.write(f"EINKAUF_{name}='{wert}'\n")
    print("Private Konfiguration gespeichert in", ziel)


if __name__ == "__main__":
    main()
