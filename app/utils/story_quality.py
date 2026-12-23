"""Keep AI Desk drafts grounded and prevent generated editorial notes from publishing."""

from difflib import SequenceMatcher
from html import escape, unescape
from html.parser import HTMLParser
import re


MAX_SOURCE_CHARS = 18_000
MAX_SOURCE_PARAGRAPHS = 42
MIN_SOURCE_WORDS = 140
MIN_SOURCE_PARAGRAPHS = 2

_WORD = re.compile(r"[\w]+(?:['’.-][\w]+)*", re.UNICODE)
_MISSING_QUOTE = re.compile(
    r"(?:no (?:direct )?(?:quotes?|quotations?) (?:(?:was|were|is|are) )?"
    r"(?:(?:available|provided|included|found|given|supplied|reported|present|mentioned|stated)"
    r"(?: (?:in|from|by) (?:the )?(?:(?:provided|original) )?(?:source(?: text| article| report| material)?|article|report|material))?"
    r"|(?:in|from) (?:the )?(?:source(?: text| article| report| material)?|article|report))"
    r"|(?:direct )?quotes? (?:not available|unavailable|not provided)"
    r"|not applicable|none|n/?a|—|–|-)",
    re.I,
)


def _plain(value):
    return re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', '', value))).strip() if isinstance(value, str) else ''


def _words(value):
    return _WORD.findall(value.casefold())


def is_quote_placeholder(value):
    """Only recognize standalone editorial placeholders, not arbitrary prose."""
    text = _plain(value).strip('“”"\'().!?:; ').strip()
    return bool(text and _MISSING_QUOTE.fullmatch(text))


_NEWSROOM_CREDIT_RE = re.compile(
    r'reporting\s+compiled\s+and\s+adapted\s+by\s+(?:psg\s+global\s+media|alendtrend\s*news)\s+newsroom',
    re.I,
)

# Raw tabloid / wire prefixes (AlendtrendNews already displays dedicated BBC Breaking badges)
_WIRE_HEADLINE_PREFIX_RE = re.compile(
    r'^\s*(?:'
    r'[\[(]\s*(?:just\s+in|breaking(?:\s+news)?|watch|video|photos?|updated?|exclusive|developing|flash|alert|trending)\s*[\])]\s*[:\-–—]?\s*'
    r'|(?:just\s+in|breaking(?:\s+news)?|watch\s+live|watch|video|photos?|updated?|exclusive|developing|flash|alert|trending)\s*[:\-–—]\s*'
    r')+',
    re.I,
)


def strip_wire_headline_prefix(title: str | None) -> str:
    """Remove raw wire/blog prefixes like 'JUST IN:' or 'BREAKING:' without harming real headlines."""
    raw = (title or '').strip()
    if not raw:
        return ''
    cleaned = _WIRE_HEADLINE_PREFIX_RE.sub('', raw).strip()
    return cleaned if len(_words(cleaned)) >= 3 else raw


# Inline advert / promo / rival-outlet spam glued onto the end of sentences
_INLINE_JUNK_SPLIT_RE = re.compile(
    r'(?:'
    r'(?:\s*Advertisement){1,3}\s*$'
    r'|\s*Make\s+PUNCH\s+part\s+of\b.*$'
    r'|\s*We[’\']ve\s+got\s+the\s+edge\.\s*Get\s+real-?time\s+reports?\b.*$'
    r'|\s*Don[’\']t\s+settle\s+for\s+stale\s+news\b.*$'
    r'|\s*Join\s+(?:our|us|the\s+)?[A-Za-z0-9\s.&\'’-]{0,45}\s+on\s+(?:WhatsApp|Telegram|Facebook|Twitter|Instagram|TikTok|Google\s+News)\b.*$'
    r'|\s*Follow\s+(?:The\s+)?(?:Punch|Vanguard|Leadership|Premium\s+Times|Daily\s+Post|Daily\s+Trust|Channels(?:\s*TV)?|Arise(?:\s*News)?|ThisDay|The\s+Nation|Tribune|Nairametrics|BusinessDay|Guardian|Sahara\s+Reporters|BBC|CNN|Al\s+Jazeera|Sky\s+News|DW|Reuters)\b.*$'
    r'|\s*Stay\s+(?:informed|in\s+the\s+know)[\s—–-]+(?:and\s+ahead|fast\.|get\s+instant).*$'
    r'|\s*(?:Read\s+Also|Also\s+Read|Related\s+News|Related\s+Stories|See\s+Also|More\s+on\s+this\s+story)\s*:.*$'
    r'|\s*All\s+content\s+is\s+Copyrighted\b.*$'
    r'|\s*(?:Copyright(?:ed)?\s*(?:©|\(c\)|\d{4})|©\s*(?:19|20)\d{2})\b.*$'
    r'|\s*To\s+view\s+this\s+video\s+please\s+enable\s+JavaScript\b.*$'
    r'|\s*The\s+post\s+.{4,140}\s+appeared\s+first\s+on\b.*$'
    r'|\s*Photo\s+credit\s*:.*$'
    r'|\s*Image\s+source\s*[,:].*$'
    r'|\s*Kindly\s+share\s+this\s+story\b.*$'
    r')',
    re.I | re.S,
)

# Whole paragraphs that are adverts, affiliate spam, WhatsApp/Telegram plugs,
# publisher copyright/casino footers, broken JS video fallbacks, or other sites' related-link teasers.
# Carefully written with multi-word / structural phrases so legitimate journalism mentioning
# words like "WhatsApp", "donated", "copyright", or "Bet9ja" is NEVER falsely dropped.
_DROP_PARAGRAPH_RE = re.compile(
    r'(?:'
    r'^\s*(?:read\s+also|also\s+read|read\s+more|also\s+watch|watch\s+also|see\s+also|'
    r'related\s+(?:news|stories|articles|topics|posts)|'
    r'more\s+on\s+this\s+story|more\s+from\s+(?:bbc|cnn|punch|vanguard|guardian|channels|sky|leadership|premium\s+times|thisday|daily\s+post|nairametrics|arise|al\s+jazeera|dw)|'
    r'share\s+this|subscribe\s+to|sign\s+(?:in|up)\s+(?:to|for)|continue\s+reading|'
    r'advertisement|sponsored\s+content|promoted\s+content|all\s+rights\s+reserved|'
    r'follow\s+us\s+on|read\s+the\s+full\s+story|click\s+here|photo\s+credit|image\s+source|file\s+photo|'
    r'watch\s+live|listen\s+live|watch\s*:|listen\s*:|live\s+text|'
    r'for\s+more\s+(?:news|stories|updates),?\s+(?:visit|follow|check|go\s+to)|'
    r'(?:this\s+(?:article|story|report)\s+)?(?:originally\s+(?:appeared|published)|first\s+published)\s+(?:on|in|by))\b'
    # Nigerian & global newspaper WhatsApp / Telegram / social / app promo CTAs
    r'|we[’\']ve\s+got\s+the\s+edge\.\s*get\s+real-?time\s+reports?'
    r'|don[’\']t\s+settle\s+for\s+stale\s+news'
    r'|get\s+real-?time\s+reports?\s*,\s*breaking\s+scoops?'
    r'|delivered\s+straight\s+to\s+your\s+(?:phone|inbox|whatsapp|device)'
    r'|\bfor\s+24/7\s+(?:news\s+)?updates?\b'
    r'|\bjoin\s+(?:our|us|the\s+)?[a-z0-9\s.&\'’-]{0,45}\s+on\s+(?:whatsapp|telegram|facebook|twitter|instagram|tiktok|google\s+news)\b'
    r'|\b(?:join|follow|subscribe\s+to)\s+(?:our|the)?\s*(?:official\s+)?(?:whatsapp|telegram|youtube|facebook|instagram|tiktok)\s+(?:channel|group|community|page|updates?)\b'
    r'|\bfollow\s+(?:the\s+)?(?:punch|vanguard|leadership|premium\s+times|daily\s+post|daily\s+trust|channels\s*tv|arise\s*news|thisday|the\s+nation|tribune|nairametrics|businessday|guardian|sahara\s+reporters|bbc|cnn|sky\s+news|al\s+jazeera|reuters)\s+(?:news(?:paper)?\s+)?on\s+(?:whatsapp|telegram|facebook|twitter|x|instagram|tiktok|google\s+news)\b'
    r'|\bclick\s+here\s+to\s+(?:join|follow|subscribe|read|download|watch|sign\s+up)\b'
    r'|punch\s+news\s+app\b|download\s+(?:our|the)\s+(?:free\s+)?(?:bbc|punch|vanguard|channels|cnn|leadership|guardian|arise|mobile|news)?\s*(?:news\s+)?app\b'
    r'|download\s+now\s+and\s+never\s+miss\s+a\s+beat'
    r'|never\s+miss\s+a\s+(?:beat|scoop|breaking\s+news\s+update)\b'
    # Copyright, rights-reserved, and SEO casino/gambling footer spam
    r'|\ball\s+content\s+is\s+copyrighted\b'
    r'|\bcopyright(?:ed)?\s*(?:©|\(c\)|(?:19|20)\d{2})\b'
    r'|©\s*(?:19|20)\d{2}\b|(?:19|20)\d{2}\s*©'
    r'|\b(?:polskie\s+kasyno|kasyno\s+online|slot\s+gacor|judi\s+online|non[\s-]?gamstop)\b'
    r'|(?:online\s+casino\s*\||\|\s*online\s+casino)'
    r'|\|\s*(?:hausa|yoruba|igbo|terms\s+of\s+use|privacy\s+policy|advertise\s+with\s+us|cookie\s+policy)\s*(?:\||\.|$)'
    # Video.js / HTML5 player / JavaScript / browser fallback messages
    r'|to\s+view\s+this\s+video\s+please\s+enable\s+javascript'
    r'|consider\s+upgrading\s+to\s+a\s+web\s+browser\s+that\s+supports\s+html5\s+video'
    r'|please\s+enable\s+javascript\s+to\s+(?:view|watch|play|see)\b'
    r'|your\s+browser\s+does\s+not\s+support\s+(?:the\s+)?(?:video|audio|html5)\b'
    r'|media\s+playback\s+is\s+unsupported\s+on\s+your\s+device'
    # Affiliate / forex spam & newsletter / support / syndication plugs
    r'|news\s+flash\s*:\s*nigerians\s+can\s+now\s+earn'
    r'|profitable\s+forex\s*,\s*crypto\s+and\s+binary\s+trading'
    r'|premium\s+domains\s*,\s*monthly\s+salary\s+is\s+no\s+longer\s+enough'
    r'|manage\s+your\s+forex\s*,\s*cryptocurrency\s+and\s+binary\s+options'
    r'|bbc\s+is\s+not\s+responsible\s+for\s+the\s+content\s+of\s+external\s+sites'
    r'|get\s+the\s+latest\s+(?:breaking\s+)?news\s+delivered\s+(?:straight\s+)?to\s+your\s+(?:inbox|phone|email)'
    r'|sign\s+up\s+(?:for|to)\s+(?:our|the)\s+(?:free\s+)?(?:[a-z]+\s+){0,3}(?:newsletter|briefing|alerts?)\b'
    r'|subscribe\s+to\s+(?:our|the)\s+(?:free\s+)?(?:[a-z]+\s+){0,3}(?:newsletter|youtube\s+channel|whatsapp|telegram)\b'
    r'|(?:support|fund)\s+(?:our\s+)?(?:independent\s+|free\s+|quality\s+)?journalism\b'
    r'|donate\s+(?:now|today)\s+to\s+(?:support|help|keep)\b'
    r'|you\s+may\s+also\s+(?:like|be\s+interested\s+in)\b'
    r'|kindly\s+share\s+this\s+(?:story|article|post)\b'
    r'|(?:leave\s+a\s+(?:reply|comment)|comments?\s+(?:are|is)\s+closed|drop\s+your\s+(?:thoughts|comments?)\s+(?:below|in\s+the\s+comment))'
    r'|\bthe\s+post\s+.{4,140}\s+appeared\s+first\s+on\b'
    # International translation / editing footers & rival journalist author bios
    r'|^\s*this\s+(?:article|story|report)\s+was\s+(?:originally\s+)?(?:written|published|translated)\s+(?:in|from)\s+[a-z]+\b'
    r'|^\s*(?:edited\s+by|additional\s+reporting\s+by|reporting\s+by)\s*:'
    r'|\bbefore\s+joining\s+[a-z0-9\s.&\'’-]{2,40}\s+as\s+a\s+(?:sports?\s+|senior\s+|staff\s+|news\s+|political\s+|business\s+|entertainment\s+|investigative\s+|contributing\s+|freelance\s+)?(?:writer|reporter|journalist|editor|correspondent)\b'
    r'|\bis\s+a\s+(?:senior\s+|staff\s+|sports?\s+|news\s+|political\s+|business\s+|entertainment\s+|investigative\s+|contributing\s+|freelance\s+)?(?:writer|reporter|journalist|correspondent|editor)\s+(?:at|with|for)\s+(?:naija\s+news|punch|vanguard|leadership|premium\s+times|daily\s+post|daily\s+trust|thisday|channels(?:\s*tv)?|arise(?:\s*news)?|the\s+nation|guardian|nairametrics|businessday|tribune|bbc|cnn|dw|al\s+jazeera)\b'
    r')',
    re.I,
)

