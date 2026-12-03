# Diagram Flow

How the AX Raw Material Transfer bot works. Details: [DEVELOPER-GUIDE.md](DEVELOPER-GUIDE.md).

## 1. Overview

What runs where and what main.py talks to.

```text
┌────────────────────────────┐        ┌────────────────────────────┐        ┌────────────────────────────┐
│ Start                      │───────▶│ main.py  (one run)         │───────▶│ ERP_DB (SQL Server)        │
│ py main.py   (by hand)     │  runs  │                            │  SQL   │ pyodbc · ODBC Driver 17    │
│ Task Scheduler (server)    │        │ Modules:                   │◀───────│ ApplicationIntent=ReadOnly │
│                            │        │  config.py  · notify.py    │  rows  │                            │
│                            │        │  records.py · screen_check │        │ Query: RAWMAT_QUERY (.env) │
└────────────────────────────┘        │  ax_steps.py · ax_posting  │        └────────────────────────────┘
                                      └─────────────┬──────────────┘
                                                    │
              ┌─────────────────────────────────────┼─────────────────────────────────────┐
              │ UI automation                       │ HTTPS                               │ writes
              ▼                                     ▼                                     ▼
┌────────────────────────────┐        ┌────────────────────────────┐        ┌────────────────────────────┐
│ AX 2012 client             │        │ Telegram Bot API           │        │ Data\Log\                  │
│ Ax32.exe (AX_EXE_PATH)     │        │ api.telegram.org           │        │ run_<date>.txt             │
│ pywinauto UIA + pyautogui  │        │ sendMessage                │        │ created_groups_<date>.csv  │
│                            │        │                            │        │ run.lock                   │
│ Form: All Transfer request │        │ summary · empty run        │        │ telegram_state.json        │
│ IVZ_RMRequestTable_CT      │        │ screen alert · crash       │        │                            │
└────────────────────────────┘        └────────────────────────────┘        └────────────────────────────┘
```

## 2. Start of a run

main.py from start to the first record. Every "stop" ends the run; the next scheduled run tries again.

```text
 ┌────────────────────────────────────────────────────────────┐
 │ 1. notify.start_run_log()                                  │
 │    console + errors also go to Data\Log\run_<date>.txt     │
 │ 2. notify.take_lock()  → Data\Log\run.lock (PID + time)    │
 │    PID still running? → stop "Another run is still busy"   │
 │    stale lock?        → remove it, take the lock           │
 │ 3. sys.excepthook = notify.on_crash                        │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 4. records.load_records()   (diagram 3)                    │
 │    no rows to create? → notify.send_summary(), stop        │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 5. screen_check.find_problems()   only when there is work  │
 │    hidden window station / session not Active /            │
 │    screen locked / wrong SCREEN_SIZE or SCREEN_SCALE       │
 │    problem? → notify.send_screen_alert(), stop             │
 │    OK       → keep_awake() (no sleep / display off)        │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 6. ax_steps.open_ax()                                      │
 │    start Ax32.exe, wait AX_STARTUP_WAIT (10 s)             │
 │    HT ► → Merchandise → IVZ_RMRequestTable_CT              │
 │    focus "All Transfer request" list, Maximize             │
 │    menu waits AX_NAV_WAIT 2 s · form AX_FORM_LOAD_WAIT 3 s │
 └─────────────────────────────┬──────────────────────────────┘
                               │ for each group + PO
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ Record loop   (diagram 4)                                  │
 └────────────────────────────────────────────────────────────┘
```

## 3. Reading the records

records.load_records(): ERP_DB rows → one AX record per FTGrpRequestNo + VENDOR_PO.

