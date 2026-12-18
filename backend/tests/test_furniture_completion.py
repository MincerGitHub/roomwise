from io import BytesIO
import httpx
from PIL import Image
import pytest
from roomwise import furniture_completion as module
from roomwise.furniture_reconstruction import ReconstructionError

def photo():
    output=BytesIO();Image.new("RGB",(160,160),"brown").save(output,"JPEG");return output.getvalue()

def test_completion_uses_two_references_and_caches_result(tmp_path,monkeypatch):
    monkeypatch.setattr(module,"_config",lambda:("key","https://provider.test"))
    calls=[]
    def handler(request):
        calls.append(request)
        if request.method=="POST":
            import json
            body=json.loads(request.content)
            assert len(body["messages"][0]["content"])==3
            assert body["model"]==module.MODEL
            return httpx.Response(200,json={"choices":[{"delta":{"image":{"url":"https://output.cos.ap-guangzhou.myqcloud.com/result.jpg"}}}]})
        assert "authorization" not in request.headers
        return httpx.Response(200,content=photo())
    transport=httpx.MockTransport(handler)
    first=module.complete(photo(),photo(),tmp_path,transport=transport)
    second=module.complete(photo(),photo(),tmp_path,transport=transport)
    assert first==second and first["inferred"] and len(calls)==2
    assert list(tmp_path.rglob("target.jpg")) and list(tmp_path.rglob("context.jpg"))

@pytest.mark.parametrize("body",[{"error":{"code":"Denied","message":"not enabled"}},{"choices":[]},{"choices":[{"delta":{"image":{"url":"http://127.0.0.1/private"}}}]}])
def test_failed_completion_never_returns_original(tmp_path,monkeypatch,body):
    monkeypatch.setattr(module,"_config",lambda:("key","https://provider.test"))
    with pytest.raises(ReconstructionError):
        module.complete(photo(),None,tmp_path,transport=httpx.MockTransport(lambda request:httpx.Response(200,json=body)))
    assert not list(tmp_path.rglob("completed.jpg"))
    assert not module._lock.locked()
