/**
 * NewsHub — Main JavaScript
 * Handles: mobile nav, scroll effects, article interactions
 */

document.addEventListener('DOMContentLoaded', function() {
    
    // Mobile menu toggle
    const mobileMenuBtn = document.getElementById('mobile-menu-btn');
    const mobileNav = document.getElementById('mobile-nav');
    
    if (mobileMenuBtn && mobileNav) {
        mobileMenuBtn.addEventListener('click', function() {
            mobileNav.classList.toggle('hidden');
        });
    }
    
    // Reading progress bar
    const articleBody = document.querySelector('.prose');
    if (articleBody) {
        const progressBar = document.createElement('div');
        progressBar.id = 'reading-progress';
        progressBar.style.cssText = `
            position: fixed;
            top: 0;
            left: 0;
            height: 3px;
            background: linear-gradient(to right, #3B82F6, #8B5CF6);
            z-index: 100;
            transition: width 0.1s ease;
        `;
        document.body.appendChild(progressBar);
        
        window.addEventListener('scroll', function() {
            const articleTop = articleBody.offsetTop;
            const articleHeight = articleBody.offsetHeight;
            const scrollTop = window.scrollY;
            const windowHeight = window.innerHeight;
            
            const totalScrollable = articleHeight - windowHeight;
            const scrolled = scrollTop - articleTop;
            
            if (scrolled > 0 && totalScrollable > 0) {
                const progress = Math.min(100, (scrolled / totalScrollable) * 100);
                progressBar.style.width = progress + '%';
            } else {
                progressBar.style.width = '0%';
            }
        });
    }
    
    // Copy article link
    const shareButton = document.querySelector('[data-share]');
    if (shareButton && navigator.share) {
        shareButton.addEventListener('click', function() {
            navigator.share({
                title: document.title,
                url: window.location.href
            });
        });
    }
    
    // Smooth scroll for anchor links
    document.querySelectorAll('a[href^="#"]').forEach(anchor => {
        anchor.addEventListener('click', function(e) {
            const target = document.querySelector(this.getAttribute('href'));
            if (target) {
                e.preventDefault();
                target.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
        });
    });
    
    // Auto-hide flash messages
    const flashMessages = document.querySelectorAll('.flash-message');
    if (flashMessages.length > 0) {
        setTimeout(function() {
            flashMessages.forEach(function(el) {
                el.style.opacity = '0';
                el.style.transform = 'translateX(100%)';
                el.style.transition = 'all 0.3s ease';
                setTimeout(function() { el.remove(); }, 300);
            });
        }, 5000);
    }
    
    // Image lazy loading
    if ('loading' in HTMLImageElement.prototype) {
        document.querySelectorAll('img[data-src]').forEach(img => {
            img.src = img.dataset.src;
            img.removeAttribute('data-src');
        });
    }
});


