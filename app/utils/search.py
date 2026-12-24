from app.extensions import db
from app.models.article import Article
from sqlalchemy import or_
from sqlalchemy.orm import defer, joinedload


def _card_opts():
    return (
        joinedload(Article.category),
        joinedload(Article.author),
        defer(Article.content_blocks),
        defer(Article.searchable_text),
        defer(Article.ai_bullets),
    )


def search_articles(query: str, limit: int = 20, offset: int = 0):
    """Basic search that works on both SQLite and PostgreSQL with deferred heavy columns."""
    if not query or len(query.strip()) < 2:
        return [], 0

    query = query.strip()
    search_term = f'%{query}%'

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

    total = search_query.count()
    results = (
        search_query
        .options(*_card_opts())
        .order_by(Article.published_at.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )
    return results, total


def related_articles(article, limit=4):
    """Find related articles by category with deferred heavy columns."""
    if not article or not article.category_id:
        return []

    return (
        Article.query
        .options(*_card_opts())
        .filter(Article.status == 'published')
        .filter(Article.id != article.id)
        .filter(Article.category_id == article.category_id)
        .order_by(Article.published_at.desc())
        .limit(limit)
        .all()
    )


def get_related_by_category(article, limit=4):
    """Get related articles from same category with deferred heavy columns."""
    return related_articles(article, limit=limit)


def get_related_by_tags(article, limit=4):
    """Get recent articles excluding current story with deferred heavy columns."""
    if not article:
        return []

    return (
        Article.query
        .options(*_card_opts())
        .filter(Article.status == 'published')
        .filter(Article.id != article.id)
        .order_by(Article.published_at.desc())
        .limit(limit)
        .all()
    )
