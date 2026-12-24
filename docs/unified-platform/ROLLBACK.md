# Going back

Nothing was installed or changed outside this branch, except one line in the main repository's `.git/info/exclude`
(`.claude/worktrees/`), which keeps the worktree out of its status.

- **Not merged yet:** do nothing. Your console runs from the other folder.
- **After merging:** first make a backup in the app. To go back, check out the earlier commit and restart. The earlier
  version ignores the new tables, folders and settings, so the database needs no change.
- **Only stop writing to the C64:** Files → Storage settings, turn off "Allow new files on the C64's storage".
- **Without TeensyROM:** empty the TeensyROM field there.

Files already copied to a USB stick or cartridge stay there. Delete them on the device if you want them gone.

## Complete workflows (branch `feat/complete-workflows-public`)
- Make a backup in the app first. The first start adds tables and a few columns; starting twice adds nothing (journey 1).
- Going back: check out the earlier commit and restart. 0.7.3 ignores the new tables and columns. It shows the newest save of
  a game; older versions stay in `savestates` and are seen again after an update.
- Undo without going back: merged games (game page), results of others (Compatibility, Shared), hidden items (News), a paired
  copy of the C64 program (Devices), a restored save (it is a new version, the old one stays).
- Changed settings after a crash (simulator only): the console asks at the next start and puts back only its own changes.
- `BBS_CHECKS` and `EXCHANGE_POINT` are off unless somebody turns them on.

To restore a backup by hand: stop the console, keep a copy of the data folder, unpack the backup into it, start again.
