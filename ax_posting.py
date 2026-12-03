# The steps after Create lines: licence plate check, then Posting →
# Release to warehouse → Full Scan license plate → Posting → Ship transfer
# request. Uses the AX window found by
# ax_steps.open_ax() - always as ax.main_win / ax.app (set at run time).
import re
import time

import ax_steps as ax  # Before pyautogui: pywinauto must set the DPI mode first
import pyautogui
from ax_steps import (_controls, _cell_value, click_control, mark, press_yes_if_asked,
                      wait_ax_idle)
from config import (AX_WINDOW_TITLE_RE, AX_LIST_WINDOW_TITLE_RE,
                    SKIP_WAIT, FIELD_WAIT, STEP_WAIT, PLATE_LOAD_TIMEOUT,
                    CONFIRM_TIMEOUT, DELETE_SECONDS_PER_PLATE)

# ── Licence plates after Create lines ─────────────
# Create lines fills the "License plate Pack/Roll" grid. Every plate there must
# be one of the FTBarcodeNo of this group + PO; other plates are ticked
# ("Selected" column) and deleted.
PLATE_PANE = "License plate Pack/Roll"
PLATE_DELETE_ROUNDS = 5      # Tick + Delete passes before giving up
PLATE_SCROLL_STEPS = 30      # Max mouse-wheel scrolls through one plate grid
SHIP_TIMEOUT = 120           # Max seconds AX may take to ship (24+ s seen)

def find_plate_grid():
    pane = _controls.get("plate_pane")
    try:
        pane.rectangle()     # Still alive?
    except Exception:
        pane = ax.main_window.child_window(title=PLATE_PANE, control_type="Pane",
                                        found_index=0).wrapper_object()
        _controls["plate_pane"] = pane
    return pane, pane.descendants(title="Grid", control_type="Table")[0]

def read_plate_rows(grid):
    """[(plate, Selected cell)] of the rows drawn in the grid, top to bottom, or
    None if the plate values can't be read. Cells: "Licence plate Row N" /
    "Selected Row N". Only the ~21 rows on screen are drawn: see scan_plates."""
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
    order = sorted(plates, key=lambda n: int(n) if n.isdigit() else 0)
    return [(plates[n], ticks.get(n)) for n in order if plates[n]]

def _wheel(grid, notches):
    """Scroll the plate grid with the mouse wheel (notches > 0 = down). The
    wheel never clicks a cell, so it can't tick or select a plate."""
    grid.wheel_mouse_input(wheel_dist=-notches)
    time.sleep(SKIP_WAIT)

def _scroll_to_top(grid):
    """Wheel up until the rows stop changing: one big wheel only moves a fixed
    number of rows, so a long list may need several."""
    page = None
    for _ in range(PLATE_SCROLL_STEPS):
        _wheel(grid, -100)
        rows = read_plate_rows(grid)
        now = [plate for plate, _ in rows or []]
        if now == page:
            return
        page = now
    raise RuntimeError("Plate check: can't scroll the plate list to the top - not checked")

