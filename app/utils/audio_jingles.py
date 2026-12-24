"""
Broadcast Audio Jingle Studio & Mid-Roll Blender.
Supports TWO sponsor workflows for AI News Podcasts:
  1. Upload any MP3 / WAV / FLAC / OGG sponsor jingle (stored in cloud CDN) and seamlessly
     blend it into the middle of AI podcasts with natural host break/return transitions.
  2. AI Jingle Studio: generate a broadcast-ready sponsor jingle from brand details
     (NVIDIA copywriter + neural voices + synthesized stereo chime & studio music bed).
"""
from __future__ import annotations

import array
import asyncio
import hashlib
import json
import math
import os
import re
import urllib.request
from typing import Any

try:
    import audioop
except Exception:  # pragma: no cover
    audioop = None


_STUDIO_SR = 24000


JINGLE_STYLES = {
    'upbeat_radio': {
        'label': 'Upbeat Radio Spot',
        'description': 'Bright broadcast chime + energetic music bed + crisp commercial delivery.',
    },
    'host_read': {
        'label': 'Warm Host-Read Sponsor',
        'description': 'Personal, trustworthy studio host read over a gentle ambient pad.',
    },
    'executive': {
        'label': 'Executive Prestige',
        'description': 'Refined, authoritative financial/corporate tone with warm deep chords.',
    },
    'two_host_banter': {
        'label': 'Two-Host Studio Banter',
        'description': 'Natural back-and-forth sponsor shout-out between Maya & Andrew.',
    },
}


def _story_seed_int(seed: str) -> int:
    return int(hashlib.sha1((seed or 'jingle').encode('utf-8')).hexdigest()[:8], 16)


