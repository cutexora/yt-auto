# language: Python, file: upload.py, target: Termux / GitHub Actions
import json, sys, pickle, os, base64
from pathlib import Path
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

ROOT = Path(__file__).resolve().parent
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def load_token():
    tok = ROOT / "token.pickle"
    b64 = os.environ.get("YT_TOKEN_B64", "").strip()
    if b64:
        tok.write_bytes(base64.b64decode(b64))
    return tok


def yt():
    tok = load_token()
    creds = None
    if tok.exists():
        creds = pickle.loads(tok.read_bytes())
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            secret = ROOT / "client_secret.json"
            if not secret.exists():
                raise SystemExit(
                    "client_secret.json missing. Create a YouTube OAuth client (Desktop app) "
                    "in Google Cloud Console and place it here for one-time login."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES)
            creds = flow.run_local_server(port=0, open_browser=False)
        tok.write_bytes(pickle.dumps(creds))
    return build("youtube", "v3", credentials=creds)


def upload(meta_json):
    (ROOT / "last_url.txt").unlink(missing_ok=True)
    m = json.loads(Path(meta_json).read_text())
    body = {
        "snippet": {
            "title": m["title"],
            "description": m.get("desc", ""),
            "tags": m.get("tags", []),
            "categoryId": os.environ.get("YT_CATEGORY", "22"),
        },
        "status": {
            "privacyStatus": os.environ.get("YT_PRIVACY") or "public",
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(m["video"], chunksize=1024 * 1024, resumable=True)
    req = yt().videos().insert(part="snippet,status", body=body, media_body=media)
    res = None
    while res is None:
        st, res = req.next_chunk()
        if st:
            print(f"upload {int(st.progress() * 100)}%")
    url = "https://youtu.be/" + res["id"]
    print(url)
    (ROOT / "last_url.txt").write_text(url)


if __name__ == "__main__":
    upload(sys.argv[1])
