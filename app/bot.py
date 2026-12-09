# language: Python, file: bot.py, target: GitHub Actions (Telegram control)
import os
import re
import html
import base64
import asyncio
import tempfile
import shutil
import subprocess
from datetime import datetime, timezone
import requests
from telegram import Update, InputFile, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    CallbackQueryHandler,
    filters,
)
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))
GH_PAT = os.environ["GH_PAT"]
REPO = os.environ.get("GITHUB_REPO", "")
WF = os.environ.get("YT_WORKFLOW", "yt.yml")

API = "https://api.github.com"
H = {"Authorization": f"Bearer {GH_PAT}", "Accept": "application/vnd.github+json"}

YT_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.readonly",
]
_yts = {"svc": None, "creds": None}
_chid = {"id": None}


def yt():
    rt = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    cid = os.environ.get("YT_CLIENT_ID", "").strip()
    csec = os.environ.get("YT_CLIENT_SECRET", "").strip()
    if not (rt and cid and csec):
        raise RuntimeError("YouTube secrets missing")
    creds = _yts["creds"]
    if creds is None or not creds.valid:
        creds = Credentials(
            token=None,
            refresh_token=rt,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=cid,
            client_secret=csec,
            scopes=YT_SCOPES,
        )
        creds.refresh(Request())
        _yts["creds"] = creds
        _yts["svc"] = build("youtube", "v3", credentials=creds, cache_discovery=False)
    return _yts["svc"]


def is_admin(update: Update) -> bool:
    return bool(update.effective_user) and update.effective_user.id == ADMIN_ID


async def guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if not is_admin(update):
        if update.message:
            await update.message.reply_text("Not authorized.")
        return False
    return True


def dispatch(niche: str = "", privacy: str = ""):
    inputs = {}
    if niche:
        inputs["niche"] = niche
    if privacy:
        inputs["privacy"] = privacy
    r = requests.post(
        f"{API}/repos/{REPO}/actions/workflows/{WF}/dispatches",
        json={"ref": "main", "inputs": inputs},
        headers=H,
        timeout=30,
    )
    return r.status_code in (200, 201, 204), r.text


def latest_run():
    r = requests.get(
        f"{API}/repos/{REPO}/actions/workflows/{WF}/runs?per_page=1",
        headers=H,
        timeout=30,
    )
    runs = r.json().get("workflow_runs", [])
    return runs[0] if runs else None


def cancel_run():
    r = requests.get(
        f"{API}/repos/{REPO}/actions/workflows/{WF}/runs?status=in_progress&per_page=1",
        headers=H,
        timeout=30,
    )
    runs = r.json().get("workflow_runs", [])
    if not runs:
        return False
    rr = requests.post(f"{API}/repos/{REPO}/actions/runs/{runs[0]['id']}/cancel", headers=H, timeout=30)
    return rr.status_code in (202, 204)


def get_var(name: str):
    r = requests.get(f"{API}/repos/{REPO}/actions/variables/{name}", headers=H, timeout=30)
    if r.status_code == 200:
        return r.json().get("value")
    return None


def set_var(name: str, value: str):
    r = requests.patch(
        f"{API}/repos/{REPO}/actions/variables/{name}",
        json={"name": name, "value": value},
        headers=H,
        timeout=30,
    )
    if r.status_code == 404:
        r = requests.post(
            f"{API}/repos/{REPO}/actions/variables",
            json={"name": name, "value": value},
            headers=H,
            timeout=30,
        )
    if r.status_code not in (200, 201, 204):
        print(f"set_var {name} failed: {r.status_code} {r.text[:120]}", flush=True)


def my_videos(maxn=10):
    y = yt()
    ch = y.channels().list(part="contentDetails", mine=True).execute()["items"][0]
    uploads = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    pl = y.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=min(maxn, 50)).execute()
    ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
    if not ids:
        return []
    vs = y.videos().list(part="snippet,status,statistics", id=",".join(ids)).execute()
    order = {v: i for i, v in enumerate(ids)}
    items = sorted(vs.get("items", []), key=lambda x: order.get(x["id"], 999))
    out = []
    for v in items:
        out.append(
            {
                "id": v["id"],
                "title": v["snippet"]["title"],
                "privacy": v["status"]["privacyStatus"],
                "views": v.get("statistics", {}).get("viewCount", "?"),
            }
        )
    return out


def channel_stats():
    it = yt().channels().list(part="snippet,statistics", mine=True).execute()["items"][0]
    s = it["statistics"]
    return {
        "title": it["snippet"]["title"],
        "subs": s.get("subscriberCount", "?"),
        "views": s.get("viewCount", "?"),
        "videos": s.get("videoCount", "?"),
    }


