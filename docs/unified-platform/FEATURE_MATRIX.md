# Feature matrix: complete workflows (A–O)

Baseline: branch `feat/complete-workflows` from `c2b8f35` (`feat/windows-installer`: 0.7.3 plus seven commits), clean tree.
Baseline checks: backend 713 passed, ruff clean, frontend types, lint, 27 tests and build passed, API coverage passed.
No failures existed before this work.

The tables in IMPLEMENTATION_PLAN.md and TEST_MATRIX.md have no columns for a gap, an acceptance check or a verification,
so this file was added. One row is one behaviour that can be tested by itself.

- **Before**: `existing` (verified), `partial`, `missing`, `broken`, `blocked`, `superseded`.
- **Now**: `done`, `kept` (already worked, left in place), `open`, `blocked` with the reason.
- **Simulated** and **real** are separate: nothing here was tried on a real C64 unless the last column says so.
- Data owner is the module that stores it. Risk: L, M or H for the user's data or machine.

## A. Library and release identification

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| A1 | Scan again without reading unchanged files | existing | `library/scanner.py` scan_root (mtime and size), `test_library` | none | games, media | L | second scan adds nothing | kept |
| A2 | Full-content fingerprint for every file, cached | partial | `input_profiles.media_sha256`, start file only, on demand | whole library, in the background | media.info | L | hash equals sha256 of the file; unchanged file is not read again | open |
| A3 | A renamed or moved file keeps its game, favorite, history | broken | probe: rename made a new game and left the old one without a file | match a gone file by hash | media | M | rename, scan: same id, favorite, plays | open |
| A4 | TAP and ZIP in a library folder; unsupported files shown | partial | scanner ignores both; imports take them | TAP indexed, ZIP opened within limits, list of what was skipped and why | media, scan result | M | tap is found, not offered to the C64; zip members found | open |
| A5 | Archives: depth, size, expansion, path traversal | partial | `catalog.extract_playable`: count, size, flat names | ratio and nested archives | none | M | bomb and `../` refused | open |
| A6 | Same title, different contents are not one game | broken | probe: PAL and NTSC in one folder became disk 1 and disk 1 of one game | new files split; existing ones can be split by hand | games | M | two games, ids of old games unchanged | open |
| A7 | Versions grouped across the library with confidence | partial | `tidy.py` groups a folder report only | groups of library games with reason and confidence | releases | L | variants, translation, trainer, dump, copy named | open |
| A8 | Split, merge, undo, preferred version | missing | none | all of it | releases | M | merge, undo: exactly the state before | open |
| A9 | Details filled without replacing the user's | partial | `enrich.py` fills empty fields, `coverSource` user | region, manuals, links; a field the user emptied is filled again | games.extra | L | emptied field stays empty | open |
| A10 | Favorites, ratings, playlists, recently played, play time | existing | `repository.search`, `taste.py`, `recap.py`, `playlists.py` | never played, and play time in the library | games, taste_events | L | filter finds only unplayed games | open |
| A11 | Plain sentences become checked filters, without AI too | partial | `parser.py` SEARCH_GAME searches a title | two players, no joystick, year, unplayed, similar, compatible, duplicates | none | L | each sentence gives the filter | open |
| A12 | Duplicate report | existing | `/api/duplicates`, `/tidy` | link from the sentence | none | L | "show duplicates" answers | open |

## B. Compatibility and Play Anything

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| B1 | Knowledge per file, model, firmware and way to start | partial | `issues.py` (browser only), `input_profiles.py` | results on the C64, evidence, confidence, last test | compat | L | another hash does not inherit a result | open |
| B2 | Hardware, simulator, community and guess kept apart; exact first | missing | none | evidence order and disagreement | compat | L | exact verified wins; two answers are shown | open |
| B3 | Now against recommended, with reasons and risk | partial | `hardware_report.compare` for snapshots | per game, on the game page | compat | L | differences only | open |
| B4 | One play action through the existing launcher; unchanged start stays | existing | `launcher.launch` | plan shown before it | none | L | plain play unchanged | open |
| B5 | Changes for one session: journal, apply, read back, restore | missing | `config_set` exists, no caller | simulator only; real C64 stays closed | compat_sessions | H | interrupted halfway, only owned values restored | open |
| B6 | Did it work? Yes, no | partial | `/worked` for the browser | for the C64 | compat | L | answer changes the next recommendation | open |
| B7 | Safe `.cfg` export with preview, never installed | missing | none | allowlist, diff, comments kept | none | M | network, ROM and password lines refused | open |

