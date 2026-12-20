"""Per-user, local Windows Credential Manager entry for the routing key."""
import ctypes as ct
from ctypes import wintypes as w

TARGET = 'KMZ Studio/GraphHopper'
GENERIC = 1
LOCAL_MACHINE = 2
NOT_FOUND = 1168


class Credential(ct.Structure):
    _fields_ = [
        ('Flags', w.DWORD), ('Type', w.DWORD), ('TargetName', w.LPWSTR),
        ('Comment', w.LPWSTR), ('LastWritten', w.FILETIME),
        ('CredentialBlobSize', w.DWORD), ('CredentialBlob', ct.c_void_p),
        ('Persist', w.DWORD), ('AttributeCount', w.DWORD),
        ('Attributes', ct.c_void_p), ('TargetAlias', w.LPWSTR), ('UserName', w.LPWSTR),
    ]


def _api():
    lib = ct.WinDLL('Advapi32.dll', use_last_error=True)
    lib.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ct.POINTER(ct.POINTER(Credential))]
    lib.CredWriteW.argtypes = [ct.POINTER(Credential), w.DWORD]
    lib.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
    lib.CredFree.argtypes = [ct.c_void_p]
    lib.CredFree.restype = None
    return lib


def load():
    lib = _api()
    ptr = ct.POINTER(Credential)()
    if not lib.CredReadW(TARGET, GENERIC, 0, ct.byref(ptr)):
        code = ct.get_last_error()
        if code == NOT_FOUND:
            return ''
        raise ct.WinError(code)
    try:
        entry = ptr.contents
        return ct.string_at(entry.CredentialBlob, entry.CredentialBlobSize).decode('utf-16-le')
    finally:
        lib.CredFree(ptr)


def save(key):
    lib = _api()
    buf = ct.create_string_buffer(key.encode('utf-16-le'))
    entry = Credential(Type=GENERIC, TargetName=TARGET, UserName='GraphHopper',
                       Persist=LOCAL_MACHINE, CredentialBlobSize=ct.sizeof(buf)-1,
                       CredentialBlob=ct.addressof(buf))
    try:
        if not lib.CredWriteW(ct.byref(entry), 0):
            raise ct.WinError(ct.get_last_error())
    finally:
        ct.memset(buf, 0, ct.sizeof(buf))


def forget():
    lib = _api()
    if not lib.CredDeleteW(TARGET, GENERIC, 0):
        code = ct.get_last_error()
        if code != NOT_FOUND:
            raise ct.WinError(code)
