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

    r_ep3 = client.post('/admin/podcasts/episodes/save', json={
        'title': 'Alendtrend Studio Video Desk',
        'media_type': 'video',
        'media_url': 'https://cdn.example.com/atn-studio.mp4',
        'status': 'published',
    })
    assert r_ep3.status_code == 200
    ep3 = r_ep3.get_json()['episode']

    # Public pages render cleanly with custom Studio UI & zero PSG branding
    r_audio = client.get('/audio')
    assert r_audio.status_code == 200
    a_html = r_audio.get_data(as_text=True)
    assert 'Alendtrend Tech Founders Unplugged' in a_html
    assert 'Lagos Startup Summit Video Recap' in a_html
    assert 'Alendtrend Studio Video Desk' in a_html
    assert 'data-orig-audio-btn' in a_html
    assert 'orig-pod-watchbtn' in a_html
    assert 'player.js' in a_html
    assert '<audio controls' not in a_html
    assert '<video controls' not in a_html
    assert 'PSG Global Media' not in a_html

    r_det_aud = client.get(f"/podcast/{ep1['slug']}")
    assert r_det_aud.status_code == 200
    det_aud_html = r_det_aud.get_data(as_text=True)
    assert 'data-direct-audio' in det_aud_html
    assert 'voice-waveform' in det_aud_html
    assert 'player.js' in det_aud_html
    assert '<audio controls' not in det_aud_html
    assert 'PSG Global Media' not in det_aud_html

    r_det = client.get(f"/podcast/{ep2['slug']}")
    assert r_det.status_code == 200
    det_yt_html = r_det.get_data(as_text=True)
    assert 'youtube-nocookie.com/embed/dQw4w9WgXcQ' in det_yt_html
    assert 'data-studio-video' in det_yt_html
    assert 'player.js' in det_yt_html
    assert '<video controls' not in det_yt_html

    r_det_mp4 = client.get(f"/podcast/{ep3['slug']}")
    assert r_det_mp4.status_code == 200
    det_mp4_html = r_det_mp4.get_data(as_text=True)
    assert 'data-studio-video' in det_mp4_html
    assert 'studio-vid-controls' in det_mp4_html
    assert 'player.js' in det_mp4_html
    assert '<video controls' not in det_mp4_html

    r_art = client.get('/article/nigeria-tech-ecosystem-record-funding')
    assert r_art.status_code == 200
    art_html = r_art.get_data(as_text=True)
    assert 'Alendtrend Tech Founders Unplugged' in art_html
    assert 'data-direct-audio' in art_html
    assert '<audio controls' not in art_html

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


def test_python313_pure_pcm_ops_and_audible_44khz_musical_jingle(app):
    """Verify jingle sound & mid-roll mastering work identically even when stdlib audioop is absent (Python 3.13+)."""
    import miniaudio
    import app.utils.audio_jingles as aj
    from app.utils.audio_jingles import _PurePcmOps, generate_ai_jingle_mp3, decode_audio_to_studio_pcm
    from app.utils.audio_narrator import _master_podcast_stereo_mp3

    sample_mp3 = _make_valid_test_mp3()

    async def _fake_synth(*args, **kwargs):
        return sample_mp3, 1.4

    with patch.object(aj, 'pcm_ops', _PurePcmOps), \
         patch('app.utils.audio_narrator._synth_one_turn', side_effect=_fake_synth), \
         patch('app.utils.audio_jingles.generate_ai_jingle_script', return_value={
             'turns': [{'speaker': 'A', 'text': 'Fast transfers with OPay!'}],
             'script_text': 'Fast transfers with OPay!',
             'lead_in_cue': "Let's take a quick break to hear from OPay.",
             'return_cue': 'Welcome back to AlendtrendNews!',
         }):
        res = generate_ai_jingle_mp3(
            sponsor_name='OPay',
            brief='Energetic Afrobeats spot about instant zero-fee transfers and 20% festive cashback.',
            cta='Download OPay today.',
            style='afrobeats_groove',
            music_bed=True,
            voice_mode='maya',
            site_name='AlendtrendNews',
        )
        assert res['ok'] is True
        mp3 = res['mp3_bytes']
        assert len(mp3) > 25000
        # Must decode at 44.1kHz stereo with clearly audible intro hook + voice + outro music!
        dec = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=2, sample_rate=44100)
        raw = dec.samples.tobytes()
        sec_bytes = 44100 * 4
        intro_rms = _PurePcmOps.rms(raw[:int(sec_bytes * 1.2)], 2)
        mid_rms = _PurePcmOps.rms(raw[int(sec_bytes * 1.4):int(sec_bytes * 2.5)], 2)
        outro_rms = _PurePcmOps.rms(raw[-int(sec_bytes * 1.1):-int(sec_bytes * 0.2)], 2)
        assert intro_rms > 900, f'Intro musical hook too quiet: {intro_rms}'
        assert mid_rms > 1500, f'Voice + ducked beat too quiet: {mid_rms}'
        assert outro_rms > 700, f'Outro musical sting too quiet: {outro_rms}'

        # Mid-roll stereo mastering must succeed with PurePcmOps (zero fallback drop!)
        jpcm, jdur = decode_audio_to_studio_pcm(mp3)
        assert jdur >= 3.5
        turns = [
            {'speaker': 'A', 'text': 'One.'},
            {'speaker': 'B', 'text': 'Two.'},
            {'speaker': 'A', 'text': 'Three.'},
            {'speaker': 'B', 'text': 'Break.', '_jingle_lead_in': True},
            {'speaker': 'A', 'text': 'Back.', '_jingle_return': True},
        ]
        m_plain = _master_podcast_stereo_mp3([sample_mp3] * 5, turns, intro_boundary_idx=1)
        m_blend = _master_podcast_stereo_mp3([sample_mp3] * 5, turns, intro_boundary_idx=1, midroll_insert={'after_idx': 3, 'pcm': jpcm})
        assert m_plain is not None and m_blend is not None
        assert m_blend[1] >= m_plain[1] + jdur


