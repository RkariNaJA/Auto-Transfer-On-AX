#For Transfer Raw Material 
from pywinauto.application import Application
from pywinauto import Desktop
import pyautogui
import openpyxl
import os
import time
from dotenv import load_dotenv

# ── Read PO numbers from Excel ──────────────────────────
# Path comes from .env (RAWMAT_EXCEL_PATH_LEGACY) in the project folder
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))
workbook = openpyxl.load_workbook(os.environ["RAWMAT_EXCEL_PATH_LEGACY"])
sheet = workbook.active

data_list = []
for row in sheet.iter_rows(min_row=2, values_only=True):
    po, material_type, from_site, to_site, jobnumber = row
    if po is not None:  # skip empty rows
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

# ── Open AX ─────────────────────────────────────────────
# This just LAUNCHES the exe file — like double clicking it
# It does NOT give you control of the window
Application(backend="uia").start(
    r"C:\Program Files (x86)\Microsoft Dynamics AX\60\Client\Bin\Ax32.exe"
)
time.sleep(10)

# This FINDS and CONNECTS to the window so you can control it
# Without this you can't click, type, or interact with anything
window = Desktop(backend="uia").window(title_re=os.environ["AX_WINDOW_TITLE_RE"])
print("Connected to AX!")

pyautogui.press('esc')
rect = window.rectangle()

# Step 1: Click HT button
pyautogui.click(rect.left + 201, rect.top + 54)
time.sleep(2)
pyautogui.screenshot("step1.png")
print("Step 1: Click HT button")

# Step 2: Merchandise
pyautogui.moveTo(rect.left + 227, rect.top + 827)
time.sleep(0.3)
pyautogui.click()
time.sleep(3)
pyautogui.screenshot("step2.png")
print("Step 2: Click Merchandise")

# Step 3: Click Transfer request raw material
window.child_window(title="IVZ_RMRequestTable_CT", control_type="Hyperlink").invoke()
time.sleep(7)
pyautogui.screenshot("step3.png")
print("Step 3: Click Transfer request raw material")

# Step 4: Focus on the new window[Transfer Raw Material]
new_window = Desktop(backend="uia").window(title_re=".*All Transfer request.*")
new_window.set_focus()
print("Step 4 :Focused on", new_window.window_text())


# Step 5: Now work inside the new window
# Print all elements to see what's inside
new_window.child_window(title="Maximize", control_type="Button").click()
time.sleep(1)
pyautogui.screenshot("step4.png")


# # Step 6 New on Transfer raw material 
# pyautogui.click(rect.left + 134, rect.top + 43)
# time.sleep(2)
# print("Step 5: Click new on Transfer raw material")


# ── Wait for user to press Enter then close AX ──────────
print("Done!")
input("Press Enter to close AX 2012...")
window.close()
print("AX 2012 closed!")