def _fade_stereo_pcm(pcm_bytes: bytes, fade_in_ms: int = 55, fade_out_ms: int = 90) -> bytes:
    """Apply smooth linear stereo fade-in/fade-out on 24kHz 16-bit interleaved stereo PCM."""
    if not pcm_bytes or len(pcm_bytes) < 64:
        return pcm_bytes
    usable = len(pcm_bytes) - (len(pcm_bytes) % 4)
    samples = array.array('h')
    samples.frombytes(pcm_bytes[:usable])
    n_frames = len(samples) // 2
    in_f = min(n_frames // 3, int(_STUDIO_SR * fade_in_ms / 1000))
    out_f = min(n_frames // 3, int(_STUDIO_SR * fade_out_ms / 1000))
    for i in range(in_f):
        g = i / float(max(1, in_f))
        samples[2 * i] = int(samples[2 * i] * g)
        samples[2 * i + 1] = int(samples[2 * i + 1] * g)
    for i in range(out_f):
        idx = n_frames - 1 - i
        g = i / float(max(1, out_f))
        samples[2 * idx] = int(samples[2 * idx] * g)
        samples[2 * idx + 1] = int(samples[2 * idx + 1] * g)
    return samples.tobytes()


def synthesize_broadcast_chime_pcm(ascending: bool = True) -> bytes:
    """
    Synthesize a sleek, warm broadcast radio transition sting (pure Python, 24kHz 16-bit stereo PCM).
    ascending=True -> Break-in chime (~0.48s)
    ascending=False -> Welcome-back resolve chime (~0.38s)
    """
    if ascending:
        notes = [(523.25, 0.00, 0.24), (659.25, 0.08, 0.26), (783.99, 0.16, 0.28), (1046.50, 0.23, 0.24)]
        total_sec = 0.48
    else:
        notes = [(783.99, 0.00, 0.20), (659.25, 0.07, 0.22), (523.25, 0.14, 0.24)]
        total_sec = 0.38

    n_frames = int(_STUDIO_SR * total_sec)
    buf = array.array('h', [0] * (n_frames * 2))
    two_pi = 2.0 * math.pi

    for n_idx, (freq, start_s, dur_s) in enumerate(notes):
        s_start = int(start_s * _STUDIO_SR)
        s_len = int(dur_s * _STUDIO_SR)
        pan = 0.36 + 0.28 * (n_idx / max(1, len(notes) - 1))
        lg = math.sqrt(1.0 - pan)
        rg = math.sqrt(pan)
        for i in range(s_len):
            pos = s_start + i
            if pos >= n_frames:
                break
            t = i / float(_STUDIO_SR)
            attack = min(1.0, t / 0.012)
            env = attack * math.exp(-t * 9.5)
            val = (0.78 * math.sin(two_pi * freq * t) + 0.22 * math.sin(two_pi * freq * 2.0 * t)) * env * 2900.0
            l_val = max(-32000, min(32000, buf[2 * pos] + int(val * lg)))
            r_val = max(-32000, min(32000, buf[2 * pos + 1] + int(val * rg)))
            buf[2 * pos] = l_val
            buf[2 * pos + 1] = r_val

    return _fade_stereo_pcm(buf.tobytes(), fade_in_ms=10, fade_out_ms=65)


def synthesize_music_bed_pcm(duration_sec: float, style: str = 'upbeat_radio') -> bytes:
    """
    Synthesize a warm, clean 24kHz stereo broadcast chord bed ducked gently under sponsor voiceover.
    """
    dur = max(1.5, min(float(duration_sec or 12.0), 48.0))
    n_frames = int(_STUDIO_SR * dur)
    buf = array.array('h', [0] * (n_frames * 2))
    two_pi = 2.0 * math.pi

    if style == 'executive':
        chords = [(130.81, 196.00, 293.66), (110.00, 164.81, 246.94)]
        amp = 920.0
        pulse_hz = 1.25
        chord_len = 3.2
    elif style == 'host_read':
        chords = [(146.83, 220.00, 293.66), (130.81, 196.00, 261.63)]
        amp = 780.0
        pulse_hz = 1.0
        chord_len = 3.5
    elif style == 'two_host_banter':
        chords = [(196.00, 246.94, 293.66), (164.81, 246.94, 329.63), (130.81, 196.00, 261.63), (146.83, 220.00, 293.66)]
        amp = 1050.0
        pulse_hz = 2.0
        chord_len = 2.4
    else:
        chords = [(196.00, 246.94, 293.66), (130.81, 196.00, 261.63), (146.83, 220.00, 293.66), (196.00, 246.94, 392.00)]
        amp = 1150.0
        pulse_hz = 2.2
        chord_len = 2.2

    for i in range(n_frames):
        t = i / float(_STUDIO_SR)
        c_idx = int(t / chord_len) % len(chords)
        local_t = t % chord_len
        c_env = min(1.0, local_t / 0.14) * min(1.0, (chord_len - local_t) / 0.14)
        pulse = 0.72 + 0.28 * math.sin(two_pi * pulse_hz * t)
        f1, f2, f3 = chords[c_idx]
        w_l = (0.48 * math.sin(two_pi * f1 * t) + 0.34 * math.sin(two_pi * f2 * t) + 0.18 * math.sin(two_pi * f3 * t))
        w_r = (0.48 * math.sin(two_pi * f1 * t + 0.15) + 0.30 * math.sin(two_pi * f2 * t + 0.35) + 0.22 * math.sin(two_pi * f3 * t + 0.25))
        scale = amp * c_env * pulse
        buf[2 * i] = max(-32000, min(32000, int(w_l * scale)))
        buf[2 * i + 1] = max(-32000, min(32000, int(w_r * scale)))

    return _fade_stereo_pcm(buf.tobytes(), fade_in_ms=260, fade_out_ms=420)


def decode_audio_to_studio_pcm(raw_bytes: bytes, max_seconds: float = 45.0, target_rms: float = 4400.0) -> tuple[bytes, float]:
    """
    Decode any uploaded MP3 / WAV / FLAC / OGG audio bytes to 24kHz 16-bit stereo PCM,
    auto-level RMS loudness to match studio hosts, cap at `max_seconds`, and smooth edges.
    """
    if not raw_bytes or len(raw_bytes) < 256:
        return b'', 0.0
    try:
        import miniaudio
        decoded = miniaudio.decode(
            raw_bytes,
            output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=2,
            sample_rate=_STUDIO_SR,
        )
        pcm = decoded.samples.tobytes()
    except Exception:
        return b'', 0.0

    max_bytes = int(_STUDIO_SR * 4 * max(2.0, float(max_seconds)))
    if len(pcm) > max_bytes:
        pcm = pcm[:max_bytes - (max_bytes % 4)]
    if len(pcm) < 400:
        return b'', 0.0

    if audioop is not None:
        try:
            rms = audioop.rms(pcm, 2)
            if rms > 80:
                gain = max(0.35, min(2.35, target_rms / float(rms)))
                if abs(gain - 1.0) > 0.06:
                    pcm = audioop.mul(pcm, 2, gain)
        except Exception:
            pass

    pcm = _fade_stereo_pcm(pcm, fade_in_ms=65, fade_out_ms=110)
    dur = round(len(pcm) / float(_STUDIO_SR * 4), 2)
    return pcm, dur


def probe_audio_duration_seconds(raw_bytes: bytes) -> float:
    """Measure exact duration in seconds of an uploaded MP3/WAV/FLAC/OGG file."""
    if not raw_bytes or len(raw_bytes) < 256:
        return 0.0
    try:
        import miniaudio
        info = miniaudio.get_file_info(raw_bytes) if hasattr(miniaudio, 'get_file_info') else None
        if info and getattr(info, 'duration', 0) > 0:
            return round(float(info.duration), 2)
    except Exception:
        pass
    try:
        import miniaudio
        dec = miniaudio.decode(raw_bytes, nchannels=1, sample_rate=8000)
        return round(len(dec.samples) / 8000.0, 2)
    except Exception:
        return round(max(1.0, len(raw_bytes) / 16000.0), 1)


def _extract_json_obj(raw: str) -> dict | None:
    text = (raw or '').strip()
    if not text:
        return None
    text = re.sub(r'^```(?:json)?\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\s*```$', '', text)
    m = re.search(r'\{[\s\S]*\}', text)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def generate_ai_jingle_script(
    sponsor_name: str,
    brief: str,
    cta: str = '',
    style: str = 'upbeat_radio',
    duration_seconds: int = 15,
    site_name: str = 'Newsroom',
) -> dict[str, Any]:
    """
    Use NVIDIA NIM LLM (with instant deterministic fallback) to craft a crisp radio jingle script
    plus matching natural AI presenter break-in & welcome-back cues.
    """
    sponsor = (sponsor_name or 'Our Sponsor').strip()[:120]
    details = (brief or '').strip()[:600]
    cta_clean = (cta or '').strip()[:220]
    style_key = style if style in JINGLE_STYLES else 'upbeat_radio'
    target_sec = max(8, min(30, int(duration_seconds or 15)))
    target_words = max(20, min(78, int(round(target_sec * 2.55))))

    from app.models.setting import SiteSetting
    from app.utils.ai_newsroom import NVIDIA_BASE_URL, NVIDIA_RECOMMENDED_MODELS, _model_extra_kwargs, get_nvidia_api_key

    api_key = ''
    try:
        api_key = get_nvidia_api_key(SiteSetting.get_all())
    except Exception:
        api_key = (os.getenv('NVIDIA_API_KEY') or '').strip()

    is_two_host = style_key == 'two_host_banter'
    style_desc = JINGLE_STYLES[style_key]['description']

    sys_prompt = (
        f"You are an award-winning broadcast radio commercial writer for {site_name} podcasts.\n"
        f"STYLE: {JINGLE_STYLES[style_key]['label']} — {style_desc}\n"
        f"TARGET LENGTH: ~{target_sec} seconds (~{target_words} words total — tight, punchy, memorable).\n"
        "RULES:\n"
        "1. Write purely spoken copy — zero markdown, zero [music]/[chime] stage directions, zero hashtags.\n"
        "2. Sound like a top-tier BBC/NPR/FM commercial spot: clear hook, key benefit, crystal-clear call to action.\n"
        "3. Also write two short natural transition cues for the podcast hosts:\n"
        "   - lead_in_cue: 1 short natural sentence (8–16 words) where the podcast host smoothly hands off to the break (e.g. 'Let's take a quick break to hear from <Sponsor>, and we'll be right back.').\n"
        "   - return_cue: 1 short warm sentence (6–13 words) welcoming listeners back to the news story.\n"
        + (
            "4. Because style is Two-Host Studio Banter, return 'turns' with 3–4 snappy alternating turns between speaker 'A' (Maya) and 'B' (Andrew).\n"
            'Return ONLY valid JSON: {"turns":[{"speaker":"A","text":"..."},{"speaker":"B","text":"..."}],"lead_in_cue":"...","return_cue":"..."}'
            if is_two_host
            else 'Return ONLY valid JSON: {"script":"...","lead_in_cue":"...","return_cue":"..."}'
        )
    )
    usr_prompt = (
        f"SPONSOR / BRAND: {sponsor}\n"
        f"OFFER / KEY MESSAGE: {details or sponsor}\n"
        f"CALL TO ACTION: {cta_clean or 'Visit today to learn more.'}\n"
        f"TARGET DURATION: {target_sec} seconds"
    )

    if api_key:
        for model_id in NVIDIA_RECOMMENDED_MODELS[:2]:
            try:
                body = {
                    'model': model_id,
                    'messages': [
                        {'role': 'system', 'content': sys_prompt},
                        {'role': 'user', 'content': usr_prompt},
                    ],
                    'temperature': 0.72,
                    'max_tokens': 380,
                    **_model_extra_kwargs(model_id),
                }
                req = urllib.request.Request(
                    f'{NVIDIA_BASE_URL}/chat/completions',
                    data=json.dumps(body).encode('utf-8'),
                    headers={
                        'Authorization': f'Bearer {api_key}',
                        'Content-Type': 'application/json',
                        'Accept': 'application/json',
                    },
                    method='POST',
                )
                with urllib.request.urlopen(req, timeout=14) as resp:
                    payload = json.loads(resp.read().decode('utf-8', 'ignore'))
                raw_txt = ((payload.get('choices') or [{}])[0].get('message') or {}).get('content') or ''
                parsed = _extract_json_obj(raw_txt)
                if parsed:
                    lead_in = str(parsed.get('lead_in_cue') or '').strip()[:280]
                    ret_cue = str(parsed.get('return_cue') or '').strip()[:280]
                    if is_two_host and isinstance(parsed.get('turns'), list) and parsed['turns']:
                        turns = [
                            {'speaker': 'B' if str(t.get('speaker')).upper() == 'B' else 'A', 'text': str(t.get('text') or '').strip()}
                            for t in parsed['turns']
                            if str(t.get('text') or '').strip()
                        ]
                        if turns:
                            joined = ' '.join(t['text'] for t in turns)
                            return {
                                'turns': turns,
                                'script_text': joined,
                                'lead_in_cue': lead_in or f"Hold that thought — let's take a quick break to hear from {sponsor}.",
                                'return_cue': ret_cue or f"Welcome back to {site_name} — picking right back up with the story.",
                            }
                    script = str(parsed.get('script') or '').strip()
                    if script and len(script.split()) >= 8:
                        spk = 'B' if style_key == 'executive' else 'A'
                        return {
                            'turns': [{'speaker': spk, 'text': script}],
                            'script_text': script,
                            'lead_in_cue': lead_in or f"Let's take a quick break to hear from {sponsor} — we'll be right back.",
                            'return_cue': ret_cue or f"Welcome back to {site_name} — let's jump right back in.",
                        }
            except Exception:
                continue

    body_line = details if details else f"{sponsor} brings trusted quality and standout service made for you."
    cta_line = cta_clean if cta_clean else f"Check out {sponsor} today."
    if is_two_host:
        turns = [
            {'speaker': 'A', 'text': f"This episode is brought to you by {sponsor}. {body_line}"},
            {'speaker': 'B', 'text': f"Seriously worth checking out — {cta_line}"},
        ]
        script_text = ' '.join(t['text'] for t in turns)
    else:
        script_text = f"This broadcast is brought to you by {sponsor}. {body_line} {cta_line}"
        spk = 'B' if style_key == 'executive' else 'A'
        turns = [{'speaker': spk, 'text': script_text}]

    return {
        'turns': turns,
        'script_text': script_text,
        'lead_in_cue': f"Let's take a quick break to hear from {sponsor}, and we'll be right back.",
        'return_cue': f"Welcome back to {site_name} — let's pick up right where we left off.",
    }


def generate_ai_jingle_mp3(
    sponsor_name: str,
    brief: str,
    cta: str = '',
    style: str = 'upbeat_radio',
    duration_seconds: int = 15,
    music_bed: bool = True,
    custom_script: str = '',
    site_name: str = 'Newsroom',
) -> dict[str, Any]:
    """
    Generate a full studio-mastered stereo MP3 sponsor jingle from brand details or edited script:
    Voiceover (Edge Neural HD) + Optional Broadcast Chime & Harmonic Studio Music Bed + LAME stereo encode.
    """
    from app.utils.audio_narrator import _synth_one_turn, select_podcast_duo

    style_key = style if style in JINGLE_STYLES else 'upbeat_radio'
    duo = select_podcast_duo()

    if (custom_script or '').strip():
        script_text = custom_script.strip()
        spk = 'B' if style_key == 'executive' else 'A'
        turns = [{'speaker': spk, 'text': script_text}]
        lead_in = f"Let's take a quick break to hear from {sponsor_name or 'our sponsor'}, and we'll be right back."
        ret_cue = f"Welcome back to {site_name} — let's pick up right where we left off."
    else:
        gen = generate_ai_jingle_script(
            sponsor_name=sponsor_name,
            brief=brief,
            cta=cta,
            style=style_key,
            duration_seconds=duration_seconds,
            site_name=site_name,
        )
        turns = gen['turns']
        script_text = gen['script_text']
        lead_in = gen['lead_in_cue']
        ret_cue = gen['return_cue']

    async def _synth_all():
        out = []
        for t in turns:
            is_b = t.get('speaker') == 'B'
            voice = duo['B']['voice'] if is_b else duo['A']['voice']
            if style_key == 'upbeat_radio' and not is_b:
                rate, pitch = '+3%', '+2Hz'
            elif style_key == 'executive':
                rate, pitch = '+0%', '-1Hz'
            else:
                rate, pitch = '+0%', '+0Hz'
            raw, _ = await _synth_one_turn(t['text'], voice, rate=rate, pitch=pitch, fast_hedge=True)
            out.append(raw)
        return out

    try:
        chunks = asyncio.run(_synth_all())
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            chunks = loop.run_until_complete(_synth_all())
        finally:
            loop.close()

    voice_pcm = bytearray()
    for idx, ch in enumerate(chunks):
        seg_pcm, _ = decode_audio_to_studio_pcm(ch, max_seconds=38.0, target_rms=4600.0)
        if seg_pcm:
            if idx > 0:
                voice_pcm.extend(bytes(int(_STUDIO_SR * 0.10) * 4))
            voice_pcm.extend(seg_pcm)

    if not voice_pcm:
        raw_mp3 = b''.join(chunks)
        dur = round(max(3.0, len(raw_mp3) / 6000.0), 1)
        return {
            'ok': True,
            'mp3_bytes': raw_mp3,
            'duration_seconds': dur,
            'script_text': script_text,
            'lead_in_cue': lead_in,
            'return_cue': ret_cue,
            'style_preset': style_key,
        }

    voice_bytes = bytes(voice_pcm)
    if music_bed and audioop is not None:
        intro_pad = bytes(int(_STUDIO_SR * 0.34) * 4)
        outro_pad = bytes(int(_STUDIO_SR * 0.42) * 4)
        padded_voice = intro_pad + voice_bytes + outro_pad
        total_sec = len(padded_voice) / float(_STUDIO_SR * 4)
        bed = synthesize_music_bed_pcm(total_sec, style=style_key)
        bed = bed[:len(padded_voice)]
        if len(bed) < len(padded_voice):
            bed += bytes(len(padded_voice) - len(bed))
        mixed = audioop.add(padded_voice, bed, 2)
        chime_in = synthesize_broadcast_chime_pcm(ascending=True)
        chime_out = synthesize_broadcast_chime_pcm(ascending=False)
        c_in = chime_in[:len(mixed)]
        if len(c_in) < len(mixed):
            c_in += bytes(len(mixed) - len(c_in))
        mixed = audioop.add(mixed, c_in, 2)
        if len(mixed) > len(chime_out):
            tail_pad = bytes(len(mixed) - len(chime_out)) + chime_out
            mixed = audioop.add(mixed, tail_pad, 2)
        master_pcm = _fade_stereo_pcm(mixed, fade_in_ms=35, fade_out_ms=140)
    else:
        master_pcm = _fade_stereo_pcm(voice_bytes, fade_in_ms=35, fade_out_ms=90)

    try:
        import lameenc
        enc = lameenc.Encoder()
        enc.set_bit_rate(64)
        enc.set_in_sample_rate(_STUDIO_SR)
        enc.set_channels(2)
        enc.set_quality(7)
        mp3_bytes = bytes(enc.encode(master_pcm) + enc.flush())
        dur = round(len(master_pcm) / float(_STUDIO_SR * 4), 2)
    except Exception:
        mp3_bytes = b''.join(chunks)
        dur = round(max(3.0, len(mp3_bytes) / 6000.0), 1)

    return {
        'ok': True,
        'mp3_bytes': mp3_bytes,
        'duration_seconds': dur,
        'script_text': script_text,
        'lead_in_cue': lead_in,
        'return_cue': ret_cue,
        'style_preset': style_key,
    }


def pick_midroll_jingle(placement: str = 'article', category_slug: str = '', seed_key: str = ''):
    """
    Pick an eligible active AudioJingle for this podcast placement & desk (fast 20s TTL cache).
    Returns a thread-safe dict snapshot or None when no active jingle applies.
    """
    try:
        from app.models.setting import SiteSetting
        if SiteSetting.get_all().get('enable_audio_jingles', '1') != '1':
            return None
    except Exception:
        pass

    from app.utils.ttl_cache import ttl_get_or_set

    def _load_active_jingles():
        try:
            from app.models.podcast import AudioJingle
            rows = (
                AudioJingle.query
                .filter_by(is_active=True)
                .order_by(AudioJingle.priority.desc(), AudioJingle.id.desc())
                .all()
            )
            out = []
            for r in rows:
                out.append({
                    'id': r.id,
                    'title': r.title,
                    'sponsor_name': r.sponsor_name or r.title,
                    'audio_url': (r.audio_url or '').strip(),
                    'placement': (r.placement or 'both').strip().lower(),
                    'category_slug': (r.category_slug or '').strip().lower(),
                    'priority': int(r.priority or 10),
                    'lead_in_cue': (r.lead_in_cue or '').strip(),
                    'return_cue': (r.return_cue or '').strip(),
                    'sig': r.cache_signature(),
                    'starts_at': r.starts_at,
                    'ends_at': r.ends_at,
                })
            return out
        except Exception:
            return []

    jingles = ttl_get_or_set('active_audio_jingles', 20.0, _load_active_jingles)
    if not jingles:
        return None

    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    req_p = (placement or 'article').strip().lower()
    req_cat = (category_slug or '').strip().lower()

    exact_cat = []
    general = []
    for j in jingles:
        if not j['audio_url']:
            continue
        if j['starts_at']:
            st = j['starts_at'] if j['starts_at'].tzinfo else j['starts_at'].replace(tzinfo=timezone.utc)
            if now < st:
                continue
        if j['ends_at']:
            en = j['ends_at'] if j['ends_at'].tzinfo else j['ends_at'].replace(tzinfo=timezone.utc)
            if now > en:
                continue
        jp = j['placement']
        if jp != 'both' and jp != req_p:
            continue
        jc = j['category_slug']
        if jc:
            if req_cat and jc == req_cat:
                exact_cat.append(j)
        else:
            general.append(j)

    pool = exact_cat or general
    if not pool:
        return None

    top_prio = max(j['priority'] for j in pool)
    top_tier = [j for j in pool if j['priority'] >= top_prio - 2]
    idx = _story_seed_int(seed_key or req_cat or req_p) % len(top_tier)
    return top_tier[idx]


def fetch_jingle_pcm_cached(jingle: dict[str, Any] | None) -> bytes:
    """Download & decode a sponsor jingle to studio stereo PCM (cached in RAM for 15 minutes)."""
    if not jingle or not jingle.get('audio_url'):
        return b''
    from app.utils.ttl_cache import ttl_get, ttl_set

    sig = jingle.get('sig') or jingle['audio_url']
    ckey = f'jingle_pcm:{sig}'
    cached = ttl_get(ckey)
    if cached is not None:
        return cached

    url = jingle['audio_url'].strip()
    raw = b''
    try:
        if url.startswith('/uploads/'):
            from flask import current_app
            rel = url[len('/uploads/'):].lstrip('/')
            local_path = os.path.join(current_app.config.get('UPLOAD_FOLDER', 'uploads'), rel)
            if os.path.isfile(local_path):
                with open(local_path, 'rb') as fh:
                    raw = fh.read()
        elif url.startswith(('http://', 'https://')):
            req = urllib.request.Request(url, headers={'User-Agent': 'BroadcastAudioStudio/1.0'})
            with urllib.request.urlopen(req, timeout=8) as resp:
                raw = resp.read(12 * 1024 * 1024)
    except Exception:
        raw = b''

    pcm, _ = decode_audio_to_studio_pcm(raw, max_seconds=45.0, target_rms=4400.0) if raw else (b'', 0.0)
    ttl_set(ckey, pcm, 900.0 if pcm else 45.0)
    return pcm


def build_midroll_break_turns(
    jingle: dict[str, Any],
    duo: dict[str, Any],
    site_name: str,
    break_speaker: str,
    seed_key: str = '',
) -> tuple[dict[str, str], dict[str, str]]:
    """
    Craft natural presenter lead-in ("Let's take a quick break...") and return ("Welcome back...") turns
    that blend seamlessly around the mid-roll audio jingle.
    """
    return_speaker = 'B' if break_speaker == 'A' else 'A'
    sponsor = (jingle.get('sponsor_name') or '').strip()
    custom_in = (jingle.get('lead_in_cue') or '').strip()
    custom_out = (jingle.get('return_cue') or '').strip()
    seed = _story_seed_int(f"brk:{jingle.get('id', 0)}:{seed_key}")

    if custom_in:
        lead_text = custom_in
    elif sponsor:
        opts_in = [
            f"Hold that thought for just a second — let's take a quick break to hear from {sponsor}, and we'll be right back.",
            f"Before we get into what happens next, let's pause for a quick word from {sponsor}. Don't go anywhere.",
            f"We're going to take a quick breather right here for a message from {sponsor}, then jump straight back in.",
        ]
        lead_text = opts_in[seed % len(opts_in)]
    else:
        opts_in = [
            "Hold that thought for just a second — let's take a quick commercial break, and we'll be right back.",
            "Before we get into the next angle, let's take a short break — stay right with us.",
        ]
        lead_text = opts_in[seed % len(opts_in)]

    if custom_out:
        ret_text = custom_out
    else:
        opts_out = [
            f"Welcome back to {site_name} — picking up right where we left off.",
            "Alright, we're back — and here's the part that really matters next.",
            f"Thanks for sticking with us on {site_name}. Let's get right back into the story.",
        ]
        ret_text = opts_out[seed % len(opts_out)]

    return (
        {'speaker': break_speaker, 'text': lead_text, '_jingle_lead_in': True},
        {'speaker': return_speaker, 'text': ret_text, '_jingle_return': True},
    )


def record_jingle_play(jingle_id: int | None) -> None:
    """Safely increment AudioJingle play_count in DB."""
    if not jingle_id:
        return
    try:
        from app.extensions import db
        from app.models.podcast import AudioJingle
        AudioJingle.query.filter_by(id=int(jingle_id)).update(
            {AudioJingle.play_count: AudioJingle.play_count + 1},
            synchronize_session=False,
        )
        db.session.commit()
    except Exception:
        try:
            from app.extensions import db
            db.session.rollback()
        except Exception:
            pass
