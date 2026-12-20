# Simple code rules

This file defines "simple" for this repository. `scripts/ai/check.py` enforces section 1; review (`simplify-review`) checks the rest. When this file and `docs/ai/reference.md` disagree, follow the reference code and fix this file.

## 1. Limits (enforced)

| Measure | Limit for new code | Code recorded in the baseline |
|---|---|---|
| Cognitive complexity per function | 15 | may not get worse |
| Lines per function | 60 | may not get worse |
| Arguments per function, without `self`/`cls` | 5 | may not get worse |
| Code lines per file | 400 | may not grow |
| Lint findings per file and rule | no new ones | may not grow |
| Imports between apps, or from shared code into an app | none | may not grow |

To bring a function under a limit, extract named helpers and return early. Do not add classes or layers to do it.

## 2. Write only what the task needs

Coding agents add five kinds of unrequested code. Add none of them unless the task asks:
1. Tests for behavior you did not change.
2. Rewrites of working code: a new algorithm, new control flow, renamed variables.
3. The same change in other places "for consistency".
4. Defensive code: validation, guards, try/except and logging for situations that cannot happen.
5. Docstrings, comments and README changes.

## 3. Structure

- Functions first. Use a class only for state that several functions share, or where a library needs one (Pydantic and SQLAlchemy models).
- No abstraction without three real users: no base classes, ABCs, Protocols, factories, registries, managers or wrappers with one implementation.
- Name modules after what they hold (`invoices.py`, `queries.py`). Inside an app there is no `utils.py`, `helpers.py`, `common.py` or `misc.py`.
- At most three levels of nesting. Return early instead of nesting.

Bad:

```python
class BaseRepository(ABC):
    @abstractmethod
    def get(self, item_id: int): ...


class InvoiceRepository(BaseRepository):
    def __init__(self, session: Session):
        self.session = session

    def get(self, item_id: int):
        return self.session.get(Invoice, item_id)
```

Good:

```python
def get_invoice(session: Session, invoice_id: int) -> Invoice | None:
    return session.get(Invoice, invoice_id)
```

## 4. FastAPI routes

- A route parses the input, calls one service function and returns its result. No business rules, no SQL, no try/except in routes.
- Use `Depends` only for request-scoped resources: database session, current user, settings. No dependency-injection containers.
- One Pydantic model per API contract (`InvoiceCreate`, `InvoiceOut`); set `response_model`.
- Turn domain errors into HTTP errors in one exception handler, not in every route.

```python
SessionDep = Annotated[Session, Depends(get_session)]


@router.post("/invoices", response_model=InvoiceOut, status_code=201)
def create_invoice(payload: InvoiceCreate, session: SessionDep) -> Invoice:
    return service.create_invoice(session, payload)
```

## 5. Business logic

- Plain functions that take what they need as arguments (session, data, settings) and return values.
- No module-level mutable state and no hidden globals.
- One transaction per service call, committed in one place.

## 6. PostgreSQL

- An app's SQL lives in one module (for example `queries.py`) or next to the one service function that uses it; never in routes.
- No queries in loops (N+1): load related rows with a join or one `IN` query.
- Always bind parameters; never build SQL with f-strings.
- Paginate or stream large results; never load a whole table.
- Migrations follow `docs/ai/environment-mk8s.md`: expand, deploy, contract.

## 7. Redis

- Use Redis only for state shared between replicas: cache, locks, rate limits, queues.
- Every key starts with the app name and has a TTL: `redis.set(f"invoices:pdf:{invoice_id}", data, ex=300)`.
- Add a cache only for a measured slow path, and put the measurement in the pull request.
- Build an app's keys in one place.

## 8. Errors and logging

- Catch an exception only where you can handle it. `except Exception` belongs only at a process boundary (worker loop, job entry point), where you log it with context and then continue or exit on purpose.
- No try/except that only logs and re-raises.
- No checks for states that types or database constraints already rule out.
- Validate input once, at the edge (Pydantic); do not validate it again in services.
- Structured logs: `logger.info("invoice created", extra={"invoice_id": invoice.id})`. No `print`.

## 9. Configuration

- One settings class per app (pydantic-settings), created once and passed in or provided with `Depends`.
- No `os.getenv` outside the settings module. No default values for secrets.

## 10. Async

- Use `async def` only for functions that await I/O.
- Never call blocking code (`requests`, `time.sleep`, a sync database driver, heavy CPU work) inside `async def`. Use a plain `def` route; FastAPI runs it in a thread pool.

## 11. Names and comments

- Names say what the code does. Comments say only why: a constraint, a ticket, a workaround.
- No commented-out code, no comments that repeat the code, no docstrings that restate the signature.

## 12. Tests

- Test behavior through the public interface: HTTP endpoints and service functions.
- Use real PostgreSQL and Redis (docker compose); mock only systems outside this repository.
- One test per behavior. A bug fix comes with one test that fails before the fix.
- Never edit an existing test to make it pass. Characterization tests are frozen while a refactor runs.

## 13. Code shared between apps

- Two copies of a small piece of code are fine. On the third copy, move it to shared code.
- Shared code holds infrastructure only: settings base, database session, Redis client, logging setup, an HTTP client with timeouts.
- Shared code never imports an app, and apps never import each other (enforced).
