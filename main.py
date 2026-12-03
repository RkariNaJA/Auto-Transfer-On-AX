#For Transfer Raw Material Full Loop
#Run Complete Loop
#
# The flow of one run. The work itself is in:
#   config.py    settings from .env
#   notify.py    run log, lock file, Telegram, crash handling
#   records.py   DB query, grouping per group + PO, created_groups log
#   ax_steps.py  AX: start, New → save, Create lines (+ shared helpers)
#   ax_posting.py AX: licence plate check, Posting → Release → Full Scan
from config import AX_CLOSE_AT_END
import sys
import time

# ax_steps MUST be imported first: it imports pywinauto before pyautogui. The
# first of the two sets the screen scaling mode (DPI awareness) for the whole
# run; pyautogui first = wrong mode = clicks land in the wrong place.
import ax_steps as ax
import ax_posting
import notify
import records
import screen_check   # [SCREEN CHECK] after ax_steps: needs the DPI mode set
from config import INS_DATE, UPD_DATE

notify.start_run_log()
notify.take_lock()
print(f"Date filter (FDInsDate): {INS_DATE or 'all dates'}")
if UPD_DATE:
    print(f"Update date filter (FDUpdDate + FBStatePicked = 1, picked rows only): {UPD_DATE}")
print("Rows with FBStateIntefaceAX = 1 (already in AX) are left out, row by row")
sys.excepthook = notify.on_crash

# ── Read data from database (ERP_DB) ──────────
data_list, skipped, invalid = records.load_records()

if not data_list:
    notify.send_summary(skipped, invalid)
    raise SystemExit("No new rows to create - nothing to do.")

print(f"Found {len(data_list)} records to create (group + PO):")
for d in data_list:
    print(d)

# ── [SCREEN CHECK] Screen usable? (only when there is work for AX) ──
# Locked / disconnected / wrong size → Telegram alert and stop, before AX is
# touched. The next scheduled run tries again.
print(screen_check.describe())
problems = screen_check.find_problems()
if problems:
    notify.send_screen_alert(problems, len(data_list))
    raise SystemExit("Screen not ready - run skipped: " + "; ".join(problems))
screen_check.keep_awake()

# ── Open AX ─────────────────────────────────────────────
ax.open_ax()
print(f"TIMING DB query + AX start + navigation {time.time() - notify.START_TIME:5.1f} s")

x = 0   # Records saved so far

for data in data_list:
    print(f"\n--- Processing group {data['group']} / PO: {data['po']} ---")
    record_start = time.time()
    ax.reset_timer()
    notify.current_record = data
    # [SCREEN CHECK] Screen locked since the last record? Stop (Telegram ❌,
    # AX closed) instead of typing into nothing.
    screen_check.ensure_ready()

    # An Infolog from the previous record's Ship that showed up late would take
    # the focus from New / typing: close it first
    if x and ax_posting.close_infolog(timeout=0):
        print("Closed an Infolog left open by the previous record")
    ax.new_record()

    # New row → PO / sites → job dropdown → Ctrl+S
    try:
        ax.fill_and_save(data)
        records.log_created(data)
        notify.run_created.append(data)
        print(f"Successfully finished PO: {data['po']}")
        x = x + 1
    except Exception as e:
        print(f"Entry failed: {e}")
        notify.run_failed.append((data, str(e)))
        # Don't run Create lines on a record that was never saved. Esc closes
        # the job dropdown if it is still open and cancels the unsaved row.
        ax.escape_to_list(3)
        print("Pressed Esc and skipped Create lines for this record - check it in AX")
        continue

    try:
        ax.create_lines()
    except Exception as e:
        # Record is saved, but has no lines: no plate check, no Posting
        print(f"WARNING: Create lines failed: {e} - skipped plates + Posting, check it in AX")
        notify.run_failed.append((data, f"Create lines: {e}"))
        ax.escape_to_list(1)
        continue

    # Licence plates must all be FTBarcodeNo of this group + PO; if we can't
    # make sure of that, don't post
    try:
        ax_posting.delete_wrong_plates(data)
    except Exception as e:
        # The record itself is saved - report it and go on with the next one.
        # Don't post it: the plates may still be wrong.
        print(f"WARNING: {e} - Posting skipped, check it in AX")
        notify.run_failed.append((data, str(e)))
        # A late "Confirm deletion" left open would block the next record's New
        closed = ax_posting.close_leftovers()
        if closed:
            print(f"Closed after the failed plate check: {', '.join(closed)}")
    else:
        ax.mark("Licence plate check")
        try:
            ax_posting.post_record()
        except Exception as e:
            print(f"WARNING: Posting failed: {e} - check it in AX")
            notify.run_failed.append((data, f"Posting: {e}"))
            # A panel / dialog left open would block the next record's New
            closed = ax_posting.close_leftovers()
            if closed:
                print(f"Closed after the failed Posting: {', '.join(closed)}")

    # Skip after the last record - there is no next New
    if data is not data_list[-1]:
        ax.refocus_list()
    print(f"TIMING total for this record: {time.time() - record_start:.1f} s")

# ── Close AX ────────────────────────────────────────────
notify.current_record = None
print("Done!")
notify.send_summary(skipped, invalid)
# Always close AX at the end (no Enter prompt), so runs don't pile up AX clients
notify.close_ax()
# if AX_CLOSE_AT_END:
#     # Unattended (server): close AX so scheduled runs don't pile up AX clients
#     notify.close_ax()
# else:
#     try:
#         input("Press Enter to close AX 2012...")
#     except EOFError:
#         # No keyboard attached (e.g. run in background) - leave AX open
#         print("\nNo console input - leaving AX open.")
#         sys.exit(0)
#     notify.close_ax()
