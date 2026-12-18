import base64
from io import BytesIO
import httpx
import pytest
from PIL import Image, ImageDraw
from roomwise import doubao, doubao_video as flow

def image():
    im=Image.new('RGB',(900,300),'white')
    draw=ImageDraw.Draw(im)
    for i in range(3):draw.rectangle((300*i+80,50,300*i+220,250),fill='brown')
    return im

def test_layout(tmp_path):
    assert len(doubao.split_triptych(image(),tmp_path))==3
    for im in [Image.new('RGB',(900,300),'white'),Image.new('RGB',(300,300),'brown'),Image.new('RGB',(900,300),'brown')]:
        with pytest.raises(ValueError):doubao.split_triptych(im,tmp_path)

def test_provider(tmp_path,monkeypatch):
    monkeypatch.setattr(doubao,'config',lambda:('test','https://ark.cn-beijing.volces.com/api/v3','doubao-seedream-test'))
    photo=tmp_path/'ref.jpg';image().save(photo)
    buf=BytesIO();image().save(buf,format='PNG')
    def handler(request):
        import json
        body=json.loads(request.content)
        assert body['size']=='3072x1024' and len(body['image'])==1
        return httpx.Response(200,json={'data':[{'b64_json':base64.b64encode(buf.getvalue()).decode()}]})
    assert len(doubao.generate([photo],'chair',tmp_path,transport=httpx.MockTransport(handler)))==3
    with pytest.raises(ValueError,match='401'):
        doubao.generate([photo],'chair',tmp_path,transport=httpx.MockTransport(lambda r:httpx.Response(401,json={'error':{'code':'AuthenticationError'}})))

def test_provider_limit_error(tmp_path,monkeypatch):
    monkeypatch.setattr(doubao,'config',lambda:('test','https://ark.cn-beijing.volces.com/api/v3','doubao-seedream-test'))
    photo=tmp_path/'ref.jpg';image().save(photo)
    with pytest.raises(ValueError,match='SetLimitExceeded'):
        doubao.generate([photo],'chair',tmp_path,transport=httpx.MockTransport(lambda r:httpx.Response(429,json={'error':{'code':'SetLimitExceeded'}})))
    assert not (tmp_path/'triptych.jpg').exists()

def test_selection_idempotency(tmp_path,monkeypatch):
    flow._jobs.clear()
    photo=tmp_path/'frame.jpg';image().save(photo)
    monkeypatch.setattr(flow.video,'get_job',lambda v:dict(status='complete',frames=[dict(id='frame-0',url='frame.jpg')]))
    monkeypatch.setattr(flow.video,'get_frame_path',lambda *a:photo)
    monkeypatch.setattr(flow.doubao,'status',lambda:dict(ready=True))
    calls=[]
    monkeypatch.setattr(flow._pool,'submit',lambda *a:calls.append(a))
    for frames in [[],['frame-0']*2,['../bad'],['frame-0']*6]:
        with pytest.raises(ValueError):flow.start(tmp_path,'v',frames,'chair','d'*32,None)
    identifier=flow.start(tmp_path,'v',['frame-0'],'chair','d'*32,None)
    assert flow.start(tmp_path,'v',['frame-0'],'chair',identifier,None)==identifier
    assert len(calls)==1
    with pytest.raises(ValueError):flow.start(tmp_path,'v',['frame-0'],'table',identifier,None)
    flow._jobs.clear()
    assert flow.get(tmp_path,identifier)['status']=='failed'
    assert flow.get(tmp_path,'../bad') is None

def test_pipeline(tmp_path,monkeypatch):
    from roomwise.furniture import FurnitureService
    service=FurnitureService(tmp_path/'test.sqlite',tmp_path,auto_run=False)
    submissions=[]
    def submit(identifier):
        submissions.append(identifier)
        assert service.draft(identifier)['viewTypes']==['front','right','back']
        return dict(jobId=identifier)
    monkeypatch.setattr(service,'start_reconstruction',submit)
    monkeypatch.setattr(service,'reconstruction_job',lambda i:dict(status='complete',modelUrl='/uploads/result.glb'))
    def generate(refs,target,folder):
        folder.mkdir(parents=True,exist_ok=True)
        image().save(folder/'triptych.jpg')
        return doubao.split_triptych(image(),folder)
    monkeypatch.setattr(flow.doubao,'generate',generate)
    job=dict(id='e'*32,status='queued',selection=dict(target='chair'))
    flow.run(tmp_path,[],service,job)
    assert job['status']=='complete' and len(submissions)==1
    def fail(*args):raise ValueError('invalid layout')
    monkeypatch.setattr(flow.doubao,'generate',fail)
    job=dict(id='f'*32,status='queued',selection=dict(target='chair'))
    flow.run(tmp_path,[],service,job)
    assert job['status']=='failed' and len(submissions)==1
    service.close()
