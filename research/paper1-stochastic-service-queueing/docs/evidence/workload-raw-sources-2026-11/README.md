# Raw external dataset provenance (copied 2026-11-11)

`data/raw/external/` is git-ignored. This bundle keeps the download provenance in git:

- `SOURCE.md`: URL, revision or tag, and download date, per dataset.
- `SHA256SUMS`: digests of the downloaded data files.

License snapshots are in `docs/evidence/workload-licenses-2026-11/`.

To verify a local copy: `cd data/raw/external/<dataset> && shasum -a 256 -c SHA256SUMS`.
