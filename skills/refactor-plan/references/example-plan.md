# Refactor plan: invoices app

- Plan: invoices-2027-01
- Scope: `apps/invoices`
- Goal: Make the invoices app easy to review: delete dead code, replace the single-implementation service class with functions, and bring every function under the limits.
- Executor: standard
- Reference: `docs/ai/reference.md`
- Base commit: 3f2c1ab
- Frozen: `apps/invoices/tests/characterization/**`
- Status: active

## Target shape

- `router.py`: thin FastAPI routes; each validates input and calls one service function.
- `service.py`: plain functions with the business rules; no classes.
- `queries.py`: all SQL of the app.
- `schemas.py`: Pydantic models for the API only.
- No `managers/`, `base.py` or `utils.py`.

## Baseline

| Metric | Value |
|---|---|
| Code lines | 2140 |
| Functions over limits | 9 (max cognitive complexity 31) |
| Lint findings | 57 |
| Imports across app boundaries | 1 (`apps/invoices/sync.py -> payments`) |

## Roadmap

| Section | Title | Status |
|---|---|---|
| S0 | Safety net | done |
| S1 | Delete dead code | in-progress |
| S2 | Replace InvoiceService with functions | todo |
| S3 | Split the sync job | outline |

## S0: Safety net

- Goal: Pin the current behavior of the invoices API with characterization tests before any change.
- Status: done
- Review: standard

### S0.T1: Add characterization tests for the invoices API

- Status: done
- Goal: Record what GET /invoices/{id} and POST /invoices return today, as tests.
- Files: `apps/invoices/tests/characterization/test_invoices_api.py` (new)
- Budget: 80
- Steps:
  1. Create the test file and use the `client` fixture from `apps/invoices/tests/conftest.py`.
  2. For GET /invoices/{id}, add one test for an existing invoice and one for a missing id; assert the exact status code and JSON body the endpoint returns today.
  3. For POST /invoices, add one test with a valid payload and one without `customer_id`; assert the exact status code and JSON body.
- Do not: change any other file; fix bugs you notice (write them under Result instead).
- Verify: `uv run pytest -q apps/invoices/tests/characterization`
- Done when: the 4 new tests pass on the unchanged code.
- Stop if: an endpoint needs an external service that the test setup does not provide.
- Result: 4 tests added. Bug kept as is: POST without customer_id returns 500 instead of 422.

## S1: Delete dead code

- Goal: Remove code that nothing calls, so the later sections touch less code.
- Status: in-progress
- Review: standard

### S1.T1: Delete the unused InvoiceExporter class

- Status: done
- Goal: Remove `InvoiceExporter` and its module, which have no callers.
- Files: `apps/invoices/exporter.py`, `apps/invoices/__init__.py`
- Budget: 80
- Steps:
  1. Run `git grep -n "InvoiceExporter" -- apps libs` and confirm the only hits are in `apps/invoices/exporter.py` and one import line in `apps/invoices/__init__.py`.
  2. Delete `apps/invoices/exporter.py`.
  3. In `apps/invoices/__init__.py`, delete the line `from .exporter import InvoiceExporter`.
- Do not: delete or reorder anything else in `__init__.py`.
- Verify: `python3 scripts/ai/check.py`
- Done when: `git grep -n "InvoiceExporter"` prints nothing and the check passes.
- Stop if: step 1 finds any other caller.
- Result: code lines 2140 -> 1976; check passed.

### S1.T2: Delete the unused retry decorator

- Status: todo
- Goal: Remove `retry_on_db_error` from `apps/invoices/db.py`; nothing uses it.
- Files: `apps/invoices/db.py`
- Budget: 40
- Steps:
  1. Run `git grep -n "retry_on_db_error" -- apps libs` and confirm the only hit is its definition in `apps/invoices/db.py`.
  2. Delete the function `retry_on_db_error`.
  3. Delete `import functools` from `apps/invoices/db.py` if `git grep -n "functools" -- apps/invoices/db.py` shows no other use.
- Do not: change `get_session` or any other function in the file.
- Verify: `python3 scripts/ai/check.py`
- Done when: `git grep -n "retry_on_db_error"` prints nothing and the check passes.
- Stop if: step 1 finds a caller.
- Result:

## S2: Replace InvoiceService with functions

- Goal: Replace the single-implementation `InvoiceService` class with module-level functions, as in the reference app's `service.py`.
- Status: todo
- Review: human

### S2.T1: Turn InvoiceService.get_invoice into a function

- Status: todo
- Goal: Move the body of `InvoiceService.get_invoice` into the function `get_invoice(session, invoice_id)`.
- Files: `apps/invoices/service.py`, `apps/invoices/router.py`
- Budget: 60
- Steps:
  1. In `apps/invoices/service.py`, add `def get_invoice(session: Session, invoice_id: int) -> Invoice | None:` with the body of `InvoiceService.get_invoice`, where `self.session` becomes `session`.
  2. Delete the method `InvoiceService.get_invoice`.
  3. In `apps/invoices/router.py`, in `read_invoice`, replace `InvoiceService(session).get_invoice(invoice_id)` with `service.get_invoice(session, invoice_id)`.
  4. Add `from apps.invoices import service` to `apps/invoices/router.py` if `git grep -n "import service" -- apps/invoices/router.py` prints nothing.
- Do not: change other methods of `InvoiceService`, the route path or the response model.
- Verify: `uv run pytest -q apps/invoices/tests` and `python3 scripts/ai/check.py`
- Done when: the characterization tests pass unchanged and `git grep -n "get_invoice(" -- apps/invoices` shows only the definition and the call in `read_invoice`.
- Stop if: `git grep` finds a call to `get_invoice` outside `apps/invoices/router.py`.
- Result:

### S2.T2: Turn InvoiceService.create_invoice into a function and delete the class

- Status: todo
- Goal: Move `InvoiceService.create_invoice` into the function `create_invoice(session, payload)` and delete the then empty class.
- Files: `apps/invoices/service.py`, `apps/invoices/router.py`
- Budget: 70
- Steps:
  1. In `apps/invoices/service.py`, add `def create_invoice(session: Session, payload: InvoiceCreate) -> Invoice:` with the body of `InvoiceService.create_invoice`, where `self.session` becomes `session`.
  2. Delete the class `InvoiceService`; after S2.T1 it holds only `__init__` and `create_invoice`.
  3. In `apps/invoices/router.py`, in `create_invoice_route`, replace `InvoiceService(session).create_invoice(payload)` with `service.create_invoice(session, payload)`.
  4. Delete the import of `InvoiceService` from `apps/invoices/router.py`.
- Do not: rename `create_invoice_route`; change validation, status codes or the commit inside the function.
- Verify: `uv run pytest -q apps/invoices/tests` and `python3 scripts/ai/check.py`
- Done when: `git grep -n "InvoiceService"` prints nothing and the characterization tests pass unchanged.
- Stop if: the class has methods other than `__init__` and `create_invoice` when you start.
- Result:

## S3: Split the sync job

- Goal: Break `sync_invoices` (cognitive complexity 31) into fetch, map and save functions, and remove the import of the payments app.
- Status: outline
- Review: human
