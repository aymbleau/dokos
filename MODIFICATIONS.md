# MODIFICATIONS

This repository is an unaltered-history import of Dokos (dokos/dokos) (GNU GPL v3) carrying a small number of changes
made for a private Frappe Cloud bench ("Wellness Studio OS"). This file is the visible notice
of modification required by GPL v3 section 5(a). The licence of the whole work is unchanged (see `license.txt`).

Branch: `v5-frappe-cloud`. Base: upstream commit `cc2daea758` (v5.62.0).
Our changes are listed below with their dates; `git diff cc2daea758..v5-frappe-cloud` shows them exactly.
No synchronisation with the upstream repository has been made since the base commit.

| Date | Commit | File | Change |
|---|---|---|---|
| 2026-12-01 | 5a41b23e44 | pyproject.toml | Static `version = "16.62.0"` for Frappe Cloud validation |
| 2026-12-02 | dea2bf7970 | pyproject.toml | `holidays>=0.87,<0.110` (0.110+ requires python-dateutil>=4, which Dodock pins to 2.9) |

The version deployed for Wellness Studio OS is identified by the Git tag `wso-ref-2026-12-02`.
