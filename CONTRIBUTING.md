# Contributing

Use synthetic or explicitly cleared fixtures. Keep personal documents, model files, transcripts, session links and output copies out of commits.

1. Read [the module contracts](OWNERSHIP.md) and reproduce the issue on a small fixture.
2. Cover the behavior with a regression test. For coordinates, check the intended pixels and an unaffected region. For PDF changes, inspect both a render and the searchable text.
3. Run the checks in [the README](README.md). If you change the OCR pipeline, also run the live sample and document the actual result.
4. Describe limitations in the pull request. Include the selected runtime and any hardware you tested.

The saved OCR fixture belongs to the bundled PNG. Changing that sample requires recording new readings, updating its fingerprint, reviewing the expected image and adapting the region checks.
