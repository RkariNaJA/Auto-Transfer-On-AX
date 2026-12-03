# Everything that drives the AX screen: start + navigation, the steps of one
# record, and the helpers they use. open_ax() must run first: it sets app /
# main_window / main_win, which every function here uses.
from pywinauto.application import Application
from pywinauto.controls.uiawrapper import UIAWrapper
from pywinauto.findwindows import ElementNotFoundError
from pywinauto.timings import Timings, wait_until_passes
from pywinauto.uia_defines import IUIA
from pywinauto.uia_element_info import UIAElementInfo
import pyautogui
import win32clipboard
import win32con
import win32gui
import os
import re
import time

import notify
from config import (LOG_DIR, AX_EXE_PATH, AX_WINDOW_TITLE_RE, AX_LIST_WINDOW_TITLE_RE,
                    AX_HT_BUTTON, AX_MENU_ITEM, AX_FORM_LINK, AX_STARTUP_WAIT,
                    AX_NAV_WAIT, AX_FORM_LOAD_WAIT, JOB_SITE,
                    SKIP_WAIT, FIELD_WAIT, STEP_WAIT, SAVE_WAIT)

app = None           # AX Application started by this run
main_window = None   # "All Transfer request" list window (search spec)
main_win = None      # Same window, found once (see open_ax)

# ── Open AX ─────────────────────────────────────────────
def open_ax():
    global app, main_window, main_win
    # Keep the Application handle so every window lookup is limited to the AX we
    # just started - other AX windows already open would otherwise also match.
    # AX path, window titles, menu names and waits come from .env (AX_* settings).
    app = Application(backend="uia").start(AX_EXE_PATH)
    notify.app = app     # So a crash can close it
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

    # ── Find fixed controls once, then reuse them ─────
    # A child_window(...) spec searches AX's whole window tree (every grid cell)
    # each time it is used. New / Overview / Create lines never move, so look them
    # up once. If AX redraws and a stored control stops working, search again.
    main_win = main_window.wrapper_object()

# ── Step timer: prints how long each part of a record takes ──
_last_mark = time.time()

def reset_timer():
    global _last_mark
    _last_mark = time.time()

def mark(label):
    global _last_mark
    now = time.time()
    print(f"TIMING {label:<32} {now - _last_mark:5.1f} s")
    _last_mark = now

# ── Helpers ───────────────────────────────────────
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

# Max seconds to search the list window for a button (New, Overview, Create
# lines, Posting). pywinauto's default is 5 s, but one full search of AX's
# window takes 3-4 s, more right after a save: "Create lines" was not found
# in time (2026-11-11). Only a limit - returns as soon as it is found.
CONTROL_FIND_TIMEOUT = 10

def _on_screen(ctrl):
    """True if the control has a real size. A stored control that AX has
    redrawn can still answer, but with an empty rectangle at (0, 0): clicking
    it moved the mouse into the screen corner = PyAutoGUI fail-safe stop
    (2026-11-11, Overview after a failed Create lines)."""
    r = ctrl.rectangle()
    return r.width() > 0 and r.height() > 0

def describe_menu_items():
    """Action pane buttons as AX shows them now (for the log when one is not
    found): name, enabled, on screen."""
    out = []
    for m in main_win.descendants(control_type="MenuItem"):
        try:
            name = m.window_text()
            if not name or name in ("File", "View", "Help", "System", "Overflow"):
                continue
            state = "enabled" if m.is_enabled() else "disabled"
            if not _on_screen(m):
                state += ", not on screen"
            out.append(f"{name} ({state})")
        except Exception:
            continue                     # Item just redrawn
    return out

