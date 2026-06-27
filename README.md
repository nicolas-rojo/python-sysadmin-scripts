# python-sysadmin-scripts

Python utilities for systems administration tasks, complementing 
[linux-sysadmin-toolkit](https://github.com/nicolas-rojo/linux-sysadmin-toolkit) 
(Bash-based toolkit) with scripts better suited to Python's strengths: 
structured parsing and data handling.

## Contents

- `log-parser/` — Parses server logs and generates summaries (event counts by level, most frequent errors, time range covered).
- `service-healthcheck/` — Checks systemd service status and logs results.

## Status

🚧 Work in progress.

## Tech

Python 3, standard library (argparse, logging, subprocess).