def scan_plates(grid, wanted, tick=False):
    """Read EVERY plate in the grid, not only the rows on screen: start at the
    top and scroll down until the rows stop changing. tick=True also ticks
    ("Selected") each plate that is not in `wanted` while its row is on screen.
    Returns (all plates, plates not in wanted).

    Each page must still show the last plate of the page before, so a scroll
    can never jump over rows unread; if it does, raise (= not posted).
    """
    _scroll_to_top(grid)
    seen, wrong = [], []
    prev, step = None, 1                 # step: notches per scroll, learnt below
    for _ in range(PLATE_SCROLL_STEPS):
        rows = read_plate_rows(grid)
        if rows is None:
            raise RuntimeError("Plate check: can't read the licence plates - not checked")
        page = [plate for plate, _ in rows]
        if not page or page == prev:
            return seen, wrong           # Bottom reached (rows didn't change)
        if prev:
            if prev[-1] not in page:
                raise RuntimeError("Plate check: scrolled past plates without reading "
                                   "them - not checked")
            if step == 1 and page[0] in prev:
                # Learn how many rows one notch moves, then scroll almost a
                # page at a time (2 rows overlap)
                moved = prev.index(page[0])
                if moved:
                    step = max(1, (len(page) - 2) // moved)
        for plate, cell in rows:
            if plate in seen:
                continue
            seen.append(plate)
            if plate not in wanted:
                wrong.append(plate)
                if tick:
                    if cell is None:
                        raise RuntimeError(f"Plate check: no Selected checkbox for plate {plate}")
                    cell.click_input()
                    time.sleep(SKIP_WAIT)
        prev = page
        _wheel(grid, step)
    raise RuntimeError(f"Plate check: end of the plate list not reached after "
                       f"{PLATE_SCROLL_STEPS} scrolls - not checked")

def delete_wrong_plates(data):
    """Tick and delete the plates that are not in this record's FTBarcodeNo."""
    #Check the License Plate after Create line to see if it diff from column FTBarcodeNo
    #Key = Column PO + Column FTGrpRequestNo
    #After we found which licenplate we need to delete then we tick and hit the delete button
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
                           f"{PLATE_LOAD_TIMEOUT:g} s")

    deleted = []
    for round_no in range(PLATE_DELETE_ROUNDS + 1):
        seen, wrong = scan_plates(grid, wanted)          # Read only
        if round_no == 0 and not any(plate in wanted for plate in seen):
            # Not one plate matches: more likely the wrong grid / record than all
            # plates being wrong. Don't delete everything - leave it for a person.
            raise RuntimeError(f"Plate check: none of the plates {seen[:5]} "
                               f"is a FTBarcodeNo of this record - nothing deleted")
        if not wrong:
            break
        if round_no == PLATE_DELETE_ROUNDS:
            raise RuntimeError(f"Plate check: wrong plates still there after "
                               f"{PLATE_DELETE_ROUNDS} passes: {wrong[:5]}")
        scan_plates(grid, wanted, tick=True)             # Tick the wrong ones
        # Delete of the plate grid (CopyOfButtonGroup), not the main toolbar one
        buttons = pane.descendants(title="Delete", control_type="MenuItem")
        if not buttons:
            names = sorted({b.window_text() for b in pane.descendants(control_type="MenuItem")})
            raise RuntimeError(f"Plate check: no Delete button in '{PLATE_PANE}' "
                               f"(menu items found: {names})")
        buttons[0].click_input()
        # AX asks "Confirm deletion" (Yes / No) - Yes. Not found = plates not
        # deleted: stop here, don't post this record
        if not press_yes_if_asked(timeout=CONFIRM_TIMEOUT, title="Confirm deletion"):
            raise RuntimeError(f"Plate check: no 'Confirm deletion' (Yes) within "
                               f"{CONFIRM_TIMEOUT:g} s after Delete - plates not deleted")
        time.sleep(STEP_WAIT)
        deleted += wrong
        # Deleting many plates takes AX a while (~5 s per plate). Wait until it
        # is free and the plates are gone, or the next pass would tick + Delete
        # them again. The limit grows with the number of plates.
        limit = max(PLATE_LOAD_TIMEOUT, DELETE_SECONDS_PER_PLATE * len(wrong))
        print(f"Plate check: deleting {len(wrong)} plate(s) - waiting for AX "
              f"(up to {limit:g} s)")
        deadline = time.time() + limit
        while True:
            if not wait_ax_idle(max(1, deadline - time.time())):
                raise RuntimeError(f"Plate check: AX still busy {limit:g} s "
                                   f"after Delete of {len(wrong)} plate(s) - check it in AX")
            pane, grid = find_plate_grid()
            seen, _ = scan_plates(grid, wanted)          # Read only
            left = [plate for plate in wrong if plate in seen]
            if not left:
                break
            if time.time() > deadline:
                raise RuntimeError(f"Plate check: deleted plates still shown "
                                   f"{limit:g} s after Delete: {left[:5]}")
            time.sleep(1)
    _scroll_to_top(grid)                         # Leave the grid at the top
    if deleted:
        print(f"Plate check: deleted {len(deleted)} plate(s) not in FTBarcodeNo: {deleted}")
    print(f"Plate check: {len(seen)} plate(s) in AX, all in FTBarcodeNo "
          f"({len(wanted)} FTBarcodeNo)")
    missing = len(wanted - set(seen))
    if missing:
        print(f"WARNING: Plate check: {missing} FTBarcodeNo plate(s) not in AX")

