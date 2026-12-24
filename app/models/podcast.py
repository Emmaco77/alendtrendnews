"""Models for Broadcast Audio Ad Jingles and Original Audio/Video Podcasts."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

from slugify import slugify

from app.extensions import db


_YT_ID_RE = re.compile(r'^[A-Za-z0-9_-]{6,20}$')
_VIMEO_ID_RE = re.compile(r'^\d{5,15}$')


def normalize_podcast_embed_url(raw_url: str) -> str:
    """Convert YouTube/Vimeo watch or share URLs into clean iframe embed URLs; return '' for direct media files."""
    url = (raw_url or '').strip()
    if not url:
        return ''
    try:
        parsed = urlparse(url)
    except Exception:
        return ''
    host = (parsed.hostname or '').lower().replace('www.', '')
    path = (parsed.path or '').strip('/')

    if host in ('youtube.com', 'm.youtube.com', 'music.youtube.com'):
        qs = parse_qs(parsed.query)
        vid = (qs.get('v') or [''])[0]
        if not vid and path.startswith(('embed/', 'shorts/', 'live/')):
            vid = path.split('/', 1)[1].split('/')[0]
        if vid and _YT_ID_RE.match(vid):
            return f'https://www.youtube-nocookie.com/embed/{vid}?rel=0&modestbranding=1'
    elif host == 'youtu.be':
        vid = path.split('/')[0]
        if vid and _YT_ID_RE.match(vid):
            return f'https://www.youtube-nocookie.com/embed/{vid}?rel=0&modestbranding=1'
    elif host in ('vimeo.com', 'player.vimeo.com'):
        parts = [p for p in path.split('/') if p]
        vid = parts[-1] if parts else ''
        if vid and _VIMEO_ID_RE.match(vid):
            return f'https://player.vimeo.com/video/{vid}'
    return ''


def format_media_duration(seconds: int | float | None) -> str:
    """Format seconds into MM:SS or H:MM:SS cleanly."""
    sec = max(0, int(round(float(seconds or 0))))
    if sec <= 0:
        return ''
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f'{h}:{m:02d}:{s:02d}'
    return f'{m}:{s:02d}'


class AudioJingle(db.Model):
    """Mid-roll sponsor jingles (uploaded MP3/WAV or AI-generated radio spots) blended into AI news podcasts."""
    __tablename__ = 'audio_jingles'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    sponsor_name = db.Column(db.String(160), nullable=False, default='')
    mode = db.Column(db.String(24), nullable=False, default='upload')  # 'upload' | 'ai_generated'

    audio_url = db.Column(db.String(600), nullable=False)
    storage_key = db.Column(db.String(400), default='')
    duration_seconds = db.Column(db.Float, default=0.0)

    # AI Jingle metadata & natural presenter cues
    script_text = db.Column(db.Text, default='')
    prompt_brief = db.Column(db.Text, default='')
    style_preset = db.Column(db.String(40), default='upbeat_radio')  # upbeat_radio | host_read | executive | two_host_banter
    music_bed = db.Column(db.Boolean, default=True)
    lead_in_cue = db.Column(db.String(320), default='')
    return_cue = db.Column(db.String(320), default='')

    # Targeting & scheduling
    placement = db.Column(db.String(24), nullable=False, default='both')  # both | roundup | article
    category_slug = db.Column(db.String(80), default='')  # blank = all news desks
    priority = db.Column(db.Integer, default=10)
    is_active = db.Column(db.Boolean, default=True, index=True)
    play_count = db.Column(db.Integer, default=0)

    starts_at = db.Column(db.DateTime(timezone=True), nullable=True)
    ends_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def is_eligible_now(self, placement: str = 'both', category_slug: str = '') -> bool:
        if not self.is_active or not (self.audio_url or '').strip():
            return False
        now = datetime.now(timezone.utc)
        if self.starts_at:
            st = self.starts_at if self.starts_at.tzinfo else self.starts_at.replace(tzinfo=timezone.utc)
            if now < st:
                return False
        if self.ends_at:
            en = self.ends_at if self.ends_at.tzinfo else self.ends_at.replace(tzinfo=timezone.utc)
            if now > en:
                return False
        p = (self.placement or 'both').strip().lower()
        req_p = (placement or 'both').strip().lower()
        if p != 'both' and req_p != 'both' and p != req_p:
            return False
        target_cat = (self.category_slug or '').strip().lower()
        if target_cat and category_slug and target_cat != category_slug.strip().lower():
            return False
        if target_cat and not category_slug:
            return False
        return True

    def cache_signature(self) -> str:
        import hashlib
        raw = '|'.join([
            str(self.id or 0),
            (self.audio_url or '').strip(),
            (self.sponsor_name or '').strip(),
            (self.lead_in_cue or '').strip(),
            (self.return_cue or '').strip(),
        ])
        h = hashlib.sha1(raw.encode('utf-8')).hexdigest()[:10]
        return f'j{self.id}:{h}'

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'title': self.title,
            'sponsor_name': self.sponsor_name or '',
            'mode': self.mode or 'upload',
            'audio_url': self.audio_url,
            'duration_seconds': round(float(self.duration_seconds or 0), 1),
            'duration_label': format_media_duration(self.duration_seconds),
            'script_text': self.script_text or '',
            'prompt_brief': self.prompt_brief or '',
            'description': self.prompt_brief or '',
            'style_preset': self.style_preset or 'afrobeats_groove',
            'music_bed': bool(self.music_bed),
            'lead_in_cue': self.lead_in_cue or '',
            'return_cue': self.return_cue or '',
            'placement': self.placement or 'both',
            'category_slug': self.category_slug or '',
            'priority': int(self.priority or 0),
            'is_active': bool(self.is_active),
            'play_count': int(self.play_count or 0),
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class PodcastEpisode(db.Model):
    """Newsroom-produced Original Audio & Video Podcasts uploaded directly by admins/editors."""
    __tablename__ = 'podcast_episodes'

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(300), nullable=False)
    slug = db.Column(db.String(320), unique=True, nullable=False, index=True)
    subtitle = db.Column(db.String(500), default='')
    description = db.Column(db.Text, default='')

    show_name = db.Column(db.String(160), default='')
    host_names = db.Column(db.String(200), default='')

    media_type = db.Column(db.String(16), nullable=False, default='audio', index=True)  # 'audio' | 'video'
    media_url = db.Column(db.String(600), nullable=False)
    embed_url = db.Column(db.String(600), default='')
    storage_key = db.Column(db.String(400), default='')
    cover_image = db.Column(db.String(600), default='')
    duration_seconds = db.Column(db.Integer, default=0)

    season_number = db.Column(db.Integer, nullable=True)
    episode_number = db.Column(db.Integer, nullable=True)

    category_id = db.Column(db.Integer, db.ForeignKey('categories.id'), nullable=True)
    article_id = db.Column(db.Integer, db.ForeignKey('articles.id'), nullable=True, index=True)

    status = db.Column(db.String(20), nullable=False, default='published', index=True)  # published | draft
    is_featured = db.Column(db.Boolean, default=False, index=True)
    play_count = db.Column(db.Integer, default=0)

    published_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    category = db.relationship('Category', foreign_keys=[category_id], lazy='joined')
    article = db.relationship('Article', foreign_keys=[article_id], lazy='select')

    @classmethod
    def generate_unique_slug(cls, title: str, exclude_id: int | None = None) -> str:
        base = slugify(title or 'podcast-episode', max_length=180) or 'podcast-episode'
        cand = base
        idx = 1
        while True:
            q = cls.query.filter_by(slug=cand)
            if exclude_id:
                q = q.filter(cls.id != exclude_id)
            if not q.first():
                return cand
            idx += 1
            cand = f'{base}-{idx}'

    @property
    def duration_label(self) -> str:
        return format_media_duration(self.duration_seconds)

    @property
    def effective_embed_url(self) -> str:
        return (self.embed_url or '').strip() or normalize_podcast_embed_url(self.media_url)

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'title': self.title,
            'slug': self.slug,
            'subtitle': self.subtitle or '',
            'description': self.description or '',
            'show_name': self.show_name or '',
            'host_names': self.host_names or '',
            'media_type': self.media_type or 'audio',
            'media_url': self.media_url,
            'embed_url': self.effective_embed_url,
            'cover_image': self.cover_image or '',
            'duration_seconds': int(self.duration_seconds or 0),
            'duration_label': self.duration_label,
            'season_number': self.season_number,
            'episode_number': self.episode_number,
            'category': self.category.name if self.category else 'Original',
            'category_slug': self.category.slug if self.category else '',
            'category_id': self.category_id,
            'article_id': self.article_id,
            'status': self.status,
            'is_featured': bool(self.is_featured),
            'play_count': int(self.play_count or 0),
            'url': f'/podcast/{self.slug}',
            'published_at': self.published_at.isoformat() if self.published_at else None,
        }


def ensure_podcast_tables() -> None:
    """Create audio_jingles and podcast_episodes tables safely if not present yet."""
    try:
        db.metadata.create_all(
            bind=db.engine,
            tables=[AudioJingle.__table__, PodcastEpisode.__table__],
            checkfirst=True,
        )
    except Exception:
        pass