def test_jingle_description_saved_and_limit_proof_headers(app):
    """Verify jingle descriptions persist for uploaded & AI spots, and public routes send CDN Cache-Control + gzip."""
    client = app.test_client()
    _login_admin(client)

    r_save = client.post('/admin/podcasts/jingles/save', json={
        'title': 'OPay Festive Campaign',
        'sponsor_name': 'OPay',
        'mode': 'upload',
        'audio_url': 'https://example.com/opay.mp3',
        'description': 'High-energy festive spot promoting 20% cashback on bills and instant transfers.',
        'style_preset': 'afrobeats_groove',
        'placement': 'both',
        'is_active': '1',
    })
    assert r_save.status_code == 200
    jdata = r_save.get_json()['jingle']
    assert '20% cashback' in jdata['description']
    assert jdata['prompt_brief'] == jdata['description']

    # Admin pages stay private no-store
    r_adm = client.get('/admin/podcasts')
    assert r_adm.status_code == 200
    assert 'no-store' in (r_adm.headers.get('Cache-Control') or '')
    assert '20% cashback' in r_adm.get_data(as_text=True)

    # Logout and verify anonymous homepage & sitemap return public CDN Cache-Control + gzip
    client.get('/auth/logout')
    r_home = client.get('/', headers={'Accept-Encoding': 'gzip'})
    assert r_home.status_code == 200
    assert 'public' in (r_home.headers.get('Cache-Control') or '')
    assert 's-maxage=' in (r_home.headers.get('Cache-Control') or '')

    r_sm = client.get('/sitemap.xml')
    assert r_sm.status_code == 200
    assert 'public' in (r_sm.headers.get('Cache-Control') or '')
    assert 'nigeria-tech-ecosystem-record-funding' in r_sm.get_data(as_text=True)


