from app.extensions import db
from app.models.article import Article
from sqlalchemy import or_

def search_articles(query: str, limit: int = 20, offset: int = 0):
    """Basic search that works on both SQLite and PostgreSQL."""
    if not query or len(query.strip()) < 2:
        return [], 0
    
    query = query.strip()
    search_term = f'%{query}%'
    
    # Simple LIKE-based search (works on all databases)
    search_query = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.published_at.isnot(None))
        .filter(
            or_(
                Article.title.ilike(search_term),
                Article.subtitle.ilike(search_term),
                Article.searchable_text.ilike(search_term),
                Article.ai_summary.ilike(search_term),
            )
        )
    )
    
    # Get total count
    total = search_query.count()
    
    # Order by recency
    results = (
        search_query
        .order_by(Article.published_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    
    return results, total

def related_articles(article, limit=4):
    """Find related articles by category."""
    if not article.category_id:
        return []
    
    related = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.id != article.id)
        .filter(Article.category_id == article.category_id)
        .order_by(Article.published_at.desc())
        .limit(limit)
        .all()
    )
    
    return related
def get_related_by_category(article, limit=4):
    """Get related articles from same category."""
    if not article or not article.category_id:
        return []
    
    return (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.id != article.id)
        .filter(Article.category_id == article.category_id)
        .order_by(Article.published_at.desc())
        .limit(limit)
        .all()
    )

def get_related_by_tags(article, limit=4):
    """Get articles with similar content."""
    if not article:
        return []
    
    # Simple: get more from same category, excluding already fetched
    existing_ids = {article.id}
    
    return (
        Article.query
        .filter(Article.status == 'published')
        .filter(~Article.id.in_(existing_ids))
        .order_by(Article.published_at.desc())
        .limit(limit)
        .all()
    )
