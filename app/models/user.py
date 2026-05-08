import uuid
from datetime import datetime, timezone
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from app.extensions import db

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    
    role = db.Column(db.String(20), nullable=False, default='reader')
    # Roles: admin, editor, author, reporter, reader
    
    avatar = db.Column(db.String(500))
    bio = db.Column(db.Text)
    
    is_active = db.Column(db.Boolean, default=True)
    email_verified = db.Column(db.Boolean, default=False)
    
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), onupdate=lambda: datetime.now(timezone.utc))
    last_login = db.Column(db.DateTime(timezone=True))
    
    # Relationships
    articles = db.relationship('Article', backref='author', lazy='dynamic', foreign_keys='Article.author_id')
    comments = db.relationship('Comment', back_populates='user', lazy='dynamic')
    likes = db.relationship('ArticleLike', back_populates='user', lazy='dynamic')
    bookmarks = db.relationship('Bookmark', back_populates='user', lazy='dynamic')
    
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)
    
    def get_role_display(self):
        roles = {
            'admin': 'Administrator',
            'editor': 'Editor',
            'author': 'Author',
            'reporter': 'Reporter',
            'reader': 'Reader'
        }
        return roles.get(self.role, self.role)
    
    def can_edit(self, article):
        """Check if user can edit an article."""
        if self.role == 'admin':
            return True
        if self.role == 'editor':
            return True
        if self.role in ('author', 'reporter') and article.author_id == self.id:
            return True
        return False
    
    def can_publish(self, article):
        """Check if user can publish an article."""
        if self.role in ('admin', 'editor', 'author'):
            return True
        if self.role == 'reporter' and article.author_id == self.id:
            return False  # Reporter submits for review, can't publish
        return False
    
    def can_delete(self, article):
        """Check if user can delete an article."""
        if self.role in ('admin', 'editor'):
            return True
        if self.role == 'author' and article.author_id == self.id:
            return True
        return False
    
    def can_manage_users(self):
        """Only admin can manage users."""
        return self.role == 'admin'
    
    def can_moderate_comments(self):
        """Admin and editor can moderate comments."""
        return self.role in ('admin', 'editor')
    
    @property
    def article_count(self):
        return self.articles.filter_by(status='published').count()
    
    @property
    def total_articles_count(self):
        return self.articles.count()
    
    @property
    def comment_count(self):
        return self.comments.count()
    
    @property
    def avatar_url(self):
        if self.avatar:
            return self.avatar
        return None
    
    def __repr__(self):
        return f'<User {self.email}>'