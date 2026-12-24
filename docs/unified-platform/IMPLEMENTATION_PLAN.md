# Implementation plan

Source: the master specification "C64-Ultimate-Claude-Code-Windows.md" (kept by the owner, not in this repository).
Work happens on the local branch `feat/unified-platform`. State per phase is in [PROGRESS.md](PROGRESS.md).

| Phase of the specification | Built | Left open |
|---|---|---|
| 0 Baseline and firmware contract | [API_COVERAGE.md](API_COVERAGE.md), `contract.py`, `ultimate_api.json` | |
| 1 Reliability, capability report | Stricter answers, risk policy, Devices → Capabilities | |
| 2 Unify hardware and storage | Machines, volumes, copies, one user of the C64 at a time, TeensyROM-Web adapter | Only one Ultimate at a time |
| 3 File Manager and Disk Workshop | Files page, transfers, blank and save disks | |
| 4 Drive controls, smarter launches | Drives panel, drive B plan per game, load without running, play from cartridge, copy and play | `unlink` |
| 5 Catalog, library, downloads, sync | Sync (daily, on connect, on import), duplicates, backup of the new data | Folder watches, restoring in the app |
| 6 Live controls and mouse | Input inspector; the mouse already existed | |
| 7 Settings browser, profiles | Reading, snapshots, compare, import and export | Changing settings, profiles, recommendations |
| 8 AI Studio and diagnostics | BASIC projects, status report | 6502, memory watch, heap |
| 9 Gateway for AI clients | Agent tools, approvals, sentences | Connections to other MCP servers; some suggested tools |
| 10 NFC, polish | Card texts, printing, import and export, QR to the game page | Writing cards, own artwork, test scans |
| 11 Release readiness | Tests, browser check, documents | Hardware test, CI run, release |

Reasons for what is open: [PROGRESS.md](PROGRESS.md).
