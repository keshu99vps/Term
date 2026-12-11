import hmac, html, io, json, os, pty, re, select, signal, termios, threading, time, uuid
import zipfile
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

TOKEN = os.environ.pop("BOT_TOKEN", "9167901014:AAFHeA83gu0yHeNlJI2mL2s-Q5ZFbOb2T8M")
OWNERS = [int(x) for x in os.environ.pop("OWNER_ID", "5843804838,8838838354,7641574827").split(",") if x.strip()]
ADMIN = OWNERS[0]             # backups go only to the first ID
current = ADMIN               # shell output goes to whoever typed last
PASSWORD = os.environ.pop("BOT_PASSWORD", "wolfown").encode()
IDLE_LOCK = 30 * 60           # lock after 30 min without a message from you
MAX_TRIES, BLOCK = 5, 15 * 60
unlocked_until, blocked_until, tries = {}, {}, {}   # per user
API = f"https://api.telegram.org/bot{TOKEN}/"
ANSI = re.compile(r"\x1b\][^\x07]*\x07|\x1b\[[0-?]*[ -/]*[@-~]|\x1b.")
KEYS = {"/ctrlc": b"\x03", "/ctrld": b"\x04", "/ctrlz": b"\x1a",
        "/enter": b"\n", "/tab": b"\t", "/esc": b"\x1b"}

shell_pid = shell_fd = None
lock = threading.Lock()
last_poll = time.time()

LINE = "── ⋆⋅𖤓⋅⋆ ──"
WELCOME = f"""𓂃 {LINE} 𓂃
꧁•⊹٭ <b>𝐖ᴏʟꜰ 𝐕ᴘꜱ</b> ٭⊹•꧂
⋆꙳❅ <b>W O L F   V P S</b> ❅꙳⋆
✦•┈๑⋅⋯ ⋯⋅๑┈•✦

⚡︎ ミ★ <b>𝐒ʜᴇʟʟ</b> ★彡
<b>𝐓ʏᴘᴇ 𝐀ɴʏ 𝐂ᴏᴍᴍᴀɴᴅ 𝐎ʀ 𝐀ɴꜱᴡᴇʀ</b>
/ctrlc /ctrld /ctrlz
/enter /tab /esc /reset

𐂂 ミ★ <b>𝐅ɪʟᴇꜱ</b> ★彡
<b>𝐒ᴇɴᴅ 𝐀ɴʏ 𝐅ɪʟᴇ 𝐓ᴏ 𝐔ᴘʟᴏᴀᴅ</b>
/get name ˚ /edit name

❆ ミ★ <b>𝐁ᴀᴄᴋᴜᴘ</b> ★彡
/backup ˚ /restore ˚ /cancel

✎ ミ★ <b>𝐋ᴏᴄᴋ</b> ★彡
/logout

{LINE}
¸.·✩·.¸¸.·¯⍣✩ ⓌⓄⓁⒻ ✩⍣¯·.¸¸.·✩·.¸"""

SMALL = dict(zip("abcdefghijklmnopqrstuvwxyz", "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ"))

def fancy(text):
    """Bold first letter + small caps; /commands stay typeable."""
    def style(word):
        if word.startswith("/"):
            return word
        out, first = "", True
        for c in word:
            low = c.lower()
            if low not in SMALL:
                out += c
                continue
            out += chr(0x1D400 + ord(low) - 97) if first else SMALL[low]
            first = False
        return out
    return " ".join(style(w) for w in text.split(" "))

ROWS = [
    [("🔑 Login", "/login"), ("🔒 Logout", "/logout")],
    [("⛔ Ctrl+C", "/ctrlc"), ("↩️ Enter", "/enter"), ("⇥ Tab", "/tab")],
    [("Ctrl+D", "/ctrld"), ("Ctrl+Z", "/ctrlz"), ("Esc", "/esc")],
    [("📥 Get file", "/get"), ("✏️ Edit file", "/edit")],
    [("💾 Backup", "/backup"), ("♻️ Restore", "/restore")],
    [("🔄 Reset", "/reset"), ("❌ Cancel", "/cancel")],
    [("📖 How to use", "/howto"), ("🏠 Menu", "/help")],
]
BUTTONS = {name: command for row in ROWS for label, command in row
           for name in (label, fancy(label))}
