# Decisions

| Decision | Reason |
|---|---|
| The 59 operations are data with one central policy, instead of rules spread over callers | One place to check, and new firmware routes can't slip in unnoticed |
| Files go over FTP, not REST | The documented REST API can create disks and give file details, but can't upload a file |
| TeensyROM through TeensyROM-Web, on this PC | It already speaks to the cartridge and is maintained; a second serial driver would compete for the port |
| New tables instead of new columns | Older versions of the app keep working on the same database |
| Conflicts get a new name, never a replacement | The storage can hold files the console knows nothing about |
| An agent's request can only be approved with a console password | Without one, anything on this PC could approve, the agent included |
| Hardware settings are read only | A changed value may end up in flash; that is unproven on Commodore firmware |
| `load_rom`, flash routes and `debugreg` writes are blocked in the client itself | Even new code can't call them by accident |
| BASIC is checked and built here, without an AI | A model's text is only text until the same checks pass |
| Sentences about storage are fixed patterns ahead of the AI | They work offline and can't be misread as an action |
| Tests can't reach other computers | Windows' async networking bypasses the usual hook, so both routes are guarded |

## Complete workflows (A to O), 2026-12-24
Why something new was made, and not an existing part extended.

| Decision | Reason |
|---|---|
| `library_rules` and the releases service | Merges, splits and corrections must survive a scan and be undone; a game row is rewritten by scans |
| `compat_entries` beside the old game reports | The old report belongs to a game title; a result must belong to one exact file, machine and firmware |
| `settings_sessions` | A crash halfway needs a record on disk of what was changed and what it was before |
| Settings are changed only on the simulator | It is still unproven that a change on a real C64 stays out of its flash memory. Unlocking needs step H7 of the test sheet |
| Doctor service | The hardware report lists facts; it has no symptoms, next test or comparison. The doctor reuses its facts |
| `save_versions` and the vault | The emulator kept one file per game and person, and overwrote it |
| `former_profiles` | A new person got the number, and with it the saves, of a deleted one |
| A save disk is looked up by its number, not its path, before it goes in a drive | The path is the same on two sticks in one port, and a game would write into the wrong one |
| Library disks go into the drive read-only, save disks writable | A game could write into the only copy of an original |
| `manuals` and an own small PDF text reader | Nothing stored documents; the reader needs no new package. Scanned pages without text are reported, not guessed |
| `hidden_items` | Hiding belongs to a person; news items are shared and deleted with age |
| Own 6502 assembler and BASIC tester | A bundled or external assembler means running a program with files of others. Both have step and size limits |
| Course as data with checks | Every lesson's solution is run by a test, so no lesson can be only a title |
| `media_notes` and an archive folder | Notes follow the content of a disk, not its path; raw reads are kept beside the result |
| `bbs_calls` | The activity list is for everybody and short; calls belong to one person and never hold what was typed |
| Boards are no longer called without a yes (`BBS_CHECKS` off) | A list from the internet made the console contact strangers' computers |
| `jukebox_lists` | Playlists hold games; tunes have no game |
| The C64 program leaves a note in its own memory, the console reads it | No network code, address or password on the C64, and nothing is written into its memory |
| `paired_devices` | A login opens everything; a copy of the program may only start games on its own list, and can be stopped |
| `challenges`, `challenge_scores` | `high_scores` keeps one personal best and has no period |
| `reviews` | A thumb set to zero deletes its rating row, and the text with it |
| `shared_batches` and the community service | Results of others must wait, be counted once and be taken back as a whole |
| The exchange point is off and has no address built in | There is no hosted service. It needs a computer that stays on, HTTPS in front, and somebody who reads what arrives |
| Sentences service and Ctrl+K | Both use the existing command route, so there is no second assistant and no second set of rules |
| Pictures of cards in `nfc-art` | The card list is a small JSON file; pictures would make every save rewrite them |
