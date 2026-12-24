from flask import Blueprint, render_template, request, abort, current_app, make_response, session
from sqlalchemy.orm import defer, joinedload
from app.models.article import Article
from app.models.category import Category
from app.utils.search import search_articles, get_related_by_category
from app.utils.ttl_cache import ttl_get, ttl_set, ttl_get_or_set
from datetime import datetime, timezone

main_bp = Blueprint('main', __name__)


def _card_opts():
    """Defer heavy article JSON/text columns and eager-load category/author to slash Supabase egress."""
    return (
        joinedload(Article.category),
        joinedload(Article.author),
        defer(Article.content_blocks),
        defer(Article.searchable_text),
        defer(Article.ai_bullets),
    )


@main_bp.route('/')
def index():
    """BBC-style homepage with rotating hero, single-batch category query, and anonymous 45s HTML TTL cache."""
    from flask_login import current_user

    use_html_cache = (
        not current_user.is_authenticated
        and not session.get('_flashes')
        and not request.args
    )
    if use_html_cache:
        cached_html = ttl_get('home_html_v1')
        if cached_html is not None:
            return cached_html

    opts = _card_opts()

    # Hero headlines — all articles marked as featured
    hero_articles = (
        Article.query
        .options(*opts)
        .filter(Article.status == 'published')
        .filter(Article.is_featured == True)
        .order_by(Article.published_at.desc())
        .limit(6)
        .all()
    )

    lead = hero_articles[0] if hero_articles else None
    hero_ids = [a.id for a in hero_articles]

    # Latest News — ONLY news type, exclude hero articles
    latest_news = (
        Article.query
        .options(*opts)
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
        .options(*opts)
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
        .options(*opts)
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
        .options(*opts)
        .filter(Article.status == 'published')
        .filter(Article.content_type == 'article')
        .filter(~Article.id.in_(exclude) if exclude else True)
        .order_by(Article.published_at.desc())
        .limit(4)
        .all()
    )

    # Category sections — ONE single deferred batch query instead of 10+ N+1 queries!
    exclude.extend([a.id for a in more_stories])
    all_categories = Category.query.filter_by(is_active=True).order_by(Category.sort_order, Category.name).all()
    cat_ids = [c.id for c in all_categories]
    cat_buckets: dict[int, list] = {cid: [] for cid in cat_ids}
    if cat_ids:
        pool_rows = (
            Article.query
            .options(*opts)
            .filter(Article.status == 'published')
            .filter(Article.category_id.in_(cat_ids))
            .filter(~Article.id.in_(exclude) if exclude else True)
            .order_by(Article.published_at.desc())
            .limit(min(80, max(24, len(cat_ids) * 6)))
            .all()
        )
        for art in pool_rows:
            bucket = cat_buckets.get(art.category_id)
            if bucket is not None and len(bucket) < 4:
                bucket.append(art)

    category_sections = [
        {'category': cat, 'articles': cat_buckets[cat.id]}
        for cat in all_categories
        if cat_buckets.get(cat.id)
    ]

    html = render_template(
        'index.html',
        hero_articles=hero_articles,
        lead=lead,
        latest_news=latest_news,
        editors_picks=editors_picks,
        featured_articles=featured_articles,
        more_stories=more_stories,
        category_sections=category_sections,
        has_audio_stories=bool(hero_articles or latest_news),
    )
    if use_html_cache:
        ttl_set('home_html_v1', html, 45.0)
    return html