_ALL_RIGHTS_RESERVED_RE = re.compile(r'\ball\s+rights\s+reserved\b', re.I)


def is_boilerplate_paragraph(text: str | None) -> bool:
    """Return True when a paragraph is publisher promo, copyright/casino footer, or player/ad noise."""
    plain = _plain(text)
    if not plain:
        return True
    if _NEWSROOM_CREDIT_RE.search(plain) or _DROP_PARAGRAPH_RE.search(plain):
        return True
    # Catch standalone or footer 'All Rights Reserved' lines anywhere in the paragraph
    if _ALL_RIGHTS_RESERVED_RE.search(plain):
        if len(_words(plain)) <= 32 or any(tok in plain.lower() for tok in ('©', '(c)', '|', 'media group', 'newspapers', 'limited', 'ltd', 'published by')):
            return True
    # Catch short promo CTA lines ending with '→' (e.g. 'Join ... on WhatsApp →', 'Follow us →')
    if plain.rstrip().endswith(('→', '»')) and len(_words(plain)) <= 35:
        if re.search(r'\b(?:join|follow|subscribe|whatsapp|telegram|updates?|scoops?|click|tap|sign\s+up|download|read\s+more)\b', plain, re.I):
            return True
    return False


_KICKER_ELLIPSIS_RE = re.compile(r'^(?:\.{2,}|…)\s*')


def scrub_editorial_paragraph(text: str) -> str:
    """Strip inline adverts, newsletter/WhatsApp plugs, copyright/casino footers, and broken sub-kickers from prose."""
    cleaned = _plain(text)
    if not cleaned:
        return ''
    # Drop short Nigerian newspaper ellipsis sub-kickers (e.g. '...Presidential Air Fleet commander – Onanuga')
    if _KICKER_ELLIPSIS_RE.match(cleaned):
        stripped_k = _KICKER_ELLIPSIS_RE.sub('', cleaned).strip()
        if len(_words(stripped_k)) <= 18 or re.search(r'[—–-]\s*[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\s*$', stripped_k):
            return ''
        cleaned = stripped_k
    # Strip glued inline ad markers and promo/copyright tails FIRST so genuine reporting survives intact
    cleaned = re.sub(r'(?<=[.!?…”"\'\)])\s*(?:Advertisement)+(?=\s|$)', '', cleaned, flags=re.I)
    cleaned = _INLINE_JUNK_SPLIT_RE.sub('', cleaned).strip()
    if not cleaned or is_boilerplate_paragraph(cleaned):
        return ''
    return cleaned


_TAG_NOISE_WORDS = frozenset({
    # Wire / blog labels
    'just', 'breaking', 'update', 'updated', 'updates', 'watch', 'video', 'videos',
    'photo', 'photos', 'picture', 'pictures', 'exclusive', 'developing', 'alert', 'flash',
    'trending', 'latest', 'news', 'report', 'reports', 'story', 'stories', 'article',
    'articles', 'review', 'live', 'read', 'more', 'full', 'list', 'details', 'here',
    # Generic pronouns / determiners / conjunctions / prepositions / adverbs
    'others', 'other', 'another', 'some', 'many', 'most', 'much', 'several', 'both',
    'each', 'every', 'either', 'neither', 'such', 'same', 'very', 'also', 'only', 'even',
    'still', 'already', 'again', 'always', 'never', 'often', 'soon', 'then', 'than',
    'that', 'this', 'these', 'those', 'their', 'there', 'they', 'them', 'what', 'when',
    'where', 'which', 'while', 'with', 'without', 'within', 'from', 'into', 'onto',
    'over', 'under', 'amid', 'amidst', 'after', 'before', 'during', 'since', 'until',
    'between', 'among', 'through', 'throughout', 'against', 'about', 'around', 'across',
    'along', 'behind', 'beyond', 'toward', 'towards', 'despite', 'following', 'including',
    'according', 'however', 'meanwhile', 'further', 'because', 'although', 'though',
    # Common headline verbs & generic modifiers that appear Title-Cased in Nigerian wires
    'joint', 'postpone', 'postpones', 'postponed', 'delay', 'delays', 'delayed',
    'announce', 'announces', 'announced', 'reveal', 'reveals', 'revealed',
    'say', 'says', 'said', 'tell', 'tells', 'told', 'speak', 'speaks', 'spoke',
    'urge', 'urges', 'urged', 'call', 'calls', 'called', 'warn', 'warns', 'warned',
    'vow', 'vows', 'vowed', 'plan', 'plans', 'planned', 'seek', 'seeks', 'sought',
    'back', 'backs', 'backed', 'slam', 'slams', 'slammed', 'target', 'targets', 'targeted',
    'lead', 'leads', 'face', 'faces', 'faced', 'move', 'moves', 'moved',
    'boost', 'boosts', 'boosted', 'struggle', 'struggles', 'rename', 'renames', 'renamed',
    'introduce', 'introduces', 'introduced', 'confirm', 'confirms', 'confirmed',
    'deny', 'denies', 'denied', 'reject', 'rejects', 'rejected', 'approve', 'approves', 'approved',
    'suspend', 'suspends', 'suspended', 'cancel', 'cancels', 'cancelled', 'canceled',
    'begin', 'begins', 'began', 'start', 'starts', 'started', 'open', 'opens', 'opened',
    'close', 'closes', 'closed', 'end', 'ends', 'ended', 'launch', 'launches', 'launched',
    'unveil', 'unveils', 'unveiled', 'deploy', 'deploys', 'deployed', 'meet', 'meets',
    'visit', 'visits', 'visited', 'host', 'hosts', 'hosted', 'sign', 'signs', 'signed',
    'order', 'orders', 'ordered', 'probe', 'probes', 'probed', 'blame', 'blames', 'blamed',
    'accuse', 'accuses', 'accused', 'arrest', 'arrests', 'arrested', 'kill', 'kills', 'killed',
    'die', 'dies', 'died', 'dead', 'win', 'wins', 'lose', 'loses', 'lost', 'beat', 'beats',
    'rise', 'rises', 'rose', 'fall', 'falls', 'fell', 'drop', 'drops', 'dropped',
    'surge', 'surges', 'surged', 'hit', 'hits', 'make', 'makes', 'made', 'take', 'takes', 'took',
    'give', 'gives', 'gave', 'keep', 'keeps', 'kept', 'hold', 'holds', 'held',
    'show', 'shows', 'shown', 'come', 'comes', 'came', 'goes', 'went', 'become', 'becomes',
    'remain', 'remains', 'stay', 'stays', 'join', 'joins', 'joined', 'leave', 'leaves', 'left',
    'return', 'returns', 'returned', 'resign', 'resigns', 'resigned', 'sack', 'sacks', 'sacked',
    'name', 'names', 'named', 'pick', 'picks', 'picked', 'must', 'will', 'would', 'could', 'should',
    'first', 'second', 'third', 'last', 'next', 'high', 'low', 'good', 'best', 'better',
    'major', 'real', 'time', 'things', 'know', 'official', 'officials', 'public', 'local',
    'today', 'yesterday', 'tomorrow', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday',
    'saturday', 'sunday', 'january', 'february', 'march', 'april', 'june', 'july', 'august',
    'september', 'october', 'november', 'december',
    # Rival outlet names should never be our topic chips
    'leadership', 'punch', 'vanguard', 'thisday', 'nairametrics', 'daily post', 'premium times',
})


