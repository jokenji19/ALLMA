"""Dated changes in the owner's expressed style, without conversation text."""
from copy import deepcopy

LIMIT = 48
MODES = ('care', 'exploration')
STAGES = ('suspended', 'integrated')
CAUSE_BY_FIELD = {
    'preferences': 'preference', 'requests': 'request',
    'feedback': 'feedback', 'disposition': 'disposition',
}


def response_mode(growth, owner):
    mode = growth['profiles'].get(owner, {}).get('response_disposition', {}).get('mode')
    return mode if mode in MODES else None


def style_state(expression, mode):
    def select(axes):
        return {axis: [item['value'], item['stage']] for axis, item in axes.items()}

    return {
        'preferences': expression['preferences'],
        'requests': select(expression['tendencies']),
        'feedback': {context: select(axes)
                     for context, axes in expression['outcome_learning']['contexts'].items()},
        'disposition': mode,
    }


def record(before, after, owner, previous_mode, mode, timestamp):
    """Add a checkpoint only when a preference, stage, value or disposition changes."""
    from .personality_development import empty_profile, view

    if before is after and previous_mode == mode:
        return after
    previous = style_state(view(before, owner), previous_mode)
    current = style_state(view(after, owner), mode)
    causes = [cause for field, cause in CAUSE_BY_FIELD.items() if previous[field] != current[field]]
    if not causes:
        return after
    profiles = after['profiles']
    profile = profiles.get(owner) or empty_profile()
    history = profile.get('timeline', [])
    checkpoint = {'at': timestamp, 'causes': causes, 'style': current}
    return dict(after, profiles={**profiles, owner: dict(profile, timeline=(history + [checkpoint])[-LIMIT:])})


def forget_axis(history, axis):
    """Remove a revoked axis from every checkpoint, including any trace of its changes."""
    filtered = []
    for entry in deepcopy(history):
        style = entry['style']
        style['preferences'].pop(axis, None)
        style['requests'].pop(axis, None)
        style['feedback'] = {context: {key: value for key, value in axes.items() if key != axis}
                             for context, axes in style['feedback'].items() if set(axes) - {axis}}
        previous = filtered[-1]['style'] if filtered else {
            'preferences': {}, 'requests': {}, 'feedback': {}, 'disposition': None}
        causes = [cause for field, cause in CAUSE_BY_FIELD.items() if style[field] != previous[field]]
        if causes:
            filtered.append(dict(entry, causes=causes))
    return filtered


def validate(history):
    from .personality_development import AXES, STYLE_CONTEXTS

    def validate_axes(values, staged=False):
        if not isinstance(values, dict):
            raise ValueError('Invalid historical styles')
        for axis, item in values.items():
            options = AXES.get(axis, ())
            if staged:
                if not isinstance(item, list) or len(item) != 2 or item[0] not in options or item[1] not in STAGES:
                    raise ValueError('Invalid historical tendency')
            elif item not in options:
                raise ValueError('Invalid historical preference')

    if not isinstance(history, list) or len(history) > LIMIT:
        raise ValueError('Invalid personality timeline')
    valid_causes = tuple(CAUSE_BY_FIELD.values())
    for entry in history:
        if (not isinstance(entry, dict) or set(entry) != {'at', 'causes', 'style'}
                or type(entry['at']) is not int or not 0 < entry['at'] <= 253402300799
                or not isinstance(entry['causes'], list) or not entry['causes']
                or len(entry['causes']) > len(valid_causes) or any(cause not in valid_causes for cause in entry['causes'])):
            raise ValueError('Invalid personality checkpoint')
        style = entry['style']
        if (not isinstance(style, dict) or set(style) != {'preferences', 'requests', 'feedback', 'disposition'}
                or style['disposition'] not in (*MODES, None)
                or not isinstance(style['feedback'], dict) or set(style['feedback']) - STYLE_CONTEXTS.keys()):
            raise ValueError('Invalid historical style profile')
        validate_axes(style['preferences'])
        validate_axes(style['requests'], staged=True)
        for values in style['feedback'].values():
            validate_axes(values, staged=True)
