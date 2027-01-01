"""Read and validate explicit output shapes."""
from dataclasses import dataclass
import json
import math
import re

from .chat_signals import NON_ASCII_STOPS, has_sentence_content, skip_graphic_prefix

_QUOTATION_MARKS = '"«»“”「」『』'
_SENTENCE_MARKS = '.!?…' + NON_ASCII_STOPS
_SENTENCE_BOUNDARY = re.compile(rf'[{_SENTENCE_MARKS}]+\ufe0f?')
_INLINE_TECHNICAL = re.compile(r'`[^`\n]*(?:`|(?=\n|$))|https?://[^\s<>«»“”"「」『』`]+', re.I)
_CLOSE_QUOTE = re.compile(r'["»”」』]+')
_AFTER_PAUSE = re.compile(r'\s*(\S)')
_PLAIN_SENTENCE_BREAK = re.compile(
    r'[.!?]+(?:["»”」』]|\*\*|__)*\s+(?P<next>\S)'
)
_CHAT_SENTENCE_COUNTS = (
    re.compile(r'\b(?:responde|escribe|explica)\s+en\s+([1-5]|una|dos|tres|cuatro|cinco)\s+(?:frases?|oraciones?)\b'
               r'|(?:^|(?<=[?!.]))\s*([1-5]|una|dos|tres|cuatro|cinco)\s+(?:frases?|oraciones?)\s+y\s+un\s+emoji\b', re.I),
    re.compile(r'(?:写|寫|回答|说|說|解释|解釋)(?:成)?\s*([1-5一两兩二三四五])\s*句'),
)
_CHAT_NUMBERS = {'una': 1, 'dos': 2, 'tres': 3, 'cuatro': 4, 'cinco': 5,
                 '一': 1, '两': 2, '兩': 2, '二': 2, '三': 3, '四': 4, '五': 5}

# Match a constraint attached to its command, never a format word anywhere in
# the question. These stay deliberately smaller than a natural-language parser.
_COMMAND = re.compile(
    r'\b(?:rispondi(?:mi)?|scrivi(?:mi)?|restituisci(?:mi)?|dammi|fornisci|usa|'
    r'output|answer|return|respond|write|provide|give|'
    r'(?:puoi|potresti|devi|riesci\s+a)\s+(?:risponder(?:e|mi)|scriver(?:e|mi)|restituir(?:e|mi))|'
    r'(?:can|could|would)\s+you\s+(?:please\s+)?(?:answer|respond|return)|'
    r'(?:anzi|invece|actually|instead),?)\s+', re.I)
_LEAD = r'(?:(?:con|in|with|using|usando|utilizzando)\s+)?'
_ONLY = r'(?:solo(?:\s+ed?\s+esclusivamente)?|soltanto|esclusivamente|only|un\s+(?:solo|unico))'
_FORMAT = (r'(?:(?:un|il|an?|the)\s+)?(?:(?:formato|format)\s+)?'
           r'(?:s[iì]\s*(?:o|oppure|/)\s*no\b|yes\s*(?:or|/)\s*no\b|'
           r'(?:(?:oggetto|object|documento|document)\s+)?(?:valid\s+)?json\b(?:\s+valido\b)?|'
           r'risultato\s+numerico\b|numeric\s+result\b|numero\b|number\b)')
_OBJECT = r'(?:(?:la\s+risposta|alla(?:\s+seguente)?\s+domanda|the\s+answer|per\s+favore|please)\s+)?'
_PREFIX_CONSTRAINT = re.compile(_OBJECT + _LEAD + _ONLY + r'\s+' + _LEAD + r'(?P<format>' + _FORMAT + r')', re.I)
_SUFFIX_CONSTRAINT = re.compile(
    _OBJECT + _LEAD + r'(?P<format>' + _FORMAT + r')\s*,?\s*'
    r'(?:solo|soltanto|only|senza\s+(?:aggiungere\s+)?altro|without\s+anything\s+else)\b', re.I)
