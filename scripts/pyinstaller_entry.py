"""PyInstaller absolute-import entrypoint for standalone CoAttend binaries."""

from neurips_network_matcher.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
