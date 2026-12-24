from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required
from app.extensions import db
from app.models.article import Article
from app.models.category import Category
from app.models.like import ArticleLike
from app.models.bookmark import Bookmark
from app.models.comment import Comment
from app.utils.search import search_articles

api_bp = Blueprint('api', __name__)

# --- Public API ---

@api_bp.route('/v1/articles')
def get_articles():
    from sqlalchemy.orm import defer, joinedload
    page = request.args.get('page', 1, type=int)
    per_page = min(request.args.get('per_page', 20, type=int), 50)
    category_slug = request.args.get('category')

    query = (
        Article.query
        .options(
            joinedload(Article.category),
            joinedload(Article.author),
            defer(Article.content_blocks),
            defer(Article.searchable_text),
            defer(Article.ai_bullets),
        )
        .filter(Article.status == 'published')
    )
    if category_slug:
        category = Category.query.filter_by(slug=category_slug).first()
        if category:
            query = query.filter_by(category_id=category.id)

    articles = query.order_by(Article.published_at.desc()).paginate(page=page, per_page=per_page, error_out=False)
    
    return jsonify({
        'articles': [{
            'id': a.public_id,
            'title': a.title,
            'slug': a.slug,
            'excerpt': a.get_excerpt(),
            'featured_image': a.featured_image,
            'category': a.category.name if a.category else None,
            'author': a.author.name,
            'published_at': a.published_at.isoformat() if a.published_at else None,
            'reading_time': a.get_reading_time(),
            'like_count': a.get_like_count(),
        } for a in articles.items],
        'total': articles.total,
        'page': articles.page,
        'pages': articles.pages,
    })

@api_bp.route('/v1/articles/<slug>')
def get_article(slug):
    article = Article.query.filter_by(slug=slug, status='published').first_or_404()
    return jsonify({
        'id': article.public_id,
        'title': article.title,
        'slug': article.slug,
        'content_blocks': article.content_blocks,
        'featured_image': article.featured_image,
        'category': article.category.name if article.category else None,
        'author': {'name': article.author.name, 'bio': article.author.bio},
        'published_at': article.published_at.isoformat() if article.published_at else None,
        'reading_time': article.get_reading_time(),
        'like_count': article.get_like_count(),
        'is_liked': article.is_liked_by(current_user),
        'is_bookmarked': article.is_bookmarked_by(current_user),
    })

@api_bp.route('/v1/search')
def search_api():
    query = request.args.get('q', '').strip()
    page = request.args.get('page', 1, type=int)
    per_page = min(request.args.get('per_page', 20, type=int), 100)
    
    if not query:
        return jsonify({'articles': [], 'total': 0})
    
    offset = (page - 1) * per_page
    articles, total = search_articles(query, limit=per_page, offset=offset)
    
    return jsonify({
        'articles': [{
            'id': a.public_id,
            'title': a.title,
            'slug': a.slug,
            'excerpt': a.get_excerpt(),
            'category': a.category.name if a.category else None,
            'published_at': a.published_at.isoformat() if a.published_at else None,
        } for a in articles],
        'total': total,
    })
@api_bp.route('/comments/<int:comment_id>', methods=['PUT'])
@login_required
def edit_comment(comment_id):
    """Edit own comment."""
    comment = Comment.query.get_or_404(comment_id)
    
    if comment.user_id != current_user.id:
        return jsonify({'error': 'Not your comment'}), 403
    
    data = request.get_json()
    body = data.get('body', '').strip()
    
    if not body or len(body) < 3:
        return jsonify({'error': 'Comment must be at least 3 characters'}), 400
    
    comment.body = body
    db.session.commit()
    
    return jsonify({'success': True, 'body': comment.body})

@api_bp.route('/comments/<int:comment_id>', methods=['DELETE'])
@login_required
def delete_comment_api(comment_id):
    """Delete own comment."""
    comment = Comment.query.get_or_404(comment_id)
    
    if comment.user_id != current_user.id:
        return jsonify({'error': 'Not your comment'}), 403
    
    db.session.delete(comment)
    db.session.commit()
    
    return jsonify({'success': True})