_BARE_CONSTRAINT = re.compile(_LEAD + r'(?P<format>' + _FORMAT + r')', re.I)
_REVISION = re.compile(r'\b(?:anzi|invece|piuttosto|rettifico|actually|instead)\b', re.I)
_QUOTED = re.compile(
    r'```.*?(?:```|$)|`[^`]*(?:`|$)|"(?:\\.|[^"\\])*(?:"|$)|'
    r'«[^»]*(?:»|$)|“[^”]*(?:”|$)|'
    r"(?<!\w)'(?:\\.|[^'\\])*(?:'|$)", re.S)


def _contract_text(request):
    # Literal labels may be quoted in a real constraint: "sì" oppure "no".
    # Quoted instructions, code and examples remain data, not commands.
    labels = {'json', 'sì', 'si', 'no', 'yes'}
    def replace(match):
        value = match[0].strip('`"«»“”\'').strip()
        if match[0].startswith('```'):
            return ' ' * len(match[0])
        if value.casefold() == 'json' and not re.search(
                r'\b(?:con|in|with|using|formato|format)\s*$', (request or '')[max(0,match.start()-64):match.start()], re.I):
            return ' ' * len(match[0])
        return value if value.casefold() in labels else ' ' * len(match[0])
    return _QUOTED.sub(replace, request or '')


_DIRECTIVE = r'(?:^|(?<=[.!?;\n]))[ \t]*'
_ORDERED_HEADINGS = re.compile(
    _DIRECTIVE + r'(?:numer(?:a(?:ne)?|ali|ale)|number)\s+(?:(?:i|le|gli|the)\s+)?'
    r'(?:(?P<count>[1-9][0-9]?|[^\W\d_]+)\s+)?'
    r'(?:passaggi|passi|punti|sezioni|fasi|steps|points|sections|stages)\s+'
    r'(?:in quest[’\']?o ordine|nell[’\']ordine(?: seguente)?|in (?:this|the following) order)\s*:'
    r'\s*(?P<labels>[^.!?;\n]{3,420})', re.I)
_FINAL_LINE = re.compile(
    _DIRECTIVE + r'(?:(?:dopo|after)\s+[^,.;!?\n]{1,60}[, \t]+)?'
    r'(?:chiudi|concludi|termina|end|close|finish)\s+(?:con (?:la|una) riga|with (?:the|a) line)'
    r'\s*:?[ \t]*(?P<quote>[«“"`])(?P<line>[^»”"`\r\n]{1,100})[»”"`]'
    r'(?=\s*(?:[.!?;\n]|$))', re.I)
_LABEL = re.compile(r"[^\W\d_][^\W_]*(?:[ ’'/-][^\W_]+){0,7}\Z")
_SECTION_HEADING = re.compile(
    r'^(?P<indent> {0,3})(?P<heading>#{1,6}[ \t]+)?'
    r'(?P<marker>(?P<number>[1-9][0-9]{0,2})[.)][ \t]+|[-+*][ \t]+)?'
    r'(?P<label>\*{0,2}[^\W\d_][^:\n*]{0,60}?\*{0,2})[ \t]*(?P<colon>:|$)', re.M)
# Markdown often puts the ordinal or separator inside the bold span.
# Only canonicalize a known label. Its number still has to pass the order checks.
_MARKDOWN_STEP = re.compile(
    r'^(?P<prefix> {0,3}(?:#{1,6}[ \t]+)?)'
    r'(?P<outer>\*\*)?(?P<number>[1-9]\d{0,2})[.)][ \t]+'
    r'(?(outer)|\*\*)(?P<label>[^*\n:]{1,60}?)(?P<colon>:?)\*\*(?=[ \t]*(?:$|:)|[ \t]+)', re.M)
_CODE_BLOCK = re.compile(r'^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*(?=\n|$)', re.M | re.S)
_CODE_FENCE = re.compile(r'^ {0,3}(?:```|~~~)', re.M)
_LAYOUT_NUMBERS = ('uno due tre quattro cinque sei sette otto nove dieci undici dodici '
                   'tredici quattordici quindici sedici diciassette diciotto diciannove venti').split()
_ENGLISH_NUMBERS = ('one two three four five six seven eight nine ten eleven twelve thirteen '
                    'fourteen fifteen sixteen seventeen eighteen nineteen twenty').split()


def _label_key(text):
    return ' '.join(text.strip('* \t').casefold().replace('’', "'").split())


