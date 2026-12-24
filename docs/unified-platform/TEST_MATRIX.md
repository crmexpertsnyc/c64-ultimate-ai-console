# Test matrix

## Automated
```powershell
cd backend; .venv\Scripts\python -m ruff check app tests; .venv\Scripts\python -m pytest -q
cd frontend; npx tsc -b --noEmit; npx eslint .; npm test; npm run build
python scripts/api_coverage.py --check
```
The tests refuse every connection to another computer.

| Subject | Test |
|---|---|
| Policy, contract, one user at a time | `test_compatibility`, `test_reliability` |
| Volumes, copies, conflicts, retry, blank disks, sync, fake TeensyROM | `test_storage` |
| Capabilities, settings redaction, AI Studio, agent requests, NFC, sentences, old database upgrade | `test_hardware_studio_agents` |
| 59 rows, no stale names | `test_coverage` |
| Network guard | `test_network_guard` |

## In a browser, simulated C64 (2026-12-23)
Checked by hand: copy preview and copy of three files, insert in drive B, save disk, drives, capabilities, hardware settings
with snapshot and compare, input, AI Studio (error shown, fixed, loaded), an agent's request shown and blocked without a
password. Drive B chosen and inserted; a game copied and then started by itself. Files, Devices and AI Studio fit a 375-pixel phone screen.

## Speed, synthetic library
| | 1,000 games | 10,000 games |
|---|---|---|
| Machines and storage | 9 ms | 7 ms |
| Library page | 21 ms | 17 ms |
| Only on my cartridge | 27 ms | 106 ms |
| Preview favorites | 19 ms | 143 ms |
| Preview everything (first round of files) | 184 ms | 282 ms |

One run each, both at the same time, on the development PC with the simulator. Real storage adds the network.

## On real hardware
Steps 1, 2 and 4 were done on 2026-12-23 on a C64 Ultimate, firmware 1.2.1, FPGA 126, core 1.50, with a filter that let only
GET requests and FTP listings through. Steps 5 and 6 followed the same day, with writing limited to one folder and one 44-byte file, then 7 and 8,
with one create command allowed, and 9, with only key taps and the drive B commands it needs, and 10 in the same way, and 11 with one upload of a 43-byte program. Then step 3, and step 1 again with its incomplete commands
let through. The rest **has not been done**. Do it in this order, with nothing important running. Stop at the first surprise.

| # | Step | Good when | Result |
|---|---|---|---|
| 1 | Devices → Capabilities, Check again | A running game doesn't notice | Passed with a BASIC counter instead of a game: it kept counting, the drives stayed the same, and the seven incomplete commands were each rejected with 400. The two stream stops were left out because a picture was being watched |
| 2 | Devices → Hardware settings, open each group | Values match the C64's menu; passwords hidden | 20 groups read, private values hidden. Not compared with the menu on the screen |
| 3 | Devices → Input, hold a key on the C64 Screen page | The key appears and disappears | Passed: A held for a second was reported by the C64 Ultimate and seen by the C64, and gone from both after release. Typing lines as key taps works too. Run from a script, not the Devices page |
| 4 | Files, look at a USB stick that holds nothing you need | The listing is right | One stick, "USB1", with one file. Not compared with the stick itself |
| 5 | Turn on writing, copy one small PRG | "Compared, identical"; it is on the stick | Passed: folder made, file read back identical. Run from a script, not the Files page |
| 6 | Copy it again | "Already there" | Passed: compared and skipped, no write sent |
| 7 | New blank disk with a new name | Opens on the C64, 664 blocks free | Partly: a D64 was made, 174,848 bytes; read back it is formatted, named, 664 blocks free. The C64 saved to it in step 9; its own listing of the empty disk was not looked at. Run from a script |
| 8 | Make a blank disk with that same name | Refused | Passed: refused, no command sent, the disk unchanged |
| 9 | Insert the save disk in B, save from BASIC, eject, insert again | The file is still there | Passed: `SAVE "SAVETEST",9` gave no error; the program is on the disk (663 blocks free) and the disk is identical after eject and insert. Run from a script; not loaded back on the C64 |
| 10 | Drive B off, on, reset, 1571, 1541 | Drive A and the program keep going | Passed: a BASIC counter kept counting through on, reset, 1571, 1541 and off; the drive took each type and its ROM; all drives ended as they began. Drive A was on but empty, so a program loading from it was not tried. Run from a script |
| 11 | AI Studio, Load on C64 | Not started; RUN works | Passed: in memory byte for byte, not started, and RUN printed what it should. Run from a script, not the AI Studio page |
| 12 | TeensyROM: copy one PRG, start it, scan one card | The card starts it | |

### The pages themselves, with the real C64
On 2026-12-23 the new version ran beside the user's console with an empty data folder and a filter on what it could send.
- Files: the stick listed; one file copied a second time, compared and skipped. A copy that writes was not done from the page.
- Library: the test disk added from the stick, then "Insert in B" (read-only).
- Devices: eject and switch off drive B, Check again (without the stream stops), the list of settings groups, what is held down.
- AI Studio: a project made, changed and loaded. The project's name was supplied by the test, as that browser has no prompt window.
- Not used: New blank disk, New save disk, holding a key and drive reset and type from the page, and pictures and sound.

### The combined version (0.6.0 plus this work), with the real C64
On 2026-12-23, firmware 1.2.1, with an empty data folder beside the user's console. Run from scripts unless noted.
- Web directory page, "On my C64": Metal Warrior 4 downloaded, mounted, loaded and played, with the live picture.
- Next disk: the game asked for side 2, got it and went on. Fire and directions on port 2 work.
- Files: a 25-byte PRG refused while writing is off, then copied and compared, then skipped as identical.
- That PRG started straight from the stick with `run_prg`, and printed its text.
- Not used: sound, CRT, SID and MOD files, a PC joystick, and a TeensyROM.

### What the real C64 showed, and was fixed
- The stick is called USB1, not Usb0: the standard folder is now `/USB/C64Console`, on any stick.
- An empty SD slot is listed but can't be opened: it no longer counts as storage.
- SID addresses and the user interface settings were hidden as private: they are shown now.
- A 5xx answer counted as "supported": it now counts as "unknown".
- Loading a program restarts the C64 first: the question before loading, and the one for an agent's request, now say so.
- A RUN/STOP tap was too short: 8 of 37 did not stop a running BASIC program. The app now holds it for 0.15 seconds, which
  worked 37 of 37 times, tried in turns with the tap.
- A joystick tap was too short as well: a game menu missed 11 of 24. The app now holds it for 0.12 seconds, and none of 24 was missed.
- "Check again" includes a stream stop: it is refused while the picture or sound is on.

### Seen once, not explained
- One letter was lost while typing (`RUN` arrived as `RN`). It did not happen again in about 700 more keys, so typing was not changed.
