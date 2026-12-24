import uuid
from datetime import datetime, timezone
from slugify import slugify
from app.extensions import db
from app.models.revision import ArticleRevision

class Article(db.Model):
    __tablename__ = 'articles'
    
    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    
    # Content
    title = db.Column(db.String(500), nullable=False)
    slug = db.Column(db.String(500), unique=True, nullable=False, index=True)
    subtitle = db.Column(db.String(500))
    
    # Content type: 'news', 'article', 'feature', 'opinion'
    content_type = db.Column(db.String(20), nullable=False, default='article')
    
    # Content blocks: list of {type, content/url/caption/text/items/etc}
    content_blocks = db.Column(db.JSON, nullable=False, default=list)
    
    # For full-text search
    searchable_text = db.Column(db.Text)
    
    # Media
    featured_image = db.Column(db.String(500))
    featured_image_alt = db.Column(db.String(500))
    featured_image_caption = db.Column(db.Text)
    featured_image_credit = db.Column(db.String(255))
    
    # Status
    status = db.Column(
        db.String(20),
        nullable=False,
        default='draft',
        index=True
    )
    # Statuses: draft, review, ready, published, archived
    
    # Scheduling
    publish_at = db.Column(db.DateTime(timezone=True))
    published_at = db.Column(db.DateTime(timezone=True))
    
    # Breaking news
    is_breaking = db.Column(db.Boolean, default=False)
    breaking_until = db.Column(db.DateTime(timezone=True))
    
    # Featured
    is_featured = db.Column(db.Boolean, default=False)
    is_editors_pick = db.Column(db.Boolean, default=False)
    
    # Editorial
    locked_by_id = db.Column(db.Integer, db.ForeignKey('users.id'))
    locked_at = db.Column(db.DateTime(timezone=True))
    
    # AI-generated
    ai_summary = db.Column(db.Text)
    ai_bullets = db.Column(db.JSON)
    ai_tags = db.Column(db.JSON)
    
    # Timestamps
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), onupdate=lambda: datetime.now(timezone.utc))
    
    # Foreign keys
    author_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey('categories.id'))
    
    # Relationships
    revisions = db.relationship(
        'ArticleRevision',
        backref='article',
        lazy='dynamic',
        cascade='all, delete-orphan',
        order_by='ArticleRevision.revision_number.desc()'
    )
    locked_by = db.relationship('User', foreign_keys=[locked_by_id], backref='locked_articles')
    
    # Indexes
    __table_args__ = (
        db.Index('ix_articles_status_published', 'status', 'published_at'),
        db.Index('ix_articles_featured', 'is_featured', 'published_at'),
        db.Index('ix_articles_breaking', 'is_breaking', 'breaking_until'),
        db.Index('ix_articles_content_type', 'content_type', 'published_at'),
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.title and not self.slug:
            self.slug = self._generate_unique_slug(self.title)
    
    def _generate_unique_slug(self, title):
        """Generate a unique slug, appending number if needed."""
        from slugify import slugify as _slugify
        base_slug = _slugify(title, max_length=200) or 'story'
        slug = base_slug
        # Check including current article (for edits)
        counter = 1
        query = Article.query.filter_by(slug=slug)
        if self.id:
            query = query.filter(Article.id != self.id)
        while query.first():
            slug = f'{base_slug}-{counter}'
            counter += 1
            query = Article.query.filter_by(slug=slug)
            if self.id:
                query = query.filter(Article.id != self.id)
        return slug
    
    def update_searchable_text(self):
        """Extract all text from content_blocks for full-text search."""
        text_parts = [self.title or '', self.subtitle or '']
        
        if self.content_blocks:
            for block in self.content_blocks:
                block_type = block.get('type', '')
                if block_type in ('paragraph', 'heading', 'pullquote'):
                    text_parts.append(block.get('content', ''))
                elif block_type == 'list':
                    items = block.get('items', [])
                    if isinstance(items, list):
                        for item in items:
                            if isinstance(item, str):
                                text_parts.append(item)
                elif block_type == 'quote':
                    text_parts.append(block.get('text', ''))
                    text_parts.append(block.get('attribution', ''))
                elif block_type == 'video':
                    text_parts.append(block.get('caption', ''))
                    text_parts.append(block.get('title', ''))
        
        self.searchable_text = ' '.join(text_parts)
    def get_like_count(self):
        """Get number of likes."""
        from app.models.like import ArticleLike
        return ArticleLike.query.filter_by(article_id=self.id).count()
    def is_liked_by(self, user):
        """Check if article is liked by user."""
        if not user or not user.is_authenticated:
            return False
        from app.models.like import ArticleLike
        return ArticleLike.query.filter_by(user_id=user.id, article_id=self.id).first() is not None
    def is_bookmarked_by(self, user):
        """Check if article is bookmarked by user."""
        if not user or not user.is_authenticated:
            return False
        from app.models.bookmark import Bookmark
        return Bookmark.query.filter_by(user_id=user.id, article_id=self.id).first() is not None
    def get_comments(self, limit=50):
        """Get approved comments for this article."""
        from app.models.comment import Comment
        return (
            Comment.query
            .filter_by(article_id=self.id, is_approved=True)
            .order_by(Comment.created_at.desc())
            .limit(limit)
            .all()
            )
    def get_related_stories(self, limit=8):
        """Get related + featured + editor's picks for 'More to Read'."""
        from app.models.article import Article
         # Get IDs to include
        story_ids = set()
        # Related by category
        if self.category_id:
            related = (
                Article.query
                .filter(Article.status == 'published')
                .filter(Article.id != self.id)
                .filter(Article.category_id == self.category_id)
                .order_by(Article.published_at.desc())
                .limit(4)
                .all()
                )
            for a in related:
                story_ids.add(a.id)
                # Editors picks
        picks = (
            Article.query
            .filter(Article.status == 'published')
            .filter(Article.id != self.id)
            .filter(Article.is_editors_pick == True)
            .order_by(Article.published_at.desc())
            .limit(4)
            .all()
            )
        for a in picks:
            story_ids.add(a.id)
        # Featured
        featured = (
            Article.query
            .filter(Article.status == 'published')
            .filter(Article.id != self.id)
            .filter(Article.is_featured == True)
            .order_by(Article.published_at.desc())
            .limit(4)
            .all()
            )
        for a in featured:
            story_ids.add(a.id)
        # Get unique articles limited to 8
        from app.extensions import db
        return (
            Article.query
            .filter(Article.id.in_(story_ids))
            .order_by(Article.published_at.desc())
            .limit(limit)
            .all()
            )
    def create_revision(self, user_id, change_summary=''):
        """Save current state as a revision."""
        revision_number = self.revisions.count() + 1
        
        revision = ArticleRevision(
            article_id=self.id,
            title=self.title,
            subtitle=self.subtitle,
            content_blocks=self.content_blocks,
            change_summary=change_summary,
            revision_number=revision_number,
            created_by_id=user_id
        )
        return revision
    
    def _blocks_loaded(self):
        """Return content_blocks only if already loaded (prevents N+1 lazy fetches on deferred listing queries)."""
        from sqlalchemy import inspect as sa_inspect
        try:
            if 'content_blocks' in sa_inspect(self).unloaded:
                return None
        except Exception:
            pass
        return self.content_blocks

    @property
    def public_content_blocks(self):
        from app.utils.story_quality import public_story_blocks
        return list(public_story_blocks(self.content_blocks))

    @property
    def display_title(self):
        from app.utils.story_quality import strip_wire_headline_prefix
        return strip_wire_headline_prefix(self.title)

    @property
    def display_subtitle(self):
        from app.utils.story_quality import scrub_editorial_paragraph
        return scrub_editorial_paragraph(self.subtitle or '')

    @property
    def public_tags(self):
        from app.utils.story_quality import sanitize_article_tags
        cat_name = self.category.name if self.category else ''
        return sanitize_article_tags(self.ai_tags, category_name=cat_name, title=self.title)

    @property
    def clean_at_a_glance(self):
        from app.utils.story_quality import build_clean_at_a_glance
        return build_clean_at_a_glance(
            headline=self.display_title,
            subtitle=self.display_subtitle,
            raw_summary=self.ai_summary or '',
            raw_bullets=self.ai_bullets or [],
            blocks=self.public_content_blocks,
        )

    @property
    def has_video(self):
        blocks = self._blocks_loaded()
        if not blocks:
            return False
        from app.utils.story_quality import is_unplayable_video_url
        return any(
            isinstance(b, dict)
            and b.get('type') == 'video'
            and not is_unplayable_video_url(b.get('url'))
            for b in blocks
        )

    def get_excerpt(self, length=160):
        """Get plain text excerpt without triggering lazy loads on deferred content_blocks."""
        if self.ai_summary:
            summary = self.ai_summary.strip()
            if len(summary) > length:
                return summary[:length].rsplit(' ', 1)[0] + '...'
            return summary
        if self.subtitle:
            sub = self.subtitle.strip()
            if len(sub) > length:
                return sub[:length].rsplit(' ', 1)[0] + '...'
            return sub
        blocks = self._blocks_loaded()
        text = ''
        if blocks:
            for block in blocks:
                if isinstance(block, dict) and block.get('type') in ('paragraph', 'text'):
                    text += (block.get('content', '') or '') + ' '
                if len(text) >= length:
                    break
        if text:
            from bleach import clean
            text = clean(text, tags=[], strip=True)
            if len(text) > length:
                return text[:length].rsplit(' ', 1)[0] + '...'
            return text.strip()
        return self.subtitle or ''

    def get_reading_time(self):
        """Calculate reading time without forcing a lazy load when content_blocks is deferred."""
        blocks = self._blocks_loaded()
        if not blocks:
            return '3 min read'
        word_count = 0
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get('type') in ('paragraph', 'text', 'heading'):
                word_count += len((block.get('content', '') or '').split())
            elif block.get('type') == 'list':
                items = block.get('items', [])
                if isinstance(items, list):
                    for item in items:
                        if isinstance(item, str):
                            word_count += len(item.split())
        minutes = max(1, word_count // 200)
        return f'{minutes} min read'

    @property
    def is_published(self):
        return self.status == 'published' and self.published_at is not None

    @property
    def is_news(self):
        return self.content_type == 'news'

    def __repr__(self):
        return f'<Article {self.title[:50]}>'