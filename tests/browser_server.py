"""Disposable database + server for browser tests: desk, demo or pilot. Exits cleanly on stdin EOF."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Even an accidental live request cannot use the developer's credential.
os.environ["OPENAI_API_KEY"] = "disabled-in-browser-tests"
os.environ["OPENAI_EVALUATION_ENABLED"] = "false"
kind = sys.argv[1]
if kind == "desk":
    from test_desk import DeskTests as fixture
elif kind == "demo":
    from test_demo import DemoIntegrationTests as fixture
elif kind == "pilot":
    from test_pilot import PilotTests as fixture
else:
    raise SystemExit("Unknown fixture: " + kind)

try:
    fixture.setUpClass()
    if kind == "pilot":
        fixture("test_authentication_csrf_roles_and_private_tools").setUp()
        url = fixture.origin
    else:
        url = fixture.url if kind == "desk" else f"http://127.0.0.1:{fixture.port}"
    print(json.dumps({"url": url}), flush=True)
    sys.stdin.readline()
finally:
    fixture.doClassCleanups()
