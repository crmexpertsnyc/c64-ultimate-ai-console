# Progress

## Complete workflows A to O (2026-12-24)
Local branch `feat/complete-workflows-public`, from `a835dd4`. Nothing was pushed, merged or released.

- **State:** all 123 rows of [FEATURE_MATRIX.md](FEATURE_MATRIX.md) are finished: 10 kept, 113 done. All simulated.
- **Commits:** `07ddc48` matrix, `da08f77` S, `756e2ab` A to C, `7aec14d` D, `3561af8` E and F, `0b3e60c` G to I, `99d0d85` J
  and K, `5a9fa0b` L, `b4bc6e8` M to O, then the journeys and these documents.
- **Checks:** 935 server tests, 43 page tests, ruff, types, lint, web build and API coverage pass (baseline: 713 and 27). The
  Windows app was built and passed its 40 smoke checks; the installer was not built, because NSIS is not on this PC.
- **Open:** the [hardware test sheet](TEST_MATRIX.md#hardware-test-sheet-complete-workflows); settings on a real C64 stay
  read-only until step H7.
- **Next step:** the owner decides how this reaches `main`.
- **USB sticks:** two sticks in the same port are told apart by their contents. Save disks, working copies and restores look
  again before they touch a stick (`test_stick`: save_disks_follow_their_own_stick).
- **Found by the journeys and fixed:** a damaged ZIP crashed the import; it is refused in words now.
- **Not looked at in a browser:** the settings dialog with real differences, restoring a save, the disk question over a game's
  picture, and a phone with Web NFC.

## Files, devices and AI Studio (2026-12-23)
Everything is on the local branch `feat/unified-platform`; nothing was pushed, merged or released.

## Done
The "Built" column of [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md), checked with automated tests and a simulated C64.

## Open
| Subject | Why |
|---|---|
| Changing hardware settings, settings profiles, per-game recommendations | Not proven that Commodore's firmware keeps such a change out of flash. Reading works. |
| Drive `unlink`, `machine:heap`, `machine:measure`, `machine:debugreg` in the app | Risk or no use for a player; see the reasons in [API_COVERAGE.md](API_COVERAGE.md). |
| Watching memory | Needs free memory access, which stays closed. |
| Writing NFC cards from the PC | TeensyROM's own menu or a phone writes the text. |
| The console connecting to other MCP servers | Its own trust questions; needs a design first. |
| Watching a download folder | Needs care for half-written files; adding a library folder and scanning it works today. |
| Several Ultimates at once | The app connects to one; machines and copies are already stored per machine. |
| Agent tools such as `c64_search_sources`, `c64_profile_diff`, `c64_backup_library` | Not built; existing tools cover catalog search. |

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