def resolve_id(tok):
    if not tok:
        raise RuntimeError("no video id")
    t = tok.strip()
    if t.lower() in ("last", "latest", "recent"):
        v = my_videos(1)
        if not v:
            raise RuntimeError("no videos on channel")
        return v[0]["id"]
    m = re.search(r"(?:youtu\.be/|v=|shorts/|embed/)([A-Za-z0-9_-]{11})", t)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", t):
        return t
    raise RuntimeError("invalid video id")


def set_privacy(vid, privacy):
    yt().videos().update(part="status", body={"id": vid, "status": {"privacyStatus": privacy}}).execute()


def _snippet(vid):
    return yt().videos().list(part="snippet", id=vid).execute()["items"][0]["snippet"]


def set_title(vid, title):
    cur = _snippet(vid)
    body = {
        "id": vid,
        "snippet": {
            "title": title,
            "description": cur.get("description", ""),
            "categoryId": cur.get("categoryId", "22"),
            "tags": cur.get("tags", []),
        },
    }
    yt().videos().update(part="snippet", body=body).execute()


def set_desc(vid, desc):
    cur = _snippet(vid)
    body = {
        "id": vid,
        "snippet": {
            "title": cur.get("title", ""),
            "description": desc,
            "categoryId": cur.get("categoryId", "22"),
            "tags": cur.get("tags", []),
        },
    }
    yt().videos().update(part="snippet", body=body).execute()


def delete_video(vid):
    yt().videos().delete(id=vid).execute()


def my_channel_id():
    if _chid["id"] is None:
        _chid["id"] = yt().channels().list(part="id", mine=True).execute()["items"][0]["id"]
    return _chid["id"]


def list_comments(vid, maxn=5):
    r = yt().commentThreads().list(part="snippet", videoId=vid, maxResults=min(maxn, 20), order="time").execute()
    out = []
    for t in r.get("items", []):
        top = t["snippet"]["topLevelComment"]
        s = top["snippet"]
        out.append({"cid": top["id"], "author": s.get("authorDisplayName", "?"), "text": s.get("textDisplay", "")})
    return out


def reply_comment(cid, text):
    yt().comments().insert(part="snippet", body={"snippet": {"parentId": cid, "textOriginal": text}}).execute()


def delete_comment(cid):
    yt().comments().delete(id=cid).execute()


def remove_comment(cid):
    y = yt()
    try:
        y.comments().delete(id=cid).execute()
        return "deleted"
    except HttpError:
        y.comments().setModerationStatus(id=cid, moderationStatus="rejected").execute()
        return "rejected"


def fetch_new_comments():
    y = yt()
    cursor = get_var("YT_COMMENT_CURSOR")
    r = y.commentThreads().list(
        part="snippet",
        allThreadsRelatedToChannelId=my_channel_id(),
        maxResults=50,
        order="time",
        textFormat="plainText",
    ).execute()
    items = r.get("items", [])
    if not cursor:
        if items:
            newest = items[0]["snippet"]["topLevelComment"]["snippet"].get("publishedAt", "")
        else:
            newest = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        set_var("YT_COMMENT_CURSOR", newest)
        return []
    if not items:
        return []
    new = []
    for t in items:
        top = t["snippet"]["topLevelComment"]
        s = top["snippet"]
        pub = s.get("publishedAt", "")
        if pub > cursor:
            new.append(
                {
                    "cid": top["id"],
                    "vid": t["snippet"]["videoId"],
                    "author": s.get("authorDisplayName", "?"),
                    "text": s.get("textDisplay", ""),
                    "pub": pub,
                }
            )
    if not new:
        return []
    vids = list({n["vid"] for n in new})
    titles = {}
    try:
        vr = y.videos().list(part="snippet", id=",".join(vids)).execute()
        titles = {v["id"]: v["snippet"]["title"] for v in vr.get("items", [])}
    except Exception:
        pass
    for n in new:
        n["title"] = titles.get(n["vid"], n["vid"])
    new.sort(key=lambda x: x["pub"])
    set_var("YT_COMMENT_CURSOR", max(n["pub"] for n in new))
    return new


