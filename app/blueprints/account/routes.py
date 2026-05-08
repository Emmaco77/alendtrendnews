from flask import Blueprint, render_template, redirect, url_for, flash
from flask_login import login_required, current_user
from app.models.article import Article
from app.models.bookmark import Bookmark
from app.models.like import ArticleLike
from app.models.comment import Comment

account_bp = Blueprint('account', __name__)

@account_bp.route('/my-account')
@login_required
def dashboard():
    # Saved articles
    bookmarks = (
        Bookmark.query
        .filter_by(user_id=current_user.id)
        .order_by(Bookmark.created_at.desc())
        .all()
    )
    saved_articles = [b.article for b in bookmarks if b.article and b.article.status == 'published']
    
    # Liked articles
    likes = (
        ArticleLike.query
        .filter_by(user_id=current_user.id)
        .order_by(ArticleLike.created_at.desc())
        .all()
    )
    liked_articles = [l.article for l in likes if l.article and l.article.status == 'published']
    
    # My comments
    comments = (
        Comment.query
        .filter_by(user_id=current_user.id)
        .order_by(Comment.created_at.desc())
        .limit(20)
        .all()
    )
    
    return render_template(
        'account/dashboard.html',
        saved_articles=saved_articles,
        liked_articles=liked_articles,
        comments=comments
    )