@main_bp.route('/audio')
def audio():
    """Dedicated AlendtrendNews Audio & Two-Host AI Podcast Hub."""
    from app.extensions import db
    from app.utils.audio_narrator import estimate_audio_duration, format_duration
    from app.blueprints.api.routes import time_ago_str

    active_desk = (request.args.get('desk') or '').strip().lower()
    audio_desks = Category.query.filter_by(is_active=True).order_by(Category.sort_order, Category.name).all()

    q = (
        Article.query
        .options(*_card_opts())
        .filter(Article.status == 'published')
    )
    if active_desk and active_desk != 'all':
        cat = Category.query.filter(db.func.lower(Category.slug) == active_desk).first()
        if cat:
            q = q.filter(Article.category_id == cat.id)
        else:
            active_desk = ''

    rows = q.order_by(Article.published_at.desc()).limit(14).all()
    audio_briefing = []
    for a in rows:
        est = estimate_audio_duration(a)
        audio_briefing.append({
            'id': a.id,
            'slug': a.slug,
            'title': a.display_title,
            'summary': a.get_excerpt(160),
            'category': a.category.name if a.category else 'News',
            'image': a.featured_image or '',
            'published_ago': time_ago_str(a.published_at) if a.published_at else '',
            'duration_seconds': est,
            'duration_label': format_duration(est),
            'url': f'/article/{a.slug}',
        })

    # Newsroom Original Audio & Video Podcasts
    original_podcasts = []
    try:
        from app.models.podcast import PodcastEpisode
        pq = PodcastEpisode.query.filter_by(status='published')
        if active_desk:
            cat_f = Category.query.filter(db.func.lower(Category.slug) == active_desk).first()
            if cat_f:
                pq = pq.filter_by(category_id=cat_f.id)
        original_podcasts = (
            pq.order_by(PodcastEpisode.is_featured.desc(), PodcastEpisode.published_at.desc(), PodcastEpisode.id.desc())
            .limit(24)
            .all()
        )
    except Exception:
        original_podcasts = []

    return render_template(
        'audio.html',
        audio_briefing=audio_briefing,
        original_podcasts=original_podcasts,
        audio_desks=audio_desks,
        active_desk=active_desk,
        no_welcome=True,
    )


@main_bp.route('/podcast/<slug>')
def podcast_detail(slug):
    """Dedicated broadcast episode page for a newsroom-uploaded Original Audio or Video Podcast."""
    from flask_login import current_user
    from app.models.podcast import PodcastEpisode

    ep = PodcastEpisode.query.filter_by(slug=slug).first_or_404()
    if ep.status != 'published':
        if not (current_user.is_authenticated and current_user.role in ('admin', 'editor')):
            abort(404)

    more_episodes = (
        PodcastEpisode.query
        .filter(PodcastEpisode.status == 'published', PodcastEpisode.id != ep.id)
        .order_by(PodcastEpisode.is_featured.desc(), PodcastEpisode.published_at.desc(), PodcastEpisode.id.desc())
        .limit(8)
        .all()
    )
    return render_template('podcast_detail.html', episode=ep, more_episodes=more_episodes, no_welcome=True)


@main_bp.route('/article/<slug>')
def article(slug):
    """Single article page."""
    article = (
        Article.query
        .options(joinedload(Article.category), joinedload(Article.author), defer(Article.searchable_text))
        .filter_by(slug=slug)
        .first_or_404()
    )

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
        .options(*_card_opts())
        .filter(Article.status == 'published')
        .filter(Article.published_at < article.published_at)
        .order_by(Article.published_at.desc())
        .first()
    )

    next_article = (
        Article.query
        .options(*_card_opts())
        .filter(Article.status == 'published')
        .filter(Article.published_at > article.published_at)
        .order_by(Article.published_at.asc())
        .first()
    )

    linked_podcasts = []
    try:
        from app.models.podcast import PodcastEpisode
        linked_podcasts = (
            PodcastEpisode.query
            .filter_by(article_id=article.id, status='published')
            .order_by(PodcastEpisode.is_featured.desc(), PodcastEpisode.published_at.desc())
            .limit(4)
            .all()
        )
    except Exception:
        linked_podcasts = []

    return render_template(
        'article.html',
        article=article,
        linked_podcasts=linked_podcasts,
        related=related,
        prev_article=prev_article,
        next_article=next_article
    )


