"""Fail-closed policy for Joushen's offline campaign benchmark.

This is deliberately not an application-wide sandbox or a provider wrapper.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys


class PolicyError(RuntimeError):
    """The requested operation is outside the zero-cost trust boundary."""


OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_DATASETS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "OMNIVOICE_ANALYTICS_DISABLED": "1",
}
MODEL_FILES = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
NETWORK_EVENTS = frozenset({
    "socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo",
    "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo",
    "socket.gethostbyname_ex",
})


def authorize(*, operation: str, route: str, fallback: bool = False,
              commercial_release: bool = False) -> None:
    if operation != "asr_benchmark" or route != "local_ct2":
        raise PolicyError("Only local CT2 ASR benchmarking is enabled")
    if fallback or commercial_release:
        raise PolicyError("Paid fallback and commercial release are prohibited")


def local_path(value: str | Path, *, directory: bool) -> Path:
    raw = str(value)
    if "://" in raw or raw.startswith(("//", "\\\\")):
        raise PolicyError("Network paths are prohibited")
    path = Path(value).expanduser()
    if path.is_symlink():
        raise PolicyError("Symlink inputs are prohibited")
    try:
        path = path.resolve(strict=True)
    except OSError as exc:
        raise PolicyError("Required local path does not exist") from exc
    if (directory and not path.is_dir()) or (not directory and not path.is_file()):
        raise PolicyError("Invalid local path type")
    return path


def validate_model(value: str | Path) -> Path:
    directory = local_path(value, directory=True)
    for name in MODEL_FILES:
        file = local_path(directory / name, directory=False)
        if file.parent != directory or file.stat().st_size == 0:
            raise PolicyError(f"Missing or invalid local model component: {name}")
    return directory


def deny_network(event: str, _args: tuple[object, ...]) -> None:
    if event in NETWORK_EVENTS:
        raise PolicyError("Python network access is prohibited in Zero-Cost Mode")


def enable_offline() -> None:
    # Override conflicting ambient values before importing any model client.
    os.environ.update(OFFLINE_ENV)
    sys.addaudithook(deny_network)