## C. Game Doctor and firmware health

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| C1 | Read-only check before a start | partial | `storage_commands._why` for disks | file, format, drive, capability, port, missing disk | none | L | no write is sent | open |
| C2 | Guided help per symptom: fact, confidence, one next test, undo | partial | `repair.py` is for broken hardware | eleven software symptoms | doctor data | L | each symptom gives one next test | open |
| C3 | Connection, control, picture, sound and files tested apart | partial | `/api/troubleshooting` in one list | five results | none | L | one can fail alone | open |
| C4 | Compare with the last time it worked | missing | snapshots exist | link to a worked result | compat | L | difference named | open |
| C5 | Report without private values | existing | `/api/hardware/report` | add the doctor's findings | none | M | no path, host, title | open |
| C6 | "Why won't this game load?" without AI | missing | goes to AI as a question | sentence and answer | none | L | answers with AI off | open |
| C7 | Firmware: installed, official, date, changes, checklist, right file | partial | `firmware_watch.py` | file type rule, checklist, warnings | firmware state | M | 1.0/1.1 → `.ue2`, 1.2.0 → `.cfw`, unknown → none | open |

## S. Access (found during the audit; needed by L, M and O)

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| S1 | `/mcp` asks for the same login as the rest | broken | reproduced: with a password set, a LAN device sending `Host: localhost` got 200 | check who connects, not what the header says | auth | H | LAN device refused, this PC works | open |
| S2 | Wrong passwords are limited | broken | reproduced: 9 tries passed by changing `X-Forwarded-For`; password change not limited | trust that header only from a local proxy | auth | H | sixth try refused in both routes | open |
| S3 | Settings that open doors need this PC or a login | broken | by reading: `PUT /api/settings` lets any LAN device set MCP_TOKEN when no password is set | use the existing admin check for those keys | config | H | LAN device refused for those keys only | open |

## D. Multi-disk sessions

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| D1 | Disk and side order from names | broken | probe: `(Disk 1 Side A)` gives the title `Game (Disk 1`; `(Disk 1 of 4)(Side B)` becomes disk 1 again | combine disk and side as `tidy.py` does | media | M | sides 1A 1B 2A 2B become 1 to 4 | open |
| D2 | Order of files in an archive | partial | `imports.py` sorts as text, so 10 comes before 2; 8-file limit is silent | number order, say what was left out | media | L | ten disks in order | open |
| D3 | Save disk told apart from game disk | partial | only disks made by the app (`MediaLocation.role`) | library disks | media_notes | M | save disk is never the start disk | open |
| D4 | Correct order or label, remembered | missing | no media route | route, page, survives a scan | media | L | correction kept after scan | open |
| D5 | Missing side or disk is named | partial | `Media.missing` only; `launch(disk=N)` silently starts the first disk | compare with the total; refuse | none | M | asks for disk 3, gets a clear no | open |
| D6 | Next, previous, choose: dashboard, commands, voice, MCP | existing | `session/*` routes, `test_commands`, `test_mcp` | none | none | L | existing tests | kept |
| D7 | The same on C64 Screen, TV, controller, browser player | missing | no buttons there; player index counts PRG files as disks | shared buttons, right index | none | L | buttons call the session routes | open |
| D8 | Changing a disk never restarts the game | partial | session routes do; `POST /games/{id}/mount` runs as a launch | game page uses the session when it is that game | none | M | no reset is sent, play count unchanged | open |
| D9 | The mounted disk is checked before saying it worked | partial | drive list refreshed, not compared | compare the image name | none | M | wrong image gives an error | open |
| D10 | Writable disk: warn, wait for writes | partial | read-only by default | mode shown; ask before changing a writable disk | none | M | needs a yes | open |
| D11 | Disk question on the screen becomes a suggestion | missing | `startAnalyzer.ts` has no disk rule | rule, repeat check, stale frame, save disk | none | M | five cases of the brief | open |
| D12 | Automatic change, only after opt-in for the session | missing | none | opt-in, known-good release, stops on doubt | session | H | stops on mismatch, unknown text, input | open |

