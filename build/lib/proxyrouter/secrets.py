"""Secret resolution and masking.

Phase 0: the old script printed the tunnel password in its "Executing:" line
and passed it straight to ``neoreg.py -k``. Here we (a) let a manifest keep the
key out of git by referencing an environment variable, and (b) mask any known
secret before anything is printed or logged.
"""

from __future__ import annotations

import os


class SecretError(Exception):
    pass


def resolve_secret(value: str | None) -> str | None:
    """Resolve a manifest secret.

    ``"env:NAME"`` reads ``$NAME`` (so the real key never lives in the manifest
    or in git). Any other string is treated as a literal value.
    """
    if value is None:
        return None
    if value.startswith("env:"):
        name = value[len("env:"):]
        resolved = os.environ.get(name)
        if not resolved:
            raise SecretError(
                f"Manifest references env:{name} but ${name} is not set."
            )
        return resolved
    return value


def mask(text: str, secret: str | None) -> str:
    """Replace ``secret`` with a redaction marker everywhere in ``text``.

    Used before printing a command line or echoing anything that may have been
    built from the key, so the key never reaches the terminal or a log file.
    """
    if not secret:
        return text
    return text.replace(secret, "***")


def masked_command(command: list[str], secret: str | None) -> str:
    return mask(" ".join(command), secret)
