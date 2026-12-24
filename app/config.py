import os
from datetime import timedelta

basedir = os.path.abspath(os.path.dirname(__file__))

class Config:
    """Base configuration."""
    SECRET_KEY = os.getenv('SECRET_KEY', 'default-secret-key')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Database — SQLite for local, Supabase for production
    SQLALCHEMY_DATABASE_URI = os.getenv('DATABASE_URL', 'sqlite:///news.db')
    _is_pg = SQLALCHEMY_DATABASE_URI.startswith(('postgres://', 'postgresql://'))
    SQLALCHEMY_ENGINE_OPTIONS = (
        {
            'pool_pre_ping': True,
            'pool_recycle': 240,
            'pool_size': 2,
            'max_overflow': 2,
            'pool_timeout': 15,
        }
        if _is_pg
        else {
            'pool_pre_ping': True,
            'pool_recycle': 240,
        }
    )
    
    # Cloudinary
    CLOUDINARY_CLOUD_NAME = os.getenv('CLOUDINARY_CLOUD_NAME', '')
    CLOUDINARY_API_KEY = os.getenv('CLOUDINARY_API_KEY', '')
    CLOUDINARY_API_SECRET = os.getenv('CLOUDINARY_API_SECRET', '')
    
    # Redis
    REDIS_URL = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
    
    # Google OAuth
    GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID', '')
    GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET', '')
    
    # Cache (bounded SimpleCache so RAM stays flat on Render 512 MiB)
    CACHE_TYPE = 'SimpleCache'  # No Redis on free Render
    CACHE_DEFAULT_TIMEOUT = 300
    CACHE_THRESHOLD = 128
    
    # Upload — not needed locally when using Cloudinary, but keep for fallback
    UPLOAD_FOLDER = os.path.join(os.path.dirname(basedir), 'uploads')
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50MB
    ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'mp4', 'webm', 'pdf'}
    
    # Mail
    MAIL_SERVER = os.getenv('MAIL_SERVER', 'smtp.gmail.com')
    MAIL_PORT = int(os.getenv('MAIL_PORT', 587))
    MAIL_USE_TLS = os.getenv('MAIL_USE_TLS', 'true').lower() == 'true'
    MAIL_USERNAME = os.getenv('MAIL_USERNAME', '')
    MAIL_PASSWORD = os.getenv('MAIL_PASSWORD', '')
    
    # Site
    SITE_NAME = os.getenv('SITE_NAME', 'AlendtrendNews')
    SITE_DESCRIPTION = os.getenv('SITE_DESCRIPTION', '')
    SITE_URL = os.getenv('SITE_URL', 'https://alendtrendnews.com')
    ITEMS_PER_PAGE = int(os.getenv('ITEMS_PER_PAGE', 20))
    
    # Session
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

class DevelopmentConfig(Config):
    DEBUG = True
    SQLALCHEMY_ECHO = False

class ProductionConfig(Config):
    DEBUG = False
    WTF_CSRF_ENABLED=False
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'

config_map = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
}

def get_config(config_name=None):
    if config_name is None:
        config_name = os.getenv('FLASK_ENV', 'development')
    return config_map.get(config_name, DevelopmentConfig)
