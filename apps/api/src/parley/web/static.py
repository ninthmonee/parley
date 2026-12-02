"""Static build metadata, caching, gzip and development reload script."""
import gzip
import hashlib
import os
import re
import threading
from pathlib import Path
from urllib.parse import unquote

from parley.core import config

TYPES = {
    '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8', '.svg': 'image/svg+xml', '.ico': 'image/x-icon',
    '.woff': 'font/woff', '.woff2': 'font/woff2', '.map': 'application/json',
}
STATIC_FILES = {
    '/': 'index.html', '/index.html': 'index.html', '/app.js': 'app.js', '/app.css': 'app.css',
    '/favicon.svg': 'favicon.svg', '/app.js.map': 'app.js.map', '/app.css.map': 'app.css.map',
}
FONT_RE = re.compile(r'/fonts/([A-Za-z0-9_.\-]+\.woff2?)')
COMPRESSIBLE = ('.html', '.js', '.css', '.svg', '.map')
DEV = os.environ.get('PARLEY_DEV') == '1'

_static_cache = {}  # file path -> (mtime_ns, size, body, gzipped body or None, etag)
_static_lock = threading.Lock()


@config.on_reconfigure
def reset_cache():
    with _static_lock:
        _static_cache.clear()


def static_asset(name):
    """Body, gzipped body and ETag of one built front-end file, re-read only when it changes."""
    path = config.STATIC / name
    st = path.stat()
    with _static_lock:
        hit = _static_cache.get(path)
        if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            return hit[2:]
    body = path.read_bytes()
    packed = gzip.compress(body, 6, mtime=0) if path.suffix in COMPRESSIBLE else None
    etag = '"' + hashlib.sha256(body).hexdigest()[:20] + '"'
    with _static_lock:
        _static_cache[path] = (st.st_mtime_ns, st.st_size, body, packed, etag)
    return body, packed, etag


def resolve_static(url_path):
    """Map a URL path to (built filename, immutable) or None."""
    name = STATIC_FILES.get(url_path)
    immutable = False
    if not name:
        match = FONT_RE.fullmatch(url_path)
        if match:
            name, immutable = 'fonts/' + match.group(1), True
        else:
            rel = unquote(url_path).lstrip('/')
            candidate = Path(rel)
            if rel and '..' not in candidate.parts and (config.STATIC / candidate).is_file():
                name = rel
                immutable = '/assets/' in url_path or '/fonts/' in url_path
    if not name or not (config.STATIC / name).is_file():
        return None
    return name, immutable


DEV_ASSETS = ('index.html', 'app.js', 'app.css')
DEV_SCRIPT = '''<script>
(function () {
  var seen = null;
  function connect() {
    var es = new EventSource('/__dev/events');
    es.onmessage = function (e) {
      var v = JSON.parse(e.data).assets;
      if (!seen) { seen = v; return; }
      if (v['app.js'] !== seen['app.js'] || v['index.html'] !== seen['index.html']) { location.reload(); return; }
      if (v['app.css'] !== seen['app.css']) {
        var old = document.querySelector('link[rel=stylesheet][href^="/app.css"]');
        if (old) {
          var next = old.cloneNode();
          next.href = '/app.css?v=' + encodeURIComponent(v['app.css']);
          next.onload = function () { old.remove(); };
          old.after(next);
        }
        seen = v;
      }
    };
    es.onerror = function () { es.close(); setTimeout(connect, 700); };
  }
  connect();
})();
</script>'''


def asset_versions():
    """Content hashes of the page files (re-read only when a file's time or size changes)."""
    out = {}
    for name in DEV_ASSETS:
        try:
            out[name] = static_asset(name)[2].strip('"')
        except OSError:
            out[name] = ''
    return out