@dataclass(frozen=True)
class RequestedLayout:
    labels: tuple[str, ...] = ()
    closing_line: str = ''

    def __bool__(self):
        return bool(self.labels or self.closing_line)

    def render(self, text):
        """Apply explicit presentation to complete prose, preserving its body."""
        plain = _CODE_BLOCK.sub(lambda block: re.sub(r'[^\n]', ' ', block[0]), text)
        if not text or _CODE_FENCE.search(plain):
            return text, False
        body = text
        if self.closing_line:
            markers = [line for line in re.finditer(r'^.*$', plain, re.M)
                       if line[0].strip(' *«»“”"`\t').casefold() == self.closing_line.casefold()]
            if len(markers) > 1:
                return text, False
            if markers:
                line = markers[0]
                start = line.start()
                end = line.end()
                if start:
                    start -= 1  # Consume the newline before the relocated marker.
                body = (body[:start] + body[end:]).strip('\n')
                plain = (plain[:start] + plain[end:]).strip('\n')
        if self.labels:
            expected = [_label_key(label) for label in self.labels]
            def canonical_step(match):
                label = match['label'].strip()
                if _label_key(label) not in expected:
                    return match[0]
                return f"{match['prefix']}{match['number']}. **{label}**{match['colon']}"

            if '**' in plain:
                # Match only outside code. Offsets in plain and body must stay aligned.
                edits = [(step.start(), step.end(), canonical_step(step))
                         for step in _MARKDOWN_STEP.finditer(plain)]
                for start, end, fixed in reversed(edits):
                    if fixed != plain[start:end]:
                        body = body[:start] + fixed + body[end:]
                        plain = plain[:start] + fixed + plain[end:]
            headings = [match for match in _SECTION_HEADING.finditer(plain)
                        if match['colon'] or match['marker'] or match['heading']
                        or _label_key(match['label']) in expected]
            labeled = [match for match in headings if _label_key(match['label']) in expected]
            numbered = [match for match in headings if match['number']]
            # Normally use exact headings. A different heading can be corrected
            # only if the matching topic occurs in that section's own body and
            # the full sequence has one unambiguous heading per requested item.
            if len(labeled) == len(expected):
                selected = labeled
            elif [match['number'] for match in numbered] == [str(i) for i in range(1, len(expected) + 1)]:
                # Inline labels such as "Action:" belong to each numbered
                # section. They should not become candidate section headings.
                selected = numbered
            else:
                selected = headings
            if (len(selected) != len(expected)
                    or any(match['number'] and match not in selected for match in headings)):
                return text, False
            edits = []
            for index, (match, label, key) in enumerate(zip(selected, self.labels, expected)):
                observed = _label_key(match['label'])
                if observed != key:
                    end = selected[index + 1].start() if index + 1 < len(selected) else len(body)
                    if (observed in expected or not re.search(r'(?<!\w)' + re.escape(key) + r'(?!\w)',
                            _label_key(plain[match.end():end]))):
                        return text, False
                    old_label = match['label']
                    bare = old_label.strip('* \t')
                    title = label[:1].upper() + label[1:]
                    edits.append((match.start('label'), match.end('label'), old_label.replace(bare, title, 1)))
                if match['number'] != str(index + 1):
                    marker_start = match.end('heading') if match['heading'] else match.end('indent')
                    edits.append((marker_start, match.start('label'), f'{index + 1}. '))
            for start, stop, replacement in sorted(edits, reverse=True):
                body = body[:start] + replacement + body[stop:]
        if self.closing_line:
            if not body.strip():
                return text, False
            body = body.rstrip() + '\n\n' + self.closing_line
        return body, True