@main_bp.route('/category/<slug>')
def category(slug):
    """Category listing page with lead story + BBC grid + load more."""
    category = Category.query.filter_by(slug=slug).first_or_404()

    page = request.args.get('page', 1, type=int)
    if page < 1:
        abort(404)
    per_page = 10

    articles_query = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.category_id == category.id)
        .order_by(Article.published_at.desc(), Article.id.desc())
    )

    total = articles_query.count()
    if page > 1 and (page - 1) * per_page >= total:
        abort(404)
    articles = (
        articles_query
        .options(*_card_opts())
        .limit(per_page)
        .offset((page - 1) * per_page)
        .all()
    )

    lead = articles[0] if articles and page == 1 else None
    grid_articles = articles[1:] if lead else articles
    has_more = (page * per_page) < total

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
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
    site_url = current_app.config.get('SITE_URL', 'https://alendtrendnews.com').rstrip('/')
    robots_txt = f"""User-agent: *
Allow: /
Disallow: /admin/
Disallow: /auth/

User-agent: GPTBot
Disallow: /

User-agent: ClaudeBot
Disallow: /

User-agent: Google-Extended
Disallow: /

Sitemap: {site_url}/sitemap.xml
Sitemap: {site_url}/news-sitemap.xml
"""
    response = make_response(robots_txt)
    response.headers['Content-Type'] = 'text/plain'
    return response


@main_bp.route('/sitemap.xml')
def sitemap():
    """Generate lightweight XML sitemap (column-projected + 10-minute TTL cached)."""
    site_url = current_app.config.get('SITE_URL', 'https://alendtrendnews.com').rstrip('/')

    def _build_sitemap():
        from app.models.podcast import PodcastEpisode
        pages = [{'loc': f'{site_url}/', 'changefreq': 'hourly', 'priority': '1.0'}]
        cat_rows = Category.query.with_entities(Category.slug).filter_by(is_active=True).all()
        for (cslug,) in cat_rows:
            pages.append({
                'loc': f'{site_url}/category/{cslug}',
                'changefreq': 'daily',
                'priority': '0.7',
            })
        for path in (
            'audio', 'about-us', 'advertise', 'contact', 'editorial-policy',
            'corrections', 'privacy-policy', 'terms-of-service',
        ):
            pages.append({'loc': f'{site_url}/{path}', 'changefreq': 'weekly', 'priority': '0.6'})
        try:
            for (pslug,) in PodcastEpisode.query.with_entities(PodcastEpisode.slug).filter_by(status='published').limit(500):
                pages.append({'loc': f'{site_url}/podcast/{pslug}', 'changefreq': 'weekly', 'priority': '0.7'})
        except Exception:
            pass
        art_rows = (
            Article.query
            .with_entities(Article.slug, Article.updated_at, Article.published_at, Article.author_id)
            .filter_by(status='published')
            .order_by(Article.published_at.desc())
            .limit(2000)
            .all()
        )
        authors = set()
        for slug_val, upd, pub, author_id in art_rows:
            if author_id:
                authors.add(author_id)
            dt = upd or pub
            pages.append({
                'loc': f'{site_url}/article/{slug_val}',
                'changefreq': 'weekly',
                'priority': '0.8',
                'lastmod': dt.strftime('%Y-%m-%d') if dt else '',
            })
        for author_id in sorted(authors):
            pages.append({'loc': f'{site_url}/author/{author_id}', 'changefreq': 'weekly', 'priority': '0.5'})
        return render_template('sitemap.xml', pages=pages)

    sitemap_xml = ttl_get_or_set('sitemap_xml', 600.0, _build_sitemap)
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


# ---------------------------------------------------------------------------
# Trust, legal and discovery routes (added for AdSense approval + SEO).
# None of these change existing routes, templates or the database schema.
# ---------------------------------------------------------------------------

@main_bp.route('/ads.txt')
def ads_txt():
    """ads.txt — authorised digital sellers file for Google AdSense."""
    response = make_response(
        "# Former AdSense publisher ID removed for the new Google account.\n"
        "# The new publisher line will be added here once the new account issues its ID.\n"
    )
    response.headers['Content-Type'] = 'text/plain; charset=utf-8'
    return response


