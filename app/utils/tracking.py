import hashlib
import uuid
from flask import request, after_this_request
from app.extensions import db
from app.models.view import ArticleView
from app.models.activity import ActivityLog
from datetime import datetime, timezone

def _client_ip():
    """Real visitor IP behind Cloudflare/Render (ProxyFix is also enabled)."""
    cf_ip = request.headers.get('CF-Connecting-IP')
    if cf_ip:
        return cf_ip.strip()
    xff = request.headers.get('X-Forwarded-For')
    if xff:
        return xff.split(',')[0].strip()
    return request.remote_addr or 'unknown'


_BOT_MARKERS = (
    'bot', 'crawl', 'spider', 'slurp', 'facebookexternalhit', 'twitterbot',
    'whatsapp', 'telegrambot', 'curl', 'wget', 'python-requests',
    'python-urllib', 'headless', 'lighthouse', 'pingdom', 'uptimerobot',
)


def _is_bot_request():
    ua = (request.user_agent.string or '').lower()
    return any(marker in ua for marker in _BOT_MARKERS)


def track_article_view(article_id):
    """Track one unique human view per reader per day.

    A view is counted once per (article, hashed IP, hashed visitor cookie)
    per calendar day. Bots, link-preview fetchers and logged-in staff are
    excluded. The visitor cookie (atn_vid) replaces the old session-cookie
    fallback, which was not stable. This function must never raise: a
    tracking failure can never be allowed to break the article page.
    """
    try:
        if _is_bot_request():
            return

        try:
            from flask_login import current_user
            if current_user.is_authenticated and getattr(current_user, 'role', '') in ('admin', 'editor', 'author'):
                return
        except Exception:
            pass

        visitor_id = request.cookies.get('atn_vid')
        if not visitor_id:
            visitor_id = uuid.uuid4().hex

            @after_this_request
            def _set_visitor_cookie(response):
                response.set_cookie(
                    'atn_vid', visitor_id,
                    max_age=365 * 24 * 3600,
                    httponly=True, samesite='Lax',
                )
                return response

        ip_hash = hashlib.md5(_client_ip().encode()).hexdigest()[:12]
        visitor_hash = hashlib.md5(str(visitor_id).encode()).hexdigest()[:12]

        today = datetime.now(timezone.utc).date()
        existing = ArticleView.query.filter(
            ArticleView.article_id == article_id,
            ArticleView.ip_address == ip_hash,
            ArticleView.session_id == visitor_hash,
            db.func.date(ArticleView.viewed_at) == today
        ).first()

        if not existing:
            view = ArticleView(
                article_id=article_id,
                ip_address=ip_hash,
                session_id=visitor_hash
            )
            db.session.add(view)
            db.session.commit()
    except Exception:
        db.session.rollback()


def log_activity(user_id, action, target_type=None, target_id=None, details=None):
    """Log user activity."""
    log = ActivityLog(
        user_id=user_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details
    )
    db.session.add(log)
    db.session.commit()

def get_article_stats(article_id):
    """Get view/like/comment stats for an article."""
    from app.models.view import ArticleView
    from app.models.like import ArticleLike
    from app.models.comment import Comment
    
    views = ArticleView.query.filter_by(article_id=article_id).count()
    unique_views = (db.session.query(db.func.count(db.distinct(ArticleView.ip_address)))
                    .filter(ArticleView.article_id == article_id).scalar() or 0)
    likes = ArticleLike.query.filter_by(article_id=article_id).count()
    comments = Comment.query.filter_by(article_id=article_id, is_approved=True).count()
    
    return {
        'views': views,
        'unique_views': unique_views,
        'likes': likes,
        'comments': comments
    }

def get_dashboard_stats():
    """Get overall dashboard statistics."""
    from app.models.article import Article
    from app.models.user import User
    from app.models.view import ArticleView
    from app.models.like import ArticleLike
    from app.models.comment import Comment
    from datetime import timedelta
    
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    
    return {
        'total_articles': Article.query.count(),
        'published_articles': Article.query.filter_by(status='published').count(),
        'draft_articles': Article.query.filter_by(status='draft').count(),
        'total_users': User.query.count(),
        'total_views': ArticleView.query.count(),
        'weekly_views': ArticleView.query.filter(ArticleView.viewed_at >= week_ago).count(),
        'total_likes': ArticleLike.query.count(),
        'total_comments': Comment.query.filter_by(is_approved=True).count(),
        'pending_comments': Comment.query.filter_by(is_approved=False).count(),
    }

def get_top_articles(limit=5, days=7):
    """Get most viewed articles."""
    from app.models.article import Article
    from app.models.view import ArticleView
    from sqlalchemy import func
    from datetime import timedelta
    
    since = datetime.now(timezone.utc) - timedelta(days=days)
    
    return (
        db.session.query(
            Article,
            func.count(ArticleView.id).label('view_count')
        )
        .join(ArticleView, Article.id == ArticleView.article_id)
        .filter(ArticleView.viewed_at >= since)
        .filter(Article.status == 'published')
        .group_by(Article.id)
        .order_by(func.count(ArticleView.id).desc())
        .limit(limit)
        .all()
    )

def get_top_authors(limit=5):
    """Get authors ranked by article count."""
    from app.models.article import Article
    from app.models.user import User
    from sqlalchemy import func
    
    return (
        db.session.query(
            User,
            func.count(Article.id).label('article_count')
        )
        .join(Article, Article.author_id == User.id)
        .filter(Article.status == 'published')
        .group_by(User.id)
        .order_by(func.count(Article.id).desc())
        .limit(limit)
        .all()
    )

def get_weekly_publishing_trend():
    """Get articles published per day for the last 7 days."""
    from app.models.article import Article
    from sqlalchemy import func
    from datetime import timedelta
    
    now = datetime.now(timezone.utc)
    days = []
    counts = []
    
    for i in range(6, -1, -1):
        day = now - timedelta(days=i)
        day_start = day.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        
        count = Article.query.filter(
            Article.published_at >= day_start,
            Article.published_at < day_end,
            Article.status == 'published'
        ).count()
        
        days.append(day.strftime('%a'))
        counts.append(count)
    
    return days, counts