def requested_layout(request):
    """Recognize ordered headings and a literal closing line on direct requests."""
    request = request or ''
    quoted = list(_QUOTED.finditer(request))

    def outside_quotes(match):
        return not any(span.start() <= match.start() < span.end() for span in quoted)

    lists = [match for match in _ORDERED_HEADINGS.finditer(request) if outside_quotes(match)]
    labels = ()
    if len(lists) == 1:
        match = lists[0]
        count_word = (match['count'] or '').casefold()
        counts = {word: n for words in (_LAYOUT_NUMBERS, _ENGLISH_NUMBERS) for n, word in enumerate(words, 1)}
        count = int(count_word) if count_word.isdecimal() else counts.get(count_word)
        pieces = re.split(r',\s*', match['labels'].strip())
        if count == len(pieces) + 1:
            pieces[-1:] = re.split(r'\s+(?:e|and)\s+', pieces[-1], maxsplit=1, flags=re.I)
        pieces = [re.sub(r'^(?:e|and)\s+', '', piece.strip(), flags=re.I) for piece in pieces]
        if ((not count_word or count == len(pieces)) and 2 <= len(pieces) <= 30
                and len({_label_key(piece) for piece in pieces}) == len(pieces)
                and all(_LABEL.fullmatch(piece) for piece in pieces)):
            labels = tuple(pieces)
    endings = {match['line'].strip() for match in _FINAL_LINE.finditer(request)
               if outside_quotes(match) and match['quote'].translate(str.maketrans('«“', '»”')) == request[match.end() - 1]}
    return RequestedLayout(labels, endings.pop() if len(endings) == 1 else '')


def requested_sentence_count(request):
    plain = re.sub(r'```.*?(?:```|$)|`[^`\n]*`|"[^"\n]*"|«[^»\n]*»|“[^”\n]*”|「[^」\n]*」',
                   ' ', request or '', flags=re.S)
    for pattern in _CHAT_SENTENCE_COUNTS:
        if match := pattern.search(plain):
            if re.search(r'\bno\s*$|(?:不要|不用|别|別|不必)\s*$', plain[max(0, match.start()-24):match.start()], re.I):
                return None
            if re.match(r'\s*(?:como m[aá]ximo|como m[ií]nimo|o menos|o m[aá]s)\b|\s*话?(?:以内|以上|以下|左右)',
                        plain[match.end():], re.I):
                return None
            number = next(group for group in match.groups() if group)
            return int(number) if number.isdigit() else _CHAT_NUMBERS[number.casefold()]
    if not re.search(r'\b(?:rispond\w*|spiega\w*|scrivi|restituisci|answer|respond|explain)\b', plain, re.I):
        return None
    match = re.search(r'\b(?:in|con|usa|using|scrivi)\s+(?:(?:esattamente|exactly)\s+)?(\d+|una|due|tre|quattro|cinque|one|two|three|four|five)\s+(?:frasi|frase|sentences|sentence)\b', plain, re.I)
    if not match or re.search(r'\b(?:non in|non con|non rispond\w*|non scrivi|almeno|massimo|circa|at least|at most)\b', plain, re.I):
        return None
    numbers = {'una':1,'due':2,'tre':3,'quattro':4,'cinque':5,'one':1,'two':2,'three':3,'four':4,'five':5}
    if match[1].isdigit() and len(match[1]) > 2:
        return None
    count = int(match[1]) if match[1].isdigit() else numbers[match[1].lower()]
    return count if 1 <= count <= 5 else None


def mask_inline_technical(text):
    """Hide punctuation in technical spans, keeping offsets for streaming."""
    def protect_literal(match):
        raw = match[0]
        if raw.startswith('`'):
            return '_' * len(raw)
        # The punctuation after a URL belongs to the surrounding sentence.
        url = raw.rstrip(_SENTENCE_MARKS)
        return '_' * len(url) + raw[len(url):]

    return _INLINE_TECHNICAL.sub(protect_literal, text)


def sentence_count(text):
    # Do not guess sentence boundaries in code, lists or abbreviations.
    if '```' in text or re.search(r'(?m:^\s*(?:~~~|(?:[-*]|\d+[.)])\s))', text):
        return None
    plain = mask_inline_technical(text.strip())
    if re.search(r'\b(?:dott|sig|prof|ecc|es|mr|dr)\.', plain, re.I):
        return None
    count = start = 0
    for boundary in _SENTENCE_BOUNDARY.finditer(plain):
        marks = boundary[0].rstrip('\ufe0f')
        closure = _CLOSE_QUOTE.match(plain, boundary.end())
        end = closure.end() if closure else boundary.end()
        after_graphics = skip_graphic_prefix(plain, end)
        following = _AFTER_PAUSE.match(plain, after_graphics)
        pause = marks != '.' and not marks.strip('.…')
        uppercase = bool(following and following[1].isupper())
        if (pause or closure) and following and not uppercase:
            continue  # Quoted speech or a pause can sit inside a sentence.
        if (not pause and not closure and not any(mark in NON_ASCII_STOPS for mark in marks)
                and end < len(plain) and not plain[end].isspace() and after_graphics == end
                and not (marks != '.' and uppercase)):
            continue  # Decimal points, versions, URLs and compact identifiers.
        count += has_sentence_content(plain[start:boundary.start()].strip().strip(_QUOTATION_MARKS))
        start = end
    return count + has_sentence_content(plain[start:].strip().strip(_QUOTATION_MARKS))


