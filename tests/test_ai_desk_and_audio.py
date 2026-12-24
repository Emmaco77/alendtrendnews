import os
from datetime import datetime, timezone
from unittest.mock import patch

import pytest


@pytest.fixture()
def app(tmp_path, monkeypatch):
    db_file = tmp_path / 'test_alendtrend.db'
    audio_dir = tmp_path / 'audio_cache'
    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{db_file}')
    monkeypatch.setenv('SECRET_KEY', 'test-secret-alendtrend')
    monkeypatch.setenv('AUDIO_CACHE_DIR', str(audio_dir))
    monkeypatch.setenv('CLOUDINARY_CLOUD_NAME', '')
    monkeypatch.setenv('CLOUDINARY_API_KEY', '')
    monkeypatch.setenv('CLOUDINARY_API_SECRET', '')

    from app import create_app
    from app.extensions import db
    from app.models.user import User
    from app.models.category import Category
    from app.models.article import Article
    from app.models.ai_news import AISource

    flask_app = create_app('development')
    flask_app.config['TESTING'] = True
    flask_app.config['WTF_CSRF_ENABLED'] = False
    flask_app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_file}'

    with flask_app.app_context():
        db.drop_all()
        db.create_all()

        admin = User(email='admin@alendtrendnews.com', name='Chief Admin', role='admin', is_active=True, email_verified=True)
        admin.set_password('AdminPass123!')
        reader = User(email='reader@alendtrendnews.com', name='Reader One', role='reader', is_active=True, email_verified=True)
        reader.set_password('ReaderPass123!')
        cat = Category(name='Business', slug='business', description='Markets & Economy', color='#2F855A', is_active=True)
        db.session.add_all([admin, reader, cat])
        db.session.commit()

        art = Article(
            title='Central Bank Unveils New Digital Payment Infrastructure Across Nigeria',
            slug='cbn-digital-payment-infrastructure-nigeria',
            subtitle='Commercial banks and fintech firms prepare for faster cross-border settlement.',
            content_type='news',
            content_blocks=[
                {'type': 'paragraph', 'content': 'The Central Bank of Nigeria has unveiled an upgraded real-time settlement framework designed to cut transfer delays across Lagos, Abuja, and regional trade corridors.'},
                {'type': 'paragraph', 'content': 'Industry analysts said the reforms will lower transaction fees for small merchants while strengthening compliance monitoring for cross-border payments.'},
            ],
            status='published',
            published_at=datetime.now(timezone.utc),
            is_featured=True,
            author_id=admin.id,
            category_id=cat.id,
            ai_summary='Nigeria introduces upgraded instant payment rails to cut settlement delays and lower merchant costs.',
        )
        db.session.add(art)
        AISource.ensure_defaults(sync_missing=True)
        db.session.commit()

    return flask_app


def _login(client, email, password):
    return client.post('/auth/login', data={'email': email, 'password': password}, follow_redirects=False)


def test_public_pages_and_audio_hub_render_cleanly(app):
    client = app.test_client()

    r_home = client.get('/')
    assert r_home.status_code == 200
    body_home = r_home.get_data(as_text=True)
    assert 'bbc-briefing-bar' in body_home
    assert 'Daily news roundup' in body_home
    assert 'player.js' in body_home
    assert 'PSG Global Media' not in body_home
    # Ensure Adsterra scripts remain intact
    assert 'bauval.org' in body_home

    r_art = client.get('/article/cbn-digital-payment-infrastructure-nigeria')
    assert r_art.status_code == 200
    body_art = r_art.get_data(as_text=True)
    assert 'Listen to this story' in body_art
    assert 'atn-article-audio' in body_art
    assert 'PSG Global Media' not in body_art

    r_audio = client.get('/audio')
    assert r_audio.status_code == 200
    body_audio = r_audio.get_data(as_text=True)
    assert 'bbc-audio-hero' in body_audio
    assert 'The listening room' in body_audio
    assert 'cbn-digital-payment-infrastructure-nigeria' in body_audio
    assert 'PSG Global Media' not in body_audio


