#!/usr/bin/env python3
"""Check the health of one or more systemd services and report the result.

For each requested unit the script queries systemd (via ``systemctl show``)
for its load/active/sub state and unit-file state, decides whether the unit is
healthy, logs the outcome, and prints a report. The process exit code reflects
overall health so the script is usable directly from cron or a monitoring hook:

  * exit 0  -> every checked service is healthy
  * exit 1  -> at least one service is unhealthy
  * exit 2  -> a usage/environment error (e.g. systemctl unavailable)

Why ``systemctl show`` rather than ``is-active``? ``show`` returns a stable
key=value block, always exits 0, and exposes load/active/sub state in one call,
which avoids brittle parsing and multiple subprocess round-trips per unit.

Usage examples::

    python3 healthcheck.py sshd nfs-server slurmd
    python3 healthcheck.py --config services.txt --log-file /var/log/healthcheck.log
    python3 healthcheck.py sshd --json
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger("healthcheck")

_PROPERTIES = ("LoadState", "ActiveState", "SubState", "UnitFileState", "Result")

_HEALTHY_LOAD_STATE = "loaded"
_HEALTHY_ACTIVE_STATE = "active"


@dataclass
class ServiceStatus:
    """Health snapshot of a single systemd unit."""

    name: str
    load_state: str
    active_state: str
    sub_state: str
    unit_file_state: str
    result: str

    @property
    def healthy(self) -> bool:
        """True when the unit is loaded and active."""
        return (
            self.load_state == _HEALTHY_LOAD_STATE
            and self.active_state == _HEALTHY_ACTIVE_STATE
        )

    @property
    def enabled(self) -> bool:
        """True when the unit is enabled to start at boot."""
        return self.unit_file_state == "enabled"

    def to_dict(self) -> dict[str, object]:
        """JSON-serialisable representation."""
        return {
            "name": self.name,
            "healthy": self.healthy,
            "load_state": self.load_state,
            "active_state": self.active_state,
            "sub_state": self.sub_state,
            "unit_file_state": self.unit_file_state,
            "result": self.result,
        }


class SystemctlError(RuntimeError):
    """Raised when systemctl is unavailable or cannot be executed."""


def ensure_systemctl(executable: str = "systemctl") -> str:
    """Return the absolute path to *executable* or raise :class:`SystemctlError`.

    Resolved up front so that a missing systemd produces one clear error rather
    than a confusing failure for every individual service.
    """
    path = shutil.which(executable)
    if path is None:
        raise SystemctlError(
            f"'{executable}' not found on PATH; this script requires systemd"
        )
    return path


def query_service(name: str, systemctl: str, timeout: float = 10.0) -> ServiceStatus:
    """Query a single unit and return its :class:`ServiceStatus`.

    Raises:
        SystemctlError: if systemctl cannot be run or times out.
    """
    cmd = [
        systemctl,
        "show",
        name,
        "--no-pager",
        f"--property={','.join(_PROPERTIES)}",
    ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SystemctlError(f"systemctl timed out querying '{name}'") from exc
    except OSError as exc:
        raise SystemctlError(f"failed to run systemctl for '{name}': {exc}") from exc

    props = _parse_show_output(completed.stdout)
    return ServiceStatus(
        name=name,
        load_state=props.get("LoadState", "unknown"),
        active_state=props.get("ActiveState", "unknown"),
        sub_state=props.get("SubState", "unknown"),
        unit_file_state=props.get("UnitFileState", "unknown"),
        result=props.get("Result", "unknown"),
    )


def _parse_show_output(stdout: str) -> dict[str, str]:
    """Parse ``systemctl show`` KEY=VALUE lines into a dict."""
    props: dict[str, str] = {}
    for line in stdout.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            props[key.strip()] = value.strip()
    return props


def load_service_names(config: Path) -> list[str]:
    """Read service names from *config*, one per line.

    Blank lines and lines starting with ``#`` are ignored, so the file doubles
    as documentation of which units a host is expected to run.

    Raises:
        FileNotFoundError / PermissionError: propagated to the caller for a
        precise top-level error message.
    """
    names: list[str] = []
    for raw_line in config.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#"):
            names.append(line)
    return names


def configure_logging(log_file: Optional[Path], verbose: bool) -> None:
    """Set up logging to stderr and, optionally, to *log_file*."""
    level = logging.DEBUG if verbose else logging.INFO
    logger.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(fmt)
    logger.addHandler(stream_handler)

    if log_file is not None:
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)


def format_text_report(statuses: list[ServiceStatus]) -> str:
    """Render an aligned, human-readable status table."""
    if not statuses:
        return "No services checked."

    name_width = max(len(s.name) for s in statuses) + 1
    name_width = max(name_width, len("SERVICE"))
    lines = [f"{'SERVICE':<{name_width}}  {'STATUS':<7}  {'ACTIVE/SUB':<16}  BOOT"]
    for status in statuses:
        mark = "OK" if status.healthy else "FAIL"
        active = f"{status.active_state}/{status.sub_state}"
        boot = status.unit_file_state
        lines.append(
            f"{status.name:<{name_width}}  {mark:<7}  {active:<16}  {boot}"
        )
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    """Construct the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description="Check systemd service health and report/log the result.",
    )
    parser.add_argument(
        "services", nargs="*", help="unit names to check (e.g. sshd nfs-server)"
    )
    parser.add_argument(
        "-c", "--config", type=Path,
        help="file listing one unit name per line (# comments allowed)",
    )
    parser.add_argument(
        "--log-file", type=Path,
        help="append a timestamped record of the run to this file",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="emit the report as JSON instead of a text table",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="enable debug logging"
    )
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entry point. Returns a process exit code."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    service_names = list(args.services)
    if args.config is not None:
        try:
            service_names.extend(load_service_names(args.config))
        except FileNotFoundError:
            print(f"error: config file not found: {args.config}", file=sys.stderr)
            return 2
        except PermissionError:
            print(f"error: permission denied reading: {args.config}", file=sys.stderr)
            return 2

    service_names = list(dict.fromkeys(service_names))
    if not service_names:
        parser.error("no services given; pass unit names or use --config")

    try:
        configure_logging(args.log_file, args.verbose)
    except OSError as exc:
        print(f"error: cannot open log file {args.log_file}: {exc}", file=sys.stderr)
        return 2

    try:
        systemctl = ensure_systemctl()
    except SystemctlError as exc:
        logger.error("%s", exc)
        return 2

    statuses: list[ServiceStatus] = []
    for name in service_names:
        try:
            status = query_service(name, systemctl)
        except SystemctlError as exc:
            logger.error("%s", exc)
            return 2

        statuses.append(status)
        if status.healthy:
            logger.info("%s OK (%s/%s)", name, status.active_state, status.sub_state)
        else:
            logger.warning(
                "%s UNHEALTHY (load=%s active=%s sub=%s result=%s)",
                name, status.load_state, status.active_state,
                status.sub_state, status.result,
            )

    if args.json:
        payload = {
            "all_healthy": all(s.healthy for s in statuses),
            "services": [s.to_dict() for s in statuses],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(format_text_report(statuses))

    return 0 if all(s.healthy for s in statuses) else 1


if __name__ == "__main__":
    raise SystemExit(main())
