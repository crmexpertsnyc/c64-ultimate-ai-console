# Progress

Last updated: 2026-12-23. Everything is on the local branch `feat/unified-platform`; nothing was pushed, merged or released.

## Done
The "Built" column of [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), checked with automated tests and a simulated C64.

## Open
| Subject | Why |
|---|---|
| Changing hardware settings, settings profiles, per-game recommendations | Not proven that Commodore's firmware keeps such a change out of flash. Reading works. |
| Drive `unlink`, `machine:heap`, `machine:measure`, `machine:debugreg` in the app | Risk or no use for a player; see the reasons in [API_COVERAGE.md](API_COVERAGE.md). |
| Watching memory | Needs free memory access, which stays closed. |
| Machine-code (6502) projects | AI Studio does BASIC V2 only; no assembler is included. |
| Writing NFC cards from the PC | TeensyROM's own menu or a phone writes the text. |
| The console connecting to other MCP servers | Its own trust questions; needs a design first. |
| Watching a download folder | Needs care for half-written files; adding a library folder and scanning it works today. |
| NFC artwork and test scans | The console has no card reader to test with. |
| Several Ultimates at once | The app connects to one; machines and copies are already stored per machine. |
| Agent tools such as `c64_search_sources`, `c64_profile_diff`, `c64_backup_library` | Not built; existing tools cover catalog search. |
| Restoring a backup from the app | Making backups includes the new data; restoring is by hand, see [ROLLBACK.md](ROLLBACK.md). |

## Not verified
- Starting CRT, SID and MOD files directly and sound on a real C64 Ultimate, and everything on a real TeensyROM.
  Reading, copying one small file, starting a PRG from the stick, the live picture, making a blank D64, typing, holding a key, saving to
  it in drive B, drive B power, reset and type, and loading a
  program from AI Studio were checked on firmware 1.2.1. Steps: [TEST_MATRIX.md](TEST_MATRIX.md#on-real-hardware).
- Some pages with the real C64: New blank disk, New save disk, and sound. See TEST_MATRIX.md.
- The TeensyROM screens in a browser: only its service code is tested, against a fake TeensyROM-Web.
- Drive B plan, copy and play, and sync triggers with real drives and sticks.
- Approving an agent's request by clicking in a browser: the rules are tested through the API.

## To resume
1. `git switch feat/unified-platform` (or open its worktree), then run the checks in TEST_MATRIX.md.
2. After changing a firmware call: `python scripts/api_coverage.py`.
3. Next useful step: the hardware test sheet, the two stream stops of step 1; step 12 needs a TeensyROM.