# ── Posting → Release → Full Scan → Ship ──────────
def click_posting_item(name, timeout=5):
    """Click one item ("Release to warehouse", "Ship transfer request") in the
    menu that Posting opens.

    The menu ("DropDown") is a direct child of the main window, so only the
    first level is searched (like find_dropdown). It is a new menu every time,
    so it is not stored. Exact name: the two items sit right next to each other.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            for menu in ax.main_win.children(control_type="Menu"):
                items = menu.descendants(title=name, control_type="MenuItem")
                if items:
                    items[0].click_input()
                    return
        except Exception:
            pass                         # Menu still opening - try again
        time.sleep(0.2)
    pyautogui.press('esc')               # Close the Posting menu if it is open
    raise RuntimeError(f"'{name}' not found within {timeout} s after Posting")

def find_release_dialog(timeout=15):
    """The panel that "Release to warehouse" (and "Ship transfer request")
    opens: its own window, titled with the request number (e.g.
    "HTTF261003183 (1)"), holding a "SysOperationTemplateForm" pane. The title changes per record, so look for
    that pane in every AX window except the two big ones (searching those is slow).
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        for w in ax.app.windows():
            try:
                title = w.window_text()
                if re.match(AX_WINDOW_TITLE_RE, title) or re.match(AX_LIST_WINDOW_TITLE_RE, title):
                    continue
                if w.descendants(title="SysOperationTemplateForm", control_type="Pane"):
                    return w
            except Exception:
                continue                 # Window still opening / just closed
        time.sleep(0.3)
    raise RuntimeError(f"Release / Ship panel not found within {timeout} s")

def click_panel_ok(what):
    """Focus the panel that `what` opened and click its OK (Cancel is right
    before it). click_input, not invoke: AX keeps the UI thread busy while it
    runs the operation."""
    dlg = find_release_dialog()
    dlg.set_focus()
    print(f"Focused on {what} panel", dlg.window_text())
    form = dlg.descendants(title="SysOperationTemplateForm", control_type="Pane")[0]
    form.descendants(title="OK", control_type="Button")[0].click_input()

def close_infolog(timeout):
    """Click Close on the "Infolog (1)" window that AX opens after Ship: its own
    window, holding a "SysInfologBrowser" pane (Close, then Clear).

    AX shows it only when the Ship is DONE, so this is also the wait for the
    Ship: the next record must not start while AX is still shipping (a late
    Infolog takes the focus and breaks the next record's typing).
    Returns False if it didn't show; timeout=0 = one quick look.
    """
    deadline = time.time() + timeout
    while True:
        for w in ax.app.windows():
            try:
                if not w.window_text().startswith("Infolog"):
                    continue
                browser = w.descendants(title="SysInfologBrowser", control_type="Pane")
                if browser:
                    w.set_focus()
                    browser[0].descendants(title="Close",
                                           control_type="Button")[0].click_input()
                    return True
            except Exception:
                continue                 # Window still opening / just closed
        if time.time() >= deadline:
            return False
        time.sleep(0.3)