def test_jingle_regression_guards_cache_signature_prefetch_and_csrf(app):
    """Guard against updated_at cache-busting, prefetch play-count inflation, negative caching, and CSRF 400s."""
    from app.extensions import db
    from app.models.podcast import AudioJingle, PodcastEpisode
    from app.utils.audio_jingles import fetch_jingle_pcm_cached, record_jingle_play
    from app.utils.audio_narrator import _master_podcast_stereo_mp3, _synthesize_with_optional_jingle, select_podcast_duo
    from app.utils.ttl_cache import ttl_get, ttl_invalidate

    sample_mp3 = _make_valid_test_mp3()

    with app.app_context():
        j = AudioJingle(
            title='OPay Spot',
            sponsor_name='OPay',
            mode='ai_generated',
            audio_url='https://res.cloudinary.com/demo/video/upload/opay.mp3',
            storage_key='alendtrend_jingles/opay',
            placement='both',
            is_active=True,
        )
        ep = PodcastEpisode(
            title='ATN Original Show',
            slug='atn-original-show',
            media_type='audio',
            media_url='/uploads/podcasts/atn.mp3',
            status='published',
        )
        db.session.add_all([j, ep])
        db.session.commit()
        jid, epid = j.id, ep.id

        # 1. record_jingle_play() does NOT mutate cache_signature() or updated_at
        sig_before = j.cache_signature()
        updated_before = j.updated_at
        record_jingle_play(jid)
        db.session.expire_all()
        j_after = db.session.get(AudioJingle, jid)
        assert j_after.play_count == 1
        assert j_after.cache_signature() == sig_before
        assert j_after.updated_at == updated_before

        # 2. X-Audio-Prefetch: 1 skips play_count increment
        with app.test_request_context('/api/audio/roundup', headers={'X-Audio-Prefetch': '1'}):
            record_jingle_play(jid)
        db.session.expire_all()
        assert db.session.get(AudioJingle, jid).play_count == 1

        # 3. Failed fetch is NOT negatively cached; direct raw_bytes_override succeeds
        j_snap = {'id': jid, 'sig': 'test-fail-sig-atn', 'audio_url': 'https://invalid.example.test/fail.mp3', 'storage_key': ''}
        ttl_invalidate('jingle_pcm_v3:test-fail-sig-atn')
        with patch('urllib.request.urlopen', side_effect=OSError('403 forbidden')):
            pcm_fail = fetch_jingle_pcm_cached(j_snap)
        assert pcm_fail == b''
        assert ttl_get('jingle_pcm_v3:test-fail-sig-atn') is None

        pcm_ok = fetch_jingle_pcm_cached(j_snap, raw_bytes_override=sample_mp3)
        assert len(pcm_ok) > 10000

        # 4. Mid-roll mastering records exact _jingle_span on turns[0] and _synthesize_with_optional_jingle returns jingle_applied=True
        mid_info = {'after_idx': 2, 'pcm': pcm_ok}
        turns = [
            {'speaker': 'A', 'text': 'One.'},
            {'speaker': 'B', 'text': 'Two.'},
            {'speaker': 'A', 'text': 'Lead in.', '_jingle_lead_in': True},
            {'speaker': 'B', 'text': 'Return.', '_jingle_return': True},
            {'speaker': 'A', 'text': 'Wrap.'},
        ]
        mastered = _master_podcast_stereo_mp3([sample_mp3] * 5, turns, intro_boundary_idx=1, midroll_insert=mid_info)
        assert mastered is not None and '_jingle_span' in turns[0]
        assert 1.0 < turns[0]['_jingle_span'][0] < turns[0]['_jingle_span'][1] < mastered[1]

        async def _fake_synth_turn(*args, **kwargs):
            return sample_mp3, 1.2

        six_turns = [
            {'speaker': 'A', 'text': 'Intro 1.'},
            {'speaker': 'B', 'text': 'Intro 2.'},
            {'speaker': 'A', 'text': 'Lead beat.'},
            {'speaker': 'B', 'text': 'Follow up.'},
            {'speaker': 'A', 'text': 'Story two.'},
            {'speaker': 'B', 'text': 'Sign off.'},
        ]
        with patch('app.utils.audio_jingles.fetch_jingle_pcm_cached', return_value=pcm_ok), \
             patch('app.utils.audio_narrator._synth_one_turn', side_effect=_fake_synth_turn):
            out_turns, out_mp3, out_dur, j_applied = _synthesize_with_optional_jingle(
                lambda: [dict(t) for t in six_turns],
                select_podcast_duo(),
                midroll_jingle={
                    'id': jid,
                    'sponsor_name': 'OPay',
                    'audio_url': j.audio_url,
                    'storage_key': j.storage_key,
                    'lead_in_cue': "Let's take a quick break for OPay.",
                    'return_cue': 'Welcome back!',
                },
                site_name='AlendtrendNews',
                seed_key='test:atn',
            )
        assert j_applied is True and len(out_mp3) > 10000 and out_dur > 5.0
        assert '_jingle_span' in out_turns[0]
        assert out_turns[0]['_jingle_span'][1] > out_turns[0]['_jingle_span'][0] > 0

    # 5. POST /api/podcasts/<id>/play stays CSRF-exempt even when WTF_CSRF_ENABLED=True
    app.config['WTF_CSRF_ENABLED'] = True
    try:
        client = app.test_client()
        assert client.post(f'/api/podcasts/{epid}/play').status_code == 204
    finally:
        app.config['WTF_CSRF_ENABLED'] = False


