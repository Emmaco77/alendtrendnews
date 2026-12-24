// Alendtrend shared navigation and story controls.
(() => {
    const byId = id => document.getElementById(id);
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    const header = document.querySelector('.masthead');
    const menu = byId('mobile-menu-btn');
    const search = byId('search-toggle');
    const mobile = byId('mobile-nav');
    const more = byId('more-btn');
    let opener;

    function setPanel(button) {
        opener = button;
        const open = button === menu || button === search;
        mobile.classList.toggle('hidden', !open);
        [menu, search].forEach(el => el.setAttribute('aria-expanded', String(open)));
        menu.setAttribute('aria-label', open ? 'Close menu' : 'Menu');
        if (more) {
            byId('more-links').hidden = button !== more;
            more.setAttribute('aria-expanded', String(button === more));
        }
        if (button === search) mobile.querySelector('input').focus();
    }
    menu.onclick = () => setPanel(mobile.classList.contains('hidden') ? menu : null);
    search.onclick = () => setPanel(search);
    if (more) more.onclick = () => setPanel(opener === more ? null : more);
    document.addEventListener('keydown', e => {
        if (opener && e.key === 'Escape') {
            opener.focus();
            setPanel(null);
        }
    });
    for (const event of ['click', 'focusin']) {
        document.addEventListener(event, e => {
            if (opener && !header.contains(e.target)) setPanel(null);
        });
    }
    matchMedia('(min-width: 1024px)').addEventListener('change', () => setPanel(null));
    header.querySelectorAll('nav a').forEach(a => {
        if (a.pathname === location.pathname) a.setAttribute('aria-current', 'page');
    });
    const active = document.querySelector('.staff-nav [aria-current]');
    if (active) active.parentElement.scrollLeft = active.offsetLeft - 24;

    document.querySelectorAll('.admin-data-table').forEach(table => {
        const labels = [...table.querySelectorAll('th')].map(th => th.textContent.trim());
        table.querySelectorAll('td:not([colspan])').forEach(cell => {
            cell.dataset.label = labels[cell.cellIndex] || '';
        });
    });

    function carousel() {
        const box = byId('hero-container');
        const slides = [...box.querySelectorAll('.hero-slide')];
        const dots = document.querySelectorAll('.hero-dot');
        const toggle = byId('hero-play');
        if (slides.length < 2) return;
        let index = 0, timer, start, hovered = false, paused = motion.matches;
        function schedule() {
            clearTimeout(timer);
            toggle.setAttribute('aria-label', (paused ? 'Play' : 'Pause') + ' top stories');
            if (!paused && !hovered && !document.hidden && !box.contains(document.activeElement)) {
                timer = setTimeout(() => show(index + 1), 7000);
            }
        }
        function show(n) {
            index = (n + slides.length) % slides.length;
            slides.forEach((slide, i) => {
                slide.classList.toggle('active', i === index);
                slide.inert = i !== index;
                dots[i].classList.toggle('active', i === index);
                dots[i].setAttribute('aria-current', String(i === index));
            });
            schedule();
        }
        toggle.hidden = false;
        toggle.onclick = () => { paused = !paused; schedule(); };
        motion.addEventListener('change', () => { paused = motion.matches; schedule(); });
        dots.forEach((dot, i) => { dot.onclick = () => show(i); });
        box.addEventListener('pointerenter', e => { hovered = e.pointerType === 'mouse'; schedule(); });
        box.addEventListener('pointerleave', () => { hovered = false; schedule(); });
        box.addEventListener('focusin', schedule);
        box.addEventListener('focusout', () => setTimeout(schedule));
        box.addEventListener('touchstart', e => { start = e.touches[0]; }, {passive:true});
        box.addEventListener('touchend', e => {
            if (!start) return;
            const dx = start.clientX - e.changedTouches[0].clientX;
            const dy = start.clientY - e.changedTouches[0].clientY;
            if (Math.abs(dx) > Math.max(48, Math.abs(dy) * 1.6)) show(index + Math.sign(dx));
            start = null;
        });
        document.addEventListener('visibilitychange', schedule);
        show(0);
    }
    if (byId('hero-container')) carousel();

    function headlines() {
        const items = [...document.querySelectorAll('.breaking-ticker-text')];
        const link = byId('breaking-link');
        const toggle = byId('ticker-play');
        let index = 0, timer, animation, paused = false;
        function draw() {
            clearTimeout(timer);
            animation?.cancel();
            items.forEach((item, i) => {
                item.classList.toggle('active', index === i);
                item.setAttribute('aria-hidden', String(index !== i));
            });
            const item = items[index];
            link.href = item.dataset.url;
            const stopped = paused || motion.matches || link.matches(':focus-visible');
            link.classList.toggle('wrap', stopped);
            const text = item.firstElementChild;
            const overflow = Math.max(0, text.scrollWidth - item.clientWidth + 1);
            toggle.hidden = motion.matches || (!stopped && !overflow && items.length === 1);
            toggle.setAttribute('aria-label', (paused ? 'Play' : 'Pause') + ' headlines');
            if (stopped || document.hidden || toggle.hidden) return;
            const travel = overflow * 26;
            if (overflow) {
                animation = text.animate([{transform:'translateX(0)'}, {transform:'translateX(-' + overflow + 'px)'}],
                    {duration:travel, delay:1600, fill:'forwards'});
            }
            timer = setTimeout(() => {
                index = (index + 1) % items.length;
                draw();
            }, Math.max(6500, travel + 3600));
        }
        toggle.onclick = () => { paused = !paused; draw(); };
        link.addEventListener('focus', draw);
        link.addEventListener('blur', draw);
        document.addEventListener('visibilitychange', draw);
        motion.addEventListener('change', draw);
        window.addEventListener('resize', draw);
        document.fonts.ready.then(draw);
        draw();
    }
    if (byId('breaking-link')) headlines();

    const story = byId('story-body');
    if (story) {
        const bar = document.createElement('div');
        bar.id = 'reading-progress';
        header.append(bar);
        function update() {
            const rect = story.getBoundingClientRect();
            const progress = (innerHeight - rect.top) / Math.max(1, rect.height);
            bar.style.transform = 'scaleX(' + Math.min(1, Math.max(0, progress)) + ')';
        }
        window.addEventListener('scroll', update, {passive:true});
        window.addEventListener('resize', update);
        update();
    }

    if (!motion.matches && 'IntersectionObserver' in window) {
        const observer = new IntersectionObserver(entries => {
            for (const {isIntersecting, target} of entries) {
                if (!isIntersecting) continue;
                observer.unobserve(target);
                target.animate([{opacity:.5, transform:'translateY(9px)'}, {opacity:1, transform:'none'}],
                    {duration:330, easing:'ease-out'});
            }
        });
        document.querySelectorAll('.section-block,.story-related,.dash-panel,.audio-ep-card').forEach(el => {
            if (el.getBoundingClientRect().top >= innerHeight) observer.observe(el);
        });
    }
    setTimeout(() => document.querySelectorAll('.flash-message:not(.bg-red-500)').forEach(el => el.remove()), 5500);
    document.querySelectorAll('img[data-src]').forEach(img => {
        img.src = img.dataset.src;
        img.removeAttribute('data-src');
    });
})();
