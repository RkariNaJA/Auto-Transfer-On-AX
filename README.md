# AX Raw Material Transfer Bot

**Turns the raw-material bookings in ERP into Transfer requests in Microsoft Dynamics AX 2012 — entered, saved, line-generated, checked and released to the warehouse by a bot instead of by hand.**

<p>
  <img src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white" alt="Python 3.13">
  <img src="https://img.shields.io/badge/pywinauto-0.6.9-2F6FB0" alt="pywinauto 0.6.9">
  <img src="https://img.shields.io/badge/PyAutoGUI-0.9.54-555" alt="PyAutoGUI 0.9.54">
  <img src="https://img.shields.io/badge/Dynamics%20AX-2012-0078D4" alt="Dynamics AX 2012">
  <img src="https://img.shields.io/badge/SQL%20Server-pyodbc-CC2927" alt="SQL Server via pyodbc">
  <img src="https://img.shields.io/badge/Telegram-Bot%20API-26A5E4?logo=telegram&logoColor=white" alt="Telegram Bot API">
  <img src="https://img.shields.io/badge/platform-Windows-0078D6" alt="Windows">
</p>

Used by a raw-material team for the **Transfer request – raw material** form in AX. It reads the bookings read-only from the `ERP_DB` database, drives the AX desktop client exactly like a person would (mouse and keyboard), and posts a summary to the team's Telegram group when it is done. It writes nothing to the database.

```
ERP_DB bookings → group by request + PO → AX: New · PO · sites · pick jobs · Save · Create lines
                  → check licence plates · Posting → Release to warehouse · Full Scan → log + Telegram
```

The run **stops after Full Scan**: it does not ship the request. **Ship transfer request** is done by hand in AX for now (the step is in [`ax_posting.py`](ax_posting.py) but commented out).

## The problem it solves

Every booked roll in ERP (`TPRODTBookingRMAX`) has to become a transfer request in AX: open the form, click **New**, type the PO, From site and To site, pick every job of that PO in a lookup, save, run **Create lines**, check the licence plates, then release it to the warehouse and run a full scan. On a busy day that is **90+ requests** typed by hand.

The details a person gets wrong, and the bot gets right:

- **One request per group + PO, with all its jobs.** ERP stores one row per roll. The bot groups them by `FTGrpRequestNo` + `VENDOR_PO`, so a group with 2 POs becomes 2 requests, and every job of each PO is picked in one go (up to 37 jobs so far).
- **Only the right company's jobs.** The same job number can exist for several companies in AX (e.g. ST70 **and** ST91). The bot filters the lookup to one company and checks the visible rows before it ticks anything.
- **Only the booked licence plates.** After Create lines, every plate that is not one of the PO's `FTBarcodeNo` is deleted. If the plates can't be checked, the request is **not** released.
- **Never twice.** Every created request is logged in a daily file; the next run skips it. Rows ERP already marks as sent to AX (`FBStateIntefaceAX = 1`) are left out **row by row**, so a group with only some rows in AX still goes with the rest.
- **Nobody has to watch it.** A crash is reported to Telegram, a failed request is skipped instead of half-created, and only one run can be busy at a time.

## What you get

A full day of bookings (28 Sep 2026), measured:

|                     |                                                                     |
| ------------------- | ------------------------------------------------------------------- |
| Requests created    | **64 of 64**, 0 failed                                              |
| Time                | **22.7 min** (~21 s per request, plus ~30 s start-up)               |
| Before the speed-up | ~140 s per request (~9 h for the 282-request backlog, now ~1.5–2 h) |

<sub>Measured before the licence plate check and Posting → Release → Full Scan were added (2026-10-12); those add time per request that has not been measured yet.</sub>

At the end, the Telegram bot posts a summary to the team's Telegram group. With the data of that run (first 3 of 64 lines shown):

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

A group + PO whose data can't become an AX record (more than one To site, no job number, or no To site) is listed under **Can't create (fix the data in ERP)** with the reason, so someone can fix it. It is listed again on every run until it is fixed.

<sub>The <code>📅</code> line shows which day's bookings the run covered (<code>RAWMAT_INS_DATE</code>). If an entry fails, the icon is ⚠️ and a <b>Failed:</b> list shows each group / PO with the error; a crash sends a separate <code>❌</code> message.</sub>

