"""No-model search, retaining the normal search before a bounded larger domain."""
import json
from pathlib import Path
import sys
import time

from . import worker


def main():
    request_path,output_path=map(Path,sys.argv[1:3])
    request=json.loads(request_path.read_text(encoding='utf-8'))
    started=time.monotonic();deadline=started+request['seconds'];stages=[];best=None
    for name,limit in [('baseline',96),('expanded',384)]:
        remaining=deadline-time.monotonic()-1.
        if remaining<2.:break
        # Normal coverage is always tried first. Its completed answer cannot be
        # lost because a later larger candidate set takes longer to encode.
        allowance=remaining
        stage_request=request_path.with_name(name+'-request.json')
        stage_output=output_path.with_name(name+'-output.json')
        value={**request,'seconds':allowance,'domainLimit':limit,'expandPositions':name=='expanded'}
        stage_request.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')
        prior=sys.argv
        try:
            sys.argv=['constraint_worker',str(stage_request),str(stage_output)]
            worker.main()
        finally:sys.argv=prior
        result=json.loads(stage_output.read_text(encoding='utf-8'))
        stages.append({'stage':name,'domainLimit':limit,'seconds':result['seconds'],
                       'candidateCount':len(result['scenes']),'domains':result.get('domains'),
                       'failure':result.get('failure'),'status':result.get('status','finished')})
        best=result
        if result['scenes']:break
    output=best or {'scenes':[],'status':'search_budget_exhausted'}
    output['coverageStages']=stages
    output['seconds']=time.monotonic()-started
    output['modelTrainingOrInference']=False
    if time.monotonic()>=deadline:
        output.update(scenes=[],status='search_budget_exhausted')
    output_path.write_text(json.dumps(output,ensure_ascii=False),encoding='utf-8')


if __name__=='__main__':main()
