"""Protect explicit reasoning questions that fall back to model generation."""

from dataclasses import dataclass
import re


_STATE_QUERIES = (
    r"(?:qual è lo stato dell['’]ultimo|che stato ha l['’]ultimo)(?: elemento)?(?: della sequenza)?"
    r"|qual è lo stato di [^\W_][\w’-]{0,47}",
    r"what is the state of (?:the last (?:item|element)|[^\W_][\w’-]{0,47})",
    r"cuál es el estado (?:del último (?:elemento|objeto)|de [^\W_][\w’-]{0,47})",
)
_STATE = r'(?:acces[oa]|spent[oa]|on|off|encendid[oa]|apagad[oa]|standby|in pausa|in attesa)'
_STATE_CLAIM = re.compile(rf'(?:^|\b(?:è|is|está|resta|remains|permanece)\s+){_STATE}\b', re.I)
_LAST_ITEM_CLAIM = re.compile(
    r"\b(?:l['’]ultimo (?:elemento |oggetto )?è|the last (?:item|element) is|"
    r"el último (?:elemento |objeto )?es)\s+", re.I,
)
_UNCERTAIN = re.compile(
    r'\b(?:indeterminat\w*|non (?:si può|posso|è possibile) (?:stabilire|determinare|dedurre)|'
    r'(?:serve|manca) (?:un dato|una premessa|un vincolo)|'
    r'(?:cannot|can not|can’t|can\x27t) (?:tell|determine|infer)|undetermined|'
    r'not enough (?:information|evidence)|no se puede (?:determinar|deducir)|faltan datos)\b', re.I,
)
_APPROX = r"(?:circa|all['’]incirca|approssimativamente|più o meno|prossimo a|intorno a|una ventina|"
_APPROX += r"around|about|approximately|roughly|close to|aproximadamente|alrededor de|cercano a)"
_ESTIMATE = re.compile(rf'\b(?:{_APPROX}|stim[ae]|estimat\w*|estimaci[oó]n|'
                       r'intervall[oi]|intervals?|range|rango|compres[oa]|between)\b', re.I)
_INTERVAL = re.compile(r'\b(?:intervall[oi]|intervals?|range|rango|compres[oa]|between|entre|tra|fra)\b|[≤≥]', re.I)
_INTERVAL_PREMISE = re.compile(r'\b(?:risultato|uscita|output|result|resultado)\b[^.!?;]{0,60}'
                               r'\b(?:compres[oa]|between|entre|tra|fra|intervallo|interval)\b', re.I)
_EXACT = re.compile(r'\b(?:esattamente|esatt[oa]|exactly|exact[oa]|precisamente)\b', re.I)
_QUANTITATIVE = re.compile(
    r'\b(?:numero iniziale|numero di partenza|valore iniziale|quanto (?:fa|vale|risulta)|'
    r'initial (?:number|value)|starting (?:number|value)|número inicial|valor inicial)\b', re.I,
)
_HEADER = re.compile(r'^(?:risposta|answer|respuesta|conclusione|conclusion|conclusión)\s*[:.]?\s*$', re.I)
_INTRO = re.compile(r'^(?:ho analizzato|i have analy[sz]ed|he analizado|ecco |here is |aquí está )', re.I)


