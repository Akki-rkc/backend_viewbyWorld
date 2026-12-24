from pathlib import Path
from django.conf import settings
from django.http import FileResponse, Http404
import mimetypes

def frontend(request, asset=''):
    root=(settings.BASE_DIR.parent/'frontend'/'dist'/'view-by-world'/'browser').resolve()
    target=(root/(asset or 'index.html')).resolve()
    if not target.is_relative_to(root) or not target.is_file(): raise Http404('Build the Angular frontend first.')
    content_type='application/manifest+json' if target.suffix=='.webmanifest' else mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
    return FileResponse(target.open('rb'),content_type=content_type)
