from datetime import datetime, timezone
from markdown import markdown
import bleach

def format_datetime(dt, format='%B %d, %Y at %I:%M %p'):
    """Format datetime for display."""
    if dt is None:
        return ''
    return dt.strftime(format)

def time_ago(dt):
    """Return human-readable time difference."""
    if dt is None:
        return ''
    
    now = datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    
    diff = now - dt
    seconds = diff.total_seconds()
    
    if seconds < 60:
        return 'just now'
    elif seconds < 3600:
        minutes = int(seconds // 60)
        return f'{minutes}m ago'
    elif seconds < 86400:
        hours = int(seconds // 3600)
        return f'{hours}h ago'
    elif seconds < 604800:
        days = int(seconds // 86400)
        return f'{days}d ago'
    elif seconds < 2592000:
        weeks = int(seconds // 604800)
        return f'{weeks}w ago'
    else:
        return format_datetime(dt, '%b %d, %Y')

def make_excerpt(text_or_blocks, length=160):
    """Create an excerpt from article content."""
    if isinstance(text_or_blocks, list):
        # Extract text from content blocks
        text = ''
        for block in text_or_blocks:
            if block.get('type') in ('paragraph', 'text'):
                text += block.get('content', block.get('text', '')) + ' '
            if len(text) >= length:
                break
    else:
        text = str(text_or_blocks or '')
    
    text = strip_html(text)
    if len(text) > length:
        return text[:length].rsplit(' ', 1)[0] + '...'
    return text

def strip_html(text):
    """Remove HTML tags from text."""
    return bleach.clean(text, tags=[], strip=True)

def reading_time(content_blocks):
    """Calculate reading time in minutes."""
    word_count = 0
    if isinstance(content_blocks, list):
        for block in content_blocks:
            if block.get('type') in ('paragraph', 'text', 'heading', 'pullquote'):
                text = block.get('content', block.get('text', ''))
                word_count += len(text.split())
    elif isinstance(content_blocks, str):
        word_count = len(content_blocks.split())
    
    minutes = max(1, word_count // 200)
    return f'{minutes} min read'

def markdown_to_html(text):
    """Convert markdown to sanitized HTML."""
    allowed_tags = [
        'p', 'br', 'strong', 'em', 'u', 's', 'a', 'ul', 'ol', 'li',
        'h2', 'h3', 'h4', 'blockquote', 'code', 'pre', 'img'
    ]
    allowed_attrs = {'a': ['href', 'title', 'rel'], 'img': ['src', 'alt', 'title']}
    
    html = markdown(text, extensions=['fenced_code', 'tables'])
    return bleach.clean(html, tags=allowed_tags, attributes=allowed_attrs)