```text
┌──────────────────────────────────────────┐        ┌────────────────────────────┐
│ records.fetch_rows()                     │───────▶│ ERP_DB                     │
│ SELECT * FROM (RAWMAT_QUERY) Q WHERE ... │  SQL   │ SQL Server · pyodbc        │
│                                          │◀───────│ ReadOnly · timeout 15 s    │
│ Filters, each only when set in .env:     │  rows  │                            │
│  GRP_REQUEST_NO    one group             │        │                            │
│  REQUEST_FROM/TO   whole groups in range │        └────────────────────────────┘
│  INS_DATE          FDInsDate IN (dates)  │
│  UPD_DATE          whole groups, only    │
│                    picked rows (=1)      │
│  always            FBStateIntefaceAX = 0 │
│                                          │
│ TODAY = today + LOOKBACK_DAYS - 1 days   │
└────────────────────┬─────────────────────┘
                     │
                     ▼
┌──────────────────────────────────────────┐
│ records.load_created()                   │
│ read every Data\Log\created_groups*.csv  │
│ → set of (FTGrpRequestNo, VENDOR_PO)     │
└────────────────────┬─────────────────────┘
                     │
                     ▼
┌──────────────────────────────────────────┐
│ records.build_records(rows)              │
│ group rows by FTGrpRequestNo + VENDOR_PO │
│ collect To sites, jobs, barcodes         │
│ (a group with 2 POs = 2 AX records)      │
└────────────────────┬─────────────────────┘
                     │
              ┌──────┴───────────────────────────────┬──────────────────────────────────────┐
              │ in the log                           │ bad data                             │ OK
              ▼                                      ▼                                      ▼
┌────────────────────────────┐         ┌────────────────────────────┐         ┌────────────────────────────┐
│ Skipped                    │         │ Can't create               │         │ To create (data_list)      │
│ (group, PO) already in a   │         │ no job (FTOrderNo), or     │         │ group, po, from_site,      │
│ created_groups*.csv        │         │ not exactly 1 To site      │         │ to_site, jobnumber a,b,c   │
│ → count in summary         │         │ → WARNING + Telegram       │         │ barcodes {FTBarcodeNo}     │
│                            │         │                            │         │ cut to RAWMAT_MAX_ROWS     │
└────────────────────────────┘         └────────────────────────────┘         └────────────────────────────┘
```

## 4. One record in AX

The loop in main.py for each group + PO. A failed step is added to notify.run_failed and the loop goes on with the next record.

```text
 ┌────────────────────────────────────────────────────────────┐
 │ 1. Before the record                                       │
 │    screen_check.ensure_ready()                             │
 │      screen bad → ScreenNotReady → on_crash, run stops     │
 │    ax_posting.close_infolog(timeout=0)                     │
 │      late Infolog from the previous record → Close         │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 2. ax_steps.new_record()                                   │
 │    click New · wait AX_STEP_WAIT (1 s)                     │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 3. ax_steps.fill_and_save(data)                            │
 │    tab_to_po() → paste PO · From site · To site            │
 │    Alt+Down → job dropdown → filter Original JOB = jobs    │
 │    filter Job site = RAWMAT_JOB_SITE or To site            │
 │    wait_for_filter() → tick all → OK                       │
 │    Tab → Ctrl+S · wait AX_SAVE_WAIT (2 s)                  │
 │                                                            │
 │    error → Esc x3, failed, next record                     │
 └─────────────────────────────┬──────────────────────────────┘
                               │ saved → records.log_created()
                               │   → created_groups_<date>.csv
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 4. ax_steps.create_lines()                                 │
 │    Create lines → dialog → Enter x2                        │
 │                                                            │
 │    error → Esc, failed, no plates / Posting, next          │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 5. ax_posting.delete_wrong_plates(data)   (diagram 5)      │
 │    every plate must be a FTBarcodeNo of this group + PO    │
 │                                                            │
 │    error → close_leftovers(), failed, NOT posted           │
 └─────────────────────────────┬──────────────────────────────┘
                               │ plates OK
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 6. ax_posting.post_record()   (diagram 6)                  │
 │                                                            │
 │    error → close_leftovers(), failed                       │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 7. ax_steps.refocus_list()   (not after the last record)   │
 │    more records → back to step 1                           │
 └─────────────────────────────┬──────────────────────────────┘
                               │ after the last record
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 8. End of run                                              │
 │    notify.send_summary(skipped, invalid)   (diagram 7)     │
 │    notify.close_ax(): close, wait up to 20 s, else kill    │
 │    atexit: run.lock removed                                │
 └────────────────────────────────────────────────────────────┘
```

