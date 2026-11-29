"""Compatibility entry point for the requested mobile_de_prob command."""

from app.providers.mobile_de_probe import main

if __name__ == "__main__":
    raise SystemExit(main())
