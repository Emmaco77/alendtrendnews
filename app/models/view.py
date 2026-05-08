from datetime import datetime, timezone
from app.extensions import db

class ArticleView(db.Model):
    __tablename__ = 'article_views'
    
    id = db.Column(db.Integer, primary_key=True)
    article_id = db.Column(db.Integer, db.ForeignKey('articles.id'), nullable=False, index=True)
    ip_address = db.Column(db.String(45))
    session_id = db.Column(db.String(100))
    viewed_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    
    article = db.relationship('Article', backref='views')
    
    __table_args__ = (
        db.Index('ix_article_views_unique', 'article_id', 'ip_address', 'session_id'),
    )