import hashlib
from flask import request, session
from app.extensions import db
from app.models.view import ArticleView
from app.models.activity import ActivityLog
from datetime import datetime, timezone

def track_article_view(article_id):
    """Track unique article view by IP + session."""
    ip = request.remote_addr or 'unknown'
    session_id = session.get('_id', request.cookies.get('session', 'unknown'))
    
    # Hash for privacy
    ip_hash = hashlib.md5(ip.encode()).hexdigest()[:12]
    session_hash = hashlib.md5(str(session_id).encode()).hexdigest()[:12]
    
    # Check if this IP+session already viewed this article today
    today = datetime.now(timezone.utc).date()
    existing = ArticleView.query.filter(
        ArticleView.article_id == article_id,
        ArticleView.ip_address == ip_hash,
        ArticleView.session_id == session_hash,
        db.func.date(ArticleView.viewed_at) == today
    ).first()
    
    if not existing:
        view = ArticleView(
            article_id=article_id,
            ip_address=ip_hash,
            session_id=session_hash
        )
        db.session.add(view)
        db.session.commit()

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
    unique_views = ArticleView.query.filter_by(article_id=article_id).distinct(ArticleView.ip_address).count()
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