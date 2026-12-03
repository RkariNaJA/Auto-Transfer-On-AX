# Settings from .env (next to the scripts). Every other module imports these.
from dotenv import load_dotenv
import datetime
import os
import re

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(SCRIPT_DIR, "Data", "Log")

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
# Optional range of request numbers (FTRequestNo, e.g. 91RQM-2610000425), both
# ends included, for test runs. Takes the WHOLE groups these requests belong to,
# so no AX record is created with only part of its jobs / plates. Either end
# may be blank = no limit on that side.
REQUEST_FROM = os.getenv("RAWMAT_REQUEST_FROM", "").strip()
REQUEST_TO = os.getenv("RAWMAT_REQUEST_TO", "").strip()
if REQUEST_FROM and REQUEST_TO and REQUEST_FROM > REQUEST_TO:
    raise SystemExit(f"RAWMAT_REQUEST_FROM ({REQUEST_FROM}) is after "
                     f"RAWMAT_REQUEST_TO ({REQUEST_TO})")
# ── [FIX #3 Midnight / missed runs] Look back over more than one day ──
# With TODAY, a row picked after the last run of the day (or on a day the
# server was down) was never picked up: at midnight TODAY moves on. Set this
# to 2 = today + yesterday, 3 = the last 3 days, ... Only used when a date
# filter below is TODAY (a fixed date stays that one date). The created_groups
# log stops a group + PO from being created twice. Blank / 1 = today only.
LOOKBACK_DAYS = int(os.getenv("RAWMAT_LOOKBACK_DAYS", "").strip() or 1)
if LOOKBACK_DAYS < 1:
    raise SystemExit(f"RAWMAT_LOOKBACK_DAYS must be 1 or more, got {LOOKBACK_DAYS}")

def date_filter(name, example):
    """[FIX #3] Read a date filter from .env as a LIST of YYYY/MM/DD dates.
    TODAY → today and the LOOKBACK_DAYS - 1 days before it, newest first.
    A fixed date → just that date. Blank → [] (no filter)."""
    value = os.getenv(name, "").strip()
    if value.upper() == "TODAY":
        today = datetime.date.today()
        return [(today - datetime.timedelta(days=i)).strftime("%Y/%m/%d")
                for i in range(LOOKBACK_DAYS)]
    if value and not re.fullmatch(r"\d{4}/\d{2}/\d{2}", value):
        raise SystemExit(f"{name} must look like {example} or TODAY, got {value!r}")
    return [value] if value else []

# Optional FDInsDate filter: YYYY/MM/DD, or TODAY = the date of this run
# (for daily runs). Blank = all dates.
INS_DATES = date_filter("RAWMAT_INS_DATE", "2026/09/28")
INS_DATE = ", ".join(INS_DATES)        # Same dates as text, for the log / Telegram
# Company (Job site) whose jobs are ticked in the job dropdown.
# Blank = each record's own To site (FTCmpCode).
JOB_SITE = os.getenv("RAWMAT_JOB_SITE", "").strip().upper()
# Optional FDUpdDate filter, same format. Takes the WHOLE groups that have a
# row updated on that date (often only part of a group is updated).
UPD_DATES = date_filter("RAWMAT_UPD_DATE", "2026/10/15")
UPD_DATE = ", ".join(UPD_DATES)        # Same dates as text, for the log
MAX_ROWS = int(os.getenv("RAWMAT_MAX_ROWS", "").strip() or 0)    # 0 = no limit

# Waits (seconds) inside the per-record loop. Raise them in .env if AX drops
# keystrokes or values land in the wrong field.
SKIP_WAIT = float(os.getenv("AX_SKIP_WAIT", "0.3"))    # Tab over an empty field
FIELD_WAIT = float(os.getenv("AX_FIELD_WAIT", "0.5"))  # Tab after a typed value, clicks
STEP_WAIT = float(os.getenv("AX_STEP_WAIT", "1"))      # After New, Enter in dialogs
SAVE_WAIT = float(os.getenv("AX_SAVE_WAIT", "2"))      # Job filter apply, Ctrl+S
# Max seconds for the licence plates to show after Create lines. Only a limit:
# the check goes on as soon as they show. AX was seen busy ~30 s (2026-10-15).
PLATE_LOAD_TIMEOUT = float(os.getenv("AX_PLATE_LOAD_TIMEOUT", "").strip() or 60)
# Max seconds for a Yes / No box ("Confirm deletion" after plate Delete,
# "Confirmation" after Full Scan). Only a limit, Yes is clicked as soon as it
# shows (normally instantly).
CONFIRM_TIMEOUT = float(os.getenv("AX_CONFIRM_TIMEOUT", "").strip() or 10)
# Max wait for AX to delete wrong plates = this many seconds per plate (at least
# AX_PLATE_LOAD_TIMEOUT). Only a limit. AX took ~5 s per plate (2026-10-27:
# 55 plates ~4 min, 85 plates ~7 min).
DELETE_SECONDS_PER_PLATE = float(os.getenv("AX_DELETE_SECONDS_PER_PLATE", "").strip() or 8)

# ── Telegram: summary message when the run finishes ──
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_TOPIC_ID = os.getenv("TELEGRAM_TOPIC_ID", "").strip()  # Blank = General
# [EMPTY RUN MESSAGE] Also send a short "nothing to do" message when a run has
# no news (notify.send_empty_run). Blank / true = on. Hourly runs on the server
# = up to ~16 messages a day: set false there to only get news + daily check-in.
TELEGRAM_EMPTY_RUNS = env_flag("TELEGRAM_EMPTY_RUNS", default=True)

# ── [SCREEN CHECK] Expected screen (screen_check.py) ──
# The clicks depend on screen positions: set the size / scaling the bot was
# tested with, and a run on a different screen stops with a Telegram alert.
# Blank = not checked. The locked / disconnected check always runs.
SCREEN_SIZE = os.getenv("SCREEN_SIZE", "").strip().lower()       # e.g. 1920x1080
if SCREEN_SIZE and not re.fullmatch(r"\d+x\d+", SCREEN_SIZE):
    raise SystemExit(f"SCREEN_SIZE must look like 1920x1080, got {SCREEN_SIZE!r}")
SCREEN_SCALE = int(os.getenv("SCREEN_SCALE", "").strip() or 0)  # e.g. 100 (%)
