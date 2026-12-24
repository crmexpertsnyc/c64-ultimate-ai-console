# Architecture of the additions

The existing layers are unchanged ([../architecture.md](../architecture.md)). `services/platform.py` is attached as the
feature "platform" and creates the other new services on the container.

```
Files / Devices / AI Studio pages, MCP tools, plain sentences
        │  /api/machines /api/files /api/transfers /api/disks /api/sync /api/hardware /api/projects /api/agent /api/nfc
Platform ── volumes ── LocalVolume   DATA_DIR/storage
   │                 ├ FtpVolume     the Ultimate's USB/SD, over FTP
   │                 ├ SimVolume     simulator
   │                 └ TeensyVolume  TeensyROM-Web on this PC
   └ MachineCoordinator: one user of the C64 at a time, enforced in UltimateClient
```

## Rules in the code
- **Copy**: plan → write under a free name → read back → compare SHA-256 → record the location. An existing file is never
  replaced; a file that is already identical is skipped. A stopped or interrupted job can be retried.
- **Writing is off** until `HARDWARE_WRITES` is on, and only inside `HARDWARE_FOLDERS`. Nothing deletes or moves a file.
- **Blank disk**: the firmware would overwrite, so the name is checked at the plan and again just before. The plan is single use.
- **Capabilities** have four states. What was learned from real use is kept per firmware. Functions that can't be asked
  about without doing them stay "unverified".
- **Agents** read directly and otherwise file a request. Approving needs a signed-in browser session with a console
  password. A request expires after 10 minutes, works once, and is refused if the situation changed.
- **Hardware settings** are read only. Private values are replaced before they leave the service.

## New data
Tables `machines`, `machine_interfaces`, `capability_snapshots`, `storage_volumes`, `media_locations`, `transfer_jobs`,
`transfer_items`, `sync_rules`; folders `storage`, `projects`, `hardware-settings` and the files `nfc-cards.json` and `disk-plans.json` in DATA_DIR.
No existing table was changed.
