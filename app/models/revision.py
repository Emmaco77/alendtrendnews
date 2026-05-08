from datetime import datetime, timezone
from app.extensions import db

class ArticleRevision(db.Model):
    __tablename__ = 'article_revisions'
    
    id = db.Column(db.Integer, primary_key=True)
    article_id = db.Column(db.Integer, db.ForeignKey('articles.id', ondelete='CASCADE'), nullable=False)
    
    title = db.Column(db.String(500))
    subtitle = db.Column(db.String(500))
    content_blocks = db.Column(db.JSON, nullable=False)
    
    change_summary = db.Column(db.String(500))
    
    revision_number = db.Column(db.Integer, nullable=False)
    
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    
    # Relationships
    created_by = db.relationship('User', backref='revisions')
    
    def __repr__(self):
        return f'<Revision {self.revision_number} for Article {self.article_id}>'