def snapshot_failure(name, criteria):
    """A button was not found: save a screenshot and print every AX window and
    which of them holds the button, so the log shows where AX put it
    (2026-11-11: after Ctrl+S the list window had no toolbar buttons left)."""
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    safe = re.sub(r"\W+", "_", name)
    path = os.path.join(LOG_DIR, f"notfound_{stamp}_{safe}.png")
    try:
        pyautogui.screenshot(path)
        print(f"DIAG screenshot: {path}")
    except Exception as e:
        print(f"DIAG screenshot failed: {e}")
    try:
        print(f"DIAG list window handle at start: {main_win.handle}, "
              f"still a window: {bool(win32gui.IsWindow(main_win.handle))}, "
              f"visible: {bool(win32gui.IsWindowVisible(main_win.handle))}")
    except Exception as e:
        print(f"DIAG list window check failed: {e}")
    try:
        windows = app.windows(visible_only=False)
    except Exception as e:
        print(f"DIAG could not list AX windows: {e}")
        return
    for w in windows:
        try:
            r = w.rectangle()
            has = w.descendants(title=criteria.get("title"),
                                control_type=criteria.get("control_type"))
            where = [f"({b.rectangle().left},{b.rectangle().top}) "
                     f"{'enabled' if b.is_enabled() else 'disabled'}" for b in has[:3]]
            print(f"DIAG AX window {w.window_text()!r} class={w.class_name()} "
                  f"handle={w.handle} visible={w.is_visible()} "
                  f"rect=({r.left},{r.top})-({r.right},{r.bottom}) "
                  f"'{name}' here: {where or 'no'}")
        except Exception as e:
            print(f"DIAG AX window check failed: {e}")

def find_by_hwnd(criteria):
    """Find a button by asking WINDOWS for the child windows of the list window,
    not AX's UI Automation tree. Each AX toolbar button is its own small window
    (Inspect 2026-11-11: "Create lines" = hwnd, class WindowsForms10.Window...).
    After Ctrl+S AX rebuilds them and the tree no longer links down to the new
    ones (search finds no buttons), but Windows still lists them - the same way
    Inspect finds them under the mouse. Returns the on-screen matches, top-left
    first, or []."""
    title = criteria.get("title")
    ctype = criteria.get("control_type")
    hits = []
    def check(h, _):
        try:
            if win32gui.IsWindowVisible(h):
                info = UIAElementInfo(h)
                if info.name == title and (ctype is None or info.control_type == ctype):
                    ctrl = UIAWrapper(info)
                    if _on_screen(ctrl):
                        hits.append(ctrl)
        except Exception:
            pass                         # Window just closed / no UIA info
        return True                      # Go on with the next child window
    try:
        win32gui.EnumChildWindows(main_win.handle, check, None)
    except Exception:
        pass                             # No child windows / window gone
    hits.sort(key=lambda c: (c.rectangle().top, c.rectangle().left))
    return hits

def click_control(name, **criteria):
    ctrl = _controls.get(name)
    if ctrl is not None:
        try:
            if _on_screen(ctrl):
                ctrl.click_input()
                return
            print(f"'{name}' control redrawn by AX - searching for it again")
        except Exception:
            print(f"'{name}' control changed - searching for it again")
    # 1. Ask Windows for the button's own window: fast, and still works after
    #    a save, when AX's UI Automation tree has lost the toolbar
    hits = find_by_hwnd(criteria)
    if hits:
        ctrl = hits[0]
    else:
        # 2. Not a window of its own (e.g. a tab): search AX's tree as before
        default_timeout = Timings.window_find_timeout
        Timings.window_find_timeout = CONTROL_FIND_TIMEOUT
        try:
            ctrl = main_window.child_window(**criteria).wrapper_object()
        except ElementNotFoundError:
            hits = find_by_hwnd(criteria)     # One last look - may just be drawn
            if not hits:
                # Say what AX does show, so the log explains the failure
                try:
                    shown = ", ".join(describe_menu_items()) or "none"
                except Exception as e:
                    shown = f"could not list them: {e}"
                snapshot_failure(name, criteria)
                raise RuntimeError(f"'{name}' not found within {CONTROL_FIND_TIMEOUT} s "
                                   f"(UI Automation tree or window handle) - action pane "
                                   f"buttons now: {shown}") from None
            ctrl = hits[0]
        finally:
            Timings.window_find_timeout = default_timeout   # Only for this search
    if not _on_screen(ctrl):
        raise RuntimeError(f"'{name}' found but not on screen - not clicked")
    if hits:
        r = ctrl.rectangle()
        print(f"Found '{name}' via its window handle at ({r.left},{r.top})")
    _controls[name] = ctrl
    ctrl.click_input()

