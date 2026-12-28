"""Disposable authenticated browser fixture. Operational databases are never used."""
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_pilot import PilotTests

try:
    PilotTests.setUpClass()
    fixture=PilotTests('test_authentication_csrf_roles_and_private_tools')
    fixture.setUp()
    print(json.dumps({'url':PilotTests.origin}),flush=True)
    sys.stdin.readline()
finally:
    PilotTests.doClassCleanups()
