# Read the rows from ERP_DB, group them into AX records (one per
# FTGrpRequestNo + VENDOR_PO) and keep the created_groups log that stops a
# record from being created twice.
import csv
import glob
import os
import time

import pyodbc

from config import (LOG_DIR, FROM_SITE, GRP_REQUEST_NO, REQUEST_FROM,
                    REQUEST_TO, INS_DATES, UPD_DATES, MAX_ROWS)

# Records already created in AX (one AX record per FTGrpRequestNo + VENDOR_PO).
# Each day gets its own file, Data/Log/created_groups_YYYY-MM-DD.csv; a second
# run on the same day appends to it. At start ALL created_groups*.csv files in
# the folder are read, so a group + PO created on any day is never created twice.
LOG_FIELDS = ["FTGrpRequestNo", "VENDOR_PO", "JobNumbers", "CreatedAt"]
created = set()

# Row not sent to AX yet. FBStateIntefaceAX is a bit: 1 = in AX, 0 / NULL = not.
# ⚠️ The flag is set outside this bot (rows the bot created on 2026-11-05 are
# still 0), so the created_groups log below stays as the duplicate check too.
NOT_IN_AX = "ISNULL({t}.FBStateIntefaceAX, 0) = 0"

def clean(value):
    return "" if value is None else str(value).strip()

def fetch_rows():
    # SQL lives in .env (RAWMAT_QUERY). It must return FTGrpRequestNo, VENDOR_PO,
    # FTOrderNo, FTCmpCode and FBStateIntefaceAX (+ FTBarcodeNo for the licence
    # plate check).
    query = os.environ["RAWMAT_QUERY"].strip().rstrip(";")
    if not query.upper().startswith("SELECT"):
        raise SystemExit("RAWMAT_QUERY must be a SELECT query.")
    params = []
    # Optional filters from .env. Wrap as a subquery so this works even if
    # RAWMAT_QUERY has its own WHERE.
    filters = []
    if GRP_REQUEST_NO:
        filters.append("Q.FTGrpRequestNo = ?")
        params.append(GRP_REQUEST_NO)
    # Request range: keep every row of each GROUP that has a request in the
    # range. Filtering the rows themselves would cut a group in half (e.g.
    # 91GRQ-2610-00724 also holds 91RQM-2610000424): the AX record would miss
    # jobs, and the plate check would delete the missing rows' plates.
    # Text comparison works because the numbers have a fixed length.
    if REQUEST_FROM or REQUEST_TO:
        inner = []
        if REQUEST_FROM:
            inner.append("R.FTRequestNo >= ?")
            params.append(REQUEST_FROM)
        if REQUEST_TO:
            inner.append("R.FTRequestNo <= ?")
            params.append(REQUEST_TO)
        filters.append(f"Q.FTGrpRequestNo IN (SELECT R.FTGrpRequestNo FROM ({query}) R "
                       f"WHERE {' AND '.join(inner)})")
    # [FIX #3] INS_DATES / UPD_DATES can hold several days (RAWMAT_LOOKBACK_DAYS),
    # hence IN (?, ?, ...) instead of = ?
    if INS_DATES:
        marks = ", ".join("?" * len(INS_DATES))
        filters.append(f"Q.FDInsDate IN ({marks})")   # Stored as text, e.g. 2026/09/28
        params.extend(INS_DATES)
    # Update date: whole groups again - often only some rows of a group get
    # updated (e.g. 91GRQ-2610-00726: 15 of 37 rows on 2026/10/15). The
    # updated row must also be picked (FBStatePicked = 1), and rows not picked
    # yet are left out of the group: no job, no plate in AX.
    if UPD_DATES:
        marks = ", ".join("?" * len(UPD_DATES))
        filters.append(f"Q.FTGrpRequestNo IN (SELECT R.FTGrpRequestNo FROM ({query}) R "
                       f"WHERE R.FDUpdDate IN ({marks}) AND R.FBStatePicked = '1' "
                       f"AND {NOT_IN_AX.format(t='R')})")
        params.extend(UPD_DATES)
        filters.append("Q.FBStatePicked = '1'")
    # Already in AX: skip row by row, not the whole group. A group + PO with
    # 1 row FBStateIntefaceAX = 1 and others 0 / NULL still runs with only the
    # 0 / NULL rows (their jobs and plates). A group with every row = 1 is gone.
    filters.append(NOT_IN_AX.format(t="Q"))
    query = f"SELECT * FROM ({query}) Q WHERE " + " AND ".join(filters)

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
    cursor.execute(query, params)
    rows = cursor.fetchall()
    conn.close()
    return rows

def load_created():
    """Read every created_groups*.csv into `created`; returns the file list."""
    log_files = sorted(glob.glob(os.path.join(LOG_DIR, "created_groups*.csv")))
    for path in log_files:
        # utf-8-sig: still reads the header if the file was saved from Excel
        with open(path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                created.add((clean(r.get("FTGrpRequestNo")), clean(r.get("VENDOR_PO"))))
    return log_files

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

def build_records(rows):
    """Group the rows into AX records; returns (records to create, skipped count,
    invalid [(group, po, reason)] - data to fix in ERP, sent to Telegram)."""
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
    invalid = []
    for (grp, po), g in groups.items():
        if (grp, po) in created:
            skipped += 1
            continue
        if len(g["to_sites"]) != 1 or not g["jobs"]:
            if not g["jobs"]:
                reason = "no job number (FTOrderNo)"
            elif g["to_sites"]:
                reason = f"{len(g['to_sites'])} To sites: {', '.join(g['to_sites'])}"
            else:
                reason = "no To site (FTCmpCode)"
            print(f"WARNING: skipped group {grp} / PO {po} - {reason}")
            invalid.append((grp, po, reason))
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
    return data_list, skipped, invalid

def load_records():
    """DB rows -> records still to create in AX; returns (records, skipped count,
    invalid groups)."""
    rows = fetch_rows()
    log_files = load_created()
    data_list, skipped, invalid = build_records(rows)
    print(f"Skipped {skipped} records already created in AX "
          f"({len(log_files)} log file(s) in {LOG_DIR})")
    if MAX_ROWS:
        data_list = data_list[:MAX_ROWS]
    return data_list, skipped, invalid