def press_yes_if_asked(timeout=3, title="Confirmation"):
    """Click Yes on an AX Yes / No dialog with this title ("Confirmation", or
    "Confirm deletion" after Delete), if one shows within timeout.

    The dialog is a DIRECT child of the list window (Yes / No), so only the
    first level of main_win is searched - fast. Other AX windows (not the two
    big ones, those are slow to search) are checked too, just in case.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            dialogs = main_win.children(title=title, control_type="Window")
        except Exception:
            dialogs = []
        for w in app.windows():
            try:
                # Own name: reusing `title` here overwrote the dialog title
                # after the first check, so a box that showed later was never
                # found (2026-10-27)
                win_title = w.window_text()
                if not (re.match(AX_WINDOW_TITLE_RE, win_title)
                        or re.match(AX_LIST_WINDOW_TITLE_RE, win_title)):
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

def focused_control():
    """The control that has the keyboard focus right now, or None."""
    try:
        return UIAWrapper(UIAElementInfo(IUIA().iuia.GetFocusedElement()))
    except Exception:
        return None

# PO cell of the grid row (AxEdit, name seen in Inspect 2026-10-26)
PO_FIELD = "Purchase order number"
MAX_TABS_TO_PO = 4

def tab_to_po():
    """Tab until the cursor is in the empty PO cell of the new row.

    Where New leaves the cursor depends on how the previous record ended
    (first record: 2 Tabs, after Create lines: 1, after Posting: 0), so a
    fixed Tab count types into the wrong columns. Check the focus instead.
    """
    seen = []
    for tabs in range(MAX_TABS_TO_PO + 1):
        ctrl = focused_control()
        name = ctrl.window_text() if ctrl is not None else None
        if name == PO_FIELD:
            value = _cell_value(ctrl)
            if value:
                # A filled PO = an existing row, not the new one
                raise RuntimeError(f"cursor is on a PO cell that already holds "
                                   f"{value!r} - not the new row")
            return tabs
        seen.append(name)
        if tabs < MAX_TABS_TO_PO:
            pyautogui.press('tab')
            time.sleep(FIELD_WAIT)
    raise RuntimeError(f"'{PO_FIELD}' not reached after {MAX_TABS_TO_PO} Tabs "
                       f"(cursor was on: {seen})")

def wait_ax_idle(timeout=60):
    """Wait until AX answers window messages again. AX freezes while it works
    (e.g. deleting many plates); a click sent then can get lost or land late.
    Returns False if AX is still busy after timeout."""
    deadline = time.time() + timeout
    while True:
        try:
            # Empty message: comes back as soon as AX's screen thread is free
            win32gui.SendMessageTimeout(main_win.handle, win32con.WM_NULL, 0, 0,
                                        win32con.SMTO_ABORTIFHUNG, 1000)
            return True
        except Exception:                # Timed out = AX still busy
            if time.time() > deadline:
                return False
            time.sleep(0.5)

def escape_to_list(presses):
    """Press Esc (closes a dropdown / dialog, cancels an unsaved row), then
    focus the list window again."""
    for _ in range(presses):
        pyautogui.press('esc')
        time.sleep(FIELD_WAIT)
    try:
        main_win.set_focus()
    except Exception:
        pass

# ── Steps of one record ───────────────────────────
# True once this record's PO is typed into the new row: from then on AX may
# keep the record even if we press Esc (seen 2026-11-11, 70GRQ-2611-00423), so
# a failure must still log it as created - else the next run makes a duplicate.
row_typed = False

def new_record():
    global row_typed
    row_typed = False
    # 1. Click New
    # This button usually places the focus directly into the new row
    click_control("New", title="New", control_type="MenuItem")
    print("Clicked 'New'. AX should now have the new row focused...")
    mark("Find + click New")
    time.sleep(STEP_WAIT)   # AX creates the new row

    click_control("Overview", title="Overview", control_type="TabItem")
    time.sleep(FIELD_WAIT)
    mark("Wait + find/click Overview")

def fill_and_save(data):
    """Paste PO / sites, pick the jobs in the dropdown, Ctrl+S."""
    # 2. FORCE FOCUS & TYPE
    # Make sure the window is active and ready for keyboard input.
    main_win.set_focus()

    # Tab to the PO cell of the new row, checking where the cursor is
    # (was a fixed 2 Tabs for the first record, 1 after - wrong after Posting)
    tabs = tab_to_po()
    print(f"Cursor on '{PO_FIELD}' after {tabs} Tab(s)")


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
    global row_typed
    row_typed = True          # From here on AX may keep this record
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

def create_lines():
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

def refocus_list():
    #Make sure focus is back on the list before the next New.
    #set_focus() waits until AX has finished Create lines.
    main_win.set_focus()
    time.sleep(FIELD_WAIT)
    mark("Re-focus list")
