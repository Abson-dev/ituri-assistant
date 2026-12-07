"""Test setup for the web assistant (ituri_agent, web/). The suite writes the invented export of demo/creer_demo.py to a
temporary folder and points the engine at it, so it runs on a clean checkout with no data, no R and no API key. The
accounts, chats and feedback go to a temporary folder too, and no agreement file is used: real data stay refused.
The older tests (test_ituri.py, test_sans_export.py, test_evaluation.py) set their own folders and are unaffected.
"""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
for p in (REPO, REPO / "web", REPO / "tests", REPO / "demo"):
    sys.path.insert(0, str(p))

# No key reaches the tests: every model reply is scripted.
for key in ("ANTHROPIC_API_KEY", "ITURI_AGENT_PROVIDER", "ITURI_AGENT_MODEL", "ITURI_AGENT_BASE_URL", "ITURI_AGENT_API_KEY_ENV"):
    os.environ.pop(key, None)
_root = Path(tempfile.mkdtemp(prefix="ituri_tests_"))
atexit.register(shutil.rmtree, _root, ignore_errors=True)
os.environ["ITURI_AGENT_STATE"] = str(_root / "state")
os.environ["ITURI_ACCORD"] = str(_root / "sans_accord.json")
os.environ["ITURI_SORTIES"] = str(_root / "sorties")
if "ITURI_TEST_DONNEES" in os.environ:
    os.environ["ITURI_DONNEES"] = os.environ["ITURI_TEST_DONNEES"]
else:
    import creer_demo

    os.environ["ITURI_DONNEES"] = str(creer_demo.creer(_root / "donnees" / "demo"))


@pytest.fixture(autouse=True)
def fresh_question():
    from ituri_agent import tools

    tools.begin_question()
