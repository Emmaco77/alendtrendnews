from functools import wraps
from flask import abort
from flask_login import current_user

def admin_required(f):
    """Require admin role."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            abort(403)
        return f(*args, **kwargs)
    return decorated_function

def editor_required(f):
    """Require editor or admin role."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            abort(403)
        if current_user.role not in ('admin', 'editor'):
            abort(403)
        return f(*args, **kwargs)
    return decorated_function

def author_required(f):
    """Require at least author role."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated:
            abort(403)
        if current_user.role not in ('admin', 'editor', 'author'):
            abort(403)
        return f(*args, **kwargs)
    return decorated_function