"""
Broadcast Audio Jingle Studio & Mid-Roll Blender.
Supports TWO sponsor workflows for AI News Podcasts:
  1. Upload any MP3 / WAV / FLAC / OGG sponsor jingle (stored in cloud CDN) and seamlessly
     blend it into the middle of AI podcasts with natural host break/return transitions.
  2. AI Jingle Studio: generate a broadcast-ready 44.1kHz stereo commercial jingle from brand
     details & creative description (NVIDIA copywriter + neural voices + multi-layer musical
     groove with intro hook, sidechain ducking, percussion, chimes, and outro sting).

Zero Python 3.13 `audioop` breakage: ships with a built-in `pcm_ops` engine that uses C
`audioop` / `audioop-lts` when installed and transparently falls back to pure-Python int16
array math so stereo mastering & jingle blending work on Python 3.10–3.14+.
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
import warnings
from typing import Any

with warnings.catch_warnings():
    warnings.simplefilter('ignore', DeprecationWarning)
    try:
        import audioop as _c_audioop
    except Exception:  # pragma: no cover
        _c_audioop = None


class _PurePcmOps:
    """Drop-in 16-bit signed PCM subset of stdlib `audioop` for Python 3.13+ compatibility."""

    @staticmethod
    def _arr(data: bytes) -> array.array:
        usable = len(data) - (len(data) % 2)
        a = array.array('h')
        if usable > 0:
            a.frombytes(data[:usable])
        return a

    @classmethod
    def rms(cls, data: bytes, width: int = 2) -> int:
        a = cls._arr(data)
        if not a:
            return 0
        # Stride by 2 on very long buffers for speed while keeping <0.5% accuracy
        step = 2 if len(a) > 48000 else 1
        acc = 0
        count = 0
        for s in a[::step]:
            acc += s * s
            count += 1
        return int(math.sqrt(acc / max(1, count)))

    @classmethod
    def max(cls, data: bytes, width: int = 2) -> int:
        a = cls._arr(data)
        if not a:
            return 0
        hi = max(a)
        lo = min(a)
        return max(abs(hi), abs(lo))

    @classmethod
    def mul(cls, data: bytes, width: int, factor: float) -> bytes:
        a = cls._arr(data)
        if not a:
            return b''
        f = float(factor)
        out = array.array('h', (max(-32768, min(32767, int(s * f))) for s in a))
        return out.tobytes()

    @classmethod
    def add(cls, frag1: bytes, frag2: bytes, width: int = 2) -> bytes:
        n = min(len(frag1), len(frag2))
        n -= n % 2
        if n <= 0:
            return b''
        a = array.array('h')
        b = array.array('h')
        a.frombytes(frag1[:n])
        b.frombytes(frag2[:n])
        out = array.array('h', (max(-32768, min(32767, x + y)) for x, y in zip(a, b)))
        return out.tobytes()

    @classmethod
    def tostereo(cls, mono: bytes, width: int, lfactor: float, rfactor: float) -> bytes:
        a = cls._arr(mono)
        if not a:
            return b''
        lf = float(lfactor)
        rf = float(rfactor)
        out = array.array('h')
        out.frombytes(bytes(len(a) * 4))
        idx = 0
        for s in a:
            lv = int(s * lf)
            rv = int(s * rf)
            out[idx] = -32768 if lv < -32768 else (32767 if lv > 32767 else lv)
            out[idx + 1] = -32768 if rv < -32768 else (32767 if rv > 32767 else rv)
            idx += 2
        return out.tobytes()


pcm_ops = _c_audioop if _c_audioop is not None else _PurePcmOps

_STUDIO_SR = 24000   # Podcast stereo mastering sample rate (matches Edge Neural voices)
_JINGLE_SR = 44100   # Standalone commercial jingle MP3 sample rate (universal 44.1kHz MPEG-1 stereo)


JINGLE_STYLES = {
    'afrobeats_groove': {
        'label': 'Afrobeats Radio Groove',
        'description': 'Catchy syncopated marimba & percussion groove + bright radio chime + high-energy commercial delivery.',
    },
    'upbeat_radio': {
        'label': 'Upbeat FM Radio Pop',
        'description': 'Bright FM chord stabs + sparkly melody hook + crisp energetic commercial voiceover.',
    },
    'two_host_banter': {
        'label': 'Two-Host Studio Banter',
        'description': 'Natural back-and-forth sponsor shout-out between Maya & Andrew over a bouncy studio beat.',
    },
    'host_read': {
        'label': 'Warm Studio Acoustic',
        'description': 'Personal, trustworthy studio host read over a gentle plucked acoustic-style chord bed.',
    },
    'executive': {
        'label': 'Executive Prestige',
        'description': 'Refined, authoritative financial/corporate tone with warm deep bass and bright broadcast chimes.',
    },
}

JINGLE_VOICES = {
    'auto': 'Auto (Matches Style)',
    'duo': 'Maya & Andrew Duo',
    'maya': 'Maya HD (Female)',
    'andrew': 'Andrew HD (Male)',
}


def _story_seed_int(seed: str) -> int:
    return int(hashlib.sha1((seed or 'jingle').encode('utf-8')).hexdigest()[:8], 16)


def _fade_stereo_pcm(
    pcm_bytes: bytes,
    fade_in_ms: int = 45,
    fade_out_ms: int = 110,
    sample_rate: int = _STUDIO_SR,
) -> bytes:
    """Apply smooth linear stereo fade-in/fade-out on 16-bit interleaved stereo PCM."""
    if not pcm_bytes or len(pcm_bytes) < 64:
        return pcm_bytes
    usable = len(pcm_bytes) - (len(pcm_bytes) % 4)
    samples = array.array('h')
    samples.frombytes(pcm_bytes[:usable])
    n_frames = len(samples) // 2
    in_f = min(n_frames // 3, int(sample_rate * fade_in_ms / 1000))
    out_f = min(n_frames // 3, int(sample_rate * fade_out_ms / 1000))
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


def synthesize_broadcast_chime_pcm(ascending: bool = True, sample_rate: int = _STUDIO_SR) -> bytes:
    """
    Synthesize a bright, unmistakable BBC/FM-style broadcast transition chime (16-bit stereo PCM).
    Phone-speaker optimized harmonic bells (523–1568 Hz) with warm stereo shimmer.
    """
    if ascending:
        notes = [
            (523.25, 0.00, 0.28),   # C5
            (659.25, 0.08, 0.28),   # E5
            (783.99, 0.16, 0.30),   # G5
            (1046.50, 0.24, 0.34),  # C6
            (1318.51, 0.31, 0.28),  # E6 sparkle
        ]
        total_sec = 0.60
    else:
        notes = [
            (1046.50, 0.00, 0.22),  # C6
            (783.99, 0.08, 0.24),   # G5
            (659.25, 0.16, 0.26),   # E5
            (523.25, 0.23, 0.28),   # C5 warm resolve
        ]
        total_sec = 0.52

    n_frames = int(sample_rate * total_sec)
    buf = array.array('h')
    buf.frombytes(bytes(n_frames * 4))
    two_pi = 2.0 * math.pi

    for n_idx, (freq, start_s, dur_s) in enumerate(notes):
        s_start = int(start_s * sample_rate)
        s_len = int(dur_s * sample_rate)
        pan = 0.30 + 0.40 * (n_idx / max(1, len(notes) - 1))
        lg = math.sqrt(1.0 - pan)
        rg = math.sqrt(pan)
        for i in range(s_len):
            pos = s_start + i
            if pos >= n_frames:
                break
            t = i / float(sample_rate)
            attack = min(1.0, t / 0.008)
            env = attack * math.exp(-t * 7.8)
            # Rich Rhodes/marimba-bell harmonics (crystal clear on phones & earbuds)
            val = (
                0.62 * math.sin(two_pi * freq * t)
                + 0.26 * math.sin(two_pi * freq * 2.0 * t)
                + 0.12 * math.sin(two_pi * freq * 3.0 * t)
            ) * env * 4900.0
            l_val = max(-32000, min(32000, buf[2 * pos] + int(val * lg)))
            r_val = max(-32000, min(32000, buf[2 * pos + 1] + int(val * rg)))
            buf[2 * pos] = l_val
            buf[2 * pos + 1] = r_val

    return _fade_stereo_pcm(buf.tobytes(), fade_in_ms=8, fade_out_ms=70, sample_rate=sample_rate)


def _render_musical_bar_loop(style: str, sample_rate: int) -> tuple[array.array, float]:
    """
    Render a rich, crisp, phone-speaker-audible 2-bar stereo broadcast commercial music loop
    (chords + catchy plucked melody + punchy percussion groove) for tiling across any jingle length.
    """
    two_pi = 2.0 * math.pi

    if style == 'afrobeats_groove':
        bpm = 112.0
        # Bright F-major / D-minor Afrobeats radio progression (octave 4–5 for phone clarity)
        chords = [
            (349.23, 440.00, 523.25),  # F4-A4-C5
            (293.66, 349.23, 440.00),  # D4-F4-A4
            (392.00, 493.88, 587.33),  # G4-B4-D5
            (261.63, 329.63, 392.00),  # C4-E4-G4
        ]
        # 16th-note catchy marimba/log-drum hook over 2 bars (32 steps)
        melody = [
            (0, 698.46, 0.22), (3, 880.00, 0.20), (6, 783.99, 0.22), (10, 698.46, 0.20), (12, 587.33, 0.24),
            (16, 783.99, 0.22), (19, 880.00, 0.20), (22, 1046.50, 0.24), (26, 880.00, 0.20), (28, 783.99, 0.26),
        ]
        kicks = [0, 6, 10, 16, 22, 26]         # Classic Afrobeats bounce
        snaps = [4, 12, 20, 28]                # Crisp rim/clap groove
        hats = list(range(0, 32, 2))           # Steady shaker pulse
        chord_steps = [0, 8, 16, 24]
        bass_notes = [(0, 174.61), (8, 146.83), (16, 196.00), (24, 130.81)]
        base_gain = 1.05
    elif style == 'executive':
        bpm = 90.0
        chords = [
            (261.63, 329.63, 392.00),  # C major
            (220.00, 261.63, 329.63),  # A minor
            (293.66, 349.23, 440.00),  # D minor
            (246.94, 293.66, 392.00),  # G/B
        ]
        melody = [
            (0, 523.25, 0.36), (4, 659.25, 0.32), (8, 783.99, 0.36), (12, 659.25, 0.30),
            (16, 587.33, 0.36), (20, 698.46, 0.32), (24, 783.99, 0.40), (28, 1046.50, 0.36),
        ]
        kicks = [0, 8, 16, 24]
        snaps = [12, 28]
        hats = [0, 4, 8, 12, 16, 20, 24, 28]
        chord_steps = [0, 8, 16, 24]
        bass_notes = [(0, 130.81), (8, 110.00), (16, 146.83), (24, 123.47)]
        base_gain = 0.90
    elif style == 'host_read':
        bpm = 98.0
        chords = [
            (293.66, 369.99, 440.00),  # D major
            (246.94, 293.66, 369.99),  # B minor
            (392.00, 493.88, 587.33),  # G major
            (329.63, 440.00, 554.37),  # A major
        ]
        melody = [
            (0, 587.33, 0.28), (4, 739.99, 0.26), (8, 880.00, 0.28), (12, 739.99, 0.24),
            (16, 783.99, 0.28), (20, 987.77, 0.26), (24, 880.00, 0.30), (28, 739.99, 0.28),
        ]
        kicks = [0, 16]
        snaps = [8, 24]
        hats = [0, 4, 8, 12, 16, 20, 24, 28]
        chord_steps = [0, 8, 16, 24]
        bass_notes = [(0, 146.83), (8, 123.47), (16, 196.00), (24, 164.81)]
        base_gain = 0.88
    elif style == 'two_host_banter':
        bpm = 114.0
        chords = [
            (392.00, 493.88, 587.33),  # G major
            (329.63, 392.00, 493.88),  # E minor
            (261.63, 329.63, 392.00),  # C major
            (293.66, 369.99, 440.00),  # D major
        ]
        melody = [
            (0, 783.99, 0.20), (4, 987.77, 0.20), (6, 880.00, 0.20), (10, 783.99, 0.20),
            (16, 659.25, 0.22), (20, 783.99, 0.20), (24, 880.00, 0.24), (28, 1174.66, 0.22),
        ]
        kicks = [0, 6, 16, 22]
        snaps = [4, 12, 20, 28]
        hats = list(range(0, 32, 2))
        chord_steps = [0, 8, 16, 24]
        bass_notes = [(0, 196.00), (8, 164.81), (16, 130.81), (24, 146.83)]
        base_gain = 0.96
    else:
        # upbeat_radio: Bright modern FM radio commercial pop groove
        bpm = 120.0
        chords = [
            (261.63, 329.63, 392.00),  # C major
            (392.00, 493.88, 587.33),  # G major
            (220.00, 261.63, 329.63),  # A minor
            (349.23, 440.00, 523.25),  # F major
        ]
        melody = [
            (0, 523.25, 0.20), (2, 659.25, 0.18), (4, 783.99, 0.22), (8, 987.77, 0.20), (12, 783.99, 0.20),
            (16, 880.00, 0.22), (20, 783.99, 0.20), (24, 698.46, 0.22), (28, 1046.50, 0.24),
        ]
        kicks = [0, 8, 16, 24, 28]
        snaps = [4, 12, 20, 28]
        hats = list(range(0, 32, 2))
        chord_steps = [0, 8, 16, 24]
        bass_notes = [(0, 130.81), (8, 196.00), (16, 110.00), (24, 174.61)]
        base_gain = 1.02

    step_sec = 60.0 / bpm / 4.0  # 16th-note duration
    loop_sec = step_sec * 32.0   # 2 full bars
    n_frames = int(round(loop_sec * sample_rate))
    buf_l = [0.0] * n_frames
    buf_r = [0.0] * n_frames

    # 1. Warm electric-piano chord stabs (bright harmonics clearly audible on phones)
    chord_dur = step_sec * 7.6
    chord_len = int(chord_dur * sample_rate)
    for c_idx, step in enumerate(chord_steps):
        start = int(step * step_sec * sample_rate)
        f1, f2, f3 = chords[c_idx % len(chords)]
        for i in range(chord_len):
            pos = (start + i) % n_frames
            t = i / float(sample_rate)
            env = min(1.0, t / 0.015) * math.exp(-t * 2.4)
            s_l = (
                0.42 * math.sin(two_pi * f1 * t)
                + 0.34 * math.sin(two_pi * f2 * t)
                + 0.24 * math.sin(two_pi * f3 * t)
                + 0.14 * math.sin(two_pi * f2 * 2.0 * t)
            ) * env * 2800.0 * base_gain
            s_r = (
                0.38 * math.sin(two_pi * f1 * t + 0.12)
                + 0.36 * math.sin(two_pi * f2 * t + 0.24)
                + 0.26 * math.sin(two_pi * f3 * t + 0.18)
                + 0.14 * math.sin(two_pi * f3 * 2.0 * t)
            ) * env * 2800.0 * base_gain
            buf_l[pos] += s_l
            buf_r[pos] += s_r

    # 2. Warm punchy bass foundation
    bass_len = int(step_sec * 7.0 * sample_rate)
    for step, bf in bass_notes:
        start = int(step * step_sec * sample_rate)
        for i in range(bass_len):
            pos = (start + i) % n_frames
            t = i / float(sample_rate)
            env = min(1.0, t / 0.012) * math.exp(-t * 2.8)
            val = (0.72 * math.sin(two_pi * bf * t) + 0.28 * math.sin(two_pi * bf * 2.0 * t)) * env * 2200.0 * base_gain
            buf_l[pos] += val
            buf_r[pos] += val

    # 3. Catchy bright plucked melody / marimba commercial hook
    for m_idx, (step, mf, dur_s) in enumerate(melody):
        start = int(step * step_sec * sample_rate)
        m_len = int(dur_s * sample_rate)
        pan = 0.35 if (m_idx % 2 == 0) else 0.65
        lg = math.sqrt(1.0 - pan)
        rg = math.sqrt(pan)
        for i in range(m_len):
            pos = (start + i) % n_frames
            t = i / float(sample_rate)
            env = min(1.0, t / 0.005) * math.exp(-t * 11.5)
            val = (
                0.68 * math.sin(two_pi * mf * t)
                + 0.24 * math.sin(two_pi * mf * 2.0 * t)
                + 0.08 * math.sin(two_pi * mf * 3.0 * t)
            ) * env * 3400.0 * base_gain
            buf_l[pos] += val * lg
            buf_r[pos] += val * rg

    # 4. Synthesized broadcast kick drum (tight punchy thump)
    kick_len = int(0.11 * sample_rate)
    for step in kicks:
        start = int(step * step_sec * sample_rate)
        phase = 0.0
        for i in range(kick_len):
            pos = (start + i) % n_frames
            t = i / float(sample_rate)
            freq = 54.0 + 115.0 * math.exp(-t * 36.0)
            phase += two_pi * freq / float(sample_rate)
            env = math.exp(-t * 26.0)
            val = math.sin(phase) * env * 3600.0 * base_gain
            buf_l[pos] += val
            buf_r[pos] += val

    # 5. Crisp rimshot / clap accent on backbeats
    snap_len = int(0.055 * sample_rate)
    rng = 0x51A7F3
    for step in snaps:
        start = int(step * step_sec * sample_rate)
        for i in range(snap_len):
            pos = (start + i) % n_frames
            t = i / float(sample_rate)
            rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
            noise = ((rng / 1073741824.0) - 1.0)
            env = math.exp(-t * 58.0)
            tone = math.sin(two_pi * 1150.0 * t) * 0.45 + noise * 0.55
            val = tone * env * 2200.0 * base_gain
            buf_l[pos] += val * 0.92
            buf_r[pos] += val * 1.08

    # 6. Light studio shaker / hi-hat pulse
    hat_len = int(0.024 * sample_rate)
    for idx_h, step in enumerate(hats):
        start = int(step * step_sec * sample_rate)
        accent = 1.0 if (idx_h % 2 == 0) else 0.55
        for i in range(hat_len):
            pos = (start + i) % n_frames
            t = i / float(sample_rate)
            rng = (rng * 1103515245 + 12345) & 0x7FFFFFFF
            noise = ((rng / 1073741824.0) - 1.0)
            env = math.exp(-t * 140.0)
            val = noise * env * 1100.0 * accent * base_gain
            buf_l[pos] += val * 1.05
            buf_r[pos] += val * 0.95

    interleaved = array.array('h')
    interleaved.frombytes(bytes(n_frames * 4))
    for i in range(n_frames):
        lv = int(buf_l[i])
        rv = int(buf_r[i])
        interleaved[2 * i] = -31000 if lv < -31000 else (31000 if lv > 31000 else lv)
        interleaved[2 * i + 1] = -31000 if rv < -31000 else (31000 if rv > 31000 else rv)

    return interleaved, loop_sec


def synthesize_music_bed_pcm(
    duration_sec: float,
    style: str = 'upbeat_radio',
    sample_rate: int = _STUDIO_SR,
    intro_sec: float = 1.30,
    outro_sec: float = 1.15,
) -> bytes:
    """
    Synthesize a catchy, broadcast-grade stereo commercial music bed with:
      - Full-volume musical intro hook (`intro_sec`)
      - Smooth dynamic sidechain ducking underneath voiceover (clearly audible & rhythmic on phones!)
      - Swelling musical outro resolve (`outro_sec`) + smooth studio fade-out.
    """
    dur = max(1.8, min(float(duration_sec or 12.0), 55.0))
    total_frames = int(round(dur * sample_rate))
    loop_arr, _ = _render_musical_bar_loop(style, sample_rate)
    loop_frames = len(loop_arr) // 2
    if loop_frames < 1:
        return bytes(total_frames * 4)

    # Dynamic broadcast ducking levels per style (kept genuinely audible on mobile speakers)
    if style in ('afrobeats_groove', 'upbeat_radio'):
        duck_level = 0.34
    elif style == 'two_host_banter':
        duck_level = 0.30
    elif style == 'executive':
        duck_level = 0.32
    else:
        duck_level = 0.28

    intro_f = min(total_frames // 3, int(max(0.0, intro_sec) * sample_rate))
    outro_f = min(total_frames // 3, int(max(0.0, outro_sec) * sample_rate))
    ramp_f = max(1, int(0.22 * sample_rate))
    outro_start = max(intro_f + ramp_f, total_frames - outro_f)

    out = array.array('h')
    out.frombytes(bytes(total_frames * 4))
    for i in range(total_frames):
        if i < intro_f:
            gain = 1.0
        elif i < intro_f + ramp_f:
            frac = (i - intro_f) / float(ramp_f)
            gain = 1.0 - (1.0 - duck_level) * frac
        elif i < outro_start - ramp_f:
            gain = duck_level
        elif i < outro_start:
            frac = (i - (outro_start - ramp_f)) / float(ramp_f)
            gain = duck_level + (0.95 - duck_level) * frac
        else:
            gain = 0.95

        li = (i % loop_frames) * 2
        out[2 * i] = max(-32000, min(32000, int(loop_arr[li] * gain)))
        out[2 * i + 1] = max(-32000, min(32000, int(loop_arr[li + 1] * gain)))

    return _fade_stereo_pcm(out.tobytes(), fade_in_ms=45, fade_out_ms=340, sample_rate=sample_rate)


def decode_audio_to_studio_pcm(
    raw_bytes: bytes,
    max_seconds: float = 45.0,
    target_rms: float = 4900.0,
    sample_rate: int = _STUDIO_SR,
) -> tuple[bytes, float]:
    """
    Decode any MP3 / WAV / FLAC / OGG audio bytes to 16-bit stereo PCM at `sample_rate`,
    auto-level RMS loudness with peak protection, cap at `max_seconds`, and smooth edges.
    """
    if not raw_bytes or len(raw_bytes) < 256:
        return b'', 0.0
    try:
        import miniaudio
        decoded = miniaudio.decode(
            raw_bytes,
            output_format=miniaudio.SampleFormat.SIGNED16,
            nchannels=2,
            sample_rate=sample_rate,
        )
        pcm = decoded.samples.tobytes()
    except Exception:
        return b'', 0.0

    max_bytes = int(sample_rate * 4 * max(2.0, float(max_seconds)))
    if len(pcm) > max_bytes:
        pcm = pcm[:max_bytes - (max_bytes % 4)]
    if len(pcm) < 400:
        return b'', 0.0

    try:
        rms = pcm_ops.rms(pcm, 2)
        if rms > 80:
            gain = max(0.35, min(2.40, target_rms / float(rms)))
            peak = pcm_ops.max(pcm, 2) or 1
            if peak * gain > 29500:
                gain = 29500.0 / float(peak)
            if abs(gain - 1.0) > 0.05:
                pcm = pcm_ops.mul(pcm, 2, gain)
    except Exception:
        pass

    pcm = _fade_stereo_pcm(pcm, fade_in_ms=45, fade_out_ms=95, sample_rate=sample_rate)
    dur = round(len(pcm) / float(sample_rate * 4), 2)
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
    style: str = 'afrobeats_groove',
    duration_seconds: int = 15,
    site_name: str = 'Newsroom',
    voice_mode: str = 'auto',
) -> dict[str, Any]:
    """
    Use NVIDIA NIM LLM (with instant deterministic fallback) to craft a crisp radio jingle script
    from the admin's jingle description, plus matching natural AI presenter break-in & return cues.
    """
    sponsor = (sponsor_name or 'Our Sponsor').strip()[:120]
    details = (brief or '').strip()[:900]
    cta_clean = (cta or '').strip()[:220]
    style_key = style if style in JINGLE_STYLES else 'upbeat_radio'
    vmode = voice_mode if voice_mode in JINGLE_VOICES else 'auto'
    target_sec = max(8, min(30, int(duration_seconds or 15)))
    target_words = max(20, min(78, int(round(target_sec * 2.55))))

    from app.models.setting import SiteSetting
    from app.utils.ai_newsroom import NVIDIA_BASE_URL, NVIDIA_RECOMMENDED_MODELS, _model_extra_kwargs, get_nvidia_api_key

    api_key = ''
    try:
        api_key = get_nvidia_api_key(SiteSetting.get_all())
    except Exception:
        api_key = (os.getenv('NVIDIA_API_KEY') or '').strip()

    is_two_host = (vmode == 'duo') or (vmode == 'auto' and style_key == 'two_host_banter')
    default_spk = 'B' if (vmode == 'andrew' or (vmode == 'auto' and style_key == 'executive')) else 'A'
    style_desc = JINGLE_STYLES[style_key]['description']

    sys_prompt = (
        f"You are an award-winning broadcast radio commercial copywriter for {site_name} podcasts.\n"
        f"STYLE: {JINGLE_STYLES[style_key]['label']} — {style_desc}\n"
        f"TARGET LENGTH: ~{target_sec} seconds (~{target_words} words total — punchy, rhythmic, memorable).\n"
        "RULES:\n"
        "1. Write purely spoken commercial copy — zero markdown, zero [music]/[chime]/[sfx] stage directions, zero hashtags, zero emojis.\n"
        "2. Faithfully capture every key offer, mood, promo code, location, or product detail from the Jingle Description.\n"
        "3. Sound like a top-tier FM / BBC / NPR radio commercial: instant attention hook, clear value, memorable call to action.\n"
        "4. Also write two short natural transition cues for the podcast hosts:\n"
        "   - lead_in_cue: 1 short natural sentence (8–16 words) where the podcast host smoothly hands off to the sponsor break.\n"
        "   - return_cue: 1 short warm sentence (6–13 words) welcoming listeners back to the news story.\n"
        + (
            "5. Because this is a Two-Host spot, return 'turns' with 3–4 snappy alternating lines between speaker 'A' (Maya) and 'B' (Andrew).\n"
            'Return ONLY valid JSON: {"turns":[{"speaker":"A","text":"..."},{"speaker":"B","text":"..."}],"lead_in_cue":"...","return_cue":"..."}'
            if is_two_host
            else 'Return ONLY valid JSON: {"script":"...","lead_in_cue":"...","return_cue":"..."}'
        )
    )
    usr_prompt = (
        f"SPONSOR / BRAND: {sponsor}\n"
        f"JINGLE DESCRIPTION & CREATIVE BRIEF: {details or sponsor}\n"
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
                    'max_tokens': 400,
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
                        return {
                            'turns': [{'speaker': default_spk, 'text': script}],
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
            {'speaker': 'A', 'text': f"This episode is brought to you by {sponsor}! {body_line}"},
            {'speaker': 'B', 'text': f"Seriously worth checking out — {cta_line}"},
        ]
        script_text = ' '.join(t['text'] for t in turns)
    else:
        script_text = f"This broadcast is brought to you by {sponsor}! {body_line} {cta_line}"
        turns = [{'speaker': default_spk, 'text': script_text}]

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
    style: str = 'afrobeats_groove',
    duration_seconds: int = 15,
    music_bed: bool = True,
    custom_script: str = '',
    site_name: str = 'Newsroom',
    voice_mode: str = 'auto',
) -> dict[str, Any]:
    """
    Generate a loud, vibrant, universal 44.1kHz stereo commercial MP3 jingle:
      - 1.35s catchy musical intro hook + ascending broadcast sparkle chime
      - Expressive Neural HD voiceover (Maya, Andrew, or Maya & Andrew Duo)
      - Sidechain-ducked musical beat clearly audible on phones & speakers
      - 1.15s swelling musical outro sting + resolving chime
      - Universal 44.1kHz 128kbps MPEG-1 Stereo LAME MP3 encode!
    """
    from app.utils.audio_narrator import _synth_one_turn, select_podcast_duo

    style_key = style if style in JINGLE_STYLES else 'upbeat_radio'
    vmode = voice_mode if voice_mode in JINGLE_VOICES else 'auto'
    duo = select_podcast_duo()

    is_two_host = (vmode == 'duo') or (vmode == 'auto' and style_key == 'two_host_banter')
    default_spk = 'B' if (vmode == 'andrew' or (vmode == 'auto' and style_key == 'executive')) else 'A'

    if (custom_script or '').strip():
        script_text = custom_script.strip()
        if is_two_host and ('\n' in script_text or len(re.split(r'(?<=[.!?])\s+', script_text)) >= 2):
            parts = [p.strip() for p in re.split(r'\n+|(?<=[.!?])\s+', script_text) if p.strip()]
            turns = [{'speaker': 'A' if (idx % 2 == 0) else 'B', 'text': p} for idx, p in enumerate(parts)]
        else:
            turns = [{'speaker': default_spk, 'text': script_text}]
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
            voice_mode=vmode,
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
            if style_key in ('upbeat_radio', 'afrobeats_groove') and not is_b:
                rate, pitch = '+4%', '+2Hz'
            elif style_key in ('upbeat_radio', 'afrobeats_groove') and is_b:
                rate, pitch = '+3%', '+1Hz'
            elif style_key == 'executive':
                rate, pitch = '+0%', '-1Hz'
            else:
                rate, pitch = '+1%', '+0Hz'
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

    # Decode voiceover turns to crisp 44.1kHz stereo PCM
    voice_pcm = bytearray()
    for idx, ch in enumerate(chunks):
        seg_pcm, _ = decode_audio_to_studio_pcm(ch, max_seconds=38.0, target_rms=5500.0, sample_rate=_JINGLE_SR)
        if seg_pcm:
            if idx > 0:
                voice_pcm.extend(bytes(int(_JINGLE_SR * 0.14) * 4))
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
    if music_bed:
        intro_sec = 1.35
        outro_sec = 1.20
        intro_pad = bytes(int(_JINGLE_SR * intro_sec) * 4)
        outro_pad = bytes(int(_JINGLE_SR * outro_sec) * 4)
        padded_voice = intro_pad + voice_bytes + outro_pad
        total_sec = len(padded_voice) / float(_JINGLE_SR * 4)

        bed = synthesize_music_bed_pcm(
            total_sec,
            style=style_key,
            sample_rate=_JINGLE_SR,
            intro_sec=intro_sec,
            outro_sec=outro_sec,
        )
        bed = bed[:len(padded_voice)]
        if len(bed) < len(padded_voice):
            bed += bytes(len(padded_voice) - len(bed))

        mixed = pcm_ops.add(padded_voice, bed, 2)

        # Overlay crisp ascending radio chime at intro & resolving chime at outro
        chime_in = synthesize_broadcast_chime_pcm(ascending=True, sample_rate=_JINGLE_SR)
        chime_out = synthesize_broadcast_chime_pcm(ascending=False, sample_rate=_JINGLE_SR)
        c_in = chime_in[:len(mixed)]
        if len(c_in) < len(mixed):
            c_in += bytes(len(mixed) - len(c_in))
        mixed = pcm_ops.add(mixed, c_in, 2)
        if len(mixed) > len(chime_out):
            tail_offset = max(0, len(mixed) - len(chime_out) - int(_JINGLE_SR * 0.25) * 4)
            tail_offset -= tail_offset % 4
            tail_pad = bytes(tail_offset) + chime_out
            tail_pad = tail_pad[:len(mixed)]
            if len(tail_pad) < len(mixed):
                tail_pad += bytes(len(mixed) - len(tail_pad))
            mixed = pcm_ops.add(mixed, tail_pad, 2)

        master_pcm = _fade_stereo_pcm(mixed, fade_in_ms=25, fade_out_ms=220, sample_rate=_JINGLE_SR)
        del bed, padded_voice, mixed, chime_in, chime_out
    else:
        # Voice-only spot: add gentle broadcast chime bookends so it still feels like a studio spot
        chime_in = synthesize_broadcast_chime_pcm(ascending=True, sample_rate=_JINGLE_SR)
        chime_out = synthesize_broadcast_chime_pcm(ascending=False, sample_rate=_JINGLE_SR)
        gap = bytes(int(_JINGLE_SR * 0.12) * 4)
        master_pcm = _fade_stereo_pcm(
            chime_in + gap + voice_bytes + gap + chime_out,
            fade_in_ms=20,
            fade_out_ms=120,
            sample_rate=_JINGLE_SR,
        )
        del chime_in, chime_out
    del voice_pcm, voice_bytes

    try:
        import lameenc
        enc = lameenc.Encoder()
        enc.set_bit_rate(128)
        enc.set_in_sample_rate(_JINGLE_SR)
        enc.set_channels(2)
        enc.set_quality(5)
        mp3_bytes = bytes(enc.encode(master_pcm) + enc.flush())
        dur = round(len(master_pcm) / float(_JINGLE_SR * 4), 2)
    except Exception:
        mp3_bytes = b''.join(chunks)
        dur = round(max(3.0, len(mp3_bytes) / 6000.0), 1)
    finally:
        del master_pcm
        try:
            from app.utils.memory_guard import reclaim_memory
            reclaim_memory(aggressive=False, min_interval=0.5)
        except Exception:
            pass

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
                    'storage_key': (r.storage_key or '').strip(),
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


def fetch_jingle_pcm_cached(
    jingle: dict[str, Any] | None,
    upload_folder: str | None = None,
    raw_bytes_override: bytes | None = None,
) -> bytes:
    """Download/read & decode a sponsor jingle to 24kHz studio stereo PCM (capped to 1 active entry in RAM)."""
    if not jingle or (not jingle.get('audio_url') and not raw_bytes_override):
        return b''
    from app.utils.ttl_cache import ttl_get, ttl_invalidate_prefix, ttl_set

    sig = jingle.get('sig') or jingle.get('audio_url') or 'override'
    ckey = f'jingle_pcm_v3:{sig}'
    cached = ttl_get(ckey)
    if cached:
        return cached

    url = (jingle.get('audio_url') or '').strip()
    raw = raw_bytes_override or b''

    if not raw:
        try:
            if url.startswith('/uploads/'):
                rel = url[len('/uploads/'):].lstrip('/')
                base_dir = upload_folder
                if not base_dir:
                    try:
                        from flask import current_app
                        base_dir = current_app.config.get('UPLOAD_FOLDER', 'uploads')
                    except Exception:
                        base_dir = 'uploads'
                local_path = os.path.join(base_dir, rel)
                if os.path.isfile(local_path):
                    with open(local_path, 'rb') as fh:
                        raw = fh.read()
            elif url.startswith(('http://', 'https://')):
                hdrs = {
                    'User-Agent': (
                        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                        'AppleWebKit/537.36 (KHTML, like Gecko) '
                        'Chrome/131.0.0.0 Safari/537.36'
                    ),
                    'Accept': 'audio/mpeg,audio/*;q=0.9,*/*;q=0.8',
                }
                for _attempt in range(2):
                    try:
                        req = urllib.request.Request(url, headers=hdrs)
                        with urllib.request.urlopen(req, timeout=12) as resp:
                            raw = resp.read(6 * 1024 * 1024)
                        if raw and len(raw) > 256:
                            break
                    except Exception:
                        raw = b''
        except Exception:
            raw = b''

    pcm, _ = (
        decode_audio_to_studio_pcm(raw, max_seconds=30.0, target_rms=4900.0, sample_rate=_STUDIO_SR)
        if raw
        else (b'', 0.0)
    )
    del raw
    if pcm:
        ttl_invalidate_prefix('jingle_pcm_v3:')
        ttl_set(ckey, pcm, 300.0)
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
    """Safely increment AudioJingle play_count without bumping updated_at or counting background prefetches."""
    if not jingle_id:
        return
    try:
        from flask import has_request_context, request
        if has_request_context() and request.headers.get('X-Audio-Prefetch') == '1':
            return
    except Exception:
        pass
    try:
        from sqlalchemy import text
        from app.extensions import db
        db.session.execute(
            text('UPDATE audio_jingles SET play_count = COALESCE(play_count, 0) + 1 WHERE id = :jid'),
            {'jid': int(jingle_id)},
        )
        db.session.commit()
    except Exception:
        try:
            from app.extensions import db
            db.session.rollback()
        except Exception:
            pass
