import io
import cloudinary
import cloudinary.uploader
from flask import current_app


def is_cloudinary_configured() -> bool:
    """Return True when Cloudinary credentials are present in Flask app config."""
    try:
        return bool(
            (current_app.config.get('CLOUDINARY_CLOUD_NAME') or '').strip()
            and (current_app.config.get('CLOUDINARY_API_KEY') or '').strip()
            and (current_app.config.get('CLOUDINARY_API_SECRET') or '').strip()
        )
    except Exception:
        return False


def init_cloudinary():
    """Initialize Cloudinary with credentials from app config."""
    cloudinary.config(
        cloud_name=current_app.config['CLOUDINARY_CLOUD_NAME'],
        api_key=current_app.config['CLOUDINARY_API_KEY'],
        api_secret=current_app.config['CLOUDINARY_API_SECRET'],
        secure=True,
    )


def upload_to_cloudinary(file, folder='news'):
    """Upload a file to Cloudinary and return the URL and public_id."""
    init_cloudinary()

    result = cloudinary.uploader.upload(
        file,
        folder=folder,
        resource_type='auto',
        transformation=[
            {'width': 1200, 'crop': 'limit'},
            {'quality': 'auto'},
            {'fetch_format': 'auto'},
        ],
    )

    return {
        'url': result['secure_url'],
        'public_id': result['public_id'],
        'width': result.get('width'),
        'height': result.get('height'),
        'format': result.get('format'),
        'size': result.get('bytes'),
    }


def upload_bytes_to_cloudinary(
    data: bytes,
    folder: str = 'ai-news',
    public_id: str | None = None,
    resource_type: str = 'image',
    overwrite: bool = True,
) -> dict | None:
    """Upload raw image or audio bytes (e.g. Desk AI images or Podcast MP3s) to Cloudinary."""
    if not data or not is_cloudinary_configured():
        return None
    init_cloudinary()
    kwargs = {
        'folder': folder,
        'resource_type': resource_type,
        'overwrite': overwrite,
    }
    if public_id:
        kwargs['public_id'] = public_id
        kwargs['unique_filename'] = False
    if resource_type == 'image':
        kwargs['transformation'] = [
            {'width': 1400, 'crop': 'limit'},
            {'quality': 'auto'},
            {'fetch_format': 'auto'},
        ]
    buf = io.BytesIO(data)
    try:
        result = cloudinary.uploader.upload(buf, **kwargs)
    finally:
        buf.close()
    return {
        'url': result.get('secure_url') or '',
        'public_id': result.get('public_id') or '',
        'width': result.get('width'),
        'height': result.get('height'),
        'format': result.get('format'),
        'size': result.get('bytes') or len(data),
    }


def cloudinary_cached_audio_url(public_id: str, folder: str = 'alendtrend_audio') -> str | None:
    """Build deterministic Cloudinary CDN URL for a cached MP3 podcast asset (verified via HEAD)."""
    if not is_cloudinary_configured() or not public_id:
        return None
    cloud = (current_app.config.get('CLOUDINARY_CLOUD_NAME') or '').strip()
    if not cloud:
        return None
    return f'https://res.cloudinary.com/{cloud}/video/upload/{folder}/{public_id}.mp3'


def delete_from_cloudinary(public_id):
    """Delete a file from Cloudinary by public_id."""
    init_cloudinary()
    try:
        cloudinary.uploader.destroy(public_id)
        return True
    except Exception:
        return False


def create_cloudinary_upload_signature(folder: str = 'alendtrend_podcasts', resource_type: str = 'video') -> dict | None:
    """Create a signed Cloudinary direct-upload payload for large audio/video podcasts from the browser."""
    if not is_cloudinary_configured():
        return None
    import time
    import cloudinary.utils

    init_cloudinary()
    ts = int(time.time())
    params = {
        'folder': folder,
        'timestamp': ts,
    }
    signature = cloudinary.utils.api_sign_request(params, current_app.config['CLOUDINARY_API_SECRET'])
    cloud_name = current_app.config['CLOUDINARY_CLOUD_NAME'].strip()
    rtype = 'image' if resource_type == 'image' else 'video'
    return {
        'provider': 'cloudinary',
        'upload_url': f'https://api.cloudinary.com/v1_1/{cloud_name}/{rtype}/upload',
        'api_key': current_app.config['CLOUDINARY_API_KEY'].strip(),
        'cloud_name': cloud_name,
        'folder': folder,
        'timestamp': ts,
        'signature': signature,
        'resource_type': rtype,
    }