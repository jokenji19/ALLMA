"""Conservative detection of consecutive lexical loops, independent of topic."""
from bisect import bisect_left
import re
import unicodedata

NOTICE = 'Ho interrotto la risposta perché stava diventando ripetitiva. Puoi riprovare.'


def requested_repetition(request):
    if not isinstance(request, str):
        return False
    # Only an affirmative instruction outside quoted/code examples grants it.
    plain = re.sub(r'```.*?(?:```|$)|`[^`]*`|"[^"\n]*"|«[^»]*»', ' ', request, flags=re.S)
    for clause in re.split(r'[.!?;\n]', plain):
        if re.search(r"\b(non|mai|evita|evitare|senza|not|never|avoid|don['’]t)\b", clause, re.I):
            continue
        if (re.search(r'\b(ripeti|ripetere|repeat)\b', clause, re.I)
                and re.search(r'\b\d+\s+(volte|times)\b', clause, re.I)):
            return True
    return False


def repetition_start(text, *, checked_prefix=0):
    """Find the first loop. A clean prefix may be reused when appending text."""
    if not isinstance(text, str) or not text:
        return None
    # Code and numeric matrices legitimately contain repeated instructions/values.
    plain = re.sub(r'```.*?(?:```|$)', lambda m: ' '*len(m[0]), text, flags=re.S)
    words = list(re.finditer(r"[^\W\d_][\w’'-]*", plain, re.UNICODE))
    if len(words) < 6:
        return None
    first_end = 6
    if checked_prefix:
        # A token can extend the last word or complete a three-backtick fence.
        # Earlier endpoints were already checked, with identical words and gaps.
        first_end = max(6, bisect_left(words, checked_prefix - 2, key=lambda match: match.end()) + 1)
        offset = max(0, first_end - 32)  # Eight words repeated four times.
        words = words[offset:]
        first_end -= offset
    normalized = [unicodedata.normalize('NFKC', m[0]).casefold() for m in words]
    for end in range(first_end, len(words)+1):
        for size in range(1, min(8, end//4)+1):
            repeats = 6 if size == 1 else 4
            start = end - size*repeats
            if start < 0:
                continue
            block = normalized[start:start+size]
            if size == 1 and len(block[0]) < 3:
                continue
            if normalized[start:end] != block*repeats:
                continue
            # Do not join separate list entries or repetitions across code/URLs.
            gaps = [plain[words[i].end():words[i+1].start()] for i in range(start,end-1)]
            if any(re.search(r'[^\s,.!?;:]', gap) or gap.count('\n') > 1 for gap in gaps):
                continue
            return words[start].start()
    return None


def completion_with_compat(llm, prompt, options):
    """Remove only explicitly unsupported sampling kwargs before inference starts."""
    options = dict(options)
    while True:
        try:
            return llm(prompt, **options)
        except TypeError as error:
            match = re.search(r"unexpected keyword argument ['\"](repeat_last_n|repeat_penalty)['\"]",str(error))
            if not match or match[1] not in options:
                raise
            options.pop(match[1])


def memory_display(content, role):
    if role in ('assistant','bot') and repetition_start(content) is not None:
        return 'Risposta precedente con ripetizioni anomale. Esclusa dal contesto delle nuove risposte.'
    return content
