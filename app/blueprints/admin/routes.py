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
    """Upload avatar for any user (admin) or own avatar."""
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
    
    ext = file.filename.rsplit('.', 1)[1].lower()
    unique_name = f'avatar_{user.id}_{uuid.uuid4().hex[:8]}.{ext}'
    upload_folder = current_app.config['UPLOAD_FOLDER']
    os.makedirs(upload_folder, exist_ok=True)
    
    filepath = os.path.join(upload_folder, unique_name)
    file.save(filepath)
    resize_image(filepath)
    
    # Delete old avatar
    if user.avatar:
        old_path = os.path.join(upload_folder, user.avatar.replace('/uploads/', ''))
        if os.path.exists(old_path):
            os.remove(old_path)
    
    user.avatar = f'/uploads/{unique_name}'
    db.session.commit()
    
    flash('Avatar updated!', 'success')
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
    """Handle media upload — uses Cloudinary in production, local in dev."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file provided'}), 400
    
    file = request.files['file']
    if not file.filename or not allowed_file(file.filename):
        return jsonify({'error': 'Invalid file'}), 400
    
    from app.utils.cloudinary_helper import upload_to_cloudinary
    
    # Check if Cloudinary is configured
    if current_app.config.get('CLOUDINARY_CLOUD_NAME'):
        # Upload to Cloudinary
        try:
            result = upload_to_cloudinary(file)
            
            media = Media(
                filename=result['public_id'] + '.' + result['format'],
                original_filename=secure_filename(file.filename),
                mime_type=f"image/{result['format']}",
                file_size=result['size'],
                width=result['width'],
                height=result['height'],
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
            # Fallback to local upload
            pass
    
    # Local upload (fallback or development)
    ext = file.filename.rsplit('.', 1)[1].lower() if '.' in file.filename else 'jpg'
    unique_name = f'{uuid.uuid4().hex}.{ext}'
    upload_folder = current_app.config['UPLOAD_FOLDER']
    os.makedirs(upload_folder, exist_ok=True)
    
    filepath = os.path.join(upload_folder, unique_name)
    file.save(filepath)
    
    # Resize image
    mime_type = file.content_type
    if mime_type and mime_type.startswith('image/'):
        try:
            img = PILImage.open(filepath)
            if img.width > 1200:
                ratio = 1200 / img.width
                img = img.resize((1200, int(img.height * ratio)), PILImage.LANCZOS)
                img.save(filepath, quality=85, optimize=True)
        except:
            pass
    
    file_size = os.path.getsize(filepath)
    width = height = None
    if mime_type and mime_type.startswith('image/'):
        try:
            with PILImage.open(filepath) as img:
                width, height = img.size
        except:
            pass
    
    media = Media(
        filename=unique_name,
        original_filename=secure_filename(file.filename),
        mime_type=mime_type,
        file_size=file_size,
        width=width,
        height=height,
        uploaded_by_id=current_user.id
    )
    db.session.add(media)
    db.session.commit()
    
    return jsonify({
        'success': True,
        'media': {
            'id': media.id,
            'url': media.url,
            'filename': media.filename,
            'original_filename': media.original_filename,
            'width': media.width,
            'height': media.height,
        }
    })