import uuid
from datetime import datetime, timezone
from app.extensions import db

class Media(db.Model):
    __tablename__ = 'media'
    
    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    
    filename = db.Column(db.String(500), nullable=False)
    original_filename = db.Column(db.String(500), nullable=False)
    mime_type = db.Column(db.String(100))
    file_size = db.Column(db.Integer)  # Bytes
    
    width = db.Column(db.Integer)
    height = db.Column(db.Integer)
    
    alt_text = db.Column(db.String(500))
    caption = db.Column(db.Text)
    credit = db.Column(db.String(255))
    
    folder = db.Column(db.String(255), default='/')
    
    uploaded_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    
    # Relationship
    uploaded_by = db.relationship('User', backref='uploads')
    
    @property
    def url(self):
        from flask import current_app
        return f'/uploads/{self.filename}'
    
    @property
    def thumbnail_url(self):
        return self.url  # We'll add thumbnail generation later
    
    @property
    def is_image(self):
        return self.mime_type and self.mime_type.startswith('image/')
    
    def __repr__(self):
        return f'<Media {self.filename}>'
    @property
    def url(self):
        """Return the full URL for the media file."""
        if self.filename and ('cloudinary' in self.filename or self.filename.startswith('http')):
            # Cloudinary URL — return as stored
            return self.filename
        # Local file
        from flask import current_app
        return f'/uploads/{self.filename}'
