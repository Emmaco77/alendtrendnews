from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_user, logout_user, login_required, current_user
from datetime import datetime, timezone
from app.extensions import db
from app.models.user import User
from app.extensions import oauth
import uuid


auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    """User login."""
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        remember = request.form.get('remember') == 'on'
        
        user = User.query.filter_by(email=email).first()
        
        if user and user.check_password(password):
            if not user.is_active:
                flash('Your account has been deactivated.', 'error')
                return render_template('auth/login.html')
            
            login_user(user, remember=remember)
            user.last_login = datetime.now(timezone.utc)
            db.session.commit()
            
            next_page = request.args.get('next')
            if (next_page and next_page.startswith('/') and not next_page.startswith('//')
                    and chr(92) not in next_page and not any(ord(c) < 32 for c in next_page)):
                return redirect(next_page)
            
            if user.role in ('admin', 'editor', 'author', 'reporter'):
                return redirect(url_for('admin.dashboard'))
            return redirect(url_for('main.index'))
        
        flash('Invalid email or password.', 'error')
    
    return render_template('auth/login.html')

@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    """User registration."""
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')
        
        # Validation
        errors = []
        if not name or len(name) < 2:
            errors.append('Name must be at least 2 characters.')
        if not email or '@' not in email:
            errors.append('Please enter a valid email address.')
        if len(password) < 8:
            errors.append('Password must be at least 8 characters.')
        if password != confirm_password:
            errors.append('Passwords do not match.')
        
        if User.query.filter_by(email=email).first():
            errors.append('An account with this email already exists.')
        
        if errors:
            for error in errors:
                flash(error, 'error')
            return render_template('auth/register.html')
        
        # Create user
        user = User(
            name=name,
            email=email,
            role='reader'
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        
        login_user(user)
        flash('Welcome to NewsHub! Your account has been created.', 'success')
        return redirect(url_for('main.index'))
    
    return render_template('auth/register.html')

@auth_bp.route('/logout')
@login_required
def logout():
    """User logout."""
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('main.index'))


@auth_bp.route('/google')
def google_login():
    """Redirect to Google OAuth."""
    redirect_uri = url_for('auth.google_callback', _external=True)
    return oauth.google.authorize_redirect(redirect_uri)

@auth_bp.route('/google/callback')
def google_callback():
    """Handle Google OAuth callback."""
    token = oauth.google.authorize_access_token()
    user_info = token.get('userinfo')
    
    if not user_info:
        flash('Google login failed. Please try again.', 'error')
        return redirect(url_for('auth.login'))
    
    email = user_info.get('email', '').lower()
    name = user_info.get('name', 'User')
    picture = user_info.get('picture', '')
    
    # Check if user exists
    user = User.query.filter_by(email=email).first()
    
    if user:
        # Existing user — log them in
        login_user(user)
        user.last_login = datetime.now(timezone.utc)
        db.session.commit()
        flash(f'Welcome back, {user.name}!', 'success')
    else:
        # New user — create account
        user = User(
            email=email,
            name=name,
            role='reader',
            is_active=True,
            email_verified=True,
            avatar=picture if picture else None
        )
        user.set_password(uuid.uuid4().hex)  # Random password
        db.session.add(user)
        db.session.commit()
        login_user(user)
        flash(f'Welcome to AlendtrendNews, {user.name}!', 'success')
    
    if user.role in ('admin', 'editor', 'author', 'reporter'):
        return redirect(url_for('admin.dashboard'))
    return redirect(url_for('main.index'))