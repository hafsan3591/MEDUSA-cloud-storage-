import os, io, json, time, sqlite3, threading, zipfile, shutil, logging
from pathlib import Path
from datetime import datetime, timezone
import requests
from flask import Flask, request, session, redirect, url_for, render_template, send_file, abort, flash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv

load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
GROUP_ID = os.getenv("GROUP_ID", "").strip()
ADMIN_ID = os.getenv("ADMIN_ID", "8728427543").strip()
SITE_PASSWORD = os.getenv("SITE_PASSWORD", "CHANGE-ME")
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
BACKUP_DIR = DATA_DIR / "backups"
DB_PATH = DATA_DIR / "cloud.db"
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "20"))
DAILY_BACKUP_HOURS = int(os.getenv("DAILY_BACKUP_HOURS", "24"))
for p in (DATA_DIR, UPLOAD_DIR, BACKUP_DIR): p.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET", "change-this-long-random-secret")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("medusa-cloud")
BOT_API = f"https://api.telegram.org/bot{BOT_TOKEN}" if BOT_TOKEN else ""

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS files(
          id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, stored TEXT NOT NULL,
          size INTEGER NOT NULL, uploaded_at TEXT NOT NULL, telegram_message_id INTEGER)""")
        c.execute("""CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)""")
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('last_backup','')")
init_db()

def tg(method, **kwargs):
    if not BOT_API: raise RuntimeError("BOT_TOKEN is not configured")
    r = requests.post(f"{BOT_API}/{method}", data=kwargs, timeout=180)
    r.raise_for_status()
    data = r.json()
    if not data.get("ok"): raise RuntimeError(data.get("description", "Telegram API error"))
    return data["result"]

def send_group_document(path, caption):
    with open(path, "rb") as f:
        result = tg("sendDocument", chat_id=GROUP_ID, document=f, caption=caption)
    try: tg("pinChatMessage", chat_id=GROUP_ID, message_id=result["message_id"], disable_notification=True)
    except Exception as e: log.warning("Could not pin backup: %s", e)
    return result

def make_backup():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = BACKUP_DIR / f"medusa_cloud_backup_{stamp}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        if DB_PATH.exists(): z.write(DB_PATH, "cloud.db")
        for p in UPLOAD_DIR.rglob("*"):
            if p.is_file(): z.write(p, str(Path("uploads") / p.relative_to(UPLOAD_DIR)))
    return out

def restore_zip(zip_path):
    # Validate archive paths before extracting.
    with zipfile.ZipFile(zip_path) as z:
        for n in z.namelist():
            dest = (DATA_DIR / n).resolve()
            if DATA_DIR.resolve() not in dest.parents and dest != DATA_DIR.resolve():
                raise ValueError("Invalid path in backup archive")
        temp = DATA_DIR / "restore_tmp"
        if temp.exists(): shutil.rmtree(temp)
        temp.mkdir()
        z.extractall(temp)
    if (temp / "uploads").exists():
        if UPLOAD_DIR.exists(): shutil.rmtree(UPLOAD_DIR)
        shutil.move(str(temp / "uploads"), str(UPLOAD_DIR))
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    if (temp / "cloud.db").exists():
        shutil.copy2(temp / "cloud.db", DB_PATH)
    shutil.rmtree(temp, ignore_errors=True)

def daily_backup_loop():
    while True:
        try:
            with db() as c:
                row = c.execute("SELECT value FROM settings WHERE key='last_backup'").fetchone()
            last = row["value"] if row else ""
            due = True
            if last:
                try: due = time.time() - float(last) >= DAILY_BACKUP_HOURS * 3600
                except ValueError: pass
            if due and BOT_TOKEN and GROUP_ID:
                path = make_backup()
                send_group_document(path, "☁️ MEDUSA CLOUD — Automatic 24-hour backup")
                with db() as c:
                    c.execute("UPDATE settings SET value=? WHERE key='last_backup'", (str(time.time()),))
        except Exception:
            log.exception("Scheduled backup failed")
        time.sleep(300)

def bot_poll_loop():
    offset = None
    while True:
        try:
            params = {"timeout": 25, "allowed_updates": json.dumps(["message"])}
            if offset is not None: params["offset"] = offset
            r = requests.get(f"{BOT_API}/getUpdates", params=params, timeout=35)
            r.raise_for_status()
            for upd in r.json().get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message", {})
                chat = msg.get("chat", {})
                sender = msg.get("from", {})
                if str(chat.get("id")) != GROUP_ID or str(sender.get("id")) != ADMIN_ID: continue
                text = (msg.get("text") or msg.get("caption") or "").strip().lower()
                if text.startswith("/backup"):
                    try:
                        p = make_backup()
                        send_group_document(p, "📦 MEDUSA CLOUD — Manual backup")
                        tg("sendMessage", chat_id=GROUP_ID, text="✅ Backup তৈরি হয়েছে এবং পিন করার চেষ্টা করা হয়েছে।")
                    except Exception as e:
                        tg("sendMessage", chat_id=GROUP_ID, text=f"❌ Backup failed: {e}")
                elif text.startswith("/restore"):
                    doc = msg.get("document")
                    if not doc and msg.get("reply_to_message"):
                        doc = msg["reply_to_message"].get("document")
                    if not doc:
                        tg("sendMessage", chat_id=GROUP_ID, text="Restore করতে backup ZIP-এ reply দিয়ে /restore লিখুন।")
                        continue
                    try:
                        info = tg("getFile", file_id=doc["file_id"])
                        file_path = info["file_path"]
                        dl = requests.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}", timeout=180)
                        dl.raise_for_status()
                        temp_zip = BACKUP_DIR / "restore_from_telegram.zip"
                        temp_zip.write_bytes(dl.content)
                        restore_zip(temp_zip)
                        tg("sendMessage", chat_id=GROUP_ID, text="✅ Restore complete. Website data restored.")
                    except Exception as e:
                        log.exception("Restore failed")
                        tg("sendMessage", chat_id=GROUP_ID, text=f"❌ Restore failed: {e}")
        except Exception:
            log.exception("Bot polling error")
            time.sleep(5)

@app.before_request
def protect():
    if request.endpoint in ("login", "static") or session.get("logged_in"): return
    return redirect(url_for("login"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password") == SITE_PASSWORD:
            session["logged_in"] = True
            return redirect(url_for("index"))
        flash("ভুল পাসওয়ার্ড। আবার চেষ্টা করুন।")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/")
def index():
    with db() as c:
        rows = c.execute("SELECT * FROM files ORDER BY id DESC").fetchall()
    total = sum(x["size"] for x in rows)
    return render_template("index.html", files=rows, total=total, max_mb=MAX_UPLOAD_MB)

@app.route("/upload", methods=["POST"])
def upload():
    items = request.files.getlist("files")
    if not items or not any(x.filename for x in items):
        flash("আগে ফাইল নির্বাচন করুন।"); return redirect(url_for("index"))
    for f in items:
        if not f.filename: continue
        original = secure_filename(f.filename) or "upload.bin"
        stored = f"{int(time.time()*1000)}_{original}"
        path = UPLOAD_DIR / stored
        f.save(path)
        msg_id = None
        try:
            if BOT_TOKEN and GROUP_ID:
                with open(path, "rb") as fd:
                    res = tg("sendDocument", chat_id=GROUP_ID, document=fd,
                             caption=f"☁️ MEDUSA CLOUD UPLOAD\n📄 {original}\n👤 Admin website")
                msg_id = res.get("message_id")
        except Exception:
            log.exception("Telegram upload forwarding failed")
            flash(f"{original} সাইটে সেভ হয়েছে, কিন্তু Telegram group-এ পাঠানো যায়নি।")
        with db() as c:
            c.execute("INSERT INTO files(name,stored,size,uploaded_at,telegram_message_id) VALUES(?,?,?,?,?)",
                      (original, stored, path.stat().st_size, datetime.now().isoformat(timespec="seconds"), msg_id))
    flash("Upload complete.")
    return redirect(url_for("index"))

@app.route("/download/<int:file_id>")
def download(file_id):
    with db() as c: row = c.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row: abort(404)
    p = UPLOAD_DIR / row["stored"]
    if not p.exists(): abort(404)
    return send_file(p, as_attachment=True, download_name=row["name"])

@app.route("/view/<int:file_id>")
def view(file_id):
    with db() as c: row = c.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
    if not row: abort(404)
    p = UPLOAD_DIR / row["stored"]
    if not p.exists(): abort(404)
    return send_file(p, as_attachment=False, download_name=row["name"])

@app.route("/delete/<int:file_id>", methods=["POST"])
def delete(file_id):
    with db() as c:
        row = c.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        if row:
            (UPLOAD_DIR / row["stored"]).unlink(missing_ok=True)
            c.execute("DELETE FROM files WHERE id=?", (file_id,))
    flash("ফাইল মুছে ফেলা হয়েছে।")
    return redirect(url_for("index"))

@app.route("/backup", methods=["POST"])
def web_backup():
    try:
        p = make_backup()
        if BOT_TOKEN and GROUP_ID: send_group_document(p, "📦 MEDUSA CLOUD — Website manual backup")
        return send_file(p, as_attachment=True, download_name=p.name)
    except Exception as e:
        flash(f"Backup failed: {e}"); return redirect(url_for("index"))

if BOT_TOKEN and GROUP_ID:
    threading.Thread(target=bot_poll_loop, daemon=True).start()
    threading.Thread(target=daily_backup_loop, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")))