@dataclass(frozen=True)
class ReasoningAnswerRequirement:
    state: bool = False
    precision: str | None = None
    language: str = 'it'
    unparsed_state_clause: str | None = None

    @property
    def protected(self):
        return self.state or self.precision is not None

    def issues(self, candidate, stopped, explicit_format=False):
        issues = []
        if stopped in ('length', 'max_tokens') and (self.protected or explicit_format):
            issues.append('required_answer_incomplete')
        if not self.protected or not candidate.strip():
            return issues
        head = _conclusion(candidate, prefer_label=self.unparsed_state_clause is None)
        unresolved = _UNCERTAIN.search(head) or head.rstrip().endswith('?') and re.search(
                r'\b(?:stato|state|estado|premess\w*|premises?|risultato|result|resultado|'
                r'condizion\w*|condition|condición|intervall\w*|range|valore|value|valor)\b', head, re.I)
        if self.unparsed_state_clause is not None:
            # A disclaimer or a second conclusion cannot substantiate a claim
            # about an order whose premises have not been fully interpreted.
            plain = re.sub(r'[*_`#]', '', candidate).strip()
            if not unresolved or _LAST_ITEM_CLAIM.search(plain) or _STATE_CLAIM.search(plain):
                issues.append('reasoning_answer_type')
            return issues
        if unresolved:
            return issues
        if self.state and not _STATE_CLAIM.search(head):
            issues.append('reasoning_answer_type')
        if self.precision and (not (_INTERVAL if self.precision == 'interval' else _ESTIMATE).search(head)
                               or _EXACT.search(head)):
            issues.append('reasoning_precision')
        return issues

    def clarification(self):
        if not self.protected:
            return None
        if self.unparsed_state_clause and len(self.unparsed_state_clause) <= 100:
            wording = {'it': 'Come devo interpretare «{clause}» per stabilire lo stato che chiedi?',
                       'en': 'How should I read “{clause}” to work out the state you’re asking about?',
                       'es': '¿Cómo debo interpretar «{clause}» para determinar el estado que preguntas?'}
            return wording[self.language].format(clause=self.unparsed_state_clause), 'unparsed_premise'
        if self.state:
            return {'it': 'Quale stato o relazione posso prendere come dato di partenza?',
                    'en': 'Which state or relationship can I take as a starting point?',
                    'es': '¿Qué estado o relación puedo tomar como punto de partida?'}[self.language], 'state'
        return {'it': 'Mi scrivi le operazioni nell’ordine in cui avvengono, insieme al risultato come stima o intervallo?',
                'en': 'Could you list the operations in order and give the result as an estimate or a range?',
                'es': '¿Puedes indicar las operaciones en orden y dar el resultado como estimación o intervalo?'}[
                    self.language], 'quantity'


def _conclusion(text, prefer_label=True):
    plain = re.sub(r'[*_`#]', '', text)
    selected = re.search(r'(?:^|\n)\s*(?:risposta|answer|respuesta|conclusione|conclusion|conclusión)\s*:\s*', plain, re.I)
    if prefer_label and selected:
        plain = plain[selected.end():]
    parts = re.split(r'(?<=[.!?])\s+|\n+', plain.strip())
    return next((part.strip() for part in parts if part.strip() and not _HEADER.fullmatch(part.strip())
                 and not _INTRO.match(part.strip())), '')[:500]


def reasoning_requirement(message):
    # Limit type validation to explicit tasks about a sequence or stated
    # state, where the expected answer is a property of a named item.
    questions = list(re.finditer(r'[^.?!;\n]+(?=[?？])', message))
    if not questions:
        return ReasoningAnswerRequirement()
    final = questions[-1]
    question = final[0].strip().removeprefix('¿')
    state_language = next((code for code, pattern in zip(('it','en','es'), _STATE_QUERIES)
                           if re.fullmatch(pattern, question, re.I)), None)
    state = state_language is not None and bool(re.search(
        r'\b(?:preced\w*|prima di|prima de|comes before|before|antes de|'
        r'acces[oa]|spent[oa]|is on|is off|encendid[oa]|apagad[oa])\b', message[:final.start()]))
    precision = None
    if _QUANTITATIVE.search(question):
        if _INTERVAL_PREMISE.search(message):
            precision = 'interval'
        elif re.search(rf'\b{_APPROX}\b', message, re.I):
            precision = 'approximate'
    language = state_language or ('en' if re.search(r'\b(?:number|value)\b', question, re.I) else
                                  'es' if re.search(r'\b(?:número|valor)\b', question, re.I) else 'it')
    missed = []
    if state:
        from .relational_reasoning import _parse_mixed
        _parse_mixed(message, unparsed=missed)
    return ReasoningAnswerRequirement(state, precision, language, missed[0] if missed else None)
