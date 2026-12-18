import base64
import json
from pathlib import Path
from PIL import Image
from roomwise import automatic_video as automatic


def test_selection_preserves_two_same_class_objects_and_prefers_unclipped():
    tracks=[]
    def obj(box,confidence=.9): return dict(label='chair',bbox=box,confidence=confidence,image=str(box))
    automatic.choose([obj([0,.1,.4,.8]),obj([.6,.1,.9,.8])],tracks,0,100)
    automatic.choose([obj([.03,.1,.4,.8]),obj([.6,.1,.9,.8])],tracks,1,100)
    assert len(tracks)==2
    assert tracks[0]['image']==str([.03,.1,.4,.8])


def test_interrupted_job_is_not_requeued(tmp_path):
    job=dict(id='a'*32,status='processing',items=[{'modelUrl':'saved.glb'}])
    automatic.save(tmp_path,job)
    result=automatic.get(tmp_path,job['id'])
    assert result['status']=='failed'
    assert result['items'][0]['modelUrl']=='saved.glb'
    assert automatic.get(tmp_path,'../bad') is None


def test_pipeline_no_manual_choice_and_partial_failure(tmp_path,monkeypatch):
    frame=tmp_path/'frame.jpg';Image.new('RGB',(64,64),'white').save(frame)
    encoded='data:image/jpeg;base64,'+base64.b64encode(frame.read_bytes()).decode()
    monkeypatch.setattr(automatic.video,'start_analysis',lambda *a:'video')
    monkeypatch.setattr(automatic.video,'get_job',lambda *a:dict(status='complete',frames=[dict(url='frame.jpg',timestamp=0,sharpness=100)]))
    monkeypatch.setattr(automatic.video,'get_frame_path',lambda *a:frame)
    monkeypatch.setattr(automatic,'segment',lambda *a:{'objects':[dict(label='chair',confidence=.9,bbox=[.1,.1,.4,.8],image=encoded),dict(label='table',confidence=.9,bbox=[.6,.1,.9,.8],image=encoded)]})
    def generate(source,out):
        paths=[]
        for i in range(6):
            path=out/f'view-{i}.png';Image.new('RGB',(320,320),(i,0,0)).save(path);paths.append(path)
        return paths
    monkeypatch.setattr(automatic.zero123,'generate',generate)
    from roomwise.furniture import FurnitureService
    service=FurnitureService(tmp_path/'test.sqlite',tmp_path,auto_run=False)
    submissions=[]
    def start(identifier):
        submissions.append(identifier)
        assert service.draft(identifier)['viewTypes']==['front','back']
        return {'jobId':identifier}
    monkeypatch.setattr(service,'start_reconstruction',start)
    monkeypatch.setattr(service,'reconstruction_job',lambda identifier:dict(status='complete',modelUrl='/uploads/model.glb') if identifier==submissions[0] else dict(status='failed',error='test cloud failure'))
    job=dict(id='b'*32,status='queued',items=[])
    automatic.run(tmp_path,tmp_path/'video.mp4',service,job)
    assert job['status']=='complete'
    assert len(submissions)==2
    assert job['items'][0]['modelUrl']=='/uploads/model.glb'
    assert job['items'][1]['status']=='failed'
    assert len(job['items'][0]['views'])==6
    assert Image.open(tmp_path/'furniture'/submissions[0]/'vision_0.jpg').getpixel((0,0))[0] < 4
    service.close()


def test_api_blocks_remote_origin_and_unready_runtime(monkeypatch):
    from fastapi.testclient import TestClient
    from roomwise.main import app
    monkeypatch.setattr(automatic.zero123,'status',lambda:dict(ready=False,message='model not ready'))
    with TestClient(app) as client:
        response=client.post('/api/video/automatic',headers={'origin':'https://external.example'},files={'file':('clip.mp4',b'video','video/mp4')})
        assert response.status_code==403
        response=client.post('/api/video/automatic',files={'file':('clip.mp4',b'video','video/mp4')})
        assert response.status_code==503
        assert client.get('/api/video/automatic/invalid').status_code==404


def test_low_confidence_class_flicker_cannot_create_paid_object():
    tracks=[]
    for timestamp,label,confidence in [(0,'chair',.85),(1,'bed',.56),(2,'chair',.8)]:
        automatic.choose([dict(label=label,confidence=confidence,bbox=[.1,.1,.9,.9],image=label)],tracks,timestamp,100)
    assert len(tracks)==1
    assert tracks[0]['label']=='chair'
    assert tracks[0]['image']=='chair'
    low=[]
    automatic.choose([dict(label='bed',confidence=.56,bbox=[.1,.1,.9,.9],image='bed')],low,0,100)
    assert 'image' not in low[0]
