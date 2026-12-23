from datetime import datetime, timezone
from app.extensions import db


# 35 Live-Verified Top Nigerian & International News Sources (Zero 403/Dead Feeds)
# Category slugs mapped to AlendtrendNews live categories:
# world, politics, business, technology, science, health, sports, entertainment, security, Educational
DEFAULT_AI_SOURCES = [
    # --- NIGERIA (14 Premier Authoritative Desks) ---
    {
        'name': 'Channels Television',
        'url': 'https://www.channelstv.com/feed/',
        'region': 'nigeria',
        'category_slug': 'politics',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Premium Times Nigeria',
        'url': 'https://www.premiumtimesng.com/feed',
        'region': 'nigeria',
        'category_slug': 'politics',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'The Punch Nigeria',
        'url': 'https://punchng.com/feed/',
        'region': 'nigeria',
        'category_slug': 'politics',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Vanguard News Nigeria',
        'url': 'https://www.vanguardngr.com/feed/',
        'region': 'nigeria',
        'category_slug': 'politics',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Arise News',
        'url': 'https://www.arise.tv/feed/',
        'region': 'nigeria',
        'category_slug': 'politics',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BusinessDay Nigeria',
        'url': 'https://businessday.ng/feed/',
        'region': 'nigeria',
        'category_slug': 'business',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Nairametrics Business',
        'url': 'https://nairametrics.com/feed/',
        'region': 'nigeria',
        'category_slug': 'business',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'ThisDay Live Nigeria',
        'url': 'https://www.thisdaylive.com/index.php/feed/',
        'region': 'nigeria',
        'category_slug': 'business',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Leadership Nigeria',
        'url': 'https://leadership.ng/feed/',
        'region': 'nigeria',
        'category_slug': 'politics',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Daily Post Nigeria',
        'url': 'https://dailypost.ng/feed/',
        'region': 'nigeria',
        'category_slug': 'security',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Nigerian Tribune',
        'url': 'https://tribuneonlineng.com/feed/',
        'region': 'nigeria',
        'category_slug': 'politics',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Sahara Reporters',
        'url': 'https://saharareporters.com/rss.xml',
        'region': 'nigeria',
        'category_slug': 'security',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'NotJustOk Music & Entertainment',
        'url': 'https://notjustok.com/feed/',
        'region': 'nigeria',
        'category_slug': 'entertainment',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Complete Sports Nigeria',
        'url': 'https://www.completesports.com/feed/',
        'region': 'nigeria',
        'category_slug': 'sports',
        'is_active': True,
        'is_default': True,
    },

    # --- INTERNATIONAL (21 Premier Global Broadcasters & Wires) ---
    {
        'name': 'BBC News — Top Stories & World',
        'url': 'https://feeds.bbci.co.uk/news/world/rss.xml',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BBC News — Africa',
        'url': 'https://feeds.bbci.co.uk/news/world/africa/rss.xml',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BBC News — Politics',
        'url': 'https://feeds.bbci.co.uk/news/politics/rss.xml',
        'region': 'international',
        'category_slug': 'politics',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BBC News — Business & Economy',
        'url': 'https://feeds.bbci.co.uk/news/business/rss.xml',
        'region': 'international',
        'category_slug': 'business',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BBC News — Technology',
        'url': 'https://feeds.bbci.co.uk/news/technology/rss.xml',
        'region': 'international',
        'category_slug': 'technology',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BBC News — Entertainment & Arts',
        'url': 'https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml',
        'region': 'international',
        'category_slug': 'entertainment',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BBC Sport',
        'url': 'https://feeds.bbci.co.uk/sport/rss.xml',
        'region': 'international',
        'category_slug': 'sports',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BBC News — Health',
        'url': 'https://feeds.bbci.co.uk/news/health/rss.xml',
        'region': 'international',
        'category_slug': 'health',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'BBC News — Science & Environment',
        'url': 'https://feeds.bbci.co.uk/news/science_and_environment/rss.xml',
        'region': 'international',
        'category_slug': 'science',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Al Jazeera English',
        'url': 'https://www.aljazeera.com/xml/rss/all.xml',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'The Guardian — World',
        'url': 'https://www.theguardian.com/world/rss',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Sky News — World',
        'url': 'https://feeds.skynews.com/feeds/rss/world.xml',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'CNN — World',
        'url': 'http://rss.cnn.com/rss/edition_world.rss',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'France 24 — Africa',
        'url': 'https://www.france24.com/en/africa/rss',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'DW News — Top Stories',
        'url': 'https://rss.dw.com/rdf/rss-en-top',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'CNBC Business',
        'url': 'https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114',
        'region': 'international',
        'category_slug': 'business',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'TechCrunch',
        'url': 'https://techcrunch.com/feed/',
        'region': 'international',
        'category_slug': 'technology',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'The Verge Technology',
        'url': 'https://www.theverge.com/rss/index.xml',
        'region': 'international',
        'category_slug': 'technology',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'Sky Sports News',
        'url': 'https://www.skysports.com/rss/12040',
        'region': 'international',
        'category_slug': 'sports',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'DW News (Video & World)',
        'url': 'https://rss.dw.com/rdf/rss-en-all',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
    {
        'name': 'The Guardian — Video Reports',
        'url': 'https://www.theguardian.com/video/rss',
        'region': 'international',
        'category_slug': 'world',
        'is_active': True,
        'is_default': True,
    },
]


class AISource(db.Model):
    __tablename__ = 'ai_sources'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    url = db.Column(db.String(500), nullable=False, unique=True)
    region = db.Column(db.String(30), nullable=False, default='international')
    category_slug = db.Column(db.String(80), nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    is_default = db.Column(db.Boolean, default=False, nullable=False)
    last_fetched_at = db.Column(db.DateTime(timezone=True), nullable=True)
    articles_generated = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

    @classmethod
    def ensure_defaults(cls, sync_missing: bool = False):
        """Seed verified Nigerian & International sources if table is empty or sync_missing=True."""
        try:
            existing_urls = {r[0] for r in db.session.query(cls.url).all()}
            if not existing_urls or sync_missing:
                added = 0
                for item in DEFAULT_AI_SOURCES:
                    if item['url'] not in existing_urls:
                        db.session.add(cls(**item))
                        existing_urls.add(item['url'])
                        added += 1
                if added:
                    db.session.commit()
                return added
            return 0
        except Exception:
            db.session.rollback()
            return 0

    def __repr__(self):
        return f'<AISource {self.name}>'


class AIRunLog(db.Model):
    __tablename__ = 'ai_run_logs'

    id = db.Column(db.Integer, primary_key=True)
    source_name = db.Column(db.String(160), nullable=False)
    source_url = db.Column(db.String(600), nullable=False, index=True)
    article_id = db.Column(db.Integer, db.ForeignKey('articles.id', ondelete='SET NULL'), nullable=True)
    article_title = db.Column(db.String(300), nullable=True)
    status = db.Column(db.String(30), nullable=False, default='published')
    placement = db.Column(db.String(30), nullable=True)
    importance_score = db.Column(db.Integer, nullable=True)
    model_used = db.Column(db.String(120), nullable=True)
    media_found = db.Column(db.String(80), nullable=True)
    message = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)

    def __repr__(self):
        return f'<AIRunLog {self.status} {self.source_name}>'


class AIBatchJob(db.Model):
    """
    Persistent server-side job for Desk AI manual batches and scheduled runs.
    Survives browser navigation/close and streams live progress + activity logs to admin UI.
    """
    __tablename__ = 'ai_batch_jobs'

    id = db.Column(db.Integer, primary_key=True)
    trigger_type = db.Column(db.String(24), nullable=False, default='manual')
    status = db.Column(db.String(24), nullable=False, default='running', index=True)
    publish_mode = db.Column(db.String(20), nullable=False, default='auto')
    region_mode = db.Column(db.String(24), nullable=False, default='balanced')
    placement_override = db.Column(db.String(24), nullable=False, default='auto')
    source_id = db.Column(db.Integer, nullable=True)

    target_count = db.Column(db.Integer, nullable=False, default=5)
    completed_count = db.Column(db.Integer, nullable=False, default=0)
    failed_count = db.Column(db.Integer, nullable=False, default=0)
    current_step = db.Column(db.String(280), nullable=False, default='Initializing AI News Desk...')

    candidate_queue = db.Column(db.JSON, nullable=False, default=list)
    created_articles = db.Column(db.JSON, nullable=False, default=list)
    activity_log = db.Column(db.JSON, nullable=False, default=list)

    email_sent = db.Column(db.Boolean, nullable=False, default=False)
    started_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    started_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    updated_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    finished_at = db.Column(db.DateTime(timezone=True), nullable=True)

    started_by = db.relationship('User', foreign_keys=[started_by_id])

    def append_event(self, text: str, level: str = 'info') -> None:
        now_str = datetime.now(timezone.utc).strftime('%H:%M:%S UTC')
        events = list(self.activity_log or [])
        events.append({'ts': now_str, 'level': level, 'text': str(text)[:300]})
        self.activity_log = events[-60:]
        self.current_step = str(text)[:275]
        self.updated_at = datetime.now(timezone.utc)

    def to_dict(self) -> dict:
        return {
            'id': self.id,
            'trigger_type': self.trigger_type,
            'status': self.status,
            'publish_mode': self.publish_mode,
            'region_mode': self.region_mode,
            'placement_override': self.placement_override,
            'target_count': self.target_count,
            'completed_count': self.completed_count,
            'failed_count': self.failed_count,
            'current_step': self.current_step,
            'remaining_candidates': len(self.candidate_queue or []),
            'articles': list(self.created_articles or []),
            'activity_log': list(self.activity_log or [])[-25:],
            'email_sent': bool(self.email_sent),
            'started_at': self.started_at.isoformat() if self.started_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
            'finished_at': self.finished_at.isoformat() if self.finished_at else None,
        }

    def __repr__(self):
        return f'<AIBatchJob #{self.id} {self.trigger_type} {self.status} {self.completed_count}/{self.target_count}>'
