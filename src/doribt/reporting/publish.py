"""用操作系统提供的原子重命名发布目录，目标已存在时拒绝覆盖。"""

import ctypes
import os
import sys
from pathlib import Path


def publish(source: Path, destination: Path) -> None:
    """在同一父目录中重命名。Windows 与 Linux 均拒绝覆盖文件、目录或符号链接。"""
    if source.parent != destination.parent:
        raise ValueError("atomic publication requires sibling directories")
    if os.name == "nt":
        os.rename(source, destination)
        return
    if sys.platform != "linux":
        raise OSError("atomic no-replace export is supported on Windows and Linux")
    library = ctypes.CDLL(None, use_errno=True)
    try:
        rename = library.renameat2
    except AttributeError as error:
        raise OSError("this Linux runtime lacks atomic no-replace renameat2") from error
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    # 使用 AT_FDCWD 和 RENAME_NOREPLACE，禁止退回可能覆盖目标的 POSIX rename。
    if rename(-100, os.fsencode(source), -100, os.fsencode(destination), 1) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(destination))