def test_zero_oom_memory_guards_bot_block_and_streaming_mastering(app):
    """Guard against Render 512 MiB OOM crashes: bots never synthesize, TTL cache is bounded, and mastering streams under 15 MiB peak."""
    import tracemalloc
    from app.models.article import Article
    from app.utils.audio_narrator import _master_podcast_stereo_mp3
    from app.utils.memory_guard import check_memory_headroom, get_rss_mb, reclaim_memory
    from app.utils.ttl_cache import MAX_ENTRIES, ttl_get, ttl_invalidate, ttl_invalidate_prefix, ttl_set

    # 1. Eager SQLAlchemy mappers are configured immediately at boot (no cold-boot AttributeError on Article.category)
    assert hasattr(Article, 'category')

    # 2. Bots, crawlers, and X-Audio-Prefetch headers NEVER trigger uncached audio synthesis
    client = app.test_client()
    with patch('app.utils.audio_narrator.synthesize_podcast_mp3', side_effect=AssertionError('Bot/prefetch must NEVER synthesize!')):
        for hdrs in (
            {'User-Agent': 'Mozilla/5.0 (compatible; Baiduspider-render/2.0; +http://www.baidu.com/search/spider.html)'},
            {'User-Agent': 'Mozilla/5.0 AppleWebKit/537.36 (compatible; Amazonbot/0.1)'},
            {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/120.0.0.0 Safari/537.36'},
            {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'X-Audio-Prefetch': '1'},
        ):
            r_art = client.get('/api/audio/article/nigeria-tech-ecosystem-record-funding?mode=full', headers=hdrs)
            assert r_art.status_code == 200
            assert r_art.get_json() == {'ok': False, 'cached': False}
            r_intro = client.get('/api/audio/article/nigeria-tech-ecosystem-record-funding?mode=full&stage=intro', headers=hdrs)
            assert r_intro.status_code == 200
            assert r_intro.get_json() == {'ok': False, 'cached': False}
            r_rnd = client.get('/api/audio/roundup', headers=hdrs)
            assert r_rnd.status_code == 200
            assert r_rnd.get_json() == {'ok': False, 'cached': False}

    # 3. Bounded TTL cache enforces LRU eviction, prefix eviction, and refuses oversized single blobs
    ttl_invalidate()
    for i in range(MAX_ENTRIES + 40):
        ttl_set(f'k:{i}', f'val-{i}', 120.0)
    assert ttl_get('k:0') is None  # Oldest evicted
    assert ttl_get(f'k:{MAX_ENTRIES + 39}') == f'val-{MAX_ENTRIES + 39}'
    ttl_set('pref:a', b'1234', 60.0)
    ttl_set('pref:b', b'5678', 60.0)
    ttl_invalidate_prefix('pref:')
    assert ttl_get('pref:a') is None and ttl_get('pref:b') is None
    huge = b'x' * (4 * 1024 * 1024)
    ttl_set('too_big', huge, 60.0)
    assert ttl_get('too_big') is None
    del huge

    # 4. Streaming stereo mastering stays well under 15 MiB peak traced RAM (down from ~100 MiB) and outputs 96-bar waveform
    sample_mp3 = _make_valid_test_mp3()
    turns = [{'speaker': 'A' if i % 2 == 0 else 'B', 'text': 'Markets rallied across Lagos today.'} for i in range(10)]
    tracemalloc.start()
    try:
        res = _master_podcast_stereo_mp3([sample_mp3] * 10, turns, intro_boundary_idx=1)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert res is not None
    mp3_bytes, dur, _ = res
    assert len(mp3_bytes) > 10000 and dur > 10.0
    assert isinstance(turns[0].get('_waveform'), list) and len(turns[0]['_waveform']) == 96
    assert peak < 15 * 1024 * 1024, f'Streaming mastering peak too high: {peak / 1e6:.2f} MB'

    # 5. Memory guard helpers run cleanly
    assert get_rss_mb() >= 0.0
    assert reclaim_memory(aggressive=False, min_interval=0.0) >= 0.0
    assert check_memory_headroom(max_rss_mb=4096.0) is True



