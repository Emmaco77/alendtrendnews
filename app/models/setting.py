from datetime import datetime, timezone
from app.extensions import db


DEFAULT_SETTINGS = {
    'site_name': 'AlendtrendNews',
    'site_tagline': 'Breaking News, Politics, Business, Tech & Global Analysis.',
    'site_description': 'AlendtrendNews — Authoritative breaking news, politics, business, technology, sports, entertainment, and global coverage.',
    'custom_domain': 'alendtrendnews.com',
    'site_url': 'https://alendtrendnews.com',

    # Audio Podcast Controls
    'enable_audio_briefing': '1',
    'enable_audio_jingles': '1',
    'podcast_male_voice': 'en-US-AndrewMultilingualNeural',

    # Automated AI News Desk (NVIDIA NIM + Global & Nigerian Sources)
    'ai_enabled': '0',
    'ai_interval_minutes': '120',
    'ai_articles_per_run': '3',
    'ai_auto_publish': '1',
    'ai_mirror_images_r2': '1',
    'ai_auto_clean_image_logos': '0',
    'ai_add_photo_credit': '1',
    'ai_add_video_credit': '1',
    'ai_include_video': '1',
    'ai_smart_placement': '1',
    'ai_breaking_threshold': '88',
    'ai_hero_threshold': '76',
    'ai_region_mix': 'balanced',
    'ai_nvidia_model': 'nvidia/nemotron-3.5-lightning-30b-a3b',
    'ai_nvidia_api_key': '',
    'ai_last_auto_run_at': '',
    'ai_placement_recalibrated_v2': '',
    'ai_tone': 'Authoritative AlendtrendNews & international broadcast journalism — neutral, sharp, deeply contextual, and globally credible.',
    'ai_training_playbook': (
        '1. Write like a senior correspondent for AlendtrendNews serving Nigeria, Africa, and global readers.\n'
        '2. Use crisp sentence-case headlines (never ALL CAPS, never clickbait). Lead with the concrete news development in paragraph 1 (Who, What, Where, When, Why).\n'
        '3. Structure every report with 6-8 tight paragraphs, 1-2 clear subheadings, accurate attributed quotes, and 3-4 punchy At-a-Glance takeaways.\n'
        '4. Smart Site Placement Rubric:\n'
        '   - breaking (score 88-100): Urgent breaking events — major federal policy shocks, security emergencies, central bank moves, major wars/diplomatic crises, historic sports victories.\n'
        '   - hero_lead (score 76-87): Top front-page national or global lead stories that define the day\'s news cycle.\n'
        '   - spotlight (score 65-75): High-impact analysis, deep business/tech shifts, major interviews, culture/sports features.\n'
        '   - standard (score 1-64): Solid beat/desk coverage routed to its exact News Desk (World, Politics, Business, Technology, Science, Health, Sports, Entertainment, Opinion).\n'
        '5. Never fabricate quotes, figures, or facts not present in the source report.'
    ),
}


class SiteSetting(db.Model):
    __tablename__ = 'site_settings'
    DEFAULTS = DEFAULT_SETTINGS

    key = db.Column(db.String(100), primary_key=True)
    value = db.Column(db.Text, nullable=False, default='')
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    @classmethod
    def get_all(cls):
        """Return merged dict of DEFAULT_SETTINGS overlaid with saved DB settings (180s TTL cached)."""
        from app.utils.ttl_cache import ttl_get_or_set

        def _load():
            merged = dict(DEFAULT_SETTINGS)
            try:
                rows = cls.query.all()
                for row in rows:
                    merged[row.key] = row.value if row.value is not None else ''
            except Exception:
                pass
            return merged

        return dict(ttl_get_or_set('site_settings', 180.0, _load))

    @classmethod
    def set_many(cls, updates: dict):
        """Upsert multiple allowed setting keys in a single transaction."""
        from app.utils.ttl_cache import ttl_invalidate
        now = datetime.now(timezone.utc)
        for key, raw_val in updates.items():
            if key not in DEFAULT_SETTINGS:
                continue
            val = '' if raw_val is None else str(raw_val).strip()
            existing = db.session.get(cls, key)
            if existing:
                existing.value = val
                existing.updated_at = now
            else:
                db.session.add(cls(key=key, value=val, updated_at=now))
        db.session.commit()
        ttl_invalidate('site_settings')

    def __repr__(self):
        return f'<SiteSetting {self.key}>'
