from flask import Blueprint, render_template, request, abort, current_app
from app.models.article import Article
from app.models.category import Category
from app.utils.search import search_articles, get_related_by_category
from datetime import datetime, timezone

main_bp = Blueprint('main', __name__)

@main_bp.route('/')
def index():
    """BBC-style homepage with rotating hero."""
    from datetime import datetime, timezone
    
    now = datetime.now(timezone.utc)
    
    # Hero headlines — all articles marked as featured
    hero_articles = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.is_featured == True)
        .order_by(Article.published_at.desc())
        .limit(6)
        .all()
    )
    
    # Lead is first hero article (for backward compatibility)
    lead = hero_articles[0] if hero_articles else None
    
    # Latest News — ONLY news type, exclude hero articles
    hero_ids = [a.id for a in hero_articles]
    latest_news = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.content_type == 'news')
        .filter(~Article.id.in_(hero_ids) if hero_ids else True)
        .order_by(Article.published_at.desc())
        .limit(12)
        .all()
    )
    
    # Editor's Picks
    exclude = hero_ids + [a.id for a in latest_news]
    editors_picks = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.is_editors_pick == True)
        .filter(~Article.id.in_(exclude) if exclude else True)
        .order_by(Article.published_at.desc())
        .limit(4)
        .all()
    )
    
    # Featured Articles (not news, not hero)
    exclude.extend([a.id for a in editors_picks])
    featured_articles = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.is_featured == True)
        .filter(Article.content_type != 'news')
        .filter(~Article.id.in_(exclude) if exclude else True)
        .order_by(Article.published_at.desc())
        .limit(4)
        .all()
    )
    
    # More Stories
    exclude.extend([a.id for a in featured_articles])
    more_stories = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.content_type == 'article')
        .filter(~Article.id.in_(exclude) if exclude else True)
        .order_by(Article.published_at.desc())
        .limit(4)
        .all()
    )
    
    # Category sections
    exclude.extend([a.id for a in more_stories])
    category_sections = []
    all_categories = Category.query.filter_by(is_active=True).order_by(Category.sort_order, Category.name).all()
    
    for cat in all_categories:
        cat_articles = (
            Article.query
            .filter(Article.status == 'published')
            .filter(Article.category_id == cat.id)
            .filter(~Article.id.in_(exclude) if exclude else True)
            .order_by(Article.published_at.desc())
            .limit(4)
            .all()
        )
        if cat_articles:
            category_sections.append({'category': cat, 'articles': cat_articles})
    
    return render_template(
        'index.html',
        hero_articles=hero_articles,
        lead=lead,
        latest_news=latest_news,
        editors_picks=editors_picks,
        featured_articles=featured_articles,
        more_stories=more_stories,
        category_sections=category_sections,
    )



@main_bp.route('/article/<slug>')
def article(slug):
    """Single article page."""
    article = Article.query.filter_by(slug=slug).first_or_404()
    
    if article.status != 'published':
        from flask_login import current_user
        if not current_user.is_authenticated or current_user.role not in ('admin', 'editor'):
            abort(404)
    
    # Track view
    from app.utils.tracking import track_article_view
    track_article_view(article.id)
    
    related = get_related_by_category(article, limit=1)
    
    prev_article = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.published_at < article.published_at)
        .order_by(Article.published_at.desc())
        .first()
    )
    
    next_article = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.published_at > article.published_at)
        .order_by(Article.published_at.asc())
        .first()
    )
    
    return render_template(
        'article.html',
        article=article,
        related=related,
        prev_article=prev_article,
        next_article=next_article
    )
@main_bp.route('/category/<slug>')
def category(slug):
    """Category listing page with lead story + BBC grid + load more."""
    category = Category.query.filter_by(slug=slug).first_or_404()
    
    page = request.args.get('page', 1, type=int)
    per_page = 10
    
    articles_query = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.category_id == category.id)
        .order_by(Article.published_at.desc())
    )
    
    total = articles_query.count()
    articles = articles_query.limit(per_page).offset((page - 1) * per_page).all()
    
    # Lead story = most recent
    lead = articles[0] if articles and page == 1 else None
    # Remaining stories for grid
    grid_articles = articles[1:] if lead else articles
    
    has_more = (page * per_page) < total
    
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        # AJAX load more
        from flask import render_template as rt
        html = rt('partials/category_grid_items.html', articles=articles)
        return html
    
    return render_template(
        'category.html',
        category=category,
        lead=lead,
        articles=grid_articles,
        page=page,
        has_more=has_more,
        total=total
    )
@main_bp.route('/robots.txt')
def robots():
    """Robots.txt file."""
    from flask import make_response
    robots_txt = """User-agent: *
Allow: /
Sitemap: https://alendtrendnews.onrender.com/sitemap.xml
"""
    response = make_response(robots_txt)
    response.headers['Content-Type'] = 'text/plain'
    return response
@main_bp.route('/sitemap.xml')
def sitemap():
    """Generate XML sitemap."""
    from flask import make_response
    from app.models.article import Article
    
    pages = []
    
    # Homepage
    pages.append({
        'loc': 'https://alendtrendnews.onrender.com/',
        'changefreq': 'hourly',
        'priority': '1.0'
    })
    
    # Categories
    categories = Category.query.filter_by(is_active=True).all()
    for cat in categories:
        pages.append({
            'loc': f'https://alendtrendnews.onrender.com/category/{cat.slug}',
            'changefreq': 'daily',
            'priority': '0.7'
        })
    
    # Articles
    articles = Article.query.filter_by(status='published').all()
    for article in articles:
        lastmod = ''
        if article.updated_at:
            lastmod = article.updated_at.strftime('%Y-%m-%d')
        pages.append({
            'loc': f'https://alendtrendnews.onrender.com/article/{article.slug}',
            'changefreq': 'weekly',
            'priority': '0.8',
            'lastmod': lastmod
        })
    
    sitemap_xml = render_template('sitemap.xml', pages=pages)
    response = make_response(sitemap_xml)
    response.headers['Content-Type'] = 'application/xml'
    return response
@main_bp.route('/search')
def search():
    """Search results page."""
    query = request.args.get('q', '').strip()
    page = request.args.get('page', 1, type=int)
    per_page = current_app.config['ITEMS_PER_PAGE']
    
    if not query:
        return render_template('search.html', query='', articles=[], total=0)
    
    offset = (page - 1) * per_page
    articles, total = search_articles(query, limit=per_page, offset=offset)
    
    return render_template('search.html', query=query, articles=articles, total=total, page=page, per_page=per_page)
