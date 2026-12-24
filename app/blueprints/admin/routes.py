import os, uuid, json
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app, abort, jsonify
from flask_login import login_required, current_user
from slugify import slugify
from datetime import datetime, timezone, timedelta
from werkzeug.utils import secure_filename
from app.extensions import db
from app.models.article import Article
from app.models.category import Category
from app.models.media import Media
from app.models.user import User
from app.models.revision import ArticleRevision
from app.models.ad import Advertisement
from app.models.comment import Comment
from app.models.like import ArticleLike
from app.models.bookmark import Bookmark
from app.models.activity import ActivityLog
from app.models.view import ArticleView
from app.utils.decorators import admin_required, editor_required
from app.utils.tracking import (
    log_activity, get_article_stats, get_dashboard_stats,
    get_top_articles, get_top_authors, get_weekly_publishing_trend
)
from app.services.article_service import publish_article, unpublish_article
from PIL import Image as PILImage

admin_bp = Blueprint('admin', __name__)


@admin_bp.after_request
def _invalidate_public_caches_on_write(response):
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and response.status_code < 400:
        try:
            from app.utils.ttl_cache import ttl_invalidate
            ttl_invalidate(
                'home_html_v1',
                'global_breaking',
                'global_categories',
                'global_active_ads',
                'sitemap_xml',
                'news_sitemap_xml',
            )
        except Exception:
            pass
    return response


ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'mp4', 'webm', 'pdf'}

@admin_bp.before_request
def restrict_newsroom():
    # Reader profile uploads and public sponsored links share this blueprint.
    if (request.endpoint not in ('admin.upload_avatar', 'admin.ad_click')
            and current_user.is_authenticated
            and current_user.role not in ('admin', 'editor', 'author', 'reporter')):
        abort(403)


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def parse_datetime(value):
    """Convert form datetime string to Python datetime object."""
    if not value:
        return None
    try:
        return datetime.strptime(value, '%Y-%m-%dT%H:%M').replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None

def resize_image(filepath, max_width=400):
    """Resize and crop avatar to square."""
    try:
        img = PILImage.open(filepath)
        
        # Resize if wider than max_width
        if img.width > max_width:
            ratio = max_width / img.width
            img = img.resize((max_width, int(img.height * ratio)), PILImage.LANCZOS)
        
        # Center crop to square
        size = min(img.width, img.height)
        left = (img.width - size) // 2
        top = (img.height - size) // 2
        right = left + size
        bottom = top + size
        img = img.crop((left, top, right, bottom))
        
        # Final resize to 200x200
        img.thumbnail((200, 200), PILImage.LANCZOS)
        img.save(filepath, quality=80, optimize=True)
    except Exception as e:
        print(f"Image resize error: {e}")
# ===================================================================
# DASHBOARD
# ===================================================================

@admin_bp.route('/')
@login_required
def redirect_to_dashboard():
    return redirect(url_for('admin.dashboard'))

@admin_bp.route('/dashboard')
@login_required
def dashboard():
    # Filter stats by user role
    if current_user.role in ('reporter', 'author'):
        # Only show own stats
        base_query = Article.query.filter_by(author_id=current_user.id)
        stats = {
            'total_articles': base_query.count(),
            'published_articles': base_query.filter_by(status='published').count(),
            'draft_articles': base_query.filter_by(status='draft').count(),
            'total_users': 0,
            'weekly_views': 0,
        }
        top_articles = []
        top_authors = []
        recent_activity = []
        pending_comments = 0
    else:
        stats = get_dashboard_stats()
        top_articles = get_top_articles(limit=5, days=7)
        top_authors = get_top_authors(limit=5)
        recent_activity = ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(10).all()
        pending_comments = Comment.query.filter_by(is_approved=False).count()
    
    trend_days, trend_counts = get_weekly_publishing_trend()
    
    # Recent articles — filtered for reporter/author
    if current_user.role in ('reporter', 'author'):
        recent_articles = Article.query.filter_by(author_id=current_user.id).order_by(Article.updated_at.desc()).limit(8).all()
    else:
        recent_articles = Article.query.order_by(Article.updated_at.desc()).limit(8).all()
    
    return render_template(
        'admin/dashboard.html',
        stats=stats,
        top_articles=top_articles,
        top_authors=top_authors,
        trend_days=trend_days,
        trend_counts=trend_counts,
        recent_activity=recent_activity,
        recent_articles=recent_articles,
        pending_comments=pending_comments
    )

# ===================================================================
# ARTICLES
# ===================================================================

@admin_bp.route('/articles')
@login_required
def articles():
    page = request.args.get('page', 1, type=int)
    status = request.args.get('status', '')
    category_id = request.args.get('category', type=int)
    search = request.args.get('search', '').strip()
    author_id = request.args.get('author', type=int)
    
    query = Article.query
    
    # Role-based filtering
    if current_user.role in ('reporter', 'author'):
        query = query.filter_by(author_id=current_user.id)
    elif current_user.role in ('admin', 'editor') and author_id:
        query = query.filter_by(author_id=author_id)
    
    if status:
        query = query.filter_by(status=status)
    if category_id:
        query = query.filter_by(category_id=category_id)
    if search:
        query = query.filter(Article.title.ilike(f'%{search}%'))
    
    articles = query.order_by(Article.updated_at.desc()).paginate(page=page, per_page=15, error_out=False)
    categories = Category.query.order_by(Category.name).all()
    
    article_stats = {}
    for a in articles.items:
        article_stats[a.id] = get_article_stats(a.id)
    
    authors = []
    if current_user.role in ('admin', 'editor'):
        authors = User.query.filter(User.role.in_(['admin', 'editor', 'author', 'reporter'])).all()
    
    return render_template(
        'admin/articles.html',
        articles=articles,
        categories=categories,
        authors=authors,
        article_stats=article_stats,
        current_status=status,
        current_category=category_id,
        current_author=author_id,
        current_search=search
    )

