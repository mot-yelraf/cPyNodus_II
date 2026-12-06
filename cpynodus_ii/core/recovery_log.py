"""Persist bounded recovery diagnostics for post-mortem review.

``append_recovery_event`` writes to ``/_recovery.log`` by default, shares the
reboot-log size cap, and returns failure instead of raising when the
CircuitPython filesystem is unavailable or read-only.
"""

from cpynodus_ii.core.reboot_log import REBOOT_LOG_MAX_BYTES, append_recovery_event

RECOVERY_LOG_MAX_BYTES = REBOOT_LOG_MAX_BYTES
__all__ = (
    "RECOVERY_LOG_MAX_BYTES",
    "append_recovery_event",
    "compact_log_field",
    "mqtt_failure_detail",
    "mqtt_phase_detail",
)


def compact_log_field(value):
    """Bound a single token while retaining the adapter prefix and trailing cause."""
    value = value or "none"
    try:
        if len(value) > 96:
            value = value[:29] + "..." + value[-64:]
        return (
            value.replace(" ", "_")
            .replace("\r", "_")
            .replace("\n", "_")
            .replace("\t", "_")
        )
    except MemoryError:
        return "unavailable"


def mqtt_failure_detail(
    fs_writable,
    transport,
    attempt,
    result=None,
    close_result=None,
    *,
    operation="",
    error="",
):
    """Describe the failed operation independently of subsequent socket cleanup."""
    if fs_writable is not True:
        return ""
    try:
        errors = getattr(result, "errors", ())
        primary = error or (errors[0] if errors else "")
        if not primary:
            primary = getattr(transport, "last_disconnect_reason", "")
        first = getattr(transport, "first_recovery_error", "")
        if primary in ("mqtt_close_requested", "mqtt_disconnect_requested"):
            primary = first
        operation = getattr(result, "operation", "") or operation
        if not operation and result is not None:
            operation = "connect"
        if not operation:
            if primary.startswith("mqtt_tcp_preflight_"):
                operation = "tcp_preflight"
            elif primary.startswith("mqtt_connect_probe_"):
                operation = "connect_probe"
            elif primary.startswith("mqtt_connect_failed:"):
                operation = "connect"
            else:
                operation = "unknown"
        primary = compact_log_field(primary)
        if not first and primary != "none" and transport is not None:
            transport.first_recovery_error = primary
        elapsed = getattr(result, "elapsed_ms", -1)
        if elapsed < 0 and result is not None and operation == "connect":
            elapsed = getattr(transport, "recovery_connect_ms", -1)
        close_errors = getattr(close_result, "errors", ())
        if not close_errors and len(errors) > 1 and operation == "connect":
            close_errors = errors[1:]
        close = "ok" if close_result is not None else "unobserved"
        if close_errors:
            close = close_errors[0]
            for item in close_errors:
                if (
                    "socket not managed" in item.lower()
                    or "out of sockets" in item.lower()
                ):
                    close = item
                    break
        detail = (
            "op={} topic={} elapsed_ms={} error={} close={} attempt={} gen={}"
        ).format(
            compact_log_field(operation or "unknown"),
            compact_log_field(getattr(result, "topic", "")),
            elapsed,
            primary,
            compact_log_field(close),
            attempt,
            getattr(transport, "connection_generation", 0),
        )
        if first and first != primary:
            detail += " first_error={}".format(first)
        return detail
    except Exception:
        return ""


def mqtt_phase_detail(transport, detail):
    """Keep the first observed disconnect when the runtime enters MQTT recovery."""
    error = transport.last_disconnect_reason
    if error and error not in ("mqtt_close_requested", "mqtt_disconnect_requested"):
        try:
            error = compact_log_field(error)
            if not transport.first_recovery_error:
                transport.first_recovery_error = error
            return detail + " error=" + error
        except MemoryError:
            pass
    return detail
