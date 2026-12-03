#For Transfer Raw Material Full Loop
from pywinauto.application import Application
from pywinauto import Desktop
from PIL import ImageGrab
import pyautogui
import openpyxl
import os
import time
from dotenv import load_dotenv

# ── Read data from Excel ──────────────────────────
# Path comes from .env (RAWMAT_EXCEL_PATH_LEGACY) in the project folder
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))
workbook = openpyxl.load_workbook(os.environ["RAWMAT_EXCEL_PATH_LEGACY"])
sheet = workbook.active

data_list = []
for row in sheet.iter_rows(min_row=2, values_only=True):
    po, material_type, from_site, to_site, jobnumber = row
    if po is not None:
        data_list.append({
            "po": str(po),
            "material_type": str(material_type),
            "from_site": str(from_site),
            "to_site": str(to_site),
            "jobnumber": str(jobnumber)
        })

print(f"Found {len(data_list)} rows:")
for d in data_list:
    print(d)

# ── Helper: Screenshot of AX window only ──────────
def take_screenshot(win, filename):
    r = win.rectangle()
    ImageGrab.grab(
        bbox=(r.left, r.top, r.right, r.bottom),
        all_screens=True
    ).save(filename)
    print(f"Screenshot saved: {filename}")

# ── Helper: Click field using BoundingRectangle from Inspect ──────────
def click_field_by_inspect(win, inspect_left, inspect_top, inspect_right, inspect_bottom):
    """
    Pass the BoundingRectangle values from Inspect.
    This calculates the center of the field and clicks it.
    Works on any screen because it uses relative position to AX window.
    """
    ax_rect = win.rectangle()

    # Calculate relative offset from AX window
    rel_x = inspect_left - ax_rect.left
    rel_y = inspect_top - ax_rect.top

    # Calculate center of the field
    field_center_x = ax_rect.left + rel_x + (inspect_right - inspect_left) // 2
    field_center_y = ax_rect.top + rel_y + (inspect_bottom - inspect_top) // 2

    pyautogui.click(field_center_x, field_center_y)

# ── Open AX ─────────────────────────────────────────────
Application(backend="uia").start(
    r"C:\Program Files (x86)\Microsoft Dynamics AX\60\Client\Bin\Ax32.exe"
)
time.sleep(10)

window = Desktop(backend="uia").window(title_re=os.environ["AX_WINDOW_TITLE_RE"])
print("Connected to AX!")

pyautogui.press('esc')

# Step 1: Click ► arrow of HT button
ht_button = window.child_window(title="HT", control_type="SplitButton")
ht_rect = ht_button.rectangle()
arrow_x = ht_rect.right - 5
arrow_y = (ht_rect.top + ht_rect.bottom) // 2
pyautogui.click(arrow_x, arrow_y)
time.sleep(2)
print("Step 1: Clicked ► arrow of HT button")

# Step 2: Click Merchandise
window.child_window(title="Merchandise", control_type="MenuItem").invoke()
time.sleep(3)
print("Step 2: Click Merchandise")

# Step 3: Click Transfer request raw material
window.child_window(title="IVZ_RMRequestTable_CT", control_type="Hyperlink").invoke()
time.sleep(7)
print("Step 3: Click Transfer request raw material")

# Step 4: Focus on the new window
new_window = Desktop(backend="uia").window(title_re=".*All Transfer request.*")
new_window.set_focus()
print("Step 4: Focused on", new_window.window_text())

# Step 5: Maximize the new window
new_window.child_window(title="Maximize", control_type="Button").click()
time.sleep(1)
print("Step 5: Maximized window")

# Step 6: Loop through each row
for data in data_list:
    print(f"Processing PO: {data['po']}")

    # Click New
    new_window.child_window(title="New", control_type="MenuItem").invoke()
    time.sleep(2)

    # ── Get current AX window position ──────────────
    ax_rect = new_window.rectangle()

    # ── Click each field using Inspect BoundingRectangle ──
    # Hover Inspect over each field and replace l, t, r, b values below
    # Position method work fine 
    # Material type → replace with values from Inspect BoundingRectangle
    click_field_by_inspect(new_window,
        inspect_left=315,    # ← replace with your Inspect l value
        inspect_top=354,     # ← replace with your Inspect t value
        inspect_right=419,   # ← replace with your Inspect r value
        inspect_bottom=377   # ← replace with your Inspect b value
    )
    time.sleep(0.5)
    pyautogui.typewrite(data["material_type"], interval=0.05)
    time.sleep(1)

    # From site → hover Inspect over From site field and replace values
    click_field_by_inspect(new_window,
        inspect_left=426,      # ← replace
        inspect_top=354,       # ← replace
        inspect_right=504,     # ← replace
        inspect_bottom=377     # ← replace
    )
    time.sleep(0.5)
    pyautogui.typewrite(data["from_site"], interval=0.05)
    time.sleep(1)

    # To site → hover Inspect over To site field and replace values
    click_field_by_inspect(new_window,
        inspect_left=0,      # ← replace
        inspect_top=0,       # ← replace
        inspect_right=0,     # ← replace
        inspect_bottom=0     # ← replace
    )
    time.sleep(0.5)
    pyautogui.typewrite(data["to_site"], interval=0.05)
    time.sleep(1)

    # Job number → hover Inspect over Job number field and replace values
    click_field_by_inspect(new_window,
        inspect_left=0,      # ← replace
        inspect_top=0,       # ← replace
        inspect_right=0,     # ← replace
        inspect_bottom=0     # ← replace
    )
    time.sleep(0.5)
    pyautogui.typewrite(data["jobnumber"], interval=0.05)
    time.sleep(1)

    # Save
    pyautogui.hotkey('ctrl', 's')
    time.sleep(2)
    print(f"Saved: {data['po']}")

    # Screenshot
    take_screenshot(new_window, f"saved_{data['po']}.png")

print(f"Step 6: All {len(data_list)} rows created successfully!")

# ── Wait for user to press Enter then close AX ──────────
print("Done!")
input("Press Enter to close AX 2012...")
window.close()
print("AX 2012 closed!")