def valid_sentence_count(text, count):
    return not count or sentence_count(text) == count


_CHAT_PARAGRAPH = re.compile(r'[ \t]*\r?\n[ \t]*\r?\n\s*(?:\*\*|__|#{1,6}[ \t]+)?(\S)')


def complete_sentence_prefix(text, count, *, informal=False):
    """Find a complete plain-prose answer once a following sentence starts."""
    for boundary in _PLAIN_SENTENCE_BREAK.finditer(mask_inline_technical(text)):
        end = boundary.start('next')
        if not boundary['next'].isupper():
            # A new Markdown paragraph can start with emphasis or a heading.
            # Keep any closing emoji. Never infer a break from an unfinished
            # marker, a list, a code fence or an inline change of emphasis.
            if not informal:
                continue
            end = skip_graphic_prefix(text, len(text[:end].rstrip()))
            paragraph = _CHAT_PARAGRAPH.match(text, end)
            if not paragraph or not paragraph[1].isupper():
                continue
        prefix = text[:end].rstrip()
        # A second capital inside a quotation or strong emphasis is not a
        # new reply. Keep the closing marks in the final, visible sentence.
        if (prefix.count('"') % 2 or prefix.count('**') % 2 or prefix.count('__') % 2
                or any(prefix.count(left) != prefix.count(right)
                       for left, right in ('«»', '“”', '「」', '『』'))):
            continue
        if not re.search(r'\b[A-Z]\.[\x22»”*_]*$', prefix) and sentence_count(prefix) == count:
            return prefix
    return None


_WORD_LIMIT = re.compile(
    r'(?:(?P<before>al massimo|in massimo|massimo|max(?:imum(?: de)?)?\.?|'
    r'non pi[uù] di|non oltre|non superare|entro|at most|no more than|up to|'
    r'como m[aá]ximo|m[aá]ximo(?: de)?|no m[aá]s de|au plus|pas plus de|'
    r'h[oö]chstens|nicht mehr als|at[eé]|no m[aá]ximo(?: de)?)\s+(?P<count>[1-9][0-9]{0,4})'
    r'|(?P<after_count>[1-9][0-9]{0,4}))\s+'
    r'(?:parol[ae]|words?|palabras?|mots?|w[oö]rter(?:n)?|palavras?)\b'
    r'(?(before)|\s+(?:al massimo|at most|or less|m[aá]ximo|maximum|max\.?)\b)', re.I)
_WORD_COMMAND = re.compile(
    r'\b(?:spiega\w*|rispondi\w*|scrivi\w*|riassumi\w*|descrivi\w*|includi|'
    r'explain|answer|respond|write|summarize|describe|limit|'
    r'explica\w*|responde\w*|escribe\w*|resume\w*|explique\w*|r[eé]pond\w*|'
    r'[eé]cris\w*|r[eé]sume\w*|erkl[aä]r\w*|antworte\w*|schreib\w*|responda\w*|escreva\w*)\b', re.I)
_WORDS = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*", re.UNICODE)


def requested_word_limit(request):
    plain = _contract_text(request)
    for match in reversed(list(_WORD_LIMIT.finditer(plain))):
        clause = re.split(r'[.!?;\n]', plain[:match.start()])[-1]
        if ((match['before'] or '').casefold() == 'non superare'
                and re.fullmatch(r'\s*(?:non usare|evita) (?:gli )?(?:elenchi|punti elenco) e\s+', clause, re.I)):
            return int(match['count'])
        command = list(_WORD_COMMAND.finditer(clause))
        if command:
            before = clause[:command[-1].start()]
            if re.search(r"\b(?:non|not|never|don['’]t|no|ne|nicht|n[aã]o)\s*$", before, re.I):
                continue
            # A limitation within the subject of the request is not an
            # answer limit, e.g. "descrivi un concorso con testi di massimo…".
            if re.search(r'\b(?:di|de|of)\s*$', clause, re.I):
                continue
            return int(match['count'] or match['after_count'])
        if not clause.strip(' ():,'):
            return int(match['count'] or match['after_count'])
    return None


