# language: Python, file: bot.py, target: GitHub Actions (Telegram control)
import os
import requests
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0"))
GH_PAT = os.environ["GH_PAT"]
REPO = os.environ.get("GITHUB_REPO", "")
WF = os.environ.get("YT_WORKFLOW", "yt.yml")

API = "https://api.github.com"
H = {"Authorization": f"Bearer {GH_PAT}", "Accept": "application/vnd.github+json"}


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


def set_var(name: str, value: str):
    r = requests.put(
        f"{API}/repos/{REPO}/actions/variables/{name}",
        json={"name": name, "value": value},
        headers=H,
        timeout=30,
    )
    if r.status_code == 404:
        requests.post(
            f"{API}/repos/{REPO}/actions/variables",
            json={"name": name, "value": value},
            headers=H,
            timeout=30,
        )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    await update.message.reply_text(
        "YouTube auto-control ready\n\n"
        "/make [niche] - run now\n"
        "/status - last run\n"
        "/privacy public|unlisted|private\n"
        "/niche auto|vlog|educational|horror_story|tech\n"
        "/auto on|off - daily posting\n"
        "/ping"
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
    ok, txt = dispatch(niche=niche)
    if ok:
        extra = f" (niche={niche})" if niche else ""
        await update.message.reply_text(f"Job started{extra}. Result yahan aayega.")
    else:
        await update.message.reply_text(f"Dispatch failed: {txt[:200]}")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    run = latest_run()
    if not run:
        await update.message.reply_text("No runs yet.")
        return
    await update.message.reply_text(
        f"status: {run['status']}\n"
        f"conclusion: {run.get('conclusion') or '-'}\n"
        f"{run['html_url']}"
    )


async def privacy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if not context.args or context.args[0] not in ("public", "unlisted", "private"):
        await update.message.reply_text("usage: /privacy public|unlisted|private")
        return
    set_var("YT_PRIVACY", context.args[0])
    await update.message.reply_text(f"privacy set: {context.args[0]}")


async def niche(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    allowed = ("auto", "vlog", "educational", "horror_story", "tech")
    if not context.args or context.args[0] not in allowed:
        await update.message.reply_text("usage: /niche " + "|".join(allowed))
        return
    set_var("YT_NICHE", context.args[0])
    await update.message.reply_text(f"niche set: {context.args[0]}")


async def auto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await guard(update, context):
        return
    if not context.args or context.args[0] not in ("on", "off"):
        await update.message.reply_text("usage: /auto on|off")
        return
    set_var("YT_AUTO", context.args[0])
    await update.message.reply_text(f"daily auto: {context.args[0]}")


def main():
    print("BOT STARTED", flush=True)
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("ping", ping))
    app.add_handler(CommandHandler("id", id_cmd))
    app.add_handler(CommandHandler("make", make))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CommandHandler("privacy", privacy))
    app.add_handler(CommandHandler("niche", niche))
    app.add_handler(CommandHandler("auto", auto))
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