@admin_bp.route('/articles/bulk', methods=['POST'])
@login_required
def bulk_action():
    action = request.form.get('action')
    article_ids = request.form.getlist('article_ids')
    
    if not article_ids:
        flash('No articles selected.', 'error')
        return redirect(url_for('admin.articles'))
    
    articles = Article.query.filter(Article.id.in_(article_ids)).all()
    
    # Permission check for each article
    if current_user.role in ('reporter', 'author'):
        articles = [a for a in articles if a.author_id == current_user.id]
    
    if action == 'publish':
        for article in articles:
            if current_user.can_publish(article) and article.status != 'published':
                publish_article(article, current_user)
                log_activity(current_user.id, 'published', 'article', article.id, f'Published: {article.title}')
        flash(f'Articles published.', 'success')
    
    elif action == 'delete':
        for article in articles:
            if current_user.can_delete(article):
                # Delete related records first
                ArticleView.query.filter_by(article_id=article.id).delete()
                ArticleLike.query.filter_by(article_id=article.id).delete()
                Bookmark.query.filter_by(article_id=article.id).delete()
                Comment.query.filter_by(article_id=article.id).delete()
                ArticleRevision.query.filter_by(article_id=article.id).delete()
                log_activity(current_user.id, 'deleted', 'article', article.id, f'Deleted: {article.title}')
                db.session.delete(article)
            db.session.commit()
            flash('Articles deleted.', 'info')

    
    elif action == 'category':
        new_category = request.form.get('new_category', type=int)
        if new_category:
            for article in articles:
                article.category_id = new_category
            db.session.commit()
            flash('Category updated.', 'success')
    
    return redirect(url_for('admin.articles'))

@admin_bp.route('/articles/new', methods=['GET', 'POST'])
@login_required
def new_article():
    categories = Category.query.filter_by(is_active=True).order_by(Category.name).all()
    
    if request.method == 'POST':
        title = request.form.get('title', '').strip()
        if not title:
            flash('Title is required.', 'error')
            return render_template('admin/editor.html', categories=categories, article=None)
        
        content_json = request.form.get('content_json', '[]')
        try:
            content_blocks = json.loads(content_json)
        except json.JSONDecodeError:
            body = request.form.get('body', '').strip()
            content_blocks = [{"type": "paragraph", "content": body}] if body else []
        # Get breaking duration
        breaking_duration = request.form.get('breaking_duration', '180')
        try:
            breaking_minutes = int(breaking_duration)
        except:
            breaking_minutes = 180

        article = Article(
            title=title,
            subtitle=request.form.get('subtitle', '').strip(),
            content_type=request.form.get('content_type', 'article'),
            content_blocks=content_blocks,
            status='draft',
            author_id=current_user.id,
            category_id=request.form.get('category_id', type=int) or None,
            is_featured=request.form.get('is_featured') == 'on',
            is_editors_pick=request.form.get('is_editors_pick') == 'on',
            featured_image=request.form.get('featured_image', '').strip() or None,
            featured_image_alt=request.form.get('featured_image_alt', '').strip() or None,
            featured_image_caption=request.form.get('featured_image_caption', '').strip() or None,
            featured_image_credit=request.form.get('featured_image_credit', '').strip() or None,
            publish_at=parse_datetime(request.form.get('publish_at')),
            is_breaking=request.form.get('is_breaking') == 'on',
            breaking_until=datetime.now(timezone.utc) + timedelta(minutes=breaking_minutes) if request.form.get('is_breaking') == 'on' else None,

            
        )
        # If content_type is 'live', handle accordingly
        if article.content_type == 'live':
            article.content_type = 'news'  # Or keep as 'live' if you want a separate type
        article.update_searchable_text()
        db.session.add(article)
        db.session.commit()
        
        log_activity(current_user.id, 'created', 'article', article.id, f'Created: {article.title}')
        
        action = request.form.get('action', 'save')
        if action == 'publish' and current_user.can_publish(article):
            publish_article(article, current_user)
            log_activity(current_user.id, 'published', 'article', article.id, f'Published: {article.title}')
            flash('Article published!', 'success')
            return redirect(url_for('admin.articles'))
        
        flash('Article saved as draft.', 'success')
        return redirect(url_for('admin.edit_article', article_id=article.id))
    
    return render_template('admin/editor.html', categories=categories, article=None)

