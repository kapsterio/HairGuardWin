"""Allow running HairGuard via `python -m hairguard`."""

from hairguard.app import main

if __name__ == "__main__":
    raise SystemExit(main())
