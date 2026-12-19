# Provenance

| | |
|---|---|
| Project | Financial Research and Risk Assistant (`financial-research-risk-assistant`) |
| Created and maintained by | Manikanth Olapuwar |
| Official repository | https://github.com/olapuwarmanikanth-dev/financial-research-risk-assistant |
| Version | 0.1.0, first published 2026-12-17 |
| First commit | `6fd269cf15d035c1c9594235eb37216afe5ab2cb` |
| License | MIT (see [LICENSE](LICENSE) and [NOTICE](NOTICE)) |

## Check a copy

```bash
python scripts/provenance.py          # or: python scripts/provenance.py --json
```

The script needs only Python 3.9+ and, optionally, Git. It runs offline, reads `provenance.json` and asks the local `git` for the current commit, the remotes and the number of changed files. It reports whether the copy's history starts at the official first commit. It sends nothing anywhere, has no licence server, and never stops the application from running.

## What this does and does not do

- **It gives information, not enforcement.** A fork, a modified copy or a copy without Git history is normal and is allowed by the MIT License. The script never calls a copy unauthorized.
- **Copying cannot be prevented technically.** Anyone who receives source code can copy it. The license, the copyright notice and NOTICE provide legal terms and a record of origin; they are not copy protection.
- **What the license asks of redistributors:** keep the copyright notice and the permission notice from LICENSE. Keeping NOTICE and this file, and linking the official repository, is appreciated.

## History

The full modification history is the Git history of the official repository. Requirement status and verification evidence are in [docs/requirements-traceability.md](docs/requirements-traceability.md).
