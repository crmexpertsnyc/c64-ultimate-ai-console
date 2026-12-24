# Compatibility

Tried on real hardware, a C64 Ultimate with firmware 1.2.1: capabilities, settings, USB listing, copying one small file, making a blank D64, typing, holding a key, saving to that disk in drive B, drive B power, reset and type, and loading a program without starting it. "Expected" comes from firmware documents and earlier notes in
[../firmware-compatibility.md](../firmware-compatibility.md). Devices → Capabilities shows what your own C64 answers.

| | C64 Ultimate 1.1.0 | C64 Ultimate 1.2.x | Ultimate 64 family | TeensyROM |
|---|---|---|---|---|
| Copy files | expected, needs the FTP service on | works on 1.2.1 (one small file), needs the FTP service on | expected, needs the FTP service on | through TeensyROM-Web |
| Blank disks | unverified | D64 works on 1.2.1; other formats unverified | documented | no |
| Drive control | expected | expected | documented | no |
| What is held down | no | works on 1.2.1 | documented | no |
| Read hardware settings | expected | seen on 1.2.1 | documented | no |
| Load without starting | expected | expected | documented | no |
| Start from its own storage | with "Insert in A/B" | with "Insert in A/B" | with "Insert in A/B" | yes |

- The firmware description used (GideonZ/1541ultimate) is for the Ultimate 64 family. For Commodore's firmware it is a hint.
- A copy to a TeensyROM can reset the C64, so it asks first and is never automatic. It is refused while the cartridge's
  auto-launch is on.
- NFC cards need TeensyROM firmware 0.7 or newer.
- Works on Windows without administrator rights, Docker or another computer.