## 5. Licence plate check

ax_posting.delete_wrong_plates(): after Create lines, every plate must be a FTBarcodeNo of this group + PO.

```text
 ┌────────────────────────────────────────────────────────────┐
 │ 1. Wait for the plates                                     │
 │    find_plate_grid()  "License plate Pack/Roll" pane       │
 │    read_plate_rows() until rows show                       │
 │    up to AX_PLATE_LOAD_TIMEOUT (60 s)                      │
 │    no rows / can't read → error, not posted                │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 2. scan_plates(grid, wanted)   read only                   │
 │    wanted = FTBarcodeNo of this group + PO                 │
 │    wheel to the top, then down until rows stop changing    │
 │                                                            │
 │    first round, not one plate matches → error,             │
 │      nothing deleted (wrong grid or record?)               │
 │    no wrong plates → step 5                                │
 └─────────────────────────────┬──────────────────────────────┘
                               │ wrong plates
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 3. Delete the wrong ones                                   │
 │    scan_plates(tick=True) → tick "Selected"                │
 │    Delete (plate grid button) → "Confirm deletion" Yes     │
 │    no dialog in AX_CONFIRM_TIMEOUT (10 s) → error          │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 4. Wait for AX to delete                                   │
 │    wait_ax_idle() + scan until the plates are gone         │
 │    limit = max(60 s, AX_DELETE_SECONDS_PER_PLATE 8 s x n)  │
 │    then back to step 2 (max 5 Delete rounds)               │
 └─────────────────────────────┬──────────────────────────────┘
                               │ all plates in FTBarcodeNo
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 5. Done                                                    │
 │    _scroll_to_top() · print deleted and missing plates     │
 └────────────────────────────────────────────────────────────┘
```

## 6. Posting

ax_posting.post_record(): runs only when the plate check passed.

```text
 ┌────────────────────────────────────────────────────────────┐
 │ 1. wait_ax_idle(60 s)                                      │
 │    AX still busy → error, Posting not clicked              │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 2. Posting (action pane) → Release to warehouse            │
 │    click_posting_item(): menu is a child of the window     │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 3. Release panel "HTTF... (1)"                             │
 │    find_release_dialog() → click_panel_ok() → OK           │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 4. Back to the list → plate grid                           │
 │    Full Scan license plate → "Confirmation" Yes            │
 │    no Yes in AX_CONFIRM_TIMEOUT (10 s) → error             │
 └─────────────────────────────┬──────────────────────────────┘
                               │
                               ▼
 ┌────────────────────────────────────────────────────────────┐
 │ 5. Ship transfer request: turned off                       │
 │    (code commented out, done by hand in AX)                │
 └────────────────────────────────────────────────────────────┘
```

## 7. Telegram messages

Every message goes through notify.send_telegram(); settings come from .env.

```text
┌───────────────────────┐   ┌───────────────────────┐   ┌───────────────────────┐   ┌───────────────────────┐
│ send_summary()        │   │ send_empty_run()      │   │ send_screen_alert()   │   │ on_crash()            │
│ run end, only if news │   │ run end, no news,     │   │ screen not ready,     │   │ uncaught error or     │
│ or first msg of day   │   │ TELEGRAM_EMPTY_RUNS   │   │ before AX starts      │   │ ScreenNotReady        │
│ (telegram_state.json) │   │ is true               │   │                       │   │ → close AX if         │
│                       │   │                       │   │                       │   │ AX_CLOSE_AT_END       │
└───────────┬───────────┘   └───────────┬───────────┘   └───────────┬───────────┘   └───────────┬───────────┘
            └───────────────────────────┴─────────────┬─────────────┴───────────────────────────┘
                                                      ▼
                             ┌──────────────────────────────────────────────────┐
                             │ notify.send_telegram(text)                       │
                             │ POST api.telegram.org/bot<token>/sendMessage     │
                             │ TELEGRAM_CHAT_ID · TELEGRAM_TOPIC_ID (topic)     │
                             │ text cut to 4000 chars · timeout 15 s            │
                             │ never stops the script (only prints a WARNING)   │
                             └──────────────────────────────────────────────────┘
```