## E. Save Vault

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| E1 | Browser saves, one per person | existing | `api/library.py` save routes, `test_saves` | none | savestates | M | existing tests | kept |
| E2 | Versions of a save, storage use | broken | one `.prev`; two automatic saves overwrite the save made by hand; nothing reads `.prev` | versions, checksum, no doubles | vault | H | old version comes back unchanged | open |
| E3 | Save fits the game file | missing | `x-save-core` never sent, no file hash | hash stored and checked | vault | M | other release refused | open |
| E4 | Working copy of a disk; the original stays | missing | uploads are read-only | copy on the PC, original hash unchanged | vault | H | original hash the same after saving | open |
| E5 | Save disk copied back, versions | missing | the disk is only on the C64's storage | read twice, equal, version | vault | H | torn read refused | open |
| E6 | Preview, restore into a new copy, roll back | missing | backup restore is by hand | all of it | vault | H | restore is a new file, checked | open |
| E7 | Kinds of save explained per game | missing | none | snapshot, disk, cartridge, tape, project | none | L | unsupported kinds say so | open |
| E8 | Refused: disk in use, wrong person, low space, damage | missing | none | checks before writing | vault | H | each refused, last good copy kept | open |
| E9 | Synced folder the user chooses, with conflict copies and queue | partial | `BACKUP_DIR` can be any folder | opt-in, checks, conflicts, labelled as a folder | vault | H | two edits give two copies | open |
| E10 | Whole backup checked and restored from the app | partial | `backup.py` makes ZIPs, no check, no restore | checksums, preview, restore to a new folder | backup | H | failed backup keeps the last good one | open |
| E11 | A deleted person's saves are not inherited | broken | by reading: `savestates/p{id}` stays and ids can be reused | move to a kept folder | savestates | H | new person starts empty | open |

## F. Ask My Commodore and manuals

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| F1 | Ask knows the game, disk, port and device | missing | `commands.py` _ask passes only the text | context for current game | none | L | answer uses the session | open |
| F2 | Quick card, also without AI | partial | `GuideCard`, `ControlsCard` | pause, save, disks, objectives; own edits | games.extra | L | card shown with AI off | open |
| F3 | Graded hints, plain words, for children | partial | `coach.py` three levels | simple words, level help | none | L | level 1 has no spoiler text | open |
| F4 | Own manuals, searched on this PC, with page | missing | `magazines.py` has the search, no pages | text, PDF text where possible, page, release | manuals | L | answer names file and page | open |
| F5 | Sure and unsure told apart; editions that disagree | partial | `confidence` never shown; port 2 stated as fact | show source and both editions | none | L | conflict shown with both pages | open |
| F6 | Manual text is never an instruction | missing | none | quoted as data; no action from it | none | H | hostile manual starts nothing | open |
| F7 | Nothing private is sent without a yes; what is sent is told | partial | `Settings` shows cost only; achievements drafted without a click | consent for manuals, list of what is sent | settings | H | no consent, no request | open |

## G. Dashboard and discovery

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| G1 | Resume, recommendations with reasons, reviews, videos, events | existing | `HomeHub`, `recommend.py`, `magazines.py`, `retro_events.py` and tests | none | existing | L | existing tests | kept |
| G2 | Play again elsewhere | partial | cards only open the page | place on the card | none | L | card names the copy | open |
| G3 | Fixes and firmware on Home | partial | firmware only | games with a known fix | none | L | fix listed | open |
| G4 | The same release from two feeds appears once | missing | `news.py` compares `guid` only | title and author key, both sources kept | news_items | M | two feeds, one card, two sources | open |
| G5 | Hide an item or a source, reset | partial | events only | one store for all | hidden_items | L | hidden stays hidden, reset brings back | open |
| G6 | Old or offline content is labelled | partial | times are in memory only | last good time per feed | state | L | restart keeps the time | open |
| G7 | Game of the day is a playable game, with a reason | broken | by reading: demos, tools and missing files can win | filter, reason | none | L | only games with files | open |
| G8 | On this day, with date and source | partial | same month of a magazine | dated list with sources | data file | L | each entry has a source link | open |
| G9 | Weekly view, also without AI, kept after restart | broken | `news.py` clears it when an item arrives | plain list, stored | state | L | still there after new items | open |

