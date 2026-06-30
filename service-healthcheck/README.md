# service-healthcheck

Check the health of one or more **systemd** services, log the outcome, and
return an exit code that reflects overall health — so it drops straight into
cron, a monitoring hook, or a node prologue/epilogue script.

## Problem it solves

On a multi-node system you need to know, quickly and scriptably, whether the
units a host is *supposed* to run are actually up: `sshd`, `slurmd`,
`nfs-client.target`, `node_exporter`, `chronyd`, and so on. Running
`systemctl status` by hand per node doesn't scale and isn't machine-readable.

This script:

- Queries each unit with a **single** `systemctl show` call (stable
  `key=value` output, no fragile status-text scraping).
- Decides health from `LoadState` + `ActiveState` and reports `SubState`,
  unit-file (boot) state and last `Result` for context.
- Writes a timestamped record to a **log file** (audit trail for cron runs).
- Exits **non-zero if anything is unhealthy**, so a monitoring system or
  wrapper script can react without parsing stdout.

The service list can come from the command line or from a config file, letting
that file double as documentation of a host's expected services.

## Usage

```bash
# Check services passed on the command line
python3 healthcheck.py sshd slurmd nfs-client.target

# Read the expected service list from a file, and keep an audit log
python3 healthcheck.py --config services.txt --log-file /var/log/healthcheck.log

# Machine-readable output (e.g. for a dashboard or alert pipeline)
python3 healthcheck.py sshd slurmd --json
```

A config file is one unit per line; blank lines and `#` comments are ignored
(see [`services.txt`](services.txt)):

```
# Services expected on a ClusterUY-style compute/login node.
sshd
slurmd
nfs-client.target
node_exporter
chronyd
```

**Requirements:** Python 3.9+ and a Linux host running systemd
(`systemctl` on `PATH`). If systemd is absent the script fails fast with a
clear message and exit code `2`.

## Example output

Text table (one healthy node, one failed unit):

```
$ python3 healthcheck.py sshd slurmd nfs-client.target --log-file /var/log/healthcheck.log
2026-06-28 09:14:02,118 INFO sshd OK (active/running)
2026-06-28 09:14:02,140 INFO slurmd OK (active/running)
2026-06-28 09:14:02,162 WARNING nfs-client.target UNHEALTHY (load=loaded active=failed sub=failed result=exit-code)
SERVICE             STATUS   ACTIVE/SUB        BOOT
sshd                OK       active/running    enabled
slurmd              OK       active/running    enabled
nfs-client.target   FAIL     failed/failed     enabled
```

(log lines go to stderr / the log file; the table goes to stdout)

Same run as JSON (`--json`):

```json
{
  "all_healthy": false,
  "services": [
    {
      "name": "sshd",
      "healthy": true,
      "load_state": "loaded",
      "active_state": "active",
      "sub_state": "running",
      "unit_file_state": "enabled",
      "result": "success"
    },
    {
      "name": "nfs-client.target",
      "healthy": false,
      "load_state": "loaded",
      "active_state": "failed",
      "sub_state": "failed",
      "unit_file_state": "enabled",
      "result": "exit-code"
    }
  ]
}
```

## Exit codes

| Code | Meaning                                                  |
|------|---------------------------------------------------------|
| `0`  | Every checked service is healthy                        |
| `1`  | At least one service is unhealthy                       |
| `2`  | Usage/environment error (no systemctl, bad config file) |

### Example cron entry

```cron
# Every 5 minutes; mail the operator only when something is wrong (non-zero exit).
*/5 * * * * /usr/bin/python3 /opt/scripts/healthcheck.py --config /etc/healthcheck/services.txt --log-file /var/log/healthcheck.log
```
