from datetime import datetime, timezone
from app.extensions import db

def _make_aware(dt):
    """Convert naive datetime to UTC-aware datetime."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt

def publish_article(article, user):
    """Publish an article — set status, timestamps."""
    now = datetime.now(timezone.utc)
    
    # Fix timezone on publish_at before comparing
    publish_at = _make_aware(article.publish_at)
    
    article.status = 'published'
    
    if publish_at and publish_at > now:
        article.published_at = publish_at
    else:
        article.published_at = now
    
    # Create revision
    revision = article.create_revision(user.id, 'Published')
    db.session.add(revision)
    db.session.commit()
    
    return article

def unpublish_article(article):
    """Unpublish an article."""
    article.status = 'draft'
    article.published_at = None
    db.session.commit()
    return article

def schedule_article(article, publish_at):
    """Schedule article for future publishing."""
    article.status = 'ready'
    article.publish_at = _make_aware(publish_at)
    db.session.commit()
    return article