def word_count(text):
    # Markdown markers are punctuation; contractions and hyphenated words
    # count as one. Use the same convention for generation and exact tools.
    return len(_WORDS.findall(text))


def requested_contract(request):
    plain = _contract_text(request)
    selected, conflicting = None, False
    for command in _COMMAND.finditer(plain):
        # Inspect only the local command context; repeated commands in a large
        # pasted document must not trigger quadratic scans of all earlier text.
        prefix = re.split(r'[.!?;:\n]', plain[max(0,command.start()-160):command.start()])[-1].strip()
        if re.search(r"\b(?:non|not|never|don['’]t|do\s+not)(?:\s+\w+){0,2}\s*$", prefix, re.I):
            continue
        # Do not turn "che significa rispondi solo ..." into an instruction.
        arithmetic_boundary = bool(re.fullmatch(
            r'(?:quanto fa|calcola|qual [èe] il risultato di)\s+[\d\s,.()+*/^×÷−-]+', prefix, re.I))
        if prefix and not (arithmetic_boundary or prefix.endswith(',') or re.search(
                r'\b(?:e|and|ma|but|anzi|invece|piuttosto|rettifico|actually|instead|please|per\s+favore|you\s+(?:must|should))\s*$', prefix, re.I)):
            continue
        revision = bool(_REVISION.search(prefix) or _REVISION.match(command[0]))
        previously_selected = selected is not None
        if revision:
            selected, conflicting = None, False
        constraint = (_PREFIX_CONSTRAINT.match(plain, command.end())
                      or _SUFFIX_CONSTRAINT.match(plain, command.end())
                      or (_BARE_CONSTRAINT.match(plain, command.end()) if revision and previously_selected else None))
        if not constraint:
            continue
        tail = re.split(r'[.!?;:\n]', plain[constraint.end():constraint.end()+200], maxsplit=1)[0]
        if re.search(r'\b(?:e|and|ma|but)\s+(?:(?:poi|anche|also|then)\s+)?'
                     r'(?:spiega|scrivi|aggiungi|includi|una\s+spiegazione|un\s+commento|explain|add|include)\b', tail, re.I):
            conflicting = True
            continue
        label = constraint['format'].casefold()
        kind = ('json' if re.search(r'\bjson\b', label) else
                'yes_no_en' if re.search(r'\byes\b', label) else
                'yes_no_it' if re.search(r'\bs[iì]\b', label) else 'number')
        if selected is not None and selected != kind:
            conflicting = True
        selected = kind
    return None if conflicting else selected


