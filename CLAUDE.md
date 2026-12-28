# Open Manufacturing

Shop floor, quality and engineering changes for Odoo 19 Community. [docs/DESIGN.md](docs/DESIGN.md) is the goal and the decisions; read it first.

## Layout

| Path | What |
|---|---|
| `pan_quality/` | Points, checks, alerts on transfers. `quality_document.py` is what a transfer and an order share: which checks it needs; `quality_check_answer.py` the only way to a result; `stock_move.py` the guard |
| `pan_quality_mrp/` | The same on manufacturing and work orders |
| `pan_shop_floor/models/` | `shop_floor.py` and `shop_floor_*.py`: what the screen reads (`payload`) and the one method that books (`run`), per kind of tap |
| `pan_shop_floor/static/src/core/queue.js` | The taps that wait on the device |
| `pan_shop_floor_quality/` | Checks as steps |
| `pan_plm/models/` | `plm_snapshot.py` a version as values and what differs; `plm_change.py` the change and what is locked; `plm_change_apply.py` start and apply; `plm_approval.py`; `plm_document.py` the design files of a version, `mrp_bom_document.py` those of a bill of materials; `plm_history.py` |
| `pan_plm_quality/` | Quality steps in a change |
| `pan_shop_floor_plm/` | Suggestions from the tablet: `shop_floor.py` checks them, `plm_suggestion.py` puts them on a change |
| `docs/` | SCENARIOS (one line per expectation, how it was run), COLUMNS (Enterprise's data), screens |

## Checks

```bash
tools/ci_test.sh                  # Docker: tests, JavaScript tests in Chrome, and uninstall; four databases
RUNS=plm tools/ci_test.sh         # one of them, see the top of the script
BASE_REF=origin/main tools/ci_version_bump.sh
ruff check . && ruff format --check .             # the version in .github/workflows/ci.yml
BASE=http://127.0.0.1:8069 DB=factory node tools/e2e/run.cjs [floor trouble quality plm]   # a running Odoo, admin/admin, a fresh database
```

CI does not run the e2e script: run it by hand. `SHOTS=<folder>` makes screenshots at 1440, 1024 and 390 wide.

## Rules

- The server decides. A screen sends what the operator saw; when it is different by now, the server refuses.
- A guard is where the goods move, not on a button. Results, approvals and versions are written by our methods only; a write from
  outside is refused, and each has a test.
- A new kind of tap goes through `pan.shop.floor.run`, so that it is booked once. Green on the screen is only what the server answered.
- A method that changes a check, an order or a change takes the row lock first. Two at once is tested with two real transactions.
- Two `@api.depends` on one method do not add up: the last one wins. `watched()` makes one list.
- What a version consists of is in `plm_snapshot.py`. A field added there is in what changed, in the approvals and in the conflict check.
- Fields we add to Odoo's models carry `pan_`, our models `pan.`.
- Bump `version` in a module's `__manifest__.py` on every change to it, and update its `i18n/*.pot` and `nl.po` with new words.
- A test proves behaviour: it fails without the change. Never weaken or skip one to get green.
- A Python file stays under 500 lines.
- English for code, commits and docs. Short, standard Odoo words on the screen, no explaining sentences. No em-dashes. Public
  repository: no customer names, hosts, personal data or secrets.

## Odoo Enterprise's code

Odoo Enterprise's code is confidential: never open, search, copy, quote or
summarize it, even if you can reach it. That covers `odoo/enterprise`, `+e`
source archives, the files of an Enterprise database or container, and pieces
of it in a chat, issue or search result. The same goes for another vendor's
app for the same job.

Work from Odoo's public documentation (note the page and the date in
`docs/PARITY.md`), Community's code, OCA code within its licence and with
credit, and what users say they need. Names and types of fields in a database
that is migrated are for the migration only.

If you did see some of it: stop, change nothing in this repository, and report
what you saw. Never remove a `Claude-Session` line from a commit.