@api_bp.route('/v1/categories')
def get_categories():
    categories = Category.query.filter_by(is_active=True).order_by(Category.sort_order).all()
    return jsonify({
        'categories': [{
            'id': c.id,
            'name': c.name,
            'slug': c.slug,
            'description': c.description,
            'color': c.color,
            'article_count': c.article_count,
        } for c in categories]
    })

# --- Likes ---

@api_bp.route('/articles/<int:article_id>/like', methods=['POST'])
@login_required
def toggle_like(article_id):
    article = Article.query.get_or_404(article_id)
    
    existing = ArticleLike.query.filter_by(user_id=current_user.id, article_id=article_id).first()
    
    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({'liked': False, 'count': article.get_like_count()})
    else:
        like = ArticleLike(user_id=current_user.id, article_id=article_id)
        db.session.add(like)
        db.session.commit()
        return jsonify({'liked': True, 'count': article.get_like_count()})

# --- Bookmarks ---

@api_bp.route('/articles/<int:article_id>/bookmark', methods=['POST'])
@login_required
def toggle_bookmark(article_id):
    article = Article.query.get_or_404(article_id)
    
    existing = Bookmark.query.filter_by(user_id=current_user.id, article_id=article_id).first()
    
    if existing:
        db.session.delete(existing)
        db.session.commit()
        return jsonify({'bookmarked': False})
    else:
        bookmark = Bookmark(user_id=current_user.id, article_id=article_id)
        db.session.add(bookmark)
        db.session.commit()
        return jsonify({'bookmarked': True})

# --- Comments ---

@api_bp.route('/articles/<int:article_id>/comments', methods=['GET'])
def get_comments(article_id):
    article = Article.query.get_or_404(article_id)
    comments = article.get_comments()
    
    return jsonify({
        'comments': [{
            'id': c.id,
            'body': c.body,
            'author': c.user.name,
            'author_avatar': c.user.name[:1].upper(),
            'author_avatar_url': c.user.avatar if c.user.avatar else None,
            'is_owner': current_user.is_authenticated and c.user_id == current_user.id,
            'created_at': c.created_at.strftime('%B %d, %Y at %I:%M %p'),
            'time_ago': time_ago_str(c.created_at),
        } for c in comments]
    })
@api_bp.route('/articles/<int:article_id>/comments', methods=['POST'])
@login_required
def add_comment(article_id):
    article = Article.query.get_or_404(article_id)
    data = request.get_json()
    body = data.get('body', '').strip()
    
    if not body or len(body) < 3:
        return jsonify({'error': 'Comment must be at least 3 characters'}), 400
    
    if len(body) > 1000:
        return jsonify({'error': 'Comment must be under 1000 characters'}), 400
    
    comment = Comment(
        article_id=article_id,
        user_id=current_user.id,
        body=body
    )
    db.session.add(comment)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'comment': {
            'id': comment.id,
            'body': comment.body,
            'author': current_user.name,
            'author_avatar': current_user.name[:1].upper(),
            'created_at': comment.created_at.strftime('%B %d, %Y at %I:%M %p'),
            'time_ago': 'just now',
        }
    })

def time_ago_str(dt):
    """Simple time ago string."""
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    diff = now - dt
    seconds = diff.total_seconds()
    
    if seconds < 60:
        return 'just now'
    elif seconds < 3600:
        return f'{int(seconds // 60)}m ago'
    elif seconds < 86400:
        return f'{int(seconds // 3600)}h ago'
    elif seconds < 604800:
        return f'{int(seconds // 86400)}d ago'
    return dt.strftime('%b %d')


# ===================================================================
# AI AUDIO PODCAST STUDIO API
# ===================================================================

@api_bp.route('/audio/voices')
def audio_voices():
    """Return available neural podcast hosts (Maya & Andrew HD)."""
    from app.utils.audio_narrator import VOICE_CATALOG, DEFAULT_VOICE_ID
    return jsonify({
        'ok': True,
        'default': DEFAULT_VOICE_ID,
        'default_voice': DEFAULT_VOICE_ID,
        'voices': VOICE_CATALOG,
    })


