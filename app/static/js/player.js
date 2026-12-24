(function () {
    'use strict';

    const RATES = [1, 1.25, 1.5, 1.75, 2, 0.85];
    const BAR_COUNT = 96;
    const RATE_STORAGE_KEY = 'atn_audio_rate';
    const audioCache = new Map();
    const inflight = new Map();
    const introCache = new Map();
    const introInflight = new Map();
    const knownUncached = new Set();
    const blobCache = new Map();
    const blobInflight = new Map();
    let activeController = null;

    function hydrateBlobUrl(url) {
        if (!url || url.startsWith('data:') || url.startsWith('blob:')) return Promise.resolve(url);
        if (blobCache.has(url)) return Promise.resolve(blobCache.get(url));
        if (blobInflight.has(url)) return blobInflight.get(url);

        const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
        const timer = controller ? setTimeout(() => controller.abort(), 18000) : null;
        const p = fetch(url, { mode: 'cors', signal: controller?.signal })
            .then(res => {
                if (!res.ok) throw new Error('Audio download failed');
                return res.blob();
            })
            .then(blob => {
                if (!blob || blob.size < 1000) throw new Error('Empty audio blob');
                const objUrl = URL.createObjectURL(blob);
                if (blobCache.size >= 12) {
                    const oldestKey = blobCache.keys().next().value;
                    const oldestVal = blobCache.get(oldestKey);
                    blobCache.delete(oldestKey);
                    try { URL.revokeObjectURL(oldestVal); } catch {}
                }
                blobCache.set(url, objUrl);
                return objUrl;
            })
            .catch(() => url)
            .finally(() => {
                if (timer) clearTimeout(timer);
                blobInflight.delete(url);
            });
        blobInflight.set(url, p);
        return p;
    }

    function fmtTime(seconds) {
        const s = Math.max(0, Math.floor(Number(seconds) || 0));
        const hrs = Math.floor(s / 3600);
        const mins = Math.floor((s % 3600) / 60);
        const secs = s % 60;
        const pad = n => (n < 10 ? '0' + n : String(n));
        return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(secs)}` : `${mins}:${pad(secs)}`;
    }

    function getSavedRateIndex() {
        try {
            const idx = Number(localStorage.getItem(RATE_STORAGE_KEY));
            return Number.isInteger(idx) && idx >= 0 && idx < RATES.length ? idx : 0;
        } catch {
            return 0;
        }
    }

    function saveRateIndex(idx) {
        try { localStorage.setItem(RATE_STORAGE_KEY, String(idx)); } catch {}
    }

    const countedOrigIds = new Set();

    function pingOriginalPlay(episodeId) {
        const id = String(episodeId || '').trim();
        if (!id || countedOrigIds.has(id)) return;
        countedOrigIds.add(id);
        fetch(`/api/podcasts/${encodeURIComponent(id)}/play`, { method: 'POST' }).catch(() => {});
    }

    function buildStudioWaveform(seedText) {
        let h = 2166136261;
        const s = String(seedText || 'atn-studio');
        for (let i = 0; i < s.length; i++) {
            h ^= s.charCodeAt(i);
            h = Math.imul(h, 16777619);
        }
        const out = [];
        for (let i = 0; i < BAR_COUNT; i++) {
            h ^= (i + 1) * 2654435761;
            h = Math.imul(h ^ (h >>> 13), 1597334677);
            const r = ((h >>> 0) % 1000) / 1000;
            const env = Math.sin((i / BAR_COUNT) * Math.PI);
            const phrase = 0.62 + 0.38 * Math.sin(i * 0.34 + (h & 7));
            const val = Math.round(14 + (24 + r * 54) * (0.45 + 0.55 * env) * phrase);
            out.push(Math.max(10, Math.min(96, val)));
        }
        return out;
    }

    function bindStickyBarOnce(stickyBar) {
        if (stickyBar.dataset.bound) return;
        stickyBar.dataset.bound = '1';
        stickyBar.querySelector('.atn-mini-play').addEventListener('click', () => {
            if (activeController) activeController.togglePlay();
        });
        stickyBar.querySelectorAll('[data-mini-seek]').forEach(btn => {
            btn.addEventListener('click', () => {
                if (activeController) activeController.skipBy(Number(btn.dataset.miniSeek) || 0);
            });
        });
        stickyBar.querySelector('.atn-mini-close').addEventListener('click', () => {
            if (activeController) activeController.stopAll();
        });
    }

    function createStickyBar() {
        let bar = document.getElementById('atn-sticky-audio');
        if (bar) return bar;
        bar = document.createElement('div');
        bar.id = 'atn-sticky-audio';
        bar.className = 'atn-mini-player';
        bar.hidden = true;
        bar.setAttribute('role', 'region');
        bar.setAttribute('aria-label', 'Now playing podcast');
        bar.innerHTML = `
            <div class="atn-mini-progress"><span class="atn-mini-progress-fill"></span></div>
            <div class="atn-mini-inner">
                <button type="button" class="atn-mini-play" aria-label="Pause podcast">
                    <svg class="mini-ico-play" width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M7 4.2L20 12 7 19.8Z"/></svg>
                    <svg class="mini-ico-pause" width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4.5" height="16" rx="1"/><rect x="13.5" y="4" width="4.5" height="16" rx="1"/></svg>
                </button>
                <div class="atn-mini-meta">
                    <span class="atn-mini-title"></span>
                    <span class="atn-mini-sub"><span class="voice-eq" aria-hidden="true"><i></i><i></i><i></i></span><span class="atn-mini-time">0:00 / 0:00</span></span>
                </div>
                <div class="atn-mini-actions">
                    <button type="button" class="atn-mini-skip" data-mini-seek="-15" aria-label="Back 15 seconds">-15s</button>
                    <button type="button" class="atn-mini-skip" data-mini-seek="15" aria-label="Forward 15 seconds">+15s</button>
                    <button type="button" class="atn-mini-close" aria-label="Close mini player">&times;</button>
                </div>
            </div>
        `;
        document.body.appendChild(bar);
        return bar;
    }

    function fetchWithTimeout(url, timeoutMs = 28000, extraHeaders = null) {
        const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
        const timer = controller ? setTimeout(() => controller.abort(), timeoutMs) : null;
        const headers = Object.assign({ Accept: 'application/json' }, extraHeaders || {});
        return fetch(url, { headers, signal: controller?.signal })
            .finally(() => { if (timer) clearTimeout(timer); });
    }

    function fetchJsonAudio(key, url, prefetch = false) {
        const saved = audioCache.get(key);
        if (saved && Date.now() < saved.until) return Promise.resolve(saved.data);
        audioCache.delete(key);
        if (inflight.has(key)) return inflight.get(key);

        const p = fetchWithTimeout(url, 65000, prefetch ? { 'X-Audio-Prefetch': '1' } : null)
            .then(async res => {
                const data = await res.json();
                if (!res.ok || !data.ok || !data.audio_url) {
                    throw new Error(data.error || 'Podcast unavailable');
                }
                knownUncached.delete(key);
                if (audioCache.size >= 32) audioCache.delete(audioCache.keys().next().value);
                audioCache.set(key, {data, until: Date.now() + 90000});
                return data;
            })
            .finally(() => inflight.delete(key));

        inflight.set(key, p);
        return p;
    }

    function fetchStageIntro(url, fullKey, prefetch = false) {
        const savedFull = audioCache.get(fullKey);
        if (savedFull && Date.now() < savedFull.until) return Promise.resolve(savedFull.data);
        const savedIntro = introCache.get(fullKey);
        if (savedIntro && Date.now() < savedIntro.until) return Promise.resolve(savedIntro.data);
        introCache.delete(fullKey);
        if (introInflight.has(fullKey)) return introInflight.get(fullKey);

        const p = fetchWithTimeout(url, 15000, prefetch ? { 'X-Audio-Prefetch': '1' } : null)
            .then(async res => {
                const data = await res.json();
                if (!res.ok || !data.ok || !data.audio_url) {
                    throw new Error(data.error || 'Podcast unavailable');
                }
                if (data.stage === 'full' || data.cached) {
                    knownUncached.delete(fullKey);
                    audioCache.set(fullKey, {data, until: Date.now() + 90000});
                    if (data.audio_url && !data.audio_url.startsWith('data:')) {
                        hydrateBlobUrl(data.audio_url).catch(() => {});
                    }
                } else {
                    if (introCache.size >= 16) introCache.delete(introCache.keys().next().value);
                    introCache.set(fullKey, {data, until: Date.now() + 180000});
                }
                return data;
            })
            .finally(() => introInflight.delete(fullKey));

        introInflight.set(fullKey, p);
        return p;
    }

    function fetchPodcastTrack(slug, mode, prefetch = false) {
        const cleanMode = mode === 'brief' ? 'brief' : 'full';
        const url = `/api/audio/article/${encodeURIComponent(slug)}?mode=${encodeURIComponent(cleanMode)}`;
        return fetchJsonAudio(`story|${slug}|${cleanMode}`, url, prefetch);
    }

    function fetchPodcastIntro(slug, mode, prefetch = false) {
        const cleanMode = mode === 'brief' ? 'brief' : 'full';
        const url = `/api/audio/article/${encodeURIComponent(slug)}?mode=${encodeURIComponent(cleanMode)}&stage=intro`;
        return fetchStageIntro(url, `story|${slug}|${cleanMode}`, prefetch);
    }

    function fetchRoundupShow(desk, prefetch = false) {
        const d = (desk || '').trim();
        const url = d ? `/api/audio/roundup?desk=${encodeURIComponent(d)}` : '/api/audio/roundup';
        return fetchJsonAudio(`roundup|${d || 'all'}`, url, prefetch);
    }

    function fetchRoundupIntro(desk, prefetch = false) {
        const d = (desk || '').trim();
        const url = d ? `/api/audio/roundup?desk=${encodeURIComponent(d)}&stage=intro` : '/api/audio/roundup?stage=intro';
        return fetchStageIntro(url, `roundup|${d || 'all'}`, prefetch);
    }

    function mountVoice(root) {
        const supportsRoundup = root.dataset.roundup === '1';
        const deskSlug = (root.dataset.desk || '').trim();
        const showTitle = root.dataset.showTitle || 'AlendtrendNews Daily Newsroom Podcast';
        const isBriefing = Boolean(root.dataset.briefing);
        let tracks = [];

        if (isBriefing) {
            try { tracks = JSON.parse(root.dataset.briefing) || []; } catch { tracks = []; }
        } else if (root.dataset.slug) {
            tracks = [{
                slug: root.dataset.slug,
                title: root.dataset.title || document.querySelector('.story-headline')?.textContent?.trim() || 'AlendtrendNews Podcast',
                category: root.dataset.category || 'News',
                image: root.dataset.image || '',

            }];
        }

        if (!supportsRoundup && !tracks.length) {
            root.hidden = true;
            return;
        }

        const q = sel => root.querySelector(sel);
        const playBtn = q('.voice-play');
        const speedBtn = q('.voice-speed');
        const barsWrap = q('.voice-bars');
        const playhead = q('.voice-playhead');
        const scrubTip = q('.voice-scrub-tip');
        const seekInput = q('.voice-waveform input[type="range"]');
        const elapsedEl = q('.voice-elapsed');
        const sepEl = q('.voice-sep');
        const totalEl = q('.voice-total');
        const statusEl = q('.voice-status');
        const titleLink = q('.voice-title');
        const kickerTitle = q('.voice-kicker strong');
        const programmeTitle = kickerTitle.textContent;
        const trackButtons = isBriefing ? [...document.querySelectorAll('[data-track]')] : [];
        const origButtons = isBriefing ? [...document.querySelectorAll('[data-orig-audio-btn]')] : [];

        const audio = new Audio();
        audio.preload = 'auto';

        let playingRoundup = supportsRoundup;
        let activeOriginal = null;
        let measuredDuration = 0;
        let currentHosts = '';
        let currentJingle = null;
        let introMode = false;
        let introDuration = 0;
        let pendingFull = null;
        let pendingSeekTarget = null;
        let handoffRunning = false;
        let activeRemoteUrl = '';
        let activeBlobUrl = '';
        let activeSeekTarget = null;
        let seekWatchdog = null;
        let currentIdx = 0;
        let rateIdx = getSavedRateIndex();
        let state = 'idle'; // idle | loading | playing | paused
        let rafId = null;
        let loadGen = 0;   // track/session generation (only bumped on track change, stop, or fresh load)
        let playOpGen = 0; // play/pause/seek operation generation (never drops pendingFull)
        let isSeeking = false;
        let preloadedIdx = -1;

        const barElements = Array.from({length: BAR_COUNT}, () => {
            const bar = document.createElement('i');
            barsWrap.appendChild(bar);
            return bar;
        });
        function setRecording(payload = {}) {
            measuredDuration = Number(payload.duration_seconds) || 0;
            const jStart = Number(payload.jingle_start_seconds) || 0;
            const jEnd = Number(payload.jingle_end_seconds) || 0;
            if (payload.has_jingle && jEnd > jStart && jStart > 0) {
                currentJingle = {
                    start: jStart,
                    end: jEnd,
                    sponsor: String(payload.jingle_sponsor || '').trim(),
                };
            } else if (payload.stage !== 'intro') {
                currentJingle = null;
            }
            const hasWave = Array.isArray(payload.waveform) && payload.waveform.length > 0;
            barElements.forEach((bar, i) => {
                let level = hasWave ? (payload.waveform[i] || 0) : 0;
                if (!hasWave && payload.stage === 'intro') {
                    // Clean broadcast cadence preview until the measured 96-bar RMS profile arrives
                    level = 18 + Math.round(Math.abs(Math.sin(i * 0.42) * 44) + ((i * 19) % 24));
                }
                bar.style.height = Math.max(5, Math.min(100, level)) + '%';
            });
        }
        setRecording();

        const stickyBar = createStickyBar();
        let playerVisible = true;
        if ('IntersectionObserver' in window) {
            const io = new IntersectionObserver(entries => {
                playerVisible = entries[0]?.isIntersecting ?? true;
                syncStickyVisibility();
            }, { threshold: 0.15 });
            io.observe(root);
        }

        function currentTrack() {
            return tracks[currentIdx] || tracks[0] || null;
        }

        function activeTitle() {
            if (activeOriginal) return activeOriginal.title;
            if (playingRoundup) return showTitle;
            const tr = currentTrack();
            return tr ? tr.title : showTitle;
        }

        function activeDuration() {
            if (introMode && measuredDuration > 0) return measuredDuration;
            return Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : measuredDuration;
        }

        function activeCurrentTime() {
            if (handoffRunning && pendingSeekTarget !== null) return pendingSeekTarget;
            if (activeSeekTarget !== null) return activeSeekTarget;
            return Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
        }

        function syncStickyVisibility() {
            if (activeController !== controller) return;
            const show = !playerVisible && (state === 'playing' || state === 'paused' || state === 'loading');
            stickyBar.hidden = !show;
            stickyBar.classList.toggle('is-playing', state === 'playing');
            if (show) {
                stickyBar.querySelector('.atn-mini-title').textContent = activeTitle();
                stickyBar.querySelector('.atn-mini-play').setAttribute('aria-label', state === 'playing' ? 'Pause podcast' : 'Resume podcast');
                updateProgressUI();
            }
        }

        function updateProgressUI(forcePct) {
            const dur = activeDuration();
            const cur = forcePct !== undefined ? (forcePct * dur) : activeCurrentTime();
            const pct = dur > 0 ? Math.max(0, Math.min(1, cur / dur)) : 0;

            const showElapsed = state !== 'idle' || cur > 0;
            elapsedEl.hidden = !showElapsed;
            sepEl.hidden = !showElapsed;
            elapsedEl.textContent = fmtTime(cur);
            totalEl.textContent = dur ? fmtTime(dur) : '–:––';
            seekInput.disabled = !audio.readyState;

            if (!isSeeking) {
                seekInput.value = String(Math.round(pct * 1000));
            }
            seekInput.setAttribute('aria-valuetext', `${fmtTime(cur)} of ${fmtTime(dur)}`);

            const activeIndex = Math.floor(pct * BAR_COUNT);
            for (let i = 0; i < BAR_COUNT; i++) {
                const el = barElements[i];
                el.classList.toggle('played', i < activeIndex);

            }
            if (playhead) {
                playhead.style.left = (pct * 100).toFixed(2) + '%';
                playhead.style.opacity = showElapsed ? '1' : '0';
            }

            if (isBriefing && activeOriginal && activeOriginal.card) {
                const fill = activeOriginal.card.querySelector('.orig-pod-progress-fill');
                if (fill) fill.style.width = (pct * 100).toFixed(1) + '%';
            } else if (isBriefing && !playingRoundup) {
                const fill = trackButtons[currentIdx]?.closest('li').querySelector('.audio-ep-progress-fill');
                if (fill) fill.style.width = (pct * 100).toFixed(1) + '%';
            }

            if (activeController === controller && !stickyBar.hidden) {
                const fill = stickyBar.querySelector('.atn-mini-progress-fill');
                const timeEl = stickyBar.querySelector('.atn-mini-time');
                if (fill) fill.style.width = (pct * 100).toFixed(2) + '%';
                if (timeEl) timeEl.textContent = `${fmtTime(cur)} / ${dur ? fmtTime(dur) : '–:––'}`;
            }

            if (state === 'playing' && !introMode && currentJingle && cur >= currentJingle.start && cur <= currentJingle.end) {
                const label = currentJingle.sponsor ? `Sponsor · ${currentJingle.sponsor}` : 'Sponsor break';
                if (statusEl.textContent !== label) statusEl.textContent = label;
            } else if (statusEl.textContent && statusEl.textContent.startsWith('Sponsor')) {
                statusEl.textContent = '';
            }

        }

        const autoplay = document.getElementById('auto-next');
        const more = document.getElementById('more-episodes');
        const queueState = document.getElementById('queue-state');
        const seen = new Set();
        const known = new Set(tracks.map(item => item.slug));
        const fresh = [];
        let pageRetryAfter = 0;
        let cursor = tracks.at(-1)?.id;
        let hasMore = tracks.length >= 18;
        let loadingPage = null;
        let refreshAt = Date.now() + 90000;
        let waiting = false;

        function appendEpisode(item) {
            const index = tracks.length;
            tracks.push(item);
            known.add(item.slug);
            const card = trackButtons[0].closest('li').cloneNode(true);
            card.classList.remove('is-playing', 'is-active');
            card.dataset.epIndex = index;
            const button = card.querySelector('[data-track]');
            button.dataset.track = index;
            button.setAttribute('aria-pressed', 'false');
            button.setAttribute('aria-describedby', 'headline-' + (index + 1));
            card.querySelector('h3').id = 'headline-' + (index + 1);
            const link = card.querySelector('h3 a');
            link.href = '/article/' + encodeURIComponent(item.slug);
            link.textContent = item.title;
            card.querySelector('p').textContent = item.summary;
            card.querySelector('.audio-ep-cat').textContent = item.category;
            card.querySelector('.audio-ep-time').textContent = item.published_ago;
            card.querySelector('.audio-ep-dur-pill').hidden = true;
            card.querySelector('.audio-ep-progress-fill').style.width = '0%';
            card.querySelector('.ep-btn-label').textContent = 'Listen';
            const cover = card.querySelector('.audio-ep-thumb');
            cover.querySelector('img, .audio-ep-thumb-fallback')?.remove();
            if (item.image) {
                const image = new Image();
                image.loading = 'lazy';
                image.alt = item.title || 'Podcast episode cover';
                image.src = item.image;
                cover.prepend(image);
            } else {
                const fallback = document.createElement('div');
                fallback.className = 'audio-ep-thumb-fallback';
                fallback.textContent = 'ATN';
                cover.prepend(fallback);
            }
            trackButtons.push(button);
            document.querySelector('.audio-ep-list').append(card);
            return index;
        }

        async function loadEpisodes(latest = false) {
            if (loadingPage) return loadingPage;
            if ((!hasMore && !latest) || Date.now() < pageRetryAfter) return;
            const params = new URLSearchParams({category: deskSlug, limit: 12});
            if (!latest && cursor) params.set('before', cursor);
            more.disabled = true;
            loadingPage = fetch('/api/audio/briefing?' + params).then(async response => {
                if (!response.ok) throw new Error();
                const page = await response.json();
                queueState.textContent = '';
                if (!latest) {
                    cursor = page.tracks.at(-1)?.id;
                    hasMore = page.has_more;
                    more.hidden = !hasMore;
                }
                for (const item of page.tracks) {
                    if (known.has(item.slug)) continue;
                    const idx = appendEpisode(item);
                    if (latest) fresh.push(idx);
                }
            }).catch(() => {
                pageRetryAfter = Date.now() + 10000;
                queueState.textContent = 'Could not update the queue. Try again.';
            }).finally(() => {
                loadingPage = null;
                more.disabled = false;
            });
            return loadingPage;
        }

        function nextIndex() {
            const priority = fresh.find(i => !seen.has(tracks[i].slug));
            if (priority !== undefined) return priority;
            const upcoming = tracks.findIndex((item, i) => (playingRoundup || i > currentIdx) && !seen.has(item.slug));
            return upcoming >= 0 ? upcoming : tracks.findIndex(item => !seen.has(item.slug));
        }

        async function advance() {
            const generation = loadGen;
            if (nextIndex() < 0 && hasMore) await loadEpisodes();
            if (generation !== loadGen || !autoplay.checked) return;
            const next = nextIndex();
            if (next >= 0) return selectTrack(next, true);
            waiting = true;
            state = 'idle';
            syncUI();
            queueState.textContent = 'You’re caught up. Listening for new stories…';
        }

        if (isBriefing && more) {
            more.hidden = !hasMore;
            more.onclick = () => loadEpisodes();
            if ('IntersectionObserver' in window) {
                new IntersectionObserver(entries => {
                    if (entries[0].isIntersecting) loadEpisodes();
                }, {rootMargin: '350px'}).observe(more);
            }
            autoplay.onchange = () => {
                waiting = false;
                queueState.textContent = '';
            };
            setInterval(async () => {
                if (!autoplay.checked || (!waiting && state !== 'playing') || Date.now() < refreshAt) return;
                refreshAt = Date.now() + 90000;
                await loadEpisodes(true);
                if (waiting && nextIndex() >= 0) advance();
            }, 30000);
            audio.addEventListener('timeupdate', () => {
                if (!autoplay.checked || state !== 'playing' || introMode || !Number.isFinite(audio.duration) || audio.currentTime < audio.duration * .55) return;
                const next = nextIndex();
                if (next === -1) {
                    if (hasMore) loadEpisodes();
                } else if (preloadedIdx !== next) {
                    preloadedIdx = next;
                    fetchPodcastTrack(tracks[next].slug, 'full', true).catch(() => {});
                }
            });
        }

        function startRaf() {
            stopRaf();
            let lastFrame = 0;
            const tick = now => {
                if (!isSeeking && now - lastFrame > 48) {
                    updateProgressUI();
                    lastFrame = now;
                }
                if (state === 'playing') rafId = requestAnimationFrame(tick);
            };
            rafId = requestAnimationFrame(tick);
        }

        function stopRaf() {
            if (rafId !== null) {
                cancelAnimationFrame(rafId);
                rafId = null;
            }
        }

        function updateMediaSession() {
            if (!('mediaSession' in navigator)) return;
            const tr = currentTrack();
            try {
                const artImg = activeOriginal ? activeOriginal.cover : (!playingRoundup ? tr?.image : '');
                navigator.mediaSession.metadata = new MediaMetadata({
                    title: activeTitle(),
                    artist: activeOriginal
                        ? `AlendtrendNews · ${activeOriginal.hosts || activeOriginal.show || 'Studio Originals'}`
                        : `AlendtrendNews · ${currentHosts || 'Podcast Studio'}`,
                    album: activeOriginal ? (activeOriginal.show || 'AlendtrendNews Originals') : (playingRoundup ? 'Daily Newsroom Show' : (tr?.category || 'News Podcasts')),
                    artwork: artImg ? [{ src: artImg, sizes: '512x512' }] : [],
                });
                navigator.mediaSession.playbackState = state === 'playing' ? 'playing' : state === 'paused' ? 'paused' : 'none';
                navigator.mediaSession.setActionHandler('play', () => { if (state !== 'playing' && state !== 'loading') togglePlay(); });
                navigator.mediaSession.setActionHandler('pause', () => pausePlayback());
                navigator.mediaSession.setActionHandler('seekbackward', () => skipBy(-15));
                navigator.mediaSession.setActionHandler('seekforward', () => skipBy(15));
                if (isBriefing && tracks.length > 1) {
                    navigator.mediaSession.setActionHandler('previoustrack', () => stepEpisode(-1));
                    navigator.mediaSession.setActionHandler('nexttrack', () => stepEpisode(1));
                }
            } catch {}
        }

        function syncUI() {
            const tr = currentTrack();
            root.classList.toggle('is-playing', state === 'playing');
            root.classList.toggle('is-loading', state === 'loading');
            root.classList.toggle('is-paused', state === 'paused');

            playBtn.setAttribute(
                'aria-label',
                state === 'loading' ? 'Preparing podcast' : state === 'playing' ? 'Pause podcast' : state === 'paused' ? 'Resume podcast' : 'Play podcast'
            );
            speedBtn.textContent = RATES[rateIdx] + '×';
            speedBtn.setAttribute('aria-label', `Playback speed ${RATES[rateIdx]}×`);

            if (kickerTitle && supportsRoundup) {
                kickerTitle.textContent = activeOriginal
                    ? (activeOriginal.show || 'Studio Original')
                    : (playingRoundup ? programmeTitle : 'Now playing');
            }
            if (titleLink) {
                if (activeOriginal) {
                    titleLink.hidden = false;
                    titleLink.textContent = activeOriginal.title;
                    titleLink.href = activeOriginal.detailUrl || '/audio';
                } else if (playingRoundup || !tr) {
                    titleLink.hidden = true;
                } else {
                    titleLink.hidden = false;
                    titleLink.textContent = tr.title;
                    titleLink.href = '/article/' + encodeURIComponent(tr.slug);
                }
            }

            const hint = q('.listen-hint');
            if (hint) hint.hidden = state !== 'playing';
            const daily = document.getElementById('audio-play-all-btn');
            if (daily) daily.hidden = playingRoundup && !activeOriginal;

            trackButtons.forEach(btn => {
                const idx = Number(btn.dataset.track);
                const isActiveAi = !activeOriginal && !playingRoundup && idx === currentIdx;
                const isThisPlaying = isActiveAi && state === 'playing';
                const isThisLoading = isActiveAi && state === 'loading';
                btn.setAttribute('aria-pressed', String(isThisPlaying));
                const card = btn.closest('li');
                card.classList.toggle('is-active', isActiveAi);
                card.classList.toggle('is-playing', isThisPlaying);
                if (!isActiveAi) card.querySelector('.audio-ep-progress-fill').style.width = '0%';
                const lbl = btn.querySelector('.ep-btn-label');
                if (lbl) lbl.textContent = isThisLoading ? 'Loading…' : isThisPlaying ? 'Pause' : 'Listen';
            });

            origButtons.forEach(btn => {
                const id = btn.dataset.origId || '';
                const isThis = Boolean(activeOriginal && activeOriginal.id === id);
                const isThisPlaying = isThis && state === 'playing';
                const isThisLoading = isThis && state === 'loading';
                btn.setAttribute('aria-pressed', String(isThisPlaying));
                const card = btn.closest('.orig-pod-card');
                if (card) {
                    card.classList.toggle('is-active', isThis);
                    card.classList.toggle('is-playing', isThisPlaying);
                    if (!isThis) {
                        const fill = card.querySelector('.orig-pod-progress-fill');
                        if (fill) fill.style.width = '0%';
                    }
                }
                const lbl = btn.querySelector('.orig-btn-label');
                if (lbl) lbl.textContent = isThisLoading ? 'Loading…' : isThisPlaying ? 'Pause' : 'Listen';
            });

            updateProgressUI();
            syncStickyVisibility();
            updateMediaSession();
        }

        function claimExclusive() {
            if (activeController && activeController !== controller) {
                activeController.pausePlayback();
            }
            activeController = controller;
        }

        function clearSeekWatchdog() {
            if (seekWatchdog) {
                clearTimeout(seekWatchdog);
                seekWatchdog = null;
            }
        }

        function resetIntroState() {
            introMode = false;
            introDuration = 0;
            pendingFull = null;
            pendingSeekTarget = null;
            activeSeekTarget = null;
            handoffRunning = false;
            currentJingle = null;
            clearSeekWatchdog();
        }

        function waitForEvent(el, events, timeoutMs) {
            return new Promise((resolve, reject) => {
                let done = false;
                const cleanup = () => {
                    clearTimeout(timer);
                    events.forEach(ev => el.removeEventListener(ev, onHit));
                    el.removeEventListener('error', onErr);
                };
                const onHit = () => {
                    if (done) return;
                    done = true;
                    cleanup();
                    resolve();
                };
                const onErr = () => {
                    if (done) return;
                    done = true;
                    cleanup();
                    reject(new Error('Audio failed to load'));
                };
                const timer = setTimeout(() => {
                    if (done) return;
                    done = true;
                    cleanup();
                    resolve(); // resolve on timeout so caller can verify currentTime/readyState cleanly
                }, timeoutMs);
                events.forEach(ev => el.addEventListener(ev, onHit, { once: true }));
                el.addEventListener('error', onErr, { once: true });
            });
        }

        async function startAudioAt(url, targetTime, shouldPlay, myTrackGen, myPlayGen) {
            clearSeekWatchdog();
            activeSeekTarget = targetTime > 0.05 ? targetTime : null;
            const isLocalScheme = url.startsWith('data:') || url.startsWith('blob:');
            const targetSrc = isLocalScheme ? url : new URL(url, window.location.origin).href;
            const needsLoad = audio.src !== targetSrc;
            if (needsLoad) {
                audio.src = url;
            }
            audio.playbackRate = RATES[rateIdx];

            if (needsLoad || audio.readyState < 1) {
                audio.load();
                await waitForEvent(audio, ['loadedmetadata', 'canplay'], 14000);
                if (myTrackGen !== loadGen || myPlayGen !== playOpGen) return;
                if (audio.readyState < 1 && audio.error) {
                    activeSeekTarget = null;
                    throw new Error('Audio stream could not be loaded');
                }
            }

            let clampedTarget = 0;
            if (targetTime > 0.05) {
                const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : measuredDuration;
                clampedTarget = dur > 0 ? Math.min(Math.max(0, targetTime), Math.max(0, dur - 0.2)) : Math.max(0, targetTime);
                activeSeekTarget = clampedTarget;
                if (clampedTarget > 0.05) {
                    const seekPromise = waitForEvent(audio, ['seeked'], 1600);
                    try { audio.currentTime = clampedTarget; } catch {}
                    await seekPromise;
                    if (myTrackGen !== loadGen || myPlayGen !== playOpGen) return;
                }
            }

            if (shouldPlay) {
                await audio.play();
                if (myTrackGen !== loadGen || myPlayGen !== playOpGen) {
                    audio.pause();
                    return;
                }
                // Mobile Chrome anti-reset guard: if play() snapped currentTime back to 0 on a non-zero target, re-apply once
                if (clampedTarget > 1.0 && audio.currentTime < clampedTarget - 1.5) {
                    try { audio.currentTime = clampedTarget; } catch {}
                }
                activeSeekTarget = null;
                root.classList.remove('is-buffering');
                state = 'playing';
                statusEl.textContent = '';
                syncUI();
                startRaf();
            } else {
                activeSeekTarget = null;
                root.classList.remove('is-buffering');
                updateProgressUI();
            }
        }

        function buildFullFetcher(isRoundupMode, desk, slug) {
            return () => (isRoundupMode ? fetchRoundupShow(desk) : fetchPodcastTrack(slug, 'full'));
        }

        async function swapToFull(fullPayload, targetSec, shouldPlay, myTrackGen, myPlayGen) {
            if (myTrackGen !== loadGen || !fullPayload?.audio_url) return;
            const remoteUrl = fullPayload.audio_url;
            activeRemoteUrl = remoteUrl;
            activeBlobUrl = blobCache.get(remoteUrl) || '';

            // For non-zero handoffs or forward seeks, prefer in-memory Blob URL for 0ms frame-exact seeking
            let playUrl = activeBlobUrl || remoteUrl;
            if (!activeBlobUrl && targetSec > 0.5 && !remoteUrl.startsWith('data:')) {
                const hydrated = await hydrateBlobUrl(remoteUrl);
                if (myTrackGen !== loadGen || myPlayGen !== playOpGen) return;
                if (hydrated && hydrated.startsWith('blob:')) {
                    activeBlobUrl = hydrated;
                    playUrl = hydrated;
                }
            } else if (!activeBlobUrl && !remoteUrl.startsWith('data:')) {
                // Playing cached episode from 0:00: start streaming immediately AND hydrate Blob in background for 0ms seeking!
                hydrateBlobUrl(remoteUrl).then(hydrated => {
                    if (myTrackGen !== loadGen || activeRemoteUrl !== remoteUrl) return;
                    if (hydrated && hydrated.startsWith('blob:')) {
                        activeBlobUrl = hydrated;
                    }
                }).catch(() => {});
            }

            resetIntroState();
            setRecording(fullPayload);
            if (fullPayload.hosts) currentHosts = fullPayload.hosts;
            if (playingRoundup) {
                for (const slug of fullPayload.covered_slugs || []) seen.add(slug);
            } else {
                const tr = currentTrack();
                if (tr) seen.add(tr.slug);
            }
            await startAudioAt(playUrl, targetSec, shouldPlay, myTrackGen, myPlayGen);
        }

        async function transitionIntroToFull(explicitTargetSec, shouldPlay) {
            const holder = pendingFull;
            if (!introMode || !holder) return;
            const myTrackGen = holder.gen;
            if (explicitTargetSec !== null && explicitTargetSec !== undefined) {
                pendingSeekTarget = explicitTargetSec;
            }
            if (handoffRunning) {
                // Already waiting for full episode; updated pendingSeekTarget will be honored the moment it arrives!
                if (pendingSeekTarget !== null) {
                    statusEl.textContent = `Jumping to ${fmtTime(pendingSeekTarget)}…`;
                }
                return;
            }
            handoffRunning = true;
            const myPlayGen = ++playOpGen;
            const fallbackOffset = introDuration || (Number.isFinite(audio.duration) ? audio.duration : 0);

            try {
                let fullPayload = holder.payload;
                if (!fullPayload) {
                    stopRaf();
                    audio.pause();
                    state = 'loading';
                    statusEl.textContent = pendingSeekTarget !== null
                        ? `Jumping to ${fmtTime(pendingSeekTarget)}…`
                        : 'Continuing discussion…';
                    syncUI();
                    try {
                        fullPayload = await holder.promise;
                    } catch {
                        if (myTrackGen !== loadGen) return;
                        // Single clean automatic retry if background generation hit a transient blip
                        fullPayload = await holder.retry();
                    }
                }
                if (myTrackGen !== loadGen || myPlayGen !== playOpGen) {
                    handoffRunning = false;
                    return;
                }
                const targetAt = pendingSeekTarget !== null
                    ? pendingSeekTarget
                    : Math.max(0, Number(fullPayload.intro_duration_seconds) || fallbackOffset);
                await swapToFull(fullPayload, targetAt, shouldPlay, myTrackGen, myPlayGen);
            } catch {
                handoffRunning = false;
                if (myTrackGen !== loadGen) return;
                resetIntroState();
                state = 'idle';
                statusEl.textContent = 'Tap play to continue the full episode.';
                syncUI();
            }
        }

        async function playCurrent(resumeTime = 0) {
            waiting = false;
            if (queueState) queueState.textContent = '';
            claimExclusive();
            const myTrackGen = ++loadGen;
            const myPlayGen = ++playOpGen;
            resetIntroState();
            activeRemoteUrl = '';
            activeBlobUrl = '';

            if (activeOriginal && activeOriginal.url) {
                activeRemoteUrl = activeOriginal.url;
                state = 'loading';
                statusEl.textContent = '';
                syncUI();
                try {
                    pingOriginalPlay(activeOriginal.id);
                    await startAudioAt(activeOriginal.url, resumeTime, true, myTrackGen, myPlayGen);
                } catch {
                    if (myTrackGen !== loadGen) return;
                    state = 'idle';
                    statusEl.textContent = 'Episode audio could not load. Tap play to try again.';
                    syncUI();
                }
                return;
            }

            const tr = currentTrack();
            const isRoundupNow = playingRoundup;
            const deskNow = deskSlug;
            const slugNow = tr?.slug || '';
            const cacheKey = isRoundupNow
                ? `roundup|${deskNow || 'all'}`
                : `story|${slugNow}|full`;
            const cachedEntry = audioCache.get(cacheKey);
            const hasFullCached = Boolean(cachedEntry && Date.now() < cachedEntry.until);
            const introEntry = introCache.get(cacheKey);
            const hasIntroCached = Boolean(introEntry && Date.now() < introEntry.until);

            state = 'loading';
            statusEl.textContent = (hasFullCached || hasIntroCached) ? '' : (isRoundupNow ? 'Tuning into studio show…' : 'Starting podcast…');
            syncUI();

            try {
                // Fast path 1: Full episode is already cached in memory / R2 -> plays in ~0.05s from RAM Blob
                if (hasFullCached || resumeTime > 0) {
                    const payload = isRoundupNow
                        ? await fetchRoundupShow(deskNow)
                        : await fetchPodcastTrack(slugNow, 'full');
                    if (myTrackGen !== loadGen || myPlayGen !== playOpGen) return;
                    await swapToFull(payload, resumeTime, true, myTrackGen, myPlayGen);
                    return;
                }

                // Fast path 2: Reuse pre-warmed 2-turn Maya + Liam intro (~25-30s runway) + parallel full generation
                const launchFull = buildFullFetcher(isRoundupNow, deskNow, slugNow);
                const fullPromiseEarly = (knownUncached.has(cacheKey) || inflight.has(cacheKey) || hasIntroCached) ? launchFull() : null;
                const introPayload = isRoundupNow
                    ? await fetchRoundupIntro(deskNow)
                    : await fetchPodcastIntro(slugNow, 'full');
                if (myTrackGen !== loadGen || myPlayGen !== playOpGen) return;

                // If Cloudflare R2 already had the finished full MP3, play it directly right away!
                if (introPayload.stage === 'full' || introPayload.cached) {
                    await swapToFull(introPayload, 0, true, myTrackGen, myPlayGen);
                    return;
                }

                // Stage 1: Play inline 2-turn Maya + Liam opening (~25-30s) immediately while full episode completes & hydrates into RAM
                introMode = true;
                introDuration = Number(introPayload.intro_duration_seconds) || 0;
                if (introPayload.hosts) currentHosts = introPayload.hosts;
                setRecording(introPayload);

                const fullPromise = fullPromiseEarly || launchFull();
                const holder = {
                    promise: fullPromise,
                    retry: () => {
                        audioCache.delete(cacheKey);
                        return launchFull();
                    },
                    payload: null,
                    gen: myTrackGen,
                };
                pendingFull = holder;

                fullPromise.then(fullPayload => {
                    if (myTrackGen !== loadGen || pendingFull !== holder) return;
                    holder.payload = fullPayload;
                    // Upgrade waveform & exact duration live while Turn 1 continues playing
                    setRecording(fullPayload);
                    if (fullPayload.hosts) currentHosts = fullPayload.hosts;
                    // Pre-download full R2 MP3 into RAM (Blob URL) BEFORE Turn 1 ends -> 0ms handoff & 0ms seeking!
                    if (fullPayload.audio_url && !fullPayload.audio_url.startsWith('data:')) {
                        hydrateBlobUrl(fullPayload.audio_url).catch(() => {});
                    }
                    updateProgressUI();
                }).catch(() => {});

                await startAudioAt(introPayload.audio_url, 0, true, myTrackGen, myPlayGen);
            } catch {
                if (myTrackGen !== loadGen) return;
                resetIntroState();
                state = 'idle';
                statusEl.textContent = 'Podcast audio could not load right now. Tap play to try again.';
                syncUI();
            }
        }

        function pausePlayback() {
            // Bump playOpGen ONLY (never loadGen) so background full-episode generation & Blob hydration stay alive!
            playOpGen++;
            clearSeekWatchdog();
            stopRaf();
            audio.pause();
            if (state === 'playing' || state === 'loading') {
                state = 'paused';
                statusEl.textContent = '';
                syncUI();
            }
        }

        function resumePlayback() {
            claimExclusive();
            const myPlayGen = ++playOpGen;
            if (introMode && pendingFull && (pendingSeekTarget !== null || audio.ended || (introDuration > 0 && audio.currentTime >= introDuration - 0.35))) {
                transitionIntroToFull(pendingSeekTarget, true);
                return;
            }
            if (audio.src && audio.readyState >= 1) {
                audio.playbackRate = RATES[rateIdx];
                audio.play().then(() => {
                    if (myPlayGen !== playOpGen) return;
                    activeSeekTarget = null;
                    root.classList.remove('is-buffering');
                    state = 'playing';
                    statusEl.textContent = '';
                    syncUI();
                    startRaf();
                }).catch(() => playCurrent(audio.currentTime || 0));
                return;
            }
            if (introMode && pendingFull) {
                transitionIntroToFull(pendingSeekTarget, true);
                return;
            }
            playCurrent(0);
        }

        function stopAll() {
            waiting = false;
            setSleep(0);
            loadGen++;
            playOpGen++;
            activeOriginal = null;
            resetIntroState();
            activeRemoteUrl = '';
            activeBlobUrl = '';
            stopRaf();
            audio.pause();
            try { audio.currentTime = 0; } catch {}
            state = 'idle';
            statusEl.textContent = '';
            if (activeController === controller) {
                stickyBar.hidden = true;
            }
            syncUI();
        }

        function togglePlay() {
            if (state === 'playing' || state === 'loading') {
                pausePlayback();
            } else if (state === 'paused') {
                resumePlayback();
            } else {
                playCurrent(0);
            }
        }

        function playDailyShow() {
            if (playingRoundup && !activeOriginal && state !== 'idle') {
                togglePlay();
                return;
            }
            if (!playingRoundup || activeOriginal) {
                loadGen++;
                playOpGen++;
                activeOriginal = null;
                currentHosts = '';
                resetIntroState();
                activeRemoteUrl = '';
                activeBlobUrl = '';
                setRecording();
                playingRoundup = true;
                audio.pause();
                audio.removeAttribute('src');
                audio.load();
                state = 'idle';
            }
            playCurrent(0);
            root.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }

        function playOriginal(btn) {
            const url = (btn.dataset.origUrl || '').trim();
            const id = (btn.dataset.origId || '').trim();
            if (!url) return;
            if (activeOriginal && activeOriginal.id === id) {
                togglePlay();
                return;
            }
            waiting = false;
            loadGen++;
            playOpGen++;
            resetIntroState();
            activeRemoteUrl = url;
            activeBlobUrl = '';
            playingRoundup = false;
            activeOriginal = {
                id,
                url,
                title: btn.dataset.origTitle || 'Studio Audio',
                show: btn.dataset.origShow || 'AlendtrendNews Originals',
                hosts: btn.dataset.origHosts || '',
                duration: Number(btn.dataset.origDuration) || 0,
                cover: btn.dataset.origCover || '',
                detailUrl: btn.dataset.origDetailUrl || '/audio',
                card: btn.closest('.orig-pod-card'),
            };
            setRecording({
                duration_seconds: activeOriginal.duration,
                waveform: buildStudioWaveform(`${id}:${activeOriginal.title}`),
            });
            audio.pause();
            audio.removeAttribute('src');
            audio.load();
            state = 'idle';
            syncUI();
            playCurrent(0);
        }

        function seekToSeconds(rawTarget) {
            const totalDur = activeDuration();
            const maxAllowed = totalDur > 0 ? Math.max(0, totalDur - 0.15) : Math.max(0, rawTarget);
            const target = Math.max(0, Math.min(maxAllowed, rawTarget));
            const wasPlaying = state === 'playing' || state === 'loading';

            // Case 1: Still playing Turn 1 intro
            if (introMode) {
                const introLen = (Number.isFinite(audio.duration) && audio.duration > 0) ? audio.duration : introDuration;
                if (introLen > 0 && target < introLen - 0.35 && !handoffRunning) {
                    try { audio.currentTime = target; } catch {}
                    updateProgressUI();
                    return;
                }
                transitionIntroToFull(target, wasPlaying);
                return;
            }

            if (!audio.src) return;
            const myTrackGen = loadGen;
            const myPlayGen = ++playOpGen;

            // Case 2: Full episode already hydrated to RAM Blob URL -> instant 0ms seek with zero network stall!
            if (activeBlobUrl && audio.src !== activeBlobUrl) {
                startAudioAt(activeBlobUrl, target, wasPlaying, myTrackGen, myPlayGen).catch(() => {});
                return;
            }

            clearSeekWatchdog();
            activeSeekTarget = target;
            try { audio.currentTime = target; } catch {}
            updateProgressUI();

            // Watchdog: if streaming over network stalls on seek (>1.2s), seamlessly upgrade to RAM Blob URL at exact target!
            if (activeRemoteUrl && (!audio.src || !audio.src.startsWith('blob:'))) {
                seekWatchdog = setTimeout(async () => {
                    if (myTrackGen !== loadGen || myPlayGen !== playOpGen) return;
                    if (!audio.seeking && audio.readyState >= 3 && !root.classList.contains('is-buffering')) {
                        activeSeekTarget = null;
                        return;
                    }
                    const hydrated = await hydrateBlobUrl(activeRemoteUrl);
                    if (myTrackGen !== loadGen || myPlayGen !== playOpGen) return;
                    if (hydrated && hydrated.startsWith('blob:')) {
                        activeBlobUrl = hydrated;
                        startAudioAt(hydrated, target, state === 'playing' || wasPlaying, myTrackGen, myPlayGen).catch(() => {});
                    }
                }, 1200);
            }
        }

        function skipBy(deltaSeconds) {
            if (!audio.src && !introMode) return;
            const baseTime = (handoffRunning && pendingSeekTarget !== null)
                ? pendingSeekTarget
                : activeCurrentTime();
            seekToSeconds(baseTime + deltaSeconds);
        }

        function selectTrack(index, autoplay) {
            waiting = false;
            if (!tracks.length) return;
            const next = Math.max(0, Math.min(tracks.length - 1, index));
            if (!activeOriginal && !playingRoundup && next === currentIdx && state === 'playing' && autoplay) {
                pausePlayback();
                return;
            }
            loadGen++;
            playOpGen++;
            activeOriginal = null;
            currentHosts = '';
            resetIntroState();
            activeRemoteUrl = '';
            activeBlobUrl = '';
            setRecording();
            playingRoundup = false;
            currentIdx = next;
            preloadedIdx = -1;
            audio.pause();
            audio.removeAttribute('src');
            audio.load();
            state = 'idle';
            syncUI();
            if (autoplay) playCurrent(0);
        }

        audio.addEventListener('loadedmetadata', () => {
            if (Number.isFinite(audio.duration) && audio.duration > 0) {
                if (!introMode) {
                    measuredDuration = audio.duration;
                    if (activeOriginal && activeOriginal.card) {
                        const pill = activeOriginal.card.querySelector('.orig-pod-dur');
                        if (pill) {
                            pill.textContent = fmtTime(audio.duration);
                            pill.hidden = false;
                        }
                    } else if (!playingRoundup && trackButtons[currentIdx]) {
                        const pill = trackButtons[currentIdx].closest('li').querySelector('.audio-ep-dur-pill');
                        pill.textContent = fmtTime(audio.duration);
                        pill.hidden = false;
                    }
                } else if (!introDuration) {
                    introDuration = audio.duration;
                }
                updateProgressUI();
            }
        });

        audio.addEventListener('waiting', () => {
            if (state === 'playing' && (!audio.src || !audio.src.startsWith('blob:'))) {
                if (activeBlobUrl && audio.src !== activeBlobUrl && !introMode) {
                    const resumeAt = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
                    const myTrackGen = loadGen;
                    const myPlayGen = ++playOpGen;
                    startAudioAt(activeBlobUrl, resumeAt, true, myTrackGen, myPlayGen).catch(() => {});
                    return;
                }
                root.classList.add('is-buffering');
            }
        });

        audio.addEventListener('playing', () => {
            clearSeekWatchdog();
            activeSeekTarget = null;
            root.classList.remove('is-buffering');
        });

        audio.addEventListener('seeked', () => {
            clearSeekWatchdog();
            activeSeekTarget = null;
            root.classList.remove('is-buffering');
            updateProgressUI();
        });

        audio.addEventListener('ended', async () => {
            if (introMode && pendingFull) {
                transitionIntroToFull(null, true);
                return;
            }
            stopRaf();
            if (activeOriginal) {
                state = 'idle';
                try { audio.currentTime = 0; } catch {}
                syncUI();
                return;
            }
            if (autoplay?.checked) {
                advance();
            } else {
                state = 'idle';
                try { audio.currentTime = 0; } catch {}
                syncUI();
            }
        });

        audio.addEventListener('error', () => {
            if (!audio.getAttribute('src')) return;
            if (state === 'playing' || state === 'loading') {
                resetIntroState();
                stopRaf();
                state = 'idle';
                statusEl.textContent = 'Stream interrupted. Tap play to reconnect.';
                syncUI();
            }
        });

        playBtn.addEventListener('click', togglePlay);

        speedBtn.addEventListener('click', () => {
            rateIdx = (rateIdx + 1) % RATES.length;
            saveRateIndex(rateIdx);
            audio.playbackRate = RATES[rateIdx];
            syncUI();
        });

        root.querySelectorAll('[data-seek]').forEach(btn => {
            btn.addEventListener('click', () => skipBy(Number(btn.dataset.seek) || 0));
        });

        async function stepEpisode(direction) {
            if (!tracks.length) return;
            const generation = loadGen;
            const play = state === 'playing' || state === 'loading';
            if (direction < 0 && (playingRoundup || activeOriginal || currentIdx === 0)) {
                if (audio.src) seekToSeconds(0);
                return;
            }
            const index = (playingRoundup || activeOriginal) ? 0 : currentIdx + direction;
            if (index >= tracks.length && hasMore) await loadEpisodes();
            if (generation !== loadGen) return;
            if (index < tracks.length) selectTrack(index, play);
            else if (queueState) queueState.textContent = 'You’re at the end of the queue.';
        }

        root.querySelectorAll('[data-step]').forEach(btn => {
            btn.addEventListener('click', () => stepEpisode(Number(btn.dataset.step)));
        });

        seekInput.addEventListener('pointerdown', () => { isSeeking = true; });
        seekInput.addEventListener('input', () => {
            isSeeking = true;
            const pct = Number(seekInput.value) / 1000;
            updateProgressUI(pct);
            if (scrubTip) {
                scrubTip.hidden = false;
                scrubTip.textContent = fmtTime(pct * activeDuration());
                scrubTip.style.left = (pct * 100).toFixed(1) + '%';
            }
        });
        const finishSeek = () => {
            if (!isSeeking) return;
            isSeeking = false;
            if (scrubTip) scrubTip.hidden = true;
            const pct = Number(seekInput.value) / 1000;
            seekToSeconds(pct * activeDuration());
        };
        seekInput.addEventListener('change', finishSeek);
        seekInput.addEventListener('pointerup', finishSeek);
        seekInput.addEventListener('pointercancel', finishSeek);

        if (isBriefing) {
            const epList = document.querySelector('.audio-ep-list');
            if (epList) {
                epList.addEventListener('click', event => {
                    const button = event.target.closest('[data-track]');
                    if (!button) return;
                    const index = Number(button.dataset.track);
                    if (!activeOriginal && !playingRoundup && index === currentIdx) togglePlay();
                    else selectTrack(index, true);
                });
            }
            const origGrid = document.getElementById('orig-pods-grid');
            if (origGrid) {
                origGrid.addEventListener('click', event => {
                    const button = event.target.closest('[data-orig-audio-btn]');
                    if (!button) return;
                    playOriginal(button);
                });
            }
            const playAllBtn = document.getElementById('audio-play-all-btn');
            if (playAllBtn) {
                playAllBtn.addEventListener('click', () => {
                    if (supportsRoundup) playDailyShow();
                    else if (state === 'playing') pausePlayback();
                    else selectTrack(0, true);
                });
            }
        }

        bindStickyBarOnce(stickyBar);

        const timer = q('.voice-timer');
        const options = q('.sleep-options');
        let timeout;
        function setSleep(minutes) {
            clearTimeout(timeout);
            timer.querySelector('span').textContent = minutes ? minutes + ' min' : 'Sleep';
            timer.classList.toggle('is-set', minutes > 0);
            timer.setAttribute('aria-label', minutes ? 'Sleep timer set for ' + minutes + ' minutes' : 'Set sleep timer');
            options.querySelectorAll('[aria-pressed]').forEach(btn => {
                btn.setAttribute('aria-pressed', Number(btn.value) === minutes ? 'true' : 'false');
            });
            if (minutes) timeout = setTimeout(() => {
                waiting = false;
                pausePlayback();
                setSleep(0);
            }, minutes * 60000);
        }
        timer.onclick = () => {
            options.returnValue = 'cancel';
            options.showModal();
        };
        options.onclose = () => {
            if (options.returnValue !== 'cancel') setSleep(Number(options.returnValue));
        };

        // A normal document navigation destroys its media. Keep the listening tab alive.
        document.addEventListener('click', event => {
            const link = event.target.closest('a[href]');
            if (event.defaultPrevented || !link || link.target || link.hasAttribute('download') ||
                !['playing', 'loading'].includes(state) || event.button || event.metaKey || event.ctrlKey ||
                event.shiftKey || event.altKey || !/^https?:$/.test(link.protocol) ||
                (link.pathname === location.pathname && link.search === location.search && link.hash)) return;
            link.target = '_blank';
            link.relList.add('noopener');
            setTimeout(() => link.removeAttribute('target'), 0);
        });

        const controller = { togglePlay, pausePlayback, stopAll, skipBy };
        syncUI();

        // Smart viewport pre-warmer:
        // 1. If R2 already caches the episode -> immediately hydrate into RAM Blob (~0.03s Play start, offline-proof).
        // 2. If uncached on an article or /audio page -> pre-warm the 2-turn Maya + Liam intro (~28-30s runway) AND
        //    start full episode generation in the background while the reader scans the headline -> instant Play + ZERO break!
        let prefetched = false;
        const prefetchPrimary = () => {
            if (prefetched) return;
            prefetched = true;
            const req = supportsRoundup
                ? fetchRoundupShow(deskSlug, true)
                : (tracks[0]?.slug ? fetchPodcastTrack(tracks[0].slug, 'full', true) : null);
            if (!req) return;
            req.then(payload => {
                if (payload?.audio_url && !payload.audio_url.startsWith('data:')) {
                    hydrateBlobUrl(payload.audio_url).catch(() => {});
                }
                if (state !== 'idle' || playingRoundup !== supportsRoundup || currentIdx !== 0) return;
                setRecording(payload);
                if (payload?.hosts) currentHosts = payload.hosts;
                if (state === 'idle') updateProgressUI();
            }).catch(() => { prefetched = false; });
        };
        const prewarmUncached = () => {
            if (state !== 'idle' || playingRoundup !== supportsRoundup || currentIdx !== 0) return;
            const introReq = supportsRoundup
                ? fetchRoundupIntro(deskSlug, true)
                : (tracks[0]?.slug ? fetchPodcastIntro(tracks[0].slug, 'full', true) : null);
            if (introReq) {
                introReq.then(payload => {
                    if (state !== 'idle' || playingRoundup !== supportsRoundup || currentIdx !== 0) return;
                    if (payload?.hosts) currentHosts = payload.hosts;
                    if (payload?.stage === 'full' && payload?.audio_url) {
                        setRecording(payload);
                        updateProgressUI();
                    }
                }).catch(() => {});
            }
            prefetchPrimary();
        };
        if (!navigator.connection?.saveData) {
            root.addEventListener('pointerenter', prefetchPrimary, { once: true });
            if ('IntersectionObserver' in window) {
                const isDedicatedAudioView = (!supportsRoundup && !isBriefing && Boolean(tracks[0]?.slug)) || (supportsRoundup && isBriefing);
                const warm = new IntersectionObserver(entries => {
                    if (!entries[0].isIntersecting) return;
                    warm.disconnect();
                    if (prefetched || state !== 'idle') return;
                    const key = supportsRoundup ? 'roundup|' + (deskSlug || 'all') : 'story|' + tracks[0].slug + '|full';
                    const path = supportsRoundup ? 'roundup?cached=1&desk=' + encodeURIComponent(deskSlug) :
                        'article/' + encodeURIComponent(tracks[0].slug) + '?cached=1';
                    fetch('/api/audio/' + path, { headers: { Accept: 'application/json', 'X-Audio-Prefetch': '1' } })
                        .then(response => response.json()).then(data => {
                        if (!data.ok || !data.audio_url) {
                            knownUncached.add(key);
                            if (isDedicatedAudioView) {
                                prewarmUncached();
                            }
                            return;
                        }
                        if (prefetched || state !== 'idle' || playingRoundup !== supportsRoundup || currentIdx !== 0) return;
                        knownUncached.delete(key);
                        audioCache.set(key, {data, until: Date.now() + 90000});
                        prefetchPrimary();
                    }).catch(() => {});
                }, {rootMargin: isDedicatedAudioView ? '400px' : '120px'});
                warm.observe(root);
            }
        }
        if (playBtn) playBtn.addEventListener('focus', prefetchPrimary, { once: true });
    }

    function mountDirectAudio(root) {
        const mediaUrl = (root.dataset.directAudio || '').trim();
        if (!mediaUrl) return;
        const episodeId = (root.dataset.episodeId || '').trim();
        const title = root.dataset.title || 'Studio Audio Podcast';
        const showName = root.dataset.show || 'AlendtrendNews Originals';
        const hosts = root.dataset.hosts || '';
        const cover = root.dataset.cover || '';
        const initialDuration = Number(root.dataset.duration) || 0;

        const q = sel => root.querySelector(sel);
        const playBtn = q('.voice-play');
        const speedBtn = q('.voice-speed');
        const barsWrap = q('.voice-bars');
        const playhead = q('.voice-playhead');
        const scrubTip = q('.voice-scrub-tip');
        const seekInput = q('.voice-waveform input[type="range"]');
        const elapsedEl = q('.voice-elapsed');
        const sepEl = q('.voice-sep');
        const totalEl = q('.voice-total');
        const statusEl = q('.voice-status');
        const timerBtn = q('.voice-timer');
        const timerDialog = q('.sleep-options');

        const audio = new Audio();
        audio.preload = 'metadata';

        let measuredDuration = initialDuration;
        let rateIdx = getSavedRateIndex();
        let state = 'idle'; // idle | loading | playing | paused
        let rafId = null;
        let isSeeking = false;
        let sleepTimer = null;

        const levels = buildStudioWaveform(`${episodeId}:${title}`);
        const barElements = levels.map(level => {
            const bar = document.createElement('i');
            bar.style.height = Math.max(8, Math.min(96, level)) + '%';
            barsWrap.appendChild(bar);
            return bar;
        });

        const stickyBar = createStickyBar();
        bindStickyBarOnce(stickyBar);
        let playerVisible = true;
        if ('IntersectionObserver' in window) {
            new IntersectionObserver(entries => {
                playerVisible = entries[0]?.isIntersecting ?? true;
                syncStickyVisibility();
            }, { threshold: 0.15 }).observe(root);
        }

        function activeDuration() {
            return Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : measuredDuration;
        }

        function syncStickyVisibility() {
            if (activeController !== controller) return;
            const show = !playerVisible && (state === 'playing' || state === 'paused' || state === 'loading');
            stickyBar.hidden = !show;
            stickyBar.classList.toggle('is-playing', state === 'playing');
            if (show) {
                stickyBar.querySelector('.atn-mini-title').textContent = title;
                stickyBar.querySelector('.atn-mini-play').setAttribute('aria-label', state === 'playing' ? 'Pause podcast' : 'Resume podcast');
                updateProgressUI();
            }
        }

        function updateProgressUI(forcePct) {
            const dur = activeDuration();
            const cur = forcePct !== undefined ? (forcePct * dur) : (Number.isFinite(audio.currentTime) ? audio.currentTime : 0);
            const pct = dur > 0 ? Math.max(0, Math.min(1, cur / dur)) : 0;
            const showElapsed = state !== 'idle' || cur > 0;

            elapsedEl.hidden = !showElapsed;
            sepEl.hidden = !showElapsed;
            elapsedEl.textContent = fmtTime(cur);
            totalEl.textContent = dur ? fmtTime(dur) : '–:––';
            seekInput.disabled = !audio.src && !dur;

            if (!isSeeking) seekInput.value = String(Math.round(pct * 1000));
            seekInput.setAttribute('aria-valuetext', `${fmtTime(cur)} of ${fmtTime(dur)}`);

            const activeIndex = Math.floor(pct * BAR_COUNT);
            for (let i = 0; i < BAR_COUNT; i++) {
                barElements[i].classList.toggle('played', i < activeIndex);
            }
            if (playhead) {
                playhead.style.left = (pct * 100).toFixed(2) + '%';
                playhead.style.opacity = showElapsed ? '1' : '0';
            }
            if (activeController === controller && !stickyBar.hidden) {
                const fill = stickyBar.querySelector('.atn-mini-progress-fill');
                const timeEl = stickyBar.querySelector('.atn-mini-time');
                if (fill) fill.style.width = (pct * 100).toFixed(2) + '%';
                if (timeEl) timeEl.textContent = `${fmtTime(cur)} / ${dur ? fmtTime(dur) : '–:––'}`;
            }
        }

        function startRaf() {
            stopRaf();
            let last = 0;
            const tick = now => {
                if (!isSeeking && now - last > 48) {
                    updateProgressUI();
                    last = now;
                }
                if (state === 'playing') rafId = requestAnimationFrame(tick);
            };
            rafId = requestAnimationFrame(tick);
        }

        function stopRaf() {
            if (rafId !== null) {
                cancelAnimationFrame(rafId);
                rafId = null;
            }
        }

        function updateMediaSession() {
            if (!('mediaSession' in navigator)) return;
            try {
                navigator.mediaSession.metadata = new MediaMetadata({
                    title,
                    artist: `AlendtrendNews · ${hosts || showName}`,
                    album: showName,
                    artwork: cover ? [{ src: cover, sizes: '512x512' }] : [],
                });
                navigator.mediaSession.playbackState = state === 'playing' ? 'playing' : state === 'paused' ? 'paused' : 'none';
                navigator.mediaSession.setActionHandler('play', () => { if (state !== 'playing') playAudio(); });
                navigator.mediaSession.setActionHandler('pause', () => pausePlayback());
                navigator.mediaSession.setActionHandler('seekbackward', () => skipBy(-15));
                navigator.mediaSession.setActionHandler('seekforward', () => skipBy(15));
            } catch {}
        }

        function syncUI() {
            root.classList.toggle('is-playing', state === 'playing');
            root.classList.toggle('is-loading', state === 'loading');
            root.classList.toggle('is-paused', state === 'paused');
            playBtn.setAttribute(
                'aria-label',
                state === 'loading' ? 'Loading podcast' : state === 'playing' ? 'Pause podcast' : state === 'paused' ? 'Resume podcast' : `Play ${title}`
            );
            speedBtn.textContent = RATES[rateIdx] + '×';
            speedBtn.setAttribute('aria-label', `Playback speed ${RATES[rateIdx]}×`);
            updateProgressUI();
            syncStickyVisibility();
            updateMediaSession();
        }

        function claimExclusive() {
            if (activeController && activeController !== controller) {
                activeController.pausePlayback();
            }
            activeController = controller;
        }

        async function playAudio() {
            claimExclusive();
            if (!audio.src) {
                audio.src = mediaUrl;
                audio.load();
            }
            audio.playbackRate = RATES[rateIdx];
            state = 'loading';
            statusEl.textContent = '';
            syncUI();
            try {
                await audio.play();
                pingOriginalPlay(episodeId);
                state = 'playing';
                syncUI();
                startRaf();
            } catch {
                state = 'idle';
                statusEl.textContent = 'Could not start playback. Tap play to try again.';
                syncUI();
            }
        }

        function pausePlayback() {
            stopRaf();
            audio.pause();
            if (state === 'playing' || state === 'loading') {
                state = 'paused';
                syncUI();
            }
        }

        function stopAll() {
            setSleep(0);
            stopRaf();
            audio.pause();
            try { audio.currentTime = 0; } catch {}
            state = 'idle';
            statusEl.textContent = '';
            if (activeController === controller) stickyBar.hidden = true;
            syncUI();
        }

        function togglePlay() {
            if (state === 'playing' || state === 'loading') pausePlayback();
            else playAudio();
        }

        function seekToSeconds(raw) {
            const dur = activeDuration();
            const target = dur > 0 ? Math.max(0, Math.min(dur - 0.1, raw)) : Math.max(0, raw);
            if (!audio.src) {
                audio.src = mediaUrl;
                audio.load();
            }
            try { audio.currentTime = target; } catch {}
            updateProgressUI();
        }

        function skipBy(delta) {
            seekToSeconds((Number.isFinite(audio.currentTime) ? audio.currentTime : 0) + delta);
        }

        function setSleep(minutes) {
            clearTimeout(sleepTimer);
            if (!timerBtn || !timerDialog) return;
            timerBtn.querySelector('span').textContent = minutes ? minutes + ' min' : 'Sleep';
            timerBtn.classList.toggle('is-set', minutes > 0);
            timerDialog.querySelectorAll('[aria-pressed]').forEach(btn => {
                btn.setAttribute('aria-pressed', Number(btn.value) === minutes ? 'true' : 'false');
            });
            if (minutes) {
                sleepTimer = setTimeout(() => {
                    pausePlayback();
                    setSleep(0);
                }, minutes * 60000);
            }
        }

        audio.addEventListener('loadedmetadata', () => {
            if (Number.isFinite(audio.duration) && audio.duration > 0) {
                measuredDuration = audio.duration;
                updateProgressUI();
            }
        });
        audio.addEventListener('waiting', () => { if (state === 'playing') root.classList.add('is-buffering'); });
        audio.addEventListener('playing', () => root.classList.remove('is-buffering'));
        audio.addEventListener('ended', () => {
            stopRaf();
            state = 'idle';
            try { audio.currentTime = 0; } catch {}
            syncUI();
        });
        audio.addEventListener('error', () => {
            if (!audio.getAttribute('src')) return;
            stopRaf();
            state = 'idle';
            statusEl.textContent = 'Stream interrupted. Tap play to reconnect.';
            syncUI();
        });

        playBtn.addEventListener('click', togglePlay);
        speedBtn.addEventListener('click', () => {
            rateIdx = (rateIdx + 1) % RATES.length;
            saveRateIndex(rateIdx);
            audio.playbackRate = RATES[rateIdx];
            syncUI();
        });
        root.querySelectorAll('[data-seek]').forEach(btn => {
            btn.addEventListener('click', () => skipBy(Number(btn.dataset.seek) || 0));
        });
        seekInput.addEventListener('pointerdown', () => { isSeeking = true; });
        seekInput.addEventListener('input', () => {
            isSeeking = true;
            const pct = Number(seekInput.value) / 1000;
            updateProgressUI(pct);
            if (scrubTip) {
                scrubTip.hidden = false;
                scrubTip.textContent = fmtTime(pct * activeDuration());
                scrubTip.style.left = (pct * 100).toFixed(1) + '%';
            }
        });
        const finishSeek = () => {
            if (!isSeeking) return;
            isSeeking = false;
            if (scrubTip) scrubTip.hidden = true;
            seekToSeconds((Number(seekInput.value) / 1000) * activeDuration());
        };
        seekInput.addEventListener('change', finishSeek);
        seekInput.addEventListener('pointerup', finishSeek);
        seekInput.addEventListener('pointercancel', finishSeek);

        if (timerBtn && timerDialog) {
            timerBtn.onclick = () => {
                timerDialog.returnValue = 'cancel';
                timerDialog.showModal();
            };
            timerDialog.onclose = () => {
                if (timerDialog.returnValue !== 'cancel') setSleep(Number(timerDialog.returnValue));
            };
        }

        const controller = { togglePlay, pausePlayback, stopAll, skipBy };
        syncUI();
    }

    function mountStudioVideo(root) {
        const episodeId = (root.dataset.episodeId || '').trim();
        const embedUrl = (root.dataset.embedUrl || '').trim();
        const title = root.dataset.title || 'Video Podcast';
        const stage = root.querySelector('.studio-vid-stage');
        const facade = root.querySelector('[data-vid-facade]');
        const embedPlayBtn = root.querySelector('[data-vid-embed-play]');

        // Case 1: YouTube / Vimeo click-to-play broadcast poster facade
        if (embedUrl) {
            if (embedPlayBtn && facade && stage) {
                const launchEmbed = () => {
                    if (activeController) activeController.pausePlayback();
                    pingOriginalPlay(episodeId);
                    const sep = embedUrl.includes('?') ? '&' : '?';
                    const iframe = document.createElement('iframe');
                    iframe.src = `${embedUrl}${sep}autoplay=1`;
                    iframe.title = title;
                    iframe.allowFullscreen = true;
                    iframe.allow = 'autoplay; encrypted-media; picture-in-picture; fullscreen';
                    facade.remove();
                    stage.appendChild(iframe);
                };
                facade.addEventListener('click', launchEmbed, { once: true });
            } else {
                pingOriginalPlay(episodeId);
            }
            return;
        }

        // Case 2: Direct uploaded HTML5 video with custom studio cinema controls
        const video = root.querySelector('.studio-vid-el');
        if (!video) return;

        const q = sel => root.querySelector(sel);
        const curEl = q('[data-vid-cur]');
        const durEl = q('[data-vid-dur]');
        const fillEl = q('.studio-vid-fill');
        const bufEl = q('.studio-vid-buf');
        const knobEl = q('.studio-vid-knob');
        const tipEl = q('.studio-vid-tip');
        const rangeEl = q('.studio-vid-scrub input[type="range"]');
        const speedBtn = q('[data-vid-speed]');
        const muteBtn = q('[data-vid-mute]');
        const pipBtn = q('[data-vid-pip]');
        const fsBtn = q('[data-vid-fs]');
        const controlsEl = q('[data-vid-controls]');

        let rateIdx = 0;
        let isSeeking = false;
        let idleTimer = null;

        if (pipBtn && document.pictureInPictureEnabled && !video.disablePictureInPicture) {
            pipBtn.hidden = false;
        }

        function wakeControls() {
            root.classList.remove('is-idle-controls');
            clearTimeout(idleTimer);
            if (!video.paused && !video.ended) {
                idleTimer = setTimeout(() => {
                    if (!video.paused && !isSeeking) root.classList.add('is-idle-controls');
                }, 2600);
            }
        }

        function updateProgress(forcePct) {
            const dur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 0;
            const cur = forcePct !== undefined ? (forcePct * dur) : (Number.isFinite(video.currentTime) ? video.currentTime : 0);
            const pct = dur > 0 ? Math.max(0, Math.min(1, cur / dur)) : 0;

            if (curEl) curEl.textContent = fmtTime(cur);
            if (durEl && dur > 0) durEl.textContent = fmtTime(dur);
            if (fillEl) fillEl.style.width = (pct * 100).toFixed(2) + '%';
            if (knobEl) knobEl.style.left = (pct * 100).toFixed(2) + '%';
            if (rangeEl && !isSeeking) rangeEl.value = String(Math.round(pct * 1000));

            if (bufEl && dur > 0 && video.buffered.length > 0) {
                try {
                    const end = video.buffered.end(video.buffered.length - 1);
                    bufEl.style.width = Math.min(100, (end / dur) * 100).toFixed(1) + '%';
                } catch {}
            }
        }

        function syncVideoState() {
            const playing = !video.paused && !video.ended;
            root.classList.toggle('is-playing', playing);
            root.classList.toggle('has-started', playing || video.currentTime > 0);
            root.classList.toggle('is-muted', video.muted || video.volume === 0);
            const isFs = document.fullscreenElement === root || document.webkitFullscreenElement === root;
            root.classList.toggle('is-fullscreen', isFs);
            root.querySelectorAll('[data-vid-toggle]').forEach(btn => {
                btn.setAttribute('aria-label', playing ? 'Pause video' : 'Play video');
            });
            if (muteBtn) muteBtn.setAttribute('aria-label', video.muted ? 'Unmute video' : 'Mute video');
            if (speedBtn) speedBtn.textContent = RATES[rateIdx] + '×';
            if (!playing) {
                clearTimeout(idleTimer);
                root.classList.remove('is-idle-controls');
            } else {
                wakeControls();
            }
        }

        const vidController = {
            togglePlay: () => toggleVideo(),
            pausePlayback: () => { if (!video.paused) video.pause(); },
            stopAll: () => { video.pause(); try { video.currentTime = 0; } catch {} syncVideoState(); },
            skipBy: delta => seekBy(delta),
        };

        function toggleVideo() {
            if (video.paused || video.ended) {
                if (activeController && activeController !== vidController) {
                    activeController.pausePlayback();
                }
                activeController = vidController;
                video.playbackRate = RATES[rateIdx];
                root.classList.add('is-buffering');
                video.play().then(() => {
                    root.classList.remove('is-buffering');
                    pingOriginalPlay(episodeId);
                    syncVideoState();
                }).catch(() => {
                    root.classList.remove('is-buffering');
                    syncVideoState();
                });
            } else {
                video.pause();
                syncVideoState();
            }
        }

        function seekBy(delta) {
            const dur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 0;
            const target = Math.max(0, dur ? Math.min(dur - 0.1, video.currentTime + delta) : video.currentTime + delta);
            try { video.currentTime = target; } catch {}
            updateProgress();
            wakeControls();
        }

        root.querySelectorAll('[data-vid-toggle]').forEach(btn => {
            btn.addEventListener('click', e => {
                e.stopPropagation();
                toggleVideo();
            });
        });
        video.addEventListener('click', () => {
            toggleVideo();
        });
        root.querySelectorAll('[data-vid-seek]').forEach(btn => {
            btn.addEventListener('click', e => {
                e.stopPropagation();
                seekBy(Number(btn.dataset.vidSeek) || 0);
            });
        });
        if (muteBtn) {
            muteBtn.addEventListener('click', e => {
                e.stopPropagation();
                video.muted = !video.muted;
                syncVideoState();
                wakeControls();
            });
        }
        if (speedBtn) {
            speedBtn.addEventListener('click', e => {
                e.stopPropagation();
                rateIdx = (rateIdx + 1) % RATES.length;
                video.playbackRate = RATES[rateIdx];
                syncVideoState();
                wakeControls();
            });
        }
        if (pipBtn) {
            pipBtn.addEventListener('click', async e => {
                e.stopPropagation();
                try {
                    if (document.pictureInPictureElement) await document.exitPictureInPicture();
                    else await video.requestPictureInPicture();
                } catch {}
            });
        }
        if (fsBtn) {
            fsBtn.addEventListener('click', async e => {
                e.stopPropagation();
                try {
                    if (document.fullscreenElement || document.webkitFullscreenElement) {
                        if (document.exitFullscreen) await document.exitFullscreen();
                        else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
                    } else if (root.requestFullscreen) {
                        await root.requestFullscreen();
                    } else if (root.webkitRequestFullscreen) {
                        root.webkitRequestFullscreen();
                    } else if (video.webkitEnterFullscreen) {
                        video.webkitEnterFullscreen();
                    }
                } catch {}
            });
        }

        if (rangeEl) {
            rangeEl.addEventListener('pointerdown', () => { isSeeking = true; });
            rangeEl.addEventListener('input', () => {
                isSeeking = true;
                const pct = Number(rangeEl.value) / 1000;
                updateProgress(pct);
                if (tipEl) {
                    const dur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 0;
                    tipEl.hidden = false;
                    tipEl.textContent = fmtTime(pct * dur);
                    tipEl.style.left = (pct * 100).toFixed(1) + '%';
                }
            });
            const endScrub = () => {
                if (!isSeeking) return;
                isSeeking = false;
                if (tipEl) tipEl.hidden = true;
                const dur = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : 0;
                if (dur > 0) {
                    try { video.currentTime = (Number(rangeEl.value) / 1000) * dur; } catch {}
                }
                wakeControls();
            };
            rangeEl.addEventListener('change', endScrub);
            rangeEl.addEventListener('pointerup', endScrub);
            rangeEl.addEventListener('pointercancel', endScrub);
        }

        if (controlsEl) {
            controlsEl.addEventListener('click', e => e.stopPropagation());
        }

        video.addEventListener('loadedmetadata', () => updateProgress());
        video.addEventListener('timeupdate', () => { if (!isSeeking) updateProgress(); });
        video.addEventListener('progress', () => updateProgress());
        video.addEventListener('waiting', () => root.classList.add('is-buffering'));
        video.addEventListener('playing', () => {
            root.classList.remove('is-buffering');
            syncVideoState();
        });
        video.addEventListener('pause', syncVideoState);
        video.addEventListener('ended', syncVideoState);
        video.addEventListener('volumechange', syncVideoState);
        document.addEventListener('fullscreenchange', syncVideoState);
        document.addEventListener('webkitfullscreenchange', syncVideoState);

        root.addEventListener('pointermove', wakeControls);
        root.addEventListener('touchstart', wakeControls, { passive: true });
        root.tabIndex = 0;
        root.addEventListener('keydown', e => {
            if (e.target && e.target.tagName === 'INPUT') return;
            if (e.key === ' ' || e.key === 'k') { e.preventDefault(); toggleVideo(); }
            else if (e.key === 'ArrowLeft' || e.key === 'j') { e.preventDefault(); seekBy(-15); }
            else if (e.key === 'ArrowRight' || e.key === 'l') { e.preventDefault(); seekBy(15); }
            else if (e.key === 'm') { e.preventDefault(); video.muted = !video.muted; syncVideoState(); }
            else if (e.key === 'f' && fsBtn) { e.preventDefault(); fsBtn.click(); }
        });

        syncVideoState();
    }

    function mountOrigFallback() {
        const grid = document.getElementById('orig-pods-grid');
        if (!grid) return;
        const buttons = [...grid.querySelectorAll('[data-orig-audio-btn]')];
        if (!buttons.length) return;

        const audio = new Audio();
        audio.preload = 'metadata';
        const stickyBar = createStickyBar();
        bindStickyBarOnce(stickyBar);
        let current = null;
        let state = 'idle';

        function syncCards() {
            buttons.forEach(btn => {
                const isThis = Boolean(current && current.id === btn.dataset.origId);
                const playing = isThis && state === 'playing';
                btn.setAttribute('aria-pressed', String(playing));
                const card = btn.closest('.orig-pod-card');
                if (card) {
                    card.classList.toggle('is-active', isThis);
                    card.classList.toggle('is-playing', playing);
                    if (!isThis) {
                        const f = card.querySelector('.orig-pod-progress-fill');
                        if (f) f.style.width = '0%';
                    }
                }
                const lbl = btn.querySelector('.orig-btn-label');
                if (lbl) lbl.textContent = (isThis && state === 'loading') ? 'Loading…' : playing ? 'Pause' : 'Listen';
            });
            const show = Boolean(current && state !== 'idle');
            stickyBar.hidden = !show;
            stickyBar.classList.toggle('is-playing', state === 'playing');
            if (show) {
                stickyBar.querySelector('.atn-mini-title').textContent = current.title;
                stickyBar.querySelector('.atn-mini-play').setAttribute('aria-label', state === 'playing' ? 'Pause podcast' : 'Resume podcast');
            }
        }

        function updateBar() {
            if (!current) return;
            const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : current.duration;
            const cur = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
            const pct = dur > 0 ? Math.min(1, cur / dur) : 0;
            const cardFill = current.card?.querySelector('.orig-pod-progress-fill');
            if (cardFill) cardFill.style.width = (pct * 100).toFixed(1) + '%';
            const miniFill = stickyBar.querySelector('.atn-mini-progress-fill');
            const miniTime = stickyBar.querySelector('.atn-mini-time');
            if (miniFill) miniFill.style.width = (pct * 100).toFixed(2) + '%';
            if (miniTime) miniTime.textContent = `${fmtTime(cur)} / ${dur ? fmtTime(dur) : '–:––'}`;
        }

        const ctrl = {
            togglePlay: () => {
                if (state === 'playing') { audio.pause(); state = 'paused'; syncCards(); }
                else if (current) { audio.play().then(() => { state = 'playing'; syncCards(); }).catch(() => {}); }
            },
            pausePlayback: () => { audio.pause(); if (state === 'playing' || state === 'loading') { state = 'paused'; syncCards(); } },
            stopAll: () => { audio.pause(); try { audio.currentTime = 0; } catch {} current = null; state = 'idle'; syncCards(); },
            skipBy: d => { try { audio.currentTime = Math.max(0, audio.currentTime + d); } catch {} updateBar(); },
        };

        audio.addEventListener('timeupdate', updateBar);
        audio.addEventListener('ended', () => { state = 'idle'; try { audio.currentTime = 0; } catch {} syncCards(); });

        grid.addEventListener('click', e => {
            const btn = e.target.closest('[data-orig-audio-btn]');
            if (!btn) return;
            const id = btn.dataset.origId || '';
            if (current && current.id === id) {
                ctrl.togglePlay();
                return;
            }
            if (activeController && activeController !== ctrl) activeController.pausePlayback();
            activeController = ctrl;
            current = {
                id,
                url: btn.dataset.origUrl || '',
                title: btn.dataset.origTitle || 'Studio Audio',
                duration: Number(btn.dataset.origDuration) || 0,
                card: btn.closest('.orig-pod-card'),
            };
            audio.src = current.url;
            state = 'loading';
            syncCards();
            audio.play().then(() => {
                pingOriginalPlay(id);
                state = 'playing';
                syncCards();
            }).catch(() => {
                state = 'idle';
                syncCards();
            });
        });
    }

    function boot() {
        document.querySelectorAll('.voice[data-slug], .voice[data-briefing], .voice[data-roundup]').forEach(mountVoice);
        document.querySelectorAll('.voice[data-direct-audio]').forEach(mountDirectAudio);
        document.querySelectorAll('[data-studio-video]').forEach(mountStudioVideo);
        if (!document.querySelector('.voice[data-briefing]')) {
            mountOrigFallback();
        }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', boot);
    } else {
        boot();
    }
})();
