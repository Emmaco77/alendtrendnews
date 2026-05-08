import json
import redis
from flask import current_app

class SSEManager:
    """Manages Server-Sent Events for live updates."""
    
    def __init__(self):
        self.redis_client = None
    
    def _get_redis(self):
        if self.redis_client is None:
            self.redis_client = redis.from_url(
                current_app.config['REDIS_URL'],
                decode_responses=True
            )
        return self.redis_client
    
    def publish(self, channel, data):
        """Publish an event to a channel."""
        r = self._get_redis()
        r.publish(channel, json.dumps(data))
    
    def subscribe(self, channel):
        """Subscribe to a channel. Returns a pubsub object."""
        r = self._get_redis()
        pubsub = r.pubsub()
        pubsub.subscribe(channel)
        return pubsub

sse_manager = SSEManager()