@api_bp.route('/audio/briefing')
def audio_briefing_feed():
    """Return latest published stories formatted for the Audio Hub episode queue."""
    from sqlalchemy import and_, or_
    from sqlalchemy.orm import defer, joinedload
    from app.utils.audio_narrator import DEFAULT_VOICE_ID, VOICE_CATALOG, estimate_audio_duration, format_duration

    desk = (request.args.get('category') or request.args.get('desk') or '').strip().lower()
    before = request.args.get('before', type=int)
    offset = max(0, request.args.get('offset', 0, type=int))
    limit = max(1, min(request.args.get('limit', 12, type=int), 30))

    q = (
        Article.query
        .options(
            joinedload(Article.category),
            defer(Article.content_blocks),
            defer(Article.searchable_text),
            defer(Article.ai_bullets),
        )
        .filter(Article.status == 'published')
    )
    if desk and desk != 'all':
        cat = Category.query.filter(db.func.lower(Category.slug) == desk).first()
        if cat:
            q = q.filter(Article.category_id == cat.id)

    if before:
        cursor_row = db.session.query(Article.id, Article.published_at).filter_by(id=before).first()
        if cursor_row and cursor_row[1]:
            q = q.filter(or_(
                Article.published_at < cursor_row[1],
                and_(Article.published_at == cursor_row[1], Article.id < cursor_row[0]),
            ))
        rows = q.order_by(Article.published_at.desc(), Article.id.desc()).limit(limit + 1).all()
    else:
        rows = q.order_by(Article.published_at.desc(), Article.id.desc()).offset(offset).limit(limit + 1).all()

    has_more = len(rows) > limit
    rows = rows[:limit]

    tracks = []
    total_brief_sec = 0
    for a in rows:
        full_sec = estimate_audio_duration(a, mode='full')
        brief_sec = estimate_audio_duration(a, mode='brief')
        total_brief_sec += brief_sec
        tracks.append({
            'id': a.id,
            'slug': a.slug,
            'title': a.display_title,
            'summary': a.get_excerpt(190),
            'category': a.category.name if a.category else 'News',
            'category_slug': a.category.slug if a.category else 'news',
            'image': a.featured_image or '',
            'published_ago': time_ago_str(a.published_at) if a.published_at else '',
            'duration_seconds': full_sec,
            'duration_label': format_duration(full_sec),
            'brief_seconds': brief_sec,
            'brief_label': format_duration(brief_sec),
            'url': f'/article/{a.slug}',
        })

    return jsonify({
        'ok': True,
        'count': len(tracks),
        'tracks': tracks,
        'items': tracks,
        'has_more': has_more,
        'next_offset': offset + len(tracks),
        'total_brief_seconds': total_brief_sec,
        'total_brief_label': format_duration(total_brief_sec),
        'default_voice': DEFAULT_VOICE_ID,
        'voices': VOICE_CATALOG,
    })


import re as _re
import threading as _threading
import time as _time
from collections import deque as _deque

_AUDIO_BOT_UA_RE = _re.compile(
    r'(?:bot\b|spider|crawl|slurp|scraper|baiduspider|amazonbot|bytespider|gptbot|'
    r'oai-searchbot|claudebot|exasearchbot|facebookexternalhit|twitterbot|whatsapp|'
    r'telegrambot|linkedinbot|uptimerobot|cron-job|bingpreview|lighthouse|'
    r'headlesschrome|phantomjs|scrapy|semrush|ahrefs|mj12bot|yandex|petalbot|'
    r'applebot|duckduckbot|googleother|google-inspectiontool)',
    _re.IGNORECASE,
)
_SYNTH_RATE_LOCK = _threading.Lock()
_SYNTH_RATE_WINDOW: dict[str, _deque] = {}


def _is_automated_audio_client() -> bool:
    """Return True if this request is a background prefetch or automated crawler/bot."""
    if request.headers.get('X-Audio-Prefetch') == '1':
        return True
    ua = (request.headers.get('User-Agent') or '').strip()
    if ua and _AUDIO_BOT_UA_RE.search(ua):
        return True
    return False