def test_audio_api_synthesis_and_range_streaming(app):
    client = app.test_client()

    # Voices API
    r_v = client.get('/api/audio/voices')
    assert r_v.status_code == 200
    assert r_v.get_json()['ok'] is True

    # Briefing feed API (must expose both tracks for player.js and items)
    r_b = client.get('/api/audio/briefing?category=business&limit=5')
    assert r_b.status_code == 200
    b_json = r_b.get_json()
    assert len(b_json['tracks']) == 1
    assert len(b_json['items']) == 1
    assert b_json['tracks'][0]['slug'] == 'cbn-digital-payment-infrastructure-nigeria'

    fake_mp3 = b'ID3' + (b'\xff\xfb\x90\x00' * 1500)
    with patch('app.utils.audio_narrator.synthesize_podcast_mp3', return_value=(fake_mp3, 42.0)):
        # Fast cache-only probe (?cached=1 sent by player.js on page load)
        r_probe = client.get('/api/audio/article/cbn-digital-payment-infrastructure-nigeria?cached=1')
        assert r_probe.status_code == 200
        assert r_probe.get_json()['cached'] is False

        # Instant 2-turn intro stage (?stage=intro sent by player.js on Play click)
        r_intro = client.get('/api/audio/article/cbn-digital-payment-infrastructure-nigeria?stage=intro')
        assert r_intro.status_code == 200
        j_intro = r_intro.get_json()
        assert j_intro['ok'] is True
        assert j_intro['stage'] == 'intro'
        assert j_intro['audio_url'].startswith('data:audio/mpeg;base64,')
        assert 'no-store' in r_intro.headers.get('Cache-Control', '')

        # Full podcast synthesis + local disk cache
        r_full = client.get('/api/audio/article/cbn-digital-payment-infrastructure-nigeria')
        assert r_full.status_code == 200
        j_full = r_full.get_json()
        assert j_full['ok'] is True
        assert j_full['stage'] == 'full'
        assert j_full['audio_url'].startswith('/api/audio/stream/')

        # Subsequent ?cached=1 probe must hit cache immediately
        r_probe_hit = client.get('/api/audio/article/cbn-digital-payment-infrastructure-nigeria?cached=1')
        assert r_probe_hit.status_code == 200
        assert r_probe_hit.get_json()['cached'] is True

        # Range request seeking on streamed MP3
        r_range = client.get(j_full['audio_url'], headers={'Range': 'bytes=0-127'})
        assert r_range.status_code == 206
        assert len(r_range.data) == 128
        assert r_range.headers['Accept-Ranges'] == 'bytes'

        # Daily roundup endpoint (?cached=1, ?stage=intro, and full)
        r_rprobe = client.get('/api/audio/roundup?cached=1')
        assert r_rprobe.status_code == 200
        assert r_rprobe.get_json()['cached'] is False

        r_rintro = client.get('/api/audio/roundup?stage=intro')
        assert r_rintro.status_code == 200
        assert r_rintro.get_json()['stage'] == 'intro'

        r_round = client.get('/api/audio/roundup')
        assert r_round.status_code == 200
        assert r_round.get_json()['ok'] is True


def test_admin_ai_newsroom_access_settings_and_sources(app):
    client = app.test_client()

    # Unauthenticated redirected
    r_anon = client.get('/admin/ai-newsroom')
    assert r_anon.status_code in (302, 401, 403)

    # Reader blocked
    _login(client, 'reader@alendtrendnews.com', 'ReaderPass123!')
    r_reader = client.get('/admin/ai-newsroom')
    assert r_reader.status_code in (302, 403)

    # Admin allowed with exact Desk AI UI elements
    client.get('/auth/logout')
    _login(client, 'admin@alendtrendnews.com', 'AdminPass123!')
    r_adm = client.get('/admin/ai-newsroom')
    assert r_adm.status_code == 200
    html = r_adm.get_data(as_text=True)
    assert 'Desk AI Editorial Intelligence' in html
    assert 'schedule-clock-card' in html
    assert 'batch-launch-modal' in html
    assert 'Live Breaking Wire Scout' in html
    assert 'PSG Global Media' not in html

    # Telemetry status endpoint
    r_st = client.get('/admin/ai-newsroom/status')
    assert r_st.status_code == 200
    assert r_st.get_json()['ok'] is True

    # Save schedule & playbook settings via POST /admin/ai-newsroom
    r_set = client.post('/admin/ai-newsroom', data={
        'ai_nvidia_api_key': 'nvapi-test-placeholder-123456',
        'ai_enabled': 'on',
        'ai_smart_placement': 'on',
        'enable_audio_briefing': 'on',
        'ai_interval_minutes': '120',
        'ai_articles_per_run': '4',
        'ai_breaking_threshold': '88',
        'ai_hero_threshold': '76',
        'ai_region_mix': 'balanced',
        'ai_scheduled_publish_mode': 'auto',
    }, follow_redirects=False)
    assert r_set.status_code == 302

    # Add, toggle, delete a custom source
    r_add = client.post('/admin/ai-newsroom/sources/add', json={
        'name': 'Custom Test Wire',
        'url': 'https://example.com/rss.xml',
        'region': 'nigeria',
        'category_slug': 'business',
    })
    assert r_add.status_code == 200
    src_id = r_add.get_json()['source']['id']

    r_tog = client.post(f'/admin/ai-newsroom/sources/{src_id}/toggle', json={})
    assert r_tog.status_code == 200
    assert r_tog.get_json()['is_active'] is False

    r_del = client.post(f'/admin/ai-newsroom/sources/{src_id}/delete', json={})
    assert r_del.status_code == 200


