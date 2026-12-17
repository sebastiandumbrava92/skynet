# Desktop packaging

This directory contains the PyInstaller configuration for a standalone Skynet
application.

## Build

```bash
python -m pip install -e ".[release]"
packaging/build_bundle.sh
```

Output: `dist/Skynet/`. Run `dist/Skynet/Skynet` on Linux/macOS or
`dist/Skynet/Skynet.exe` on Windows.

The build uses `launcher.py` as the frozen entry point and `skynet.spec` as the
PyInstaller configuration. The bundle is a one-directory build; keep the whole
folder together when distributing it.

## Platform notes

- Build on the target platform; PyInstaller does not cross-compile.
- The app sets its own window and tray icon from the brain mark. To give the
  executable a file icon, convert the mark to `.ico`/`.icns` and add
  `icon="..."` to `EXE(...)`.
- macOS one-directory output is not a signed `.app`. Add a `BUNDLE(...)` target
  and sign/notarize it for distribution.
- Test on a clean machine. Qt plugin or platform-library issues usually appear
  only outside the development environment.
- Bundle size is dominated by Qt. Remove `upx=True` if UPX is unavailable or not
  desired.

See [../docs/distribution.md](../docs/distribution.md) for the full release
checklist.
