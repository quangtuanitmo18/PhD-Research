# Full-text inbox

Place manually downloaded reports in this directory and prefix each filename with the corresponding `paper_id`, for example `P0347-windserve.pdf`.

`data/fulltext-retrieval-requests.csv` is the authoritative retrieval ledger. A file appearing here does not by itself mean that its full text has been verified. Before changing `full_text_verified` to `TRUE`, check the title, authors, year, venue, version, readable page range, and the exact evidence used in the survey.

Do not overwrite an existing file with another version. Add a version suffix such as `-arxiv`, `-author`, or `-publisher` so that the version comparison remains auditable.