def sanitize_article_tags(
    tags,
    category_name: str = '',
    title: str = '',
    max_tags: int = 5,
) -> list[str]:
    """
    Filter noisy wire/verb/stopword chips ('JUST', 'Others', 'Postpone', 'Joint') from topic tags,
    and gracefully backfill meaningful entities (acronyms, places, desk name) when needed.
    """
    cleaned: list[str] = []
    seen: set[str] = set()

    def _try_add(raw_tag: str) -> None:
        t = _plain(str(raw_tag or '')).strip('.,:;!?\"\'()[]–—- ')
        if not t or len(t) < 2 or len(t) > 40:
            return
        # Drop pure numbers or single-letter junk
        if t.isdigit():
            return
        low = t.casefold()
        if low in _TAG_NOISE_WORDS:
            return
        # Multi-word tag: skip if every word is noise
        parts = [p.casefold() for p in _words(t)]
        if not parts or all(p in _TAG_NOISE_WORDS for p in parts):
            return
        if low in seen:
            return
        seen.add(low)
        cleaned.append(t)

    if isinstance(tags, (list, tuple)):
        for item in tags:
            _try_add(item)
            if len(cleaned) >= max_tags:
                return cleaned[:max_tags]

    # If filtering removed noisy legacy tags (leaving < 2 tags), extract high-signal entities from title
    if len(cleaned) < 2 and title:
        clean_t = strip_wire_headline_prefix(title)
        # 1. All-caps acronyms (ADC, NDC, APM, CBN, INEC, NPFL, OPEC, EFCC, NATO, UN, UK, US)
        for m in re.finditer(r'\b([A-Z]{2,6})\b', clean_t):
            tok = m.group(1)
            if tok.casefold() not in _TAG_NOISE_WORDS and tok not in ('IN', 'ON', 'AT', 'TO', 'BY', 'OF', 'AS', 'IS', 'IT', 'OR', 'AN', 'NO', 'SO', 'UP', 'IF'):
                _try_add(tok)
                if len(cleaned) >= max_tags:
                    break
        # 2. Clean capitalized proper nouns (excluding noise verbs/modifiers)
        if len(cleaned) < 3:
            for w in clean_t.split():
                tok = w.strip(".,:;!?\"'()[]‘’“”")
                if len(tok) >= 4 and tok[0].isupper() and not tok.isupper():
                    _try_add(tok)
                    if len(cleaned) >= max_tags:
                        break

    if len(cleaned) < 2 and category_name:
        _try_add(category_name)

    return cleaned[:max_tags]


def clean_editor_block(block):
    """Keep inline editorial formatting and safe links in both preview and publication."""
    from bleach import clean

    def inline(value):
        if not isinstance(value, str) or '<' not in value:
            return value
        return clean(value, tags=['a', 'b', 'strong', 'i', 'em', 'u', 's', 'br', 'sub', 'sup'],
                     attributes={'a': ['href', 'title']}, protocols=['http', 'https', 'mailto'], strip=True)

    if block.get('type') in ('paragraph', 'text'):
        return dict(block, content=inline(block.get('content', '')))
    if block.get('type') == 'list' and isinstance(block.get('items'), list):
        return dict(block, items=[inline(item) for item in block['items']])
    return block


def is_unplayable_video_url(url: str) -> bool:
    """Reject empty URLs, Akamai multi-bitrate .csmil/HLS fragments, and broken non-playable streams."""
    u = (url or '').strip()
    if not u:
        return True
    low = u.lower()
    if any(bad in low for bad in ('.csmil', ',avc_', 'hlsvod.', '.m3u8')):
        return True
    return False


def public_story_blocks(blocks):
    for block in blocks or ():
        if not isinstance(block, dict):
            continue
        kind = block.get('type')
        if kind == 'video' and is_unplayable_video_url(block.get('url')):
            continue
        if kind == 'paragraph':
            raw_content = block.get('content')
            plain = _plain(raw_content)
            # Strip glued inline advert/promo/copyright tails FIRST so genuine reporting survives intact
            if isinstance(raw_content, str) and (
                _INLINE_JUNK_SPLIT_RE.search(plain)
                or re.search(r'(?<=[.!?…”"\'\)])\s*(?:Advertisement)+(?=\s|$)', plain, flags=re.I)
            ):
                stripped = re.sub(r'(?<=[.!?…”"\'\)])\s*(?:Advertisement)+(?=\s|$)', '', raw_content, flags=re.I)
                stripped = _INLINE_JUNK_SPLIT_RE.sub('', stripped).strip()
                plain = _plain(stripped)
                if not plain or is_boilerplate_paragraph(plain):
                    continue
                block = dict(block, content=stripped)
            elif is_boilerplate_paragraph(plain):
                continue
        elif kind == 'heading':
            plain = _plain(block.get('content'))
            if not plain or _PROMO_HEADING_RE.search(plain) or is_boilerplate_paragraph(plain):
                continue
        elif kind in ('quote', 'pullquote'):
            text = block.get('text' if kind == 'quote' else 'content')
            plain = _plain(text)
            if not plain or is_quote_placeholder(plain) or is_boilerplate_paragraph(plain):
                continue
            if kind == 'quote' and is_quote_placeholder(block.get('attribution')):
                block = {k: v for k, v in block.items() if k != 'attribution'}
        elif kind == 'list' and isinstance(block.get('items'), list):
            clean_items = [
                item for item in block['items']
                if isinstance(item, str) and not is_boilerplate_paragraph(_plain(item))
            ]
            if not clean_items:
                continue
            if len(clean_items) != len(block['items']):
                block = dict(block, items=clean_items)
        yield clean_editor_block(block)


_SKIP_TAGS = frozenset({'aside', 'footer', 'header', 'nav', 'script', 'style', 'template',
                       'iframe', 'noscript', 'form', 'svg', 'button', 'dialog', 'figure', 'figcaption',
                       'video', 'audio'})
_VOID_TAGS = frozenset({'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
                       'meta', 'param', 'source', 'track', 'wbr'})
_NON_EDITORIAL = re.compile(
    r'(?:^|[\s_-])(?:advert(?:isement)?|adslot|ad-?unit|ad-?box|ad-?wrap|ad-?container|adsbygoogle|dfp|taboola|outbrain|mgid|'
    r'sponsored|promoted|promo|promo-?box|inline-?promo|in-?article-?promo|recommendations|recommended|related|related-?posts|'
    r'also-?read|read-?also|read-?more|more-?stories|more-?on|see-?also|trending|most-?read|popular-?posts|'
    r'footer|site-?footer|entry-?footer|article-?footer|copyright|masthead|site-?header|bottom-?bar|disclaimer|'
    r'cookie|cookie-?banner|consent|gdpr|comment-?section|comments|newsletter|subscribe|signup|sign-?up|'
    r'paywall|paywall-?content|paywalled-?content|registration-?wall|membership|donate|donation|support-?box|'
    r'whatsapp|telegram|channel-?promo|cta-?box|cta-?banner|callout|app-?banner|app-?download|mobile-?app|'
    r'vjs-no-js|video-?js|social-?share|share-?bar|share-?buttons|author-?bio|author-?box|'
    r'post-?tags|tag-?list|topic-?list|breadcrumb|widget|sidebar|inline-?link|links-?list|'
    r'media-?caption|image-?caption|caption|after-?content|below-?content)(?:$|[\s_-])', re.I
)
_BOILERPLATE = _DROP_PARAGRAPH_RE


