import httpx
import pytest
from roomwise.furniture_reconstruction import _response_body, ReconstructionError

@pytest.mark.parametrize("status", [200, 400])
def test_business_error_is_not_mistaken_for_missing_job_id(status):
    response = httpx.Response(status, json={"error": {"code": "InvalidParameter", "message": "Invalid image"}})
    with pytest.raises(ReconstructionError, match="InvalidParameter.*Invalid image"):
        _response_body(response)

def test_successful_submission_keeps_job_id():
    assert _response_body(httpx.Response(200, json={"id": "123"}))["id"] == "123"
