import cloudinary
import cloudinary.uploader
from flask import current_app

def init_cloudinary():
    """Initialize Cloudinary with credentials from app config."""
    cloudinary.config(
        cloud_name=current_app.config['CLOUDINARY_CLOUD_NAME'],
        api_key=current_app.config['CLOUDINARY_API_KEY'],
        api_secret=current_app.config['CLOUDINARY_API_SECRET'],
        secure=True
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
            {'fetch_format': 'auto'}
        ]
    )
    
    return {
        'url': result['secure_url'],
        'public_id': result['public_id'],
        'width': result.get('width'),
        'height': result.get('height'),
        'format': result.get('format'),
        'size': result.get('bytes'),
    }

def delete_from_cloudinary(public_id):
    """Delete a file from Cloudinary by public_id."""
    init_cloudinary()
    try:
        cloudinary.uploader.destroy(public_id)
        return True
    except Exception:
        return False