"""Tests for Original Audio/Video Podcasts and Mid-Roll Audio Jingles (AlendtrendNews)."""
import io
from datetime import datetime, timezone
from unittest.mock import patch

import pytest


@pytest.fixture()
def app(tmp_path, monkeypatch):
    db_file = tmp_path / 'test_atn_podcasts.db'
    upload_dir = tmp_path / 'uploads'
    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{db_file}')
    monkeypatch.setenv('SECRET_KEY', 'test-secret-atn-pod')
    monkeypatch.setenv('CLOUDINARY_CLOUD_NAME', '')
    monkeypatch.setenv('CLOUDINARY_API_KEY', '')
    monkeypatch.setenv('CLOUDINARY_API_SECRET', '')

    from app import create_app
    from app.extensions import db
    from app.models.article import Article
    from app.models.category import Category
    from app.models.user import User

    flask_app = create_app('development')
    flask_app.config['TESTING'] = True
    flask_app.config['WTF_CSRF_ENABLED'] = False
    flask_app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_file}'
    flask_app.config['UPLOAD_FOLDER'] = str(upload_dir)

    with flask_app.app_context():
        db.drop_all()
        db.create_all()

        admin = User(email='admin@alendtrendnews.com', name='ATN Chief', role='admin', is_active=True, email_verified=True)
        admin.set_password('AdminPass123!')
        cat = Category(name='Business', slug='business', description='Markets', color='#2563eb', is_active=True)
        db.session.add_all([admin, cat])
        db.session.commit()

        art = Article(
            title='Nigeria Tech Ecosystem Attracts Record Funding',
            slug='nigeria-tech-ecosystem-record-funding',
            subtitle='Investors double down on fintech and energy startups.',
            content_type='news',
            content_blocks=[
                {'type': 'paragraph', 'content': 'Nigerian startups raised fresh expansion capital this quarter across fintech, clean energy, and logistics.'},
                {'type': 'paragraph', 'content': 'Founders say improved settlement rails and stronger regional demand are driving profitability.'},
            ],
            status='published',
            published_at=datetime.now(timezone.utc),
            author_id=admin.id,
            category_id=cat.id,
        )
        db.session.add(art)
        db.session.commit()

    return flask_app


def _login_admin(client):
    client.post('/auth/login', data={'email': 'admin@alendtrendnews.com', 'password': 'AdminPass123!'}, follow_redirects=False)


def _make_valid_test_mp3() -> bytes:
    from app.utils.audio_jingles import synthesize_broadcast_chime_pcm
    import lameenc

    pcm = synthesize_broadcast_chime_pcm(ascending=True) * 3
    enc = lameenc.Encoder()
    enc.set_bit_rate(64)
    enc.set_in_sample_rate(24000)
    enc.set_channels(2)
    enc.set_quality(7)
    return bytes(enc.encode(pcm) + enc.flush())