## H. Studio and learning

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| H1 | Projects, versions, build, run in the browser | existing | `studio.py`, `test_hardware_studio_agents` | none | projects | L | existing tests | kept |
| H2 | Differences between versions; no lost text | partial | versions replace unsaved text without asking | diff, question | projects | M | diff route; asks first | open |
| H3 | PRG back to text and round trip | missing | only text to PRG | `detokenize`, .bas and .prg import | none | L | build, read, build: same bytes | open |
| H4 | Renumber with all references | missing | none | GOTO, GOSUB, THEN, RUN, ON, LIST | none | M | every reference follows | open |
| H5 | Colours in the editor, errors explained | partial | row and message only | highlight, jump, why | none | L | error jumps to its row | open |
| H6 | `GOTO 1 0` and crunched words judged right | broken | ran by the audit: valid programs refused or warned about | rules of BASIC V2 | none | L | both accepted | open |
| H7 | Sprite, character, PETSCII and screen editors | missing | none | four editors that make BASIC or data | projects | L | export builds and round-trips | open |
| H8 | Memory map with overlaps | missing | size limit only | areas and warnings | none | L | sprite over program is named | open |
| H9 | 6502 projects | missing | no assembler | small built-in assembler: no outside program, limits | projects | M | known bytes, symbols, errors with rows | open |
| H10 | Help from the AI in the editor | partial | outside agents only | explain and suggest; never runs | none | L | off without AI; text only | open |
| H11 | 30-day course with checked exercises | missing | none | 30 lessons, original programs, progress | learning | L | 30 lessons, each check passes and fails | open |

## I. Preservation

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| I1 | Guide: which drive, numbers, read-only, tools | missing | none | steps, device number check | none | M | two drives on 8 named | open |
| I2 | Damaged sectors of a disk image shown | missing | the 683 error bytes are ignored | read and show the map | none | L | known errors listed | open |
| I3 | Images told apart: files, protected, flux | partial | G64 refused in silence | label and what it can do | none | L | NIB and G64 explained | open |
| I4 | Import of a copy, checked; partial reads kept as partial | partial | copies are compared | manifest, tool report, retries | archive | M | partial read is not called complete | open |
| I5 | Notes, date, label, photo per disk | partial | collection has notes only | record per file | media_notes | L | kept after a scan | open |
| I6 | BASIC listing from a disk | missing | directory only | uses H3 | none | L | listing equals the source | open |
| I7 | Archive list with checksums, exported and checked | missing | none | manifest, check again | none | L | changed file is found | open |
| I8 | Duplicate review: keep both, ignore | partial | report only | decision remembered | releases | L | ignored pair stays away | open |

## J. BBS

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| J1 | Checked host and port, PETSCII, filters, favorites, no password in logs | existing | `bbs_net.py`, `test_bbs` | one test for the log | bbs | L | log test | kept |
| J2 | Modem help: built in or real | partial | built in only | user port, WiFi, RS232 | none | L | each kind has steps | open |
| J3 | History | partial | one time per board, never shown | sessions, shown | bbs | L | last calls listed | open |
| J4 | Availability only with permission | partial | daily job checks 25 boards by itself | off until allowed; time shown | bbs | M | no call without a yes | open |
| J5 | Connection steps, call again, text kept | partial | one line; screen cleared | name, connect, answer; keep the text | none | L | unknown host and refused differ | open |
| J6 | Bad list rows are counted | partial | skipped in silence; one parser has no port check | count and check | bbs | L | count returned | open |
| J7 | Hang up never types into a game | broken | by reading: no check at all | same checks as dialing | none | M | refused while a game runs | open |