def valid_contract(text, kind):
    if kind is None:
        return True
    if kind == 'json':
        try:
            json.loads(text, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
            return True
        except (TypeError, ValueError):
            return False
    if kind == 'number':
        return bool(re.fullmatch(r'\s*[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?\s*', text))
    return text.strip().casefold() in ({'yes','no'} if kind == 'yes_no_en' else {'sì','si','no'})


def numeric_json_request(request):
    """Separate an explicit final single-field JSON directive from its task."""
    match = re.search(
        r'(?:^|(?<=[.!?;]))\s*(?:rispondi(?:mi)?|scrivi|restituisci)\s+'
        r'(?:solo|soltanto|esclusivamente)\s+(?:(?:con|in)\s+)?(?:un\s+)?(?:oggetto\s+)?'
        r'json(?:\s+valido)?\s+con\s+la\s+chiave\s+'
        r'(?P<quote>["\'`])?(?P<key>[^\W\d]\w{0,63})(?(quote)(?P=quote))'
        r'\s+e\s+(?:il|un)\s+valore\s+numerico(?:\s+corretto)?\s*[.!?]?\s*\Z',
        request, re.I)
    return (match['key'], request[:match.start()].strip()) if match else None


def valid_numeric_json_field(text, key):
    if not text.lstrip().startswith('{'):
        return False
    try:
        fields = json.loads(text, object_pairs_hook=list)
    except (ValueError, RecursionError):
        return False
    if len(fields) != 1 or fields[0][0] != key:
        return False
    value = fields[0][1]
    return type(value) is int or (type(value) is float and math.isfinite(value))


def native_grammar(kind):
    from llama_cpp import LlamaGrammar
    if kind == 'json':
        return LlamaGrammar.from_json_schema('{}', verbose=False)
    rules = {
        'yes_no_it': 'root ::= "sì" | "si" | "no"',
        'yes_no_en': 'root ::= "yes" | "no"',
        'number': 'root ::= [+-]? [0-9]+ ([.,] [0-9]+)? ([eE] [+-]? [0-9]+)?',
    }
    return LlamaGrammar.from_string(rules[kind], verbose=False)


def invented_shared_experience(response, request):
    """Catch concrete co-participation claims, not ordinary conversational warmth.

    This deliberately bounded lexical gate is not a semantic truth verifier.
    Conversational acts remain allowed; quotations and requested fiction are data.
    """
    def unquoted(text):
        return re.sub(r'```.*?(?:```|$)|"[^"\n]*"|«[^»\n]*»|“[^”\n]*”', '', text or '', flags=re.S)
    instruction = unquoted(request)
    if re.search(r'\b(?:scrivi|inventa|racconta|crea|riscrivi|riformula|traduci)\b.*\b(?:racconto|storia|dialogo|personaggio|poesia|prima persona)\b', instruction, re.I):
        return False
    plain = unquoted(response).replace('**', '').replace('__', '')
    shared = re.compile(
        r'\b(?:ho|abbiamo|aver|avere)\s+(?:davvero\s+)?(?:condiviso|vissuto|affrontato|attraversato|superato)\s+'
        r'(?P<object>[^.!?;\n]{1,110})', re.I)
    physical = re.compile(r'\b(?:trasloco|viaggio|vacanza|passeggiata|colloquio|esame|infanzia|malattia|lutto)\b', re.I)
    experiential = re.compile(r'\b(?:fase|esperienza|momento|percorso|avventura)\b', re.I)
    digital_object = re.compile(r'^(?:(?:un[ao]?|il|la|i|le|quest[oaie]|nostr[oaie]|dei|delle)\s+)?'
                                r'(?:messaggi?|conversazion[ei]|chat|informazioni|idee|testi?|risposte|riflessioni|file)\b', re.I)
    for match in shared.finditer(plain):
        # Exclude negated claims; do not suppress a later positive claim.
        before = plain[max(0, match.start()-18):match.start()]
        if re.search(r'\bnon\s+(?:l[’\']|lo\s+|la\s+)?$', before, re.I):
            continue
        obj = match['object'].strip()
        with_user = re.search(r'\b(?:con te|con voi|insieme a te|insieme a voi)\b', obj, re.I)
        if digital_object.match(obj):
            continue
        if physical.search(obj) and (with_user or match[0].lower().startswith('abbiamo')):
            return True
        if experiential.search(obj) and with_user:
            return True
    return False


_PLURAL_SUBJECT = re.compile(
    r'\b(?:i|gli|le|alcuni|alcune|questi|queste|quelli|quelle|entrambi|entrambe|tutti|tutte)\s+'
    r'(?:[a-zà-ÿ]+\s+){0,3}[a-zà-ÿ]+[ie]'
    r'(?:\s+(?:del|dello|della|dei|degli|delle|nel|nello|nella|nei|negli|nelle)\s+[a-zà-ÿ]+)?\s*$', re.I)
_PLURAL_COMPLEMENT = re.compile(r'(?:(?:ancora|davvero|già|proprio|anche)\s+)*[a-zà-ÿ]+[ie]\b', re.I)
_LOCATION_COMPLEMENT = re.compile(
    r'(?:(?:ancora|ora|adesso|già)\s+)?(?:in|su|a|(?:ne|su|a)l(?:la|lo|le)?|nei|sui|ai|agli|negli|sugli)'
    r'\s+[a-zà-ÿ]+\b', re.I)


def borrowed_user_experience(response, request):
    if invented_shared_experience(response, request):
        return True
    instruction = re.sub(r'```.*?(?:```|$)|"[^"\n]*"|«[^»\n]*»|“[^”\n]*”', '', request, flags=re.S)
    if re.search(r'\b(?:riscrivi|riformula|ripeti|traduci|rewrite|translate)\b', instruction, re.I) or re.search(
            r'\b(?:scrivi|inventa|racconta|crea)\b.*\b(?:racconto|storia|dialogo|personaggio|poesia|prima persona)\b', instruction, re.I):
        return False
    def clauses(text):
        text = re.sub(r'```.*?(?:```|$)|"[^"\n]*"|«[^»\n]*»|“[^”\n]*”', '', text, flags=re.S)
        # A helpful first clause cannot exempt a separate autobiographical one.
        pattern = r'\b(?:sono|mi sento|ho|lavoro|studio|vivo)\s+([^.!?\n]+?)(?=\b(?:sono|mi sento|ho|lavoro|studio|vivo)\b|[.!?\n]|$)'
        result = []
        for match in re.finditer(pattern, text, re.I):
            before = text[max(0, match.start()-20):match.start()]
            if re.search(r'\bnon\s+$', before, re.I):
                continue
            # "Ci sono / vi sono" is existential plural, not "io sono".
            # Scope this to the individual clause: a later personal claim
            # must still pass the normal attribution checks.
            if match[0][:4].casefold() == 'sono' and re.search(r'\b(?:ci|vi)\s+$', before, re.I):
                # Locative first person remains personal: "ci sono stata".
                personal = re.match(r'(?:(?:già|mai|sempre|ancora|appena)\s+)*(?:io\b|\w+(?:ato|ata|uto|uta|ito|ita)\b)', match[1], re.I)
                if not personal:
                    continue
            if match[0][:4].casefold() == 'sono' and (
                    _PLURAL_COMPLEMENT.match(match[1]) or _LOCATION_COMPLEMENT.match(match[1])):
                # Locatives have no number ending. They still require the same
                # overt plural subject, scoped to this clause alone.
                # A singular "sono stanca" or explicit "io sono" stays checked.
                lead = text[max(0, match.start()-96):match.start()].replace('*', '').replace('_', '')
                plural = _PLURAL_SUBJECT.search(lead)
                if (plural and re.search(r'(?:^|[.!?:;\n]|\bche)\s*$', lead[:plural.start()])
                        and not re.search(r'\b(?:io|tu|loro|lui|lei|che|e|o|ma|per|di|a|giorni|mesi|anni|mattine|sere)\b', plural[0], re.I)):
                    continue
            result.append(match[1])
        return result
    stop = {'e','ma','per','il','la','lo','i','le','un','una','di','del','della','al','a','che','mi','sono','molto','anche','non','con','te','tu','ti'}
    for answer in clauses(response):
        # First-person completed actions must be checked even when followed by
        # "tua" or "per te". Unlike "che tu abbia", "di aver" claims agency.
        action_verbs = r'(?:finito|completato|superato|terminato|vissuto|visitato|traslocato|affrontato|partecipato|frequentato|incontrato|iniziato|svolto)'
        own_action = (re.search(r'\b(?:di\s+)?aver(?:e)?\s+'+action_verbs+r'\b', answer, re.I)
                      or re.match(action_verbs+r'\b', answer, re.I))
        if not own_action and (re.search(r'\b(?:per te|aiutarti|ascoltarti|capirti|a disposizione|tuo|tua|tuoi|tue)\b', answer, re.I)
                or re.match(r'(?:capito|compreso|letto|ricevuto)\b', answer, re.I)):
            continue
        tokens = set(re.findall(r'\w+', answer.casefold()))-stop
        action_tokens = set(re.findall(r'\w+', answer[own_action.end():].casefold()))-stop if own_action else set()
        for original in clauses(request):
            user_tokens = set(re.findall(r'\w+', original.casefold()))-stop
            shared = tokens & user_tokens
            if len(shared) >= 2 or (own_action and action_tokens & user_tokens) or (len(user_tokens) == 1 and tokens == user_tokens):
                return True
    return False
