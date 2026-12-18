"""Subprocess boundary keeps the legacy diffusion stack out of the web server."""
import os
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / 'runtime/zero123-env/Scripts/python.exe'
MODEL = ROOT / 'artifacts/zero123plus-v1.2'

def status():
    ready = PYTHON.is_file() and (PYTHON.parent.parent / '.roomwise-ready').is_file() and (MODEL / '.roomwise-ready').is_file()
    downloaded = sum(p.stat().st_size for p in MODEL.rglob('*') if p.is_file() and (p.suffix in ('.safetensors','.partial') or p.parent.name=='.parts')) if MODEL.exists() else 0
    setup = ROOT/'runtime/zero123-setup.json'
    try: setup_state = json.loads(setup.read_text(encoding='utf-8')) if setup.exists() else {}
    except (OSError, ValueError): setup_state = {}
    return {'ready':ready, 'device':'cpu', 'setup':setup_state, 'message':'CPU 实验环境已就绪' if ready else f'CPU 环境或模型尚未安装完成（本地权重 {downloaded/1e9:.2f}/5.58 GB）'}

def generate(source, output):
    if not status()['ready']:
        raise RuntimeError(status()['message'])
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    # Keep cloud credentials out of the offline model process.
    env = {k:v for k,v in os.environ.items() if not any(s in k.upper() for s in ('TOKEN','SECRET','API_KEY','PASSWORD'))}
    env.update(HF_HOME=str(ROOT/'runtime/huggingface'), HF_MODULES_CACHE=str(ROOT/'runtime/huggingface/modules'), TORCH_HOME=str(ROOT/'runtime/torch'), TEMP=str(ROOT/'runtime'), TMP=str(ROOT/'runtime'), HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONIOENCODING='utf-8')
    with (output/'worker.log').open('w',encoding='utf-8') as log:
        result = subprocess.run([str(PYTHON),str(ROOT/'integrations/zero123/worker.py'),'--input',str(source),'--output',str(output),'--model',str(MODEL)],env=env,stdout=log,stderr=log,timeout=6*3600,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode or not (output/'views.json').is_file():
        raise RuntimeError('Zero123++ 推理失败，请查看该任务的 worker.log')
    return [output/f'view-{i}.png' for i in range(6)]
