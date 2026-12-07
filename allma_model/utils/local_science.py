"""Narrow reference-backed explanations for stable facts available offline."""
import re

from .output_contract import requested_sentence_count, requested_word_limit, valid_sentence_count, word_count


_EXPLANATIONS = (
    (
        r"(?:perché |come )?(?:si forma|si crea|si vede|compare) (?:un arcobaleno|l'arcobaleno)"
        r"(?:[.?!] descrivi il ruolo delle gocce d'acqua(?:, senza inventare fenomeni fisici)?)?",
        'NOAA · What Causes a Rainbow?',
        'https://www.nesdis.noaa.gov/about/k-12-education/optical-phenomena/what-causes-rainbow',
        (
            'L’arcobaleno si forma quando la luce del Sole entra nelle gocce d’acqua sospese nell’aria, si rifrange e si riflette al loro interno.',
            'All’uscita, la rifrazione devia i colori in misura diversa e li separa, formando l’arco che vediamo con il Sole alle spalle.',
        ),
    ),
    (
        r"(?:perché |come )?(?:si verifica|avviene|si forma) (?:un'eclissi lunare|l'eclissi lunare)"
        r'(?: e perché non (?:accade|succede|si verifica) (?:a ogni|ad ogni) luna piena)?',
        'NASA Science · Eclipses and the Moon',
        'https://science.nasa.gov/moon/eclipses/',
        (
            'Un’eclissi lunare si verifica quando la Luna piena entra nell’ombra della Terra, che si trova tra il Sole e la Luna.',
            'Poiché l’orbita lunare è inclinata rispetto a quella terrestre, di solito la Luna piena passa sopra o sotto l’ombra.',
        ),
    ),
)
SOURCE_URLS = frozenset(url for _, _, url, _ in _EXPLANATIONS)


def local_science_reply(message):
    if len(message) > 250:
        return None
    text = ' '.join(message.casefold().replace('’', "'").split()).rstrip('.?!')
    text = re.sub(r'^spiega (?:in (?:(?:al )?massimo \d+ parole|(?:una|due|tre|\d+) fras[ei]) )?', '', text)
    for form, title, url, sentences in _EXPLANATIONS:
        if not re.fullmatch(form, text):
            continue
        count = requested_sentence_count(message)
        limit = requested_word_limit(message)
        first, second = sentences
        answer = (first[:-1] + ' e ' + second[0].lower() + second[1:] if count == 1
                  else ' '.join(sentences))
        if valid_sentence_count(answer, count) and (limit is None or word_count(answer) <= limit):
            return (answer, 'local_science_reference', []), {
                'basis': 'bundled_paraphrase', 'network_used': False,
                'citation': {'title': title, 'url': url},
            }
    return None
