from datetime import datetime, timezone
from app.extensions import db

class Bookmark(db.Model):
    __tablename__ = 'bookmarks'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    article_id = db.Column(db.Integer, db.ForeignKey('articles.id'), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    
    # Relationships
    article = db.relationship('Article', backref='bookmarks')
    user = db.relationship('User', back_populates='bookmarks')
    
    __table_args__ = (
        db.UniqueConstraint('user_id', 'article_id', name='uq_user_article_bookmark'),
    )