KEYBOARD = {"keyboard": [[{"text": fancy(label)} for label, _ in row] for row in ROWS],
            "resize_keyboard": True, "is_persistent": True}
asked = {}        # user -> command waiting for a password or file name
HOWTO = f"""꧁ <b>𝐇ᴏᴡ 𝐓ᴏ 𝐔ꜱᴇ</b> ꧂
{LINE}

ミ★ <b>1. 𝐔ɴʟᴏᴄᴋ</b> ★彡
🔑 Login dabao, phir password bhejo

ミ★ <b>2. 𝐂ᴏᴍᴍᴀɴᴅ 𝐂ʜᴀʟᴀᴏ</b> ★彡
Bas likh ke bhejo, jaise ls ya pip install requests
y/n puche to y bhejo
Atak jaye to /ctrlc

ミ★ <b>3. 𝐅ɪʟᴇ 𝐃ᴀʟᴏ</b> ★彡
Koi bhi file bhejo (20 MB tak)
/get name se wapas lo
/edit name, phir nayi file bhejo

ミ★ <b>4. 𝐁ᴀᴄᴋᴜᴘ</b> ★彡
Auto har 6 ghante, ya /backup
Wapas lane ke liye /restore
(sirf admin)

ミ★ <b>5. 𝐁ᴀɴᴅ 𝐊ᴀʀᴏ</b> ★彡
/logout

{LINE}"""

def on_button(query):
    """Show the guide when the How to use button is tapped."""
    call("answerCallbackQuery", {"callback_query_id": query["id"]})
    if query["from"]["id"] in OWNERS and query.get("data") == "howto":
        send(HOWTO, query["from"]["id"])

