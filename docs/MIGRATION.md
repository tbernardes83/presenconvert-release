# Migration from prezi-converter (private RC4)

Close both applications before updating. The native package is now
`presenconvert`, with versioned `provides` and `conflicts` for the old
private package. Pacman performs the replacement in one interactive
transaction; no `pacman -Rdd`, `--overwrite` or forced removal.

The primary commands are `presenconvert`, `presenconvert-benchmark`
and `presenconvert-native-manifest`; legacy command symlinks remain.
The old desktop ID remains as a NoDisplay compatibility entry, to
support existing pinned launchers (desktop behavior varies). The
portable registration retains its old per-user desktop ID.
Legacy QSettings namespace `PreziConverter/Desktop` and
`~/.local/state/prezi-converter` deliberately remain in use by both
distributions, including RC4. No copy, move or deletion of personal
data is needed; this also avoids divergent stores on rollback.

Before migrating the private package, keep its exact package archive.
The local updater requires it and records a copy and SHA-256 before
the interactive transaction. To return to RC4, close the app, remove
the new native package with `sudo pacman -R presenconvert` (respect
dependency checks), then install the saved archive with `sudo pacman -U`.
This is manual, not automatic, and may require compatible system dependencies.
Do not downgrade system libraries or use partial updates.

The old portable release is independent; do not rebuild it merely
for the native migration. Future local builds use PresenConvert-*.AppImage.
The new portable updater retains the old storage directory and active
link, adding a new alias. Old builds and manifests remain untouched.
