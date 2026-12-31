"""Read-only identity and security pins for already held directory ancestors."""
import ctypes
from ctypes import wintypes
import hashlib
import ntpath


def chain_names(path):
    names = []
    while True:
        names.append(path)
        parent = ntpath.dirname(path)
        if parent == path:
            return tuple(reversed(names))
        path = parent


def ancestor_security(api, handle):
    """Hash the actual owner, group and DACL, including explicit ACEs."""
    dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
    error = api.adv.GetSecurityInfo(handle, 1, 7, None, None, ctypes.byref(dacl), None,
                                    ctypes.byref(descriptor))
    if error:
        raise OSError(error, "ancestor security unavailable")
    try:
        if not descriptor.value or not dacl.value:
            raise ValueError("ancestor_dacl_unavailable")
        text, length = ctypes.c_void_p(), wintypes.DWORD()
        if not api.adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                descriptor, 1, 7, ctypes.byref(text), ctypes.byref(length)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            value = ctypes.wstring_at(text.value)
        finally:
            api.k.LocalFree(text)
        if not value or any(part not in value for part in ("O:", "G:", "D:")):
            raise ValueError("ancestor_security_unavailable")
        return hashlib.sha256(value.encode("utf-8")).hexdigest()
    finally:
        if descriptor.value:
            api.k.LocalFree(descriptor)


def ancestor_identity(api, handle):
    return (*api.ancestor_identity(handle), ancestor_security(api, handle))