@main_bp.route('/privacy-policy')
def privacy_policy():
    # no_ads: Google guidance says a privacy-policy page used in consent
    # messages must not itself host ad tags.
    return render_template('pages/privacy-policy.html', no_ads=True)


@main_bp.route('/terms-of-service')
def terms_of_service():
    return render_template('pages/terms-of-service.html')


@main_bp.route('/about-us')
def about_us():
    return render_template('pages/about-us.html')


@main_bp.route('/contact')
def contact():
    return render_template('pages/contact.html')


@main_bp.route('/advertise')
def advertise():
    return render_template('pages/advertise.html')


@main_bp.route('/editorial-policy')
def editorial_policy():
    return render_template('pages/editorial-policy.html')


@main_bp.route('/corrections')
def corrections():
    return render_template('pages/corrections.html')


@main_bp.route('/author/<int:user_id>')
def author(user_id):
    """Public author page: identity + their published stories."""
    from app.models.user import User
    author = User.query.get_or_404(user_id)
    page = request.args.get('page', 1, type=int)
    if page < 1:
        abort(404)
    per_page = current_app.config['ITEMS_PER_PAGE']

    query = (
        Article.query
        .filter(Article.status == 'published')
        .filter(Article.author_id == author.id)
        .order_by(Article.published_at.desc(), Article.id.desc())
    )
    total = query.count()
    if total == 0:
        abort(404)
    if page > 1 and (page - 1) * per_page >= total:
        abort(404)
    articles = query.options(*_card_opts()).limit(per_page).offset((page - 1) * per_page).all()
    return render_template(
        'pages/author.html',
        author=author, articles=articles,
        total=total, page=page, per_page=per_page,
    )


@main_bp.route('/news-sitemap.xml')
def news_sitemap():
    """Google News sitemap: only articles from the last 48 hours (deferred + 5-min TTL cached)."""
    from datetime import timedelta
    site_url = current_app.config.get('SITE_URL', 'https://alendtrendnews.com').rstrip('/')

    def _build_news_sitemap():
        since = datetime.now(timezone.utc) - timedelta(days=2)
        articles = (
            Article.query
            .options(defer(Article.content_blocks), defer(Article.searchable_text), defer(Article.ai_bullets))
            .filter(Article.status == 'published')
            .filter(Article.published_at >= since)
            .order_by(Article.published_at.desc())
            .limit(500)
            .all()
        )
        return render_template('news_sitemap.xml', articles=articles, site_url=site_url)

    xml = ttl_get_or_set('news_sitemap_xml', 300.0, _build_news_sitemap)
    response = make_response(xml)
    response.headers['Content-Type'] = 'application/xml'
    return response


@main_bp.route('/llms.txt')
def llms_txt():
    """Plain-text site guide for AI crawlers (no ranking guarantee)."""
    from flask import make_response
    site_url = current_app.config.get('SITE_URL', 'https://alendtrendnews.com').rstrip('/')
    site_name = current_app.config.get('SITE_NAME', 'AlendtrendNews')
    description = (
        current_app.config.get('SITE_DESCRIPTION')
        or 'Your trusted source for breaking news and in-depth analysis'
    )
    categories = Category.query.filter_by(is_active=True).order_by(Category.name).all()
    lines = [
        f'# {site_name}',
        '',
        f'> {description}',
        '',
        '## Categories',
        '',
    ]
    for cat in categories:
        lines.append(f'- [{cat.name}]({site_url}/category/{cat.slug})')
    lines += [
        '',
        '## Key pages',
        '',
        f'- [Home]({site_url}/)',
        f'- [About Us]({site_url}/about-us)',
        f'- [Editorial Policy]({site_url}/editorial-policy)',
        f'- [Corrections]({site_url}/corrections)',
        f'- [Contact]({site_url}/contact)',
        '',
    ]
    response = make_response('\n'.join(lines))
    response.headers['Content-Type'] = 'text/plain; charset=utf-8'
    return response
