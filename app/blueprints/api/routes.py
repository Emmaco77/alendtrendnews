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
    page = request.args.get('page', 1, type=int)
    per_page = min(request.args.get('per_page', 20, type=int), 100)
    category_slug = request.args.get('category')
    
    query = Article.query.filter(Article.status == 'published')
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