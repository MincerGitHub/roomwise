"""Persistent, bounded video -> segmentation -> Zero123++ -> Hunyuan experiment."""
import base64
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import re
import threading
import time
import uuid
from PIL import Image
from . import video, zero123
from .furniture_segmentation import segment

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='automatic-video')
_lock = threading.RLock()
_jobs = {}

def save(root, job):
    directory = root/'automatic_video'/job['id']
    directory.mkdir(parents=True,exist_ok=True)
    temporary = directory/'job.tmp'
    temporary.write_text(json.dumps(job,ensure_ascii=False),encoding='utf-8')
    temporary.replace(directory/'job.json')

def get(root, identifier):
    if not re.fullmatch('[a-f0-9]{32}',identifier):
        return None
    with _lock:
        if identifier in _jobs:
            job=deepcopy(_jobs[identifier])
            if job['stage'].startswith('Zero123++'):
                for i,item in enumerate(job['items']):
                    progress=root/'automatic_video'/identifier/str(i)/'progress.json'
                    if item['status']=='processing' and progress.exists():
                        try:
                            step=json.loads(progress.read_text(encoding='utf-8'))
                            job['stage']+=f" · {step['step']}/{step['total']} 步"
                            job['progress']=.3+.65*(i+.7*step['step']/max(1,step['total']))/max(1,len(job['items']))
                        except (OSError,ValueError,KeyError):pass
            return job
        path=root/'automatic_video'/identifier/'job.json'
        if not path.is_file(): return None
        job=json.loads(path.read_text(encoding='utf-8'))
        if job['status'] in ('queued','processing'):
            job.update(status='failed',stage='任务中断',error='服务重启中断了流程；已完成的模型保留，不自动重复提交云端任务。')
            save(root,job)
        return job

def start(root, source, service, max_items=3):
    if max_items not in (1,2,3): raise ValueError('max_items must be between 1 and 3')
    with _lock:
        if any(j['status'] in ('queued','processing') for j in _jobs.values()):
            raise ValueError('CPU 正在处理另一段视频，请等待完成。')
        identifier=uuid.uuid4().hex
        job={'id':identifier,'status':'queued','stage':'等待抽帧','progress':0,'items':[],'error':None}
        _jobs[identifier]=job
        save(root,job)
    _executor.submit(run,root,source,service,job,max_items)
    return identifier

def choose(objects, tracks, timestamp, sharpness, frame_url=None):
    """Short IoU tracks avoid collapsing distinct chairs solely by class."""
    used=set()
    for obj in objects:
        bbox=obj['bbox']
        matches=[(video._iou(bbox,t['bbox']),i) for i,t in enumerate(tracks) if i not in used and timestamp-t['last']<=4.5]
        overlap,index=max(matches,default=(0,-1))
        area=max(0,bbox[2]-bbox[0])*max(0,bbox[3]-bbox[1])
        clipped=any(v<.015 for v in bbox[:2]) or any(v>.985 for v in bbox[2:])
        score=obj['confidence']*area*(1+min(sharpness,1000)/1000)*(.4 if clipped else 1)
        if overlap < (.3 if index>=0 and tracks[index]['label']==obj['label'] else .4):
            tracks.append({'label':obj['label'],'score':-1})
            index=len(tracks)-1
        track=tracks[index]
        track.update(bbox=bbox,last=timestamp)
        # Low-confidence frames can bridge a track, but cannot seed a paid model.
        # This also prevents brief chair/bed class flicker from making a new object.
        if obj['confidence']>=.65 and score>track['score']:
            track.update(label=obj['label'],score=score,image=obj['image'],sourceTimestamp=timestamp,sourceFrameUrl=frame_url)
        used.add(index)

