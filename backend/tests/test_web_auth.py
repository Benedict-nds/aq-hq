import pytest
from fastapi import HTTPException
from app import web_auth


def test_retired_web_service_cannot_issue_sessions():
    for operation in (web_auth.configuration, web_auth.start, web_auth.exchange):
        with pytest.raises(HTTPException) as failure:
            operation()
        assert failure.value.status_code == 410
