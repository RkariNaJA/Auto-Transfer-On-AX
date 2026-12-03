# AX Raw Material Transfer Bot — Developer Guide

> Setup, every setting, internals and caveats. For the short overview, see the [README](../README.md).

Automates the creation of **Transfer request – raw material** records in Microsoft Dynamics AX 2012, driven by rows read from the **ERP_DB** SQL Server database. Rows are grouped by **`FTGrpRequestNo` + `VENDOR_PO`** and each group + PO becomes **one** AX request (a group with 2 POs gives 2 requests): the script opens a new request, fills in the header fields (PO, from site, to site, job numbers), saves it, opens **Create lines** to generate the transfer lines, deletes any **licence plate** that is not one of that group + PO's `FTBarcodeNo` (see [Licence plate check](#licence-plate-check-after-create-lines)), and then posts it: **Posting → Release to warehouse → OK → Full Scan license plate → Yes**. The run **stops after Full Scan**: **Ship transfer request** is commented out in `post_record()` (`ax_posting.py`), so the request is shipped by hand in AX for now (see [Ship transfer request (turned off)](#ship-transfer-request-turned-off)).

Built with [`pywinauto`](https://pywinauto.readthedocs.io/) (UIA backend) for locating windows/controls, [`pyautogui`](https://pyautogui.readthedocs.io/) for keyboard entry into the AX grid, and [`pyodbc`](https://github.com/mkleehammer/pyodbc) for reading the database.

> Run **`main.py`**. Since 2026-10-12 the code is split over 6 files (see [File Structure](#file-structure)): `main.py` is the short flow of a run, the work is in the modules next to it. Edit those directly; test changes with `RAWMAT_MAX_ROWS=1` before a full run. `test.py` is the old one-file version (same behaviour as the split on 2026-10-12), kept as a backup and no longer updated — don't edit or run it. `Version\Version 1.py` / `Version 2.py` are the original Excel versions with hardcoded paths, kept for reference only.

## File Structure

```
PyWinAuto For Raw Mat\
│
├─ main.py                   ▶ RUN THIS — the flow of one run, step by step
├─ config.py                 settings: reads .env once, every other file imports from here
├─ records.py                data: ERP query → AX records, created_groups log
├─ ax_steps.py               AX part 1: open AX, New → fill → save, Create lines
├─ ax_posting.py             AX part 2: licence plate check, Posting → Release → Full Scan (Ship off)
├─ notify.py                 run log, lock file, Telegram summary / crash message
│
├─ .env                      settings + secrets (DB login, bot token) — local only, never share
├─ .env.example              template for .env (no secrets)
├─ requirements.txt          Python packages
│
├─ Data\Log\                 created_groups_YYYY-MM-DD.csv — duplicate protection, never delete
│                            run_YYYY-MM-DD.txt — full console output of every run
│                            run.lock — exists only while a run is busy
│
├─ README.md                 short overview (landing page)
├─ docs\DEVELOPER-GUIDE.md   this guide
│
├─ test.py                   old one-file version — backup only, don't edit or run
├─ locate.py                 helper: prints the mouse position every second
├─ Data\Test Manual\         old Excel test inputs (not used)
└─ Version\                  original Excel versions (Version 1.py, Version 2.py)
```

### What each file does

| File                | What it does                                                                                                                                                                                                                                                            | What's inside                                                                                                                                                                                                                                              | Edit it when…                                                                                        |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| **`main.py`**       | The only file you run. Reads like the [diagram](#how-it-works): load records → open AX → for each record: New → fill + save → Create lines → plate check → Posting → summary. Decides what happens when a step fails (skip the rest of that record, list it as failed). | No AX clicking or SQL itself — it calls the other files in order                                                                                                                                                                                           | You change the **order** of the steps, add / remove a step, or change what happens on a failure      |
| **`config.py`**     | Loads `.env` once and turns it into Python values (`FROM_SITE`, `INS_DATE`, waits, AX titles, Telegram…). Checks `RAWMAT_INS_DATE` and stops on a wrong format.                                                                                                         | Settings only, no logic                                                                                                                                                                                                                                    | You add a **new setting** to `.env` (add it here too, and to `.env.example`)                         |
| **`records.py`**    | Runs `RAWMAT_QUERY` (read-only) without the rows already in AX (`FBStateIntefaceAX = 1`, `NOT_IN_AX`), groups the rows into one record per `FTGrpRequestNo` + `VENDOR_PO` (jobs, To site, `FTBarcodeNo`), skips records already in `Data\Log\created_groups*.csv`, and writes the log line after each save.                                   | `load_records()`, `fetch_rows()`, `load_created()`, `build_records()`, `log_created()`                                                                                                                                                                     | The **query filters**, the **grouping**, a new field from the DB, or the duplicate log               |
| **`ax_steps.py`**   | Everything in AX up to and including Create lines: starts AX and navigates to the form, New → Overview, pastes PO / sites, picks the jobs in the dropdown, Ctrl+S, Create lines. Also the **shared AX helpers** that `ax_posting.py` uses.                              | `open_ax()`, `new_record()`, `fill_and_save()`, `create_lines()`; helpers `paste_text()`, `click_control()`, `find_dropdown()`, `wait_for_filter()`, `press_yes_if_asked()`, `escape_to_list()`, `mark()`; the AX state `app` / `main_window` / `main_win` | AX **navigation**, the **Tab counts** / fields of the request, the **job dropdown**, or Create lines |
| **`ax_posting.py`** | Everything in AX after Create lines: reads the licence plates, deletes the ones that are not `FTBarcodeNo`, then Posting → Release to warehouse → OK on the panel → Full Scan license plate → Yes. Ship transfer request → OK → Infolog Close is commented out (`close_infolog()` still runs before each New).               | `delete_wrong_plates()`, `scan_plates()`, `post_record()`, `click_posting_item()`, `find_release_dialog()`, `click_panel_ok()`, `close_infolog()`, `close_leftovers()`; `PLATE_DELETE_ROUNDS`, `PLATE_SCROLL_STEPS`, `SHIP_TIMEOUT`                       | The **plate check**, or a button / dialog of the **posting** part changes                            |
| **`notify.py`**     | Copies the console to `Data\Log\run_YYYY-MM-DD.txt`, holds `run.lock` so only one run is busy, sends the Telegram summary at the end and the `❌` message on a crash, closes AX. Keeps the run state (`run_created`, `run_failed`, `current_record`, `app`).            | `start_run_log()`, `take_lock()`, `send_summary()`, `on_crash()`, `close_ax()`                                                                                                                                                                             | The **Telegram message**, the run log, or the lock                                                   |

**Who uses whom:** `main.py` calls the other files; `ax_posting.py` borrows the helpers and the AX window from `ax_steps.py`; `ax_steps.py` hands the started AX to `notify.py` so a crash can close it. Every file reads its settings from `config.py`, which imports nothing of ours.

```
                    main.py
      ┌────────┬───────┴──────┬─────────────┐
      ▼        ▼              ▼             ▼
  records   ax_steps  ◄──  ax_posting    notify
              │   (helpers + AX window)    ▲
              └────────────────────────────┘
                 open_ax() hands over the AX app

  config.py ◄── read by every file
```

For which function does which step of the [diagram](#how-it-works), see [Where the code is](#where-the-code-is).

## How it works

```text
      ⏰ Manual: py main.py   ·   Server: Task Scheduler, daily ≈17:30
                                   │
                                   ▼
                      ┌──────────────────────────┐
                      │ 0. 🔒 Lock file          │ ── busy ──► stop  "Another run is still busy"
                      └────────────┬─────────────┘
                                   │ free → creates Data\Log\run.lock
                                   ▼
                      ┌──────────────────────────┐
                      │ 1. 📥 Read ERP DB        │ ◄── RAWMAT_QUERY (read-only)
                      │                          │     + RAWMAT_INS_DATE / RAWMAT_GRP_REQUEST_NO
                      │                          │     + RAWMAT_UPD_DATE[Today] (+ FBStatePicked = 1)
                      │                          │     − rows FBStateIntefaceAX = 1 (always)
                      └────────────┬─────────────┘
                                   │
                                   ▼
                      ┌──────────────────────────┐
                      │ 2. 🧮 Group + skip       │ ── skip ──► already in Data\Log\created_groups*.csv
                      │    FTGrpRequestNo + PO   │             or ≠ 1 To site (WARNING)
                      └────────────┬─────────────┘
                                   │ nothing left → 📲 "Created: 0" → stop
                                   ▼
                      ┌──────────────────────────┐
                      │ 3. 🚀 Open AX            │ HT ► Merchandise ► Transfer request
                      │                          │ raw material · maximize list
                      └────────────┬─────────────┘
                                   │
                        EACH group + PO, steps 4–9
                                   ▼
                      ┌──────────────────────────┐
                      │ 4. 📝 New → Overview     │ Tab until cursor is on empty PO
                      │                          │ ("Purchase order number", max 4)
                      │                          │ paste (Ctrl+V): PO · From site
                      │                          │ (RAWMAT_FROM_SITE) · To site (FTCmpCode)
                      └────────────┬─────────────┘
                                   │ ok          PO not reached ──► Esc ×3 · ⚠ failed · next record
                                   ▼
                      ┌──────────────────────────┐
                      │ 5. 🔽 Job dropdown       │ paste jobs + Job site filter
                      │                          │ wait_for_filter() → select all → OK
                      └────────────┬─────────────┘
                                   │ ok          error ──► Esc ×3 · ⚠ failed · next record
                                   ▼
                      ┌──────────────────────────┐
                      │ 6. 💾 Ctrl+S + log       │ ──► Data\Log\created_groups_YYYY-MM-DD.csv
                      └────────────┬─────────────┘
                                   │
                                   ▼
                      ┌──────────────────────────┐
                      │ 7. 🏭 Create lines       │ Enter ×2
                      └────────────┬─────────────┘
                                   │ ok          error ──► Esc · ⚠ failed · next record
                                   ▼
                      ┌──────────────────────────┐
                      │ 8. 🔍 Licence plates     │ plate ∉ FTBarcodeNo → tick + Delete
                      │                          │ → "Confirm deletion" → Yes
                      │                          │ none match → nothing deleted
                      └────────────┬─────────────┘
                                   │ ok          problem ──► ⚠ failed · NOT posted · next record
                                   ▼
                      ┌──────────────────────────┐
                      │ 9. 📮 Posting            │ Posting (Process group)
                      │                          │ → Release to warehouse
                      │                          │ → panel "HTTF… (1)" → OK
                      │                          │ → back to list
                      │                          │ → Full Scan license plate
                      │                          │ → Confirmation → Yes
                      │                          │ (stops here - Ship
                      │                          │  transfer request is
                      │                          │  off, done by hand)
                      └────────────┬─────────────┘
                                   │ ok          error ──► Esc · ⚠ failed · next record
                                   │ next group + PO → back to 4
                                   │ after the last one
                                   ▼
                      ┌──────────────────────────┐
                      │ 10. 📲 Telegram summary  │ ◄── token + chat ID from .env
                      │                          │ Created · Failed · Skipped · Can't create
                      └────────────┬─────────────┘
                                   │
                                   ▼
                      ┌──────────────────────────┐
                      │ 11. 🚪 Close AX          │ always (no "Press Enter")
                      └──────────────────────────┘

      ❌ Crash anywhere ──► Telegram "CRASHED" · AX closed if AX_CLOSE_AT_END=true
      📄 All console output ──► Data\Log\run_YYYY-MM-DD.txt
```

Details of each step: [What the script does](#what-the-script-does).

## Handover notes

State on **2026-10-14** (rows without a date: 2026-09-30):

|                         |                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ✅ Working              | Full run of 28 Sep data: **64/64 records in 22.7 min** (~21 s per record), 0 failures, Telegram summary sent                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| 🔴 Check in AX          | `70HN25PLI070432` (job `NI2607605`) should now have **only** the ST91 job; it was created with ST70 + ST91 before the [Job site filter](#job-site-filter-rawmat_job_site) existed                                                                                                                                                                                                                                                                                                                                                                                                                        |
| 🔴 Duplicate risk       | 4 records exist in AX **without a log line** (groups `91GRQ-2609-00437` / PO `91HF26VED060401`, `00032` / `91HF26PLI060404`, `00137`, `00136`). A run over all dates creates them again unless they are deleted in AX or added to a file in `Data\Log\`                                                                                                                                                                                                                                                                                                                                                  |
| ✅ Fixed 2026-09-30     | A failed entry now presses **Esc** 3× and **skips Create lines** (before, it ran Create lines on the unsaved row). ⚠️ Not yet seen on a real failure: check that AX really discards the row and doesn't ask "Save changes?"                                                                                                                                                                                                                                                                                                                                                                              |
| ✅ Fixed 2026-09-30     | A **crash** now sends a `❌ … CRASHED` Telegram message (tested with a simulated crash)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| ✅ Ready for a server   | Settings for an unattended server: `AX_CLOSE_AT_END`, lock file, run log, AX path / titles / menus in `.env`. See [Running on a server](#running-on-a-server)                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| 🆕 Added 2026-10-12     | **PO / From site / To site are pasted** (Ctrl+V) instead of typed, the [Licence plate check](#licence-plate-check-after-create-lines) after Create lines, then **Posting → Release to warehouse → OK → Full Scan license plate → Yes**. A failure in Create lines / plates / Posting now skips the rest of that record instead of stopping the run. ✅ Ran in AX end to end (`91GRQ-2610-00688` on 10-12, `91GRQ-2610-00717` on 10-14), both with all plates matching. ⚠️ Not seen yet: a run that really **deletes** a plate (one click on **Selected** ticks it; the Delete confirmation gets its Yes). ✅ Seen 2026-10-26, after the "Confirm deletion" fix below |
| 🆕 Split 2026-10-12     | The one-file script was split into `main.py` + 5 modules (see [File Structure](#file-structure), [Where the code is](#where-the-code-is)). Every function was moved unchanged (checked against `test.py`). ✅ Ran in AX on 2026-10-14 (`91GRQ-2610-00717`), after the import-order fix below. `py test.py` is the one-file fallback (it doesn't have Ship, Infolog or `RAWMAT_REQUEST_FROM/TO`)                                                                                                                                                                                                          |
| ✅ Fixed 2026-10-14     | **Clicks landed in the wrong place after the split**: `pyautogui` was imported before `pywinauto`, which set a different screen scaling mode (see [Design notes](#design-notes--gotchas)). `ax_steps` is now imported first                                                                                                                                                                                                                                                                                                                                                                              |
| 🆕 Added 2026-10-14     | After Full Scan: **Posting → Ship transfer request → OK → Infolog → Close**. ✅ Ship panel + OK ran in AX (`91GRQ-2610-00725`). The Infolog is closed without being read                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| ✅ Fixed 2026-10-14     | **A slow Ship broke the next record.** AX took 24+ s to ship `91GRQ-2610-00725`; the script gave up on the Infolog after 15 s and started the next record, then the late Infolog took the focus and the job dropdown never opened. Now the script waits up to **120 s** (`SHIP_TIMEOUT`) for the Infolog, which AX only shows when the Ship is done, and closes a late Infolog before each **New**. ⚠️ The 120 s wait has not run in AX yet                                                                                                                                                              |
| ✅ Fixed 2026-10-15     | **The plate check only read the ~21 rows on screen**; `00324` / `00326` (35 / 37 plates) were posted with 14 / 16 plates never checked. It now scrolls through the whole grid (see [Licence plate check](#licence-plate-check-after-create-lines)). ⚠️ Not run in AX yet                                                                                                                                                                                                                                                                                                                                 |
| ⚠️ Keep the logs closed | **Don't keep a `created_groups_*.csv` open in Excel during a run.** Excel locks the file; on 2026-10-14 this made `91GRQ-2610-00726` get saved in AX **without a log line**, and the run stopped at the next record (see [Troubleshooting](#troubleshooting))                                                                                                                                                                                                                                                                                                                                            |
| 🆕 Added 2026-10-14     | `RAWMAT_REQUEST_FROM` / `RAWMAT_REQUEST_TO`: test a range of request numbers (takes their whole groups). See [Configuration](#configuration-env)                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| 🆕 Added 2026-10-15     | `RAWMAT_UPD_DATE`: only the groups updated (`FDUpdDate`) on a date, whole groups. The run prints `Update date filter (FDUpdDate, whole groups): …` at the start. See [Configuration](#configuration-env)                                                                                                                                                                                                                                                                                                                                                                                                 |
| 🆕 Changed 2026-10-21   | `RAWMAT_UPD_DATE` now also needs **`FBStatePicked = 1`**: a group is taken when one of its rows is updated on that date **and** picked, and only its **picked** rows go to AX (NULL = not picked, left out). The run now prints `Update date filter (FDUpdDate + FBStatePicked = 1, picked rows only): …`. ⚠️ A row picked after its group + PO was created is never added (see [New PO or new jobs](#new-po-or-new-jobs-for-a-group-that-was-already-created)). ✅ Ran in AX on 2026-10-26 with `RAWMAT_UPD_DATE=TODAY`                                                                                                                                                                                                                  |
| ⚠️ Check with ERP    | **Picking usually doesn't fill `FDUpdDate`.** On 2026-10-26, 1,910 picked rows had `FDUpdDate` NULL and only 85 had one; picking fills `FTPICKEDDate` (latest 2026/10/21, latest `FDUpdDate` 2026/10/15). With `RAWMAT_UPD_DATE=TODAY`, a group picked today is only found if one of its picked rows was also **updated** today. If the goal is "picked today", the filter may need `FTPICKEDDate` instead |
| ✅ Fixed 2026-10-26     | **The plate Delete confirmation was not answered.** After the plate grid's **Delete**, AX asks **"Confirm deletion"** (Yes / No), but `press_yes_if_asked()` only looked for a dialog titled `Confirmation`, and its result was ignored. It now takes the title (`press_yes_if_asked(title="Confirm deletion")`), and the record fails with `no 'Confirm deletion' (Yes) after Delete` if it doesn't show. ✅ Ran in AX (`91GRQ-2610-00735`, `00334`: 1 plate deleted each) |
| ✅ Fixed 2026-10-26     | **The 2nd record of a run typed the PO one field off.** The Tabs into the grid were fixed (2 for the first record, 1 after), but after **Posting → Full Scan** the next **New** already puts the cursor on PO, so the 1 Tab skipped it and the job dropdown never opened (seen 10-14 ×2 and 10-26). Now `tab_to_po()` reads the focused control and Tabs until it is the empty **Purchase order number** cell (max 4), else the record fails. ✅ Ran in AX with 2 records |
| ✅ Fixed 2026-10-27     | **The Yes / No boxes were never found when they showed a moment late.** Bug from the 2026-10-26 change: inside `press_yes_if_asked()` the loop over `app.windows()` reused the name `title`, so after the first check it searched for the wrong title. A box already there on the first check was clicked (why 10-26 worked); one that showed ~0.3 s later never was, and `close_leftovers()` then found it and clicked **No**. On 2026-10-27 this hit Full Scan on `00328` and Delete on `00331`, `00338`, `00327` (plates not deleted, not posted). It was not AX being slow. Fixed (`win_title`), checked offline with a box that shows on the 3rd check. Also: the wait is `AX_CONFIRM_TIMEOUT` (default 10 s, a limit; Yes as soon as it shows), and `close_leftovers()` also runs after a failed plate check and answers **No** on a late `Confirm deletion`, so it can't block the next record. ⚠️ Not yet run in AX |
| 🆕 Added 2026-10-27     | **Wait for AX after a plate Delete.** Deleting many plates freezes AX for a while; the old fixed 1 s wait could re-tick + Delete plates AX was still removing, or send the Posting click into a frozen AX. Now `wait_ax_idle()` (`ax_steps.py`, an empty `WM_NULL` window message that only comes back when AX's screen thread is free) runs after Yes and before **Posting**, and the check re-reads the grid until the deleted plates are gone. ✅ Ran in AX (55 plates on `00338`, 2 on `00327`). The limit was first a flat 60 s: `00331` (~85 plates) froze AX for ~7 min and failed `AX still busy 60 s after Delete`, so it was not posted. Now the limit is **`AX_DELETE_SECONDS_PER_PLATE` (8 s) × plates**, at least `AX_PLATE_LOAD_TIMEOUT` (2 → 60 s, 55 → 440 s, 85 → 680 s); AX took ~5 s per plate. The run prints `Plate check: deleting N plate(s) - waiting for AX (up to … s)`. ⚠️ The per-plate limit is not yet run in AX |
| 🆕 Changed 2026-10-26   | **AX is always closed at the end of a run**; the "Press Enter to close AX" prompt is commented out in `main.py`. `AX_CLOSE_AT_END` now only decides whether AX is closed after a **crash** |
| ⏸️ Turned off 2026-10-22 | **Ship transfer request** is commented out: the run stops after **Full Scan license plate → Yes**, and requests are shipped by hand in AX. See [Ship transfer request (turned off)](#ship-transfer-request-turned-off) |
| 🆕 Added 2026-10-22     | The Telegram summary lists every group + PO that **can't be created** (more than one To site, no job number, no To site) with the reason, under **Can't create (fix the data in ERP)**. See [Telegram notification](#telegram-notification) |
| ✅ Fixed 2026-10-22     | **Plate check gave up too early.** On 2026-10-15 both records failed with `no licence plates shown after 15 s` (AX still busy ~30 s after Create lines), so nothing was posted. The wait is now up to **60 s**, set in `.env` (`AX_PLATE_LOAD_TIMEOUT`). ⚠️ Not yet run in AX |
| ✅ Fixed 2026-10-22     | **A failed Posting could block the next record.** A Release panel or Confirmation left open kept the next **New** from working, which crashed the run. Now `close_leftovers()` cancels / closes them (no Esc). ⚠️ Not yet seen on a real failure |
| ⚠️ Speed                | 10-14 split run: **93.5 s** for a 3-job / 9-plate record vs **50.5 s** on 10-12 (one file, 1 job / 2 plates). Keystroke-only steps took the same time in both; the steps that wait for AX doubled, and AX start-up was slower too (47.9 vs 27.8 s). So far that points to AX being slower that day, not the split. Compare `test.py` and `main.py` on similar records to be sure                                                                                                                                                                                                                         |
| 🆕 Added 2026-11-17     | **Rows already in AX are skipped, row by row.** Every query now keeps only rows with `FBStateIntefaceAX` 0 or NULL (`NOT_IN_AX` in `records.py`), and with `RAWMAT_UPD_DATE` the row that selects a group must be one of them too. A group + PO with some rows = 1 still runs with its other rows; a group with every row = 1 drops out. `RAWMAT_QUERY` must return `FBStateIntefaceAX`. ✅ Checked against the DB (no AX): `91GRQ-2611-00450` 3 → 2 rows, `70GRQ-2611-00401` 34 → 23 rows. ⚠️ The flag is set outside the bot (rows the bot created on 2026-11-05 are still 0), so the `created_groups` log stays as well: a group + PO in it is still skipped whole. ⚠️ Not yet run in AX |
| ⚠️ Not in the code yet  | Writing back to the database (`FBStateIntefaceAX`); the bot only reads it                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| ⚠️ Unused settings      | `.env.example` still lists a few keys from the Excel version that the scripts do not read: `RAWMAT_EXCEL_PATH`, `RAWMAT_EXCEL_PATH_LEGACY`, `TYPE_INTERVAL`, `SCREENSHOT_DIR`, `FIELD_*`                                                                                                                                                                                                                                                                                                                                                                                                                 |

---

## Requirements

- **Windows** (AX 2012 desktop client must be installed)
- **Python 3.13** (or any 3.x)
- Microsoft Dynamics AX 2012 client at:
  `C:\Program Files (x86)\Microsoft Dynamics AX\60\Client\Bin\Ax32.exe`
- Valid AX login / company access (**your company**)
- **ODBC Driver 17 for SQL Server**
- A SQL login with read access to `ERP_DB` and `MASTER_DB` on the ERP SQL Server (host in `.env`: `WISDOM_DB_SERVER`)
- _(Optional)_ A Telegram bot in the notification group, and internet access to `api.telegram.org`

### Python packages

```bash
pip install -r requirements.txt
```

| Package         | Used for                                                    |
| --------------- | ----------------------------------------------------------- |
| `pywinauto`     | Finding and clicking AX windows/menu items (UIA)            |
| `pywin32`       | Clipboard (`win32clipboard`) for pasting PO, sites and jobs |
| `pyautogui`     | Typing values and pressing keys into the AX grid            |
| `pyodbc`        | Reading the source rows from SQL Server                     |
| `python-dotenv` | Loading settings and credentials from `.env`                |
| `pillow`        | Not used any more (old screenshot versions)                 |
| `openpyxl`      | Not used any more (old Excel versions)                      |

---

### How to Run

```bash
py main.py
```

## Configuration (`.env`)

All settings live in `.env` next to `main.py` (read by `config.py`). Copy `.env.example` to `.env` and fill it in. **Never commit `.env`**: it contains the database password and the Telegram bot token.

| Setting                                                 | Required | Meaning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| ------------------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `WISDOM_DB_SERVER`                                      | yes      | SQL Server host or IP of the ERP server (the real value is only in `.env`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `WISDOM_DB_NAME`                                        | yes      | Database, `ERP_DB`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| `WISDOM_DB_USER`                                        | yes      | SQL login                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `WISDOM_DB_PASSWORD`                                    | yes      | SQL password                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `RAWMAT_FROM_SITE`                                      | yes      | Static **From site** typed into every request, e.g. `ST64`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `RAWMAT_JOB_SITE`                                       | no       | Company (**Job site**) whose jobs are ticked in the job dropdown, e.g. `ST91`. Blank = each record's own To site (`FTCmpCode`). See [Job site filter](#job-site-filter-rawmat_job_site)                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `RAWMAT_QUERY`                                          | yes      | The `SELECT` that returns the rows to create (see below)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `RAWMAT_GRP_REQUEST_NO`                                 | no       | Only process one group, e.g. `91GRQ-2609-00611`. Blank = all groups                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `RAWMAT_REQUEST_FROM` / `RAWMAT_REQUEST_TO`             | no       | Test runs: only the groups that contain a **request number** (`FTRequestNo`, e.g. `91RQM-2610000425` … `91RQM-2610000440`) in this range, both ends included; either may be blank. Takes **all** rows of those groups, also rows whose request is outside the range — filtering the rows themselves would create half a record, and the plate check would then delete the missing rows' plates. `RAWMAT_INS_DATE` and `RAWMAT_MAX_ROWS` still apply on top                                                                                                                                                                                                           |
| `RAWMAT_INS_DATE`                                       | no       | Only rows with this `FDInsDate`. **`TODAY`** = the date of each run (daily runs, the default in `.env`); or a fixed date `YYYY/MM/DD` (e.g. `2026/09/25`) to catch up one day; blank = all dates. A wrong format stops the script. See [Daily runs](#daily-runs-rawmat_ins_datetoday)                                                                                                                                                                                                                                                                                                                                                                                |
| `RAWMAT_UPD_DATE`                                       | no       | Only the groups that have a row with this **`FDUpdDate`** (update date) **and** `FBStatePicked = 1`, `YYYY/MM/DD` or `TODAY`. Takes all **picked** rows of those groups, also the ones updated on other days: often only part of a group is updated (e.g. `91GRQ-2610-00726`: 15 of 37 rows on 2026/10/15). Rows with `FBStatePicked` NULL (not picked; the column holds only 1 or NULL) are left out, so their jobs and plates are not in the AX record — and are not added by a later run. Most rows have no `FDUpdDate` at all. Blank = off. All other filters still apply (they are combined), so set `RAWMAT_INS_DATE` blank if the update date is all you want |
| `RAWMAT_MAX_ROWS`                                       | no       | Stop after this many **group + PO records** (= AX records), for test runs. Blank = no limit                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `RAWMAT_LOOKBACK_DAYS`                                  | no       | **[FIX #3]** How many days a `TODAY` date filter covers: `1` = today only, `2` = today + yesterday, … Catches rows picked after the last run of the day or on a day the server was down. A fixed date is not widened. Groups already created are skipped (created log). Blank = `1`; server with hourly runs: `2` |
| `TELEGRAM_BOT_TOKEN`                                    | no       | Bot token from @BotFather. Blank = no notification (see [Telegram notification](#telegram-notification))                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `TELEGRAM_CHAT_ID`                                      | no       | Group chat ID, starts with `-100`, e.g. `-1001234567890` (the real value is only in `.env`)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `TELEGRAM_TOPIC_ID`                                     | no       | Topic inside the group, e.g. `123`. Blank = General topic                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| `TELEGRAM_EMPTY_RUNS`                                   | no       | **[EMPTY RUN MESSAGE]** Runs without news (see *Telegram only on news*) still send a short `💤 nothing to do` message. Blank / `true` = on; hourly server runs: `false` (only news + the daily check-in) |
| `SCREEN_SIZE`                                           | no       | **[SCREEN CHECK]** Expected screen size, e.g. `1920x1080`. A run on a different size stops with a Telegram alert before AX starts (clicks would miss). Blank = not checked |
| `SCREEN_SCALE`                                          | no       | **[SCREEN CHECK]** Expected display scaling in %, e.g. `100`. Same as above. Blank = not checked |
| `AX_CLOSE_AT_END`                                       | no       | `true` = also close AX after a **crash** — for an unattended server. `false` (default) = leave AX open after a crash. A normal run always closes AX at the end                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `AX_EXE_PATH`                                           | no       | AX client. Default `C:\Program Files (x86)\Microsoft Dynamics AX\60\Client\Bin\Ax32.exe`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `AX_WINDOW_TITLE_RE`                                    | yes      | Regex for the AX main window (company name in the title bar). No default: the real value is only in `.env`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `AX_LIST_WINDOW_TITLE_RE`                               | no       | Regex for the list window. Default `.*All Transfer request.*`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `AX_HT_BUTTON` / `AX_MENU_ITEM` / `AX_FORM_LINK`        | no       | Navigation names. Defaults `HT` / `Merchandise` / `IVZ_RMRequestTable_CT`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `AX_STARTUP_WAIT` / `AX_NAV_WAIT` / `AX_FORM_LOAD_WAIT` | no       | One-time waits while AX starts / menus open / the form loads. Defaults `10` / `2` / `3` s                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |

### `RAWMAT_QUERY`

Written in single quotes so it can span several lines:

```
RAWMAT_QUERY='
SELECT T.FTGrpRequestNo, T.VENDOR_PO, T.FTOrderNo, T1.FTCmpCode, T.FTBarcodeNo, ...
  FROM [ERP_DB].[dbo].[TPRODTBookingRMAX] T
        JOIN [MASTER_DB].[dbo].[TCNMCmp] T1
        ON T.FNHSysCmpId = T1.FNHSysCmpId
'
```

Rules:

- Must start with `SELECT`. `WITH` (CTE) queries are not supported.
- **No `'` inside the query** (it would end the value) and no trailing `;`.
- Must return `FTGrpRequestNo`, `VENDOR_PO`, `FTOrderNo`, `FTCmpCode` and **`FBStateIntefaceAX`** (since 2026-11-17; without it the query fails with `Invalid column name 'FBStateIntefaceAX'`).
- Should return **`FTBarcodeNo`** for the [Licence plate check](#licence-plate-check-after-create-lines). Without it every record fails the plate check and is **not posted** (`Plate check: no FTBarcodeNo for this record - not checked`).
- **Don't use `TOP (n)`.** If `TOP` cuts a group in half, that group is created with some job numbers missing and then logged as done, so it is never fixed. `RAWMAT_GRP_REQUEST_NO` is also applied _outside_ your query (as a subquery), so `TOP` would run before the group filter.

---

## Field mapping

One AX record is created per **`FTGrpRequestNo` + `VENDOR_PO`**. All rows of that group + PO are combined:

| AX field                            | Source                                                                                                                                            |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| PO                                  | `VENDOR_PO`                                                                                                                                       |
| From site                           | `RAWMAT_FROM_SITE` (static, from `.env`)                                                                                                          |
| To site                             | `FTCmpCode` from `MASTER_DB..TCNMCmp` (must be exactly 1 per group + PO)                                                                      |
| Job number                          | Every distinct `FTOrderNo` of that group + PO, picked in the job dropdown — **only for the Job site `RAWMAT_JOB_SITE`** (or the To site if blank) |
| Licence plates (after Create lines) | Must be one of the `FTBarcodeNo` of that group + PO; other plates are deleted                                                                     |

Example: group `91GRQ-2609-00437` has 2 POs, which becomes **2** AX records:

| AX record | PO                | Job number                                  |
| --------- | ----------------- | ------------------------------------------- |
| 1         | `91HF26VED060401` | 37 jobs (`FN2600457,FN2600458,…,FN2600570`) |
| 2         | `91HZ26PLD040403` | `ZS2600199`                                 |

- Each PO only gets the jobs from its own rows, not the jobs of the other PO in the group.
- Rows with an empty `FTGrpRequestNo` (not grouped yet) or no PO are skipped.
- **Rows already in AX (`FBStateIntefaceAX = 1`) are left out, row by row** — on every run, with or without date filters. The column is a `bit`: 1 = sent to AX, 0 or NULL = not yet (NULL counts as not yet). A group + PO with some rows = 1 is still created, with only the jobs and plates of its other rows; a group + PO with every row = 1 drops out. Checked 2026-11-17 against the DB: 17 group + PO pairs had mixed rows, e.g.

  | Group / PO                            | Rows | `FBStateIntefaceAX` = 1 | Rows the bot now takes | Record                                |
  | ------------------------------------- | ---- | ----------------------- | ---------------------- | ------------------------------------- |
  | `91GRQ-2611-00450` / `91HN26PLD090600` | 3    | 1 (2026-11-16)          | 2                      | job `NI2611652`, 2 plates             |
  | `70GRQ-2611-00401` / `70HB26PLI060401` | 34   | 11 (2026-11-16)         | 23                     | jobs `BB2600064,BB2600066`, 23 plates |
- **Date filter (`RAWMAT_INS_DATE`) can split a record** if a group + PO ever has rows on two different days: filtering by one day would create it with only some of its jobs. Today no group + PO spans more than one day.
- A group + PO whose rows point to more than one To site, or that has no job number (`FTOrderNo`) or no To site (`FTCmpCode`), is skipped with a `WARNING` line instead of being guessed. It is also listed in the Telegram summary under **Can't create** (see [Telegram notification](#telegram-notification)). It is not logged as created, so it comes back on every run until the data in ERP is fixed.
- Job numbers keep the order the query returns them in.
- **Filter length:** big records produce long filter strings (the largest today is 37 jobs = 369 characters) pasted into the dropdown's filter box. Test with a small group first and check in AX that every job was picked.
- **Material type** is not typed (the Tab is skipped). AX fills the warehouse and location columns itself.

---

## Duplicate protection (daily log files in `Data\Log\`)

> [!CAUTION]
> **⚠️ DISCLAIMER: the log files are the only record-level check. The script never looks at AX.** The `FBStateIntefaceAX` flag only removes single rows (see [Field mapping](#field-mapping)); it can't replace the log, because the bot doesn't set it and ERP sets it late or not at all (`91GRQ-2610-00441`, created by the bot on 2026-11-05, still had its rows at 0 on 2026-11-17).
>
> - **Deleted a record in AX?** It is still in a log file, so the next run will **skip** it. To create it again, find its line in `Data\Log\` (the file named after the day it was created, see the `CreatedAt` column) and delete that line, matching **both** `FTGrpRequestNo` and `VENDOR_PO`, e.g. in `created_groups_2026-09-29.csv`:
>   `91GRQ-2609-00432,91HF26PLI060404,"FN2600476,FN2600480,FN2600481,FN2600486",2026-09-29 11:04:16`
>   Save the file (close it in Excel first), then re-run.
> - **Deleted a line (or a whole log file) but the record still exists in AX?** The next run creates a **duplicate** in AX.
>
> **Always keep AX and the files in `Data\Log\` in sync: delete in one, delete in the other. Never delete old log files — they still protect the records of those days.**
> A permanent fix (checking AX, or a `FBStateIntefaceAX` flag that is set as soon as a record exists in AX) is still a future feature.

The script never creates the same group + PO twice:

1. At start it reads **every** `created_groups*.csv` file in `Data\Log\` — all days, not just today — and collects the group + PO pairs in them.
2. Group + PO pairs found in any of those files (`FTGrpRequestNo` **and** `VENDOR_PO` both match) are skipped. The count is printed as `Skipped N records already created in AX (X log file(s) in ...\Data\Log)`.
3. Right after each record is saved (Ctrl+S), its group + PO is appended to **today's** file, `Data\Log\created_groups_YYYY-MM-DD.csv`:
   - The first save of the day creates the file (and the `Data\Log\` folder if missing).
   - A second (third, …) run on the same day **appends** to the same file.
   - The date is taken at the moment of saving, so a run that goes past midnight continues in the next day's file.

```
Data\Log\
  created_groups.csv              <- older, undated file: still read
  created_groups_2026-09-29.csv
  created_groups_2026-09-30.csv
```

Each file looks like:

```
FTGrpRequestNo,VENDOR_PO,JobNumbers,CreatedAt
91GRQ-2609-00611,91HF26PLI060407,"FN2600572,FN2600576,FN2600577,FN2600578,FN2600583,FN2600585",2026-09-29 16:19:28
```

- A record whose entry failed with an error is **not** logged, so it is retried next run.
- Records created in AX by hand or by an earlier version of the script are **not** known to the files. Add a line for them (any `created_groups*.csv` in `Data\Log\` works) if you want them skipped.
- Files opened and saved in Excel are still read correctly.
- Nothing is written back to the database: the bot only **reads** `FBStateIntefaceAX`, it never sets it.

### New PO or new jobs for a group that was already created

The log matches on **both** `FTGrpRequestNo` and `VENDOR_PO`, so each PO of a group is checked on its own.

**A new PO in an already-created group → a new AX record is created.**
That group + PO is not in the log yet. This covers a group with 2 POs where only the first was created (e.g. because of `RAWMAT_MAX_ROWS`), and a PO added to the group in ERP later on. Example with group `91GRQ-2609-00431`:

| Group + PO                  | In log?          | Next run                                        |
| --------------------------- | ---------------- | ----------------------------------------------- |
| `00031` + `91HF26PLI060403` | ✅ yes (created) | **skipped**                                     |
| `00031` + `91HN26PLI080407` | ❌ no            | **creates a new AX record** with its own job(s) |

**New jobs for a group + PO that was already created → nothing happens.**
That group + PO is already in the log, so it is skipped and the existing AX record is **not** updated with the extra jobs. Add them in AX by hand, or delete the record in AX **and** its log line so the next run creates it again with all jobs.

**A row picked after its group + PO was created → nothing happens either.**
With `RAWMAT_UPD_DATE`, rows with `FBStatePicked` NULL are left out. E.g. `91GRQ-2610-00413` is updated today with 1 row not picked yet: the record is created without that row's job and plate. When the row is picked later, the group + PO is already in the log, so it is skipped — add the row in AX by hand.

**Rows already in AX don't change this.** The `FBStateIntefaceAX` filter works per row, but the log check comes after it and works per group + PO: if the group + PO is in the log, its rows that are still 0 are skipped too. The row-by-row skip only helps a group + PO the bot has **not** created yet (e.g. one whose first rows were sent to AX by hand or by another interface).

> [!NOTE]
> Records are processed in the order their rows come back from `RAWMAT_QUERY`. The query has no `ORDER BY`, so the POs of one group are not necessarily next to each other. With `RAWMAT_MAX_ROWS` the second PO of a group may come many records later (e.g. `00031`'s second PO is record #191 of 280).

---

## How to run

1. Close any open AX clients.
2. Check `.env`: `RAWMAT_INS_DATE=TODAY` for the daily run. For a first test set `RAWMAT_MAX_ROWS=1`, or `RAWMAT_GRP_REQUEST_NO` to one small group.
3. Run:

   ```bash
   py main.py
   ```

4. **Do not touch the mouse or keyboard while it runs.** `pyautogui` sends real keystrokes to whatever window is focused.
5. When finished it prints `Done!`, sends the run summary to Telegram and closes AX by itself (no "Press Enter"; the old prompt is commented out at the end of `main.py`).

### What each file does during a run

You only start `main.py`; it calls the other files in this order:

| #   | File            | What happens                                                                                                                                                   | What you see in the console                                                                                                                |
| --- | --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| 1   | `config.py`     | `.env` is read. A wrong `RAWMAT_INS_DATE` or a missing required setting stops the run here, before anything else                                               | — (or the error)                                                                                                                           |
| 2   | `notify.py`     | From now on the console is also written to `Data\Log\run_YYYY-MM-DD.txt`. The lock file `Data\Log\run.lock` is created; if another run is busy, this run stops | `Another run is still busy (PID …)` if so                                                                                                  |
| 3   | `main.py`       | Prints the date filter and switches on the crash handler (from `notify.py`)                                                                                    | `Date filter (FDInsDate): 2026/10/12`, `Rows with FBStateIntefaceAX = 1 (already in AX) are left out, row by row`                          |
| 4   | `records.py`    | Runs `RAWMAT_QUERY` without rows `FBStateIntefaceAX = 1`, groups the rows per group + PO, skips the ones already in `Data\Log\created_groups*.csv`            | `Skipped N records already created in AX …`, `WARNING: skipped group …` per group that can't be created, `Found N records to create`, one line per record. Nothing to do → Telegram `Created: 0` (with any **Can't create** list), stop |
| 5   | `ax_steps.py`   | Starts AX, waits `AX_STARTUP_WAIT` (~10 s), navigates HT ► Merchandise ► Transfer request, maximizes the list                                                  | `Connected to AX!`, `Step 1` … `Step 5`, `TIMING DB query + AX start + navigation`                                                         |
| 6   | `ax_steps.py`   | **Per record:** New → Overview → paste PO / sites → job dropdown → Ctrl+S                                                                                      | `--- Processing group … / PO: … ---`, `TIMING …` lines                                                                                     |
| 7   | `records.py`    | **Per record, right after Ctrl+S:** the group + PO is added to today's `created_groups_YYYY-MM-DD.csv`                                                         | `Successfully finished PO: …`                                                                                                              |
| 8   | `ax_steps.py`   | **Per record:** Create lines                                                                                                                                   | `Clicked 'Create lines'…`, `Step 6: Focused on Create Line`                                                                                |
| 9   | `ax_posting.py` | **Per record:** licence plate check, then Posting → Release to warehouse → OK → Full Scan → Yes. Stops there (Ship is turned off)                              | `Plate check: …`, `Clicked 'Posting'` … `Clicked Yes - full scan confirmed`, `TIMING Full Scan license plate + Yes`                         |
| 10  | `notify.py`     | Telegram summary, then closes AX.                      The lock file is removed when the script ends                                                           | `Done!`, `Telegram notification sent.`                                                                                                     |

- A failure in steps 6–9 skips the rest of **that** record and goes on with the next one (see [What the script does](#what-the-script-does)).
- A crash anywhere sends the `❌` Telegram message from `notify.py`, and closes AX when `AX_CLOSE_AT_END=true`.

### Daily runs (`RAWMAT_INS_DATE=TODAY`)

The project is meant to run **once a day**. With `RAWMAT_INS_DATE=TODAY`, each run takes only the bookings whose `FDInsDate` is the date of that run (the console prints e.g. `Date filter (FDInsDate): 2026/09/30`, and Telegram shows `📅 Bookings of 2026/09/30`).

- **When to run:** bookings are entered in ERP in the **afternoon** (seen: 21 Sep 15:22–15:25, 23 Sep 14:47–15:40, 24 Sep 15:13–15:17, 28 Sep 16:25–16:34). A run at about **17:30** catches them; a morning run finds nothing.
- **Catching up a missed day** (PC off, AX down, crash): in `.env` set the fixed date, e.g. `RAWMAT_INS_DATE=2026/09/25` (format `YYYY/MM/DD`, not `25/09/2026`), run once, then **set it back to `TODAY`**. Records already in the log are skipped, so this never duplicates.
- ⚠️ **What `TODAY` misses on its own:** a day whose run did not happen, and bookings entered **after** that day's run. Neither is picked up by later daily runs; catch them up with a fixed date.
- A day without bookings creates nothing and sends `Created: 0`.

---

## What the script does

1. Loads `.env`, runs `RAWMAT_QUERY` (read-only connection) without the rows already in AX (`FBStateIntefaceAX = 1`), groups the rows by `FTGrpRequestNo` + `VENDOR_PO` and skips pairs already in any log file in `Data\Log\`.
2. Starts AX and connects to the main AX window (`AX_WINDOW_TITLE_RE`) of **that** AX process.
3. Navigates: **HT ► menu → Merchandise → Transfer request raw material**.
4. Focuses and maximizes the **All Transfer request** list window.
5. For each group + PO:
   - Clicks **New**, then the **Overview** tab.
   - Tabs into the grid until the cursor is in the empty **Purchase order number** cell (checked each Tab, max 4). The count differs: 2 for the first record, 1 after Create lines, 0 after Posting. Not reached = the record fails, nothing is typed.
   - Pastes PO → Tab, Tab → From site → Tab, Tab → To site → Tab, Tab, Tab (Job number cell). All three are **pasted** with Ctrl+V (`paste_text()`), not typed.
   - Opens the **job dropdown** with **Alt+Down** (found with a fast first-level search), clicks its filter box, **pastes** the jobs comma-separated with Ctrl+V (`FN2600572,FN2600576,…`, a comma means OR in an AX filter) and presses Enter. The clipboard is overwritten.
   - Clicks the filter box under **Job site**, pastes the company (`RAWMAT_JOB_SITE`, e.g. `ST91`, or the record's To site if blank) and presses Enter. A job can exist for several companies (e.g. `NI2607605` for ST70 and ST91); only this one may be ticked.
   - **Checks the filter** (`wait_for_filter()`): waits until the dropdown shows **only** our jobs **and only our Job site** before ticking select-all, so a slow AX can't make it tick the unfiltered list or another company's job.
   - Ticks the **select-all** checkbox so every filtered job is picked, then clicks **OK**.
   - Tab to commit the cell, saves with **Ctrl+S** and logs the group + PO to today's `Data\Log\created_groups_YYYY-MM-DD.csv`.
   - Clicks **Create lines**, focuses the dialog, and presses **Enter** twice to confirm.
   - **Licence plate check:** reads the plates in the **License plate Pack/Roll** grid, ticks every plate that is not one of the group + PO's `FTBarcodeNo` and clicks that grid's **Delete** (see [Licence plate check](#licence-plate-check-after-create-lines)). A problem here lists the record as failed but does not stop the run.
   - **Posting:** only when the plate check passed, clicks the **Posting** menu button (action pane, **Process** group), then **Release to warehouse** in the menu it opens (`click_posting_item()`: the `DropDown` menu is a direct child of the main window, so only the first level is searched; exact name, because **Ship transfer request** is right below it). If the item doesn't show within 5 s the script presses Esc and lists the record as failed. Release to warehouse opens a **panel in its own window**, titled with the request number (e.g. `HTTF261003183 (1)`). The title changes per record, so `find_release_dialog()` looks for the window holding a `SysOperationTemplateForm` pane (skipping the two big AX windows, up to 15 s), focuses it and clicks that form's **OK** with `click_input()`. Then it focuses the list window again and clicks **Full Scan license plate** in the plate grid's own buttons (`License plate Pack/Roll` pane, next to Delete / Cancel scanned), and clicks **Yes** on the **Confirmation** dialog that follows (waits up to 10 s). **That is the last step: the request is not shipped** (see [Ship transfer request (turned off)](#ship-transfer-request-turned-off)). Before each next **New**, any open Infolog is still closed (`close_infolog(timeout=0)`). A record whose plate check failed is **not posted**: post it by hand after fixing the plates.
   - **If a step fails, the rest of that record is skipped** and the run goes on with the next record (the record is listed under **Failed** in Telegram):

     | Fails in                                       | Saved / logged? | Then                                                                        |
     | ---------------------------------------------- | --------------- | --------------------------------------------------------------------------- |
     | New → fill → job dropdown → Ctrl+S             | No              | Esc 3× (closes the dropdown, cancels the unsaved row); **retried next run** |
     | Create lines                                   | Yes             | Esc; no plate check, no Posting. Finish it by hand                          |
     | Licence plate check                            | Yes             | Not posted. Fix the plates, then post by hand                               |
     | Posting → Release → Full Scan                  | Yes             | `close_leftovers()` closes what it left open (below). Finish the remaining steps by hand (the log shows the last one that worked) |

     Only a failure in the first row is retried by the next run: the others are already in the `created_groups` log.

     **After a failed plate check or Posting**, `close_leftovers()` (`ax_posting.py`) closes whatever it left open, so the next record's **New** isn't blocked: **Cancel** on a Release / Ship panel, **No** on a leftover `Confirmation` (so Full Scan is **not** done) or `Confirm deletion` (plates **not** deleted), **Close** on an Infolog, then it focuses the list again. It prints `Closed after the failed plate check: …` / `Closed after the failed Posting: …`. It clicks those buttons instead of pressing Esc: with nothing open, Esc on the list window may close the form. ⚠️ Not yet seen on a real failure.

6. Returns focus to the list and repeats.
7. Sends a summary of the run to the Telegram group.

8. Closes AX (always; `AX_CLOSE_AT_END` only matters after a crash).

#### Ship transfer request (turned off)

`post_record()` stops after **Full Scan license plate → Yes**: the **Ship transfer request** block at the end of it in `ax_posting.py` is commented out, so **every created request still has to be shipped by hand in AX**. The code is kept as it ran in AX on 2026-10-14 (`91GRQ-2610-00725`). When it is turned back on (uncomment the block), it clicks **Posting** again and **Ship transfer request** in the same menu (same `click_posting_item()`). Ship opens the same kind of panel as Release (own window titled with the request number, `SysOperationTemplateForm`), and its **OK** is clicked the same way (`click_panel_ok()`). AX then shows an **Infolog** (own window `Infolog (1)`, `SysInfologBrowser` pane); `close_infolog()` waits up to `SHIP_TIMEOUT` (120 s) for it, because it only shows when AX has finished shipping, and clicks **Close**. ⚠️ The Infolog is closed without reading it: if AX reported an error there, it is not in the run log. ⚠️ The 120 s wait has never run in AX. Then also add "→ Ship" back to the README, the flow diagram and step 9 above.

If the script **crashes** anywhere, it still sends a `❌` Telegram message (and closes AX when `AX_CLOSE_AT_END=true`).

No screenshots are taken. Check the result in AX, the console output, the Telegram summary and the log files in `Data\Log\`.

### Licence plate check (after Create lines)

Create lines fills the **License plate Pack/Roll** grid under the request. Every plate there must be one of the `FTBarcodeNo` of the record's rows (key: `FTGrpRequestNo` + `VENDOR_PO`). `delete_wrong_plates()` in `ax_posting.py`:

1. Waits up to **60 s** (`AX_PLATE_LOAD_TIMEOUT` in `.env`) for plates to show in the grid. It is only a limit: the check goes on as soon as the plates show, so a normal record waits no longer than before. On 2026-10-15 the old 15 s was too short: AX was still busy ~30 s after Create lines and both records failed with `no licence plates shown after 15 s`.
2. Reads **every** plate, not only the ~21 rows on screen (`scan_plates()`): scrolls the grid to the top with the **mouse wheel**, reads the cells `Licence plate Row N` (note the spelling **Licence**) of the rows drawn, scrolls down, and repeats until the rows stop changing. Plate and `FTBarcodeNo` are compared without case and surrounding spaces.
3. If a plate is **not** in `FTBarcodeNo`: scans again and clicks the `Selected Row N` checkbox of each wrong plate while its row is on screen.
4. Clicks the **Delete** menu item of the plate grid itself (`CopyOfButtonGroup` inside the `License plate Pack/Roll` pane, not the main toolbar's Delete) and clicks **Yes** on the **"Confirm deletion"** dialog (`press_yes_if_asked(title="Confirm deletion")`, up to `AX_CONFIRM_TIMEOUT`, default 10 s; Yes is clicked as soon as it shows). If it doesn't show, the record fails and is not posted. After Yes it waits until AX is free again (`wait_ax_idle()`) and re-reads the grid until the deleted plates are gone, up to `AX_DELETE_SECONDS_PER_PLATE` × plates (at least `AX_PLATE_LOAD_TIMEOUT`), so a slow delete is never ticked + deleted twice. AX needs ~5 s per plate: 85 plates ≈ 7 min.
5. Scans the whole grid again to make sure they are gone; up to **5 passes** (`PLATE_DELETE_ROUNDS`). The grid is left scrolled to the top.

| Situation                                                                                          | What happens                                                                                                                        |
| -------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| All plates are in `FTBarcodeNo`                                                                    | `Plate check: N plate(s) in AX, all in FTBarcodeNo (M FTBarcodeNo)`, nothing deleted                                                |
| Fewer plates in AX than `FTBarcodeNo`                                                              | Same, plus `WARNING: Plate check: K FTBarcodeNo plate(s) not in AX`. Still posted (nothing wrong to delete); check the record in AX |
| Some plates are not                                                                                | Ticked + deleted: `Plate check: deleted N plate(s) not in FTBarcodeNo: [...]`                                                       |
| No plates shown after 60 s                                                                         | Record listed as failed: `Plate check: no licence plates shown after 60 s`                                                          |
| **None** of the plates is a `FTBarcodeNo`                                                          | **Nothing deleted**, record listed as failed. More likely the wrong grid / record than every plate being wrong                      |
| Plate values can't be read, or no `FTBarcodeNo` in the query                                       | Nothing deleted, record listed as failed (`... - not checked`)                                                                      |
| No **Delete** in the plate grid, or wrong plates left after 5 passes                               | Record listed as failed (the error lists the menu items found)                                                                      |
| A scroll jumped over rows, or the end of the list not reached in 30 scrolls (`PLATE_SCROLL_STEPS`) | Record listed as failed (`... - not checked`)                                                                                       |

- **Only the first three rows go on to Posting.** In every other case the record is listed as failed and **not posted**, so unchecked plates are never posted.
- The record is already saved and logged at this point, so a failed plate check is **not** retried by the next run. Fix the plates in AX by hand. Such a record shows under both **Created** and **Failed** in Telegram.
- **Why the scrolling:** AX only draws the rows on screen (about 21; fewer on a smaller screen). Until 2026-10-15 only those were read: `00324` / `00326` logged "all 21 plate(s) match" with 35 / 37 plates, and the rest were never checked.
- **The scroll never skips rows unread:** every page must still show the last plate of the page before. The first scroll is one wheel notch, to learn how many rows a notch moves; after that it scrolls almost a page at a time (2 rows overlap). If a page doesn't overlap, the check fails instead of guessing.
- The **mouse wheel** is used because it never clicks a cell, so scrolling can't tick or untick a plate. The mouse moves to the middle of the grid for it.
- ⚠️ Not run in AX yet (tested only against a simulated grid: 10 to 200 plates, 12 or 21 visible rows, 1 to 7 rows per notch). Check on the first run: the wheel really scrolls the grid, and a ticked plate stays ticked after scrolling.
- Console timing line: `TIMING Licence plate check`.

#### Which plates are kept and which are deleted

- **The list it compares against** is every distinct `FTBarcodeNo` of the record's rows, **as `RAWMAT_QUERY` + the filters returned them** (`build_records()` in `records.py`). With `RAWMAT_UPD_DATE`, only **picked** rows (`FBStatePicked = 1`) are in it, so a plate of a row not picked yet counts as wrong and is **deleted**. That is on purpose: a plate that is not picked must not be transferred.
- **A plate that is in `FTBarcodeNo` is never deleted.** Only plates in AX that are not in the list are ticked.
- **The check can only remove plates, never add them.** Which plates show up is decided by AX's **Create lines**. A `FTBarcodeNo` plate that AX did not offer is only reported (`WARNING: Plate check: K FTBarcodeNo plate(s) not in AX`), and the record is still posted. Check those plates in AX.
- **Plates already sent to AX (`FBStateIntefaceAX = 1`) were not offered by Create lines** in the example below. Since 2026-11-17 those rows are left out of the query, so they are no longer in the compare list and no longer give the `not in AX` warning. ⚠️ Seen once (2026-11-05), worked out from the counts: the run log only prints how many plates AX showed, not which ones.

Example, 2026-11-05, group `91GRQ-2611-00416` / PO `91HN26PLI080432` (AX record `HTTF261100716`), run with `RAWMAT_UPD_DATE=2026/11/04`. The database has 26 rows, and AX ended up with 11 plates:

| Rows | `FBStatePicked` | `FBStateIntefaceAX`                        | In the compare list? | What happened                                              |
| ---- | --------------- | ------------------------------------------ | -------------------- | ---------------------------------------------------------- |
| 11   | 1               | 0                                          | yes                  | Offered by Create lines, kept → the **11 plates in AX**    |
| 2    | NULL            | 0                                          | no (not picked)      | Offered by Create lines, **deleted** (`HT26100022713`, `HT26100022714`) |
| 13   | 1               | 1 (`FDStateIntefaceAXDate` 2026-11-04, before the run) | yes                  | **Not offered** by Create lines → `WARNING: 13 FTBarcodeNo plate(s) not in AX` |

The 13 had been sent to AX on 2026-11-04 by something other than the bot (no bot log has this PO before 2026-11-05). Look for them on another transfer request in AX.

### Where the code is

| Step of a record (diagram number)                                                  | File            | Function                                                               |
| ---------------------------------------------------------------------------------- | --------------- | ---------------------------------------------------------------------- |
| Lock file, run log (0)                                                             | `notify.py`     | `take_lock()`, `start_run_log()`                                       |
| Read DB, group, skip logged (1–2)                                                  | `records.py`    | `load_records()` → `fetch_rows()`, `load_created()`, `build_records()` |
| Open AX + navigate (3)                                                             | `ax_steps.py`   | `open_ax()`                                                            |
| New → Overview (4)                                                                 | `ax_steps.py`   | `new_record()`                                                         |
| Paste PO / sites, job dropdown, Ctrl+S (4–6)                                       | `ax_steps.py`   | `fill_and_save()` (uses `tab_to_po()`, `find_dropdown()`, `wait_for_filter()`) |
| Write the log line (6)                                                             | `records.py`    | `log_created()`                                                        |
| Create lines (7)                                                                   | `ax_steps.py`   | `create_lines()`                                                       |
| Licence plate check (8)                                                            | `ax_posting.py` | `delete_wrong_plates()`                                                |
| Posting → Release → OK → Full Scan → Yes (9); Ship → OK → Infolog Close (off)      | `ax_posting.py` | `post_record()`                                                        |
| Telegram summary / crash message (10)                                              | `notify.py`     | `send_summary()`, `on_crash()`                                         |
| Close AX (11)                                                                      | `notify.py`     | `close_ax()`                                                           |

The order of the steps, and what happens when one fails, is only in `main.py`. Settings (`.env`) are read in `config.py`. Timeouts that are not in `.env` sit at the top of their step: `FILTER_TIMEOUT` in `ax_steps.py`, `PLATE_DELETE_ROUNDS` / `PLATE_SCROLL_STEPS` / `SHIP_TIMEOUT` in `ax_posting.py` (the plate wait is in `.env`: `AX_PLATE_LOAD_TIMEOUT`).

---

## Telegram notification

When a run finishes, the bot posts a summary to the team's Telegram group (topic from `TELEGRAM_TOPIC_ID`). Example with the data of the 28 Sep run (first 3 of 64 lines):

```
✅ Transfer Raw Material - run finished
🕒 2026-09-29 16:51 → 17:14 (23 min)
📅 Bookings of 2026/09/28
Created: 64 | Failed: 0 | Skipped (already in AX): 0 | Can't create: 0

Created:
• 91GRQ-2609-00425 / 91HN26PLI070406 - 1 job(s)
• 91GRQ-2609-00423 / 91HN26PLI040427 - 1 job(s)
• 91GRQ-2609-00402 / 70HN25PLI070432 - 1 job(s)
…
```

The `📅 Bookings of …` line appears whenever `RAWMAT_INS_DATE` is set (`TODAY` or a fixed date).

- If any entry failed, the icon is ⚠️ and a **Failed:** list shows each group / PO with the error.
- **Skipped (already in AX)** is only a count: these are in `Data\Log\created_groups*.csv` already, which is normal.
- **Can't create** counts the group + PO pairs whose data can't become an AX record. They are listed with the reason, and the icon is ⚠️:

  ```
  Can't create (fix the data in ERP):
  • 91GRQ-2610-00450 / 91HZ26PLD070461 - 2 To sites: ST91, ST70
  • 91GRQ-2610-00451 / 91HZ26PLD070462 - no job number (FTOrderNo)
  • 91GRQ-2610-00452 / 91HZ26PLD070463 - no To site (FTCmpCode)
  ```

  At most 20 are listed (Telegram's message limit); the rest are counted as `… and N more - see the run log`, where each one has its own `WARNING: skipped group …` line. They are listed again on every run until the data is fixed. Rows with no `FTGrpRequestNo` or no `VENDOR_PO` are not listed: they are not grouped yet, which is normal.
- A run with nothing new to create also sends a message (`Created: 0`).
- It is sent at `Done!`, before AX is closed.

**If the script crashes** (e.g. "AX window not found"), a separate message is sent instead of the summary:

```
❌ Transfer Raw Material - CRASHED
🕒 2026-09-30 09:51 at 91GRQ-2609-00425 / 91HN26PLI070406
RuntimeError: simulated crash in AX step
Created before the crash: 0 | Failed: 0
Check the run log in Data\Log\ and the last record in AX.
```

Stopping the script with Ctrl+C sends the same message with `stopped by user`.

> [!WARNING]
> **No message at all** is possible only if the machine itself stops (power off, killed process) or Telegram is unreachable. Then check `Data\Log\run_YYYY-MM-DD.txt`.

**If Telegram is not set up or not reachable**, the script prints `Telegram not configured` or `WARNING: Telegram notification failed` and carries on. It never stops AX entry. The token is never printed.

### Setup

1. **Bot:** in Telegram, open **@BotFather** → `/newbot` → copy the token into `TELEGRAM_BOT_TOKEN`. Treat the token like a password.
2. **Group:** add the bot to the group (as admin, or at least allowed to post).
3. **Chat ID:** a private group link looks like `https://t.me/c/1234567890/123`. The chat ID is `-100` + the first number: `-1001234567890`. Put that in `TELEGRAM_CHAT_ID`. Don't paste the whole link.
4. **Topic:** if the group uses topics, the second number of a topic link (`123`) goes in `TELEGRAM_TOPIC_ID`. Leave it blank to post in **General**.

### Changing the bot

- **Display name:** @BotFather → `/setname` → pick the bot → type the new name. Nothing to change in the script: it only uses the token, which stays the same.
- **Photo / description:** @BotFather → `/setuserpic`, `/setdescription`, `/setabouttext`.
- **Username** (`@..._bot`) can't be changed. For a new username, create a new bot with `/newbot`, add it to the group, and put its token in `.env`.

---

## Optimize

The first full version took about **2 min 20 s per record**, so all 282 open records would have taken **~9 hours**. After the changes below it takes about **21–28 s per record** (~2 hours for 282). Most of what is left is AX itself.

### Where the time went

Every record spent its time on three things:

1. **Searching for controls in AX (the biggest part).** A pywinauto spec like `main_window.child_window(title="New")` searches AX's **whole** window tree every time it is used, and that tree is huge (every grid row and cell is an element). The script did about 6 of these searches per record, each taking several seconds.
2. **Fixed `time.sleep(...)` waits:** ~30 s per record, waiting the full time even when AX was already ready.
3. **Screenshots:** 3 per record, ~1–1.5 s, plus 846 image files for a full run.

### What was changed

| Change                                                                                                                                                                                                                                                                                                                                                                                                                                             | Effect                                                                      |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| **Find fixed controls once.** New, Overview and Create lines are looked up in the first record, stored, and clicked directly after that (`click_control(...)`). If AX redraws and a stored control stops working, the script prints `'…' control changed - searching for it again` and searches once more.                                                                                                                                         | New / Create lines: **2–4 s → 0.1 s**                                       |
| **Job dropdown searched once.** The dropdown is found once per record (see _Fast dropdown search_ below). The header and **OK** are then looked up **inside the dropdown only**. Before, the whole window was searched 3× per record. `wait("visible")` is not used here because it searches again after waiting.                                                                                                                                  | Header lookup: **0.1–0.2 s**                                                |
| **Stored main window.** Re-focusing the list uses the window found at the start (`main_win`) instead of looking it up again.                                                                                                                                                                                                                                                                                                                       | small                                                                       |
| **Shorter, configurable waits** (`AX_SKIP_WAIT` / `AX_FIELD_WAIT` / `AX_STEP_WAIT` / `AX_SAVE_WAIT` in `.env`, see [Design notes](#design-notes--gotchas)). Waits kept where AX really works: after the job filter and after Ctrl+S (2 s).                                                                                                                                                                                                         | fixed waits **~30 s → ~13 s**                                               |
| **Create lines dialog:** waits until it opens instead of a fixed 2 s.                                                                                                                                                                                                                                                                                                                                                                              | small                                                                       |
| **No re-focus after the last record.** Re-focusing waits until AX has finished Create lines; after the last record there is no next New, so it is skipped.                                                                                                                                                                                                                                                                                         | saves one AX wait per run                                                   |
| **Screenshots removed.**                                                                                                                                                                                                                                                                                                                                                                                                                           | ~1–1.5 s per record, no image files                                         |
| **Fast dropdown search** (`find_dropdown()`). The dropdown's frame (`AxPopupFrame`) is a **direct child** of the main window, so only the first level is searched instead of every grid cell. Everything the script needs (filter box, select-all, job rows, OK) is inside that frame. If it is not found there within 5 s, the script prints `Dropdown not found at the first level - doing a full search` and falls back to the old full search. | **4–6 s → 0.7–1.6 s**                                                       |
| **Paste the job list** (`paste_text()`): the jobs are put on the clipboard and pasted into the dropdown filter with Ctrl+V instead of typed character by character. **Overwrites the clipboard.**                                                                                                                                                                                                                                                  | Dropdown filter + tick + OK: **~12 s → ~5.5 s** (13 jobs)                   |
| **Check the job filter instead of a fixed wait** (`wait_for_filter()`, see below).                                                                                                                                                                                                                                                                                                                                                                 | **2 s → ~0.3–0.4 s** after Enter (measured, 10 records); safe on a slow day |

### Safety check: job filter (`wait_for_filter()`)

After the job list and the Job site are pasted into the dropdown filters, AX needs a moment to filter. If select-all were clicked before that, it would tick the **unfiltered** list and save **wrong or far too many jobs**. So instead of a fixed 2 s, the script reads the **job number and Job site** of the visible rows (~9, inside the dropdown only) every 0.3 s:

| Situation                                                            | What happens                                                                                                                                                                                                         |
| -------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Only our jobs, only our Job site are showing                         | Clicks select-all right away (measured ~0.3–0.4 s after Enter)                                                                                                                                                       |
| Unfiltered list, or another company's row (e.g. ST70), still showing | Keeps checking                                                                                                                                                                                                       |
| Still not right after **10 s** (`FILTER_TIMEOUT` in `ax_steps.py`)   | Record fails with `Job filter not applied after 10 s (dropdown shows e.g. [('NI2607605', 'ST70'), ...], expected site ST91)`. **Nothing wrong is ticked.**                                                           |
| AX doesn't give back the row values                                  | Prints `Filter check: can't read the dropdown rows - using the fixed wait` **once**, then uses the old fixed wait (`AX_SAVE_WAIT`, 2 s) for the rest of the run. The Job site filter is still set, just not verified |

The console shows the time as `TIMING Job + site filter applied`. Reading the row values was confirmed on a real run (10 records, no "can't read" message).

### Job site filter (`RAWMAT_JOB_SITE`)

A job number can exist in AX for **several companies**. Example: record `70HN25PLI070432`, job `NI2607605` is in the dropdown for **ST70** and **ST91**. Filtering only on the job number ticked both, so the AX record got the ST70 job as well. The script therefore also filters the dropdown's **Job site** column:

| `.env`                     | Job site used in the dropdown                                             |
| -------------------------- | ------------------------------------------------------------------------- |
| `RAWMAT_JOB_SITE=ST91`     | `ST91` for every record. To switch company later, change it (e.g. `ST70`) |
| `RAWMAT_JOB_SITE=` (blank) | Each record's own To site (`FTCmpCode`)                                   |

- Lower case is fine (`ht91` → `ST91`).
- If a record's To site differs from `RAWMAT_JOB_SITE`, the console prints `WARNING: Job site filter ST70 differs from this record's To site ST91 (RAWMAT_JOB_SITE)`. The record is still created, with the jobs of the company from `.env`.
- This setting **only** decides which jobs are picked in the dropdown. The **To site** field is still filled from `FTCmpCode`.
- The extra filter adds roughly **1.5–2 s per record** (not measured yet).

> [!WARNING]
> Records created **before** this filter existed may contain jobs of another company. Known: `70HN25PLI070432` (group `91GRQ-2609-00402`) has `NI2607605` for ST70 and ST91. Check the records from the 2026-09-29 run of 28 Sep data in AX, and fix them there (or delete the record **and** its log line so the script creates it again).

### What did **not** work

`wait_not("visible")` (wait until the dropdown / Create lines dialog has closed) made the run **slower** (4 min → 5 min for 2 records). To see that a control is gone, pywinauto has to search the whole window tree, repeatedly. They were replaced by short fixed waits. **Don't use `wait_not()` on controls inside the AX window.**

### Measured result (2 records, 13 and 12 jobs)

Same 2 records in each run. _Before_ = found-once controls and shorter waits; _After_ = plus fast dropdown search and pasted job list.

| Step                                | Before, rec. 1 | Before, rec. 2 | **After, rec. 1** | **After, rec. 2**       |
| ----------------------------------- | -------------- | -------------- | ----------------- | ----------------------- |
| Find + click New                    | 2.3 s          | 0.1 s          | 2.5 s             | **0.1 s**               |
| Wait + find/click Overview          | 2.6 s          | 1.6 s          | 2.4 s             | 1.6 s                   |
| Tab + type PO / sites               | 6.1 s          | 5.5 s          | 6.1 s             | 5.5 s                   |
| Open dropdown                       | 4.0 s          | 6.2 s          | **0.7 s**         | **1.6 s**               |
| Find dropdown header                | 0.1 s          | 0.2 s          | 0.1 s             | 0.1 s                   |
| Dropdown filter + tick + OK         | 12.3 s         | 11.7 s         | **5.5 s**         | **5.6 s**               |
| Tab + Ctrl+S                        | 2.7 s          | 2.7 s          | 2.7 s             | 2.7 s                   |
| Find + click Create lines           | 4.2 s          | 0.1 s          | 3.7 s             | **0.1 s**               |
| Create lines dialog + 2× Enter      | 3.8 s          | 3.4 s          | 3.5 s             | 3.5 s                   |
| Re-focus list (AX generating lines) | 5.8 s          | 33.1 s         | 0.6 s             | _skipped (last record)_ |
| **Total**                           | **43.9 s**     | **64.7 s**     | **27.9 s**        | **20.8 s**              |

The first record is always a bit slower: it searches New, Overview and Create lines for the first time. The very first version took ~140 s per record.

### What is left

- **AX generating lines after Create lines → OK (~6–33 s).** Re-focusing the list waits until AX has finished, so this is AX's own processing time, not the script. It can only be made faster on the AX side (AX admin / developer). To check: do Create lines by hand and time it.
- **Possible further script speed-ups (not done, on purpose):**
  - **Lower pyautogui's pause** (`pyautogui.PAUSE`, 0.1 s after every key press / click) to ~0.02 s: ~1–2 s per record. Left as is.
  - **Skip the Overview click** when that tab is already open: ~1.5–2.5 s per record. Not done because the click also moves the keyboard focus, and it has only been run with the click. Test separately with `RAWMAT_MAX_ROWS=2` if you try it.

### Time estimate

**Per record: ~50–95 s** with the plate check and posting (measured 50.5 s and 93.5 s, see below; Ship is turned off, so it adds nothing), plus **~30–50 s start-up** once per run (DB query, opening AX, navigation; measured 27.8 s and 47.9 s). The table below is the older **~25 s** for New → Create lines only.

> [!NOTE]
> The rest of this section was measured **before 2026-10-12**, without the licence plate check and posting. Those steps, measured since:
>
> | Step                            | 10-12 (`00288`: 1 job, 2 plates) | 10-14 (`00317`: 3 jobs, 9 plates) | 10-14 (`00325`: 14 jobs, 19 plates)                                         |
> | ------------------------------- | -------------------------------- | --------------------------------- | --------------------------------------------------------------------------- |
> | Licence plate check             | 5.8 s                            | 15.7 s                            | 17.1 s                                                                      |
> | Posting + Release to warehouse  | 10.8 s                           | 23.0 s                            | 22.9 s                                                                      |
> | Full Scan license plate + Yes   | 3.0 s                            | 5.7 s                             | 6.2 s                                                                       |
> | Posting + Ship transfer request | –                                | –                                 | **~40 s** (AX shipping: 15 s Infolog wait + 24.2 s until AX answered again) |
> | **Total for the record**        | **50.5 s**                       | **93.5 s**                        | **113.9 s**                                                                 |
>
> All three include one-time searches (first New, Create lines, Posting, plate pane), so records 2+ of a run should be faster. The `00325` total includes Ship, which is **turned off now**: without it, that record is ~74 s. If Ship is turned back on, its time is AX's own work, so expect **~2 min per record** until a full run is measured.

| Part of a record                                                                        | Time      | Source                                                              |
| --------------------------------------------------------------------------------------- | --------- | ------------------------------------------------------------------- |
| Script steps (New, Overview, PO / sites, dropdown, pasted jobs, OK, save, Create lines) | ~20 s     | measured (20.8 s)                                                   |
| AX generating lines after Create lines → OK                                             | ~0.6–33 s | measured over 3 runs (0.6 / 5.8 / 33.1 s), decides low vs. high end |

Since the job list is pasted, the number of jobs hardly changes the script time any more. How long AX takes to generate lines is the big unknown.

**Daily runs**, based on how many new group + PO records ERP got per day:

| Day             | New records | Estimated run time | Range               |
| --------------- | ----------- | ------------------ | ------------------- |
| 12 Sep          | 3           | **~2 min**         | 2–3 min             |
| 15 Sep          | 23          | **~10 min**        | 9–20 min            |
| 16 Sep          | 92          | **~40 min**        | 35 min – 1 h 20 min |
| 18 Sep          | 17          | **~8 min**         | 7–15 min            |
| 21 Sep          | 20          | **~9 min**         | 8–17 min            |
| 23 Sep          | 53          | **~23 min**        | 19–45 min           |
| 24 Sep          | 12          | **~6 min**         | 5–11 min            |
| 28 Sep          | 64          | **~27 min**        | 23–55 min           |
| **Average day** | **~35**     | **~15 min**        | 13–30 min           |

- **Most days take 5–30 min**, a busy day about 40 min.
- **The first run is the exception:** the backlog since 12 Sep (**282 records**) takes about **2 h** (range ~1.7–4 h). Clear it once, e.g. overnight or in batches with `RAWMAT_MAX_ROWS` (60 records ≈ 25 min), then only the new records each day.
- Nobody can use the PC's mouse or keyboard while it runs.

### Measuring it yourself

Every record prints `TIMING` lines to the console, one per step, and a total:

```
TIMING Find + click New                   0.1 s
TIMING Dropdown filter + tick + OK       11.7 s
...
TIMING total for this record: 64.7 s
```

The first line of a run, `TIMING DB query + AX start + navigation`, is the one-time start-up (~35–40 s). If a run gets slower, compare these lines with the table above to see which step changed. The timing only prints to the console and changes nothing in AX.

---

## Design notes / gotchas

These are the traps that break AX UIA automation. Worth knowing before you edit the script.

**Look up windows through `app`, not `Desktop`.**
`app = Application().start(...)` limits every `app.window(...)` lookup to the AX process the script started. `Desktop().window(...)` searches every window on screen and fails with `ElementAmbiguousError` when another AX client is open.

**Use `click_input()`, not `invoke()`, for anything that opens a dialog.**
`invoke()` calls the UIA `InvokePattern` and blocks until the UI thread goes idle. A modal dialog (like **Create lines**) holds that thread, so `invoke()` times out with `COMError -2146233083` (`UIA_E_TIMEOUT`) even though the click worked. `click_input()` sends a physical click and doesn't wait on the UIA thread.

**Shared AX state lives in `ax_steps.py`; use it as `ax.main_win`, never `from ax_steps import main_win`.**
`app`, `main_window` and `main_win` are `None` until `ax_steps.open_ax()` runs. `from ax_steps import main_win` copies that `None` at import time and fails only when the step runs in AX (`'NoneType' object has no attribute ...`). Other modules do `import ax_steps as ax` and write `ax.main_win`, as `ax_posting.py` does. The same goes for the run state in `notify.py` (`notify.app`, `notify.current_record`, `notify.run_created` / `run_failed`).

**Import `pywinauto` before `pyautogui` (`main.py` imports `ax_steps` first).**
Both set the process's DPI awareness (screen scaling mode) when imported, and the first one wins: pywinauto first = mode 2 (per-monitor, what the clicks are built for), pyautogui first = mode 1. In mode 1 the positions the script works out itself (e.g. the dropdown arrow) land in the wrong place on a scaled screen. This happened after the split, when `main.py` imported `ax_posting` (which imported pyautogui) first. Keep `import ax_steps` above `import ax_posting` in `main.py`, and `import ax_steps` above `import pyautogui` in any new module.

**Release, Ship and Infolog are their own top-level windows.** (Ship and its Infolog wait are turned off for now; this applies again when they are turned back on.)
The Release and Ship panels are windows titled with the request number (`HTTF261003457 (1)`), holding a `SysOperationTemplateForm` pane; the title changes per record, so `find_release_dialog()` looks for that pane instead. The Infolog after Ship is a window titled `Infolog (1)` with a `SysInfologBrowser` pane. AX shows it only **when the Ship is done** (24+ s seen), so `close_infolog()` doubles as the wait for the Ship: never start the next record before it, or the late Infolog takes the focus mid-typing. The **Posting** menu (`DropDown`) and the **Confirmation** dialog, on the other hand, are children of the list window.

**AX Yes / No dialogs are children of the list window.**
They are not separate top-level windows: `press_yes_if_asked(title=…)` looks for a window with that title among the **direct children** of `main_win` (fast), plus any small AX top-level window. The title differs per dialog: `Confirmation` after Full Scan license plate, `Confirm deletion` after the plate grid's Delete — a wrong title means Yes is never clicked.

**The PO cell is found by its focus name, not by counting Tabs.**
The PO cell of the grid row is an `AxEdit` named `Purchase order number` (`PO_FIELD` in `ax_steps.py`). Where **New** leaves the cursor depends on how the previous record ended (first record of the run: 2 Tabs before PO; after Create lines: 1; after Posting → Full Scan: 0), so `tab_to_po()` reads the focused control (`focused_control()`, UIA `GetFocusedElement`) before each Tab. A PO cell that already holds a value is an existing row, not the new one, and fails the record. Don't search the whole list window for "Yes": that walks every grid cell.

**The job dropdown is a popup inside `main_window`.**
Alt+Down on Job number opens a multi-select lookup (`SysLookupMultiSelectGrid`) inside a frame of class `AxPopupFrame`, which is a **direct child** of the main window. `find_dropdown()` looks only at that first level (retrying up to 5 s while it opens, then falling back to a full search), and the header and **OK** are searched inside the dropdown, not the whole window. Don't search the whole window for it, and don't use `wait()` / `wait_not()` on it: both walk AX's entire element tree and cost seconds. The `Original JOB` header cell is two rows high: the title (with the select-all checkbox in the narrow column to its left) on top, the filter box (`!""`) below. Clicking _under_ the header lands on the first data row instead.

**Control types are CamelCase.**
Use `control_type="TabItem"`, `"MenuItem"`, `"SplitButton"`, not `"tab item"`, or pywinauto raises `KeyError`.

**⚠️Never reuse the main window handle for a dialog.⚠️**
Keep the list window in `main_window` and give each dialog its own variable (e.g. `create_lines_dlg`). If you overwrite `main_window` (the parent of the Create lines and New dialogs), the next iteration looks for a window inside a page that has already closed and throws `ElementNotFoundError`. Always run **New / typing / Create lines** against `main_window`.

**Regex needs a trailing `.*`.**
Use `title_re=".*Create lines.*"`, not `".*Create lines*"`. The latter means "Create line" followed by zero-or-more `s`, which only matches because of the leading `.*`.

**Re-focus the list before the next `New`.**
After confirming Create lines, call `main_window.set_focus()` so the next `New` click lands on the list rather than a lingering dialog.

**Entry is timing-sensitive.**
The waits give AX time to validate fields and open dialogs. The per-record waits come from `.env`:

| Setting         | Default | Used for                                                                                                    |
| --------------- | ------- | ----------------------------------------------------------------------------------------------------------- |
| `AX_SKIP_WAIT`  | `0.3`   | Tab over an empty field                                                                                     |
| `AX_FIELD_WAIT` | `0.5`   | Tab after a typed value (PO, sites), clicks, re-focus                                                       |
| `AX_STEP_WAIT`  | `1`     | After **New**, each Enter in Create lines, plate Delete, release OK, Full Scan Yes (Ship OK + Infolog Close when Ship is on) |
| `AX_SAVE_WAIT`  | `2`     | After **Ctrl+S**; after the job filter only if the filter check can't read the rows                         |
| `AX_PLATE_LOAD_TIMEOUT` | `60` | **Max** wait for the licence plates after Create lines (goes on as soon as they show)                 |
| `AX_DELETE_SECONDS_PER_PLATE` | `8` | **Max** wait per deleted plate for AX to finish a plate Delete (at least `AX_PLATE_LOAD_TIMEOUT`); AX needs ~5 s per plate |
| `AX_CONFIRM_TIMEOUT` | `10` | **Max** wait for a Yes / No box: `Confirm deletion` after plate Delete, `Confirmation` after Full Scan (Yes as soon as it shows) |

The job dropdown and the Create lines dialog are not timed on the way in: the script waits until they open, up to 15 s. It does **not** wait for them to close (`wait_not()` is too slow in AX, see [Optimize](#optimize)). **If AX drops characters or values land in the wrong field, raise these values in `.env`**, starting with `AX_FIELD_WAIT` and `AX_SKIP_WAIT`. The tab counts between fields are hard-coded to the current form layout. If AX form fields change, the navigation will land in the wrong column.

**Console encoding.**
`sys.stdout` is reconfigured to UTF-8 so the `►` in log messages doesn't crash `print()` when output is redirected (cp1252).

---

## Troubleshooting

| Symptom                                                                                           | Likely cause                                                                                                                                                                       | Fix                                                                                                                                       |
| ------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `ElementAmbiguousError` on `AX_WINDOW_TITLE_RE`                                                  | Window looked up via `Desktop`, 2 AX clients open                                                                                                                                  | Use `app.window(...)`; close stray AX clients                                                                                             |
| `KeyError: 'tab item'`                                                                            | Invalid control type name                                                                                                                                                          | Use `"TabItem"`                                                                                                                           |
| `ElementNotFoundError: '.*Create lines*'`                                                         | Save not finished yet, or `main_window` overwritten                                                                                                                                | Increase the wait before Create lines; separate dialog variable                                                                           |
| `COMError -2146233083` on a menu item                                                             | `invoke()` on a control that opens a modal                                                                                                                                         | Switch to `click_input()`                                                                                                                 |
| `Entry failed: [Errno 13] Permission denied: '…\created_groups_YYYY-MM-DD.csv'`                   | Today's log file is **open in Excel** (Excel locks it). The record **is saved in AX** (it got past Ctrl+S) but has no log line, and the Esc ×3 that follows closes the list window | Close the file in Excel. In AX, delete that record or finish it by hand **and** add its line to the log, or the next run creates it again |
| `ElementNotFoundError: {'title_re': '.*All Transfer request.*', …}` right after an `Entry failed` | The Esc ×3 closed the list window (usually after the Permission denied above)                                                                                                      | Fix the cause above, close AX, run again                                                                                                  |
| `Job filter not applied after 10 s (dropdown shows e.g. [...], expected site ST91)`               | AX very slow, the dropdown filter didn't take the pasted jobs / site, or the click missed the narrow **Job site** filter box                                                       | Record is marked failed, nothing wrong ticked. Check AX; raise `FILTER_TIMEOUT` in `ax_steps.py` if AX is just slow                       |
| `WARNING: Job site filter ... differs from this record's To site ...`                             | `RAWMAT_JOB_SITE` is set to another company than the record's `FTCmpCode`                                                                                                          | Intended when switching company; otherwise fix `RAWMAT_JOB_SITE` or leave it blank                                                        |
| AX record has a job of another company (e.g. ST70 besides ST91)                                   | Created before the Job site filter existed                                                                                                                                         | Fix it in AX, or delete the record and its log line and re-run                                                                            |
| `RAWMAT_INS_DATE must look like 2026/09/28 or TODAY`                                              | Wrong date format in `.env` (e.g. `25/09/2026`)                                                                                                                                    | Use `TODAY` or `YYYY/MM/DD`, e.g. `2026/09/25`                                                                                            |
| `Created: 0` every day                                                                            | `TODAY` and the run is before the bookings are entered, or no bookings that day                                                                                                    | Schedule the run later (≈17:30); check ERP for that day's bookings                                                                     |
| `Filter check: can't read the dropdown rows - using the fixed wait`                               | AX doesn't expose the job values of the dropdown rows                                                                                                                              | Run works as before (fixed 2 s). Raise `AX_SAVE_WAIT` if AX is slow                                                                       |
| `Dropdown not found at the first level - doing a full search`                                     | AX put the dropdown somewhere else, or it took >5 s to open                                                                                                                        | Still works, just slower (~4–6 s). If it happens every record, tell the developer                                                         |
| Garbled characters like `â–º`, `âœ…` in the console or Telegram                                   | A `.py` file was saved with the wrong encoding (e.g. by PowerShell 5.1 `Set-Content` / `Get-Content -Raw`)                                                                         | Edit the scripts only in an editor that saves UTF-8; restore the file                                                                     |
| `UnicodeEncodeError: 'charmap' codec`                                                             | Output redirected with cp1252 console                                                                                                                                              | Keep the `sys.stdout.reconfigure(...)` line                                                                                               |
| `KeyError: 'RAWMAT_...'` / `'WISDOM_DB_...'`                                                      | Setting missing from `.env`                                                                                                                                                        | Add it (see `.env.example`)                                                                                                               |
| `No new rows to create - nothing to do.`                                                          | Query empty, or every group already in the log                                                                                                                                     | Check the query / the files in `Data\Log\`                                                                                                |
| `WARNING: skipped group ... - 2 To sites: ...` / `- no job number (FTOrderNo)` / `- no To site (FTCmpCode)` | Rows of one group + PO have different `FTCmpCode`, or no `FTOrderNo` / `FTCmpCode` at all. Also listed under **Can't create** in Telegram                                | Fix the data in ERP; the next run picks it up (it is not logged as created)                                                            |
| `found_index is specified as 0, but 0 window/s found`                                             | Job dropdown not open / not found yet                                                                                                                                              | Check focus is on Job number before Alt+Down; raise the popup wait                                                                        |
| Not every job picked in the AX record                                                             | Filter string too long, or a job doesn't exist in AX                                                                                                                               | Use smaller groups; check the job numbers in AX                                                                                           |
| Values land in wrong fields / characters missing                                                  | Waits too short, tab count doesn't match form, or focus lost                                                                                                                       | Raise `AX_FIELD_WAIT` / `AX_SKIP_WAIT` in `.env`; adjust tab counts                                                                       |
| `Entry failed: 'Purchase order number' not reached after 4 Tabs (cursor was on: [...])`           | After **New**, the cursor wasn't in the new row's PO cell (another dialog had focus, or the grid columns changed)                                                                   | Check the names in the list; if the column was renamed, update `PO_FIELD` in `ax_steps.py` (Inspect the PO cell)                        |
| `Entry failed: cursor is on a PO cell that already holds '…' - not the new row`                   | **New** didn't create a new row, so the cursor is on an existing record                                                                                                            | Check AX; nothing was typed                                                                                                               |
| `WARNING: Plate check: no 'Confirm deletion' (Yes) within 10 s after Delete - plates not deleted - Posting skipped` | The Delete confirmation didn't show within `AX_CONFIRM_TIMEOUT` (AX busy), or has another title. A late box is answered **No** by `close_leftovers()` | Delete the plates by hand, then post. If AX is just slow, raise `AX_CONFIRM_TIMEOUT`; inspect the dialog title if it happens every time |
| `WARNING: Create lines failed: ... - skipped plates + Posting`                                    | Create lines dialog didn't open within 15 s                                                                                                                                        | The record is saved and logged but has no lines: run Create lines, check the plates and post it by hand in AX                             |
| Script can't find AX window                                                                       | AX not fully loaded, or a different window title / AX path on this machine                                                                                                         | Raise `AX_STARTUP_WAIT` (default 10 s); check `AX_WINDOW_TITLE_RE` / `AX_EXE_PATH` in `.env`                                              |
| `Telegram not configured - no notification sent.`                                                 | `TELEGRAM_BOT_TOKEN` or `TELEGRAM_CHAT_ID` empty                                                                                                                                   | Fill both in `.env`                                                                                                                       |
| `WARNING: Telegram notification failed: HTTPError`                                                | Wrong token / chat ID / topic, or bot not in group                                                                                                                                 | Check the 3 `TELEGRAM_*` settings; chat ID must start with `-100`                                                                         |
| `WARNING: Telegram notification failed: URLError`                                                 | PC can't reach `api.telegram.org` (network/proxy)                                                                                                                                  | Ask IT to allow it                                                                                                                        |
| No Telegram message at all                                                                        | Machine stopped / process killed, or Telegram unreachable                                                                                                                          | Check `Data\Log\run_YYYY-MM-DD.txt`                                                                                                       |
| `Another run is still busy (PID …)`                                                               | A run is still going (or was started twice / by the schedule while busy)                                                                                                           | Wait for it to finish. If no run is busy, that PID is gone and the next start removes the lock by itself                                  |
| `Removing stale lock file from a run that ended`                                                  | The previous run was killed before it could remove `run.lock`                                                                                                                      | Nothing to do; check the last record of that run in AX                                                                                    |
| `Pressed Esc and skipped Create lines for this record - check it in AX`                           | That record's entry failed                                                                                                                                                         | Check AX: the row should be gone. The record is not logged, so the next run tries it again                                                |
| AX asks "Save changes?" after a failed entry                                                      | Esc didn't discard the unsaved row                                                                                                                                                 | Tell the developer: the Esc handling needs a change                                                                                       |
| `WARNING: could not close AX` / `AX 2012 did not close by itself - process ended.`                | AX didn't close within ~20 s                                                                                                                                                       | Harmless: everything was saved before. Check that no AX client is left open                                                               |
| `Plate check: none of the plates [...] is a FTBarcodeNo of this record - nothing deleted`         | Grid shows another record's plates, or the plate / barcode formats differ                                                                                                          | Check the plates of that record in AX by hand                                                                                             |
| `Plate check: no Delete button in 'License plate Pack/Roll' (menu items found: [...])`            | The plate grid's buttons changed or are hidden                                                                                                                                     | Inspect the button and update `delete_wrong_plates()` in `ax_posting.py`                                                                  |
| `Plate check: AX still busy N s after Delete of K plate(s)` / `deleted plates still shown N s after Delete: [...]` | AX took longer than `AX_DELETE_SECONDS_PER_PLATE` × K to delete the plates | Check the plates in AX, then post by hand; raise `AX_DELETE_SECONDS_PER_PLATE` if AX is just slow |
| `WARNING: Posting failed: AX still busy after 60 s - Posting not clicked` | AX was still frozen when Posting was due | Run Posting → Release → Full Scan by hand |
| `Plate check: wrong plates still there after 5 passes`                                            | Ticking didn't select the rows, Delete was refused, or more plates than 5 passes can reach                                                                                         | Check AX; delete the plates by hand                                                                                                       |
| `Plate check: can't read the licence plates - not checked`                                        | AX doesn't expose the plate values                                                                                                                                                 | Check the plates by hand, then post                                                                                                       |
| `WARNING: Plate check: ... - Posting skipped, check it in AX`                                     | Any plate-check problem above                                                                                                                                                      | Fix the plates in AX, then **Posting → Release to warehouse** by hand                                                                     |
| `WARNING: Posting failed: 'Release to warehouse' not found within 5 s after Posting`              | The Posting menu didn't open, or AX put it elsewhere                                                                                                                               | Release it by hand in AX; tell the developer if it happens every record                                                                   |
| `WARNING: Posting failed: Release / Ship panel not found within 15 s`                             | The Release panel didn't open, or AX showed an error instead (with Ship turned on: the line just before it, `Clicked 'Release to warehouse'` / `Clicked 'Ship transfer request'`, says which) | Check AX (Infolog); `close_leftovers()` cancels a late panel, so finish the release by hand                                                                 |
| `WARNING: Posting failed: no Infolog within 120 s after Ship - AX may still be shipping`          | Only when Ship is turned back on: Ship took longer than `SHIP_TIMEOUT` (in `ax_posting.py`), or AX showed something else                                                           | Check AX: whether the request is shipped; close any open Infolog. If AX is just slow, raise `SHIP_TIMEOUT`                                |
| `Closed an Infolog left open by the previous record`                                              | The previous record's Infolog showed up after the script stopped waiting                                                                                                           | Nothing to do (closed); check the previous record in AX                                                                                   |
| `WARNING: Posting failed: no 'Full Scan license plate' in 'License plate Pack/Roll'`              | Released, but the plate grid's buttons changed or are hidden                                                                                                                       | Click **Full Scan license plate** by hand in AX                                                                                           |
| `WARNING: Posting failed: no Confirmation (Yes) within 10 s after 'Full Scan license plate'`      | The Confirmation dialog didn't show within `AX_CONFIRM_TIMEOUT` (AX busy), or AX showed something else                                                                                                       | Check AX. A late dialog is answered **No** by `close_leftovers()`: click **Full Scan license plate** → **Yes** by hand                                                                                    |
| A line in `.env` is ignored                                                                       | It starts with `#` (commented out)                                                                                                                                                 | Remove the `#`                                                                                                                            |

---

## Running on a server

The same `main.py` runs on your PC and on a server; only `.env` differs.

> [!IMPORTANT]
> The bot drives the AX screen with mouse and keyboard, so it **cannot run as a Windows service or with nobody logged in**. It needs a real Windows desktop session that stays **unlocked**: a locked, minimized or disconnected Remote Desktop session makes the clicks go nowhere. Use a dedicated PC / VM with auto-login, and start the script from **Task Scheduler** with "Run only when user is logged on".

**Server setup**

| Needed                                                                             | Why                                                  |
| ---------------------------------------------------------------------------------- | ---------------------------------------------------- |
| AX 2012 client, and the server's Windows user can log in to AX for your company | AX uses the Windows login                            |
| Python 3.13, `pip install -r requirements.txt`, **ODBC Driver 17 for SQL Server**  | same as the PC                                       |
| Network access to the ERP SQL Server, the AX server and `api.telegram.org`      | Telegram is often blocked on servers; ask IT (proxy) |
| Copy `.env` **and the whole `Data\Log\` folder**                                   | without the log files it creates everything again    |
| Display scaling **100 %**, fixed resolution (e.g. 1920×1080)                       | clicks are calculated from screen positions          |

**Server `.env` — differences from the PC**

| Setting           | PC                                    | Server                             |
| ----------------- | ------------------------------------- | ---------------------------------- |
| `AX_CLOSE_AT_END` | `false`                               | `true`                             |
| `AX_EXE_PATH`     | default                               | only if AX is installed elsewhere  |
| `RAWMAT_MAX_ROWS` | for tests                             | blank                              |
| `RAWMAT_INS_DATE` | `TODAY` (or a fixed date to catch up) | `TODAY`, scheduled daily at ≈17:30 |

**What makes it safe unattended**

- **Crash → Telegram `❌` message**, and AX is closed.
- **Lock file** `Data\Log\run.lock`: a scheduled start while a run is still busy stops at once. A lock left behind by a killed run is detected (its process no longer exists) and removed.
- **Failed step → skip the rest of that record**: no Create lines on an unsaved row, no Posting with unchecked plates.
- **Run log** `Data\Log\run_YYYY-MM-DD.txt`: the full console output of every run, since nobody watches the console.
- **[SCREEN CHECK] `screen_check.py`**: when there is work, the screen is checked before AX starts: hidden desktop (wrong Task Scheduler option), disconnected session (closed RDP window), locked screen / screen saver, and `SCREEN_SIZE` / `SCREEN_SCALE` if set. A problem → Telegram `⚠️ run skipped: screen not ready`, nothing done in AX, the next run tries again. The same check runs before each record; a screen that locks mid-run stops the run with a `❌` message (AX closed). While a run is busy Windows is kept from sleeping / turning the display off. Code can't log in or unlock Windows: auto-logon and no screen lock are still needed. Not detected: a **minimized** RDP window.
- **[FIX #2] Telegram only on news** (`notify.send_summary`): a summary goes out when the run created or failed something, or found a *Can't create* group not reported yet today, plus the first run of each day (`💤 daily check-in`). State per day: `Data\Log\telegram_state.json`. With `TELEGRAM_EMPTY_RUNS` on (default), the other runs send a short `💤 nothing to do` message instead of nothing.

> [!CAUTION]
> **Only one machine should do the real runs.** The log files in `Data\Log\` are the only record-level duplicate check (`FBStateIntefaceAX` is set too late to help); the PC and the server each have their own copy. Running on both means duplicates in AX. When moving to the server, copy `Data\Log\` over and stop running on the PC.

---

## Safety

- The script types into whatever window is focused. **Don't multitask while it runs.**
- Test with one small group (`RAWMAT_GRP_REQUEST_NO`) first and check the records in AX before running a full batch.
- There is no automatic rollback. Records created in AX must be removed manually if a run goes wrong (and their group + PO line removed from the log file in `Data\Log\` if you want them re-created).
- The database connection is opened with `ApplicationIntent=ReadOnly` and the script only runs `SELECT`.
- The Telegram bot token in `.env` gives full control of the bot. Don't share it or commit it. If it leaks, @BotFather → `/revoke` to get a new one.

---

## Next Steps

> [!NOTE]
> Plan agreed on **2026-11-02**, **nothing changed in the code yet**. Waiting for the test with the user. If it passes, the bot goes live on the internal **VM server** and runs **every hour** with `RAWMAT_UPD_DATE=TODAY`.

### Goal: hourly runs on `FDUpdDate = today`

Run `main.py` every hour so groups updated (`FDUpdDate`) and picked during the day reach AX the same day, instead of one run at ≈17:30.

**Already in place (no change needed):**

| Need                          | Covered by                                                                                   |
| ----------------------------- | -------------------------------------------------------------------------------------------- |
| Only today's updates          | `RAWMAT_UPD_DATE=TODAY` (+ `FBStatePicked = 1`)                                              |
| No duplicates across runs     | `Data\Log\created_groups*.csv`: a group + PO already created is skipped                      |
| No rows already in AX         | `FBStateIntefaceAX = 1` rows left out, row by row (2026-11-17)                               |
| No overlapping runs           | Lock file `Data\Log\run.lock` (`notify.py`), stale lock removed if its PID is gone           |
| Don't open AX for nothing     | The DB is checked first; AX only starts when there is a new record (`main.py:33`)            |
| Clean finish / crash alert    | AX always closed at the end; crash → Telegram `❌`                                            |

**Check on 2026-11-02 11:48:** 0 rows with `FDUpdDate = 2026/11/02` (latest was 2026/10/30). Today's 73 new rows (`FDInsDate = 2026/11/02`, 9 POs) had `FBStatePicked`, `FTGrpRequestNo` and `FDUpdDate` all blank (not picked yet). An hourly run at that moment would have created nothing.

### Scheduling: Windows Task Scheduler

- One task, `py main.py`, **every hour**, ideally inside a working-hours window (e.g. 06:00–22:00).
- **"Run only when user is logged on"**: pywinauto / pyautogui need the real, unlocked desktop.
- **"If the task is already running: Do not start a new instance"**, as a second guard next to the lock file.
- **No run near the 4 AM reboot** (see below): a reboot in the middle of a record leaves it half-done in AX.

### Decisions still open (code changes, after the user test)

| # | Topic | Problem | Options / proposal |
| - | ----- | ------- | ------------------ |
| 1 | **Partly picked groups** (most important) | The log key is group + PO. If at 10:00 only 15 of 37 rows are picked, the record is created with those 15. Rows picked at 11:00 are **skipped** (group + PO already logged) and never reach AX. Hourly runs make this much more likely (see [New PO or new jobs](#new-po-or-new-jobs-for-a-group-that-was-already-created)) | **(a)** create a group only when **all** its rows are picked · **(b)** track rows by `FTBarcodeNo` and create a second AX record for the late rows, if AX allows that · **(c)** keep as is, list the late rows in Telegram. **Ask the business user** |
| 2 | ✅ **Telegram on empty runs** — done 2026-11-10 | An empty run still sent `Created: 0` → up to 24 messages a day | Sent only on news + one daily check-in, see *What makes it safe unattended* |
| 3 | ✅ **Midnight / missed runs** — done 2026-11-10 | `TODAY` changes at midnight: a row picked after the last run of the day, or on a day the VM was down, was never picked up | `RAWMAT_LOOKBACK_DAYS=2` (today + yesterday); the created log prevents duplicates |
| 4 | **Picking vs `FDUpdDate`** | See Handover notes: picking usually fills `FTPICKEDDate`, not `FDUpdDate` | Confirm with ERP which date really means "ready for AX" |

### Server: internal VM

The bot clicks and types into the real AX window, so the **VM's session must stay active and unlocked**. Sleep is not an issue on a server, but the remote session is:

| What you do | Bot |
| ----------- | --- |
| RDP window open | ✅ works |
| RDP window **minimized** | ❌ clicks / keys fail (fix on the viewer's PC: registry `RemoteDesktop_SuppressWhenMinimized = 2`) |
| RDP window **closed** (disconnect) | ❌ session has no screen |
| Log off | ❌ no session, the task can't run |
| Idle lock / screen saver | ❌ fails |

**Ways to keep it working:**

1. **Bot runs in the VM console session** (hypervisor console: Hyper-V / vSphere), with a **dedicated bot account** and auto-logon. The console acts like a real screen.
2. **Check on it without breaking it:**
   - **RDP with a different (own) account** → a separate session; closing it doesn't touch the bot. ✅ Recommended
   - **RDP as the bot account** → takes the console session over. Never close with X; leave with `tscon` to hand the session back to the console:
     ```
     for /f "skip=1 tokens=3" %%s in ('query user %USERNAME%') do tscon %%s /dest:console
     ```
     ⚠️ The console resolution can differ from the RDP window (often 1024×768): test the clicks at that resolution.
   - **AnyDesk** → mirrors the console screen, so connecting / disconnecting doesn't change the session. ✅ Works, if:
     - **"Lock account on session end" is off** (AnyDesk on the VM → Settings → Security), or Windows locks on disconnect
     - nobody RDPs in as the bot account at the same time
     - **hands off** the mouse / keyboard during a run (your mouse is the VM's real mouse); careful around the top of the hour
     - AnyDesk doesn't change the remote resolution
     - installed as a **service (unattended access)**, so it still works after the 4 AM reboot
     - **IT allows AnyDesk** on servers (third-party tools connect out to the internet); otherwise use the hypervisor console
3. **Reboot at 4 AM** (Windows Update): auto-logon brings the console session back, and the next hourly run continues. A run killed by the reboot leaves a stale lock, which the next run removes.
4. **One full test run from the console session** before go-live (resolution / scaling differ from the PC; the guide's server table asks for 100 % scaling and a fixed resolution).

### Checklist for IT

- [ ] Dedicated bot account, **auto-logon** to the VM console
- [ ] No screen lock / screen saver for that account
- [ ] No idle or disconnected-session time limits (GPO)
- [ ] Fixed console resolution, 100 % scaling
- [ ] Reboot window **4 AM**; no bot runs around it
- [ ] Separate account for RDP access
- [ ] AnyDesk allowed? (service install, "Lock account on session end" off)
- [ ] Network: ERP SQL Server, AX server, `api.telegram.org`

### Order of work

1. ⏳ User test passes
2. Business answer on decision **1** (partly picked groups); agree on **2**–**4**
3. IT sets up the VM (checklist above)
4. Code changes: ~~Telegram on empty runs~~, ~~lookback window~~, ~~screen check~~ (done 2026-11-10), partial-pick handling
5. Copy `.env` + the whole `Data\Log\` folder to the VM; stop real runs on the PC (see [Running on a server](#running-on-a-server))
6. One test run from the VM console, then the hourly Task Scheduler task
