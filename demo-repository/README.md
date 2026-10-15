# Curated Analysis Demo

This repository is bundled into the public demo container. Its Python files
are analyzed statically and are never executed.

- `clean_example.py` is syntactically valid and has no expected findings.
- `quality_findings.py` contains an unused import for the quality scanner.
- `syntax_error.py` contains an intentional syntax error for the parser.