"""Minimal stand-in so test helper modules import inside the image (no pytest there)."""
class _Any:
    def __getattr__(self, name): return _Any()
    def __call__(self, *a, **k):
        if len(a) == 1 and callable(a[0]) and not k: return a[0]
        return _Any()
mark = _Any()
def fixture(*a, **k):
    if len(a) == 1 and callable(a[0]) and not k: return a[0]
    return lambda f: f
def __getattr__(name): return _Any()
