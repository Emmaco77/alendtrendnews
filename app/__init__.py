from datetime import datetime
import os
from flask import Flask
from dotenv import load_dotenv

load_dotenv()
from app.config import get_config
from app.extensions import db, migrate, login_manager, mail, cache, csrf

def create_app(config_name=None):
    app = Flask(__name__)
    
    # ADD THIS — Serve uploaded files
    from flask import send_from_directory
    
    # Load config
    config = get_config(config_name)
    app.config.from_object(config)
    
    # Trust the first proxy hop (Render/Cloudflare) so request.remote_addr
    # and request.scheme reflect the real visitor, not the proxy.
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    
    # ADD THIS ROUTE
    @app.route('/uploads/<path:filename>')
    def uploaded_file(filename):
        return send_from_directory(app.config['UPLOAD_FOLDER'], filename)
    
    # Ensure upload folder exists
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    
    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    mail.init_app(app)
    cache.init_app(app)
    csrf.init_app(app)
    from app.extensions import oauth
    
    oauth.init_app(app)
    # Google OAuth
    oauth.register(
        name='google',
        client_id=app.config['GOOGLE_CLIENT_ID'],
        client_secret=app.config['GOOGLE_CLIENT_SECRET'],
        server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
        client_kwargs={'scope': 'openid email profile'},
        )
    csrf.exempt('app.blueprints.admin.routes.upload_media')
    csrf.exempt('app.blueprints.api.routes.cron_ai_tick')
    csrf.exempt('app.blueprints.api.routes.cron_ai_worker')
    
    # Configure login manager
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    login_manager.login_message = 'Please log in to access this page.'
    login_manager.login_message_category = 'info'
    
    # Import models so they're registered with SQLAlchemy
    with app.app_context():
        from app.models import user, article, category, media, revision, setting, ai_news
    
    # User loader for Flask-Login
    @login_manager.user_loader
    def load_user(user_id):
        from app.models.user import User
        return User.query.get(int(user_id))
    
    # Register blueprints
    from app.blueprints.main.routes import main_bp
    from app.blueprints.auth.routes import auth_bp
    from app.blueprints.admin.routes import admin_bp
    from app.blueprints.api.routes import api_bp
    from app.blueprints.live.routes import live_bp
    from app.blueprints.account.routes import account_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp, url_prefix='/auth')
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(api_bp, url_prefix='/api')
    app.register_blueprint(live_bp, url_prefix='/live')
    app.register_blueprint(account_bp, url_prefix='/account')
    
    @app.context_processor
    def inject_ads():
        def get_active_ads(position):
            from app.models.ad import Advertisement
            return Advertisement.query.filter_by(
                position=position,
                is_active=True
                ).order_by(Advertisement.priority.desc()).limit(3).all()
        return {'get_active_ads': get_active_ads}
    # Context processors — global template variables
    @app.context_processor
    def inject_globals():
        from app.models.category import Category
        from app.models.article import Article
        from app.models.setting import SiteSetting
        from sqlalchemy.orm import defer
        from datetime import datetime, timezone
        
        now = datetime.now(timezone.utc)
        now_str = now.strftime('%Y-%m-%d %H:%M:%S')
        
        # Breaking news for all pages (defer heavy JSON/text columns to save Supabase egress)
        breaking_raw = (
            Article.query
            .options(defer(Article.content_blocks), defer(Article.searchable_text), defer(Article.ai_bullets))
            .filter(Article.status == 'published')
            .filter(Article.is_breaking == True)
            .filter(Article.breaking_until.isnot(None))
            .filter(Article.breaking_until > now_str)
            .order_by(Article.published_at.desc())
            .limit(5)
            .all()
            )
        # Filter out expired
        breaking = []
        for article in breaking_raw:
            try:
                bu = article.breaking_until
                if bu and bu.replace(tzinfo=timezone.utc) > now:
                    breaking.append(article)
            except:
                pass
        try:
            site_settings = SiteSetting.get_all()
        except Exception:
            site_settings = dict(SiteSetting.DEFAULTS)
        return {
            'site_name': app.config['SITE_NAME'],
            'site_url': app.config.get('SITE_URL', 'https://alendtrendnews.com'),
            'site_description': app.config['SITE_DESCRIPTION'],
            'categories': Category.query.filter_by(is_active=True).order_by(Category.name).all(),
            'current_year': datetime.utcnow().year,
            'current_datetime': datetime.utcnow(),
            'breaking': breaking,
            'site_settings': site_settings,
            'enable_audio_briefing': str(site_settings.get('enable_audio_briefing', '1')).strip() != '0',
            }
    
    # Template filters
    from app.utils.helpers import format_datetime, time_ago, make_excerpt, strip_html, reading_time
    from app.utils.audio_narrator import estimate_audio_duration, format_duration
    app.template_filter('datetime')(format_datetime)
    app.template_filter('timeago')(time_ago)
    app.template_filter('excerpt')(make_excerpt)
    app.template_filter('striptags')(strip_html)
    app.template_filter('reading_time')(reading_time)
    app.template_filter('audio_seconds')(lambda art: estimate_audio_duration(art))
    app.template_filter('audio_duration')(lambda art: format_duration(estimate_audio_duration(art)))
    app.template_filter('fmt_duration')(format_duration)
    
    # Error handlers
    register_error_handlers(app)
    
    # CLI commands
    register_commands(app)
    
    return app

def register_error_handlers(app):
    from flask import render_template
    
    @app.errorhandler(404)
    def not_found(e):
        return render_template('errors/404.html', error_page=True), 404
    
    @app.errorhandler(500)
    def server_error(e):
        return render_template('errors/500.html', error_page=True), 500
    
    @app.errorhandler(403)
    def forbidden(e):
        return render_template('errors/403.html', error_page=True), 403

def register_commands(app):
    """Custom Flask CLI commands."""
    import click
    from app.extensions import db
    from app.models.user import User
    from app.models.category import Category
    
    @app.cli.command('create-admin')
    @click.option('--email', prompt=True)
    @click.option('--password', prompt=True, hide_input=True, confirmation_prompt=True)
    @click.option('--name', prompt='Full name')
    def create_admin(email, password, name):
        """Create an admin user."""
        user = User(
            email=email,
            name=name,
            role='admin',
            is_active=True,
            email_verified=True
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo(f'✓ Admin user {email} created successfully!')
    
    @app.cli.command('seed-categories')
    def seed_categories():
        """Add default categories."""
        defaults = [
            ('World', 'world', 'International news and affairs', '#E53E3E'),
            ('Politics', 'politics', 'Political analysis and coverage', '#3182CE'),
            ('Business', 'business', 'Markets, finance, and economy', '#2F855A'),
            ('Technology', 'technology', 'Tech news, reviews, and innovation', '#805AD5'),
            ('Science', 'science', 'Discoveries and research', '#00A3C4'),
            ('Health', 'health', 'Health news and medical advances', '#38A169'),
            ('Sports', 'sports', 'Scores, highlights, and analysis', '#DD6B20'),
            ('Entertainment', 'entertainment', 'Film, music, and culture', '#D53F8C'),
            ('Opinion', 'opinion', 'Editorials and commentary', '#718096'),
        ]
        
        for name, slug, description, color in defaults:
            if not Category.query.filter_by(slug=slug).first():
                cat = Category(name=name, slug=slug, description=description, color=color)
                db.session.add(cat)
        
        db.session.commit()
        click.echo('✓ Default categories created!')
