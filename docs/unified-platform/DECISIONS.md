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
