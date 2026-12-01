# FastMCP env var workaround

## The problem

`fastmcp call` does not propagate custom environment variables (like `ESG_DATA_DIR`)
to the MCP server subprocess it spawns. The server only sees a filtered baseline
(`PATH`, `HOME`, etc.).

This means `os.environ.get("ESG_DATA_DIR")` inside the server always returns `None`
when called through FastMCP, even if the calling process has the variable set.

## How we diagnosed it

1. Called `fastmcp call ... graph_ensure name=test` with `ESG_DATA_DIR=/tmp/x` —
   the tool returned a UUID but no JSONL file appeared in `/tmp/x`.
2. Checked the server's default data dir — the file was there instead.
3. Ran the Store directly via Python (not through FastMCP) — env var worked.
4. Conclusion: FastMCP's subprocess spawn strips custom env vars.

## Workaround used

For the `esg` server tests in `test_server.py`:

```python
import uuid
import shutil
from pathlib import Path

PROJECT_DATA = Path(__file__).parent.parent / "data"


def _clean_data():
    if PROJECT_DATA.exists():
        shutil.rmtree(PROJECT_DATA)
    PROJECT_DATA.mkdir()


@pytest.fixture(autouse=True)
def clean_before_test():
    _clean_data()
```

Each test generates unique graph names:

```python
gname = f"e2e-{uuid.uuid4().hex[:6]}"
```

This avoids collisions in the shared `data/` directory without needing env vars.

## Alternative pattern (for non-test code)

When the tool script doesn't need to go through FastMCP (e.g. `esg_log.py`),
import the Store directly and honor the env var:

```python
DATA_DIR = os.environ.get("ESG_DATA_DIR", str(Path(__file__).parent.parent / "data"))
store = Store(data_dir=DATA_DIR)
```

Run the script with `ESG_DATA_DIR=/tmp/x python3 esg_log.py ensure-graph test` —
this works because the script runs directly in the shell's subprocess, which
inherits the full environment.