## Running it

```bash
pip install -r requirements.txt
copy .env.example .env      # then fill in the DB login, query, sites and Telegram settings
py main.py
```

- ⚠️ **Windows only**, with the **AX 2012 client** installed at `C:\Program Files (x86)\Microsoft Dynamics AX\60\Client\Bin\Ax32.exe`, an AX login for your company, and network access to the ERP SQL Server.
- ⚠️ **Don't touch the mouse or keyboard while it runs.** It types into whatever window has focus.
- **Runs daily:** `RAWMAT_INS_DATE=TODAY` takes only that day's bookings. They are entered in the afternoon, so run it at about **17:30**. To catch up a missed day, set e.g. `RAWMAT_INS_DATE=2026/09/25` (format `YYYY/MM/DD`), run once, then set it back to `TODAY`.
- **Update-date runs:** `RAWMAT_UPD_DATE=TODAY` takes the groups that have a row updated today (`FDUpdDate`) **and** picked (`FBStatePicked = 1`). Only the **picked** rows of those groups go to AX; rows with `FBStatePicked` NULL are left out. ⚠️ A row picked later is **not** added to a group + PO that was already created. ⚠️ Picking in ERP usually fills `FTPICKEDDate`, not `FDUpdDate` (2026-10-26: 1,910 picked rows had no `FDUpdDate`), so a group picked today is only found if one of its picked rows was also updated today.
- **Rows already in AX are skipped, one by one:** every run leaves out rows with `FBStateIntefaceAX = 1`, whatever the date filters. A group + PO where only some rows are 1 is still created, with the jobs and plates of its other rows (0 or NULL); a group where every row is 1 drops out. With `RAWMAT_UPD_DATE`, the row updated that day must also be one not in AX yet. `RAWMAT_QUERY` must return `FBStateIntefaceAX`.
- ⚠️ **Test small first:** `RAWMAT_MAX_ROWS=1`, and check the request in AX (plates, release, scan).
- ⚠️ **The log files in `Data\Log\` are still the main duplicate check.** The bot does not set `FBStateIntefaceAX` itself, and ERP sets it later or not at all (rows the bot created on 2026-11-05 were still 0 on 2026-11-17), so the flag alone would let a request be created twice. Delete a request in AX → also delete its log line, and the other way round. Never delete old log files.
- **Run `main.py`.** `test.py` is the old one-file version, kept only as a backup — don't edit or run it.
- **AX closes by itself** when the run is done (no "Press Enter").
- **Unattended / on a server:** set `AX_CLOSE_AT_END=true`, so AX is also closed after a crash. A crash sends a `❌` message to Telegram, a lock file stops a second run from starting on top of a busy one, and all console output goes to `Data\Log\run_YYYY-MM-DD.txt`. The PC must stay logged in and unlocked — see [Running on a server](docs/DEVELOPER-GUIDE.md#running-on-a-server).
- **Only one machine does the real runs.** PC and server each have their own `Data\Log\`; running on both creates duplicates.

## Condition Running

Which rows from `RAWMAT_QUERY` become AX records ([`records.py`](records.py)). A row is used only if it passes **every** rule below; blank settings are not applied.

| Rule                 | When it applies                     | What it does                                                                                                                                                  |
| -------------------- | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Not in AX yet**    | Always                              | Keeps only rows with `FBStateIntefaceAX` = 0 or NULL. Checked row by row, so a group with some rows already in AX still runs with the rest.                   |
| **Insert date**      | `RAWMAT_INS_DATE` is set            | Keeps rows whose `FDInsDate` is that date. `TODAY` = today plus `LOOKBACK_DAYS - 1` earlier days.                                                              |
| **Update date**      | `RAWMAT_UPD_DATE` is set            | Takes the **whole group** if any of its rows was updated on that date, is picked (`FBStatePicked = 1`) and isn't in AX yet. Unpicked rows in that group are left out. |
| **One group**        | `RAWMAT_GRP_REQUEST_NO` is set      | Keeps only that `FTGrpRequestNo`.                                                                                                                              |
| **Request range**    | `RAWMAT_REQUEST_FROM` / `TO` is set | Takes the **whole group** of any request in the range, so a group is never cut in half.                                                                        |

The rows left are grouped into one AX record per **`FTGrpRequestNo` + `VENDOR_PO`**. A group + PO is then dropped if:

- the group number or PO is blank (ignored quietly);
- it is already in a `created_groups*.csv` log, from any day (counted as **Skipped**);
- it has no job number, no To site, or more than one To site (counted as **Can't create** and listed on Telegram).

`RAWMAT_MAX_ROWS` then caps the list. **If no records are left, the bot sends the Telegram summary and exits without opening AX.**

## Under the hood

| File                                     | What it does                                                                                                                                                             |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [`main.py`](main.py)                     | **Run this.** The flow of a run: records → AX steps per request → Telegram                                                                                               |
| [`config.py`](config.py)                 | Reads every setting from `.env`                                                                                                                                          |
| [`records.py`](records.py)               | DB query (leaves out rows with `FBStateIntefaceAX = 1`), grouping per group + PO, the `created_groups` duplicate log                                                    |
| [`ax_steps.py`](ax_steps.py)             | AX: start + navigation, New → fill → Save, Create lines                                                                                                                  |
| [`ax_posting.py`](ax_posting.py)         | AX: licence plate check, Posting → Release to warehouse → Full Scan (Ship transfer request is commented out)                                                              |
| [`notify.py`](notify.py)                 | Run log, lock file, Telegram summary and crash message                                                                                                                   |
| [`.env.example`](.env.example)           | Every setting: DB login, `RAWMAT_QUERY`, From site, company (`RAWMAT_JOB_SITE`), date / group / row-count filters, AX path / titles / waits, `AX_CLOSE_AT_END`, Telegram |
| [`requirements.txt`](requirements.txt)   | pywinauto, pywin32, PyAutoGUI, pyodbc, python-dotenv                                                                                                                     |
| `Data\Log\created_groups_YYYY-MM-DD.csv` | One line per created request (group, PO, jobs, time)                                                                                                                     |
| `Data\Log\run_YYYY-MM-DD.txt`            | Full console output of every run                                                                                                                                         |
| [`locate.py`](locate.py)                 | Helper: prints the mouse position every second                                                                                                                           |

## Documentation

[`docs/DEVELOPER-GUIDE.md`](docs/DEVELOPER-GUIDE.md) — a flow diagram of a run, handover notes and open points, the licence plate check, running on a server, every setting, field mapping, duplicate protection, Telegram setup, the speed-up story with measurements, AX automation traps, troubleshooting.

<sub>Kept local and never shared: <code>.env</code> (database password, Telegram bot token) and <code>Data\Log\</code> (the duplicate-protection log). A copy of this folder without them will not run and will not know which requests already exist in AX.</sub>

## Example Question ⚠️ ⚠️ ⚠️

ok so lets be clear so if we run the code to day it will check for update date = today then it will took those record to create in ax by Grop + PO right?

Ans: Yes. If you run it today:

1. Query: it pulls every group that has at least one row with FDUpdDate = today **and** FBStatePicked = 1. From those groups it takes only the rows with FBStatePicked = 1 (also picked rows updated on other days); rows with FBStatePicked NULL are left out. Rows with FBStateIntefaceAX = 1 (already in AX) are always left out, row by row, and the row updated today must be one that is not in AX yet.
2. Grouping: it makes one AX record per FTGrpRequestNo + VENDOR_PO, so a group with 2 POs becomes 2 records.
3. Skips before creating:
   - pairs already in the created_groups\*.csv logs (created on an earlier run)
   - pairs with more than one To site or no job numbers (these get a warning)
4. Create: it creates whatever is left in AX

Example: group 91GRQ-2610-00413 is updated today, but 1 row has FBStatePicked NULL → the group is created from its picked rows, and that row's job and plate are not in the AX record.

⚠️ That row is **not** added later: once the group + PO is in the created_groups log, a later run skips it, even after the row is picked. Add it in AX by hand.

Example (2026-11-17): group 91GRQ-2611-00450 / PO 91HN26PLD090600 has 3 rows; 1 has FBStateIntefaceAX = 1 (sent to AX on 2026-11-16), 2 are picked, updated today and still 0 → the record is created from those 2 rows only (job NI2611652, 2 plates). The plate already in AX is not in the compare list, so it no longer gives the `not in AX` warning.
