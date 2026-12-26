"""One TLS policy for owned connectors. Importing this module performs no IO.

Settings (including dotenv) are resolved lazily, only when a connector is built.
Certificate paths are operator configuration, never caller-authorized URL data.
No certificate contents are read here. File replacement/ACLs remain an external
deployment responsibility; a path check is not a certificate attestation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from app.core.db_preconnect import PreconnectSafetyError
from app.core.db_diagnostics import secret_free_errors

TLS_RANK = {"disable": 0, "allow": 0, "prefer": 0, "require": 1,
            "verify-ca": 2, "verify-full": 3}
CERT_KEYS = ("sslrootcert", "sslcert", "sslkey", "sslcrl", "sslcrldir")


def _refuse() -> None:
    raise PreconnectSafetyError("Database TLS policy is missing, conflicting or untrusted.") from None


@dataclass(frozen=True, repr=False)
class TLSPolicy:
    mode: str
    certificates: tuple[tuple[str, str], ...] = field(repr=False)

    def __repr__(self) -> str:
        return "TLSPolicy(<configured>)"

    def merge(self, options: Mapping[str, object], *, minimum: str = "prefer") -> dict:
        if minimum not in TLS_RANK or TLS_RANK[self.mode] < TLS_RANK[minimum]:
            _refuse()
        result = dict(options)
        trusted = dict(self.certificates)
        if "sslmode" in result and result["sslmode"] != self.mode:
            _refuse()
        for key in CERT_KEYS:
            if key in result and result[key] != trusted.get(key):
                _refuse()
        result.update(trusted)
        result["sslmode"] = self.mode
        # Empty fields record absent operator configuration, not proof that
        # libpq ignores its default files. Operational workers remain blocked
        # pending HOME/config-file isolation (F06).
        for key in CERT_KEYS:
            result.setdefault(key, "")
        return result


@secret_free_errors(PreconnectSafetyError)
def resolve_trusted_tls_policy() -> TLSPolicy:
    from app.core.config import settings

    # Pydantic Settings already applies process environment > dotenv > defaults.
    # A connector takes one immutable snapshot, shared by all its acquisitions.
    mode = settings.mip_db_sslmode
    if not isinstance(mode, str) or mode not in TLS_RANK:
        _refuse()  # No implicit prefer/disable fallback for protected PostgreSQL.
    if settings.mip_db_require_tls and TLS_RANK[mode] < 1:
        _refuse()
    paths = []
    for key in CERT_KEYS:
        value = getattr(settings, "mip_db_" + key, None)
        if value is None:
            continue
        if not isinstance(value, str) or not value or len(value) > 4096 or any(c in value for c in "\x00\r\n"):
            _refuse()
        path = Path(value)
        try:
            valid = path.is_absolute() and not path.is_symlink()
            valid = valid and (path.is_dir() if key == "sslcrldir" else path.is_file())
        except OSError:
            _refuse()
        if not valid:
            _refuse()
        paths.append((key, value))
    values = dict(paths)
    if bool(values.get("sslcert")) != bool(values.get("sslkey")):
        _refuse()
    if TLS_RANK[mode] >= 2 and not values.get("sslrootcert"):
        _refuse()
    return TLSPolicy(mode, tuple(paths))
