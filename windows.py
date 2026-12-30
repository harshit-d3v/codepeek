"""Windows counterparts of the descriptor-relative file calls in adapter.py and retrieval.py.

A directory is an extended-length real path here instead of a descriptor.
"""

import ctypes as c
import msvcrt
import os
from ctypes import wintypes as w

kernel = c.WinDLL("kernel32", use_last_error=True)
kernel.GetFinalPathNameByHandleW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]
kernel.LocalFree.argtypes = [c.c_void_p]
security = c.WinDLL("advapi32")

# What mkdir(0o700) writes: only the system, administrators and the owner, nothing inherited.
PRIVATE = "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)"

# The reparse tag bit shared by symlinks, junctions and links made inside WSL.
LINK = 0x20000000


def private(folder):
    """Stand in for the mode check. A cloned or copied folder inherits its access list.

    The owner is not compared. Only an elevated administrator can open a folder that is private
    to somebody else.
    """
    if link(folder):
        return False
    raw, text = c.c_void_p(), w.LPWSTR()
    # 1 is a file object or revision, 4 selects the access list.
    error = security.GetNamedSecurityInfoW(
        c.c_wchar_p(str(folder)), 1, 4, None, None, None, None, c.byref(raw)
    )
    if error:
        raise c.WinError(error)
    security.ConvertSecurityDescriptorToStringSecurityDescriptorW(raw, 1, 4, c.byref(text), None)
    found = text.value
    kernel.LocalFree(text)
    kernel.LocalFree(raw)
    return found == PRIVATE


def real(root):
    """Resolve every link once. The prefix lifts the 260 character limit and reserved names."""
    path = os.path.realpath(root)
    if path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\UNC" + path[1:] if path.startswith("\\\\") else "\\\\?\\" + path


def link(path):
    return bool(os.lstat(path).st_reparse_tag & LINK)


def below(path, parts):
    """Refuse links before opening anything through them. A link can name a network share."""
    for part in parts:
        path = os.path.join(path, part)
        if link(path):
            raise OSError(f"path is redirected by a link: {part}")
    return path


def entry(folder, name):
    # shortcut: st_ctime is the creation time, so an edit that keeps size and mtime is missed
    # until index --rebuild. Read ChangeTime from the handle if that happens in practice.
    return os.lstat(os.path.join(folder, name))


def walk(root, onerror):
    """os.walk without following links. That one opens symlink targets and enters junctions."""
    stack = [root]
    while stack:
        base, dirs, files = stack.pop(), [], []
        try:
            with os.scandir(base) as entries:
                for e in entries:
                    # Comes with the listing, so a file that vanishes meanwhile does not stop a scan.
                    tag = e.stat(follow_symlinks=False).st_reparse_tag
                    # The range holds sockets, FIFOs and devices, which look like regular files.
                    if not (tag & LINK or 0x80000023 <= tag <= 0x80000026):
                        (dirs if e.is_dir(follow_symlinks=False) else files).append(e.name)
        except OSError as error:
            onerror(error)
        yield base, dirs, files, base
        stack += [os.path.join(base, d) for d in reversed(dirs)]


def open_file(folder, name):
    """Open, then ask the handle where it is, so a link swapped in meanwhile cannot redirect it."""
    path = below(folder, [name])
    fd = os.open(path, os.O_RDONLY | os.O_BINARY | os.O_NOINHERIT)
    buf = c.create_unicode_buffer(32768)
    size = kernel.GetFinalPathNameByHandleW(msvcrt.get_osfhandle(fd), buf, len(buf), 0)
    if not 0 < size < len(buf) or os.path.normcase(buf.value) != os.path.normcase(path):
        os.close(fd)
        raise OSError(f"path is redirected by a link: {name}")
    return fd
