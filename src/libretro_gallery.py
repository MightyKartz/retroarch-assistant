"""Keep the official thumbnail mirror and GitHub image fallback consistent."""
from urllib.parse import quote, unquote, urlsplit


def get_image(get, url, cancel_check=None, **kwargs):
    response = get(url, **kwargs)
    parsed = urlsplit(url)
    parts = unquote(parsed.path).strip('/').split('/')
    if (response.status_code == 404 and not (cancel_check and cancel_check()) and parsed.hostname == 'thumbnails.libretro.com'
            and len(parts) == 3 and parts[2].lower().endswith('.png')):
        if kwargs.get('stream'):
            response.close()
        system, kind, filename = parts
        repo = quote(system.replace(' ', '_'), safe='')
        fallback = f'https://raw.githubusercontent.com/libretro-thumbnails/{repo}/master/{kind}/{quote(filename, safe="")}'
        return get(fallback, **kwargs)
    return response
