"""Admin routes for Original Audio/Video Podcasts and Mid-Roll Audio Ad Jingles (AlendtrendNews)."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

from flask import current_app, jsonify, render_template, request
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename

from app.extensions import db
from app.models.article import Article
from app.models.category import Category
from app.models.podcast import (
    AudioJingle,
    PodcastEpisode,
    ensure_podcast_tables,
    format_media_duration,
    normalize_podcast_embed_url,
)
from app.models.setting import SiteSetting
from app.utils.audio_jingles import (
    JINGLE_STYLES,
    JINGLE_VOICES,
    generate_ai_jingle_mp3,
    probe_audio_duration_seconds,
)
from app.utils.cloudinary_helper import (
    create_cloudinary_upload_signature,
    delete_from_cloudinary,
    is_cloudinary_configured,
    upload_bytes_to_cloudinary,
)
from app.utils.decorators import admin_required
from app.utils.ttl_cache import ttl_invalidate

_AUDIO_EXTS = {'mp3', 'wav', 'm4a', 'ogg', 'aac', 'flac', 'webm'}
_VIDEO_EXTS = {'mp4', 'webm', 'mov', 'm4v'}
_IMAGE_EXTS = {'jpg', 'jpeg', 'png', 'webp', 'gif'}


def _parse_int(val, default=None):
    try:
        if val is None or str(val).strip() == '':
            return default
        return int(val)
    except (TypeError, ValueError):
        return default


def _parse_duration(raw) -> int:
    if raw is None:
        return 0
    s = str(raw).strip()
    if not s:
        return 0
    if ':' in s:
        parts = s.split(':')
        try:
            nums = [int(p) for p in parts]
            if len(nums) == 2:
                return max(0, nums[0] * 60 + nums[1])
            if len(nums) == 3:
                return max(0, nums[0] * 3600 + nums[1] * 60 + nums[2])
        except ValueError:
            return 0
    try:
        return max(0, int(round(float(s))))
    except ValueError:
        return 0


def _store_media_bytes(data: bytes, folder: str, ext: str, resource_type: str = 'video', prefix: str = '') -> dict:
    """Store media bytes in Cloudinary CDN when configured, else local /uploads/ fallback."""
    clean_ext = ''.join(ch for ch in (ext or 'mp3').lower() if ch.isalnum()) or 'mp3'
    safe_prefix = ''.join(ch if ch.isalnum() or ch in '-_' else '-' for ch in (prefix or '').lower()).strip('-')[:40]
    pub_id = f'{safe_prefix}-{uuid.uuid4().hex[:10]}' if safe_prefix else uuid.uuid4().hex

    if is_cloudinary_configured():
        up = upload_bytes_to_cloudinary(
            data,
            folder=folder,
            public_id=pub_id,
            resource_type=resource_type,
            overwrite=True,
        )
        if up and up.get('url'):
            return {'url': up['url'], 'key': up.get('public_id', ''), 'size': len(data)}

    upload_root = current_app.config.get('UPLOAD_FOLDER') or os.path.join(current_app.root_path, '..', 'uploads')
    local_dir = os.path.join(upload_root, folder.strip('/'))
    os.makedirs(local_dir, exist_ok=True)
    fname = f'{pub_id}.{clean_ext}'
    local_path = os.path.join(local_dir, fname)
    with open(local_path, 'wb') as fh:
        fh.write(data)
    rel = f"{folder.strip('/')}/{fname}"
    return {'url': f'/uploads/{rel}', 'key': rel, 'size': len(data)}


def register_podcast_routes(admin_bp):
    """Attach Podcast & Audio Jingle Studio routes onto the AlendtrendNews admin blueprint."""

    @admin_bp.route('/podcasts', methods=['GET'])
    @login_required
    @admin_required
    def podcasts_studio():
        ensure_podcast_tables()
        episodes = (
            PodcastEpisode.query
            .order_by(PodcastEpisode.is_featured.desc(), PodcastEpisode.published_at.desc(), PodcastEpisode.id.desc())
            .limit(100)
            .all()
        )
        jingles = (
            AudioJingle.query
            .order_by(AudioJingle.is_active.desc(), AudioJingle.priority.desc(), AudioJingle.id.desc())
            .limit(60)
            .all()
        )
        categories = Category.query.filter_by(is_active=True).order_by(Category.sort_order, Category.name).all()
        recent_articles = (
            Article.query
            .with_entities(Article.id, Article.title, Article.slug)
            .filter_by(status='published')
            .order_by(Article.published_at.desc(), Article.id.desc())
            .limit(60)
            .all()
        )
        settings = SiteSetting.get_all()
        stats = {
            'total_episodes': len(episodes),
            'video_episodes': sum(1 for e in episodes if e.media_type == 'video'),
            'audio_episodes': sum(1 for e in episodes if e.media_type != 'video'),
            'active_jingles': sum(1 for j in jingles if j.is_active),
            'total_jingles': len(jingles),
            'total_plays': sum(int(e.play_count or 0) for e in episodes) + sum(int(j.play_count or 0) for j in jingles),
        }
        return render_template(
            'admin/podcasts.html',
            episodes=episodes,
            jingles=jingles,
            categories=categories,
            recent_articles=recent_articles,
            jingle_styles=JINGLE_STYLES,
            jingle_voices=JINGLE_VOICES,
            jingles_enabled=settings.get('enable_audio_jingles', '1') == '1',
            stats=stats,
            site_name=settings.get('site_name') or current_app.config.get('SITE_NAME') or 'AlendtrendNews',
            no_welcome=True,
        )

    @admin_bp.route('/podcasts/jingles/settings', methods=['POST'])
    @login_required
    @admin_required
    def podcasts_jingle_settings():
        ensure_podcast_tables()
        data = request.get_json(silent=True) or request.form
        enabled = str(data.get('enable_audio_jingles', '0')).strip().lower() in ('1', 'true', 'yes', 'on')
        SiteSetting.set_many({'enable_audio_jingles': '1' if enabled else '0'})
        ttl_invalidate('active_audio_jingles', 'site_settings')
        return jsonify({'ok': True, 'enable_audio_jingles': enabled})

    @admin_bp.route('/podcasts/upload-sign', methods=['POST'])
    @login_required
    @admin_required
    def podcasts_upload_sign():
        """Issue signed direct-to-Cloudinary upload credentials for large audio/video podcasts."""
        data = request.get_json(silent=True) or {}
        kind = (data.get('kind') or 'audio').strip().lower()
        filename = secure_filename(str(data.get('filename') or 'media.mp3'))
        _, raw_ext = os.path.splitext(filename)
        ext = raw_ext.lower().lstrip('.')

        if kind == 'video':
            if ext not in _VIDEO_EXTS:
                return jsonify({'ok': False, 'error': 'Allowed video formats: MP4, WebM, MOV.'}), 400
            folder, rtype = 'alendtrend_podcasts/video', 'video'
        elif kind == 'jingle':
            if ext not in _AUDIO_EXTS:
                return jsonify({'ok': False, 'error': 'Allowed jingle audio formats: MP3, WAV, M4A, OGG, FLAC.'}), 400
            folder, rtype = 'alendtrend_podcasts/jingles', 'video'
        elif kind == 'cover':
            if ext not in _IMAGE_EXTS:
                return jsonify({'ok': False, 'error': 'Allowed cover formats: JPG, PNG, WebP.'}), 400
            folder, rtype = 'alendtrend_podcasts/covers', 'image'
        else:
            if ext not in _AUDIO_EXTS:
                return jsonify({'ok': False, 'error': 'Allowed podcast audio formats: MP3, WAV, M4A, OGG, FLAC.'}), 400
            folder, rtype = 'alendtrend_podcasts/audio', 'video'

        signed = create_cloudinary_upload_signature(folder=folder, resource_type=rtype)
        if not signed:
            return jsonify({'ok': True, 'provider': 'server'})
        return jsonify({'ok': True, **signed})

    @admin_bp.route('/podcasts/upload-file', methods=['POST'])
    @login_required
    @admin_required
    def podcasts_upload_file():
        """Server-side upload endpoint for audio/video podcasts, jingles, and covers."""
        file = request.files.get('file')
        kind = (request.form.get('kind') or 'audio').strip().lower()
        if not file or not file.filename:
            return jsonify({'ok': False, 'error': 'Please choose a file to upload.'}), 400

        raw_name = secure_filename(file.filename)
        _, raw_ext = os.path.splitext(raw_name)
        ext = raw_ext.lower().lstrip('.')

        if kind == 'video':
            if ext not in _VIDEO_EXTS:
                return jsonify({'ok': False, 'error': 'Video must be MP4, WebM, or MOV.'}), 400
            folder, rtype = 'alendtrend_podcasts/video', 'video'
        elif kind == 'jingle':
            if ext not in _AUDIO_EXTS:
                return jsonify({'ok': False, 'error': 'Jingle must be MP3, WAV, M4A, OGG, or FLAC.'}), 400
            folder, rtype = 'alendtrend_podcasts/jingles', 'video'
        elif kind == 'cover':
            if ext not in _IMAGE_EXTS:
                return jsonify({'ok': False, 'error': 'Cover artwork must be JPG, PNG, or WebP.'}), 400
            folder, rtype = 'alendtrend_podcasts/covers', 'image'
        else:
            if ext not in _AUDIO_EXTS:
                return jsonify({'ok': False, 'error': 'Audio must be MP3, WAV, M4A, OGG, or FLAC.'}), 400
            folder, rtype = 'alendtrend_podcasts/audio', 'video'

        raw_bytes = file.read()
        duration_sec = probe_audio_duration_seconds(raw_bytes) if kind in ('audio', 'jingle') else 0.0
        try:
            up = _store_media_bytes(raw_bytes, folder=folder, ext=ext, resource_type=rtype)
        except Exception as exc:
            return jsonify({'ok': False, 'error': f'Upload failed: {str(exc)[:140]}'}), 500
        finally:
            del raw_bytes
            try:
                from app.utils.memory_guard import reclaim_memory
                reclaim_memory(aggressive=False, min_interval=0.5)
            except Exception:
                pass

        return jsonify({
            'ok': True,
            'url': up['url'],
            'key': up['key'],
            'duration_seconds': round(duration_sec, 1),
            'duration_label': format_media_duration(duration_sec),
            'size': up['size'],
        })

    @admin_bp.route('/podcasts/episodes/save', methods=['POST'])
    @login_required
    @admin_required
    def podcast_episode_save():
        ensure_podcast_tables()
        data = request.get_json(silent=True) or request.form
        ep_id = _parse_int(data.get('episode_id'))
        title = str(data.get('title') or '').strip()[:300]
        media_url = str(data.get('media_url') or '').strip()[:600]
        media_type = str(data.get('media_type') or 'audio').strip().lower()
        if media_type not in ('audio', 'video'):
            media_type = 'audio'

        if not title:
            return jsonify({'ok': False, 'error': 'Episode title is required.'}), 400
        if not media_url:
            return jsonify({'ok': False, 'error': 'Please upload an audio/video file or paste a media URL.'}), 400
        if not (media_url.startswith(('http://', 'https://', '/uploads/'))):
            return jsonify({'ok': False, 'error': 'Media URL must be a valid http(s) link or uploaded file.'}), 400

        embed_url = normalize_podcast_embed_url(media_url) if media_type == 'video' else ''
        if ep_id:
            ep = db.session.get(PodcastEpisode, ep_id)
            if not ep:
                return jsonify({'ok': False, 'error': 'Episode not found.'}), 404
        else:
            ep = PodcastEpisode(
                slug=PodcastEpisode.generate_unique_slug(title),
                created_by_id=current_user.id,
                published_at=datetime.now(timezone.utc),
            )
            db.session.add(ep)

        ep.title = title
        ep.subtitle = str(data.get('subtitle') or '').strip()[:500]
        ep.description = str(data.get('description') or '').strip()[:4000]
        ep.show_name = str(data.get('show_name') or '').strip()[:160] or (
            f"{current_app.config.get('SITE_NAME') or 'AlendtrendNews'} Originals"
        )
        ep.host_names = str(data.get('host_names') or '').strip()[:200] or current_user.name
        ep.media_type = media_type
        ep.media_url = media_url
        ep.embed_url = embed_url
        if data.get('storage_key') is not None:
            ep.storage_key = str(data.get('storage_key') or '').strip()[:400]
        if data.get('cover_image') is not None:
            ep.cover_image = str(data.get('cover_image') or '').strip()[:600]
        dur = _parse_duration(data.get('duration_seconds') or data.get('duration'))
        if dur > 0 or not ep_id:
            ep.duration_seconds = dur
        ep.season_number = _parse_int(data.get('season_number'))
        ep.episode_number = _parse_int(data.get('episode_number'))
        ep.category_id = _parse_int(data.get('category_id'))
        ep.article_id = _parse_int(data.get('article_id'))
        status = str(data.get('status') or 'published').strip().lower()
        ep.status = 'draft' if status == 'draft' else 'published'
        ep.is_featured = str(data.get('is_featured', '')).strip().lower() in ('1', 'true', 'yes', 'on')
        if ep.status == 'published' and not ep.published_at:
            ep.published_at = datetime.now(timezone.utc)

        db.session.commit()
        return jsonify({'ok': True, 'episode': ep.to_dict()})

    @admin_bp.route('/podcasts/episodes/<int:episode_id>/toggle', methods=['POST'])
    @login_required
    @admin_required
    def podcast_episode_toggle(episode_id):
        ensure_podcast_tables()
        ep = db.session.get(PodcastEpisode, episode_id)
        if not ep:
            return jsonify({'ok': False, 'error': 'Episode not found.'}), 404
        data = request.get_json(silent=True) or {}
        field = str(data.get('field') or 'status').strip().lower()
        if field == 'featured':
            ep.is_featured = not bool(ep.is_featured)
        else:
            ep.status = 'draft' if ep.status == 'published' else 'published'
            if ep.status == 'published' and not ep.published_at:
                ep.published_at = datetime.now(timezone.utc)
        db.session.commit()
        return jsonify({'ok': True, 'episode': ep.to_dict()})

    @admin_bp.route('/podcasts/episodes/<int:episode_id>/delete', methods=['POST'])
    @login_required
    @admin_required
    def podcast_episode_delete(episode_id):
        ensure_podcast_tables()
        ep = db.session.get(PodcastEpisode, episode_id)
        if not ep:
            return jsonify({'ok': False, 'error': 'Episode not found.'}), 404
        key = ep.storage_key
        db.session.delete(ep)
        db.session.commit()
        if key and is_cloudinary_configured() and not key.startswith('/uploads/'):
            delete_from_cloudinary(key)
        return jsonify({'ok': True, 'id': episode_id})

    @admin_bp.route('/podcasts/jingles/generate', methods=['POST'])
    @login_required
    @admin_required
    def audio_jingle_generate():
        """Generate a studio-mastered AI commercial jingle (voiceover + chime + music bed) and store it."""
        ensure_podcast_tables()
        data = request.get_json(silent=True) or {}
        sponsor_name = str(data.get('sponsor_name') or '').strip()[:140]
        brief = str(data.get('description') or data.get('brief') or '').strip()[:900]
        cta = str(data.get('cta') or '').strip()[:240]
        style = str(data.get('style_preset') or 'afrobeats_groove').strip().lower()
        voice_mode = str(data.get('voice_mode') or 'auto').strip().lower()
        duration_sec = _parse_int(data.get('duration_seconds'), 15) or 15
        music_bed = str(data.get('music_bed', '1')).strip().lower() in ('1', 'true', 'yes', 'on')
        custom_script = str(data.get('custom_script') or '').strip()[:1200]

        if not sponsor_name and not brief and not custom_script:
            return jsonify({'ok': False, 'error': 'Enter a sponsor name and jingle description (or custom script) first.'}), 400

        settings = SiteSetting.get_all()
        site_name = settings.get('site_name') or current_app.config.get('SITE_NAME') or 'AlendtrendNews'

        try:
            res = generate_ai_jingle_mp3(
                sponsor_name=sponsor_name or 'Our Sponsor',
                brief=brief,
                cta=cta,
                style=style,
                duration_seconds=duration_sec,
                music_bed=music_bed,
                custom_script=custom_script,
                site_name=site_name,
                voice_mode=voice_mode,
            )
            up = _store_media_bytes(
                res['mp3_bytes'],
                folder='alendtrend_podcasts/jingles',
                ext='mp3',
                resource_type='video',
                prefix=sponsor_name or 'ai-jingle',
            )
        except Exception as exc:
            return jsonify({'ok': False, 'error': f'AI jingle generation failed: {str(exc)[:160]}'}), 500

        return jsonify({
            'ok': True,
            'audio_url': up['url'],
            'storage_key': up['key'],
            'duration_seconds': res['duration_seconds'],
            'duration_label': format_media_duration(res['duration_seconds']),
            'script_text': res['script_text'],
            'lead_in_cue': res['lead_in_cue'],
            'return_cue': res['return_cue'],
            'style_preset': res['style_preset'],
        })

    @admin_bp.route('/podcasts/jingles/save', methods=['POST'])
    @login_required
    @admin_required
    def audio_jingle_save():
        ensure_podcast_tables()
        data = request.get_json(silent=True) or request.form
        j_id = _parse_int(data.get('jingle_id'))
        title = str(data.get('title') or '').strip()[:200]
        sponsor_name = str(data.get('sponsor_name') or '').strip()[:160]
        audio_url = str(data.get('audio_url') or '').strip()[:600]
        mode = str(data.get('mode') or 'upload').strip().lower()
        if mode not in ('upload', 'ai_generated'):
            mode = 'upload'

        if not title:
            title = f"{sponsor_name} Audio Spot" if sponsor_name else ''
        if not title:
            return jsonify({'ok': False, 'error': 'Jingle title or sponsor name is required.'}), 400
        if not audio_url or not audio_url.startswith(('http://', 'https://', '/uploads/')):
            return jsonify({'ok': False, 'error': 'Please upload or generate a jingle audio track first.'}), 400

        if j_id:
            j = db.session.get(AudioJingle, j_id)
            if not j:
                return jsonify({'ok': False, 'error': 'Jingle not found.'}), 404
        else:
            j = AudioJingle(created_by_id=current_user.id)
            db.session.add(j)

        j.title = title
        j.sponsor_name = sponsor_name or title
        j.mode = mode
        j.audio_url = audio_url
        if data.get('storage_key') is not None:
            j.storage_key = str(data.get('storage_key') or '').strip()[:400]
        try:
            j.duration_seconds = float(data.get('duration_seconds') or j.duration_seconds or 0.0)
        except (TypeError, ValueError):
            pass
        j.script_text = str(data.get('script_text') or '').strip()[:2500]
        j.prompt_brief = str(data.get('description') or data.get('prompt_brief') or '').strip()[:1500]
        style = str(data.get('style_preset') or 'afrobeats_groove').strip().lower()
        j.style_preset = style if style in JINGLE_STYLES else 'afrobeats_groove'
        j.music_bed = str(data.get('music_bed', '1')).strip().lower() in ('1', 'true', 'yes', 'on')
        j.lead_in_cue = str(data.get('lead_in_cue') or '').strip()[:320]
        j.return_cue = str(data.get('return_cue') or '').strip()[:320]
        placement = str(data.get('placement') or 'both').strip().lower()
        j.placement = placement if placement in ('both', 'roundup', 'article') else 'both'
        j.category_slug = str(data.get('category_slug') or '').strip().lower()[:80]
        j.priority = max(1, min(100, _parse_int(data.get('priority'), 10) or 10))
        j.is_active = str(data.get('is_active', '1')).strip().lower() in ('1', 'true', 'yes', 'on')
        j.updated_at = datetime.now(timezone.utc)

        db.session.commit()
        ttl_invalidate('active_audio_jingles')
        return jsonify({'ok': True, 'jingle': j.to_dict()})

    @admin_bp.route('/podcasts/jingles/<int:jingle_id>/toggle', methods=['POST'])
    @login_required
    @admin_required
    def audio_jingle_toggle(jingle_id):
        ensure_podcast_tables()
        j = db.session.get(AudioJingle, jingle_id)
        if not j:
            return jsonify({'ok': False, 'error': 'Jingle not found.'}), 404
        j.is_active = not bool(j.is_active)
        j.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        ttl_invalidate('active_audio_jingles')
        return jsonify({'ok': True, 'jingle': j.to_dict()})

    @admin_bp.route('/podcasts/jingles/<int:jingle_id>/delete', methods=['POST'])
    @login_required
    @admin_required
    def audio_jingle_delete(jingle_id):
        ensure_podcast_tables()
        j = db.session.get(AudioJingle, jingle_id)
        if not j:
            return jsonify({'ok': False, 'error': 'Jingle not found.'}), 404
        key = (j.storage_key or '').strip()
        if key and is_cloudinary_configured() and not key.startswith('/uploads/'):
            try:
                delete_media_from_cloudinary(key, resource_type='video')
            except Exception:
                pass
        db.session.delete(j)
        db.session.commit()
        ttl_invalidate('active_audio_jingles')
        return jsonify({'ok': True, 'id': jingle_id})