def call(method, data, ctype="application/json"):
    if ctype == "application/json":
        data = json.dumps(data).encode()
    req = urllib.request.Request(API + method, data, {"Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=70) as r:
        return json.load(r)["result"]

def send(text, chat=None, button=False, inline=False):
    extra = {"reply_markup": KEYBOARD} if button else {}
    if inline:
        extra = {"reply_markup": {"inline_keyboard": [[
            {"text": fancy("📖 How to use"), "callback_data": "howto"}]]}}
    call("sendMessage", {**extra, "chat_id": chat or current, "text": text, "parse_mode": "HTML"})

def send_document(name, content, caption="", chat=None):
    b = uuid.uuid4().hex
    name = name.replace('"', "_").replace("\r", "_").replace("\n", "_")
    body = b""
    for key, value in (("chat_id", chat or current), ("caption", caption),
                       ("disable_notification", "true")):
        body += (f'--{b}\r\nContent-Disposition: form-data; name="{key}"'
                 f'\r\n\r\n{value}\r\n').encode()
    body += (f'--{b}\r\nContent-Disposition: form-data; name="document"; '
             f'filename="{name}"\r\n'
             'Content-Type: application/octet-stream\r\n\r\n').encode()
    body += content + f"\r\n--{b}--\r\n".encode()
    return call("sendDocument", body, f"multipart/form-data; boundary={b}")

def send_file(content):
    send_document("output.txt", content)

def start_shell():
    global shell_pid, shell_fd
    clean = {k: v for k, v in os.environ.items() if not k.startswith("RENDER")}
    env = dict(clean, TERM="dumb", PS1=r"\u@wolf-vps:\w\$ ",
               PAGER="cat", SYSTEMD_PAGER="cat", GIT_PAGER="cat")
    pid, fd = pty.fork()
    if pid == 0:
        attr = termios.tcgetattr(0)
        attr[3] &= ~termios.ECHO          # don't repeat your message back
        termios.tcsetattr(0, termios.TCSANOW, attr)
        os.chdir(os.path.expanduser("~"))
        os.execvpe("bash", ["bash", "--norc", "--noprofile", "--noediting", "-i"], env)
    shell_pid, shell_fd = pid, fd

def reset_shell():
    with lock:
        try:
            os.killpg(shell_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(shell_pid, 0)
        os.close(shell_fd)
        start_shell()

def flush(data):
    text = ANSI.sub("", data.decode(errors="replace")).replace("\r\n", "\n")
    text = text.replace("\r", "\n").strip()
    if not text or time.time() > unlocked_until.get(current, 0):
        return                # nothing is shown while locked
    try:
        if len(text) <= 3500:
            send(f"<pre>{html.escape(text)}</pre>")
        else:
            send_file(text.encode())
    except Exception as e:
        print("send:", type(e).__name__, e, flush=True)

def reader():
    """Collect shell output, send it after a short pause (or every 3s)."""
    buf, since = b"", 0
    while True:
        chunk, dead = b"", False
        with lock:
            fd = shell_fd
            try:
                if select.select([fd], [], [], 0.2)[0]:
                    chunk = os.read(fd, 65536)
                    dead = not chunk
            except OSError:
                dead = True
        if chunk:
            since = since or time.time()
            buf = (buf + chunk)[-5_000_000:]
        if buf and (not chunk or time.time() - since > 3):
            flush(buf)
            buf, since = b"", 0
        if dead:                      # you typed `exit`
            reset_shell()
        time.sleep(0.05)

def authorised(msg, text):
    """Handle /login and /logout; return True if the message may run."""
    user, now = msg["from"]["id"], time.time()
    word, _, rest = text.partition(" ")
    if word == "/login":
        try:                  # remove the password from the chat
            call("deleteMessage", {"chat_id": user,
                                   "message_id": msg["message_id"]})
        except Exception:
            send(fancy("Could not delete that message. Delete it yourself."), user)
        if now < blocked_until.get(user, 0):
            send(fancy("✧ Too many wrong tries. Wait 15 minutes."), user)
        elif hmac.compare_digest(rest.lower().encode(), PASSWORD.lower()):
            tries[user], unlocked_until[user] = 0, now + IDLE_LOCK
            send(f"꧁ <b>𝐔ɴʟᴏᴄᴋᴇᴅ</b> ꧂\n<b>𝐖ᴇʟᴄᴏᴍᴇ 𝐓ᴏ 𝐖ᴏʟꜰ 𝐕ᴘꜱ</b>\n{LINE}\n/help", user, button=True)
            send(WELCOME, user, inline=True)
        else:
            tries[user] = tries.get(user, 0) + 1
            if tries[user] >= MAX_TRIES:
                tries[user], blocked_until[user] = 0, now + BLOCK
            send(fancy("✧ Wrong password"), user)
        return False
    if text == "/logout":
        unlocked_until[user] = 0
        send("❆ <b>𝐋ᴏᴄᴋᴇᴅ</b> ❆", user)
        return False
    if now > unlocked_until.get(user, 0):
        send(f"꧁ <b>𝐖ᴏʟꜰ 𝐕ᴘꜱ</b> ꧂\n<b>𝐋ᴏᴄᴋᴇᴅ</b> 𖤓\n{LINE}\n/login yourpassword", user, button=True)
        return False
    unlocked_until[user] = now + IDLE_LOCK
    return True

# ---------- files, backup, restore ----------
HOME = os.path.expanduser("~")
GET_LIMIT, SEND_LIMIT = 20 * 1024 * 1024, 50 * 1024 * 1024   # Telegram limits
BACKUP_EVERY = 6 * 3600
TAG = "WOLF-BACKUP"
MARKER = "/tmp/.wolf-restored"
SKIP_DIRS = {".cache", "__pycache__", "node_modules", ".npm"}
DEFAULT_FILES = {".bashrc", ".profile", ".wget-hsts"}
backup_lock = threading.Lock()
can_replace = False       # True once the old backup is safely on this disk
pending = None            # set by /edit and /restore

def attachment(msg):
    """Return (file_id, name, size) for any kind of file, or None."""
    for kind, ext in (("document", ""), ("video", ".mp4"), ("audio", ".mp3"),
                      ("voice", ".ogg"), ("animation", ".mp4"),
                      ("video_note", ".mp4"), ("photo", ".jpg")):
        f = msg.get(kind)
        if f:
            f = f[-1] if kind == "photo" else f
            name = os.path.basename(f.get("file_name") or "")
            if name in ("", ".", ".."):
                name = f"{kind}_{msg['message_id']}{ext}"
            return f["file_id"], name, f.get("file_size", 0)

def download(file_id):
    path = call("getFile", {"file_id": file_id})["file_path"]
    url = f"https://api.telegram.org/file/bot{TOKEN}/{path}"
    with urllib.request.urlopen(url, timeout=70) as r:
        return r.read()

def shell_path(name):
    """Resolve a name against the folder the shell is currently in."""
    cwd = os.readlink(f"/proc/{shell_pid}/cwd")
    return os.path.join(cwd, os.path.expanduser(name))

def free_name(path):
    stem, ext = os.path.splitext(path)
    n, new = 1, path
    while os.path.lexists(new):
        new = f"{stem}_{n}{ext}"
        n += 1
    return new

def make_zip():
    """Zip the home folder; return (bytes, number of your files)."""
    buf, count = io.BytesIO(), 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(HOME):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in files:
                p = os.path.join(root, f)
                if os.path.islink(p) or not os.path.isfile(p):
                    continue
                if os.path.getsize(p) > 200 * 1024 * 1024:
                    raise ValueError(f"{p} is too big to back up")
                try:
                    z.write(p, os.path.relpath(p, HOME))
                    count += f not in DEFAULT_FILES
                except FileNotFoundError:
                    pass
    return buf.getvalue(), count

def unzip_home(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            path = z.extract(info, HOME)      # blocks ../ and absolute paths
            mode = (info.external_attr >> 16) & 0o777
            if mode and not info.is_dir():
                os.chmod(path, mode)          # keep scripts executable

def pinned_backup():
    msg = call("getChat", {"chat_id": ADMIN}).get("pinned_message") or {}
    ours = msg.get("from", {}).get("is_bot") and "document" in msg
    return msg if ours and msg.get("caption", "").startswith(TAG) else None

def backup(manual=False, force=False):
    with backup_lock:
        if not (can_replace or force):
            if manual:
                send("The last backup is not restored yet, so I won't replace "
                     "it. Use /restore, or /backup force to overwrite.", ADMIN)
            return
        data, count = make_zip()
        if not count:
            if manual:
                send("Nothing to back up in " + html.escape(HOME), ADMIN)
            return
        if len(data) > GET_LIMIT:
            send("Backup is over 20 MB, so it could not be restored. Old backup "
                 "kept. Delete or /get large files.", ADMIN)
            return
        old = pinned_backup()
        stamp = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
        new = send_document("backup.zip", data, f"{TAG} {stamp}, {count} files",
                            chat=ADMIN)
        call("pinChatMessage", {"chat_id": ADMIN, "disable_notification": True,
                                "message_id": new["message_id"]})
        if old:                                # only after the new one is safe
            try:
                call("deleteMessage", {"chat_id": ADMIN,
                                       "message_id": old["message_id"]})
            except Exception as e:
                print("old backup not deleted:", e, flush=True)

def allow_replace():
    global can_replace
    can_replace = True
    open(MARKER, "w").close()

def auto_restore():
    if os.path.exists(MARKER):                 # same disk, nothing was lost
        return allow_replace()
    try:
        msg = pinned_backup()
        if msg:
            unzip_home(download(msg["document"]["file_id"]))
            send(fancy("❆ Restarted: files restored from the last backup."), ADMIN)
        allow_replace()
    except Exception as e:
        print("restore:", type(e).__name__, e, flush=True)
        try:
            send("Auto restore failed. Old backup is kept. Use /restore.", ADMIN)
        except Exception as e:      # e.g. admin has not pressed Start yet
            print("restore notice:", e, flush=True)

def auto_backup():
    while True:
        time.sleep(BACKUP_EVERY)
        try:
            backup()
        except Exception as e:
            print("backup:", type(e).__name__, e, flush=True)
            try:
                send("Auto backup failed: " + html.escape(str(e)), ADMIN)
            except Exception:
                pass

def receive(msg):
    global pending
    file_id, name, size = attachment(msg)
    if size > GET_LIMIT:
        send(fancy("Too big: Telegram lets bots download only up to 20 MB."))
        return
    action, pending = pending, None
    data = download(file_id)
    if action == ("restore",):
        unzip_home(data)
        allow_replace()
        send(fancy("❆ Restored into ") + html.escape(HOME))
        return
    path = action[1] if action else free_name(shell_path(name))
    with open(path, "wb") as f:       # keeps permissions when replacing
        f.write(data)
    send(fancy("✎ Replaced " if action else "𐂂 Saved ") + html.escape(path))

def file_command(text):
    """Handle file commands; return True if text was one of them."""
    global pending
    word, _, arg = text.partition(" ")
    arg = arg.strip()
    if word in ("/backup", "/restore") and current != ADMIN:
        send(fancy("Only the first ID can use this."))
        return True
    if word == "/get" and arg:
        path = shell_path(arg)
        if not os.path.isfile(path):
            send(fancy("No such file. For a folder, zip it first."))
        elif os.path.getsize(path) > SEND_LIMIT:
            send(fancy("Too big: the limit is 50 MB."))
        else:
            with open(path, "rb") as f:
                send_document(os.path.basename(path), f.read())
    elif word == "/edit" and arg:
        path = shell_path(arg)
        if os.path.isfile(path):
            pending = ("edit", path)
            send(fancy("Send the new file to replace ") + html.escape(path)
                 + "\n/cancel")
        else:
            send(fancy("No such file."))
    elif word == "/restore":
        pending = ("restore",)
        send(fancy("Send the backup.zip. /cancel to stop."))
    elif word == "/backup":
        backup(manual=True, force=arg == "force")
    elif word == "/cancel":
        pending = None
        send(fancy("Cancelled."))
    elif word in ("/get", "/edit"):
        asked[current] = word
        send(fancy("File ka naam bhejo"))
    else:
        return False
    return True

def keep_awake():
    """Ping our own public URL to stay awake."""
    url = os.environ.get("RENDER_EXTERNAL_URL")
    while url:
        time.sleep(300)
        try:
            urllib.request.urlopen(url, timeout=30).close()
        except Exception as e:
            print("ping:", e, flush=True)

def watchdog(threads):
    """Exit if any part dies or hangs; the host then restarts the service."""
    while True:
        time.sleep(30)
        if not all(t.is_alive() for t in threads) or time.time() - last_poll > 180:
            print("unhealthy, restarting", flush=True)
            os._exit(1)

def handle(msg):
    if msg.get("from", {}).get("id") not in OWNERS or msg["chat"]["type"] != "private":
        return
    is_file = attachment(msg) is not None
    if not is_file and ("text" not in msg or "forward_origin" in msg):
        return                         # forwarded text is never run
    user, text = msg["from"]["id"], msg.get("text", "")
    waiting = asked.pop(user, None)
    if text in BUTTONS:
        text = BUTTONS[text]
    elif waiting and text and text not in BUTTONS.values():
        text = f"{waiting} {text}"     # the password or name we asked for
    if text == "/howto":
        send(HOWTO, user, button=True)
        return
    if text == "/login":
        asked[user] = "/login"
        send(fancy("🔑 Password bhejo"), user)
        return
    if not authorised(msg, text):
        return
    global current, pending
    if current != msg["from"]["id"]:
        current, pending = msg["from"]["id"], None
    try:
        if is_file:
            receive(msg)
            return
        if file_command(text):
            return
    except Exception as e:
        send("Failed: " + html.escape(f"{type(e).__name__}: {e}"))
        return
    if text in ("/start", "/help"):
        send(WELCOME, inline=True)
    elif text == "/reset":
        reset_shell()
        send(fancy("⚡︎ New shell started"), button=True)
    elif text in KEYS:
        os.write(shell_fd, KEYS[text])
    else:
        os.write(shell_fd, text.encode() + b"\n")

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(b"ok")
    do_HEAD = do_GET
    def log_message(self, *args):
        pass

def main():
    global last_poll
    start_shell()
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), Health)
    web = threading.Thread(target=server.serve_forever, daemon=True)
    web.start()
    threading.Thread(target=keep_awake, daemon=True).start()
    offset = None
    while offset is None:             # never re-run old messages
        try:
            old = call("getUpdates", {"offset": -1, "timeout": 0})
            offset = old[-1]["update_id"] + 1 if old else 0
        except Exception as e:
            print("startup:", e, flush=True)
            time.sleep(5)
    auto_restore()
    threading.Thread(target=auto_backup, daemon=True).start()
    out = threading.Thread(target=reader, daemon=True)
    out.start()
    last_poll = time.time()
    threading.Thread(target=watchdog, args=([web, out],), daemon=True).start()
    print("ready", flush=True)
    while True:
        last_poll = time.time()
        try:
            for u in call("getUpdates", {"offset": offset, "timeout": 50,
                                         "allowed_updates": ["message", "callback_query"]}):
                offset = u["update_id"] + 1
                last_poll = time.time()
                if "message" in u:
                    handle(u["message"])
                elif "callback_query" in u:
                    on_button(u["callback_query"])
        except Exception as e:
            print("poll:", e, flush=True)
            time.sleep(5)

if __name__ == "__main__":
    main()
