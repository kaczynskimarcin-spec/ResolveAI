"""Disposable marked demo fixture for the full ITSM browser scenario."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['OPENAI_API_KEY']=''
os.environ['OPENAI_EVALUATION_ENABLED']='false'
from test_demo import DemoIntegrationTests

try:
    DemoIntegrationTests.setUpClass()
    print(json.dumps({'url':f'http://127.0.0.1:{DemoIntegrationTests.port}'}),flush=True)
    sys.stdin.readline()
finally:
    DemoIntegrationTests.doClassCleanups()