def test_alendtrend_podcasts_and_jingles_end_to_end(app):
    from app.utils.audio_jingles import decode_audio_to_studio_pcm, pick_midroll_jingle
    from app.utils.audio_narrator import _master_podcast_stereo_mp3

    client = app.test_client()
    _login_admin(client)

    r_studio = client.get('/admin/podcasts')
    assert r_studio.status_code == 200
    body = r_studio.get_data(as_text=True)
    assert 'Podcasts &amp; Audio Jingles Studio' in body
    assert 'PSG Global Media' not in body

    sample_mp3 = _make_valid_test_mp3()
    r_up = client.post(
        '/admin/podcasts/upload-file',
        data={'kind': 'audio', 'file': (io.BytesIO(sample_mp3), 'atn-show.mp3')},
        content_type='multipart/form-data',
    )
    assert r_up.status_code == 200
    up_j = r_up.get_json()
    assert up_j['ok'] is True

    # Save Audio Podcast linked to article + Video Podcast
    r_ep1 = client.post('/admin/podcasts/episodes/save', json={
        'title': 'Alendtrend Tech Founders Unplugged',
        'media_type': 'audio',
        'media_url': up_j['url'],
        'article_id': 1,
        'status': 'published',
    })
    assert r_ep1.status_code == 200
    ep1 = r_ep1.get_json()['episode']

    r_ep2 = client.post('/admin/podcasts/episodes/save', json={
        'title': 'Lagos Startup Summit Video Recap',
        'media_type': 'video',
        'media_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        'status': 'published',
    })
    assert r_ep2.status_code == 200
    ep2 = r_ep2.get_json()['episode']
    assert 'youtube-nocookie.com/embed/dQw4w9WgXcQ' in ep2['embed_url']

    # Public pages render cleanly with zero PSG branding
    r_audio = client.get('/audio')
    assert r_audio.status_code == 200
    a_html = r_audio.get_data(as_text=True)
    assert 'Alendtrend Tech Founders Unplugged' in a_html
    assert 'Lagos Startup Summit Video Recap' in a_html
    assert 'PSG Global Media' not in a_html

    r_det = client.get(f"/podcast/{ep2['slug']}")
    assert r_det.status_code == 200
    assert 'youtube-nocookie.com/embed/dQw4w9WgXcQ' in r_det.get_data(as_text=True)

    r_art = client.get('/article/nigeria-tech-ecosystem-record-funding')
    assert r_art.status_code == 200
    assert 'Alendtrend Tech Founders Unplugged' in r_art.get_data(as_text=True)

    # AI Jingle generation + mid-roll blending
    async def _fake_synth(*args, **kwargs):
        return sample_mp3, 1.2

    with patch('app.utils.audio_narrator._synth_one_turn', side_effect=_fake_synth), \
         patch('app.utils.audio_jingles.generate_ai_jingle_script', return_value={
             'turns': [{'speaker': 'A', 'text': 'Shop faster with EkoMart.'}],
             'script_text': 'Shop faster with EkoMart.',
             'lead_in_cue': "Let's take a quick break to hear from EkoMart.",
             'return_cue': 'Welcome back to AlendtrendNews!',
         }):
        r_gen = client.post('/admin/podcasts/jingles/generate', json={
            'sponsor_name': 'EkoMart',
            'brief': 'Same-day grocery delivery across Lagos.',
            'style_preset': 'upbeat_radio',
            'music_bed': '1',
        })
        assert r_gen.status_code == 200
        gj = r_gen.get_json()
        assert gj['ok'] is True

    r_jsave = client.post('/admin/podcasts/jingles/save', json={
        'title': 'EkoMart Delivery Spot',
        'sponsor_name': 'EkoMart',
        'mode': 'ai_generated',
        'audio_url': gj['audio_url'],
        'duration_seconds': gj['duration_seconds'],
        'lead_in_cue': gj['lead_in_cue'],
        'return_cue': gj['return_cue'],
        'placement': 'both',
        'is_active': '1',
    })
    assert r_jsave.status_code == 200

    with app.app_context():
        picked = pick_midroll_jingle(placement='roundup')
        assert picked is not None and picked['sponsor_name'] == 'EkoMart'
        jpcm, jdur = decode_audio_to_studio_pcm(sample_mp3)
        assert jdur > 0.5
        turns = [{'speaker': 'A', 'text': 'One.'}, {'speaker': 'B', 'text': 'Two.'}, {'speaker': 'A', 'text': 'Three.'}, {'speaker': 'B', 'text': 'Break.', '_jingle_lead_in': True}, {'speaker': 'A', 'text': 'Back.', '_jingle_return': True}]
        m_plain = _master_podcast_stereo_mp3([sample_mp3] * 5, turns, intro_boundary_idx=1)
        m_blend = _master_podcast_stereo_mp3([sample_mp3] * 5, turns, intro_boundary_idx=1, midroll_insert={'after_idx': 3, 'pcm': jpcm})
        assert m_plain is not None and m_blend is not None
        assert m_blend[1] > m_plain[1] + 1.0
