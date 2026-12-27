# Contributing

Thanks for helping make QA Sentinel sharper.

1. Fork, branch, and keep changes dependency-free (Python 3.9+ stdlib only).
2. Every new rule or technique needs a test that fails without it and
   passes with it — and a clean-input test proving no false positive.
3. Findings must carry severity, exact evidence, source, and a concrete fix.
4. Run `python3 -m unittest -v` before opening a PR.
5. Never add a rule that accuses; rules ask for verification or labelling.
