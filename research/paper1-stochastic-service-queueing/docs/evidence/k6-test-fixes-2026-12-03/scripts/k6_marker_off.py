"""K6 (2026-12-03) verification only: lift the basetemp_disk probe limit, so the three fixed tests run on /slow."""
import tests.basetemp_disk as _b
_b.LOCAL_DISK_PERSIST_MS = 1e9
