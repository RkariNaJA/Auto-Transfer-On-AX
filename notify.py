# Run log, lock file, Telegram messages and crash handling.
# Also holds the run state the summary / crash message need: main.py fills
# run_created / run_failed / current_record, ax_steps.open_ax() sets app.
import atexit
import ctypes
import json
import os
import sys
import time
import traceback
import urllib.parse
import urllib.request

from config import (LOG_DIR, INS_DATE, UPD_DATE, AX_CLOSE_AT_END, AX_WINDOW_TITLE_RE,
                    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_TOPIC_ID,
                    TELEGRAM_EMPTY_RUNS)

START_TIME = time.time()
run_created = []   # Records created in AX during this run
run_failed = []    # (record, error) for entries that failed
app = None               # AX Application, set once AX is started
current_record = None    # Record being processed when a crash happens

# ── Run log: copy all console output to Data/Log/run_YYYY-MM-DD.txt ──
# On a server nobody watches the console, so this is where to look afterwards.
class _Tee:
    def __init__(self, stream, file):
        self.stream, self.file = stream, file
    def write(self, text):
        self.stream.write(text)
        self.file.write(text)
        self.file.flush()
    def flush(self):
        self.stream.flush()
        self.file.flush()
    def __getattr__(self, name):
        return getattr(self.stream, name)

def start_run_log():
    # Console may be cp1252 when output is redirected; "►" etc. would crash print()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    os.makedirs(LOG_DIR, exist_ok=True)
    run_log = open(os.path.join(LOG_DIR, f"run_{time.strftime('%Y-%m-%d')}.txt"),
                   "a", encoding="utf-8")
    run_log.write(f"\n===== Run started {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    sys.stdout = _Tee(sys.stdout, run_log)
    sys.stderr = _Tee(sys.stderr, run_log)

# ── Lock file: only one run at a time ──────────────
# A second run (manual, or a schedule while the first is still busy) would
# work on the same records and create duplicates.
LOCK_FILE = os.path.join(LOG_DIR, "run.lock")

def _process_alive(pid):
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == 259                                          # STILL_ACTIVE

def _take_lock():
    for _ in range(2):
        try:
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()} {time.strftime('%Y-%m-%d %H:%M:%S')}".encode())
            os.close(fd)
            return
        except FileExistsError:
            try:
                pid = int(open(LOCK_FILE).read().split()[0])
            except Exception:
                pid = 0
            if pid and _process_alive(pid):
                raise SystemExit(f"Another run is still busy (PID {pid}, {LOCK_FILE}) - "
                                 "not starting a second one.")
            print(f"Removing stale lock file from a run that ended (PID {pid})")
            os.remove(LOCK_FILE)
    raise SystemExit(f"Could not create the lock file {LOCK_FILE}")

def _release_lock():
    try:
        if int(open(LOCK_FILE).read().split()[0]) == os.getpid():
            os.remove(LOCK_FILE)
    except Exception:
        pass

def take_lock():
    _take_lock()
    atexit.register(_release_lock)

# ── Telegram ──────────────────────────────────────
def send_telegram(text):
    """Send a message to the Telegram group. Never stops the script."""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram not configured - no notification sent.")
        return
    payload = {"chat_id": TELEGRAM_CHAT_ID, "text": text[:4000]}  # Limit 4096
    if TELEGRAM_TOPIC_ID:
        payload["message_thread_id"] = TELEGRAM_TOPIC_ID
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            data=urllib.parse.urlencode(payload).encode())
        json.load(urllib.request.urlopen(req, timeout=15))
        print("Telegram notification sent.")
        return True
    except Exception as e:
        # str(e) never contains the token for HTTP errors; keep it that way
        print(f"WARNING: Telegram notification failed: {type(e).__name__}")
        return False

MAX_INVALID_LINES = 20   # Keep the message under Telegram's 4096-char limit

# ── [FIX #2 Telegram on empty runs] Only send when there is news ──
# Hourly runs would send "Created: 0" up to 16 times a day, and repeat the same
# "Can't create" groups every hour. A summary is now sent only when:
#   • this run created or failed something, or
#   • there is a "Can't create" group not reported yet today, or
#   • it is the first message of the day (daily "still alive" check-in).
# What was sent today is kept in Data\Log\telegram_state.json (resets each day).
TELEGRAM_STATE_FILE = os.path.join(LOG_DIR, "telegram_state.json")

def _invalid_key(item):
    grp, po, reason = item
    return f"{grp}|{po}|{reason}"

def _load_telegram_state():
    """[FIX #2] Today's Telegram state: {"date", "sent", "invalid": [keys]}.
    A file from an earlier day (or none / broken) = fresh state."""
    today = time.strftime("%Y-%m-%d")
    try:
        with open(TELEGRAM_STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)
        if state.get("date") == today:
            return state
    except Exception:
        pass
    return {"date": today, "sent": False, "invalid": []}