## K. Music

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| K1 | Subtunes, stations, online search | existing | `jukebox.py`, `test_jukebox` | none | jukebox | L | existing tests | kept |
| K2 | Own SID files in the search, with year and chip | partial | local files not in Jukebox; chip not read | flags of the header, filters | media | L | 6581 and 8580 found | open |
| K3 | Favorites, playlists, queue | missing | stations only | per person | jukebox | L | order kept | open |
| K4 | History per person, links | partial | shared, no links | person, clear, CSDb link | jukebox | L | second person sees none | open |
| K5 | Who is playing; no surprise stop | broken | by reading: a station's timer can stop another person's game | owner, ends with a launch | jukebox | M | old tab is refused | open |

## L. Native C64 client and mobile

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| L1 | Phone, QR, keyboard, gamepad, TV | existing | routes and tests | none | none | L | existing tests | kept |
| L2 | Program for the C64: list, search, details, play | missing | none | source, build, 40 columns, keyboard and joystick | native | M | built twice the same; runs in the emulator | open |
| L3 | Paired device with few rights, can be revoked | missing | one shared password | pairing code, token, limits | paired_devices | H | expired and revoked refused | open |
| L4 | Works offline from an exported list | missing | none | favorites file, paging | native | L | server off: browsing works, play says no | open |

## M. Community

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| M1 | Achievements and family scores | existing | `achievements.py` and tests | none | achievements | L | existing tests | kept |
| M2 | Challenges on this console | partial | weekly AI challenge | own, between people | community | L | winner by score | open |
| M3 | Share file: exact preview, nothing private | missing | none | versioned format | community | H | no path, name, address | open |
| M4 | Import: source kept, doubles, spam, undo | missing | none | waits for approval, never a setting | community | H | same file twice counts once; undo | open |
| M5 | Numbers with sample size; local not called global | missing | none | counts by kind | community | L | text says how many | open |
| M6 | Own ratings and reviews | partial | thumbs | text | community | L | kept per person | open |
| M7 | Optional exchange point, off by default | missing | none | runs locally, limited | community | H | 404 until turned on | open |

## N. TeensyROM and NFC

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| N1 | Copy, formats, printed cards | existing | `trom.py`, `nfc.py`, `test_storage` | none | nfc | L | existing tests | kept |
| N2 | Damaged card file is never overwritten; imports keep their game | broken | by reading: `_load` returns an empty list | keep the file, match by text | nfc | M | damaged file kept | open |
| N3 | Trial scan and tap to start | missing | none | text to card to game, then the normal start | nfc | M | unknown tag starts nothing | open |
| N4 | Change target, repair a missing one, doubles | partial | add and remove | change, copy again | nfc | L | case variant is a double | open |
| N5 | Own picture on a card; link to the collection | partial | none | picture file | nfc | L | shown when printed | open |
| N6 | One table of what fits where | partial | rules in three places | one route, library filter | none | L | filter by device | open |
| N7 | Writing help and read-back check | partial | text to copy | steps, compare what was read | nfc | L | difference shown | open |

## O. One experience

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| O1 | The same new actions for MCP and sentences | missing | `mcp/server.py` has 50 tools, none of these | search by words, compatibility, controls, saves, fixes | none | M | same answer on each way | open |
| O2 | Approvals visible everywhere, in the history, withdrawn | partial | Files page only; not in the audit | badge, audit, withdraw | none | M | decision in the audit | open |
| O3 | Command palette | partial | `/` focuses the bar | Ctrl+K with pages and actions | none | L | keyboard only | open |
| O4 | Focus, dialogs, movement, contrast, TV text | partial | no focus trap; TV subtitles 12 px | shared fixes | none | L | tab stays in the dialog | open |
| O5 | Play, Fix and Ask where needed, no new menu flood | partial | none | on game page and screen | none | L | at most two new entries | open |
| O6 | Stop a start that is running | partial | copies only | cancel | none | M | no further step is sent | open |
