# Your games on the C64 itself

`Devices > C64 program` makes a small program for the C64: favorites, recently played and all games (up to 250), with search,
details and Play. Keyboard, or a joystick in port 2.

| Key | What it does |
|---|---|
| Up, down | choose |
| Left, right | page |
| Return, space, fire | open; again: play |
| Del, left arrow, joystick left | back |
| F1 / F3 / F5 / F7 | favorites / recent / all / search |
| Q, Run/Stop | back to BASIC |

## How Play works
The program does not use the network. It leaves an 18-byte note at `$033C`: `RPLT`, version 1, a key of 8 bytes, 1 (asking), a number of
2 bytes, the position of the game in its list, and a check byte. While the console waits, it reads these bytes every 2 seconds
through the normal memory-read call of the firmware, and starts the game the way the Play button does.

* The console waits only after you started the program from it or pressed "Wait for a request": 2 hours at most, and only until
  something else starts on the C64.
* The key is made for one copy. The console keeps only its SHA-256. The copy ends after its days, or when you press Stop.
* A request can only name a position in the list of that copy. The same number counts once. Two starts are 5 seconds apart or more.
* Nobody answers (console off, copy stopped, not waiting): after about 20 seconds the program says so. The lists always work.
* The program and the console never write settings, ROMs or boot files. To remove it, delete the .prg.

## Build
Source: `backend/app/data/c64client.asm`. The console's own assembler builds it, so no other tool is needed:

```
cd backend
python -m app.library.c64client example.prg
```

The command prints the size, the last address and the SHA-256. The same list always gives the same file.

Memory: code about 2.1 KB from `$0801`; 96 bytes per game behind it; 250 games end below `$7000`. BASIC ROM starts at `$A000`.

## What was tested
* `tests/test_native.py` runs the program on a 6502 written for the tests, with stand-ins for the two ROM routines it uses.
* In VICE x64sc, the emulator that comes with the console: lists, joystick, details, a copy for looking only, and back to BASIC (2026-12-24).
* On a real C64 Ultimate: not yet. See the hardware test sheet.
