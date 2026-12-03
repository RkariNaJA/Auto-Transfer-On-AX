# [SCREEN CHECK] Is the Windows screen usable for the bot?
#
# The bot clicks and types into the real AX window, so it needs a logged-in,
# UNLOCKED Windows session with a real screen. Code can't log in or unlock
# Windows (that is auto-logon / no screen lock on the server). These checks
# only FIND the problem, so the run stops with a Telegram alert instead of
# clicking into nothing.
#
#   find_problems()  → list of what is wrong with the screen ([] = all OK)
#   ensure_ready()   → mid-run check: stops the run (ScreenNotReady) if the
#                      screen went bad, e.g. Windows locked it
#   keep_awake()     → no sleep / display-off while this run is busy
#
# Import this AFTER ax_steps (main.py does): pywinauto sets the DPI mode on
# import, and the screen size / scaling are only real pixels after that.
import ctypes
from ctypes import wintypes

from config import SCREEN_SIZE, SCREEN_SCALE

# Own WinDLL copies: the argtypes / restype set here don't touch the shared
# ctypes.windll functions that pywinauto / pyautogui use.
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_wtsapi32 = ctypes.WinDLL("wtsapi32", use_last_error=True)

_user32.GetProcessWindowStation.restype = wintypes.HANDLE
_user32.GetUserObjectInformationW.argtypes = [
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD)]
_user32.OpenInputDesktop.restype = wintypes.HANDLE
_user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_user32.SwitchDesktop.argtypes = [wintypes.HANDLE]
_user32.CloseDesktop.argtypes = [wintypes.HANDLE]
_wtsapi32.WTSQuerySessionInformationW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.c_int,
    ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
_wtsapi32.WTSFreeMemory.argtypes = [ctypes.c_void_p]
_kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
_kernel32.SetThreadExecutionState.restype = wintypes.DWORD

UOI_NAME = 2
DESKTOP_SWITCHDESKTOP = 0x0100
WTS_CURRENT_SESSION = 0xFFFFFFFF
WTS_CONNECT_STATE = 8
WTS_STATES = {0: "Active", 1: "Connected", 2: "ConnectQuery", 3: "Shadow",
              4: "Disconnected", 5: "Idle", 6: "Listen", 7: "Reset",
              8: "Down", 9: "Init"}


class ScreenNotReady(RuntimeError):
    """[SCREEN CHECK] Raised mid-run when the screen can't be used any more."""


def _window_station():
    """[SCREEN CHECK] Name of this process's window station. "WinSta0" = the
    real, visible one; "Service-0x0-…" = Task Scheduler's hidden one."""
    buf = ctypes.create_unicode_buffer(256)
    needed = wintypes.DWORD()
    if not _user32.GetUserObjectInformationW(_user32.GetProcessWindowStation(), UOI_NAME,
                                             buf, ctypes.sizeof(buf), ctypes.byref(needed)):
        return ""
    return buf.value


def _session_state():
    """[SCREEN CHECK] State of this Windows session: "Active" = someone (or
    auto-logon) is on it with a screen; "Disconnected" = closed RDP window.
    None if Windows doesn't say."""
    buf = ctypes.c_void_p()
    size = wintypes.DWORD()
    if not _wtsapi32.WTSQuerySessionInformationW(None, WTS_CURRENT_SESSION, WTS_CONNECT_STATE,
                                                 ctypes.byref(buf), ctypes.byref(size)):
        return None
    try:
        state = ctypes.cast(buf, ctypes.POINTER(ctypes.c_int)).contents.value
    finally:
        _wtsapi32.WTSFreeMemory(buf)
    return WTS_STATES.get(state, str(state))


def _screen_locked():
    """[SCREEN CHECK] True when Windows is locked (or the screen saver is on).
    Then the input desktop is the lock screen, which this script may not
    open / switch to."""
    desk = _user32.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
    if not desk:
        return True
    try:
        return not _user32.SwitchDesktop(desk)
    finally:
        _user32.CloseDesktop(desk)


def _screen_size():
    """[SCREEN CHECK] Main screen size in pixels, e.g. "1920x1080"."""
    return f"{_user32.GetSystemMetrics(0)}x{_user32.GetSystemMetrics(1)}"


def _screen_scale():
    """[SCREEN CHECK] Display scaling in %, e.g. 100 or 125. None on Windows
    versions without GetDpiForSystem."""
    try:
        return round(_user32.GetDpiForSystem() * 100 / 96)
    except AttributeError:
        return None


def find_problems():
    """[SCREEN CHECK] Everything that would make the clicks miss. Returns a
    list of plain-text problems; [] = the screen is OK."""
    station = _window_station()
    if station and station.lower() != "winsta0":
        # Nothing else can be checked on a hidden window station
        return [f"no visible desktop (window station {station}) - in Task Scheduler "
                "use 'Run only when user is logged on'"]
    state = _session_state()
    if state and state != "Active":
        return [f"Windows session is {state} (closed Remote Desktop window?) - "
                "the bot needs the console session, see docs/DEVELOPER-GUIDE.md"]

    problems = []
    if _screen_locked():
        problems.append("screen is locked (or the screen saver is on) - turn off "
                        "the screen lock for the bot account")
    if SCREEN_SIZE and _screen_size() != SCREEN_SIZE:
        problems.append(f"screen is {_screen_size()}, expected {SCREEN_SIZE} "
                        "(SCREEN_SIZE in .env)")
    scale = _screen_scale()
    if SCREEN_SCALE and scale is not None and scale != SCREEN_SCALE:
        problems.append(f"display scaling is {scale} %, expected {SCREEN_SCALE} % "
                        "(SCREEN_SCALE in .env)")
    return problems


def ensure_ready():
    """[SCREEN CHECK] Mid-run check, before each record: if the screen went
    bad (e.g. Windows locked it), stop the run rather than type into nothing.
    The crash handler (notify.on_crash) sends the Telegram message and closes AX."""
    problems = find_problems()
    if problems:
        raise ScreenNotReady("; ".join(problems))


def keep_awake():
    """[SCREEN CHECK] Keep Windows from sleeping or turning the display off
    while this run is busy (ends by itself when the script ends). Does NOT
    stop a screen-saver lock: turn that off for the bot account."""
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED = 0x80000000, 0x1, 0x2
    _kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)


def describe():
    """[SCREEN CHECK] One line for the run log: what the script sees."""
    return (f"Screen: {_screen_size()}, scaling {_screen_scale()} %, "
            f"session {_session_state()}, window station {_window_station() or '?'}")
