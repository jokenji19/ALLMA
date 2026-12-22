"""Validated voice language preferences, independent from autobiographical memory."""
import re
import math

LANGUAGES = {'it-IT': 'Italiano', 'en-US': 'English', 'fr-FR': 'Français',
             'de-DE': 'Deutsch', 'es-ES': 'Español', 'pt-BR': 'Português',
             'ja-JP': '日本語', 'ko-KR': '한국어', 'zh-CN': '中文',
             'ar-SA': 'العربية', 'hi-IN': 'हिन्दी', 'ru-RU': 'Русский',
             'nl-NL': 'Nederlands', 'pl-PL': 'Polski', 'tr-TR': 'Türkçe',
             'uk-UA': 'Українська'}
DEFAULT_TAGS = {tag.split('-')[0]: tag for tag in LANGUAGES}
KOKORO_SPEAKERS = {'if_sara': 35, 'im_nicola': 36}
SUPERTONIC_SPEAKERS = {'supertonic_3': 0}
SUPERTONIC_DEFAULT_RATE = 1.05
SUPERTONIC_LANGUAGES = frozenset(
    'ar bg cs da de el en es et fi fr hi hr hu id it ja ko lt lv nl pl pt ro ru sk sl sv tr uk vi'.split())


def language_tag(value, fallback='it-IT'):
    """Keep BCP-47 languages from Android; never silently map unknowns to Italian."""
    if not isinstance(value, str):
        return fallback
    value = value.strip().replace('_', '-')
    if not re.fullmatch(r'[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8}){0,3}', value):
        return fallback
    parts = value.split('-')
    if len(parts) == 1:
        return DEFAULT_TAGS.get(value.lower(), value.lower())
    return '-'.join([parts[0].lower()] + [p.upper() if len(p) == 2 else p.title() if len(p) == 4 else p for p in parts[1:]])


def voice_options(value=None):
    value = value if isinstance(value, dict) else {}
    language = value.get('language', 'it-IT')
    if language != 'auto':
        language = language_tag(language)
    voice = value.get('voice')
    if not isinstance(voice, str) or not (
            voice in ('automatic', 'android') or voice in KOKORO_SPEAKERS or voice in SUPERTONIC_SPEAKERS):
        voice = 'automatic'
    default_rate = SUPERTONIC_DEFAULT_RATE if voice == 'automatic' or voice in SUPERTONIC_SPEAKERS else 1
    rate = value.get('rate', default_rate)
    if type(rate) not in (int, float) or (type(rate) is float and not math.isfinite(rate)):
        rate = default_rate
    return {'language': language, 'allow_service_fallback': value.get('allow_service_fallback') is True,
            'voice': voice,
            'continuous': value.get('continuous') is True, 'rate': max(.85, min(1.15, rate))}