def run(root, source, service, job, max_items=3):
    def update(**values):
        with _lock:
            job.update(values);save(root,job)
    try:
        update(status='processing',stage='自动抽帧',progress=.02)
        video_id=video.start_analysis(source,root)
        while True:
            result=video.get_job(video_id)
            if result['status']=='failed': raise ValueError(result.get('error') or '视频抽帧失败')
            if result['status']=='complete': break
            time.sleep(1)
        tracks=[]
        for i,frame in enumerate(result['frames']):
            update(stage=f"自动分割与选帧 {i+1}/{len(result['frames'])}",progress=.1+.2*i/max(1,len(result['frames'])))
            path=video.get_frame_path(video_id,Path(frame['url']).name)
            if path is None: raise ValueError('视频帧不存在')
            objects=video.segment_frame(video_id,frame['id'])['objects'] if frame.get('segmentUrl') else segment(path.read_bytes())['objects']
            choose(objects,tracks,frame['timestamp'],frame['sharpness'],frame['url'])
        selected=sorted((t for t in tracks if 'image' in t),key=lambda t:t['score'],reverse=True)[:max_items]
        if not selected: raise ValueError('没有检测到可分割物品，请拍摄更清楚、遮挡较少的视频。')
        update(items=[{'label':t['label'],'status':'queued'} for t in selected],notice='实验最多处理三件；短时跟踪可能重复识别同一物品。生成视图包含 AI 推测，不提供真实尺寸。')
        for i,track in enumerate(selected):
            item=job['items'][i]
            directory=root/'automatic_video'/job['id']/str(i)
            directory.mkdir(parents=True,exist_ok=True)
            source_image=directory/'source.jpg'
            source_image.write_bytes(base64.b64decode(track['image'].split(',',1)[1]))
            item.update(status='processing',sourceUrl=f"/uploads/automatic_video/{job['id']}/{i}/source.jpg")
            try:
                update(stage=f'Zero123++ CPU 多视角生成 · {i+1}/{len(selected)}',progress=.3+.65*i/len(selected))
                views=zero123.generate(source_image,directory)
                item['views']=[f"/uploads/automatic_video/{job['id']}/{i}/{v.name}" for v in views]
                identifier=uuid.uuid4().hex
                photos=root/'furniture'/identifier
                photos.mkdir(parents=True)
                # Opposite azimuths, different elevations: explicitly approximate.
                for slot,index in enumerate((1,4)):
                    image=Image.open(views[index]).convert('RGB')
                    image.save(photos/f'photo_{slot}.jpg',quality=95)
                    image.save(photos/f'vision_{slot}.jpg',quality=95)
                urls=[f'/uploads/furniture/{identifier}/photo_{s}.jpg' for s in range(2)]
                service.create_local(identifier,urls,['front','back'])
                item['draftId']=identifier
                with service.connect() as connection:
                    draft=service.get(connection,'furniture_drafts',identifier)
                    draft['automaticVideo']={'jobId':job['id'],'aiGeneratedViews':True,'sourceTimestamp':track.get('sourceTimestamp'),'sourceFrameUrl':track.get('sourceFrameUrl'),'mapping':'Zero123++ indices 1/4 -> approximate front/back; azimuth 90/270, elevation -10/20'}
                    draft['properties']['label']=track['label']
                    service.put(connection,'furniture_drafts',draft)
                update(stage=f'混元建模 · {i+1}/{len(selected)}',progress=.3+.65*(i+.7)/len(selected))
                task=service.start_reconstruction(identifier)
                item['reconstructionJobId']=task['jobId']
                update()
                while True:
                    result=service.reconstruction_job(task['jobId'])
                    if result['status'] in ('complete','failed'): break
                    time.sleep(2)
                if result['status']=='failed': raise ValueError(result.get('error') or '混元建模失败')
                item.update(status='complete',modelUrl=result['modelUrl'])
            except Exception as exc:
                item.update(status='failed',error=str(exc)[:500])
            update()
        successes=sum(item['status']=='complete' for item in job['items'])
        update(status='complete' if successes else 'failed',stage=f'完成 {successes}/{len(selected)} 件',progress=1,error=None if successes else '本次物品均未完成，详情见各物品错误。')
    except Exception as exc:
        update(status='failed',stage='流程失败',error=str(exc)[:500])
