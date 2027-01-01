"""Bind arbitrary replies to the assistant's actual preceding questions.

The host supplies roles and dialogue continuity, not the meaning of an
unknown sentence. The model interprets that sentence in its real context.
There is no vocabulary of allowed answers and no stored response template.
"""
from dataclasses import dataclass
import json
import re

from .chat_signals import NON_ASCII_STOPS, QUESTION_MARKS, has_sentence_content, skip_graphic_prefix

VERSION = 3
_ENDING_RUN = re.compile(rf'[.!?…{NON_ASCII_STOPS}]+\ufe0f?')
_URL = re.compile(r'https?://[^\s<>«»“”"「」『』`]+', re.I)
_HEADING = re.compile(r'^#{1,6}\s')
_CITED_QUESTION = re.compile(
    r"^(?:(?:(?:la |le )?(?:tua domanda|tue domande)|your questions?|"
    r"(?:la domanda|the question) (?:era|è|was|is))\b|"
    r"(?:mi hai chiesto|hai chiesto|you asked|you were asking)\b)[^:?!\n]{0,60}:\s*\S", re.I
)


def questions(text):
    if not isinstance(text,str):
        return ()
    # Punctuation inside reported speech/code is not a question to the user.
    # Preserve quoted alternatives inside a real question verbatim.
    text=text[-2400:]; spans=[];start=0;quote=None;code=False;i=0
    closing={'«':'»','“':'”','"':'"','`':'`','「':'」','『':'』'}
    while i<len(text):
        if text.startswith('```',i) and quote is None:
            code=not code;i+=3;start=i;continue
        char=text[i]
        if not code:
            if quote:
                if char==quote and (i==0 or text[i-1]!='\\'):quote=None
            elif char in closing:quote=closing[char]
            elif char in 'hH' and (url := _URL.match(text, i)):
                i += len(url[0].rstrip('.!?…' + NON_ASCII_STOPS))
                continue
            elif ending := _ENDING_RUN.match(text, i):
                end = ending.end()
                marks = ending[0].rstrip('\ufe0f')
                after_graphics = skip_graphic_prefix(text, end)
                following = re.match(r'\s*(\S)', text[after_graphics:after_graphics+200])
                pause = marks != '.' and not marks.strip('.…')
                if any(mark in QUESTION_MARKS for mark in marks):
                    value = text[start:end].strip()
                    # A recap of the user's question is not a request for input.
                    if has_sentence_content(value) and not _HEADING.match(value) and not _CITED_QUESTION.match(value):
                        spans.append(value)
                    start = end
                elif pause and following and not following[1].isupper():
                    pass  # Keep a speech pause inside the same question.
                elif marks != '.' or end == len(text) or text[end].isspace():
                    # A period inside a decimal, version or hostname isn't a stop.
                    start = end
                i = end
                continue
            elif char == '\n':
                start = i+1
        i+=1
    return tuple(spans[-3:])


@dataclass(frozen=True)
class ConversationReply:
    reply: str
    preceding_questions: tuple
    kind: str = 'answer_question'
    personal_fields = None
    direct: bool = False
    skip_episode_lookup: bool = False
    host_route: bool = False

    @property
    def model_request(self):
        return ('Nel turno precedente hai rivolto all’utente queste domande: '+
            json.dumps(self.preceding_questions,ensure_ascii=False)+'. '
            'Il suo messaggio attuale è: '+json.dumps(self.reply,ensure_ascii=False)+'. '
            'Interpretalo nel contesto e prosegui affrontandone il contenuto.')

    def instruction(self):
        return ('Mantieni la continuità fra la domanda che hai posto e ciò che risponde l’utente. '
            'Usa le nuove informazioni, anche se espresse con parole o frasi diverse. '
            'Il messaggio può rispondere, precisare, rifiutare o introdurre una nuova richiesta: '
            'dai priorità al suo significato attuale. Se manca un dato, chiedi il dettaglio mancante '
            'invece di ripetere l’intera domanda. Non trattare le sue esperienze come tue.')

    def output_issue(self,answer):
        return 'instruction_echo' if str(answer or '').strip()==self.model_request else None


def reply_task(message, preceding_questions):
    if not preceding_questions or not isinstance(message,str) or not message.strip():
        return None
    # A request like "Explain the northern lights" can answer "Which topic?".
    # Preserve genuine pending questions while letting the model interpret that link.
    return ConversationReply(message,preceding_questions)


def reasked(sentence, preceding_questions):
    from .dialogue_continuity import normalized,wellbeing_question
    if len(preceding_questions)!=1:
        return False  # A reply may have answered only one of several questions.
    original=preceding_questions[0]
    return (normalized(sentence)==normalized(original)
        or (wellbeing_question(original) and bool(re.fullmatch(
            r'(?:(?:e|and)\s+)?(?:come (?:stai|ti senti|ti va|va)|tutto bene|how are you)'
            r'(?:\s+(?:oggi|adesso|ora|in questo momento|today|now))?\s*\?',sentence,re.I))))