def test_ai_desk_advert_video_blocker_is_active():
    from app.utils.ai_newsroom import _extract_editorial_video, _AD_VIDEO_URL_RE

    ad_url = 'https://cdn.example.com/uploads/Artist-Flavour-COSMO-Rollon-ADs.mp4'
    assert _AD_VIDEO_URL_RE.search(ad_url) is not None

    html = f'''
    <html><body>
      <article>
        <div class="ad-banner"><a href="https://shop.example.com/buy"><video autoplay loop muted src="{ad_url}"></video></a></div>
        <p>First Bank Nigeria announced the renewal of its managing director term following board approval in Lagos.</p>
      </article>
    </body></html>
    '''
    vid_url = _extract_editorial_video(
        html,
        html,
        article_url='https://example.com/first-bank-news',
        article_title='First Bank renews managing director term in Lagos',
        verify_playable=False,
    )
    assert vid_url == ''


def test_public_metadata_and_sitemap(app):
    from xml.etree import ElementTree
    import json
    import re

    client = app.test_client()
    article_url = '/article/cbn-digital-payment-infrastructure-nigeria'
    for path in ('/', article_url, '/category/business', '/author/1', '/audio', '/about-us'):
        res = client.get(path)
        assert res.status_code == 200
        html = res.get_data(as_text=True)
        assert html.count('<title>') == html.count('rel="canonical"') == 1
        assert 'name="description"' in html
        assert 'property="og:image"' in html
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
            assert json.loads(block)['@context'] == 'https://schema.org'
    assert client.get('/category/business?page=-1').status_code == 404
    assert client.get('/author/1?page=99').status_code == 404
    assert b'noindex' in client.get('/search?q=bank').data
    xml = ElementTree.fromstring(client.get('/sitemap.xml').data)
    locations = [el.text for el in xml.findall('.//{*}loc')]
    for path in (article_url, '/about-us', '/contact', '/audio', '/author/1'):
        assert any(location.endswith(path) for location in locations)


def test_reader_access_and_login_destination(app):
    client = app.test_client()
    login = client.post('/auth/login?next=//example.org', data={
        'email': 'reader@alendtrendnews.com', 'password': 'ReaderPass123!',
    })
    assert login.location == '/'
    for path in ('/admin/dashboard', '/admin/articles', '/admin/articles/new', '/admin/media'):
        assert client.get(path).status_code == 403
    assert client.get('/account/my-account').status_code == 200


def test_newsroom_navigation_and_draft_saves(app):
    from app.models.article import Article
    from app.extensions import db

    client = app.test_client()
    _login(client, 'admin@alendtrendnews.com', 'AdminPass123!')
    for page in ('dashboard', 'articles', 'articles/new', 'articles/1/edit', 'media',
                 'comments', 'ads', 'categories', 'users', 'ai-newsroom', 'podcasts'):
        response = client.get('/admin/' + page)
        assert response.status_code == 200, page
        assert b'aria-label="Newsroom"' in response.data
        assert b'noindex' in response.data
        assert b'bauval.org' not in response.data
    data = {'title': "Editor's briefing", 'is_breaking': 'on', 'content_json': '[]'}
    first = client.post('/admin/articles/new', data=data)
    second = client.post('/admin/articles/new', data=data)
    assert first.status_code == second.status_code == 302
    assert first.location != second.location
    with app.app_context():
        story = Article.query.filter_by(title=data['title']).order_by(Article.id).first()
        end = story.breaking_until
        story.publish_at = datetime(2030, 1, 1)
        db.session.commit()
    update = {**data, 'action': 'autosave', 'title': 'Edited draft'}
    assert client.post(first.location, data=update).json == {'saved': True}
    assert client.post(first.location, data={**update, 'title': ''}).status_code == 400
    with app.app_context():
        story = Article.query.filter_by(title='Edited draft').one()
        assert story.publish_at.year == 2030
        assert story.breaking_until == end
        assert story.status == 'draft'
    assert client.post('/admin/articles/1/edit', data=update).status_code == 409
    assert b'Central Bank' in client.get('/article/cbn-digital-payment-infrastructure-nigeria').data
