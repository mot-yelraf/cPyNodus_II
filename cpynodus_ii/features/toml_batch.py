"""Stream a batch of scalar updates into an existing TOML file.

AP bootstrap and MQTT onboarding share this writer so each affected file is
scanned once, without loading a TOML document or calling per-line helpers.
"""

import os

from cpynodus_ii.core.filesystem import commit_file


def write_toml_batch(path, targets):
    """Stream and commit a TOML replacement, consuming the formatted targets."""
    # Keep the scan in this frame for callers on the Pico pystack.
    tmp_path = "{}.tmp".format(path)
    try:
        with open(path, "r") as source, open(tmp_path, "w") as target:
            section = ""
            pending = {}
            last_had_ending = True
            while True:
                line = source.readline()
                body = line.split("#", 1)[0].strip()
                if not line or (body.startswith("[") and body.endswith("]")):
                    if section and not last_had_ending:
                        target.write("\n")
                    for key, value in pending.items():
                        target.write("{} = {}\n".format(key, value))
                    if not line:
                        break
                    section = body[1:-1].strip()
                    pending = targets.pop(section, {})
                elif "=" in body and pending:
                    key = body.split("=", 1)[0].strip().upper()
                    value = pending.pop(key, None)
                    if value is not None:
                        ending = ""
                        if line.endswith("\r\n"):
                            ending = "\r\n"
                        elif line.endswith("\n"):
                            ending = "\n"
                        line = "{} = {}{}".format(key, value, ending)
                target.write(line)
                last_had_ending = line.endswith("\n")

            for section, pending in targets.items():
                target.write("\n[{}]\n".format(section))
                for key, value in pending.items():
                    target.write("{} = {}\n".format(key, value))
            try:
                target.flush()
            except AttributeError:
                pass

        if _path_size(tmp_path) <= 0:
            _remove_tmp(tmp_path)
            return "toml_write_empty_tmp"
        commit_file(path, tmp_path, "{}.bak".format(path))
    except OSError as exc:
        _remove_tmp(tmp_path)
        return _persistence_error(exc)
    return ""


def format_toml_scalar(value):
    """Render a scalar for the streaming batch writer."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        text = repr(float(value))
        if "." not in text and "e" not in text.lower():
            text += ".0"
        return text
    text = str(value or "")
    return '"{}"'.format(text.replace("\\", "\\\\").replace('"', '\\"'))


def _path_size(path):
    try:
        return os.stat(str(path or ""))[6]
    except OSError:
        return 0


def _remove_tmp(path):
    try:
        os.remove(str(path or ""))
    except OSError:
        pass


def _persistence_error(exc):
    text = str(exc or "").lower()
    if "read-only" in text or "errno 30" in text:
        return "read_only_filesystem"
    if "no space" in text or "errno 28" in text:
        return "no_space_left"
    return "persistence_failed"
