"""Persist bounded diagnostics for firmware failures and recovery decisions.

Both diagnostic logs share a boot identifier, a monotonic clock and the same
size-bounded writer. Fatal records also retain the original exception traceback.
"""

import os
import sys
import time

from cpynodus_ii.core.filesystem import commit_file, readable_path

REBOOT_LOG_MAX_BYTES = 10 * 1024
_LOG_START = time.monotonic()
_boot_id = None


def _stat_size(stat_result):
    if hasattr(stat_result, "st_size"):
        return int(getattr(stat_result, "st_size", 0) or 0)
    try:
        return int(stat_result[6] or 0)
    except Exception:
        return 0


def _trim_reboot_log(path, *, max_bytes=REBOOT_LOG_MAX_BYTES):
    """Keep only the newest log content when the reboot log grows too large."""
    try:
        stat_result = os.stat(path)
    except OSError:
        return False
    if _stat_size(stat_result) <= int(max_bytes or 0):
        return True
    max_bytes = max(0, int(max_bytes or 0))
    tmp_path = "{}.tmp".format(path)
    try:
        with open(path, "rb") as handle:
            handle.seek(max(0, _stat_size(stat_result) - max_bytes))
            trimmed = handle.read(max_bytes)
        marker_index = trimmed.find(b"=== ")
        if marker_index > 0:
            trimmed = trimmed[marker_index:]
        else:
            # A tail starting inside a UTF-8 character must remain readable.
            while trimmed and trimmed[0] & 0xC0 == 0x80:
                trimmed = trimmed[1:]
        with open(tmp_path, "wb") as handle:
            handle.write(trimmed)
        commit_file(path, tmp_path, "{}.bak".format(path))
    except Exception:
        return False
    return True


def _datetime_stamp():
    try:
        current = time.localtime()
        if int(current[0]) < 2023:
            return "unknown"
        return "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(
            int(current[0]),
            int(current[1]),
            int(current[2]),
            int(current[3]),
            int(current[4]),
            int(current[5]),
        )
    except Exception:
        return "unknown"


def _firmware_version():
    try:
        from cpynodus_ii import __version__

        return str(__version__ or "unknown")
    except Exception:
        return "unknown"


def _configured_device_id():
    for path, key in (
        ("sensor_i2c.toml", "SENSOR_ID"),
        ("sensor_soil.toml", "SENSOR_ID"),
        ("switch.toml", "DEVICE_ID"),
        ("settings.toml", "HOSTNAME"),
    ):
        value = _read_toml_scalar(path, key)
        if value:
            return value
    return "unknown"


def _read_toml_scalar(path, key):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw_line in handle:
                line = str(raw_line or "").strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, value = line.split("=", 1)
                if name.strip() != key:
                    continue
                return _clean_header_value(value)
    except Exception:
        pass
    return ""


def _clean_header_value(value):
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        text = text[1:-1]
    text = text.replace("|", "_").replace("\n", " ").replace("\r", " ").strip()
    return text or "unknown"


def _entry_header(header, device_id=None):
    return "{} | ts={} | version={} | device={}".format(
        str(header or "fatal traceback"),
        _datetime_stamp(),
        _firmware_version(),
        _clean_header_value(device_id) if device_id else _configured_device_id(),
    )


def _boot_stamp():
    global _boot_id
    if _boot_id is None:
        try:
            _boot_id = "{:02x}{:02x}{:02x}{:02x}".format(*os.urandom(4))
        except Exception:
            _boot_id = "unknown"
    return "boot={} uptime_s={}".format(_boot_id, int(time.monotonic() - _LOG_START))


def _open_log_for_append(path):
    """Restore the retained file after interrupted rotation, then open it."""
    retained = readable_path(path)
    if retained != path:
        try:
            os.remove(path)
        except OSError as exc:
            if exc.args[0] != 2:
                raise
        os.rename(retained, path)
    return open(path, "a", encoding="utf-8")


def append_reboot_traceback(
    exc,
    *,
    path="/_reboot.log",
    header="fatal traceback",
    device_id=None,
    max_bytes=REBOOT_LOG_MAX_BYTES,
):
    """Append the original fatal exception and its traceback."""
    try:
        with _open_log_for_append(path) as handle:
            handle.write("=== {} ===\n".format(_entry_header(header, device_id)))
            handle.write(_boot_stamp() + "\n")
            print_exception = getattr(sys, "print_exception", None)
            if callable(print_exception):
                print_exception(exc, handle)
            else:
                import traceback

                traceback.print_exception(
                    type(exc), exc, exc.__traceback__, file=handle
                )
            handle.write("\n")
        _trim_reboot_log(path, max_bytes=max_bytes)
        return True
    except Exception:
        return False


def append_recovery_event(
    event,
    detail="",
    *,
    reboot_kind="",
    path=None,
    device_id=None,
    max_bytes=REBOOT_LOG_MAX_BYTES,
    fs_writable=True,
):
    """Write a recovery event or planned reboot directly from the decision frame."""
    if fs_writable is not True:
        return False
    try:
        if reboot_kind:
            header = "recovery {} reboot: {}".format(reboot_kind, event or "unknown")
            path = path or "/_reboot.log"
        else:
            header = "recovery event: {}".format(event or "unknown")
            path = path or "/_recovery.log"
        with _open_log_for_append(path) as handle:
            handle.write("=== {} ===\n".format(_entry_header(header, device_id)))
            handle.write(_boot_stamp())
            if detail:
                handle.write(" ")
                handle.write(detail)
            handle.write("\n\n")
        _trim_reboot_log(path, max_bytes=max_bytes)
        return True
    except Exception:
        return False
