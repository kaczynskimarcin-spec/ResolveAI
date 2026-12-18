"""Private database fixture for the browser test; exits cleanly on stdin EOF."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Even an accidental live request cannot use the developer's credential.
os.environ["OPENAI_API_KEY"] = "disabled-in-browser-tests"
from test_desk import DeskTests

try:
    DeskTests.setUpClass()
    print(json.dumps({"url": DeskTests.url}), flush=True)
    sys.stdin.readline()
finally:
    DeskTests.doClassCleanups()
