import json
from types import SimpleNamespace

import pytest
import single_artwork as art
from libretro_gallery import get_image


def test_missing_mirror_image_retries_same_official_image_on_github():
    calls=[]
    first=SimpleNamespace(status_code=404,close=lambda:calls.append('closed'))
    second=SimpleNamespace(status_code=200)
    def get(url,**kwargs):
        calls.append(url)
        return first if 'thumbnails.libretro.com' in url else second
    assert get_image(get,'https://thumbnails.libretro.com/Nintendo%20-%20Game%20Boy/Named_Boxarts/Final%20Fantasy.png',stream=True) is second
    assert calls==['https://thumbnails.libretro.com/Nintendo%20-%20Game%20Boy/Named_Boxarts/Final%20Fantasy.png','closed',
                  'https://raw.githubusercontent.com/libretro-thumbnails/Nintendo_-_Game_Boy/master/Named_Boxarts/Final%20Fantasy.png']


def test_index_fallback_is_cached_and_does_not_turn_service_failure_into_no_matches(tmp_path,monkeypatch):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME',str(tmp_path))
    calls=[]
    def download(url,allow_missing=False):
        calls.append(url)
        if 'thumbnails.libretro.com' in url:return None
        return json.dumps({'truncated':False,'tree':[{'path':'Game (USA).png','type':'blob'},
                                                   {'path':'folder','type':'tree'}]}).encode()
    monkeypatch.setattr(art,'download',download)
    assert art.catalog_names('Nintendo - Game Boy','Named_Boxarts')==['Game (USA)']
    assert art.catalog_names('Nintendo - Game Boy','Named_Boxarts')==['Game (USA)']
    assert len(calls)==2


@pytest.mark.parametrize('tree',[{'truncated':True,'tree':[]},{'tree':None},{'tree':[{'path':42}]}])
def test_invalid_or_truncated_index_is_not_cached_as_empty_gallery(tmp_path,monkeypatch,tree):
    monkeypatch.setenv('RETROARCH_ASSISTANT_HOME',str(tmp_path))
    monkeypatch.setattr(art,'download',lambda url,**kwargs:None if 'thumbnails.libretro.com' in url else json.dumps(tree).encode())
    with pytest.raises(RuntimeError):art.catalog_names('Nintendo - Game Boy','Named_Boxarts')
    assert not list(tmp_path.rglob('artwork-index/*.json'))
