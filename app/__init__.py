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
    csrf.exempt('app.blueprints.api.routes.api_track_podcast_play')
    
    # Configure login manager
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    login_manager.login_message = 'Please log in to access this page.'
    login_manager.login_message_category = 'info'
    
    # Import ALL models and configure mappers eagerly so backrefs (e.g. Article.category)
    # are always ready before the very first concurrent Gunicorn thread serves a request.
    with app.app_context():
        from sqlalchemy.orm import configure_mappers
        from app.models import (
            activity, ad, ai_news, article, bookmark, category,
            comment, like, media, podcast, revision, setting, user, view,
        )
        configure_mappers()
    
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
            from types import SimpleNamespace
            from app.models.ad import Advertisement
            from app.utils.ttl_cache import ttl_get_or_set

            def _load_all_ads():
                grouped = {}
                try:
                    rows = (
                        Advertisement.query
                        .filter_by(is_active=True)
                        .order_by(Advertisement.priority.desc(), Advertisement.id.desc())
                        .all()
                    )
                    for ad in rows:
                        pos = (ad.position or '').strip()
                        bucket = grouped.setdefault(pos, [])
                        if len(bucket) < 3:
                            bucket.append(SimpleNamespace(
                                id=ad.id,
                                title=ad.title,
                                image_url=ad.image_url,
                                link_url=ad.link_url,
                                position=pos,
                                priority=int(ad.priority or 0),
                                is_active=True,
                                category_id=ad.category_id,
                            ))
                except Exception:
                    pass
                return grouped

            all_ads = ttl_get_or_set('global_active_ads', 120.0, _load_all_ads)
            return all_ads.get(position, [])
        return {'get_active_ads': get_active_ads}

    # Context processors — global template variables (TTL-cached to save Supabase egress)
    @app.context_processor
    def inject_globals():
        from types import SimpleNamespace
        from flask import request as req
        from app.models.category import Category
        from app.models.article import Article
        from app.models.setting import SiteSetting
        from app.utils.ttl_cache import ttl_get_or_set
        from datetime import datetime, timezone

        path = getattr(req, 'path', '') or ''
        skip_heavy = path.startswith(('/api/', '/static/', '/uploads/'))

        def _load_breaking():
            now = datetime.now(timezone.utc)
            out = []
            try:
                rows = (
                    db.session.query(
                        Article.id,
                        Article.slug,
                        Article.title,
                        Article.breaking_until,
                        Article.published_at,
                    )
                    .filter(Article.status == 'published')
                    .filter(Article.is_breaking == True)
                    .filter(Article.breaking_until.isnot(None))
                    .filter(Article.breaking_until > now)
                    .order_by(Article.published_at.desc())
                    .limit(5)
                    .all()
                )
                from app.utils.story_quality import strip_wire_headline_prefix
                for r in rows:
                    bu = r.breaking_until
                    if bu:
                        bu_utc = bu if bu.tzinfo else bu.replace(tzinfo=timezone.utc)
                        if bu_utc > now:
                            out.append(SimpleNamespace(
                                id=r.id,
                                slug=r.slug,
                                title=r.title,
                                display_title=strip_wire_headline_prefix(r.title),
                                breaking_until=bu,
                                published_at=r.published_at,
                            ))
            except Exception:
                pass
            return out

        def _load_categories():
            try:
                rows = Category.query.filter_by(is_active=True).order_by(Category.name).all()
                return [
                    SimpleNamespace(
                        id=c.id,
                        name=c.name,
                        slug=c.slug,
                        color=c.color,
                        description=c.description,
                        sort_order=c.sort_order,
                        is_active=c.is_active,
                    )
                    for c in rows
                ]
            except Exception:
                return []

        breaking = [] if skip_heavy else ttl_get_or_set('global_breaking', 60.0, _load_breaking)
        categories = [] if skip_heavy else ttl_get_or_set('global_categories', 180.0, _load_categories)

        try:
            site_settings = SiteSetting.get_all()
        except Exception:
            site_settings = dict(SiteSetting.DEFAULTS)

        now_utc = datetime.now(timezone.utc)
        return {
            'site_name': app.config['SITE_NAME'],
            'site_url': app.config.get('SITE_URL', 'https://alendtrendnews.com'),
            'site_description': app.config['SITE_DESCRIPTION'],
            'categories': categories,
            'current_year': now_utc.year,
            'current_datetime': now_utc,
            'breaking': breaking,
            'site_settings': site_settings,
            'enable_audio_briefing': str(site_settings.get('enable_audio_briefing', '1')).strip() != '0',
        }

    # Smart HTTP Cache-Control + Gzip compression to cut Render bandwidth & Supabase queries
    @app.after_request
    def _optimize_http_delivery(response):
        import gzip
        from flask import request as req
        from flask_login import current_user

        path = req.path or ''
        # 1. Cache-Control policy (respect explicit headers already set by routes)
        if 'Cache-Control' not in response.headers:
            if path.startswith(('/static/', '/uploads/')) and response.status_code == 200:
                response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            elif req.method != 'GET' or path.startswith(('/admin', '/auth', '/account', '/api/')):
                response.headers['Cache-Control'] = 'private, no-store'
            elif response.status_code == 200:
                is_auth = False
                try:
                    is_auth = bool(current_user.is_authenticated)
                except Exception:
                    is_auth = False
                if is_auth:
                    response.headers['Cache-Control'] = 'private, no-store'
                elif path in ('/sitemap.xml', '/news-sitemap.xml', '/robots.txt', '/ads.txt', '/llms.txt'):
                    response.headers['Cache-Control'] = 'public, max-age=600, s-maxage=1800, stale-while-revalidate=3600'
                else:
                    response.headers['Cache-Control'] = 'public, max-age=60, s-maxage=180, stale-while-revalidate=600'

        # 2. Lightweight Gzip compression for HTML / JSON / XML / CSS / JS (1.5KB–256KB; skip /api/audio/)
        try:
            accept_enc = (req.headers.get('Accept-Encoding') or '').lower()
            ctype = (response.content_type or '').lower()
            if (
                'gzip' in accept_enc
                and not response.direct_passthrough
                and 'Content-Encoding' not in response.headers
                and response.status_code in (200, 201)
                and not path.startswith('/api/audio/')
                and any(t in ctype for t in ('text/', 'application/json', 'application/xml', 'application/javascript'))
            ):
                raw = response.get_data()
                if 1536 <= len(raw) <= 262144:
                    compressed = gzip.compress(raw, compresslevel=5)
                    if len(compressed) < len(raw):
                        response.set_data(compressed)
                        response.headers['Content-Encoding'] = 'gzip'
                        response.headers['Content-Length'] = str(len(compressed))
                        vary = response.headers.get('Vary', '')
                        if 'Accept-Encoding' not in vary:
                            response.headers['Vary'] = f'{vary}, Accept-Encoding'.strip(', ')
        except Exception:
            pass

        try:
            from app.utils.memory_guard import maybe_guard_memory
            maybe_guard_memory()
        except Exception:
            pass

        return response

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