def _allow_uncached_synthesis_for_ip(limit: int = 12, window_sec: float = 300.0) -> bool:
    """Per-IP sliding window guard on uncached synthesis so scrapers cannot flood Render RAM."""
    from flask import current_app
    if current_app.config.get('TESTING'):
        return True
    ip = (request.headers.get('X-Forwarded-For') or request.remote_addr or 'unknown').split(',')[0].strip()
    now = _time.monotonic()
    cutoff = now - window_sec
    with _SYNTH_RATE_LOCK:
        # Keep tracking table tiny (max 256 IPs)
        if len(_SYNTH_RATE_WINDOW) > 256:
            stale = [k for k, dq in _SYNTH_RATE_WINDOW.items() if not dq or dq[-1] < cutoff]
            for k in stale:
                _SYNTH_RATE_WINDOW.pop(k, None)
            while len(_SYNTH_RATE_WINDOW) > 256:
                _SYNTH_RATE_WINDOW.pop(next(iter(_SYNTH_RATE_WINDOW)))
        dq = _SYNTH_RATE_WINDOW.get(ip)
        if dq is None:
            dq = _deque()
            _SYNTH_RATE_WINDOW[ip] = dq
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        return True


@api_bp.route('/audio/article/<slug>')
def audio_article(slug):
    """Synthesize or serve cached two-host Maya & Andrew podcast for an individual story."""
    from app.models.setting import SiteSetting
    from app.utils.audio_narrator import get_or_generate_article_audio
    from app.utils.memory_guard import check_memory_headroom

    if SiteSetting.get_all().get('enable_audio_briefing', '1') != '1':
        return jsonify({'ok': False, 'error': 'Audio narration is currently disabled.'}), 404

    article = Article.query.filter_by(slug=slug, status='published').first_or_404()
    mode = (request.args.get('mode') or 'full').strip().lower()
    if mode not in ('full', 'brief'):
        mode = 'full'
    cache_only = (
        request.args.get('cached') == '1'
        or request.args.get('cache_only') in ('1', 'true', 'yes')
    )
    if not cache_only and _is_automated_audio_client():
        cache_only = True
    intro_only = (not cache_only) and (
        request.args.get('stage') == 'intro'
        or request.args.get('intro_only') in ('1', 'true', 'yes')
    )

    # First try an instant cache hit before enforcing rate/memory guards
    if not cache_only and not intro_only:
        if not check_memory_headroom(max_rss_mb=350.0):
            cached_hit = get_or_generate_article_audio(article, mode=mode, cache_only=True)
            if cached_hit.get('ok'):
                cached_hit.update({
                    'slug': article.slug,
                    'title': article.display_title,
                    'category': article.category.name if article.category else 'News',
                    'image': article.featured_image or '',
                })
                return jsonify(cached_hit), 200
            resp = jsonify({'ok': False, 'error': 'Audio studio is busy right now. Please tap play again shortly.'})
            resp.headers['Retry-After'] = '15'
            return resp, 503
        if not _allow_uncached_synthesis_for_ip():
            cached_hit = get_or_generate_article_audio(article, mode=mode, cache_only=True)
            if cached_hit.get('ok'):
                cached_hit.update({
                    'slug': article.slug,
                    'title': article.display_title,
                    'category': article.category.name if article.category else 'News',
                    'image': article.featured_image or '',
                })
                return jsonify(cached_hit), 200
            resp = jsonify({'ok': False, 'error': 'Please wait a moment before generating another new podcast.'})
            resp.headers['Retry-After'] = '30'
            return resp, 429

    try:
        res = get_or_generate_article_audio(
            article,
            mode=mode,
            cache_only=cache_only,
            intro_only=intro_only,
        )
        if cache_only and not res.get('ok'):
            resp = jsonify(res)
            resp.headers['Cache-Control'] = 'no-store'
            return resp, 200
        if not res.get('ok'):
            return jsonify(res), 400
        res.update({
            'slug': article.slug,
            'title': article.display_title,
            'category': article.category.name if article.category else 'News',
            'image': article.featured_image or '',
        })
        resp = jsonify(res)
        resp.headers['Cache-Control'] = 'no-store' if res.get('stage') == 'intro' else 'public, max-age=30, must-revalidate'
        return resp, 200
    except Exception as exc:
        return jsonify({'ok': False, 'error': f'Audio synthesis failed: {str(exc)[:140]}'}), 503


