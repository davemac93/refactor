# Running the gate in CI

The gate needs three things in CI: the base branch fetched (it diffs against it), the repository's dev dependencies installed, and Python 3.8 or newer. `--ci` turns a missing tool into a failure. If the apps' tests need PostgreSQL and Redis, start them the way the existing pipeline already does.

Add one step to the existing pipeline; do not create a new pipeline next to it.

## Bitbucket Pipelines

```yaml
pipelines:
  pull-requests:
    '**':
      - step:
          name: AI quality gate
          image: python:3.12
          script:
            - git fetch origin main:refs/remotes/origin/main
            - pip install uv && uv sync --frozen
            - python3 scripts/ai/check.py --ci
```

## GitHub Actions

```yaml
jobs:
  ai-gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: astral-sh/setup-uv@v6
      - run: uv sync --frozen
      - run: python3 scripts/ai/check.py --ci
```

## GitLab CI

```yaml
ai-gate:
  image: python:3.12
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
  script:
    - git fetch origin $CI_MERGE_REQUEST_TARGET_BRANCH_NAME
    - pip install uv && uv sync --frozen
    - python3 scripts/ai/check.py --ci
```

Adjust the branch name (`main`) and the install command to the repository.