def close_leftovers():
    """After a failed plate check or Posting: close what it left open, so the
    next record's New isn't blocked. Cancel on a Release / Ship panel, No on a Confirmation
    (nothing more is done to this record), Close on an Infolog, then focus the
    list. No Esc: with nothing open, Esc on the list may close the form.
    Returns what was closed."""
    closed = []
    for w in ax.app.windows():
        try:
            title = w.window_text()
            if re.match(AX_WINDOW_TITLE_RE, title) or re.match(AX_LIST_WINDOW_TITLE_RE, title):
                continue
            forms = w.descendants(title="SysOperationTemplateForm", control_type="Pane")
            if forms:
                w.set_focus()
                forms[0].descendants(title="Cancel", control_type="Button")[0].click_input()
                closed.append(f"panel {title}")
                time.sleep(FIELD_WAIT)
        except Exception:
            continue                     # Window just closed / no Cancel
    # A Yes / No box that showed after we stopped waiting (Full Scan's
    # Confirmation, plate Delete's Confirm deletion): No, nothing more is done
    for title in ("Confirmation", "Confirm deletion"):
        try:
            for dlg in ax.main_win.children(title=title, control_type="Window"):
                dlg.descendants(title="No", control_type="Button")[0].click_input()
                closed.append(f"{title} (No)")
                time.sleep(FIELD_WAIT)
        except Exception:
            pass
    if close_infolog(timeout=0):
        closed.append("Infolog")
    try:
        ax.main_win.set_focus()
    except Exception:
        pass
    return closed

def post_record():
    """Posting → Release to warehouse → panel OK → Full Scan license plate → Yes
    → Posting → Ship transfer request → panel OK → Infolog Close."""
    # AX may still be busy from the plate check: a click now could get lost
    if not wait_ax_idle(PLATE_LOAD_TIMEOUT):
        raise RuntimeError(f"AX still busy after {PLATE_LOAD_TIMEOUT:g} s - Posting not clicked")
    # Posting menu button in the action pane ("Process" group)
    click_control("Posting", title="Posting", control_type="MenuItem", found_index=0)
    print("Clicked 'Posting'")
    click_posting_item("Release to warehouse")
    print("Clicked 'Release to warehouse'")
    click_panel_ok("Release to warehouse")
    print("Clicked OK - released to warehouse")
    time.sleep(STEP_WAIT)
    mark("Posting + Release to warehouse")

    # Back to the list window, then "Full Scan license plate" in the
    # plate grid's own buttons (next to Delete / Cancel scanned)
    ax.main_win.set_focus()
    time.sleep(FIELD_WAIT)
    pane, _ = find_plate_grid()
    scan = pane.descendants(title="Full Scan license plate", control_type="MenuItem")
    if not scan:
        raise RuntimeError(f"no 'Full Scan license plate' in '{PLATE_PANE}'")
    scan[0].click_input()
    print("Clicked 'Full Scan license plate'")
    # AX asks "Confirmation" (Yes / No) - Yes
    if not press_yes_if_asked(timeout=CONFIRM_TIMEOUT):
        raise RuntimeError(f"no Confirmation (Yes) within {CONFIRM_TIMEOUT:g} s "
                           "after 'Full Scan license plate'")
    print("Clicked Yes - full scan confirmed")
    time.sleep(STEP_WAIT)
    mark("Full Scan license plate + Yes")

    # Ship transfer request - commented out for now (stop after Full Scan)
    # # Posting again (same button, stored by click_control) → Ship transfer request
    # click_control("Posting", title="Posting", control_type="MenuItem", found_index=0)
    # print("Clicked 'Posting'")
    # click_posting_item("Ship transfer request")
    # print("Clicked 'Ship transfer request'")
    # click_panel_ok("Ship transfer request")   # Same kind of panel as Release
    # print("Clicked OK - shipping, waiting for AX to finish (Infolog)")
    # if not close_infolog(SHIP_TIMEOUT):
    #     raise RuntimeError(f"no Infolog within {SHIP_TIMEOUT} s after Ship - "
    #                        "AX may still be shipping")
    # print("Shipped - closed Infolog")
    # time.sleep(STEP_WAIT)
    # mark("Posting + Ship transfer request")
