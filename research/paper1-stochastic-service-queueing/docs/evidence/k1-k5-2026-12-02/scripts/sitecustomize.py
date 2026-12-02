"""K4 scratch: map native thread ids to Python thread names and targets (SLOWFS_THREADS), for slowfs.so's log."""
import os
import threading

_PATH = os.environ.get("SLOWFS_THREADS")


def _log(name, target):
    if not _PATH:
        return
    try:
        with open(_PATH, "a", encoding="utf-8") as fh:
            fh.write(f"{os.getpid()} {threading.get_native_id()} {name!r} {target}\n")
    except OSError:
        pass


if _PATH:
    _log("MainThread", "main")
    _orig = threading.Thread._bootstrap_inner

    def _inner(self):
        tgt = getattr(self, "_target", None)
        desc = getattr(tgt, "__qualname__", None) or type(self).__qualname__
        mod = getattr(tgt, "__module__", "") or type(self).__module__
        _log(self.name, f"{mod}.{desc}")
        return _orig(self)

    threading.Thread._bootstrap_inner = _inner
