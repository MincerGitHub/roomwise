"""Lightweight hashing shared by offline adaptation scripts and checks."""
import hashlib
import json

SOURCE_TO_APP_CATEGORIES={
    'dining_chair':'chair','chinese_chair':'chair','lazy_sofa':'armchair','lounge_chair':'armchair',
    'dining_table':'table','console_table':'table','corner_side_table':'table','round_end_table':'table',
    'loveseat_sofa':'sofa','multi_seat_sofa':'sofa','l_shaped_sofa':'sofa','chaise_longue_sofa':'sofa',
    'wine_cabinet':'cabinet',
}


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def file_sha256(path):
    """Streaming digest compatible with the isolated Python 3.10 model env."""
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest.hexdigest()