def _fit_telegram(path, limit_mb=49):
    try:
        size = os.path.getsize(path)
    except OSError:
        return path
    if size <= limit_mb * 1024 * 1024:
        return path
    out = os.path.splitext(path)[0] + "_small.mp4"
    cmd = [
        "ffmpeg", "-y", "-i", path,
        "-vf", "scale=-2:480",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
        "-c:a", "aac", "-b:a", "96k",
        out,
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        if p.returncode == 0 and os.path.exists(out) and os.path.getsize(out) <= limit_mb * 1024 * 1024:
            return out
    except Exception:
        pass
    return path


def download_url(url):
    d = tempfile.mkdtemp(prefix="dl_")
    try:
        tmpl = os.path.join(d, "media.%(ext)s")
        base = [
            "yt-dlp",
            "-f", "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b[ext=mp4]/b",
            "--merge-output-format", "mp4",
            "--no-playlist",
            "--no-progress",
            "--socket-timeout", "20",
            "--retries", "3",
            "--remote-components", "ejs:github",
        ]
        b64 = os.environ.get("YT_COOKIES_B64", "").strip()
        if b64:
            ck = os.path.join(d, "cookies.txt")
            with open(ck, "wb") as f:
                f.write(base64.b64decode(b64))
            base += ["--cookies", ck]
        last = "download failed"
        for extra in (
            [],
            ["--extractor-args", "youtube:player_client=android"],
            ["--extractor-args", "youtube:player_client=ios"],
        ):
            for f in os.listdir(d):
                if f.startswith("media."):
                    try:
                        os.remove(os.path.join(d, f))
                    except Exception:
                        pass
            p = subprocess.run(base + extra + ["-o", tmpl, "--", url], capture_output=True, text=True, timeout=420)
            if p.returncode == 0:
                files = [os.path.join(d, f) for f in os.listdir(d) if not f.endswith(".part") and f.startswith("media.")]
                if files:
                    return _fit_telegram(files[0]), d
            last = (p.stderr or p.stdout or "yt-dlp failed").strip()[-500:]
        raise RuntimeError(last)
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    await update.message.reply_text(
        "YouTube control ready\n\n"
        "PIPELINE\n"
        "/make [niche] - run now\n"
        "/status - last run\n"
        "/cancel - cancel running run\n\n"
        "SETTINGS\n"
        "/privacy public|unlisted|private - default for new uploads\n"
        "/niche auto|vlog|educational|horror_story|tech\n"
        "/auto on|off - daily posting\n\n"
        "YOUTUBE\n"
        "/videos [n] - recent videos\n"
        "/stats - channel stats\n"
        "/link - latest video link\n"
        "/setprivacy <id|last> public|unlisted|private\n"
        "/title <id|last> <new title>\n"
        "/desc <id|last> <new description>\n"
        "/delete <id|last> confirm\n"
        "/comments [id|last]\n"
        "/reply <commentId> <text>\n"
        "/downl <url> - download video (<=50MB)\n\n"
        "Comment aane pe auto alert + Reply/Delete buttons\n\n"
        "/ping /id"
    )


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    await update.message.reply_text("pong")


async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id if update.effective_user else 0
    cid = update.effective_chat.id if update.effective_chat else 0
    await update.message.reply_text(f"user_id: {uid}\nchat_id: {cid}")


async def make(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    niche = context.args[0] if context.args else ""
    ok, txt = await asyncio.to_thread(dispatch, niche, "")
    if ok:
        extra = f" (niche={niche})" if niche else ""
        await update.message.reply_text(f"Job started{extra}. Result yahan aayega.")
    else:
        await update.message.reply_text(f"Dispatch failed: {txt[:200]}")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    run = await asyncio.to_thread(latest_run)
    if not run:
        await update.message.reply_text("No runs yet.")
        return
    await update.message.reply_text(
        f"status: {run['status']}\nconclusion: {run.get('conclusion') or '-'}\n{run['html_url']}"
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    ok = await asyncio.to_thread(cancel_run)
    await update.message.reply_text("Cancel bhej diya." if ok else "Koi run in-progress nahi.")


async def privacy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if not context.args or context.args[0] not in ("public", "unlisted", "private"):
        await update.message.reply_text("usage: /privacy public|unlisted|private")
        return
    await asyncio.to_thread(set_var, "YT_PRIVACY", context.args[0])
    await update.message.reply_text(f"default privacy: {context.args[0]}")


async def niche(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    allowed = ("auto", "vlog", "educational", "horror_story", "tech")
    if not context.args or context.args[0] not in allowed:
        await update.message.reply_text("usage: /niche " + "|".join(allowed))
        return
    await asyncio.to_thread(set_var, "YT_NICHE", context.args[0])
    await update.message.reply_text(f"niche: {context.args[0]}")


async def auto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if not context.args or context.args[0] not in ("on", "off"):
        await update.message.reply_text("usage: /auto on|off")
        return
    await asyncio.to_thread(set_var, "YT_AUTO", context.args[0])
    await update.message.reply_text(f"daily auto: {context.args[0]}")


async def videos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    n = 10
    if context.args:
        try:
            n = max(1, min(20, int(context.args[0])))
        except Exception:
            pass
    try:
        vs = await asyncio.to_thread(my_videos, n)
    except Exception as e:
        await update.message.reply_text(f"YT error: {e}")
        return
    if not vs:
        await update.message.reply_text("Koi video nahi mila.")
        return
    lines = ["Recent videos:"]
    for v in vs:
        lines.append(f"\n- {v['title'][:60]}\n  {v['privacy']} | {v['views']} views\n  https://youtu.be/{v['id']}")
    await update.message.reply_text("\n".join(lines)[:4000])


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    try:
        s = await asyncio.to_thread(channel_stats)
    except Exception as e:
        await update.message.reply_text(f"YT error: {e}")
        return
    await update.message.reply_text(
        f"Channel: {s['title']}\nSubs: {s['subs']}\nViews: {s['views']}\nVideos: {s['videos']}"
    )


async def link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    try:
        vs = await asyncio.to_thread(my_videos, 1)
    except Exception as e:
        await update.message.reply_text(f"YT error: {e}")
        return
    if not vs:
        await update.message.reply_text("Koi video nahi.")
        return
    v = vs[0]
    await update.message.reply_text(f"{v['title']}\nhttps://youtu.be/{v['id']}")


async def setprivacy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if len(context.args) < 2:
        await update.message.reply_text("usage: /setprivacy <id|last> public|unlisted|private")
        return
    arg, pv = context.args[0], context.args[1]
    if pv not in ("public", "unlisted", "private"):
        await update.message.reply_text("privacy: public|unlisted|private")
        return
    try:
        vid = await asyncio.to_thread(resolve_id, arg)
        await asyncio.to_thread(set_privacy, vid, pv)
    except Exception as e:
        await update.message.reply_text(f"error: {e}")
        return
    await update.message.reply_text(f"done: https://youtu.be/{vid} -> {pv}")


async def title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if len(context.args) < 2:
        await update.message.reply_text("usage: /title <id|last> <new title>")
        return
    arg = context.args[0]
    new = " ".join(context.args[1:])
    if len(new) > 100:
        await update.message.reply_text("title 100 chars se chhota rakho.")
        return
    try:
        vid = await asyncio.to_thread(resolve_id, arg)
        await asyncio.to_thread(set_title, vid, new)
    except Exception as e:
        await update.message.reply_text(f"error: {e}")
        return
    await update.message.reply_text(f"title set: https://youtu.be/{vid}")


async def desc(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if len(context.args) < 2:
        await update.message.reply_text("usage: /desc <id|last> <new description>")
        return
    arg = context.args[0]
    new = " ".join(context.args[1:])
    try:
        vid = await asyncio.to_thread(resolve_id, arg)
        await asyncio.to_thread(set_desc, vid, new)
    except Exception as e:
        await update.message.reply_text(f"error: {e}")
        return
    await update.message.reply_text(f"desc set: https://youtu.be/{vid}")


async def delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if len(context.args) < 2 or context.args[1].lower() != "confirm":
        await update.message.reply_text("usage: /delete <id|last> confirm")
        return
    arg = context.args[0]
    try:
        vid = await asyncio.to_thread(resolve_id, arg)
        await asyncio.to_thread(delete_video, vid)
    except Exception as e:
        await update.message.reply_text(f"error: {e}")
        return
    await update.message.reply_text(f"deleted: {vid}")


async def comments(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    arg = context.args[0] if context.args else "last"
    try:
        vid = await asyncio.to_thread(resolve_id, arg)
        cs = await asyncio.to_thread(list_comments, vid)
    except Exception as e:
        await update.message.reply_text(f"error: {e}")
        return
    if not cs:
        await update.message.reply_text("Koi comment nahi.")
        return
    lines = [f"Comments on {vid}:"]
    for c in cs:
        lines.append(f"\n[{c['cid']}]\n{c['author']}: {c['text'][:200]}")
    await update.message.reply_text("\n".join(lines)[:4000])


async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if len(context.args) < 2:
        await update.message.reply_text("usage: /reply <commentId> <text>")
        return
    cid = context.args[0]
    text = " ".join(context.args[1:])
    try:
        await asyncio.to_thread(reply_comment, cid, text)
    except Exception as e:
        await update.message.reply_text(f"error: {e}")
        return
    await update.message.reply_text("reply sent.")


async def cancelreply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    context.user_data.pop("reply_to", None)
    await update.message.reply_text("reply cancel.")


async def downl(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if not context.args:
        await update.message.reply_text("usage: /downl <video url>")
        return
    url = context.args[0]
    msg = await update.message.reply_text("Downloading...")
    path = None
    d = None
    try:
        path, d = await asyncio.to_thread(download_url, url)
        size = os.path.getsize(path)
        if size > 50 * 1024 * 1024:
            await msg.edit_text("File 50MB se bada hai — Telegram pe nahi bhej sakti.")
            return
        with open(path, "rb") as f:
            await update.message.reply_video(
                video=InputFile(f, filename=os.path.basename(path)),
                caption="Downloaded",
                supports_streaming=True,
                read_timeout=180,
                write_timeout=180,
            )
        try:
            await msg.delete()
        except Exception:
            pass
    except Exception as e:
        try:
            await msg.edit_text(f"Failed: {str(e)[:300]}")
        except Exception:
            pass
    finally:
        if d:
            shutil.rmtree(d, ignore_errors=True)


async def on_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not q:
        return
    try:
        await q.answer()
    except Exception:
        pass
    if not is_admin(update):
        return
    data = q.data or ""
    if data.startswith("rep:"):
        cid = data[4:]
        context.user_data["reply_to"] = cid
        await q.message.reply_text(f"Reply likho (ya /cancelreply).\nComment id: {cid}")
    elif data.startswith("del:"):
        cid = data[4:]
        try:
            await asyncio.to_thread(remove_comment, cid)
            try:
                await q.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
            await q.message.reply_text("Comment removed.")
        except Exception as e:
            await q.message.reply_text(f"Remove failed: {e}")


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return
    cid = context.user_data.get("reply_to")
    if not cid:
        return
    text = (update.message.text or "").strip()
    if not text:
        return
    try:
        await asyncio.to_thread(reply_comment, cid, text)
        context.user_data.pop("reply_to", None)
        await update.message.reply_text("reply sent.")
    except Exception as e:
        await update.message.reply_text(f"error: {e}")


async def check_comments(context: ContextTypes.DEFAULT_TYPE):
    try:
        new = await asyncio.to_thread(fetch_new_comments)
    except Exception as e:
        print("comment poll error:", e, flush=True)
        return
    for n in new:
        div = "❋━━━━━━━━━━━━━━━━❊"
        text = (
            "🚫 <b>New Comment</b>\n"
            f"{div}\n"
            f"👤  <b>{html.escape(n['author'])}</b>\n"
            f"📝 {html.escape(n['text'])[:800]}\n\n"
            f"🎬 {html.escape(n['title'])[:120]}\n"
            f"🔗 https://youtu.be/{n['vid']}\n"
            f"{div}"
        )
        b1 = "rep:" + n["cid"]
        b2 = "del:" + n["cid"]
        kb = None
        if len(b1.encode()) <= 64 and len(b2.encode()) <= 64:
            kb = InlineKeyboardMarkup(
                [[
                    InlineKeyboardButton("💬 Reply", callback_data=b1),
                    InlineKeyboardButton("🗑 Remove", callback_data=b2),
                ]]
            )
        else:
            text += f"\n\nReply: /reply {n['cid']} <text>"
        try:
            await context.bot.send_message(
                chat_id=ADMIN_ID,
                text=text,
                parse_mode="HTML",
                reply_markup=kb,
                disable_web_page_preview=True,
            )
        except Exception as e:
            print("notify error:", e, flush=True)


def main():
    print("BOT STARTED", flush=True)
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("ping", ping))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("make", make))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CommandHandler("privacy", privacy))
    app.add_handler(CommandHandler("niche", niche))
    app.add_handler(CommandHandler("auto", auto))
    app.add_handler(CommandHandler("videos", videos))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("link", link))
    app.add_handler(CommandHandler("setprivacy", setprivacy))
    app.add_handler(CommandHandler("title", title))
    app.add_handler(CommandHandler("desc", desc))
    app.add_handler(CommandHandler("delete", delete))
    app.add_handler(CommandHandler("comments", comments))
    app.add_handler(CommandHandler("reply", reply))
    app.add_handler(CommandHandler("cancelreply", cancelreply))
    app.add_handler(CommandHandler("downl", downl))
    app.add_handler(CallbackQueryHandler(on_cb))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    if app.job_queue:
        app.job_queue.run_repeating(check_comments, interval=30, first=8)
    else:
        print("WARNING: job_queue unavailable (need python-telegram-bot[job-queue])", flush=True)
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
