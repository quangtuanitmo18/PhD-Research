# Pre-registration snapshot of Paper 1 / Paper A (2026-11-13)

Purpose: a fixed archive of the study design as it stood before any scientific GPU run, to be
deposited with a public time stamp. The repository is private, so its commit dates cannot be
checked by a reviewer; a public deposit of this archive (or of its SHA-256) can.

**Status: built and verified locally. NOT deposited anywhere.** Depositing is the researcher's
action (it needs their account and cannot be undone).

## Contents

| File | What it is |
|---|---|
| `paper1-preregistration-snapshot-0a9d954.zip` | `git archive` of the paths below at commit `0a9d95436cf3df3ae93caada4fe7eff2c117d7e9` (`main`, committed 2026-11-12T22:03:52+03:00). 35 files. |
| `SHA256SUMS` | SHA-256 of each of the 35 files, computed from the git blobs of that commit. |

SHA-256 of the archive:
`d1ca5c57c93f6ffc01c78bfe506b6946d9fbab4fd9bb0b26c686df898c07ce76`

Paths archived (relative to the repository root, under
`research/paper1-stochastic-service-queueing/`):

- `docs/specs/2026-09-16-paper1-research-design.md` (research questions, permitted claims,
  metrics, adequacy thresholds of §16)
- `docs/specs/2026-11-09-paper1-workload-dataset-design.md`
- `docs/plans/2026-11-10-paper1-workload-dataset-plan.md` (hypotheses H1–H3, falsification F1–F3)
- `docs/decisions/` as committed (24 records)
- `configs/nvidia-campaign-v2-{main,dev,final,pilot}.toml` and
  `configs/nvidia-campaign-v3-{main,dev,final,pilot}.toml`

## Verified by running (2026-11-13)

- Extracting the archive and running `shasum -a 256 -c SHA256SUMS` gives 35 of 35 `OK`.
- The tracked files on these paths in the working tree are identical to the commit
  (`git diff --quiet HEAD`).

Rebuild from the repository root (bash):

```bash
P=research/paper1-stochastic-service-queueing; C=0a9d95436cf3df3ae93caada4fe7eff2c117d7e9
git archive --format=zip -o snapshot.zip $C -- $P/docs/specs/2026-09-16-paper1-research-design.md \
  $P/docs/specs/2026-11-09-paper1-workload-dataset-design.md \
  $P/docs/plans/2026-11-10-paper1-workload-dataset-plan.md $P/docs/decisions \
  $P/configs/nvidia-campaign-v2-{main,dev,final,pilot}.toml $P/configs/nvidia-campaign-v3-{main,dev,final,pilot}.toml
```

The per-file hashes in `SHA256SUMS` are the stable check. Whether the rebuilt zip is
byte-identical was not tested and may depend on the git version.

## What this snapshot does NOT fix

A reader of the deposit must be told this, otherwise the time stamp claims more than it covers:

1. **Records still in draft at this commit:** `2026-11-12-paper1-pre-slice-conditional-rules.md`
   and `2026-11-11-paper1-degeneration-detector.md` are marked DRAFT.
2. **Values that depend on DEVELOPMENT data:** the WP5 Q1-state contract is signed but not
   frozen (`K` origin, state support, kernel); MIX2 composition is frozen only after the
   pilot / DEVELOPMENT TRAIN runs.
3. **Not committed on 2026-11-13, so not in the archive:** the drafts dated 2026-11-13 in
   `docs/decisions/` (headline display items, isolated-cell sample sizes, MIX2 weights
   freeze) and the real-prompt slice itself (no labels yet).
4. **Not included on purpose:** the manuscript draft (it names the supervisor as co-author;
   depositing it needs his consent), source code, releases, raw or interim data.
5. The files contain local filesystem paths and chat quotations used as sign-off evidence.
   Read the archive before making it open.

Because of points 1–3 this is version 1. A second deposit is due before the DEVELOPMENT
collection starts (after the slice, MIX1 freeze and the 2026-11-13 drafts are signed and
committed), and a third before FINAL is opened (WP5 frozen, MIX2 frozen, evaluation manifest).

## How to deposit (researcher)

Either option gives a public date; choose one before renting the GPU.

- **Repository with a DOI, files under restricted access or embargo** (Zenodo or OSF
  registration): the record's date and metadata are public, the files can stay closed until
  the paper is submitted. Put the archive SHA-256 above in the public description so the
  closed files are bound to the public record. Check the current access options on the site
  when uploading; they were not verified for this note.
- **Hash-only time stamp:** publish only the SHA-256 (for example through a public
  time-stamping service). Nothing about the design becomes public. Weaker for a reviewer,
  because the content must be disclosed later and matched against the hash.

After depositing, record the identifier (DOI or proof file) and the date in a short decision
record in `docs/decisions/`, and cite it in the manuscript's methodology section.