def _save_telegram_state(state):
    """[FIX #2] Remember what was sent today. Never stops the script."""
    try:
        with open(TELEGRAM_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
    except Exception as e:
        print(f"WARNING: could not save {TELEGRAM_STATE_FILE}: {type(e).__name__}")

def send_summary(skipped, invalid=()):
    """Run summary to Telegram - only when there is news ([FIX #2], see above).
    invalid = [(group, po, reason)]: groups that can't be created until the
    data in ERP is fixed - listed so someone acts on them."""
    state = _load_telegram_state()
    new_invalid = [i for i in invalid if _invalid_key(i) not in state["invalid"]]
    first_today = not state["sent"]
    if not (run_created or run_failed or new_invalid or first_today):
        if TELEGRAM_EMPTY_RUNS:
            send_empty_run(skipped, invalid)
        else:
            print("Telegram: nothing new in this run - no message "
                  "(already sent today; only news is sent)")
        return
    minutes = (time.time() - START_TIME) / 60
    icon = "⚠️" if run_failed or invalid else "✅"
    lines = [
        f"{icon} Transfer Raw Material - run finished",
        f"🕒 {time.strftime('%Y-%m-%d %H:%M', time.localtime(START_TIME))} "
        f"→ {time.strftime('%H:%M')} ({minutes:.0f} min)",
        f"Created: {len(run_created)} | Failed: {len(run_failed)} | "
        f"Skipped (already in AX): {skipped} | Can't create: {len(invalid)}",
    ]
    if INS_DATE:
        lines.insert(2, f"📅 Bookings of {INS_DATE}")
    if run_created:
        lines.append("\nCreated:")
        lines += [f"• {d['group']} / {d['po']} - {len(d['jobnumber'].split(','))} job(s)"
                  for d in run_created]
    if run_failed:
        lines.append("\nFailed:")
        lines += [f"• {d['group']} / {d['po']} - {err[:100]}" for d, err in run_failed]
    if invalid:
        lines.append("\nCan't create (fix the data in ERP):")
        lines += [f"• {grp} / {po} - {reason}"
                  for grp, po, reason in invalid[:MAX_INVALID_LINES]]
        if len(invalid) > MAX_INVALID_LINES:
            lines.append(f"… and {len(invalid) - MAX_INVALID_LINES} more - see the run log")
    if not (run_created or run_failed or new_invalid):
        # [FIX #2] Only sent because it is the first message of the day
        lines.append("\n💤 Nothing new - daily check-in: the bot is running. "
                     "Later runs today only send a message when there is news.")
    if send_telegram("\n".join(lines)):
        state["sent"] = True
        state["invalid"] = sorted(set(state["invalid"]) | {_invalid_key(i) for i in invalid})
        _save_telegram_state(state)

def send_empty_run(skipped, invalid=()):
    """[EMPTY RUN MESSAGE] Short "nothing to do" message for a run with no news
    (nothing created / failed, no new Can't-create group). Only when
    TELEGRAM_EMPTY_RUNS is on. "Can't create" groups were already listed in
    an earlier message today, so only their count is shown here."""
    lines = [
        "💤 Transfer Raw Material - nothing to do",
        f"🕒 {time.strftime('%Y-%m-%d %H:%M', time.localtime(START_TIME))}",
    ]
    if INS_DATE:
        lines.append(f"📅 Bookings of {INS_DATE}")
    if UPD_DATE:
        lines.append(f"📅 Updated + picked on {UPD_DATE}")
    lines.append(f"No new rows to create. Skipped (already in AX): {skipped}"
                 + (f" | Can't create: {len(invalid)} (listed earlier today)" if invalid else ""))
    send_telegram("\n".join(lines))

def send_screen_alert(problems, waiting):
    """[SCREEN CHECK] The screen check failed BEFORE AX was started, so nothing
    was done in AX. Sent every run while records are waiting and the screen
    is not usable - it needs someone to fix the server session."""
    lines = [
        "⚠️ Transfer Raw Material - run skipped: screen not ready",
        f"🕒 {time.strftime('%Y-%m-%d %H:%M')}",
        f"{waiting} record(s) waiting - nothing was done in AX.",
        *[f"• {p}" for p in problems],
        "The next scheduled run tries again.",
    ]
    send_telegram("\n".join(lines))

# ── Crash: tell Telegram, close AX on a server ────
# Without this an unattended crash goes unnoticed (the summary is only sent at
# Done!). SystemExit (normal stops like "nothing to do") is not a crash.
def close_ax():
    """Close the AX client this run started; kill it if it doesn't close."""
    if app is None:
        return
    try:
        app.window(title_re=AX_WINDOW_TITLE_RE).close()
        for _ in range(40):                       # up to ~20 s
            if not app.is_process_running():
                print("AX 2012 closed!")
                return
            time.sleep(0.5)
    except Exception:
        pass
    try:
        app.kill()
        print("AX 2012 did not close by itself - process ended.")
    except Exception as e:
        print(f"WARNING: could not close AX: {type(e).__name__}")

def on_crash(exc_type, exc, tb):
    traceback.print_exception(exc_type, exc, tb)   # Console + run log as usual
    where = (f"{current_record['group']} / {current_record['po']}"
             if current_record else "before the first record")
    stopped = "stopped by user" if exc_type is KeyboardInterrupt else "CRASHED"
    if exc_type.__name__ == "ScreenNotReady":
        # [SCREEN CHECK] screen_check.ensure_ready() stopped the run mid-way
        stopped = "stopped: screen not ready (locked / disconnected?)"
    lines = [
        f"❌ Transfer Raw Material - {stopped}",
        f"🕒 {time.strftime('%Y-%m-%d %H:%M')} at {where}",
        f"{exc_type.__name__}: {str(exc)[:300]}",
        f"Created before the {'stop' if exc_type is KeyboardInterrupt else 'crash'}: "
        f"{len(run_created)} | Failed: {len(run_failed)}",
        "Check the run log in Data\\Log\\ and the last record in AX.",
    ]
    send_telegram("\n".join(lines))
    if AX_CLOSE_AT_END:
        close_ax()
