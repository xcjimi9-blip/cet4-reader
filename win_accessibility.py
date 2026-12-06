"""Expose canvas control names to Windows assistive technology."""

import atexit
import ctypes
import logging
import sys
from ctypes import wintypes
from functools import lru_cache
from uuid import UUID


OBJID_CLIENT = -4
CHILDID_SELF = 0
EVENT_OBJECT_FOCUS = 0x8005
EVENT_OBJECT_NAMECHANGE = 0x800C
ROLE_SYSTEM_PUSHBUTTON = 0x2B


class Guid(ctypes.Structure):
    _fields_ = [("data1", ctypes.c_uint32), ("data2", ctypes.c_uint16), ("data3", ctypes.c_uint16),
                ("data4", ctypes.c_ubyte * 8)]


class VariantValue(ctypes.Union):
    _fields_ = [("integer", wintypes.LONG), ("record", ctypes.c_void_p * 2)]


class Variant(ctypes.Structure):
    _fields_ = [("kind", wintypes.WORD), ("reserved", wintypes.WORD * 3), ("value", VariantValue)]


ACC_NAME = Guid.from_buffer_copy(UUID("608d3df8-8128-4aa7-a428-f55e49267291").bytes_le)
ACC_ROLE = Guid.from_buffer_copy(UUID("cb905ff2-7bd1-4c05-b3c8-e6c241364d70").bytes_le)


class Accessibility:
    def __init__(self):
        ole32 = ctypes.OleDLL("ole32")
        initialized = False
        try:
            ole32.CoInitializeEx(None, 2)
            initialized = True
        except OSError as exc:
            if exc.winerror != -2147417850:  # This thread already has a COM apartment.
                raise
        clsid = Guid.from_buffer_copy(UUID("b5f8350b-0548-48b1-a6ee-88bd00b4a5e7").bytes_le)
        iid = Guid.from_buffer_copy(UUID("6e26e776-04f0-495d-80e4-3330352e3169").bytes_le)
        self.service = ctypes.c_void_p()
        try:
            ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(self.service))
        except OSError:
            if initialized:
                ole32.CoUninitialize()
            raise
        if initialized:
            atexit.register(ole32.CoUninitialize)
        atexit.register(self.method(2, wintypes.ULONG), self.service)
        # IAccPropServices vtable, including the three IUnknown methods.
        target = (wintypes.HWND, wintypes.DWORD, wintypes.DWORD)
        self.set_role = self.method(6, ctypes.HRESULT, *target, Guid, Variant)
        self.set_name = self.method(7, ctypes.HRESULT, *target, Guid, wintypes.LPCWSTR)
        self.clear = self.method(9, ctypes.HRESULT, *target, ctypes.POINTER(Guid), ctypes.c_int)
        self.notify = ctypes.windll.user32.NotifyWinEvent
        self.notify.argtypes = (wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG)
        self.notify.restype = None
        self.get_focus = ctypes.windll.user32.GetFocus
        self.get_focus.restype = wintypes.HWND
        self.set_focus = ctypes.windll.user32.SetFocus
        self.set_focus.argtypes = (wintypes.HWND,)
        self.set_focus.restype = wintypes.HWND

    def method(self, index, result, *args):
        vtable = ctypes.cast(self.service, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *args)(vtable[index])

    def name(self, hwnd, value, *, first=False):
        target = self.service, hwnd, OBJID_CLIENT, CHILDID_SELF
        if first:
            role = Variant(3, value=VariantValue(integer=ROLE_SYSTEM_PUSHBUTTON))  # VT_I4
            self.set_role(*target, ACC_ROLE, role)
        self.set_name(*target, ACC_NAME, value)
        self.notify(EVENT_OBJECT_NAMECHANGE, hwnd, OBJID_CLIENT, CHILDID_SELF)

    def drop(self, hwnd):
        self.clear(self.service, hwnd, OBJID_CLIENT, CHILDID_SELF, (Guid * 2)(ACC_NAME, ACC_ROLE), 2)

    def focus(self, hwnd):
        # Tk moves focus between its child widgets internally. Mirror that to
        # the child HWND so UI Automation reports the same focused control.
        previous = self.get_focus()
        if previous and previous != hwnd:
            self.set_focus(hwnd)
        self.notify(EVENT_OBJECT_FOCUS, hwnd, OBJID_CLIENT, CHILDID_SELF)

    def blur(self, hwnd, parent):
        if self.get_focus() == hwnd:
            self.set_focus(parent)


@lru_cache(maxsize=1)
def accessibility():
    if sys.platform == "win32":
        try:
            return Accessibility()
        except OSError:
            logging.getLogger(__name__).exception("无法初始化 Windows 辅助功能")
    return None
