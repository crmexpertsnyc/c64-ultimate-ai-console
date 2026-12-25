# Feature matrix: complete workflows (A–O)

Baseline: branch `feat/complete-workflows-public` from `a835dd4` (0.7.3 plus the Windows app, Tidy my games, automatic downloads and copies on the C64), clean tree.
Baseline checks: backend 713 passed, ruff clean, frontend types, lint, 27 tests and build passed, API coverage passed.
No failures existed before this work.

The tables in IMPLEMENTATION_PLAN.md and TEST_MATRIX.md have no columns for a gap, an acceptance check or a verification,
so this file was added. One row is one behaviour that can be tested by itself.

- **Before**: `existing` (verified), `partial`, `missing`, `broken`, `blocked`, `superseded`.
- **Now**: `done`, `kept` (already worked, left in place), `open`, `blocked` with the reason.
- **Simulated** and **real** are separate: nothing here was tried on a real C64 unless the last column says so.
- Test names in the last column are written without `test_`. Unless a file is named, the tests of a section are in: A
  `test_releases`, B and C `test_compat_doctor`, S `test_access`, D `test_disks`, E `test_vault`, F `test_manuals`, G
  `test_discover`, H `test_studio_tools`, I `test_preserve`, J and K `test_calls_and_music`, L `test_native`, M, N and O
  `test_community_cards_actions`. "Journey" is `test_journeys`.
