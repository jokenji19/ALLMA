"""Model-independent selection of speaker evidence and prompt history."""
from dataclasses import dataclass, replace
import re

from allma_model.utils.conversation_thread import chat_focus, plan_reply, short_exchange


@dataclass(frozen=True)
class TurnContext:
    focus: str
    reading: object
    protected: bool
    guidance: str
    affective_aside: bool

    @property
    def brief_reaction(self):
        # Only informal replies with no requested structure. In particular a
        # request for one practical suggestion can need several sentences.
        return bool(self.reading and self.reading.intent in (
            'listening', 'distinct_feelings', 'reconnection'))

    def frame(self, *, thread, message, history, reports, language, expression, relational,
              support_frame, support_task):
        if self.reading:
            from allma_model.utils.dialogue_grounding import viewpoint
            system, data = self.reading.frame(expression['values'])
            data = self.reading.attributed(data)
            for hint in (relational['instruction'], expression['instruction']):
                if hint:
                    system += '\n' + hint
            view = viewpoint(self.reading, message)
        else:
            system, data, view = plan_reply(thread, self.focus, message, history, reports,
                                            language=language, listener_view=False)
        # Explicit listening is more specific than the generic suggestion
        # to offer an action. Preserve ownership and the support safeguards.
        if self.reading and self.reading.intent in ('listening', 'personal_story') and support_frame:
            system += (' Focus on their experience without diagnosis or certainty.'
                       if self.reading.english else
                       ' Mantieni le emozioni di chi ti parla distinte dalle tue. Evita diagnosi e certezze inventate.')
        elif self.reading and self.reading.intent in ('distinct_feelings', 'single_tip'):
            system += support_frame
        elif self.affective_aside:
            system += '\n' + support_task
        # Keep the source in speaker coordinates. System instructions describe
        # the task, user-provided facts and questions stay in the data channel.
        # A question about intent already follows the observed gesture in
        # the user's own words. Extra labels invite the model to recap them.
        if (self.reading and self.reading.intent == 'person_lookup'
                and self.reading.reports and self.reading.question):
            english = self.reading.english
            reports = '\n'.join(self.reading.reports)
            data = (('Earlier user messages' if english else 'Messaggi precedenti della persona')
                    + '\n' + reports + ('\nCurrent question\n' if english else '\nDomanda attuale\n')
                    + self.reading.question)
            if self.reading.reference and self.reading.reference.span:
                system = (('Identify only the person asked about. Keep the speaker and the other people distinct.'
                           if english else 'Indica solo la persona richiesta. Distingui chi scrive dagli altri.')
                          + ''.join('\n' + h for h in (relational['instruction'], expression['instruction']) if h))
        elif (language in ('it', 'en', None) and not getattr(view, 'bound_span', None)
                and (self.reading or (self.focus == 'story' and data == message
                                      and short_exchange(self.focus, message)))):
            from allma_model.utils.dialogue_grounding import Account
            english = self.reading.english if self.reading else getattr(view, 'english', language == 'en')
            if account := Account.select(self.reading, message, english):
                view = replace(view, account=account)
                if account.quoted:
                    system += ' ' + account.direction()
                elif not self.reading and not re.search(r'\d', message) and not view.quoted:
                    system = ('You are listening to a friend. React to one detail they just shared.'
                              if english else 'Ascolta chi si confida con te. Reagisci con calore a un dettaglio concreto.')
                    system += ' ' + account.direction()
        # A compact frame replaces the ordinary chat history, including
        # the assistant identity. Restore the listener role explicitly.
        # Names and quotes stay in the user channel, never in the role.
        if ((getattr(view, 'account', None) and self.focus != 'story')
                or self.reading and self.reading.intent in ('motive', 'reported_question', 'local_recall')):
            listener = ('You are ALLMA. Listen to the user telling you about their experience. '
                        if view.english else
                        'Sei ALLMA. Ascolti l’utente che ti racconta la sua esperienza. ')
            system = listener + system
        return system, data, view


def interpret_turn(*, thread, message, history, thread_reports, continuity, support_task,
                   formatted_support, protected, authored_fact, factual_target, relational,
                   language_code, emotional_state, preserve_owner):
    """Keep instructions, requests, events and a speaker's appraisal separate."""
    focus = (chat_focus(thread, message, history, thread_reports)
             if thread.topic else continuity.chat_focus)
    aside = bool(support_task and focus in ('contrast', 'tone', 'positive_outcome')
                 and not formatted_support and short_exchange(focus, message))
    constrained = protected or (continuity.continuation and focus not in ('revision', 'reference', 'tone'))
    protected_turn = bool(constrained or (support_task and not aside))
    reading = None
    if not (constrained or authored_fact or formatted_support or factual_target):
        from allma_model.utils.dialogue_pragmatics import continuing_story, interpret
        emotions = (getattr(emotional_state, 'context', None) or {}).get('emotion_analysis') or {}
        reading = interpret(message, history, thread, focus, relational, language_code, emotions=emotions)
        # A tentative interpretation of another person's feelings is a
        # continuation, not a diagnosis of the narrator. Keep the support
        # safeguards, and require an actual antecedent for this exception.
        other_only = (emotions.get('source') == 'local_evidence' and emotions.get('other_evidence')
                      and not any(emotions.get(k) for k in ('evidence', 'past_evidence', 'negated', 'truncated')))
        if (not reading and (not protected_turn or other_only) and not thread.topic and not thread.situation
                and not thread.transfer and (focus in ('', 'story') or
                    (focus == 'need' and re.match(r'^(?:mi piace|i like) ', message, re.I)))):
            # Use only the history scoped for generation. A preliminary
            # routing decision never authorizes reusing another memory view.
            reading = continuing_story(message, history, language_code, standalone=not focus and not protected_turn)
            if reading:
                focus = 'story'
                protected_turn = False
    guidance = ''
    if protected_turn and preserve_owner and focus in ('need', 'story', 'anecdote', 'tone', 'contrast'):
        guidance = ('\nThe reported experience belongs to the sender. Address them as you.'
                    if language_code == 'en' else
                    '\nIl fatto descritto è di chi scrive. Parla con lui in seconda persona.')
        if focus == 'need':
            guidance += (' Address the practical constraint first.' if language_code == 'en' else
                         ' Dai priorità al vincolo pratico.')
    return TurnContext('' if protected_turn else focus, reading, protected_turn, guidance, aside)


def render_history(include_history, prompt_history, is_complex):
    native_history = []
    if include_history and prompt_history:
        from allma_model.core.autobiographical_identity import history_content
        max_hist_chars = 900 if is_complex else 550
        for msg in prompt_history[-20:]:
            role = msg.role
            if role == 'assistant' and msg.metadata.get('source') in (
                    'reference_excerpt', 'reference_comparison', 'saved_reference_recall', 'web_search', 'weather_data'):
                content = '[Testo di fonte pubblica consultabile nella chat.]'
            else:
                content = history_content(msg).replace('<|im_start|>', '').replace('<|im_end|>', '')
            if role == 'assistant':
                content = re.sub(r'\[\[(PENSIERO|TH):.*?\]\]\s*', '', content, flags=re.DOTALL)
                content = re.sub(r'<think>.*?</think>\s*', '', content, flags=re.DOTALL).strip()
            if content:
                native_history.append({'role': role, 'content': content[-max_hist_chars:]})
    return native_history
