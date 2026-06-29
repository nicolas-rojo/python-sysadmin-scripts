# log-parser

Parse a structured server/application log and produce a quick summary:
**event counts by severity level**, the **most frequent errors**, and the
**time range** covered by the file.

## Problem it solves

When something breaks on a server, the first question is usually *"what's in
the logs, and how bad is it?"*. Scrolling thousands of lines by hand — or
chaining `grep | sort | uniq -c | sort -rn` — is slow and easy to get wrong,
especially when near-identical errors differ only by an IP, a port or a job ID.

This script reads the log once and answers, in a few seconds:

- How many events of each level (`INFO`, `WARNING`, `ERROR`, `CRITICAL`, …)?
- Which errors repeat the most? (similar messages are **grouped**: IPs,
  hex literals and integers are normalised to `<ip>`, `<hex>`, `<num>` so that
  100 failed logins from different ports count as one recurring problem)
- What time window does this file actually cover?

The `--json` output makes it easy to feed a dashboard, a cron summary email,
or another tool.

## Usage

```bash
# Text report (default), showing the 5 most frequent errors
python3 parse_logs.py sample.log --top 5

# Machine-readable output
python3 parse_logs.py /var/log/myapp.log --json

# Custom line format (any regex with named groups: level, message; timestamp optional)
python3 parse_logs.py app.log \
    --pattern '^(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) (?P<level>\w+) (?P<message>.*)$' \
    --time-format '%Y-%m-%d %H:%M:%S'
```

The default pattern matches the common application-log layout:

```
2026-06-28 08:09:55,310 ERROR sshd: Failed password for invalid user admin from 203.0.113.7 port 60122 ssh2
```

Lines that don't match are counted (reported as `unmatched`) but never crash
the run; a single malformed byte won't abort parsing of a large file.

**Requirements:** Python 3.9+, standard library only.

## Example output

Run against the included [`sample.log`](sample.log):

```
$ python3 parse_logs.py sample.log --top 5
============================================================
LOG SUMMARY
============================================================
Time range : 2026-06-28 08:00:01  ->  2026-06-28 09:02:44
Lines      : 22 parsed / 22 total (0 unmatched)

Events by level:
  INFO      9
  ERROR     7
  WARNING   4
  CRITICAL  2

Top 5 errors:
      2x  sshd: Failed password for invalid user admin from <ip> port <num> ssh2
      2x  nfs: server fileserver01 not responding, still trying
      1x  sshd: Failed password for invalid user oracle from <ip> port <num> ssh2
      1x  slurmd: node007 went DOWN, reason=Not responding
      1x  sshd: Failed password for invalid user test from <ip> port <num> ssh2
```

Same data as JSON (`--json --top 3`):

```json
{
  "total_lines": 22,
  "matched_lines": 22,
  "unmatched_lines": 0,
  "unparsed_timestamps": 0,
  "time_range": {
    "start": "2026-06-28T08:00:01",
    "end": "2026-06-28T09:02:44"
  },
  "level_counts": {
    "INFO": 9,
    "ERROR": 7,
    "WARNING": 4,
    "CRITICAL": 2
  },
  "top_errors": [
    { "count": 2, "message": "sshd: Failed password for invalid user admin from <ip> port <num> ssh2" },
    { "count": 2, "message": "nfs: server fileserver01 not responding, still trying" },
    { "count": 1, "message": "sshd: Failed password for invalid user oracle from <ip> port <num> ssh2" }
  ]
}
```

## Exit codes

| Code | Meaning                                            |
|------|----------------------------------------------------|
| `0`  | Parsed successfully                                |
| `2`  | Usage/environment error (bad regex, file missing…) |
