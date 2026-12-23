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
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'mp4', 'webm', 'pdf'}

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
            slug=slugify(title, max_length=200),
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
        title = request.form.get('title', '').strip()
        if not title:
            flash('Title is required.', 'error')
            return render_template('admin/editor.html', categories=categories, article=article)
        
        revision = article.create_revision(current_user.id, request.form.get('change_summary', '').strip())
        db.session.add(revision)
        
        content_json = request.form.get('content_json', '[]')
        try:
            content_blocks = json.loads(content_json)
        except json.JSONDecodeError:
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
        # Breaking news — set ONCE
        article.is_breaking = request.form.get('is_breaking') == 'on'
        if article.is_breaking:
            article.breaking_until = datetime.now(timezone.utc) + timedelta(minutes=breaking_minutes)
        else:
            article.breaking_until = None
            
        # Schedule
        article.publish_at = parse_datetime(request.form.get('publish_at'))
        
        # Live type handling
        if article.content_type == 'live':
            article.content_type = 'news'
        article.update_searchable_text()
        db.session.commit()
        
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
# AI NEWS DESK STUDIO (AUTONOMOUS MULTI-SOURCE WIRE & CURATOR)
# ===================================================================

@admin_bp.route('/ai-newsroom')
@login_required
@admin_required
def ai_newsroom():
    """AI News Desk command center for AlendtrendNews admins."""
    from app.models.setting import SiteSetting
    from app.models.ai_news import AISource, AIRunLog, AIBatchJob
    from app.utils.ai_newsroom import get_nvidia_api_key

    AISource.ensure_defaults(sync_missing=False)
    settings = SiteSetting.get_all()
    api_key = get_nvidia_api_key(settings)
    masked_key = f"{api_key[:8]}••••{api_key[-4:]}" if len(api_key) >= 14 else ('Configured' if api_key else '')

    sources = AISource.query.order_by(AISource.region.desc(), AISource.name.asc()).all()
    categories = Category.query.filter_by(is_active=True).order_by(Category.name.asc()).all()
    recent_logs = AIRunLog.query.order_by(AIRunLog.created_at.desc()).limit(30).all()
    active_job = AIBatchJob.query.filter_by(status='running').order_by(AIBatchJob.id.desc()).first()
    last_job = active_job or AIBatchJob.query.order_by(AIBatchJob.id.desc()).first()

    # Compute countdown seconds to next scheduled run
    next_run_seconds = None
    if settings.get('ai_enabled', '0') == '1':
        interval_min = max(15, int(settings.get('ai_interval_minutes') or 120))
        last_str = (settings.get('ai_last_auto_run_at') or '').strip()
        if last_str:
            try:
                last_dt = datetime.fromisoformat(last_str)
                if last_dt.tzinfo is None:
                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                elapsed = (datetime.now(timezone.utc) - last_dt).total_seconds()
                next_run_seconds = max(0, int(interval_min * 60 - elapsed))
            except Exception:
                next_run_seconds = interval_min * 60
        else:
            next_run_seconds = 0

    return render_template(
        'admin/ai_newsroom.html',
        settings=settings,
        has_api_key=bool(api_key),
        masked_key=masked_key,
        sources=sources,
        categories=categories,
        recent_logs=recent_logs,
        active_job=active_job.to_dict() if active_job else None,
        last_job=last_job.to_dict() if last_job else None,
        next_run_seconds=next_run_seconds,
        no_welcome=True,
    )


