"""LLM calls are logged once, by llm-gateway-service, attributed via resolve_provider's
tool_name. The tool itself must not write its own processing_log row for them."""

import json
import os
from unittest.mock import patch

import duckdb
from local_first_common.testing import MockProvider

from resume_manager.generate import tailor as tailoring
from resume_manager.intake import collect as collecting

CONTENT = {"profile": {}, "jobs": [], "skills": [], "education": [], "volunteer": [], "extras": []}


def _resume_manager_rows() -> int:
    path = os.environ["LOCAL_FIRST_TRACKING_DB"]
    if not os.path.exists(path):
        return 0
    con = duckdb.connect(path)
    try:
        tables = {t[0] for t in con.execute("SHOW TABLES").fetchall()}
        if "processing_log" not in tables:
            return 0
        return con.execute("SELECT count(*) FROM processing_log WHERE tool_name = 'resume-manager'").fetchone()[0]
    finally:
        con.close()


def test_tailor_resolves_provider_with_tool_name():
    mock = MockProvider(response=json.dumps({"role": "x", "jobs": []}))
    with patch.object(tailoring, "resolve_provider", return_value=mock) as resolve:
        tailoring.tailor("some JD", CONTENT)
    assert resolve.call_args.kwargs["tool_name"] == "resume-manager"


def test_collect_resolves_provider_with_tool_name():
    mock = MockProvider(response=json.dumps({"entries": []}))
    with patch.object(collecting, "resolve_provider", return_value=mock) as resolve:
        collecting.collect("some notes", CONTENT)
    assert resolve.call_args.kwargs["tool_name"] == "resume-manager"


def test_llm_calls_are_not_double_logged_by_the_tool():
    before = _resume_manager_rows()
    tailoring.tailor("some JD", CONTENT, provider=MockProvider(response=json.dumps({"role": "x", "jobs": []})))
    assert _resume_manager_rows() == before