- **All of it is simulated.** The real checks still to be made are in [TEST_MATRIX.md](TEST_MATRIX.md#hardware-test-sheet-complete-workflows).
- Data owner is the module that stores it. Risk: L, M or H for the user's data or machine.

## A. Library and release identification

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| A1 | Scan again without reading unchanged files | existing | `library/scanner.py` scan_root (mtime and size), `test_library` | none | games, media | L | second scan adds nothing | kept |
| A2 | Full-content fingerprint for every file, cached | partial | `input_profiles.media_sha256`, start file only, on demand | whole library, in the background | media.info | L | hash equals sha256 of the file; unchanged file is not read again | done: a_whole_file_is_hashed_once |
| A3 | A renamed or moved file keeps its game, favorite, history | broken | probe: rename made a new game and left the old one without a file | match a gone file by hash | media | M | rename, scan: same id, favorite, plays | done: renamed_and_moved_files_keep_their_game; journey 1 |
| A4 | TAP and ZIP in a library folder; unsupported files shown | partial | scanner ignores both; imports take them | TAP indexed, ZIP opened within limits, list of what was skipped and why | media, scan result | M | tap is found, not offered to the C64; zip members found | done: tapes_archives_and_unsupported_files_are_reported |
| A5 | Archives: depth, size, expansion, path traversal | partial | `catalog.extract_playable`: count, size, flat names | ratio and nested archives | none | M | bomb and `../` refused | done: archive_members_with_the_same_name_are_both_kept; test_library, test_storage; journey 5 |
| A6 | Same title, different contents are not one game | broken | probe: PAL and NTSC in one folder became disk 1 and disk 1 of one game | new files split; existing ones can be split by hand | games | M | two games, ids of old games unchanged | done: versions_in_one_folder_are_not_one_game, split_files_that_an_older_version_joined |
| A7 | Versions grouped across the library with confidence | partial | `tidy.py` groups a folder report only | groups of library games with reason and confidence | releases | L | variants, translation, trainer, dump, copy named | done: versions_are_named_and_never_mixed |
| A8 | Split, merge, undo, preferred version | missing | none | all of it | releases | M | merge, undo: exactly the state before | done: merge_split_prefer_and_undo |
| A9 | Details filled without replacing the user's | partial | `enrich.py` fills empty fields, `coverSource` user | region, manuals, links; a field the user emptied is filled again | games.extra | L | emptied field stays empty | done: a_field_the_person_emptied_stays_empty |
| A10 | Favorites, ratings, playlists, recently played, play time | existing | `repository.search`, `taste.py`, `recap.py`, `playlists.py` | never played, and play time in the library | games, taste_events | L | filter finds only unplayed games | done: sentences_become_filters |
| A11 | Plain sentences become checked filters, without AI too | partial | `parser.py` SEARCH_GAME searches a title | two players, no joystick, year, unplayed, similar, compatible, duplicates | none | L | each sentence gives the filter | done: sentences_become_filters, sentence_search_without_ai; journey 2 |
| A12 | Duplicate report | existing | `/api/duplicates`, `/tidy` | link from the sentence | none | L | "show duplicates" answers | done: sentences_become_filters |

## B. Compatibility and Play Anything

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| B1 | Knowledge per file, model, firmware and way to start | partial | `issues.py` (browser only), `input_profiles.py` | results on the C64, evidence, confidence, last test | compat | L | another hash does not inherit a result | done: a_result_belongs_to_the_exact_file |
| B2 | Hardware, simulator, community and guess kept apart; exact first | missing | none | evidence order and disagreement | compat | L | exact verified wins; two answers are shown | done: exact_and_verified_outrank_the_rest_and_disagreement_is_shown |
| B3 | Now against recommended, with reasons and risk | partial | `hardware_report.compare` for snapshots | per game, on the game page | compat | L | differences only | done: changes_show_now_and_recommended_with_risk |
| B4 | One play action through the existing launcher; unchanged start stays | existing | `launcher.launch` | plan shown before it | none | L | plain play unchanged | done: unknown_game_is_called_unknown; journeys 2 and 4 |
| B5 | Changes for one session: journal, apply, read back, restore | missing | `config_set` exists, no caller | simulator only; real C64 stays closed | compat_sessions | H | interrupted halfway, only owned values restored | done: interrupted_halfway_then_restarted_restores_only_what_it_owns, a_real_machine_never_gets_settings; journey 3. **Simulator only**: refused on a real C64 |
| B6 | Did it work? Yes, no | partial | `/worked` for the browser | for the C64 | compat | L | answer changes the next recommendation | done: a_result_belongs_to_the_exact_file |
| B7 | Safe `.cfg` export with preview, never installed | missing | none | allowlist, diff, comments kept | none | M | network, ROM and password lines refused | done: cfg_export_is_a_checked_preview. Not loaded by a real C64 |

## C. Game Doctor and firmware health

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| C1 | Read-only check before a start | partial | `storage_commands._why` for disks | file, format, drive, capability, port, missing disk | none | L | no write is sent | done: check_before_start_reads_only |
| C2 | Guided help per symptom: fact, confidence, one next test, undo | partial | `repair.py` is for broken hardware | eleven software symptoms | doctor data | L | each symptom gives one next test | done: every_symptom_gives_one_next_test |
| C3 | Connection, control, picture, sound and files tested apart | partial | `/api/troubleshooting` in one list | five results | none | L | one can fail alone | done: tests_are_separate_and_the_export_is_redacted |
| C4 | Compare with the last time it worked | missing | snapshots exist | link to a worked result | compat | L | difference named | done: compare_with_the_last_time_it_worked |
| C5 | Report without private values | existing | `/api/hardware/report` | add the doctor's findings | none | M | no path, host, title | done: tests_are_separate_and_the_export_is_redacted; journey 5 |
| C6 | "Why won't this game load?" without AI | missing | goes to AI as a question | sentence and answer | none | L | answers with AI off | done: why_wont_this_game_load_without_ai |
| C7 | Firmware: installed, official, date, changes, checklist, right file | partial | `firmware_watch.py` | file type rule, checklist, warnings | firmware state | M | 1.0/1.1 → `.ue2`, 1.2.0 → `.cfw`, unknown → none | done: only_a_known_version_gets_a_file_type, a_later_release_than_the_rule_gets_no_guess |

## S. Access (found during the audit; needed by L, M and O)

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| S1 | `/mcp` asks for the same login as the rest | broken | reproduced: with a password set, a LAN device sending `Host: localhost` got 200 | check who connects, not what the header says | auth | H | LAN device refused, this PC works | done: mcp_does_not_believe_the_host_header, mcp_on_this_computer_works_with_a_password_set |
| S2 | Wrong passwords are limited | broken | reproduced: 9 tries passed by changing `X-Forwarded-For`; password change not limited | trust that header only from a local proxy | auth | H | sixth try refused in both routes | done: wrong_passwords_are_counted_per_real_device |
| S3 | Settings that open doors need this PC or a login | broken | by reading: `PUT /api/settings` lets any LAN device set MCP_TOKEN when no password is set | use the existing admin check for those keys | config | H | LAN device refused for those keys only | done: settings_that_open_doors |

## D. Multi-disk sessions

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| D1 | Disk and side order from names | broken | probe: `(Disk 1 Side A)` gives the title `Game (Disk 1`; `(Disk 1 of 4)(Side B)` becomes disk 1 again | combine disk and side as `tidy.py` does | media | M | sides 1A 1B 2A 2B become 1 to 4 | done: sides_are_in_order_and_the_save_disk_never_starts |
| D2 | Order of files in an archive | partial | `imports.py` sorts as text, so 10 comes before 2; 8-file limit is silent | number order, say what was left out | media | L | ten disks in order | done: test_vault: ten_disks_in_one_archive |
| D3 | Save disk told apart from game disk | partial | only disks made by the app (`MediaLocation.role`) | library disks | media_notes | M | save disk is never the start disk | done: sides_are_in_order_and_the_save_disk_never_starts |
| D4 | Correct order or label, remembered | missing | no media route | route, page, survives a scan | media | L | correction kept after scan | done: corrections_survive_a_scan |
| D5 | Missing side or disk is named | partial | `Media.missing` only; `launch(disk=N)` silently starts the first disk | compare with the total; refuse | none | M | asks for disk 3, gets a clear no | done: a_missing_side_is_named |
| D6 | Next, previous, choose: dashboard, commands, voice, MCP | existing | `session/*` routes, `test_commands`, `test_mcp` | none | none | L | existing tests | kept |
| D7 | The same on C64 Screen, TV, controller, browser player | missing | no buttons there; player index counts PRG files as disks | shared buttons, right index | none | L | buttons call the session routes | done: changing_a_disk_does_not_restart_or_count (the route all buttons call); the buttons themselves by type check and build only |
| D8 | Changing a disk never restarts the game | partial | session routes do; `POST /games/{id}/mount` runs as a launch | game page uses the session when it is that game | none | M | no reset is sent, play count unchanged | done: changing_a_disk_does_not_restart_or_count; journey 2 |
| D9 | The mounted disk is checked before saying it worked | partial | drive list refreshed, not compared | compare the image name | none | M | wrong image gives an error | done: the_wrong_disk_in_the_drive_is_an_error |
| D10 | Writable disk: warn, wait for writes | partial | read-only by default | mode shown; ask before changing a writable disk | none | M | needs a yes | done: a_writable_disk_leaves_the_drive_only_after_a_yes |
| D11 | Disk question on the screen becomes a suggestion | missing | `startAnalyzer.ts` has no disk rule | rule, repeat check, stale frame, save disk | none | M | five cases of the brief | done: frontend diskPrompt.test.ts. Not tried on a real game's picture |
| D12 | Automatic change, only after opt-in for the session | missing | none | opt-in, known-good release, stops on doubt | session | H | stops on mismatch, unknown text, input | done: frontend diskPrompt.test.ts. Not tried on a real game's picture |

## E. Save Vault

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| E1 | Browser saves, one per person | existing | `api/library.py` save routes, `test_saves` | none | savestates | M | existing tests | kept |
| E2 | Versions of a save, storage use | broken | one `.prev`; two automatic saves overwrite the save made by hand; nothing reads `.prev` | versions, checksum, no doubles | vault | H | old version comes back unchanged | done: a_save_by_hand_survives_automatic_ones, saves_from_before_the_vault_are_kept |
| E3 | Save fits the game file | missing | `x-save-core` never sent, no file hash | hash stored and checked | vault | M | other release refused | done: a_save_for_other_files_is_refused |
| E4 | Working copy of a disk; the original stays | missing | uploads are read-only | copy on the PC, original hash unchanged | vault | H | original hash the same after saving | done: working_copy_versions_and_restore; journey 2 |
| E5 | Save disk copied back, versions | missing | the disk is only on the C64's storage | read twice, equal, version | vault | H | torn read refused | done: a_disk_in_a_drive_or_still_changing_is_refused |
| E6 | Preview, restore into a new copy, roll back | missing | backup restore is by hand | all of it | vault | H | restore is a new file, checked | done: working_copy_versions_and_restore; journey 2 |
| E7 | Kinds of save explained per game | missing | none | snapshot, disk, cartridge, tape, project | none | L | unsupported kinds say so | done: ways_to_save_are_honest |
| E8 | Refused: disk in use, wrong person, low space, damage | missing | none | checks before writing | vault | H | each refused, last good copy kept | done: damage_and_low_space_keep_the_last_good_save, other_people_and_agents |
| E9 | Synced folder the user chooses, with conflict copies and queue | partial | `BACKUP_DIR` can be any folder | opt-in, checks, conflicts, labelled as a folder | vault | H | two edits give two copies | done: two_computers_and_a_folder, the_folder_is_away_or_holds_rubbish. A synced folder, no cloud account |
| E10 | Whole backup checked and restored from the app | partial | `backup.py` makes ZIPs, no check, no restore | checksums, preview, restore to a new folder | backup | H | failed backup keeps the last good one | done: backup_is_checked_and_restored_beside_the_data |
| E11 | A deleted person's saves are not inherited | broken | by reading: `savestates/p{id}` stays and ids can be reused | move to a kept folder | savestates | H | new person starts empty | done: a_new_person_never_gets_old_saves |

## F. Ask My Commodore and manuals

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| F1 | Ask knows the game, disk, port and device | missing | `commands.py` _ask passes only the text | context for current game | none | L | answer uses the session | done: ask_knows_the_game_but_sends_no_paths |
| F2 | Quick card, also without AI | partial | `GuideCard`, `ControlsCard` | pause, save, disks, objectives; own edits | games.extra | L | card shown with AI off | done: quick_card_without_ai_names_its_source |
| F3 | Graded hints, plain words, for children | partial | `coach.py` three levels | simple words, level help | none | L | level 1 has no spoiler text | done: hints_in_easy_words_for_children (AI answer faked) |
| F4 | Own manuals, searched on this PC, with page | missing | `magazines.py` has the search, no pages | text, PDF text where possible, page, release | manuals | L | answer names file and page | done: answers_come_from_the_right_game_with_the_page, pdf_text_by_page |
| F5 | Sure and unsure told apart; editions that disagree | partial | `confidence` never shown; port 2 stated as fact | show source and both editions | none | L | conflict shown with both pages | done: conflicting_editions_are_shown_both |
| F6 | Manual text is never an instruction | missing | none | quoted as data; no action from it | none | H | hostile manual starts nothing | done: manual_text_goes_out_only_when_allowed_and_is_never_obeyed |
| F7 | Nothing private is sent without a yes; what is sent is told | partial | `Settings` shows cost only; achievements drafted without a click | consent for manuals, list of what is sent | settings | H | no consent, no request | done: manual_text_goes_out_only_when_allowed_and_is_never_obeyed, privacy_page_says_what_is_sent |

## G. Dashboard and discovery

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| G1 | Resume, recommendations with reasons, reviews, videos, events | existing | `HomeHub`, `recommend.py`, `magazines.py`, `retro_events.py` and tests | none | existing | L | existing tests | kept |
| G2 | Play again elsewhere | partial | cards only open the page | place on the card | none | L | card names the copy | done: by type check and build only (the places come from the tested locations list) |
| G3 | Fixes and firmware on Home | partial | firmware only | games with a known fix | none | L | fix listed | done: known_fixes_only_from_what_was_really_tried |
| G4 | The same release from two feeds appears once | missing | `news.py` compares `guid` only | title and author key, both sources kept | news_items | M | two feeds, one card, two sources | done: one_card_for_the_same_release_from_two_sites |
| G5 | Hide an item or a source, reset | partial | events only | one store for all | hidden_items | L | hidden stays hidden, reset brings back | done: hide_and_show_again_per_person |
| G6 | Old or offline content is labelled | partial | times are in memory only | last good time per feed | state | L | restart keeps the time | done: week_and_times_survive_new_items_and_a_restart |
| G7 | Game of the day is a playable game, with a reason | broken | by reading: demos, tools and missing files can win | filter, reason | none | L | only games with files | done: game_of_the_day_can_be_played_and_says_why |
| G8 | On this day, with date and source | partial | same month of a magazine | dated list with sources | data file | L | each entry has a source link | done: on_this_day_has_dates_and_sources |
| G9 | Weekly view, also without AI, kept after restart | broken | `news.py` clears it when an item arrives | plain list, stored | state | L | still there after new items | done: week_and_times_survive_new_items_and_a_restart |

## H. Studio and learning

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| H1 | Projects, versions, build, run in the browser | existing | `studio.py`, `test_hardware_studio_agents` | none | projects | L | existing tests | kept |
| H2 | Differences between versions; no lost text | partial | versions replace unsaved text without asking | diff, question | projects | M | diff route; asks first | done: studio_files_assembly_and_two_editors; frontend studioText.test.ts |
| H3 | PRG back to text and round trip | missing | only text to PRG | `detokenize`, .bas and .prg import | none | L | build, read, build: same bytes | done: a_program_read_back_builds_the_same_bytes |
| H4 | Renumber with all references | missing | none | GOTO, GOSUB, THEN, RUN, ON, LIST | none | M | every reference follows | done: renumber_changes_every_reference |
| H5 | Colours in the editor, errors explained | partial | row and message only | highlight, jump, why | none | L | error jumps to its row | done: frontend studioText.test.ts; check_accepts_what_the_c64_accepts |
| H6 | `GOTO 1 0` and crunched words judged right | broken | ran by the audit: valid programs refused or warned about | rules of BASIC V2 | none | L | both accepted | done: check_accepts_what_the_c64_accepts |
| H7 | Sprite, character, PETSCII and screen editors | missing | none | four editors that make BASIC or data | projects | L | export builds and round-trips | done: drawings_build_and_put_the_bytes_there |
| H8 | Memory map with overlaps | missing | size limit only | areas and warnings | none | L | sprite over program is named | done: memory_map_names_the_overlap |
| H9 | 6502 projects | missing | no assembler | small built-in assembler: no outside program, limits | projects | M | known bytes, symbols, errors with rows | done: assembler_known_bytes_and_errors, studio_files_assembly_and_two_editors |
| H10 | Help from the AI in the editor | partial | outside agents only | explain and suggest; never runs | none | L | off without AI; text only | done: ai_help_never_saves_or_runs (AI answer faked) |
| H11 | 30-day course with checked exercises | missing | none | 30 lessons, original programs, progress | learning | L | 30 lessons, each check passes and fails | done: thirty_lessons_really_check, progress_is_kept_per_person |

## I. Preservation

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| I1 | Guide: which drive, numbers, read-only, tools | missing | none | steps, device number check | none | M | two drives on 8 named | done: guide_names_two_drives_with_one_number. No real drive or cable was used |
| I2 | Damaged sectors of a disk image shown | missing | the 683 error bytes are ignored | read and show the map | none | L | known errors listed | done: bad_sectors_and_files_on_them_are_shown |
| I3 | Images told apart: files, protected, flux | partial | G64 refused in silence | label and what it can do | none | L | NIB and G64 explained | done: protected_and_flux_copies_are_told_apart |
| I4 | Import of a copy, checked; partial reads kept as partial | partial | copies are compared | manifest, tool report, retries | archive | M | partial read is not called complete | done: two_partial_reads_make_a_whole_one; journey 6 |
| I5 | Notes, date, label, photo per disk | partial | collection has notes only | record per file | media_notes | L | kept after a scan | done: notes_and_photo_stay_after_a_scan |
| I6 | BASIC listing from a disk | missing | directory only | uses H3 | none | L | listing equals the source | done: listing_from_a_disk_equals_the_source |
| I7 | Archive list with checksums, exported and checked | missing | none | manifest, check again | none | L | changed file is found | done: archive_list_finds_a_changed_file; journey 6 |
| I8 | Duplicate review: keep both, ignore | partial | report only | decision remembered | releases | L | ignored pair stays away | done: kept_doubles_stay_away |

## J. BBS

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| J1 | Checked host and port, PETSCII, filters, favorites, no password in logs | existing | `bbs_net.py`, `test_bbs` | one test for the log | bbs | L | log test | kept |
| J2 | Modem help: built in or real | partial | built in only | user port, WiFi, RS232 | none | L | each kind has steps | done: by type check and build only (text for each kind) |
| J3 | History | partial | one time per board, never shown | sessions, shown | bbs | L | last calls listed | done: calls_are_kept_per_person_without_what_was_typed |
| J4 | Availability only with permission | partial | daily job checks 25 boards by itself | off until allowed; time shown | bbs | M | no call without a yes | done: no_board_is_contacted_without_a_yes; journey 6 |
| J5 | Connection steps, call again, text kept | partial | one line; screen cleared | name, connect, answer; keep the text | none | L | unknown host and refused differ | done: each_failure_is_explained_differently_and_noted, steps_of_a_refusal |
| J6 | Bad list rows are counted | partial | skipped in silence; one parser has no port check | count and check | bbs | L | count returned | done: bad_rows_of_a_list_are_counted |
| J7 | Hang up never types into a game | broken | by reading: no check at all | same checks as dialing | none | M | refused while a game runs | done: hang_up_only_types_into_the_terminal_program |

## K. Music

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| K1 | Subtunes, stations, online search | existing | `jukebox.py`, `test_jukebox` | none | jukebox | L | existing tests | kept |
| K2 | Own SID files in the search, with year and chip | partial | local files not in Jukebox; chip not read | flags of the header, filters | media | L | 6581 and 8580 found | done: own_files_are_found_by_chip_and_year_and_play, the_header_says_which_chip |
| K3 | Favorites, playlists, queue | missing | stations only | per person | jukebox | L | order kept | done: lists_keep_their_order_and_belong_to_one_person |
| K4 | History per person, links | partial | shared, no links | person, clear, CSDb link | jukebox | L | second person sees none | done: history_is_personal |
| K5 | Who is playing; no surprise stop | broken | by reading: a station's timer can stop another person's game | owner, ends with a launch | jukebox | M | old tab is refused | done: a_list_never_ends_what_another_person_started |

## L. Native C64 client and mobile

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| L1 | Phone, QR, keyboard, gamepad, TV | existing | routes and tests | none | none | L | existing tests | kept |
| L2 | Program for the C64: list, search, details, play | missing | none | source, build, 40 columns, keyboard and joystick | native | M | built twice the same; runs in the emulator | done: the_same_list_gives_the_same_file_and_it_fits, lists_pages_and_choosing, joystick; run in the VICE emulator 2026-12-24 |
| L3 | Paired device with few rights, can be revoked | missing | one shared password | pairing code, token, limits | paired_devices | H | expired and revoked refused | done: a_paired_copy_starts_a_game_once, stopped_expired_unknown_and_fast_requests_are_refused |
| L4 | Works offline from an exported list | missing | none | favorites file, paging | native | L | server off: browsing works, play says no | done: asking_leaves_a_note_and_says_when_nobody_answers; VICE 2026-12-24 |

## M. Community

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| M1 | Achievements and family scores | existing | `achievements.py` and tests | none | achievements | L | existing tests | kept |
| M2 | Challenges on this console | partial | weekly AI challenge | own, between people | community | L | winner by score | done: challenge_is_won_by_the_best_score_read_from_the_screen |
| M3 | Share file: exact preview, nothing private | missing | none | versioned format | community | H | no path, name, address | done: shared_file_holds_only_what_is_shown, private_things_never_leave_in_a_note |
| M4 | Import: source kept, doubles, spam, undo | missing | none | waits for approval, never a setting | community | H | same file twice counts once; undo | done: shared_results_wait_count_once_and_can_be_undone, bad_files_are_refused_in_words |
| M5 | Numbers with sample size; local not called global | missing | none | counts by kind | community | L | text says how many | done: own_results_outrank_shared_ones_and_advice_can_conflict |
| M6 | Own ratings and reviews | partial | thumbs | text | community | L | kept per person | done: reviews_are_per_person |
| M7 | Optional exchange point, off by default | missing | none | runs locally, limited | community | H | 404 until turned on | done: exchange_point_is_off_then_limited_and_revocable. Never put on the internet |

## N. TeensyROM and NFC

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| N1 | Copy, formats, printed cards | existing | `trom.py`, `nfc.py`, `test_storage` | none | nfc | L | existing tests | kept |
| N2 | Damaged card file is never overwritten; imports keep their game | broken | by reading: `_load` returns an empty list | keep the file, match by text | nfc | M | damaged file kept | done: a_damaged_card_list_is_never_overwritten, import_finds_the_game_and_capitals_make_no_second_card |
| N3 | Trial scan and tap to start | missing | none | text to card to game, then the normal start | nfc | M | unknown tag starts nothing | done: trial_scan_and_tap; journey 6. No reader was used |
| N4 | Change target, repair a missing one, doubles | partial | add and remove | change, copy again | nfc | L | case variant is a double | done: card_for_a_missing_file_is_repaired_by_hand, import_finds_the_game_and_capitals_make_no_second_card |
| N5 | Own picture on a card; link to the collection | partial | none | picture file | nfc | L | shown when printed | done: card_picture_and_collection_link |
| N6 | One table of what fits where | partial | rules in three places | one route, library filter | none | L | filter by device | done: one_table_of_formats |
| N7 | Writing help and read-back check | partial | text to copy | steps, compare what was read | nfc | L | difference shown | done: read_back_shows_the_difference. Writing with a phone was not tried |

## O. One experience

| ID | Behaviour | Before | Evidence (before) | Exact gap | Data owner | Risk | Acceptance check | Now |
|---|---|---|---|---|---|---|---|---|
| O1 | The same new actions for MCP and sentences | missing | `mcp/server.py` has 50 tools, none of these | search by words, compatibility, controls, saves, fixes | none | M | same answer on each way | done: the_same_answers_by_sentence, agent_tools_are_the_same_use_cases; journey 5 |
| O2 | Approvals visible everywhere, in the history, withdrawn | partial | Files page only; not in the audit | badge, audit, withdraw | none | M | decision in the audit | done: requests_are_in_the_activity_list_and_can_be_withdrawn; journey 5 |
| O3 | Command palette | partial | `/` focuses the bar | Ctrl+K with pages and actions | none | L | keyboard only | done: frontend focus.test.ts; seen in a browser |
| O4 | Focus, dialogs, movement, contrast, TV text | partial | no focus trap; TV subtitles 12 px | shared fixes | none | L | tab stays in the dialog | done: frontend focus.test.ts; seen in a browser at 375 px |
| O5 | Play, Fix and Ask where needed, no new menu flood | partial | none | on game page and screen | none | L | at most two new entries | done: one new menu entry (Compatibility); seen in a browser |
| O6 | Stop a start that is running | partial | copies only | cancel | none | M | no further step is sent | done: a_running_start_can_be_stopped |
