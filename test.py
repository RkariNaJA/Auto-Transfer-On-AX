#For Transfer Raw Material Full Loop
#Run Complete Loop
from pywinauto.application import Application
from pywinauto.timings import wait_until_passes
from dotenv import load_dotenv
import pyautogui
import pyodbc
import win32clipboard
import atexit
import ctypes
import csv
import glob
import json
import os
import re
import sys
import time
import traceback
import urllib.parse
import urllib.request

# Console may be cp1252 when output is redirected; "►" etc. would crash print()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(SCRIPT_DIR, "Data", "Log")
os.makedirs(LOG_DIR, exist_ok=True)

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

_run_log = open(os.path.join(LOG_DIR, f"run_{time.strftime('%Y-%m-%d')}.txt"),
                "a", encoding="utf-8")
_run_log.write(f"\n===== Run started {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
sys.stdout = _Tee(sys.stdout, _run_log)
sys.stderr = _Tee(sys.stderr, _run_log)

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

_take_lock()
atexit.register(_release_lock)

# ── Read data from database (ERP_DB) ──────────
load_dotenv(os.path.join(SCRIPT_DIR, ".env"))

def env_flag(name, default=False):
    value = os.getenv(name, "").strip().lower()
    return default if not value else value in ("1", "true", "yes", "y", "on")

# AX client and navigation (defaults = the values that were hardcoded before)
AX_EXE_PATH = os.getenv("AX_EXE_PATH", "").strip() or \
    r"C:\Program Files (x86)\Microsoft Dynamics AX\60\Client\Bin\Ax32.exe"
AX_WINDOW_TITLE_RE = os.environ["AX_WINDOW_TITLE_RE"].strip()  # Company name, from .env
AX_LIST_WINDOW_TITLE_RE = os.getenv("AX_LIST_WINDOW_TITLE_RE", "").strip() or \
    ".*All Transfer request.*"
AX_HT_BUTTON = os.getenv("AX_HT_BUTTON", "").strip() or "HT"
AX_MENU_ITEM = os.getenv("AX_MENU_ITEM", "").strip() or "Merchandise"
AX_FORM_LINK = os.getenv("AX_FORM_LINK", "").strip() or "IVZ_RMRequestTable_CT"
AX_STARTUP_WAIT = float(os.getenv("AX_STARTUP_WAIT", "").strip() or 10)  # AX start
AX_NAV_WAIT = float(os.getenv("AX_NAV_WAIT", "").strip() or 2)           # Menu clicks
AX_FORM_LOAD_WAIT = float(os.getenv("AX_FORM_LOAD_WAIT", "").strip() or 3)  # Form opens
# Close AX when the run is done (unattended server). Off = ask / leave open.
AX_CLOSE_AT_END = env_flag("AX_CLOSE_AT_END")

FROM_SITE = os.environ["RAWMAT_FROM_SITE"]                    # Static From site
GRP_REQUEST_NO = os.getenv("RAWMAT_GRP_REQUEST_NO", "").strip()  # Optional filter
# Optional FDInsDate filter: YYYY/MM/DD, or TODAY = the date of this run
# (for daily runs). Blank = all dates.
INS_DATE = os.getenv("RAWMAT_INS_DATE", "").strip()
if INS_DATE.upper() == "TODAY":
    INS_DATE = time.strftime("%Y/%m/%d")
# Company (Job site) whose jobs are ticked in the job dropdown.
# Blank = each record's own To site (FTCmpCode).
JOB_SITE = os.getenv("RAWMAT_JOB_SITE", "").strip().upper()
if INS_DATE and not re.fullmatch(r"\d{4}/\d{2}/\d{2}", INS_DATE):
    raise SystemExit(f"RAWMAT_INS_DATE must look like 2026/09/28 or TODAY, got {INS_DATE!r}")
print(f"Date filter (FDInsDate): {INS_DATE or 'all dates'}")
MAX_ROWS = int(os.getenv("RAWMAT_MAX_ROWS", "").strip() or 0)    # 0 = no limit

# Waits (seconds) inside the per-record loop. Raise them in .env if AX drops
# keystrokes or values land in the wrong field.
SKIP_WAIT = float(os.getenv("AX_SKIP_WAIT", "0.3"))    # Tab over an empty field
FIELD_WAIT = float(os.getenv("AX_FIELD_WAIT", "0.5"))  # Tab after a typed value, clicks
STEP_WAIT = float(os.getenv("AX_STEP_WAIT", "1"))      # After New, Enter in dialogs
SAVE_WAIT = float(os.getenv("AX_SAVE_WAIT", "2"))      # Job filter apply, Ctrl+S

# ── Telegram: summary message when the run finishes ──
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_TOPIC_ID = os.getenv("TELEGRAM_TOPIC_ID", "").strip()  # Blank = General

START_TIME = time.time()
run_created = []   # Records created in AX during this run
run_failed = []    # (record, error) for entries that failed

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
    except Exception as e:
        # str(e) never contains the token for HTTP errors; keep it that way
        print(f"WARNING: Telegram notification failed: {type(e).__name__}")

def send_summary(skipped):
    minutes = (time.time() - START_TIME) / 60
    icon = "⚠️" if run_failed else "✅"
    lines = [
        f"{icon} Transfer Raw Material - run finished",
        f"🕒 {time.strftime('%Y-%m-%d %H:%M', time.localtime(START_TIME))} "
        f"→ {time.strftime('%H:%M')} ({minutes:.0f} min)",
        f"Created: {len(run_created)} | Failed: {len(run_failed)} | "
        f"Skipped (already in AX): {skipped}",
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
    send_telegram("\n".join(lines))

# ── Crash: tell Telegram, close AX on a server ────
# Without this an unattended crash goes unnoticed (the summary is only sent at
# Done!). SystemExit (normal stops like "nothing to do") is not a crash.
app = None               # AX Application, set once AX is started
current_record = None    # Record being processed when a crash happens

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

def _on_crash(exc_type, exc, tb):
    traceback.print_exception(exc_type, exc, tb)   # Console + run log as usual
    where = (f"{current_record['group']} / {current_record['po']}"
             if current_record else "before the first record")
    stopped = "stopped by user" if exc_type is KeyboardInterrupt else "CRASHED"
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

sys.excepthook = _on_crash

# Records already created in AX (one AX record per FTGrpRequestNo + VENDOR_PO).
# Each day gets its own file, Data/Log/created_groups_YYYY-MM-DD.csv; a second
# run on the same day appends to it. At start ALL created_groups*.csv files in
# the folder are read, so a group + PO created on any day is never created twice.
LOG_FIELDS = ["FTGrpRequestNo", "VENDOR_PO", "JobNumbers", "CreatedAt"]

# SQL lives in .env (RAWMAT_QUERY). It must return FTGrpRequestNo, VENDOR_PO,
# FTOrderNo and FTCmpCode.
QUERY = os.environ["RAWMAT_QUERY"].strip().rstrip(";")
if not QUERY.upper().startswith("SELECT"):
    raise SystemExit("RAWMAT_QUERY must be a SELECT query.")
params = []
# Optional filters from .env. Wrap as a subquery so this works even if
# RAWMAT_QUERY has its own WHERE.
filters = []
if GRP_REQUEST_NO:
    filters.append("Q.FTGrpRequestNo = ?")
    params.append(GRP_REQUEST_NO)
if INS_DATE:
    filters.append("Q.FDInsDate = ?")     # Stored as text, e.g. 2026/09/28
    params.append(INS_DATE)
if filters:
    QUERY = f"SELECT * FROM ({QUERY}) Q WHERE " + " AND ".join(filters)

conn = pyodbc.connect(
    "DRIVER={ODBC Driver 17 for SQL Server};"
    f"SERVER={os.environ['WISDOM_DB_SERVER']};"
    f"DATABASE={os.environ['WISDOM_DB_NAME']};"
    f"UID={os.environ['WISDOM_DB_USER']};"
    f"PWD={os.environ['WISDOM_DB_PASSWORD']};"
    "TrustServerCertificate=yes;ApplicationIntent=ReadOnly",
    timeout=15,
)
cursor = conn.cursor()
cursor.execute(QUERY, params)
rows = cursor.fetchall()
conn.close()

# ── Group rows by FTGrpRequestNo + VENDOR_PO ──────
def clean(value):
    return "" if value is None else str(value).strip()

created = set()
log_files = sorted(glob.glob(os.path.join(LOG_DIR, "created_groups*.csv")))
for path in log_files:
    # utf-8-sig: still reads the header if the file was saved from Excel
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            created.add((clean(r.get("FTGrpRequestNo")), clean(r.get("VENDOR_PO"))))

def log_created(data):
    # Today's file - worked out at write time, so a run past midnight rolls over
    os.makedirs(LOG_DIR, exist_ok=True)
    path = os.path.join(LOG_DIR, f"created_groups_{time.strftime('%Y-%m-%d')}.csv")
    new_file = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new_file:
            w.writeheader()
        w.writerow({
            "FTGrpRequestNo": data["group"],
            "VENDOR_PO": data["po"],
            "JobNumbers": data["jobnumber"],
            "CreatedAt": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
    created.add((data["group"], data["po"]))
    run_created.append(data)

# Collect the To sites and job numbers of each group + PO (keeps query order).
# A group with 2 POs becomes 2 AX records, each with the jobs of its own PO.
groups = {}
for row in rows:
    grp, po = clean(row.FTGrpRequestNo), clean(row.VENDOR_PO)
    if not grp or not po:
        continue  # Not grouped yet / no PO
    g = groups.setdefault((grp, po), {"to_sites": [], "jobs": [], "barcodes": []})
    for field, value in (("to_sites", row.FTCmpCode), ("jobs", row.FTOrderNo),
                         ("barcodes", getattr(row, "FTBarcodeNo", None))):
        value = clean(value)
        if value and value not in g[field]:
            g[field].append(value)

# One AX record per group + PO; jobs joined with "," into the Job number field.
data_list = []
skipped = 0
for (grp, po), g in groups.items():
    if (grp, po) in created:
        skipped += 1
        continue
    if len(g["to_sites"]) != 1 or not g["jobs"]:
        print(f"WARNING: skipped group {grp} / PO {po} - needs exactly 1 To site "
              f"(To site={g['to_sites']}, jobs={len(g['jobs'])})")
        continue
    data_list.append({
        "group": grp,
        "po": po,
        "from_site": FROM_SITE,
        "to_site": g["to_sites"][0],
        "jobnumber": ",".join(g["jobs"]),
        # Licence plates this group + PO should have after Create lines
        "barcodes": {b.upper() for b in g["barcodes"]},
    })

print(f"Skipped {skipped} records already created in AX "
      f"({len(log_files)} log file(s) in {LOG_DIR})")

if MAX_ROWS:
    data_list = data_list[:MAX_ROWS]

if not data_list:
    send_summary(skipped)
    raise SystemExit("No new rows to create - nothing to do.")

print(f"Found {len(data_list)} records to create (group + PO):")
for d in data_list:
    print(d)

# ── Open AX ─────────────────────────────────────────────
# Keep the Application handle so every window lookup is limited to the AX we
# just started - other AX windows already open would otherwise also match.
# AX path, window titles, menu names and waits come from .env (AX_* settings).
app = Application(backend="uia").start(AX_EXE_PATH)
time.sleep(AX_STARTUP_WAIT)

window = app.window(title_re=AX_WINDOW_TITLE_RE)
print("Connected to AX!")

pyautogui.press('esc')

# Step 1: Click ► arrow of HT button
ht_button = window.child_window(title=AX_HT_BUTTON, control_type="SplitButton")
ht_rect = ht_button.rectangle()
arrow_x = ht_rect.right - 5
arrow_y = (ht_rect.top + ht_rect.bottom) // 2
pyautogui.click(arrow_x, arrow_y)
time.sleep(AX_NAV_WAIT)
print(f"Step 1: Clicked ► arrow of {AX_HT_BUTTON} button")

# Step 2: Click Merchandise
window.child_window(title=AX_MENU_ITEM, control_type="MenuItem").invoke()
time.sleep(AX_NAV_WAIT)
print(f"Step 2: Click {AX_MENU_ITEM}")

# Step 3: Click Transfer request raw material
window.child_window(title=AX_FORM_LINK, control_type="Hyperlink").invoke()
time.sleep(AX_FORM_LOAD_WAIT)
print("Step 3: Click Transfer request raw material")

# Step 4: Focus on the new window
main_window = app.window(title_re=AX_LIST_WINDOW_TITLE_RE)
main_window.set_focus()
print("Step 4: Focused on", main_window.window_text())

# Step 5: Maximize the new window
main_window.child_window(title="Maximize", control_type="Button").click()
time.sleep(1)
print("Step 5: Maximized window")

x = 0

# --- Step 6: Instant Blind Entry Version ---
# Got Prob On Muti-record
# ── Step timer: prints how long each part of a record takes ──
print(f"TIMING DB query + AX start + navigation {time.time() - START_TIME:5.1f} s")
_last_mark = time.time()
def mark(label):
    global _last_mark
    now = time.time()
    print(f"TIMING {label:<32} {now - _last_mark:5.1f} s")
    _last_mark = now

# ── Find fixed controls once, then reuse them ─────
# A child_window(...) spec searches AX's whole window tree (every grid cell)
# each time it is used. New / Overview / Create lines never move, so look them
# up once. If AX redraws and a stored control stops working, search again.
main_win = main_window.wrapper_object()
_controls = {}

def paste_text(text):
    """Put text on the clipboard and paste it with Ctrl+V (replaces clipboard)."""
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    pyautogui.hotkey('ctrl', 'v')

def find_dropdown(timeout=15):
    """Find the job dropdown (SysLookupMultiSelectGrid) after Alt+Down.

    Fast: its frame (AxPopupFrame) is a DIRECT child of the main window, so
    only look at the first level instead of every grid cell (4-6 s -> <1 s).
    Fallback: if AX ever puts it elsewhere, do the old full-window search.
    """
    deadline = time.time() + 5          # Fast search for up to 5 s
    while time.time() < deadline:
        try:
            for frame in main_win.children(class_name="AxPopupFrame"):
                grids = frame.descendants(title="SysLookupMultiSelectGrid",
                                          control_type="Pane")
                if grids:
                    return grids[0]
        except Exception:
            pass                         # Popup still opening - try again
        time.sleep(0.2)
    print("Dropdown not found at the first level - doing a full search")
    return wait_until_passes(
        timeout, 0.2,
        main_window.child_window(title="SysLookupMultiSelectGrid",
                                 control_type="Pane").wrapper_object)

FILTER_TIMEOUT = 10          # Max seconds to wait for AX to apply the job filter
_can_read_rows = True        # Set to False if AX doesn't expose the row values

def _cell_value(cell):
    try:
        return cell.iface_value.CurrentValue
    except Exception:
        try:
            return cell.legacy_properties().get("Value")
        except Exception:
            return None

def read_visible_rows(lookup):
    """(job, job site) of the rows currently shown in the dropdown, or None if
    the values can't be read. Only looks inside the dropdown (~9 visible rows).
    Cells are named "Original JOB Row N" / "Job site Row N"."""
    jobs, sites = {}, {}
    for cell in lookup.descendants(control_type="DataItem"):
        name = cell.window_text()
        if name.startswith("Original JOB Row "):
            target = jobs
        elif name.startswith("Job site Row "):
            target = sites
        else:
            continue
        r = cell.rectangle()
        if r.width() <= 0 or r.height() <= 0:
            continue             # Row not drawn (scrolled out of view)
        value = _cell_value(cell)
        if value is None:
            return None
        target[name.rsplit(" ", 1)[-1]] = str(value).strip()
    rows = [(jobs[n], sites.get(n, "")) for n in jobs if jobs[n]]
    if jobs and not rows:
        return None              # Rows are there but AX gives no values
    return rows

def wait_for_filter(lookup, wanted_jobs, wanted_site):
    """Wait until the dropdown shows ONLY our jobs for OUR job site, then return.

    A job can exist for several companies (e.g. NI2607605 for ST70 and ST91);
    only the To site (FTCmpCode) may be ticked. Normal AX: done in well under
    the old fixed 2 s. Slow AX: keeps checking up to FILTER_TIMEOUT, then fails
    the record instead of ticking wrong rows. If the rows can't be read at all,
    falls back to the fixed SAVE_WAIT.
    """
    global _can_read_rows
    start = time.time()
    wanted = set(wanted_jobs)
    time.sleep(0.3)
    while _can_read_rows:
        try:
            shown = read_visible_rows(lookup)
        except Exception:
            shown = None
        if shown is None:
            _can_read_rows = False
            print("Filter check: can't read the dropdown rows - using the fixed wait")
            break
        if shown and all(job in wanted and site == wanted_site for job, site in shown):
            return                         # Filter applied
        if time.time() - start > FILTER_TIMEOUT:
            raise TimeoutError(
                f"Job filter not applied after {FILTER_TIMEOUT} s "
                f"(dropdown shows e.g. {shown[:3]}, expected site {wanted_site})")
        time.sleep(0.3)
    time.sleep(max(0, SAVE_WAIT - (time.time() - start)))   # Old behaviour

def click_control(name, **criteria):
    ctrl = _controls.get(name)
    if ctrl is not None:
        try:
            ctrl.click_input()
            return
        except Exception:
            print(f"'{name}' control changed - searching for it again")
    ctrl = main_window.child_window(**criteria).wrapper_object()
    _controls[name] = ctrl
    ctrl.click_input()

# ── Licence plates after Create lines ─────────────
# Create lines fills the "License plate Pack/Roll" grid. Every plate there must
# be one of the FTBarcodeNo of this group + PO; other plates are ticked
# ("Selected" column) and deleted.
PLATE_PANE = "License plate Pack/Roll"
PLATE_LOAD_TIMEOUT = 15      # Max seconds for the plates to show after Create lines
PLATE_DELETE_ROUNDS = 5      # Delete passes (rows below the visible area come up)

def find_plate_grid():
    pane = _controls.get("plate_pane")
    try:
        pane.rectangle()     # Still alive?
    except Exception:
        pane = main_window.child_window(title=PLATE_PANE, control_type="Pane",
                                        found_index=0).wrapper_object()
        _controls["plate_pane"] = pane
    return pane, pane.descendants(title="Grid", control_type="Table")[0]

def read_plate_rows(grid):
    """[(plate, Selected cell)] of the rows drawn in the grid, or None if the
    plate values can't be read. Cells: "Licence plate Row N" / "Selected Row N"."""
    plates, ticks = {}, {}
    for cell in grid.descendants(control_type="DataItem"):
        name = cell.window_text()
        n = name.rsplit(" ", 1)[-1]
        if name.startswith("Selected Row "):
            ticks[n] = cell
        elif name.startswith("Licence plate Row "):
            r = cell.rectangle()
            if r.width() <= 0 or r.height() <= 0:
                continue         # Row not drawn (scrolled out of view)
            value = _cell_value(cell)
            if value is None:
                return None
            plates[n] = str(value).strip().upper()
    return [(plates[n], ticks.get(n)) for n in plates if plates[n]]

def press_yes_if_asked(timeout=3):
    """Click Yes on an AX "Confirmation" dialog, if one shows within timeout.

    The dialog is a DIRECT child of the list window (Yes / No), so only the
    first level of main_win is searched - fast. Other AX windows (not the two
    big ones, those are slow to search) are checked too, just in case.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            dialogs = main_win.children(title="Confirmation", control_type="Window")
        except Exception:
            dialogs = []
        for w in app.windows():
            try:
                title = w.window_text()
                if not (re.match(AX_WINDOW_TITLE_RE, title)
                        or re.match(AX_LIST_WINDOW_TITLE_RE, title)):
                    dialogs.append(w)
            except Exception:
                continue
        for w in dialogs:
            try:
                yes = w.descendants(title="Yes", control_type="Button")
            except Exception:
                continue         # Dialog just closed
            if yes:
                yes[0].click_input()
                return True
        time.sleep(0.3)
    return False

def release_to_warehouse(timeout=5):
    """Click "Release to warehouse" in the menu that Posting opens.

    The menu ("DropDown") is a direct child of the main window, so only the
    first level is searched (like find_dropdown). It is a new menu every time,
    so it is not stored. Exact name: "Ship transfer request" is right below it.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            for menu in main_win.children(control_type="Menu"):
                items = menu.descendants(title="Release to warehouse",
                                         control_type="MenuItem")
                if items:
                    items[0].click_input()
                    return
        except Exception:
            pass                         # Menu still opening - try again
        time.sleep(0.2)
    pyautogui.press('esc')               # Close the Posting menu if it is open
    raise RuntimeError(f"'Release to warehouse' not found within {timeout} s "
                       "after Posting")

def find_release_dialog(timeout=15):
    """The panel that "Release to warehouse" opens: its own window, titled with
    the request number (e.g. "HTTF261003183 (1)"), holding a
    "SysOperationTemplateForm" pane. The title changes per record, so look for
    that pane in every AX window except the two big ones (searching those is slow).
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        for w in app.windows():
            try:
                title = w.window_text()
                if re.match(AX_WINDOW_TITLE_RE, title) or re.match(AX_LIST_WINDOW_TITLE_RE, title):
                    continue
                if w.descendants(title="SysOperationTemplateForm", control_type="Pane"):
                    return w
            except Exception:
                continue                 # Window still opening / just closed
        time.sleep(0.3)
    raise RuntimeError(f"Release to warehouse panel not found within {timeout} s")

def delete_wrong_plates(data):
    """Tick and delete the plates that are not in this record's FTBarcodeNo."""
    wanted = data["barcodes"]
    if not wanted:
        # Raise (not return): a record whose plates weren't checked isn't posted
        raise RuntimeError("Plate check: no FTBarcodeNo for this record - not checked")
    deadline = time.time() + PLATE_LOAD_TIMEOUT
    while True:                                  # Wait for Create lines to fill the grid
        pane, grid = find_plate_grid()
        rows = read_plate_rows(grid)
        if rows is None:
            raise RuntimeError("Plate check: can't read the licence plates - not checked")
        if rows or time.time() > deadline:
            break
        time.sleep(0.5)
    if not rows:
        raise RuntimeError(f"Plate check: no licence plates shown after "
                           f"{PLATE_LOAD_TIMEOUT} s")
    if not any(plate in wanted for plate, _ in rows):
        # Not one plate matches: more likely the wrong grid / record than all
        # plates being wrong. Don't delete everything - leave it for a person.
        raise RuntimeError(f"Plate check: none of the plates {[p for p, _ in rows][:5]} "
                           f"is a FTBarcodeNo of this record - nothing deleted")

    deleted = []
    for round_no in range(PLATE_DELETE_ROUNDS + 1):
        wrong = [(plate, tick) for plate, tick in rows if plate not in wanted]
        if not wrong:
            break
        if round_no == PLATE_DELETE_ROUNDS:
            raise RuntimeError(f"Plate check: wrong plates still there after "
                               f"{PLATE_DELETE_ROUNDS} passes: {[p for p, _ in wrong][:5]}")
        for plate, tick in wrong:
            if tick is None:
                raise RuntimeError(f"Plate check: no Selected checkbox for plate {plate}")
            tick.click_input()
            time.sleep(SKIP_WAIT)
        # Delete of the plate grid (CopyOfButtonGroup), not the main toolbar one
        buttons = pane.descendants(title="Delete", control_type="MenuItem")
        if not buttons:
            names = sorted({b.window_text() for b in pane.descendants(control_type="MenuItem")})
            raise RuntimeError(f"Plate check: no Delete button in '{PLATE_PANE}' "
                               f"(menu items found: {names})")
        buttons[0].click_input()
        press_yes_if_asked()
        time.sleep(STEP_WAIT)
        deleted += [plate for plate, _ in wrong]
        rows = read_plate_rows(find_plate_grid()[1]) or []
    if deleted:
        print(f"Plate check: deleted {len(deleted)} plate(s) not in FTBarcodeNo: {deleted}")
    else:
        print(f"Plate check: all {len(rows)} plate(s) match FTBarcodeNo")

for data in data_list:
    print(f"\n--- Processing group {data['group']} / PO: {data['po']} ---")
    record_start = _last_mark = time.time()
    current_record = data


    # 1. Click New
    # This button usually places the focus directly into the new row
    click_control("New", title="New", control_type="MenuItem")
    print("Clicked 'New'. AX should now have the new row focused...")
    mark("Find + click New")
    time.sleep(STEP_WAIT)   # AX creates the new row

    click_control("Overview", title="Overview", control_type="TabItem")
    time.sleep(FIELD_WAIT)
    mark("Wait + find/click Overview")

    # 2. FORCE FOCUS & TYPE
    try:
        # We click the general area of the grid once just to be 100% sure
        # the window is active and ready for keyboard input.
        # We'll click near the top-left of the grid area.
        main_win.set_focus()

        # AX TRICK: Press 'Tab' to ensure we are in the very first column
        # of the currently active (new) row.
        # First record: 2 tabs. Every record after that: 1 tab.
        pyautogui.press('tab')
        time.sleep(FIELD_WAIT)
        if x == 0:
            pyautogui.press('tab')
            time.sleep(FIELD_WAIT)


        # Tab over to 'Material type' (Usually 4 tabs)
        # print("Navigating to Material Type...")
        # for _ in range(4):
        #     pyautogui.press('tab')
        #     time.sleep(2)


        # Start typing the data
        print(f"Typing PO: {data['po']}")
        # Tab after a typed value: AX validates it -> FIELD_WAIT
        # Tab over an empty field: nothing to validate -> SKIP_WAIT
        # pyautogui.typewrite(data["po"], interval=0.05)
        paste_text(data["po"])
        pyautogui.press('tab')
        time.sleep(FIELD_WAIT)

        # print(f"Typing Material Type: {data['material_type']}")
        # pyautogui.typewrite(data["material_type"], interval=0.05)
        pyautogui.press('tab')
        time.sleep(SKIP_WAIT)

        paste_text(data["from_site"])
        pyautogui.press('tab')
        time.sleep(FIELD_WAIT)
        pyautogui.press('tab')
        time.sleep(SKIP_WAIT)

        paste_text(data["to_site"])
        pyautogui.press('tab')
        time.sleep(FIELD_WAIT)
        pyautogui.press('tab')
        time.sleep(SKIP_WAIT)
        pyautogui.press('tab')
        time.sleep(SKIP_WAIT)
        mark("Tab + type PO / paste sites")


        pyautogui.hotkey('alt', 'down')
        # The job dropdown is a multi-select lookup popup inside main_window.
        # Find it with a fast search (see find_dropdown), then look up the
        # header and OK inside the popup only - a small area.
        lookup = find_dropdown()
        mark("Open dropdown (find)")
        header = lookup.descendants(title="Original JOB", control_type="HeaderItem")[0]
        h = header.rectangle()
        mark("Find dropdown header")

        # The header cell is two rows high: title on top, filter box below.
        # The select-all checkbox is the narrow column left of "Original JOB".
        quarter = (h.bottom - h.top) // 4
        title_y = h.top + quarter        # Top half    -> checkbox row
        filter_y = h.bottom - quarter    # Bottom half -> filter box (!"")
        checkbox_x = h.left - 9          # Middle of the checkbox column

        # Click the filter box under the "Original JOB" header
        pyautogui.click((h.left + h.right) // 2, filter_y)
        time.sleep(FIELD_WAIT)

        # Clear the existing !"" text without selecting any rows
        pyautogui.press('end')
        pyautogui.press('backspace', presses=10, interval=0.05)
        time.sleep(0.2)
        # Paste the job list instead of typing it: ~0.5 s per job -> instant
        paste_text(data["jobnumber"])
        pyautogui.press('enter')
        time.sleep(FIELD_WAIT)

        # A job can exist for several companies (e.g. ST70 and ST91): also
        # filter the "Job site" column, so only that company is ticked.
        # RAWMAT_JOB_SITE in .env, or the record's To site if that is blank.
        job_site = JOB_SITE or data["to_site"]
        if job_site != data["to_site"]:
            print(f"WARNING: Job site filter {job_site} differs from this "
                  f"record's To site {data['to_site']} (RAWMAT_JOB_SITE)")
        site_header = lookup.descendants(title="Job site", control_type="HeaderItem")[0]
        s = site_header.rectangle()
        pyautogui.click((s.left + s.right) // 2, s.bottom - (s.bottom - s.top) // 4)
        time.sleep(FIELD_WAIT)
        pyautogui.press('end')
        pyautogui.press('backspace', presses=10, interval=0.05)
        time.sleep(0.2)
        paste_text(job_site)
        pyautogui.press('enter')

        # AX filters the list - must finish before select-all, or the
        # unfiltered list gets ticked. Check the rows instead of a fixed wait.
        wait_for_filter(lookup, data["jobnumber"].split(","), job_site)
        mark("Job + site filter applied")

        # Tick the header checkbox to mark every filtered row
        pyautogui.click(checkbox_x, title_y)
        time.sleep(FIELD_WAIT)

        # Click OK to close the lookup (searched inside the popup only)
        lookup.descendants(title="OK", control_type="Button")[0].click_input()
        time.sleep(STEP_WAIT)   # wait_not() here searched the whole grid - too slow
        mark("Dropdown filter + tick + OK")

        # Commit the cell and save
        pyautogui.press('tab')
        time.sleep(FIELD_WAIT)
        pyautogui.hotkey('ctrl', 's')
        time.sleep(SAVE_WAIT)   # Save must finish before Create lines
        mark("Tab + Ctrl+S")

        # Optional: Save after each row if needed
        # pyautogui.hotkey('ctrl', 's')
        # time.sleep(1)

        log_created(data)
        print(f"Successfully finished PO: {data['po']}")
        x = x + 1

    except Exception as e:
        print(f"Entry failed: {e}")
        run_failed.append((data, str(e)))
        # Don't run Create lines on a record that was never saved. Esc closes
        # the job dropdown if it is still open and cancels the unsaved row.
        for _ in range(3):
            pyautogui.press('esc')
            time.sleep(FIELD_WAIT)
        try:
            main_win.set_focus()
        except Exception:
            pass
        print("Pressed Esc and skipped Create lines for this record - check it in AX")
        continue

    try:
        #Click Create line button
        click_control("Create lines", title="Create lines", control_type="MenuItem")
        print("Clicked 'Create lines'. AX should now have the new row focused...")
        mark("Find + click Create lines")

        #Focus on Create line page - continue as soon as the dialog is open
        #Use new variant to avoid replacing the old parent which is "All Transfer request"
        create_lines_dlg = app.window(title_re=".*Create lines.*").wait("visible", timeout=15)
        create_lines_dlg.set_focus()
        print("Step 6: Focused on Create Line", create_lines_dlg.window_text())


        pyautogui.press('enter')
        time.sleep(STEP_WAIT)
        pyautogui.press('enter')
        time.sleep(STEP_WAIT)
        mark("Create lines dialog + 2x Enter")
    except Exception as e:
        # Record is saved, but has no lines: no plate check, no Posting
        print(f"WARNING: Create lines failed: {e} - skipped plates + Posting, check it in AX")
        run_failed.append((data, f"Create lines: {e}"))
        pyautogui.press('esc')
        try:
            main_win.set_focus()
        except Exception:
            pass
        continue


    #Check the License Plate after Create line to see if it diff from column FTBarcodeNo
    #Key = Column PO + Column FTGrpRequestNo
    #After we found which licenplate we need to delete then we tick and hit the delete button
    #if cant found we continue the next step
    try:
        delete_wrong_plates(data)
    except Exception as e:
        # The record itself is saved - report it and go on with the next one.
        # Don't post it: the plates may still be wrong.
        print(f"WARNING: {e} - Posting skipped, check it in AX")
        run_failed.append((data, str(e)))
    else:
        mark("Licence plate check")
        try:
            # Posting menu button in the action pane ("Process" group)
            click_control("Posting", title="Posting", control_type="MenuItem", found_index=0)
            print("Clicked 'Posting'")
            release_to_warehouse()
            print("Clicked 'Release to warehouse'")
            release_dlg = find_release_dialog()
            release_dlg.set_focus()
            print("Focused on Release to warehouse panel", release_dlg.window_text())
            # OK of the panel's own form (Cancel is right before it).
            # click_input, not invoke: AX keeps the UI thread busy while releasing.
            form = release_dlg.descendants(title="SysOperationTemplateForm",
                                           control_type="Pane")[0]
            form.descendants(title="OK", control_type="Button")[0].click_input()
            print("Clicked OK - released to warehouse")
            time.sleep(STEP_WAIT)
            mark("Posting + Release to warehouse")

            # Back to the list window, then "Full Scan license plate" in the
            # plate grid's own buttons (next to Delete / Cancel scanned)
            main_win.set_focus()
            time.sleep(FIELD_WAIT)
            pane, _ = find_plate_grid()
            scan = pane.descendants(title="Full Scan license plate", control_type="MenuItem")
            if not scan:
                raise RuntimeError(f"no 'Full Scan license plate' in '{PLATE_PANE}'")
            scan[0].click_input()
            print("Clicked 'Full Scan license plate'")
            # AX asks "Confirmation" (Yes / No) - Yes
            if not press_yes_if_asked(timeout=10):
                raise RuntimeError("no Confirmation (Yes) after 'Full Scan license plate'")
            print("Clicked Yes - full scan confirmed")
            time.sleep(STEP_WAIT)
            mark("Full Scan license plate + Yes")
        except Exception as e:
            print(f"WARNING: Posting failed: {e} - check it in AX")
            run_failed.append((data, f"Posting: {e}"))


    #Make sure focus is back on the list before the next New.
    #set_focus() waits until AX has finished Create lines, so skip it after the
    #last record - there is no next New.
    if data is not data_list[-1]:
        main_win.set_focus()
        time.sleep(FIELD_WAIT)
        mark("Re-focus list")
    print(f"TIMING total for this record: {time.time() - record_start:.1f} s")

# ── Wait for user to press Enter then close AX ──────────
current_record = None
print("Done!")
send_summary(skipped)
if AX_CLOSE_AT_END:
    # Unattended (server): close AX so scheduled runs don't pile up AX clients
    close_ax()
else:
    try:
        input("Press Enter to close AX 2012...")
    except EOFError:
        # No keyboard attached (e.g. run in background) - leave AX open
        print("\nNo console input - leaving AX open.")
        sys.exit(0)
    close_ax()