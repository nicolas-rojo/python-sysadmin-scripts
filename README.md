# python-sysadmin-scripts

Python utilities for systems-administration tasks, written with a focus on the
cases where Python is a more natural fit than shell scripting: **structured
parsing, data aggregation, and robust standard-library tooling**.

This repo is the companion to
[**linux-sysadmin-toolkit**](https://github.com/nicolas-rojo/linux-sysadmin-toolkit)
(Bash). Together they reflect a simple working principle: *use the right tool
for the job.*

## When Bash, when Python?

Both are everyday sysadmin tools; the choice is about where each one stays
readable and reliable.

**Reach for Bash when** the task is mostly *gluing commands together*:
- pipelines of existing tools (`grep`, `awk`, `find`, `rsync`, `tar`, `systemctl`),
- file/permission shuffling, backups, quick one-liners,
- anything that's basically "run these commands in order, on this host".

**Reach for Python when** the task involves *data and logic*:
- parsing structured or semi-structured text (logs, CSV, JSON, config files),
- aggregating, counting, grouping, normalising (Bash text handling gets fragile
  fast — quoting, whitespace, subtle `awk` edge cases),
- non-trivial control flow and **explicit error handling** (distinguishing
  "file missing" from "permission denied" from "bad input"),
- producing machine-readable output (JSON) for dashboards or other tools,
- code you want to **unit-test** and maintain over time.

Rule of thumb: a 3-line pipeline belongs in Bash; once it grows nested loops,
counters and special-case handling, it's cheaper to maintain in Python.

## Contents

| Script | What it does |
|--------|--------------|
| [`log-parser/`](log-parser/) | Parses a server/application log and summarises event counts by level, the most frequent errors (similar messages grouped), and the time range covered. Text or JSON output. |
| [`service-healthcheck/`](service-healthcheck/) | Checks systemd service health, logs the outcome, and returns an exit code that reflects overall health — usable directly from cron or a monitoring hook. Text or JSON output. |

Each folder has its own README with the problem it solves, full usage, and real
example output.

## Design notes

These are written as small, production-minded tools rather than throwaway
scripts. Across the repo:

- **Type hints and docstrings** throughout.
- **Specific exception handling** — no bare `except:` and no silent
  `except: pass`; errors map to clear messages and meaningful exit codes.
- **Standard library only** (`argparse`, `logging`, `subprocess`,
  `dataclasses`, `re`, `collections`) — nothing to `pip install`.
- **Stable exit codes** (`0` ok / `1` problem found / `2` usage error) so the
  scripts compose well with cron, shell wrappers and monitoring.
- **Both human and machine output** (text report and `--json`).

## Requirements

- Python **3.9+**, standard library only.
- `service-healthcheck` additionally requires a Linux host running systemd.

## Quick start

```bash
git clone https://github.com/nicolas-rojo/python-sysadmin-scripts.git
cd python-sysadmin-scripts

# Try the log parser on the bundled sample
python3 log-parser/parse_logs.py log-parser/sample.log --top 5

# Check some services (on a systemd host)
python3 service-healthcheck/healthcheck.py sshd --json
```
