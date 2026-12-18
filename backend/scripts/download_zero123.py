"""Pinned official weights: eight ranged streams, resume, SHA256 verification."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.request
root=Path(__file__).resolve().parents[2]
revision=(root/'integrations/zero123/model-revision.txt').read_text().strip()
out=root/'artifacts/zero123plus-v1.2'
repo='sudo-ai/zero123plus-v1.2'
base=os.environ.get('ROOMWISE_MODEL_DOWNLOAD_BASE','https://huggingface.co').rstrip('/')
if base not in {'https://huggingface.co','https://hf-mirror.com'}:raise ValueError('Unsupported model download host')
metadata=json.load(urllib.request.urlopen(f'https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true',timeout=60))
entries=[]
tasks=[]
block_size=32*1024*1024
for entry in metadata['siblings']:
    name=entry['rfilename']
    if name.startswith('.'):continue
    path=out/name
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists() and path.stat().st_size==entry['size']:continue
    prefix=path.with_suffix(path.suffix+'.partial')
    offset=prefix.stat().st_size if prefix.exists() else 0
    parts=[]
    for start in range(offset,entry['size'],block_size):
        end=min(start+block_size,entry['size'])-1
        part=path.parent/'.parts'/f'{path.name}.{start}-{end}'
        part.parent.mkdir(exist_ok=True)
        parts.append(part)
        tasks.append((name,start,end,part))
    entries.append((entry,path,prefix,parts))
def download(task):
    name,start,end,part=task
    for attempt in range(6):
        downloaded=part.stat().st_size if part.exists() else 0
        if downloaded==end-start+1:return
        first=start+downloaded
        try:
            host=base if attempt<3 else 'https://huggingface.co'
            request=urllib.request.Request(f'{host}/{repo}/resolve/{revision}/{name}?download=true',headers={'Range':f'bytes={first}-{end}'})
            with urllib.request.urlopen(request,timeout=120) as response:
                expected=f'bytes {first}-{end}/'
                full_small_file = response.status==200 and first==0 and end<2*1024*1024 and int(response.headers.get('Content-Length','0'))==end+1
                if not full_small_file and (response.status!=206 or not response.headers.get('Content-Range','').startswith(expected)):
                    raise ValueError('Server did not honor requested byte range')
                with part.open('ab') as stream:
                    while chunk:=response.read(1024*1024):stream.write(chunk)
            if part.stat().st_size!=end-start+1:raise ValueError('Incomplete range')
            print(f'Downloaded {name} bytes {start}-{end}',flush=True)
            return
        except Exception as exc:
            print(f'Retry {name} {first}-{end}: {type(exc).__name__}',flush=True)
            if attempt==5:raise
            time.sleep(2)
with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(download,tasks))
for entry,path,prefix,parts in entries:
    combined=path.with_suffix(path.suffix+'.assembling')
    digest=hashlib.sha256()
    with combined.open('wb') as dest:
        for piece in ([prefix] if prefix.exists() else [])+parts:
            with piece.open('rb') as source:
                while chunk:=source.read(4*1024*1024):dest.write(chunk);digest.update(chunk)
    if combined.stat().st_size!=entry['size']:raise ValueError('Assembled size mismatch')
    expected=entry.get('lfs',{}).get('sha256')
    if expected and digest.hexdigest()!=expected:raise ValueError('SHA256 mismatch for '+entry['rfilename'])
    combined.replace(path)
    # Only remove this verified file's own download fragments.
    for piece in ([prefix] if prefix.exists() else [])+parts:piece.unlink()
    print('Verified '+entry['rfilename'],flush=True)
(out/'.roomwise-ready').write_text(revision)
print('Zero123++ weights ready',flush=True)
