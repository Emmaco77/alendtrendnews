/**
 * NewsHub — Live Blog
 * Handles SSE connections for real-time updates
 */

const LiveBlog = {
    eventSource: null,
    
    connect: function(slug) {
        const url = `/live/${slug}/stream`;
        this.eventSource = new EventSource(url);
        
        this.eventSource.onopen = function() {
            console.log('[Live] Connected to stream');
        };
        
        this.eventSource.onmessage = function(event) {
            try {
                const data = JSON.parse(event.data);
                LiveBlog.handleEvent(data);
            } catch (e) {
                console.error('[Live] Parse error:', e);
            }
        };
        
        this.eventSource.onerror = function() {
            console.error('[Live] Connection error — retrying...');
            // EventSource auto-reconnects
        };
    },
    
    handleEvent: function(data) {
        const feed = document.getElementById('live-feed');
        const empty = document.getElementById('live-empty');
        
        if (!feed) return;
        
        // Remove empty state
        if (empty) {
            empty.remove();
        }
        
        // Create update element
        const update = document.createElement('div');
        update.className = 'bg-white border border-slate-200 rounded-xl p-5 animate-slide-in';
        
        const timestamp = new Date(data.timestamp);
        const timeStr = timestamp.toLocaleTimeString('en-US', {
            hour: 'numeric',
            minute: '2-digit',
            hour12: true
        });
        
        update.innerHTML = `
            <div class="flex items-center gap-3 mb-3">
                <span class="flex items-center gap-1 text-xs font-medium text-red-600">
                    <span class="w-1.5 h-1.5 bg-red-600 rounded-full"></span>
                    LIVE UPDATE
                </span>
                <span class="text-xs text-slate-400">${timeStr}</span>
                ${data.author ? `<span class="text-xs text-slate-500">by ${data.author}</span>` : ''}
            </div>
            <div class="text-slate-700">${data.content}</div>
        `;
        
        // Add to feed (newest first)
        feed.insertBefore(update, feed.firstChild);
        
        // Highlight effect
        update.style.backgroundColor = '#FEF3C7';
        setTimeout(function() {
            update.style.transition = 'background-color 1s ease';
            update.style.backgroundColor = '#FFFFFF';
        }, 500);
    },
    
    disconnect: function() {
        if (this.eventSource) {
            this.eventSource.close();
            this.eventSource = null;
            console.log('[Live] Disconnected');
        }
    }
};