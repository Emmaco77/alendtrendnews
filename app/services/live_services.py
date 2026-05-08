from app.utils.sse import sse_manager
from datetime import datetime, timezone

class LiveBlogService:
    """Manages live blog operations."""
    
    @staticmethod
    def send_update(article, content, update_type='update', author_name='System'):
        channel = f'live:{article.id}'
        
        event = {
            'type': update_type,
            'content': content,
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'author': author_name,
        }
        
        sse_manager.publish(channel, event)
        return event
    
    @staticmethod
    def send_breaking_alert(content):
        """Send breaking news to all subscribers."""
        channel = 'breaking'
        
        event = {
            'type': 'breaking',
            'content': content,
            'timestamp': datetime.now(timezone.utc).isoformat(),
        }
        
        sse_manager.publish(channel, event)
        return event