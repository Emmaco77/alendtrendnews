from datetime import datetime, timezone
from app.extensions import db


class Advertisement(db.Model):
    __tablename__ = 'advertisements'
    
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    image_url = db.Column(db.String(500), nullable=False)
    link_url = db.Column(db.String(500), nullable=False)
    position = db.Column(db.String(50), nullable=False, default='header')
    # Positions: header, sidebar, between_sections, article_bottom, article_inline
    is_active = db.Column(db.Boolean, default=True)
    priority = db.Column(db.Integer, default=0)
    views = db.Column(db.Integer, default=0)
    clicks = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), onupdate=lambda: datetime.now(timezone.utc))
    
    category_id = db.Column(db.Integer, db.ForeignKey('categories.id'), nullable=True)
    
    def increment_views(self):
        self.views = (self.views or 0) + 1
    
    def increment_clicks(self):
        self.clicks = (self.clicks or 0) + 1
    
    def __repr__(self):
        return f'<Ad {self.title}>'
