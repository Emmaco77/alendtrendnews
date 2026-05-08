import json
from flask import Blueprint, render_template, Response, request, current_app
from flask_login import current_user
from app.models.article import Article
from app.utils.sse import sse_manager
from app.utils.decorators import editor_required
from datetime import datetime, timezone

live_bp = Blueprint('live', __name__)

@live_bp.route('/<slug>')
def live_view(slug):
    """Public live blog page."""
    article = Article.query.filter_by(slug=slug).first_or_404()
    
    if article.status != 'published':
        from flask_login import current_user
        if not current_user.is_authenticated or current_user.role not in ('admin', 'editor'):
            from flask import abort
            abort(404)
    
    return render_template('liveblog.html', article=article)

@live_bp.route('/<slug>/stream')
def live_stream(slug):
    """SSE stream for live updates."""
    article = Article.query.filter_by(slug=slug).first_or_404()
    channel = f'live:{article.id}'
    
    def generate():
        pubsub = sse_manager.subscribe(channel)
        
        # Send initial connection event
        yield f'data: {json.dumps({"type": "connected", "article_id": article.id})}\n\n'
        
        try:
            for message in pubsub.listen():
                if message['type'] == 'message':
                    yield f'data: {message["data"]}\n\n'
        except GeneratorExit:
            pubsub.close()
    
    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive',
            'X-Accel-Buffering': 'no',
        }
    )

@live_bp.route('/<slug>/post', methods=['POST'])
@editor_required
def post_update(slug):
    """Post a live update (editors only)."""
    article = Article.query.filter_by(slug=slug).first_or_404()
    channel = f'live:{article.id}'
    
    data = request.get_json()
    update_type = data.get('type', 'update')
    content = data.get('content', '')
    
    event = {
        'type': update_type,
        'content': content,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'author': current_user.name,
    }
    
    sse_manager.publish(channel, event)
    
    return {'success': True, 'event': event}