@admin_bp.route('/ai-newsroom/settings', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_save_settings():
    """Save NVIDIA API key, schedule cadence, and Desk AI editorial preferences."""
    from app.models.setting import SiteSetting

    data = request.get_json(silent=True) or request.form
    updates = {}

    raw_key = (data.get('nvidia_api_key') or '').strip()
    if raw_key and '••••' not in raw_key:
        updates['nvidia_api_key'] = raw_key
    if data.get('clear_api_key') in (True, '1', 'true'):
        updates['nvidia_api_key'] = ''

    for field, allowed_bool in (
        ('ai_enabled', True),
        ('ai_auto_publish', True),
        ('ai_include_media', True),
        ('ai_mirror_images_r2', True),
        ('ai_show_photo_credit', True),
        ('ai_show_video_credit', True),
        ('enable_audio_briefing', True),
    ):
        if field in data:
            val = data.get(field)
            updates[field] = '1' if str(val).strip().lower() in ('1', 'true', 'yes', 'on') else '0'

    if 'ai_interval_minutes' in data:
        try:
            updates['ai_interval_minutes'] = str(max(15, min(1440, int(data.get('ai_interval_minutes') or 120))))
        except Exception:
            pass
    if 'ai_articles_per_run' in data:
        try:
            updates['ai_articles_per_run'] = str(max(1, min(15, int(data.get('ai_articles_per_run') or 3))))
        except Exception:
            pass
    if 'ai_region_mix' in data:
        rm = (data.get('ai_region_mix') or 'balanced').strip().lower()
        if rm in ('balanced', 'nigeria', 'international'):
            updates['ai_region_mix'] = rm
    if 'ai_editorial_tone' in data:
        updates['ai_editorial_tone'] = (data.get('ai_editorial_tone') or '').strip()[:600]

    if updates:
        SiteSetting.set_many(updates)
        log_activity(current_user.id, 'updated', 'ai_newsroom', 0, 'Updated AI News Desk settings')

    return jsonify({'ok': True, 'saved': list(updates.keys())})


@admin_bp.route('/ai-newsroom/test-api', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_test_api():
    """Verify NVIDIA NIM API key and automatically benchmark the fastest available model."""
    from app.models.setting import SiteSetting
    from app.utils.ai_newsroom import test_nvidia_api_and_pick_best_model, get_nvidia_api_key

    data = request.get_json(silent=True) or {}
    key = (data.get('nvidia_api_key') or '').strip()
    if not key or '••••' in key:
        key = get_nvidia_api_key(SiteSetting.get_all())
    if not key:
        return jsonify({'ok': False, 'error': 'Please enter your NVIDIA API key first.'}), 400

    res = test_nvidia_api_and_pick_best_model(key)
    if res.get('ok'):
        save_map = {'nvidia_api_key': key}
        if res.get('best_model'):
            save_map['nvidia_model'] = res['best_model']
        SiteSetting.set_many(save_map)
        return jsonify({
            'ok': True,
            'message': f"Connected! Fastest verified model selected ({res.get('latency_ms', '?')} ms).",
            'latency_ms': res.get('latency_ms'),
        })
    return jsonify({'ok': False, 'error': res.get('error') or 'Could not connect to NVIDIA API.'}), 400


@admin_bp.route('/ai-newsroom/batch/start', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_batch_start():
    """Create a persistent AIBatchJob and launch a background Render thread so leaving the page never stops it."""
    from app.utils.ai_newsroom import create_batch_job, launch_background_batch_thread

    data = request.get_json(silent=True) or {}
    target_count = max(1, min(20, int(data.get('count') or 5)))
    publish_mode = (data.get('publish_mode') or 'auto').strip().lower()
    region_mode = (data.get('region_mode') or 'balanced').strip().lower()
    placement_override = (data.get('placement_override') or 'auto').strip().lower()
    source_id = data.get('source_id') or None
    if source_id:
        try:
            source_id = int(source_id)
        except Exception:
            source_id = None

    res = create_batch_job(
        target_count=target_count,
        publish_mode=publish_mode,
        region_mode=region_mode,
        placement_override=placement_override,
        source_id=source_id,
        trigger_type='manual',
        started_by_id=current_user.id,
        site_origin=request.url_root.rstrip('/'),
    )
    if not res.get('ok'):
        return jsonify(res), 400

    job = res.get('job') or {}
    if job.get('id') and job.get('status') == 'running':
        launch_background_batch_thread(current_app._get_current_object(), int(job['id']))
    return jsonify(res)


@admin_bp.route('/ai-newsroom/batch/status')
@login_required
@admin_required
def ai_newsroom_batch_status():
    """Poll live status and activity stream for the current or requested AIBatchJob."""
    from app.models.ai_news import AIBatchJob

    job_id = request.args.get('job_id', type=int)
    if job_id:
        job = db.session.get(AIBatchJob, job_id)
    else:
        job = (
            AIBatchJob.query.filter_by(status='running').order_by(AIBatchJob.id.desc()).first()
            or AIBatchJob.query.order_by(AIBatchJob.id.desc()).first()
        )
    if not job:
        return jsonify({'ok': True, 'job': None})
    return jsonify({'ok': True, 'job': job.to_dict()})


@admin_bp.route('/ai-newsroom/batch/step', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_batch_step():
    """Manually pump one step of an active AIBatchJob if background thread was idle."""
    from app.utils.ai_newsroom import process_batch_job_step

    data = request.get_json(silent=True) or {}
    job_id = data.get('job_id')
    if not job_id:
        return jsonify({'ok': False, 'error': 'Missing job_id'}), 400
    res = process_batch_job_step(int(job_id), concurrency=2)
    return jsonify(res)


@admin_bp.route('/ai-newsroom/batch/stop', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_batch_stop():
    """Gracefully stop a running AIBatchJob."""
    from app.models.ai_news import AIBatchJob

    data = request.get_json(silent=True) or {}
    job_id = data.get('job_id')
    if job_id:
        job = db.session.get(AIBatchJob, int(job_id))
    else:
        job = AIBatchJob.query.filter_by(status='running').order_by(AIBatchJob.id.desc()).first()
    if not job:
        return jsonify({'ok': False, 'error': 'No active batch found.'}), 404

    job.status = 'stopped'
    job.finished_at = datetime.now(timezone.utc)
    job.append_event('Batch stopped by admin.', 'warning')
    db.session.commit()
    return jsonify({'ok': True, 'job': job.to_dict()})


@admin_bp.route('/ai-newsroom/single-url', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_single_url():
    """Write and publish (or draft) a full editorial story from a single news URL."""
    from app.utils.ai_newsroom import generate_from_single_url

    data = request.get_json(silent=True) or {}
    url = (data.get('url') or '').strip()
    if not url or not url.startswith(('http://', 'https://')):
        return jsonify({'ok': False, 'error': 'Please enter a valid http/https news URL.'}), 400

    publish_mode = (data.get('publish_mode') or 'auto').strip().lower()
    category_slug = (data.get('category_slug') or '').strip()
    placement = (data.get('placement_override') or 'auto').strip().lower()

    res = generate_from_single_url(
        article_url=url,
        category_slug=category_slug,
        placement_override=placement,
        author_user=current_user,
        draft_only=(publish_mode == 'manual'),
        publish_mode=publish_mode,
        fine_tune=True,
    )
    return jsonify(res), (200 if res.get('ok') else 400)


@admin_bp.route('/ai-newsroom/sources/add', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_add_source():
    """Add a new RSS/news source to the AI Desk."""
    from app.models.ai_news import AISource

    data = request.get_json(silent=True) or request.form
    name = (data.get('name') or '').strip()
    url = (data.get('url') or '').strip()
    region = (data.get('region') or 'international').strip().lower()
    category_slug = (data.get('category_slug') or 'world').strip()

    if not name or not url or not url.startswith(('http://', 'https://')):
        return jsonify({'ok': False, 'error': 'Valid source name and RSS/website URL are required.'}), 400
    if AISource.query.filter_by(url=url).first():
        return jsonify({'ok': False, 'error': 'That source URL already exists.'}), 400

    src = AISource(
        name=name[:160],
        url=url[:500],
        region='nigeria' if region == 'nigeria' else 'international',
        category_slug=category_slug[:80],
        is_active=True,
        is_default=False,
    )
    db.session.add(src)
    db.session.commit()
    return jsonify({
        'ok': True,
        'source': {
            'id': src.id,
            'name': src.name,
            'url': src.url,
            'region': src.region,
            'category_slug': src.category_slug,
            'is_active': src.is_active,
        },
    })


@admin_bp.route('/ai-newsroom/sources/<int:source_id>/toggle', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_toggle_source(source_id):
    """Enable or pause an AI News source."""
    from app.models.ai_news import AISource

    src = AISource.query.get_or_404(source_id)
    src.is_active = not src.is_active
    db.session.commit()
    return jsonify({'ok': True, 'id': src.id, 'is_active': src.is_active})


@admin_bp.route('/ai-newsroom/sources/<int:source_id>/delete', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_delete_source(source_id):
    """Remove an AI News source."""
    from app.models.ai_news import AISource

    src = AISource.query.get_or_404(source_id)
    db.session.delete(src)
    db.session.commit()
    return jsonify({'ok': True, 'id': source_id})


@admin_bp.route('/ai-newsroom/sources/sync', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_sync_sources():
    """Restore any missing default Nigerian & International wire sources."""
    from app.models.ai_news import AISource

    added = AISource.ensure_defaults(sync_missing=True)
    return jsonify({'ok': True, 'added': added, 'total': AISource.query.count()})


@admin_bp.route('/ai-newsroom/curate', methods=['POST'])
@login_required
@admin_required
def ai_newsroom_curate():
    """Run AI Front-Page Curation across recent published stories."""
    from app.utils.ai_newsroom import ai_curate_frontpage

    res = ai_curate_frontpage()
    return jsonify(res), (200 if res.get('ok') else 400)
