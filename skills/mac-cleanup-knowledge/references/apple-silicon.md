# Apple Silicon (arm64)

- Homebrew prefix is normally `/opt/homebrew`. A `/usr/local/Cellar` beside it is usually an old Intel Homebrew from a migration: check nothing still uses it before removing it by hand.
- Rosetta's translation cache lives in `/var/db/oah`. macOS protects and manages it; leave it alone.
- A terminal running under Rosetta reports `x86_64` from `uname -m`. The plugin checks `sysctl.proc_translated` to get the real hardware.
- Docker Desktop uses the same `Docker.raw` location as on Intel.
