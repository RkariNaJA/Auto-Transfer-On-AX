# it will print your mouse position every second as you move it
import pyautogui
import time

print("Move your mouse to the menu item you want - coordinates will print every second")
print("Press Ctrl+C to stop")

while True:
    x, y = pyautogui.position()
    print(f"X: {x}, Y: {y}")
    time.sleep(1)



# # Screen Resolution
# import pyautogui

# width, height = pyautogui.size()
# print(f"Screen size: {width} x {height}")

# # Check All Monitors
# import pyautogui

# width, height = pyautogui.size()
# print(f"Total screen area: {width} x {height}")

# # Also print current mouse position
# x, y = pyautogui.position()
# print(f"Current mouse at: {x}, {y}")


# #check Where AX is locate in Screen
# from pywinauto import Desktop

# window = Desktop(backend="uia").window(title_re=os.environ["AX_WINDOW_TITLE_RE"])
# rect = window.rectangle()
# print(f"AX Window position:")
# print(f"Left: {rect.left}")
# print(f"Top: {rect.top}")
# print(f"Right: {rect.right}")
# print(f"Bottom: {rect.bottom}")