@admin_bp.route('/articles/<int:article_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_article(article_id):
    article = Article.query.get_or_404(article_id)
    
    if not current_user.can_edit(article):
        flash('You do not have permission to edit this article.', 'error')
        return redirect(url_for('admin.articles'))
    
    categories = Category.query.filter_by(is_active=True).order_by(Category.name).all()
    
    if request.method == 'POST':
        autosave = request.form.get('action') == 'autosave'
        if autosave and article.status != 'draft':
            return jsonify(saved=False), 409
        title = request.form.get('title', '').strip()
        if autosave and not title:
            return jsonify(saved=False), 400
        if not title:
            flash('Title is required.', 'error')
            return render_template('admin/editor.html', categories=categories, article=article)
        
        revision = article.create_revision(current_user.id, request.form.get('change_summary', '').strip())
        db.session.add(revision)
        
        content_json = request.form.get('content_json', '[]')
        try:
            content_blocks = json.loads(content_json)
        except json.JSONDecodeError:
            if autosave:
                return jsonify(saved=False), 400
            content_blocks = article.content_blocks
        
        breaking_duration = request.form.get('breaking_duration', '180')
        try:
            breaking_minutes = int(breaking_duration)
        except:
            breaking_minutes = 180
        article.title = title
        article.subtitle = request.form.get('subtitle', '').strip()
        article.content_type = request.form.get('content_type', article.content_type)
        article.content_blocks = content_blocks
        article.category_id = request.form.get('category_id', type=int) or None
        article.is_featured = request.form.get('is_featured') == 'on'
        article.is_editors_pick = request.form.get('is_editors_pick') == 'on'
        article.featured_image = request.form.get('featured_image', '').strip() or None
        article.featured_image_alt = request.form.get('featured_image_alt', '').strip() or None
        article.featured_image_caption = request.form.get('featured_image_caption', '').strip() or None
        article.featured_image_credit = request.form.get('featured_image_credit', '').strip() or None
        was_breaking = article.is_breaking
        article.is_breaking = request.form.get('is_breaking') == 'on'
        if not article.is_breaking:
            article.breaking_until = None
        elif not was_breaking or request.form.get('reset_breaking') == '1':
            article.breaking_until = datetime.now(timezone.utc) + timedelta(minutes=breaking_minutes)

        if 'publish_at' in request.form:
            article.publish_at = parse_datetime(request.form.get('publish_at'))
        
        # Live type handling
        if article.content_type == 'live':
            article.content_type = 'news'
        article.update_searchable_text()
        db.session.commit()
        
        if autosave:
            return jsonify(saved=True)
        log_activity(current_user.id, 'edited', 'article', article.id, f'Edited: {article.title}')
        
        action = request.form.get('action', 'save')
        if action == 'publish' and current_user.can_publish(article):
            publish_article(article, current_user)
            log_activity(current_user.id, 'published', 'article', article.id, f'Published: {article.title}')
            flash('Article published!', 'success')
            return redirect(url_for('admin.articles'))
        
        flash('Article updated.', 'success')
        return redirect(url_for('admin.edit_article', article_id=article.id))
    
    return render_template('admin/editor.html', categories=categories, article=article)

@admin_bp.route('/articles/<int:article_id>/publish', methods=['POST'])
@login_required
def publish(article_id):
    article = Article.query.get_or_404(article_id)
    if not current_user.can_publish(article):
        abort(403)
    publish_article(article, current_user)
    log_activity(current_user.id, 'published', 'article', article.id, f'Published: {article.title}')
    flash('Article published!', 'success')
    return redirect(url_for('admin.articles'))
@admin_bp.route('/media/search')
@login_required
def search_media():
    """API endpoint for searching media — returns JSON."""
    search = request.args.get('search', '').strip()
    page = request.args.get('page', 1, type=int)
    per_page = 30
    
    query = Media.query
    
    if search:
        query = query.filter(Media.original_filename.ilike(f'%{search}%'))
    
    media_items = query.order_by(Media.created_at.desc()).paginate(page=page, per_page=per_page, error_out=False)
    
    return jsonify({
        'media': [{
            'id': m.id,
            'url': m.url,
            'filename': m.filename,
            'original_filename': m.original_filename,
            'width': m.width,
            'height': m.height,
        } for m in media_items.items],
        'has_more': media_items.has_next,
        'total': media_items.total
    })
@admin_bp.route('/articles/<int:article_id>/delete', methods=['POST'])
@login_required
def delete_article(article_id):
    article = Article.query.get_or_404(article_id)
    if not current_user.can_delete(article):
        abort(403)
    
    # Delete related records
    ArticleView.query.filter_by(article_id=article.id).delete()
    ArticleLike.query.filter_by(article_id=article.id).delete()
    Bookmark.query.filter_by(article_id=article.id).delete()
    Comment.query.filter_by(article_id=article.id).delete()
    ArticleRevision.query.filter_by(article_id=article.id).delete()
    
    log_activity(current_user.id, 'deleted', 'article', article.id, f'Deleted: {article.title}')
    db.session.delete(article)
    db.session.commit()
    flash('Article deleted permanently.', 'info')
    return redirect(url_for('admin.articles'))


# ===================================================================
# COMMENTS
# ===================================================================

@admin_bp.route('/comments')
@login_required
def comments():
    if not current_user.can_moderate_comments():
        abort(403)
    page = request.args.get('page', 1, type=int)
    comments = Comment.query.order_by(Comment.created_at.desc()).paginate(page=page, per_page=20, error_out=False)
    return render_template('admin/comments.html', comments=comments)

@admin_bp.route('/comments/<int:comment_id>/delete', methods=['POST'])
@login_required
def delete_comment(comment_id):
    if not current_user.can_moderate_comments():
        abort(403)
    comment = Comment.query.get_or_404(comment_id)
    log_activity(current_user.id, 'deleted', 'comment', comment.id, f'Deleted comment')
    db.session.delete(comment)
    db.session.commit()
    flash('Comment deleted.', 'info')
    return redirect(url_for('admin.comments'))

@admin_bp.route('/comments/<int:comment_id>/approve', methods=['POST'])
@login_required
def approve_comment(comment_id):
    if not current_user.can_moderate_comments():
        abort(403)
    comment = Comment.query.get_or_404(comment_id)
    comment.is_approved = True
    db.session.commit()
    flash('Comment approved.', 'success')
    return redirect(url_for('admin.comments'))

# ===================================================================
# USERS
# ===================================================================

@admin_bp.route('/users')
@login_required
@admin_required
def users():
    search = request.args.get('search', '').strip()
    role_filter = request.args.get('role', '')
    page = request.args.get('page', 1, type=int)
    
    query = User.query
    
    if search:
        query = query.filter(
            User.name.ilike(f'%{search}%') | User.email.ilike(f'%{search}%')
        )
    if role_filter:
        query = query.filter_by(role=role_filter)
    
    users = query.order_by(User.created_at.desc()).paginate(page=page, per_page=25, error_out=False)
    
    return render_template(
        'admin/users.html',
        users=users,
        search=search,
        role_filter=role_filter
    )

@admin_bp.route('/users/create', methods=['POST'])
@login_required
@admin_required
def create_user():
    name = request.form.get('name', '').strip()
    email = request.form.get('email', '').strip().lower()
    password = request.form.get('password', '')
    role = request.form.get('role', 'reader')
    
    if not name or not email or not password:
        flash('All fields are required.', 'error')
        return redirect(url_for('admin.users'))
    
    if User.query.filter_by(email=email).first():
        flash('Email already exists.', 'error')
        return redirect(url_for('admin.users'))
    
    user = User(name=name, email=email, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    
    log_activity(current_user.id, 'created', 'user', user.id, f'Created user: {user.name}')
    flash(f'User {user.name} created successfully!', 'success')
    return redirect(url_for('admin.users'))

@admin_bp.route('/users/<int:user_id>/role', methods=['POST'])
@login_required
@admin_required
def update_user_role(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash('You cannot change your own role.', 'error')
        return redirect(url_for('admin.users'))
    
    new_role = request.form.get('role', 'reader')
    if new_role in ('admin', 'editor', 'author', 'reporter', 'reader'):
        old_role = user.role
        user.role = new_role
        db.session.commit()
        log_activity(current_user.id, 'updated_role', 'user', user.id, f'Changed {user.name} from {old_role} to {new_role}')
        flash(f'{user.name} role updated to {new_role}.', 'success')
    return redirect(url_for('admin.users'))

@admin_bp.route('/users/<int:user_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash('You cannot delete yourself.', 'error')
        return redirect(url_for('admin.users'))
    
    # Delete user's content
    Comment.query.filter_by(user_id=user.id).delete()
    ArticleLike.query.filter_by(user_id=user.id).delete()
    Bookmark.query.filter_by(user_id=user.id).delete()
    ActivityLog.query.filter_by(user_id=user.id).delete()
    
    # Handle articles — reassign or delete
    Article.query.filter_by(author_id=user.id).update({'author_id': current_user.id})
    
    log_activity(current_user.id, 'deleted', 'user', user.id, f'Deleted user: {user.name}')
    db.session.delete(user)
    db.session.commit()
    
    flash(f'User {user.name} deleted. Their articles have been reassigned to you.', 'info')
    return redirect(url_for('admin.users'))

@admin_bp.route('/users/<int:user_id>/avatar', methods=['POST'])
@login_required
def upload_avatar(user_id):
    """Upload avatar to Cloudinary."""
    user = User.query.get_or_404(user_id)
    
    if not current_user.can_manage_users() and current_user.id != user.id:
        abort(403)
    
    if 'avatar' not in request.files:
        flash('No file selected.', 'error')
        return redirect(request.referrer or url_for('admin.users'))
    
    file = request.files['avatar']
    if not file.filename:
        flash('No file selected.', 'error')
        return redirect(request.referrer or url_for('admin.users'))
    
    if not allowed_file(file.filename):
        flash('Invalid file type.', 'error')
        return redirect(request.referrer or url_for('admin.users'))
    
    from app.utils.cloudinary_helper import upload_to_cloudinary
    
    # Upload to Cloudinary
    try:
        result = upload_to_cloudinary(file, folder='avatars')
        user.avatar = result['url']
        db.session.commit()
        flash('Avatar updated!', 'success')
    except Exception as e:
        print(f"Cloudinary upload error: {e}")
        flash('Upload failed. Please try again.', 'error')
    
    return redirect(request.referrer or url_for('admin.users'))

# ===================================================================
# MEDIA
# ===================================================================

@admin_bp.route('/media')
@login_required
def media_library():
    page = request.args.get('page', 1, type=int)
    media_items = Media.query.order_by(Media.created_at.desc()).paginate(page=page, per_page=30, error_out=False)
    return render_template('admin/media.html', media=media_items)

@admin_bp.route('/media/upload', methods=['POST'])
@login_required
def upload_media():
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    
    file = request.files['file']
    if not file.filename or not allowed_file(file.filename):
        return jsonify({'error': 'Invalid file'}), 400
    
    # Try Cloudinary first
    if current_app.config.get('CLOUDINARY_CLOUD_NAME'):
        from app.utils.cloudinary_helper import upload_to_cloudinary
        try:
            result = upload_to_cloudinary(file)
            
            media = Media(
                filename=result['url'],  # Store the full Cloudinary URL
                original_filename=secure_filename(file.filename),
                mime_type=f"image/{result.get('format', 'jpg')}",
                file_size=result.get('size', 0),
                width=result.get('width'),
                height=result.get('height'),
                uploaded_by_id=current_user.id
            )
            db.session.add(media)
            db.session.commit()
            
            return jsonify({
                'success': True,
                'media': {
                    'id': media.id,
                    'url': result['url'],
                    'filename': media.filename,
                    'original_filename': media.original_filename,
                    'width': media.width,
                    'height': media.height,
                }
            })
        except Exception as e:
            print(f"Cloudinary error: {e}")
            return jsonify({'error': f'Cloudinary upload failed: {str(e)}'}), 500
    
    return jsonify({'error': 'Cloudinary not configured'}), 500
# ===================================================================
# CATEGORIES
# ===================================================================

@admin_bp.route('/categories')
@login_required
@admin_required
def manage_categories():
    """Manage categories page."""
    categories = Category.query.order_by(Category.sort_order, Category.name).all()
    return render_template('admin/categories.html', categories=categories)


@admin_bp.route('/categories/add', methods=['POST'])
@login_required
@admin_required
def add_category():
    """Add a new category."""
    name = request.form.get('name', '').strip()
    slug = request.form.get('slug', '').strip()
    description = request.form.get('description', '').strip()
    color = request.form.get('color', '#2563EB').strip()
    
    if not name:
        flash('Category name is required.', 'error')
        return redirect(url_for('admin.manage_categories'))
    
    if not slug:
        slug = slugify(name, max_length=100)
    
    if Category.query.filter_by(slug=slug).first():
        flash('A category with this slug already exists.', 'error')
        return redirect(url_for('admin.manage_categories'))
    
    category = Category(
        name=name,
        slug=slug,
        description=description,
        color=color,
        is_active=True
    )
    db.session.add(category)
    db.session.commit()
    
    log_activity(current_user.id, 'created', 'category', category.id, f'Created category: {category.name}')
    flash(f'Category "{category.name}" added!', 'success')
    return redirect(url_for('admin.manage_categories'))


@admin_bp.route('/categories/<int:category_id>/edit', methods=['POST'])
@login_required
@admin_required
def edit_category(category_id):
    """Edit an existing category."""
    category = Category.query.get_or_404(category_id)
    
    category.name = request.form.get('name', category.name).strip()
    new_slug = request.form.get('slug', category.slug).strip()
    
    if new_slug and new_slug != category.slug:
        if Category.query.filter_by(slug=new_slug).first():
            flash('Slug already in use.', 'error')
            return redirect(url_for('admin.manage_categories'))
        category.slug = new_slug
    
    category.description = request.form.get('description', '').strip()
    category.color = request.form.get('color', category.color).strip()
    category.is_active = request.form.get('is_active') == 'on'
    category.sort_order = request.form.get('sort_order', category.sort_order, type=int)
    
    db.session.commit()
    log_activity(current_user.id, 'edited', 'category', category.id, f'Edited category: {category.name}')
    flash(f'Category "{category.name}" updated!', 'success')
    return redirect(url_for('admin.manage_categories'))


@admin_bp.route('/categories/<int:category_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_category(category_id):
    """Delete a category."""
    category = Category.query.get_or_404(category_id)
    
    # Check if category has articles
    article_count = Article.query.filter_by(category_id=category_id).count()
    if article_count > 0:
        flash(f'Cannot delete "{category.name}", it has {article_count} articles. Reassign them first.', 'error')
        return redirect(url_for('admin.manage_categories'))
    
    name = category.name
    db.session.delete(category)
    db.session.commit()
    log_activity(current_user.id, 'deleted', 'category', category.id, f'Deleted category: {name}')
    flash(f'Category "{name}" deleted.', 'info')
    return redirect(url_for('admin.manage_categories'))
# ===================================================================
# ADVERTISEMENTS
# ===================================================================

@admin_bp.route('/ads')
@login_required
@admin_required
def manage_ads():
    """Manage advertisements."""
    ads = Advertisement.query.order_by(Advertisement.created_at.desc()).all()
    return render_template('admin/ads.html', ads=ads)


@admin_bp.route('/ads/add', methods=['POST'])
@login_required
@admin_required
def add_ad():
    """Add a new advertisement."""
    title = request.form.get('title', '').strip()
    image_url = request.form.get('image_url', '').strip()
    link_url = request.form.get('link_url', '').strip()
    position = request.form.get('position', 'header')
    priority = request.form.get('priority', 0, type=int)
    
    if not title or not image_url or not link_url:
        flash('Title, image, and link are required.', 'error')
        return redirect(url_for('admin.manage_ads'))
    
    ad = Advertisement(
        title=title,
        image_url=image_url,
        link_url=link_url,
        position=position,
        priority=priority,
        is_active=True
    )
    db.session.add(ad)
    db.session.commit()
    
    flash(f'Ad "{title}" added!', 'success')
    return redirect(url_for('admin.manage_ads'))


@admin_bp.route('/ads/<int:ad_id>/toggle', methods=['POST'])
@login_required
@admin_required
def toggle_ad(ad_id):
    """Pause or activate an ad."""
    ad = Advertisement.query.get_or_404(ad_id)
    ad.is_active = not ad.is_active
    db.session.commit()
    status = 'activated' if ad.is_active else 'paused'
    flash(f'Ad "{ad.title}" {status}.', 'info')
    return redirect(url_for('admin.manage_ads'))


@admin_bp.route('/ads/pause-all', methods=['POST'])
@login_required
@admin_required
def pause_all_ads():
    """Pause every active ad so none shows on the site."""
    count = Advertisement.query.filter_by(is_active=True).update({'is_active': False})
    db.session.commit()
    flash(f'{count} ad(s) paused.', 'info')
    return redirect(url_for('admin.manage_ads'))


@admin_bp.route('/ads/<int:ad_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_ad(ad_id):
    """Delete an advertisement."""
    ad = Advertisement.query.get_or_404(ad_id)
    title = ad.title
    db.session.delete(ad)
    db.session.commit()
    flash(f'Ad "{title}" deleted.', 'info')
    return redirect(url_for('admin.manage_ads'))


@admin_bp.route('/ads/<int:ad_id>/click')
def ad_click(ad_id):
    """Track ad click and redirect."""
    ad = Advertisement.query.get_or_404(ad_id)
    ad.increment_clicks()
    db.session.commit()
    return redirect(ad.link_url)


# ===================================================================
# AI NEWS DESK STUDIO (EXACT FULL AUTONOMOUS WIRE & CURATOR ROUTES)
# ===================================================================

@admin_bp.route('/ai-newsroom', methods=['GET', 'POST'])
@login_required
@admin_required
def ai_newsroom():
    """Manage autonomous Desk AI schedule, smart placement, training playbook, and sources."""
    from app.models.setting import SiteSetting
    from app.models.ai_news import AISource, AIRunLog
    from app.utils.ai_newsroom import get_nvidia_api_key, get_schedule_telemetry

    AISource.ensure_defaults(sync_missing=False)

    if request.method == 'POST':
        interval = max(15, min(10080, request.form.get('ai_interval_minutes', 120, type=int) or 120))
        per_run = max(1, min(15, request.form.get('ai_articles_per_run', 3, type=int) or 3))
        brk_thresh = max(60, min(98, request.form.get('ai_breaking_threshold', 88, type=int) or 88))
        hero_thresh = max(50, min(95, request.form.get('ai_hero_threshold', 76, type=int) or 76))
        region_mix = request.form.get('ai_region_mix', 'balanced').strip().lower()
        if region_mix not in ('balanced', 'nigeria', 'international'):
            region_mix = 'balanced'

        sched_pub = request.form.get('ai_scheduled_publish_mode', 'auto').strip().lower()
        updates = {
            'ai_enabled': '1' if request.form.get('ai_enabled') == 'on' else '0',
            'ai_auto_publish': '0' if sched_pub == 'manual' else '1',
            'ai_mirror_images_r2': '1' if request.form.get('ai_mirror_images_r2') == 'on' else '0',
            'ai_add_photo_credit': '1' if request.form.get('ai_add_photo_credit') == 'on' else '0',
            'ai_add_video_credit': '1' if request.form.get('ai_add_video_credit') == 'on' else '0',
            'ai_include_video': '1' if request.form.get('ai_include_video') == 'on' else '0',
            'ai_smart_placement': '1' if request.form.get('ai_smart_placement') == 'on' else '0',
            'enable_audio_briefing': '1' if request.form.get('enable_audio_briefing') == 'on' else '0',
            'ai_interval_minutes': str(interval),
            'ai_articles_per_run': str(per_run),
            'ai_breaking_threshold': str(brk_thresh),
            'ai_hero_threshold': str(hero_thresh),
            'ai_region_mix': region_mix,
            'ai_tone': request.form.get('ai_tone', '').strip(),
            'ai_training_playbook': request.form.get('ai_training_playbook', '').strip(),
        }
        if request.form.get('clear_ai_key') == 'on':
            updates['ai_nvidia_api_key'] = ''
        elif request.form.get('ai_nvidia_api_key', '').strip():
            updates['ai_nvidia_api_key'] = request.form.get('ai_nvidia_api_key', '').strip()
        SiteSetting.set_many(updates)
        log_activity(current_user.id, 'updated_ai_newsroom', 'ai_newsroom', 0, f'Interval={interval}m, AutoEnabled={updates["ai_enabled"]}')
        flash('Desk AI schedule & Editorial Playbook saved!', 'success')
        return redirect(url_for('admin.ai_newsroom'))

    settings = SiteSetting.get_all()
    sources = AISource.query.order_by(AISource.region.desc(), AISource.is_active.desc(), AISource.name.asc()).all()
    ng_count = sum(1 for s in sources if (s.region or '') == 'nigeria')
    intl_count = len(sources) - ng_count
    recent_logs = AIRunLog.query.order_by(AIRunLog.created_at.desc()).limit(40).all()
    total_generated = AIRunLog.query.filter(AIRunLog.status.in_(['published', 'draft'])).count()
    categories = Category.query.filter_by(is_active=True).order_by(Category.sort_order, Category.name).all()
    telemetry = get_schedule_telemetry()

    return render_template(
        'admin/ai_newsroom.html',
        settings=settings,
        sources=sources,
        ng_count=ng_count,
        intl_count=intl_count,
        recent_logs=recent_logs,
        review_queue=(db.session.query(Article, AIRunLog)
                      .join(AIRunLog, AIRunLog.article_id == Article.id)
                      .filter(Article.status.in_(['draft', 'review']))
                      .order_by(AIRunLog.created_at.desc()).limit(40).all()),
        total_generated=total_generated,
        categories=categories,
        telemetry=telemetry,
        has_nvidia_key=bool(get_nvidia_api_key(settings)),
        env_has_key=bool((os.getenv('NVIDIA_API_KEY') or '').strip()),
        no_welcome=True,
    )


@admin_bp.route('/ai-newsroom/batch/start', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_batch_start():
    """Start a persistent background Desk AI batch (auto or manual) and launch Render worker thread."""
    from app.utils.ai_newsroom import create_batch_job, launch_background_batch_thread

    data = request.get_json(silent=True) or {}
    count = max(1, min(25, int(data.get('count') or 5)))
    publish_mode = str(data.get('publish_mode') or 'auto').strip().lower()
    if publish_mode not in ('auto', 'manual'):
        publish_mode = 'auto'
    region_mode = str(data.get('region_mode') or 'balanced').strip().lower()
    placement_override = str(data.get('placement_override') or 'auto').strip().lower()
    source_id = data.get('source_id') or None
    if source_id:
        try:
            source_id = int(source_id)
        except Exception:
            source_id = None

    preselected_items = data.get('items') if isinstance(data.get('items'), list) else None
    trigger_type = 'scout' if preselected_items is not None else 'manual'

    res = create_batch_job(
        target_count=count,
        publish_mode=publish_mode,
        region_mode=region_mode,
        placement_override=placement_override,
        source_id=source_id,
        trigger_type=trigger_type,
        started_by_id=current_user.id,
        preselected_items=preselected_items,
        site_origin=request.url_root.rstrip('/'),
    )
    if res.get('ok') and (res.get('job') or {}).get('status') == 'running':
        launch_background_batch_thread(current_app._get_current_object(), int(res['job']['id']))
    return jsonify(res), (200 if res.get('ok') else 400)


@admin_bp.route('/ai-newsroom/status', methods=['GET'])
@login_required
@admin_required
def ai_newsroom_status():
    """Live telemetry JSON: schedule countdown, active background batch progress, and live log events."""
    from app.utils.ai_newsroom import get_schedule_telemetry
    return jsonify({'ok': True, **get_schedule_telemetry()})


@admin_bp.route('/ai-newsroom/batch/<int:job_id>/step', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_batch_step(job_id):
    """Fallback step-pump if the background thread hasn't advanced a running job recently."""
    from app.models.ai_news import AIBatchJob
    from app.utils.ai_newsroom import is_batch_thread_active, launch_background_batch_thread

    job = db.session.get(AIBatchJob, job_id)
    if not job:
        return jsonify({'ok': False, 'done': True, 'error': 'Job not found.'}), 404
    if job.status != 'running':
        return jsonify({'ok': True, 'done': True, 'job': job.to_dict()}), 200
    if not is_batch_thread_active(job_id):
        launch_background_batch_thread(current_app._get_current_object(), job_id)
    return jsonify({'ok': True, 'done': False, 'job': job.to_dict()}), 200


@admin_bp.route('/ai-newsroom/batch/<int:job_id>/stop', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_batch_stop(job_id):
    """Gracefully stop an active background batch job."""
    from app.models.ai_news import AIBatchJob

    job = db.session.get(AIBatchJob, job_id)
    if not job:
        return jsonify({'ok': False, 'error': 'Job not found'}), 404
    if job.status == 'running':
        job.status = 'stopped'
        job.finished_at = datetime.now(timezone.utc)
        job.append_event(f'Stopped by {current_user.name} after {job.completed_count} story(s).', 'warning')
        db.session.commit()
    return jsonify({'ok': True, 'job': job.to_dict()})


@admin_bp.route('/ai-newsroom/schedule/tick', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_schedule_tick():
    """Triggered automatically when the live countdown clock hits 00:00:00 (or Run Now)."""
    from app.utils.ai_newsroom import run_scheduler_tick, launch_background_batch_thread

    data = request.get_json(silent=True) or {}
    force_now = bool(data.get('force'))
    res = run_scheduler_tick(force_scheduled=force_now, site_origin=request.url_root.rstrip('/'))
    job = res.get('job') or {}
    if job.get('id') and job.get('status') == 'running' and not res.get('done'):
        launch_background_batch_thread(current_app._get_current_object(), int(job['id']))
    return jsonify(res), (200 if res.get('ok') else 500)


@admin_bp.route('/ai-newsroom/scout', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_scout():
    """Live Breaking Wire Scout: scans Nigerian & International feeds in parallel."""
    from app.utils.ai_newsroom import scout_live_headlines

    data = request.get_json(silent=True) or {}
    region = str(data.get('region') or 'balanced').strip().lower()
    try:
        limit = max(6, min(30, int(data.get('limit') or 24)))
    except (TypeError, ValueError):
        return jsonify({'error': 'Invalid headline limit.'}), 400
    res = scout_live_headlines(region=region, limit=limit)
    return jsonify(res)


@admin_bp.route('/ai-newsroom/write-url', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_write_url():
    """Write & smartly place a full editorial story from ANY single news article URL."""
    from app.utils.ai_newsroom import generate_from_single_url

    is_json = request.is_json
    data = request.get_json(silent=True) if is_json else request.form
    url = str((data or {}).get('url') or '').strip()
    source_name = str((data or {}).get('source_name') or '').strip()
    category_slug = str((data or {}).get('category_slug') or '').strip()
    placement_override = str((data or {}).get('placement_override') or 'auto').strip().lower()

    if not url or len(url) > 600 or not url.startswith(('http://', 'https://')):
        if is_json:
            return jsonify({'ok': False, 'error': 'Please provide a valid http(s) news article URL.'}), 400
        flash('Please provide a valid http(s) news article URL.', 'error')
        return redirect(url_for('admin.ai_newsroom'))

    fine_tune = str((data or {}).get('fine_tune', '1')).lower() in ('1', 'true', 'yes', 'on')

    try:
        res = generate_from_single_url(
            article_url=url,
            source_name=source_name,
            category_slug=category_slug,
            placement_override=placement_override,
            draft_only=str((data or {}).get('draft_only', '0')).lower() not in ('0', 'false'),
            author_user=current_user,
            fine_tune=fine_tune,
        )
    except Exception as e:
        res = {'ok': False, 'error': str(e)[:200]}

    if is_json:
        return jsonify(res), (200 if res.get('ok') else 400)

    if res.get('ok') and res.get('article'):
        art = res['article']
        flash(f'Story saved as {art["status"]} — {art["title"][:60]}', 'success')
    else:
        flash(res.get('error') or 'Could not generate story from URL.', 'error')
    return redirect(url_for('admin.ai_newsroom'))


@admin_bp.route('/ai-newsroom/recurate', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_recurate():
    """Let Desk AI intelligently refresh Breaking, Hero Lead & Spotlight picks."""
    from app.utils.ai_newsroom import ai_recurate_frontpage

    try:
        res = ai_recurate_frontpage()
    except Exception as e:
        res = {'ok': False, 'error': str(e)[:180]}

    if res.get('ok'):
        flash(f'Front page curated ({res["hero_count"]} Hero, {res["spotlight_count"]} Spotlight): {res["summary"]}', 'success')
    else:
        flash(res.get('error') or 'Front-page curation failed.', 'error')
    return redirect(url_for('admin.ai_newsroom'))


@admin_bp.route('/ai-newsroom/sources/sync-defaults', methods=['POST'])
@login_required
@admin_required
def ai_sources_sync_defaults():
    """Sync all 35 verified top Nigerian & International news feeds."""
    from app.models.ai_news import AISource

    added = AISource.ensure_defaults(sync_missing=True)
    flash(f'Synced news wire directory! Added {added} new verified Nigerian & International source(s).', 'success')
    return redirect(url_for('admin.ai_newsroom'))


@admin_bp.route('/ai-newsroom/sources/add', methods=['POST'])
@login_required
@admin_required
def ai_source_add():
    """Add any news website or RSS/Atom feed (supports both form POST & JSON)."""
    from app.models.ai_news import AISource

    is_json = request.is_json
    data = request.get_json(silent=True) if is_json else request.form
    name = str((data or {}).get('name') or '').strip()
    url = str((data or {}).get('url') or '').strip()
    region = str((data or {}).get('region') or 'international').strip().lower()
    if region not in ('nigeria', 'international'):
        region = 'international'
    category_slug = str((data or {}).get('category_slug') or '').strip() or None

    if not name or not url:
        if is_json:
            return jsonify({'ok': False, 'error': 'Source name and URL are required.'}), 400
        flash('Source name and URL are required.', 'error')
        return redirect(url_for('admin.ai_newsroom'))
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    if AISource.query.filter_by(url=url).first():
        if is_json:
            return jsonify({'ok': False, 'error': 'This source URL already exists.'}), 400
        flash('This source URL is already in your directory.', 'warning')
        return redirect(url_for('admin.ai_newsroom'))

    src = AISource(name=name[:160], url=url[:500], region=region, category_slug=category_slug, is_active=True, is_default=False)
    db.session.add(src)
    db.session.commit()
    if is_json:
        return jsonify({'ok': True, 'source': {'id': src.id, 'name': src.name, 'url': src.url, 'region': src.region, 'is_active': src.is_active}})
    flash(f'Added "{name}" ({region.title()}) to AI News Desk!', 'success')
    return redirect(url_for('admin.ai_newsroom'))


@admin_bp.route('/ai-newsroom/sources/<int:source_id>/toggle', methods=['POST'])
@login_required
@admin_required
def ai_source_toggle(source_id):
    from app.models.ai_news import AISource

    src = AISource.query.get_or_404(source_id)
    src.is_active = not src.is_active
    db.session.commit()
    if request.is_json:
        return jsonify({'ok': True, 'id': src.id, 'is_active': src.is_active})
    flash(f'Source "{src.name}" {"enabled" if src.is_active else "paused"}.', 'info')
    return redirect(url_for('admin.ai_newsroom'))


@admin_bp.route('/ai-newsroom/sources/<int:source_id>/delete', methods=['POST'])
@login_required
@admin_required
def ai_source_delete(source_id):
    from app.models.ai_news import AISource

    src = AISource.query.get_or_404(source_id)
    name = src.name
    db.session.delete(src)
    db.session.commit()
    if request.is_json:
        return jsonify({'ok': True, 'id': source_id})
    flash(f'Removed source "{name}".', 'info')
    return redirect(url_for('admin.ai_newsroom'))


from app.blueprints.admin.podcast_routes import register_podcast_routes as _register_podcast_routes
_register_podcast_routes(admin_bp)