@api_bp.route('/audio/roundup')
def audio_roundup():
    """Synthesize or serve cached multi-story Daily Newsroom Podcast roundup."""
    from app.models.setting import SiteSetting
    from app.utils.audio_narrator import get_or_generate_daily_roundup_audio
    from app.utils.memory_guard import check_memory_headroom

    if SiteSetting.get_all().get('enable_audio_briefing', '1') != '1':
        return jsonify({'ok': False, 'error': 'Audio podcasts are currently disabled.'}), 404

    desk = (request.args.get('desk') or '').strip().lower()
    cache_only = (
        request.args.get('cached') == '1'
        or request.args.get('cache_only') in ('1', 'true', 'yes')
    )
    if not cache_only and _is_automated_audio_client():
        cache_only = True
    intro_only = (not cache_only) and (
        request.args.get('stage') == 'intro'
        or request.args.get('intro_only') in ('1', 'true', 'yes')
    )

    q = Article.query.filter(Article.status == 'published')
    desk_name = ''
    if desk and desk != 'all':
        cat = Category.query.filter(db.func.lower(Category.slug) == desk).first()
        if cat:
            q = q.filter(Article.category_id == cat.id)
            desk_name = cat.name

    stories = q.order_by(Article.published_at.desc(), Article.id.desc()).limit(5).all()
    if not stories:
        return jsonify({'ok': False, 'error': 'No published stories available for podcast roundup.'}), 404

    if not cache_only and not intro_only:
        if not check_memory_headroom(max_rss_mb=350.0):
            cached_hit = get_or_generate_daily_roundup_audio(stories, desk_slug=desk, desk_name=desk_name, cache_only=True)
            if cached_hit.get('ok'):
                return jsonify(cached_hit), 200
            resp = jsonify({'ok': False, 'error': 'Audio studio is busy right now. Please tap play again shortly.'})
            resp.headers['Retry-After'] = '15'
            return resp, 503
        if not _allow_uncached_synthesis_for_ip():
            cached_hit = get_or_generate_daily_roundup_audio(stories, desk_slug=desk, desk_name=desk_name, cache_only=True)
            if cached_hit.get('ok'):
                return jsonify(cached_hit), 200
            resp = jsonify({'ok': False, 'error': 'Please wait a moment before generating another daily roundup.'})
            resp.headers['Retry-After'] = '30'
            return resp, 429

    try:
        res = get_or_generate_daily_roundup_audio(
            stories,
            desk_slug=desk,
            desk_name=desk_name,
            cache_only=cache_only,
            intro_only=intro_only,
        )
        if cache_only and not res.get('ok'):
            resp = jsonify(res)
            resp.headers['Cache-Control'] = 'no-store'
            return resp, 200
        if not res.get('ok'):
            return jsonify(res), 400
        resp = jsonify(res)
        resp.headers['Cache-Control'] = 'no-store' if res.get('stage') == 'intro' else 'public, max-age=30, must-revalidate'
        return resp, 200
    except Exception as exc:
        return jsonify({'ok': False, 'error': f'Roundup synthesis failed: {str(exc)[:140]}'}), 503


@api_bp.route('/audio/stream/<path:filename>')
def audio_stream(filename):
    """Serve cached MP3 audio from local Render disk with full HTTP Range support for instant seeking."""
    import os
    from flask import Response, abort
    from app.utils.audio_narrator import get_audio_cache_path

    safe_name = os.path.basename(filename)
    if not safe_name.endswith('.mp3'):
        abort(404)
    path = get_audio_cache_path(safe_name)
    if not os.path.isfile(path):
        abort(404)

    file_size = os.path.getsize(path)
    range_header = request.headers.get('Range')
    if range_header and range_header.startswith('bytes='):
        try:
            byte_range = range_header.split('=', 1)[1].split(',')[0].strip()
            start_str, end_str = byte_range.split('-', 1)
            start = int(start_str) if start_str else 0
            end = int(end_str) if end_str else file_size - 1
            start = max(0, min(start, file_size - 1))
            end = max(start, min(end, file_size - 1))
            length = end - start + 1
            with open(path, 'rb') as f:
                f.seek(start)
                chunk = f.read(length)
            resp = Response(chunk, 206, mimetype='audio/mpeg', direct_passthrough=True)
            resp.headers['Content-Range'] = f'bytes {start}-{end}/{file_size}'
            resp.headers['Accept-Ranges'] = 'bytes'
            resp.headers['Content-Length'] = str(length)
            resp.headers['Cache-Control'] = 'public, max-age=604800'
            return resp
        except Exception:
            pass

    with open(path, 'rb') as f:
        data = f.read()
    resp = Response(data, 200, mimetype='audio/mpeg')
    resp.headers['Accept-Ranges'] = 'bytes'
    resp.headers['Content-Length'] = str(file_size)
    resp.headers['Cache-Control'] = 'public, max-age=604800'
    return resp