class _StoryReader(HTMLParser):
    """Gather visible article paragraphs and explicitly attributed block quotes."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.sections = [('document', [])]

    def handle_starttag(self, tag, attrs):
        if tag in _VOID_TAGS:
            if tag == 'br':
                self.handle_data(' ')
            return
        if tag == 'p' and self.stack and self.stack[-1]['tag'] == 'p':
            self.handle_endtag('p')
        attrs = dict(attrs)
        attr_blob = f"{attrs.get('class') or ''} {attrs.get('id') or ''} {attrs.get('data-component') or ''} {attrs.get('data-testid') or ''}"
        hidden = (
            (bool(self.stack) and self.stack[-1]['hidden']) or tag in _SKIP_TAGS
            or 'hidden' in attrs or attrs.get('aria-hidden') == 'true'
            or bool(re.search(r'(?:display\s*:\s*none|visibility\s*:\s*hidden)', attrs.get('style') or '', re.I))
            or bool(_NON_EDITORIAL.search(attr_blob))
        )
        section = self.stack[-1]['section'] if self.stack else 0
        if not hidden and tag in ('article', 'main'):
            section = len(self.sections)
            self.sections.append((tag, []))
        self.stack.append({'tag': tag, 'hidden': hidden, 'section': section, 'text': [], 'citation': []})

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if not (self.stack and not self.stack[-1]['hidden']):
            return
        in_cite = any(frame['tag'] == 'cite' for frame in self.stack)
        for frame in self.stack:
            if frame['tag'] == 'blockquote':
                frame['citation' if in_cite else 'text'].append(data)
            elif frame['tag'] == 'p' and not in_cite and not any(outer['tag'] == 'blockquote' for outer in self.stack):
                frame['text'].append(data)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i]['tag'] == tag:
                for frame in self.stack[i:]:
                    if not frame['hidden'] and frame['tag'] in ('p', 'blockquote'):
                        text = scrub_editorial_paragraph(''.join(frame['text']))
                        cite = _plain(''.join(frame['citation']))
                        if len(_words(text)) >= 6:
                            self.sections[frame['section']][1].append((text, cite))
                del self.stack[i:]
                break


# Inline quotations only qualify with explicit nearby attribution to a named
# speaker. Avoid guessing an identity from a previous paragraph or from a label.
_ATTRIBUTED_NAME = r"[A-Z][\w.'’\-]+(?:\s+(?:[A-Z][\w.'’\-]+|of|the|and|de|van|for|in|at|on)){1,7}"
_REPORTED = r'(?:said|told|stated|added|wrote|explained|announced|warned|asked|recalled|noted|insisted|declared|urged|stressed|argued|confirmed|revealed|remarked)'
_DIRECT_QUOTED = re.compile(r'“[^”\n]+”|"[^"\n]+"')
_INLINE_QUOTED = re.compile(r'“([^”]{14,520})”|"([^"]{14,520})"')
_ATTR_AFTER = re.compile(rf'^\s*[,;—–-]*\s*(?:({_ATTRIBUTED_NAME})\s+{_REPORTED}\b|{_REPORTED}\s+({_ATTRIBUTED_NAME})(?=\s*[,.;:]|\s+(?:in|on|at|during|after|to)\b|$))')
_ATTR_BEFORE = re.compile(rf'\b({_ATTRIBUTED_NAME})\s+{_REPORTED}(?:\s+(?:reporters|journalists|the\s+press|a\s+briefing|the\s+crowd|the\s+court|parliament|lawmakers|audiences?|[A-Z][\w\s]{{1,25}}))?\s*(?:that\s*)?[,;:]?\s*$')

# Reject journalist narration or third-person reporting mistakenly put inside a quote block
_NON_QUOTE_NARRATION_RE = re.compile(
    r'(?:'
    r'\b(?:confirmed\s+to|told\s+(?:bbc|cnn|reuters|ap|afp|punch|vanguard|channels|arise|premium\s+times|guardian|abc\d*|nbc|cbs|fox|dw|al\s+jazeera|thisday|the\s+nation|reporters?|journalists?))\b'
    r'|\b(?:according\s+to\s+(?:the\s+)?(?:indictment|statement|report|police|officials|prosecutors|court\s+documents?))\b'
    r'|^(?:the\s+(?:spokesperson|attorney|lawyer|minister|governor|president|agency|police|court)\s+(?:said|confirmed|stated|noted|added|announced)\s+that\b)'
    r'|^(?:he|she|they)\s+(?:said|told|confirmed|stated|added)\s+that\b'
    r')',
    re.I,
)

# Reject rival newsrooms, unnamed bureaus, or vague labels as speaker attributions
_BAD_QUOTE_ATTR_RE = re.compile(
    r'(?:'
    r'\b(?:bureau|correspondent|reporter|staff\s+writer|editorial\s+board|newsroom|news\s+desk|agency\s+report|wire\s+report)\b'
    r'|^(?:bbc|cnn|dw|reuters|afp|ap|nan|punch|vanguard|thisday|guardian|channels\s*tv|arise\s*news|premium\s+times|al\s+jazeera|daily\s+post|source|a\s+source|an\s+official|officials?|unnamed|anonymous|author|editor)$'
    r')',
    re.I,
)

_GLANCE_STOPWORDS = frozenset({
    'the', 'and', 'for', 'with', 'that', 'this', 'from', 'have', 'been', 'will', 'were', 'was',
    'are', 'has', 'had', 'not', 'but', 'into', 'over', 'after', 'before', 'about', 'their',
    'they', 'them', 'there', 'which', 'while', 'where', 'when', 'what', 'also', 'more', 'most',
    'some', 'many', 'such', 'than', 'then', 'only', 'very', 'just', 'said', 'says', 'told',
    'noted', 'added', 'stated', 'explained', 'reported', 'according', 'would', 'could', 'should',
    'being', 'during', 'under', 'between', 'through', 'against', 'within', 'without', 'other',
    'another', 'these', 'those', 'including', 'following', 'however', 'meanwhile', 'further',
})


def _content_words(value: str) -> list[str]:
    return [w for w in _words(_plain(value)) if len(w) >= 4 and w not in _GLANCE_STOPWORDS]


def _is_valid_quote_attribution(attr: str) -> bool:
    clean = _plain(attr).strip('—–- ,.;:')
    if not clean or len(clean) < 3 or len(clean) > 120:
        return False
    if is_quote_placeholder(clean) or _BAD_QUOTE_ATTR_RE.search(clean):
        return False
    # Must contain at least one letter-bearing word
    if len(_words(clean)) < 1:
        return False
    return True


def _extract_direct_quoted_spans(corpus: str) -> list[list[str]]:
    """Return tokenized spans of EVERY direct quotation ('...' / “...”) found inside the source corpus."""
    spans: list[list[str]] = []
    if not corpus:
        return spans
    for m in re.finditer(r'“([^”\n]{12,700})”|"([^"\n]{12,700})"', corpus):
        seg = _plain(m.group(1) or m.group(2) or '')
        toks = _words(seg)
        if len(toks) >= 4:
            spans.append(toks)
    return spans


def _clean_quote_punctuation(text: str) -> str:
    """Strip quote wrappers and convert journalistic trailing commas ('...,') to clean terminal punctuation."""
    t = _plain(text).strip('“”"\' ')
    if not t:
        return ''
    if t.endswith((',', ';')):
        t = t.rstrip(',; ').strip() + '.'
    return t


def verify_confirmed_quote(
    quote_text: str,
    attribution: str,
    source_text: str = '',
    quote_evidence=None,
) -> tuple[bool, str, str]:
    """
    Strictly verify that a quote block is a GENUINE, CONFIRMED direct quotation from the source corpus:
      1. Rejects placeholders, short fragments (< 5 words), and third-person journalist narration.
      2. Requires a real named speaker / spokesperson attribution (never a bureau, wire, or vague label).
      3. Ground-truth check: MUST match an extracted verified `quote_evidence` entry OR appear verbatim/near-verbatim
         inside actual quotation marks in `source_text` (>= 80% token match), with all figures grounded!
    """
    qtext = _clean_quote_punctuation(scrub_editorial_paragraph(quote_text))
    attr = _plain(attribution).strip('—–- ,.;:')
    q_toks = _words(qtext)
    if not qtext or is_quote_placeholder(qtext) or not (5 <= len(q_toks) <= 70):
        return False, '', ''
    if _NON_QUOTE_NARRATION_RE.search(qtext):
        return False, '', ''
    if not _is_valid_quote_attribution(attr):
        return False, '', ''

    # Ground-truth numbers check
    if source_text:
        src_nums = _numbers(source_text, include_words=True)
        q_nums = _numbers(qtext)
        if q_nums and (q_nums - src_nums):
            return False, '', ''

    q_set = set(q_toks)
    # 1. Check against pre-extracted confirmed quote_evidence list
    ev_list = quote_evidence if isinstance(quote_evidence, (list, tuple)) else []
    for ev in ev_list:
        ev_text = ev.get('text', '') if isinstance(ev, dict) else str(ev or '')
        ev_attr = ev.get('attribution', '') if isinstance(ev, dict) else ''
        ev_toks = _words(_plain(ev_text))
        if not ev_toks:
            continue
        ev_set = set(ev_toks)
        ov = len(q_set & ev_set) / float(max(1, min(len(q_set), len(ev_set))))
        seq = SequenceMatcher(None, q_toks, ev_toks, autojunk=False).ratio()
        if ov >= 0.80 or seq >= 0.78:
            # Prefer canonical verbatim evidence text & attribution when available
            best_text = _clean_quote_punctuation(ev_text) if seq >= 0.82 else qtext
            best_attr = _plain(ev_attr).strip('—–- ,.;:') if _is_valid_quote_attribution(ev_attr) else attr
            if not _NON_QUOTE_NARRATION_RE.search(best_text):
                return True, best_text, best_attr

    # 2. Check against actual direct quotation spans ("..." / “...”) in the combined source corpus
    if source_text:
        quoted_spans = _extract_direct_quoted_spans(source_text)
        for sp_toks in quoted_spans:
            sp_set = set(sp_toks)
            inter = len(q_set & sp_set)
            # Quote may be a clean subset of a longer verbatim quote in source, or full match
            cov_q = inter / float(max(1, len(q_set)))
            if cov_q >= 0.82 and inter >= 5:
                return True, qtext, attr
            # Handle multi-sentence quote assembled from adjacent quoted spans in source
        all_quoted_words = set()
        for sp_toks in quoted_spans:
            all_quoted_words.update(sp_toks)
        if all_quoted_words and (len(q_set & all_quoted_words) / float(max(1, len(q_set)))) >= 0.88 and len(q_toks) >= 8:
            # Verify at least one 5-word verbatim shingle exists inside the source text
            src_toks = _words(source_text)
            if _shingles(q_toks, 5) & _shingles(src_toks, 5):
                return True, qtext, attr
        return False, '', ''

    # If no source_text or quote_evidence was supplied (e.g. direct unit call), reject unless already clean
    return False, '', ''


def _quote_evidence(paragraphs):
    quotes = []
    seen = set()
    total_quote_words = 0

    def add(text, attribution):
        nonlocal total_quote_words
        text = _plain(text).strip('“”"\' ')
        attribution = _plain(attribution).strip('—–- ,.;:')
        key = ' '.join(_words(text))
        words = len(key.split())
        if not (5 <= words <= 48) or total_quote_words + words > 130 or len(quotes) >= 6:
            return
        if not _is_valid_quote_attribution(attribution):
            return
        if not key or key in seen or is_quote_placeholder(text) or _NON_QUOTE_NARRATION_RE.search(text):
            return
        seen.add(key)
        quotes.append({'quote_id': len(quotes) + 1, 'text': text, 'attribution': attribution})
        total_quote_words += words

    for paragraph, cite in paragraphs:
        if cite:
            add(paragraph, cite)
        for found in _INLINE_QUOTED.finditer(paragraph):
            name = _ATTR_AFTER.match(paragraph[found.end():])
            attribution = next((item for item in name.groups() if item), '') if name else ''
            if not attribution:
                name = _ATTR_BEFORE.search(paragraph[:found.start()])
                attribution = name.group(1) if name else ''
            if attribution:
                add(found.group(1) or found.group(2), attribution)
    return quotes


def extract_readable_story(html):
    """Use visible publisher prose, not hidden paywall fields or navigation."""
    reader = _StoryReader()
    reader.feed(html)
    reader.close()
    if reader.stack:
        reader.handle_endtag(reader.stack[0]['tag'])
    ranked = []
    for kind, blocks in reader.sections:
        unique = {}
        size = 0
        for text, cite in blocks:
            key = tuple(_words(text))
            if key in unique:
                continue
            if size + len(text) + 2 > MAX_SOURCE_CHARS or len(unique) >= MAX_SOURCE_PARAGRAPHS:
                break
            unique[key] = (text, cite)
            size += len(text) + 2
        eligible = list(unique.values())
        word_count = sum(len(key) for key in unique)
        ranked.append((kind, word_count, eligible))
    # Prefer real article markup, including thin articles: never replace a
    # publisher's teaser with unrelated text from the surrounding document.
    article_candidates = [entry for entry in ranked if entry[0] == 'article' and entry[2]]
    substantial = [entry for entry in article_candidates if entry[1] >= MIN_SOURCE_WORDS]
    main_candidates = [entry for entry in ranked if entry[0] == 'main' and entry[2]]
    choices = substantial or (main_candidates if not article_candidates else article_candidates) or ranked
    _, _, paragraphs = max(choices, key=lambda entry: entry[1])
    return paragraphs, _quote_evidence(paragraphs)


def source_word_count(detail):
    return len(_words(detail.get('text') or ''))


def has_enough_source(detail):
    # A syndicated title/description can inform a scanner, not a publishable
    # rewrite. A fully provided feed body is distinct from its short excerpt.
    if detail.get('source_kind') in ('excerpt', 'unavailable', 'restricted'):
        return False
    distinct_paragraphs = set()
    for part in re.split(r'\n\s*\n', detail.get('text') or ''):
        tokens = _words(part)
        if len(tokens) >= 10:
            distinct_paragraphs.add(tuple(tokens))
    return len(distinct_paragraphs) >= MIN_SOURCE_PARAGRAPHS and sum(map(len, distinct_paragraphs)) >= MIN_SOURCE_WORDS


def editorial_depth(detail):
    words = source_word_count(detail)
    if words >= 650:
        return '500–750 words across 10–15 distinct paragraphs', 280, 6
    if words >= 400:
        return '350–550 words across 8–12 distinct paragraphs', 240, 5
    if words >= 220:
        return '240–350 words across 6–9 distinct paragraphs', 165, 4
    return 'a concise 140–220 word story with at least five distinct paragraphs', 110, 4


def depth_gap(detail, clean_blocks):
    _, word_floor, paragraph_floor = editorial_depth(detail)
    paragraphs = [_words(_plain(b.get('content'))) for b in clean_blocks if b['type'] == 'paragraph']
    words = sum(map(len, paragraphs))
    substantial = sum(len(p) >= 12 for p in paragraphs)
    if words >= word_floor and substantial >= paragraph_floor:
        return ''
    return (f'The body has {words} words and {substantial} substantial paragraphs; '
            f'this source requires at least {word_floor} body words and {paragraph_floor} distinct '
            'paragraphs of at least 12 words each, excluding headlines, quotes and credits.')


def _shingles(words, n):
    return {tuple(words[i:i+n]) for i in range(len(words) - n + 1)}


_NUMBER = re.compile(r"(?<!\w)\d{1,3}(?:,\d{3})+(?:\.\d+)?%?|(?<!\w)\d+(?:\.\d+)?%?(?!\w)")
_WORD_NUMBERS = {
    'zero': '0', 'one': '1', 'two': '2', 'three': '3', 'four': '4', 'five': '5',
    'six': '6', 'seven': '7', 'eight': '8', 'nine': '9', 'ten': '10',
    'eleven': '11', 'twelve': '12', 'thirteen': '13', 'fourteen': '14', 'fifteen': '15',
    'sixteen': '16', 'seventeen': '17', 'eighteen': '18', 'nineteen': '19',
    'twenty': '20', 'thirty': '30', 'forty': '40', 'fifty': '50',
    'sixty': '60', 'seventy': '70', 'eighty': '80', 'ninety': '90',
    'first': '1', 'second': '2', 'third': '3', 'fourth': '4', 'fifth': '5',
}


def _numbers(value, include_words=False):
    found = set()
    for m in _NUMBER.finditer(value):
        raw = m.group().replace(',', '')
        found.add(raw)
        if raw.endswith('%'):
            found.add(raw[:-1])
        else:
            found.add(raw + '%')
    if include_words:
        for w in _words(value):
            if w in _WORD_NUMBERS:
                num = _WORD_NUMBERS[w]
                found.add(num)
                found.add(num + '%')
    return found


def _strip_short_scare_quotes(text: str) -> str:
    """Unwrap 1-3 word quoted terms (e.g. "Rust Belt") while leaving spoken direct quotes intact for verification."""
    def _repl(m: re.Match) -> str:
        inner = m.group(0)[1:-1].strip()
        if 1 <= len(_words(inner)) <= 3 and not re.search(r'[.!?]$', inner):
            return inner
        return m.group(0)
    return _DIRECT_QUOTED.sub(_repl, text)


class EditorialReviewRequired(ValueError):
    pass


def prepare_ai_blocks(detail, ai_doc):
    """Verify quotes server-side and evaluate substance before publication."""
    source_text = detail.get('text') or ''
    source_tokens = _words(source_text)
    source_shingles = _shingles(source_tokens, 20)
    source_numbers = _numbers(source_text + ' ' + (detail.get('title') or ''), include_words=True)
    authentic = {q['quote_id']: q for q in (detail.get('quote_evidence') or [])}
    raw_blocks = ai_doc.get('blocks')
    clean = []
    paragraphs = []
    quote_ids = set()
    warnings = []

    head_and_metadata = ' '.join(
        _strip_short_scare_quotes(_plain(ai_doc.get(field))) for field in ('title', 'subtitle', 'summary')
    )
    bullets = ai_doc.get('bullets')
    if isinstance(bullets, list):
        head_and_metadata += ' ' + ' '.join(_strip_short_scare_quotes(_plain(value)) for value in bullets)
    if _DIRECT_QUOTED.search(head_and_metadata):
        warnings.append('Verify phrasing in the headline or summary marked as a direct quote.')
    if source_shingles & _shingles(_words(head_and_metadata), 20):
        warnings.append('Rewrite wording that closely matches the source.')
    if _numbers(head_and_metadata) - source_numbers:
        warnings.append('Check figures not found in the source evidence.')

    for b in raw_blocks if isinstance(raw_blocks, list) else []:
        if not isinstance(b, dict):
            continue
        kind = b.get('type', 'paragraph')
        if kind == 'quote':
            ident = b.get('quote_id')
            if type(ident) is int and ident in authentic and ident not in quote_ids:
                evidence = authentic[ident]
                if any(_numbers(evidence['text']) - source_numbers):
                    continue
                clean.append({'type': 'quote', 'text': evidence['text'], 'attribution': evidence['attribution']})
                quote_ids.add(ident)
            continue

        # Do not let an unverified direct quote slip through a 'pullquote' block.
        if kind not in ('paragraph', 'heading'):
            continue
        text = _strip_short_scare_quotes(_plain(b.get('content')))
        if not text or is_quote_placeholder(text):
            continue
        tokens = _words(text)
        if kind == 'heading' and len(tokens) < 2:
            continue
        if _DIRECT_QUOTED.search(text):
            warnings.append('Unverified direct quotes were omitted from the draft.')
            continue
        if source_shingles & _shingles(tokens, 20):
            warnings.append('Rewrite wording that closely matches the source.')
            continue
        if _numbers(text) - source_numbers:
            warnings.append('Check figures not found in the source evidence.')
        if kind == 'paragraph':
            if any(tokens == old or (min(len(tokens), len(old)) >= 8 and
                    SequenceMatcher(None, old, tokens, autojunk=False).ratio() >= .84) for old in paragraphs):
                continue
            paragraphs.append(tokens)
            # Article paragraphs render editorial HTML for hand-written stories.
            # Model output is plain text, so escape it before adding new blocks.
            text = escape(text, quote=False)
        clean.append({'type': kind, 'content': text})

    if not paragraphs or sum(map(len, paragraphs)) < 12:
        raise EditorialReviewRequired('AI Desk did not produce enough usable original reporting. Open a fuller source or write the story in the editor.')
    if source_word_count(detail) < 150:
        warnings.append('Source is brief; verify details or add more source material.')
    if depth_gap(detail, clean):
        warnings.append('The draft is too short for the available source.')
    return clean, ' '.join(dict.fromkeys(warnings))


def extract_jsonld_article_body(html: str) -> list[tuple[str, str]]:
    """Extract clean paragraphs from structured JSON-LD articleBody when HTML markup is thin."""
    import json

    best_body = ''
    for m in re.finditer(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html or '', re.I | re.S):
        try:
            obj = json.loads(m.group(1))
        except Exception:
            continue
        stack = obj if isinstance(obj, list) else [obj]
        while stack:
            cur = stack.pop(0)
            if not isinstance(cur, dict):
                continue
            if isinstance(cur.get('@graph'), list):
                stack.extend(cur['@graph'])
            body = cur.get('articleBody')
            if isinstance(body, str) and len(body) > len(best_body):
                best_body = body

    if not best_body:
        return []

    raw_text = _plain(best_body)
    if len(_words(raw_text)) < 50:
        return []

    # Split into natural broadcast paragraphs (~2-3 sentences each if single blob)
    parts = [p.strip() for p in re.split(r'\n\s*\n+', best_body) if len(_words(_plain(p))) >= 6]
    if len(parts) < 3:
        sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+(?=[A-Z“"\'0-9])', raw_text) if len(_words(s)) >= 5]
        parts = []
        buf = []
        for s in sentences:
            buf.append(s)
            if len(buf) >= 2 and sum(len(_words(x)) for x in buf) >= 28:
                parts.append(' '.join(buf))
                buf = []
        if buf:
            parts.append(' '.join(buf))

    out = []
    seen = set()
    for p in parts[:MAX_SOURCE_PARAGRAPHS]:
        cleaned = scrub_editorial_paragraph(p)
        if not cleaned:
            continue
        key = tuple(_words(cleaned))
        if len(key) < 6 or key in seen:
            continue
        seen.add(key)
        out.append((cleaned, ''))
    return out


_PROMO_HEADING_RE = re.compile(
    r'^(?:related\s+(?:topics|stories|news|articles)|more\s+on\s+this\s+story|more\s+from\b|'
    r'read\s+(?:also|more)|also\s+read|see\s+also|watch\s*:|listen\s*:|advertisement|sponsored)\b',
    re.I,
)


_GENERIC_EDITORIAL_HEADING_RE = re.compile(
    r'\b(?:background|context|reaction|reactions|response|responses|timeline|overview|'
    r'analysis|impact|implications|history|earlier|next\s+steps?|what\s+happens?\s+next|'
    r'what\s+we\s+know|key\s+(?:details|points|facts)|official\s+statements?|legal|'
    r'broader|wider|outlook|developments|summary|details|update|updates)\b',
    re.I,
)


def _content_overlap_ratio(words_a: list[str], words_b: list[str]) -> float:
    sa, sb = set(words_a), set(words_b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / float(max(1, min(len(sa), len(sb))))


def _strip_unverified_inline_quotes(text: str, source_text: str, quote_evidence=None) -> str:
    """
    Keep confirmed verbatim inline quotes intact; unwrap quotation marks around
    unverified multi-word paraphrases so Desk AI never prints an unconfirmed direct quote.
    """
    if not text or not source_text or not _DIRECT_QUOTED.search(text):
        return text
    quoted_spans = _extract_direct_quoted_spans(source_text)
    ev_spans: list[list[str]] = []
    for ev in (quote_evidence or []):
        ev_t = ev.get('text', '') if isinstance(ev, dict) else str(ev or '')
        toks = _words(_plain(ev_t))
        if len(toks) >= 4:
            ev_spans.append(toks)
    all_spans = quoted_spans + ev_spans

    def _check_match(m: re.Match) -> str:
        inner = m.group(0)[1:-1].strip()
        toks = _words(inner)
        if len(toks) < 4:
            return m.group(0)
        qset = set(toks)
        for sp in all_spans:
            inter = len(qset & set(sp))
            if inter >= 4 and (inter / float(len(qset))) >= 0.78:
                return m.group(0)
        # Unconfirmed direct speech — unwrap quotation marks safely
        return inner

    return _DIRECT_QUOTED.sub(_check_match, text)


def deduplicate_article_blocks(blocks: list[dict], headline: str = '', subtitle: str = '') -> list[dict]:
    """
    Zero-Repetition & Anti-Contamination Engine:
      1. Eliminates repeated facts/sentences across paragraphs (lexical + bigram + sequence overlap).
      2. Eliminates verbatim quote-block echoes repeated inside surrounding prose paragraphs.
      3. Strips unrelated multi-story live-blog / roundup sections that bleed onto the end of a story.
      4. Guarantees clean structural rhythm (no leading, back-to-back, or dangling headings).
    """
    if not blocks:
        return []

    # Collect confirmed quote blocks first so we can suppress verbatim echoes in body paragraphs
    quote_word_sets: list[set[str]] = []
    for b in blocks:
        if isinstance(b, dict) and b.get('type') == 'quote':
            cw = set(_content_words(b.get('text') or ''))
            if len(cw) >= 4:
                quote_word_sets.append(cw)

    # First pass: drop off-topic trailing roundup/live-blog sections (e.g. unrelated second story)
    filtered_sections: list[dict] = []
    opening_paras: list[str] = [
        _plain(b.get('content') or '')
        for b in blocks
        if isinstance(b, dict) and b.get('type') == 'paragraph'
    ][:2]
    anchor_kw = set(_content_words(f"{headline} {subtitle} {' '.join(opening_paras)}"))

    idx = 0
    paras_seen_so_far = 0
    while idx < len(blocks):
        blk = blocks[idx]
        if not isinstance(blk, dict):
            idx += 1
            continue
        btype = blk.get('type')
        if btype == 'heading' and paras_seen_so_far >= 3 and len(anchor_kw) >= 10:
            h_txt = _plain(blk.get('content') or '')
            # Gather all blocks in this section until next heading
            sec_end = idx + 1
            while sec_end < len(blocks) and blocks[sec_end].get('type') != 'heading':
                sec_end += 1
            sec_blocks = blocks[idx + 1:sec_end]
            sec_text = ' '.join(
                _plain(sb.get('content') or sb.get('text') or '')
                for sb in sec_blocks
                if isinstance(sb, dict) and sb.get('type') in ('paragraph', 'quote')
            )
            h_kw = set(_content_words(h_txt))
            sec_kw = set(_content_words(sec_text))
            if (
                len(h_kw) >= 2
                and not _GENERIC_EDITORIAL_HEADING_RE.search(h_txt)
                and len(h_kw & anchor_kw) == 0
                and len(sec_kw) >= 14
                and len(sec_kw & anchor_kw) <= 1
            ):
                # Off-topic unrelated second news story leaked from a roundup/live-blog — drop section
                idx = sec_end
                continue
        filtered_sections.append(blk)
        if btype == 'paragraph':
            paras_seen_so_far += 1
        idx += 1

    # Second pass: sentence-level & paragraph-level anti-repetition + quote-echo pruning
    out: list[dict] = []
    prior_para_cwords: list[set[str]] = []
    prior_para_tokens: list[list[str]] = []
    prior_sent_cwords: list[set[str]] = []
    prior_sent_bigrams: list[set[tuple[str, str]]] = []
    prior_sent_tokens: list[list[str]] = []
    seen_headings: set[str] = set()

    for blk in filtered_sections:
        btype = blk.get('type')
        if btype == 'heading':
            h_plain = _plain(blk.get('content') or '')
            h_key = ' '.join(_words(h_plain))
            if not h_key or h_key in seen_headings:
                continue
            if not out or out[-1].get('type') == 'heading':
                continue
            seen_headings.add(h_key)
            out.append(blk)
            continue

        if btype != 'paragraph':
            out.append(blk)
            continue

        raw_html = blk.get('content') or ''
        plain = _plain(raw_html)
        if not plain:
            continue
        p_tokens = _words(plain)
        p_cwords_list = _content_words(plain)
        p_cwords = set(p_cwords_list)

        # Always keep paragraph 1 intact (unless it's a verbatim duplicate of a quote block)
        if not prior_para_tokens:
            prior_para_tokens.append(p_tokens)
            prior_para_cwords.append(p_cwords)
            for s in re.split(r'(?<=[.!?])\s+', plain):
                scw = _content_words(s)
                if len(scw) >= 4:
                    prior_sent_cwords.append(set(scw))
                    prior_sent_bigrams.append({(scw[k], scw[k + 1]) for k in range(len(scw) - 1)})
                    prior_sent_tokens.append(_words(s))
            out.append(blk)
            continue

        # Whole-paragraph near-duplicate check against every prior paragraph
        is_dup_para = False
        for old_toks, old_cw in zip(prior_para_tokens, prior_para_cwords):
            if p_tokens == old_toks:
                is_dup_para = True
                break
            if len(p_tokens) >= 8 and len(old_toks) >= 8:
                if SequenceMatcher(None, old_toks, p_tokens, autojunk=False).ratio() >= 0.72:
                    is_dup_para = True
                    break
            if len(p_cwords) >= 6 and len(old_cw) >= 6:
                shared = len(p_cwords & old_cw)
                new_unique = len(p_cwords - old_cw)
                if (shared / float(len(p_cwords))) >= 0.56 and new_unique < 7:
                    is_dup_para = True
                    break
        if is_dup_para:
            continue

        # Sentence-level pruning: drop individual repeated sentences or verbatim quote-block echoes
        sents = [s.strip() for s in re.split(r'(?<=[.!?])\s+', plain) if s.strip()]
        kept_sents: list[str] = []
        pruned_any = False
        for s in sents:
            s_toks = _words(s)
            scw_list = _content_words(s)
            scw = set(scw_list)
            s_bi = {(scw_list[k], scw_list[k + 1]) for k in range(len(scw_list) - 1)}

            # Suppress verbatim echo of a standalone verified quote block
            if len(scw) >= 5 and any(
                (len(scw & qcw) / float(max(1, min(len(scw), len(qcw))))) >= 0.68
                for qcw in quote_word_sets
            ):
                pruned_any = True
                continue

            # Suppress near-duplicate restatement of an earlier sentence
            dup_sent = False
            if len(scw) >= 5:
                for p_scw, p_sbi, p_stoks in zip(prior_sent_cwords, prior_sent_bigrams, prior_sent_tokens):
                    ov_cw = len(scw & p_scw) / float(len(scw))
                    new_cw = len(scw - p_scw)
                    if ov_cw >= 0.65 and new_cw <= 4:
                        dup_sent = True
                        break
                    if s_bi and p_sbi and len(s_bi) >= 3:
                        bi_ov = len(s_bi & p_sbi) / float(len(s_bi))
                        if bi_ov >= 0.55 and new_cw <= 4:
                            dup_sent = True
                            break
                    if len(s_toks) >= 8 and len(p_stoks) >= 8:
                        if SequenceMatcher(None, p_stoks, s_toks, autojunk=False).ratio() >= 0.74:
                            dup_sent = True
                            break
            if dup_sent:
                pruned_any = True
                continue
            kept_sents.append(s)

        if not kept_sents:
            continue

        final_plain = ' '.join(kept_sents).strip()
        final_toks = _words(final_plain)
        if len(final_toks) < 6:
            continue

        # Preserve original escaped HTML if nothing was pruned; escape freshly if sentences were pruned
        final_content = escape(final_plain, quote=False) if pruned_any else raw_html
        final_cw_list = _content_words(final_plain)
        prior_para_tokens.append(final_toks)
        prior_para_cwords.append(set(final_cw_list))
        for ks in kept_sents:
            k_cw = _content_words(ks)
            if len(k_cw) >= 4:
                prior_sent_cwords.append(set(k_cw))
                prior_sent_bigrams.append({(k_cw[k], k_cw[k + 1]) for k in range(len(k_cw) - 1)})
                prior_sent_tokens.append(_words(ks))

        out.append({'type': 'paragraph', 'content': final_content})

    # Clean up any empty, back-to-back, or dangling headings left after deduplication
    cleaned_struct: list[dict] = []
    for blk in out:
        if blk.get('type') == 'heading':
            if not cleaned_struct or cleaned_struct[-1].get('type') == 'heading':
                continue
        cleaned_struct.append(blk)
    while cleaned_struct and cleaned_struct[-1].get('type') == 'heading':
        cleaned_struct.pop()
    return cleaned_struct


def sanitize_polished_blocks(detail: dict, ai_doc: dict) -> list[dict]:
    """
    Sanitize AI-fine-tuned or verbatim source blocks without discarding valid reporting.
    Removes editorial quote placeholders, adverts, rival-outlet related links, boilerplate
    credits, unconfirmed/fabricated quotes, journalist-narration fake quotes, dangling
    trailing headings, duplicates/repetitions, and raw HTML tags, while preserving rich
    paragraphs, subheadings, and confirmed verbatim source quotations.
    """
    detail_dict = detail if isinstance(detail, dict) else {}
    source_text = detail_dict.get('text') or ''
    raw_ev = detail_dict.get('quote_evidence') or []
    authentic = {
        q['quote_id']: q
        for q in raw_ev
        if isinstance(q, dict) and q.get('quote_id') is not None
    }
    raw_blocks = ai_doc.get('blocks') if isinstance(ai_doc, dict) else []
    clean: list[dict] = []
    seen_paras: list[list[str]] = []
    seen_quotes: set[str] = set()

    for b in raw_blocks if isinstance(raw_blocks, list) else []:
        if not isinstance(b, dict):
            continue
        kind = str(b.get('type') or 'paragraph').strip().lower()

        if kind == 'quote':
            ident = b.get('quote_id')
            if type(ident) is int and ident in authentic:
                ev = authentic[ident]
                ok_q, v_text, v_attr = verify_confirmed_quote(
                    ev.get('text', ''),
                    ev.get('attribution', ''),
                    source_text=source_text,
                    quote_evidence=raw_ev,
                )
                if ok_q:
                    qkey = ' '.join(_words(v_text))
                    if qkey and qkey not in seen_quotes:
                        seen_quotes.add(qkey)
                        clean.append({'type': 'quote', 'text': v_text, 'attribution': v_attr})
                continue

            raw_qt = b.get('text') or b.get('content') or ''
            raw_at = b.get('attribution') or ''
            if source_text or raw_ev:
                ok_q, v_text, v_attr = verify_confirmed_quote(
                    raw_qt,
                    raw_at,
                    source_text=source_text,
                    quote_evidence=raw_ev,
                )
                if not ok_q:
                    continue
                qkey = ' '.join(_words(v_text))
                if qkey in seen_quotes:
                    continue
                seen_quotes.add(qkey)
                clean.append({'type': 'quote', 'text': v_text, 'attribution': v_attr})
            else:
                # Direct unit calls with no source corpus: still reject narration & invalid attributions
                qtext = scrub_editorial_paragraph(raw_qt).strip('“”"\' ')
                attr = _plain(raw_at).strip('—–- ,.;:')
                if not qtext or is_quote_placeholder(qtext) or len(_words(qtext)) < 5 or _NON_QUOTE_NARRATION_RE.search(qtext):
                    continue
                if not _is_valid_quote_attribution(attr):
                    continue
                qkey = ' '.join(_words(qtext))
                if qkey in seen_quotes:
                    continue
                seen_quotes.add(qkey)
                clean.append({'type': 'quote', 'text': qtext, 'attribution': attr})
            continue

        if kind not in ('paragraph', 'heading'):
            continue

        text = scrub_editorial_paragraph(b.get('content'))
        if not text or is_quote_placeholder(text):
            continue
        if kind == 'paragraph' and source_text:
            text = _strip_unverified_inline_quotes(text, source_text, raw_ev)
        tokens = _words(text)
        if kind == 'heading':
            if len(tokens) < 2 or len(text) > 120 or _PROMO_HEADING_RE.search(text):
                continue
            # Never start an article with a heading or place two headings back-to-back
            if not clean or clean[-1]['type'] == 'heading':
                continue
            clean.append({'type': 'heading', 'content': escape(text, quote=False)})
            continue

        if len(tokens) < 6:
            continue
        if any(tokens == old or (min(len(tokens), len(old)) >= 8 and
                SequenceMatcher(None, old, tokens, autojunk=False).ratio() >= 0.84) for old in seen_paras):
            continue
        seen_paras.append(tokens)
        clean.append({'type': 'paragraph', 'content': escape(text, quote=False)})

    # Never leave a dangling heading at the very bottom of an article (e.g. scraped related link!)
    while clean and clean[-1]['type'] == 'heading':
        clean.pop()

    headline_ref = (ai_doc.get('title') if isinstance(ai_doc, dict) else '') or detail_dict.get('title') or ''
    subtitle_ref = (ai_doc.get('subtitle') if isinstance(ai_doc, dict) else '') or ''
    return deduplicate_article_blocks(clean, headline=headline_ref, subtitle=subtitle_ref)


def _clean_glance_line(text: str | None) -> str:
    """Clean one At-a-Glance summary or bullet line: no leading ellipses/bullets/kicker prefixes or raw quote wraps."""
    if not text or not isinstance(text, str):
        return ''
    line = scrub_editorial_paragraph(text)
    if not line:
        return ''
    line = re.sub(r'^(?:[•\-\*–—]+\s*|(?:BREAKING|JUST\s*IN|JUSTIN|UPDATE|WATCH|VIDEO)\s*:\s*)+', '', line, flags=re.I).strip()
    line = _KICKER_ELLIPSIS_RE.sub('', line).strip()
    # Unwrap raw outer quotation marks and reject any split half-quote fragment (unmatched opening OR closing quote)
    if len(line) >= 2 and line[0] in '“"\'' and line[-1] in '”"\'':
        line = line[1:-1].strip()
    if line.count('“') != line.count('”') or line.count('"') % 2 == 1:
        return ''
    if not line:
        return ''
    # Reject first-person raw speech fragments as bullets (e.g. 'We will not accept...')
    if re.match(r'^(?:I|We|My|Our|You)\s+(?:will|have|had|are|were|am|think|believe|want|must|cannot|can\'t)\b', line):
        return ''
    # Reject newspaper attribution fragments like 'Something happened – Onanuga'
    if re.search(r'\s+[—–-]\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\s*$', line) and len(_words(line)) < 16:
        return ''
    if line[-1] not in '.!?':
        line = line.rstrip(',;:') + '.'
    return line


def _text_similar(a: str, b: str, threshold: float = 0.64) -> bool:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    if wa == wb:
        return True
    sa, sb = set(wa), set(wb)
    jaccard_all = len(sa & sb) / float(max(1, len(sa | sb)))
    if jaccard_all >= 0.62:
        return True
    cwa, cwb = set(_content_words(a)), set(_content_words(b))
    if len(cwa) >= 4 and len(cwb) >= 4:
        jaccard_cw = len(cwa & cwb) / float(len(cwa | cwb))
        if jaccard_cw >= 0.50:
            return True
        min_ov = len(cwa & cwb) / float(min(len(cwa), len(cwb)))
        if min_ov >= 0.72 and min(len(cwa - cwb), len(cwb - cwa)) <= 3:
            return True
    return SequenceMatcher(None, wa, wb, autojunk=False).ratio() >= threshold


def build_clean_at_a_glance(
    headline: str | None = '',
    subtitle: str | None = '',
    raw_summary: str | None = '',
    raw_bullets=None,
    blocks=None,
    source_text: str = '',
) -> dict:
    """
    Produce a publication-grade BBC 'At a glance' package:
    - `summary`: 1–2 crisp complete sentences capturing the wider takeaway (never empty when body prose exists,
      never echoing headline or subtitle verbatim, never containing hallucinated figures)
    - `bullets`: 3 distinct, source-grounded factual takeaways covering different angles that NEVER repeat
      `summary`, `headline`, `subtitle`, or each other
    """
    head_clean = _plain(headline or '')
    sub_clean = _plain(subtitle or '')

    # Collect clean candidate sentences across the article body (lead, middle, conclusion)
    body_paras: list[str] = []
    quote_texts: list[str] = []
    for b in (blocks or ()):
        if not isinstance(b, dict):
            continue
        if b.get('type') == 'paragraph':
            p = scrub_editorial_paragraph(b.get('content'))
            if p and len(_words(p)) >= 6:
                body_paras.append(p)
        elif b.get('type') == 'quote':
            qt = _plain(b.get('text') or '')
            if qt:
                quote_texts.append(qt)

    full_grounding_corpus = f"{head_clean} {sub_clean} {' '.join(body_paras)} {' '.join(quote_texts)} {source_text or ''}".strip()
    valid_numbers = _numbers(full_grounding_corpus, include_words=True) if full_grounding_corpus else set()
    body_cwords = set(_content_words(full_grounding_corpus))

    body_sents: list[str] = []
    for p in body_paras:
        for s in re.split(r'(?<=[.!?])\s+', p):
            sc = _clean_glance_line(s)
            wc = len(_words(sc))
            if 8 <= wc <= 36:
                body_sents.append(sc)

    def _is_grounded_line(line: str) -> bool:
        if not line:
            return False
        if valid_numbers:
            line_nums = _numbers(line)
            if line_nums and (line_nums - valid_numbers):
                return False
        if len(body_cwords) >= 8:
            lcw = set(_content_words(line))
            if len(lcw) >= 4 and (len(lcw & body_cwords) / float(len(lcw))) < 0.30:
                return False
        return True

    # 1. Build clean, non-echoing executive summary
    summary = _clean_glance_line(raw_summary)
    bad_summary = (
        not summary
        or len(_words(summary)) < 11
        or not _is_grounded_line(summary)
        or (head_clean and _text_similar(summary, head_clean, threshold=0.72))
        or (sub_clean and _text_similar(summary, sub_clean, threshold=0.74))
    )
    if bad_summary:
        # Synthesize a crisp executive overview from the strongest non-echoing body sentence
        cand_sum = ''
        for s in body_sents:
            if head_clean and _text_similar(s, head_clean, threshold=0.72):
                continue
            if sub_clean and _text_similar(s, sub_clean, threshold=0.74):
                continue
            cand_sum = s
            break
        if not cand_sum and len(_words(sub_clean)) >= 11:
            cand_sum = _clean_glance_line(sub_clean)
        if not cand_sum and body_sents:
            cand_sum = body_sents[0]
        if cand_sum and len(_words(cand_sum)) < 17 and len(body_sents) >= 6:
            for s in body_sents:
                if (
                    not _text_similar(cand_sum, s, threshold=0.55)
                    and (not sub_clean or not _text_similar(s, sub_clean, threshold=0.72))
                ):
                    cand_sum = f"{cand_sum} {s}"
                    break
        summary = cand_sum[:360]

    # 2. Build 3 genuinely distinct, source-verified bullet takeaways
    bullets: list[str] = []
    head_cw = set(_content_words(head_clean))
    sum_cw = set(_content_words(summary))

    def _echoes_headline(b: str) -> bool:
        if not head_clean:
            return False
        bcw = set(_content_words(b))
        if len(bcw - head_cw) >= 4 and SequenceMatcher(None, _words(b), _words(head_clean), autojunk=False).ratio() < 0.78:
            return False
        return _text_similar(b, head_clean, threshold=0.74)

    def _try_add_bullet(raw_item: str, relaxed: bool = False) -> bool:
        b = _clean_glance_line(raw_item)
        wc = len(_words(b))
        if not (8 <= wc <= 34) or len(b) > 220:
            return False
        if not _is_grounded_line(b):
            return False
        if _echoes_headline(b):
            return False
        ref_thresh = 0.70 if relaxed else 0.60
        prev_thresh = 0.66 if relaxed else 0.56
        check_refs = [summary] if relaxed else [sub_clean, summary]
        if any(ref and _text_similar(b, ref, threshold=ref_thresh) for ref in check_refs):
            return False
        if any(_text_similar(b, prev, threshold=prev_thresh) for prev in bullets):
            return False
        bcw = set(_content_words(b))
        if len(bcw) >= 4:
            max_jacc_prev = 0.48 if relaxed else 0.40
            for prev in bullets:
                pcw = set(_content_words(prev))
                if pcw and (len(bcw & pcw) / float(len(bcw | pcw))) >= max_jacc_prev:
                    return False
            if sum_cw:
                sum_jacc = len(bcw & sum_cw) / float(len(bcw | sum_cw))
                new_beyond_sum = len(bcw - sum_cw)
                if sum_jacc >= (0.52 if relaxed else 0.44) and new_beyond_sum <= (2 if relaxed else 3):
                    return False
        bullets.append(b)
        return True

    if isinstance(raw_bullets, (list, tuple)):
        for relaxed_raw in (False, True):
            for item in raw_bullets:
                if len(bullets) >= 3:
                    break
                _try_add_bullet(str(item), relaxed=relaxed_raw)

    # Backfill distinct factual bullets spread across the article body (lead, middle, conclusion)
    if len(bullets) < 3 and body_sents:
        n = len(body_sents)
        ordered_idx = list(range(1, n)) + [0]
        if n >= 6:
            spread = [1, n // 3, (2 * n) // 3, 2, n - 2, n - 1]
            ordered_idx = spread + [i for i in range(n) if i not in spread]
        for relaxed_pass in (False, True):
            for idx in ordered_idx:
                if len(bullets) >= 3:
                    break
                if 0 <= idx < n:
                    _try_add_bullet(body_sents[idx], relaxed=relaxed_pass)

    # Final guard: if summary STILL almost verbatim equals subtitle and we have 3 strong bullets, try one distinct body line first
    if summary and sub_clean and _text_similar(summary, sub_clean, threshold=0.84) and bullets:
        alt_sum = ''
        for s in body_sents:
            if (
                not _text_similar(s, sub_clean, threshold=0.72)
                and not _text_similar(s, head_clean, threshold=0.72)
                and not any(_text_similar(s, b, threshold=0.60) for b in bullets)
            ):
                alt_sum = s
                break
        summary = alt_sum[:360] if alt_sum else ''

    return {
        'summary': summary[:380] if summary else '',
        'bullets': bullets[:3],
    }


