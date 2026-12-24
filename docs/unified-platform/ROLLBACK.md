# Going back

Nothing was installed or changed outside this branch, except one line in the main repository's `.git/info/exclude`
(`.claude/worktrees/`), which keeps the worktree out of its status.

- **Not merged yet:** do nothing. Your console runs from the other folder.
- **After merging:** first make a backup in the app. To go back, check out the earlier commit and restart. The earlier
  version ignores the new tables, folders and settings, so the database needs no change.
- **Only stop writing to the C64:** Files → Storage settings, turn off "Allow new files on the C64's storage".
- **Without TeensyROM:** empty the TeensyROM field there.

Files already copied to a USB stick or cartridge stay there. Delete them on the device if you want them gone.

To restore a backup by hand: stop the console, keep a copy of the data folder, unpack the backup into it, start again.