# ===================================================================
# AI NEWS DESK CRON & BACKGROUND WORKER ENDPOINTS
# ===================================================================

def _authorize_cron_request() -> bool:
    import os, hmac
    from app.utils.ai_newsroom import compute_worker_signature

    secret = (os.getenv('CRON_SECRET') or '').strip()
    auth = (request.headers.get('Authorization') or '').strip()
    token = (request.args.get('token') or request.headers.get('X-Cron-Secret') or '').strip()
    sig = (request.headers.get('X-Alendtrend-Signature') or '').strip()

    if sig:
        raw_body = request.get_data(as_text=True) or ''
        expected = compute_worker_signature(raw_body)
        if hmac.compare_digest(sig, expected):
            return True
    if secret:
        if token and hmac.compare_digest(token, secret):
            return True
        if auth == f'Bearer {secret}':
            return True
        return False
    # If CRON_SECRET is not set yet, allow authenticated admins or same-origin internal pings
    return current_user.is_authenticated and current_user.role == 'admin'


@api_bp.route('/cron/ai-tick', methods=['GET', 'POST'])
def cron_ai_tick():
    """Scheduled automation tick: runs due AI News Desk batches and 12-hour DB pruning."""
    from flask import current_app
    from app.utils.ai_newsroom import run_scheduler_tick, launch_background_batch_thread

    if not _authorize_cron_request():
        return jsonify({'ok': False, 'error': 'Unauthorized'}), 401

    force = request.args.get('force') in ('1', 'true', 'yes')
    res = run_scheduler_tick(force_scheduled=force, site_origin=request.url_root.rstrip('/'))
    job = res.get('job') or {}
    if job.get('id') and job.get('status') == 'running' and not res.get('done'):
        launch_background_batch_thread(current_app._get_current_object(), int(job['id']))
    return jsonify(res)


@api_bp.route('/cron/ai-worker', methods=['POST'])
def cron_ai_worker():
    """Advance an active AIBatchJob step (can be pinged by external scheduler or internal worker)."""
    from app.utils.ai_newsroom import process_batch_job_step

    if not _authorize_cron_request():
        return jsonify({'ok': False, 'error': 'Unauthorized'}), 401

    payload = request.get_json(silent=True) or {}
    job_id = payload.get('job_id') or request.args.get('job_id', type=int)
    if not job_id:
        return jsonify({'ok': False, 'error': 'job_id is required'}), 400
    res = process_batch_job_step(int(job_id), concurrency=2)
    return jsonify(res)


@api_bp.route('/podcasts', methods=['GET'])
def api_list_podcasts():
    """Public JSON feed of published Original Audio & Video Podcasts."""
    from app.models.podcast import PodcastEpisode

    media_type = (request.args.get('type') or '').strip().lower()
    cat_slug = (request.args.get('category') or '').strip().lower()
    limit = min(max(request.args.get('limit', 24, type=int), 1), 60)

    q = PodcastEpisode.query.filter_by(status='published')
    if media_type in ('audio', 'video'):
        q = q.filter_by(media_type=media_type)
    if cat_slug:
        cat = Category.query.filter(db.func.lower(Category.slug) == cat_slug).first()
        if cat:
            q = q.filter_by(category_id=cat.id)

    rows = (
        q.order_by(PodcastEpisode.is_featured.desc(), PodcastEpisode.published_at.desc(), PodcastEpisode.id.desc())
        .limit(limit)
        .all()
    )
    return jsonify({'ok': True, 'count': len(rows), 'episodes': [r.to_dict() for r in rows]})


@api_bp.route('/podcasts/<int:episode_id>/play', methods=['POST'])
def api_track_podcast_play(episode_id):
    """Increment play count when a listener starts an original audio or video podcast."""
    from app.models.podcast import PodcastEpisode
    try:
        PodcastEpisode.query.filter_by(id=episode_id, status='published').update(
            {PodcastEpisode.play_count: PodcastEpisode.play_count + 1},
            synchronize_session=False,
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
    return ('', 204)