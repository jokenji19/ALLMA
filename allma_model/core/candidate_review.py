"""Review each answer and each repair against the same immutable turn inputs."""
from dataclasses import dataclass, replace

from .autobiographical_identity import identity_conflict, unsupported_personal_claim
from allma_model.utils.chat_signals import emoji_count
from allma_model.utils.dialogue_output import draft_commentary, project_answer
from allma_model.utils.fact_verification import review_fact
from allma_model.utils.output_contract import (
    borrowed_user_experience, valid_contract, valid_numeric_json_field,
    valid_sentence_count, word_count,
)
from allma_model.utils.repetition_guard import repetition_start, requested_repetition
from allma_model.utils.source_claims import unbacked_source_claim


@dataclass(frozen=True, kw_only=True)
class CandidateReview:
    message: str
    continuity: object
    wants_draft: bool
    bound_span: object
    pipeline_error: str | None
    social_reply: bool
    focus: str
    pragmatic: object
    required_complete: bool
    delivery_mode: str
    history: list
    answer_contract: object
    answer_layout: object
    sentence_limit: int | None
    word_limit: int | None
    emoji_limit: int | None
    numeric_json_key: str | None
    factual_target: object
    chat_signals: object
    turn_workspace: object
    dialogue_task: object
    reasoning_guard: object
    fixed_output: bool

    @property
    def account(self):
        if self.delivery_mode == 'complete' and not (self.wants_draft or self.required_complete
                                                    or self.pipeline_error or self.bound_span):
            return getattr(getattr(self.continuity, 'viewpoint', None), 'account', None)

    def project(self, candidate, stopped):
        projection = project_answer(candidate, self.message, continuity=self.continuity, draft=self.wants_draft)
        if (self.focus == 'story' and self.social_reply and self.delivery_mode == 'complete'
                and stopped == 'stop' and not self.bound_span and not self.pipeline_error
                and not self.required_complete and not self.wants_draft):
            from allma_model.utils.dialogue_output import story_projection
            projection = story_projection(projection, self.message)
        text = projection.text
        if (text and self.account and self.pragmatic and stopped == 'stop'
                and (frame := getattr(self.continuity, 'generation_frame', None))):
            from allma_model.utils.dialogue_grounding import separate_echo
            if (reply := separate_echo(frame[1], text)) != text:
                text = reply
                projection = replace(projection, text=text,
                                     reasons=(*projection.reasons, 'dialogue_echo_removed'))
        # Never stream an unverified role. Use the same evidence in
        # first-pass and revision review, before all ordinary checks.
        if (self.bound_span and stopped == 'stop' and not self.pipeline_error
                and candidate.strip() and not candidate.startswith("Error")):
            checked = self.bound_span.verify(text)
            if checked != text:
                projection = replace(projection, text=checked,
                    reasons=(*projection.reasons, 'verified_role_span'))
                text = checked
        # Matching a participant does not validate polarity. The same
        # actor and object can appear in the exact opposite claim.
        if (text and (self.account or self.social_reply and self.focus in ('contrast', 'positive_outcome', 'story'))
                and not self.pipeline_error and stopped == 'stop'
                and 'verified_role_span' not in projection.reasons):
            from allma_model.utils.dialogue_grounding import check_event
            if edit := check_event(self.pragmatic, self.message, text):
                text, reason = edit
                projection = replace(projection, text=text,
                                     reasons=(*projection.reasons, reason))
            if self.account and (aligned := self.account.align(text)) != text:
                text = aligned
                projection = replace(projection, text=text,
                                     reasons=(*projection.reasons, 'verified_event_speaker'))
        if (text and self.pragmatic and not self.pipeline_error and stopped == 'stop'
                and not self.required_complete and self.delivery_mode == 'complete'
                and self.pragmatic.intent in ('reported_question', 'motive', 'local_recall')):
            from allma_model.utils.dialogue_grounding import reported_receiver, reviewed_recall
            edit = (reviewed_recall(text, self.history) if self.pragmatic.intent == 'local_recall'
                    else reported_receiver(self.pragmatic.reports, text, speaker=self.pragmatic.speaker))
            if edit:
                projection = replace(projection, text=edit,
                                     reasons=(*projection.reasons, 'verified_dialogue_source'))
                text = edit
        if (text and self.pragmatic and stopped == 'stop' and not self.pipeline_error
                and not self.required_complete and self.delivery_mode == 'complete'
                and not self.wants_draft and not self.bound_span):
            from allma_model.utils.dialogue_grounding import reanchor_copied_report
            if anchored := reanchor_copied_report(self.pragmatic, text):
                text = anchored
                projection = replace(projection, text=text,
                    reasons=(*projection.reasons, 'verified_event_speaker'))
        if (text and self.focus in ('reference','story','revision') and not self.wants_draft and not self.answer_contract and not self.answer_layout
                and not self.sentence_limit and not self.word_limit and not self.emoji_limit
                and not self.pipeline_error
                and (view := getattr(self.continuity, 'viewpoint', None))
                and (view.allocation or view.arrangements)):
            verified_text = view.validate_role(text)
            if verified_text != text:
                # Only the role-bound span enters the regular output
                # checks. Never deliver an unchecked excerpt or keep
                # a stale preview of a different owner.
                projection = replace(projection, text=verified_text,
                    reasons=(*projection.reasons,'verified_assignment'))
                text = verified_text
        return projection

    def __call__(self, candidate, stopped, conflicting_facts=()):
        projection = self.project(candidate, stopped)
        text = projection.text
        layout_valid = True
        if self.answer_layout and text and stopped == 'stop':
            text, layout_valid = self.answer_layout.render(text)
        contract_valid = (valid_numeric_json_field(text, self.numeric_json_key) if self.numeric_json_key is not None
                          else valid_contract(text, self.answer_contract))
        fact_check = review_fact(self.factual_target, text) if self.factual_target else None
        fact_state = fact_check['status'] if fact_check else None
        checks = {
            'empty_answer': not text.strip() and not projection.removed and stopped not in ('length', 'max_tokens'),
            'internal_commentary': bool(projection.removed) and not text.strip(),
            'repetition': not requested_repetition(self.message) and
                (stopped == 'repetition' or repetition_start(text) is not None),
            'dialogue_repetition': self.continuity.duplicate(text),
            'unbacked_source_claim': unbacked_source_claim(text),
            'factual_conflict': fact_state == 'conflict' or any(
                fact_check['claims'][key] != 'supported' for key in conflicting_facts),
            'subject_mismatch': (borrowed_user_experience(text, self.message)
                or bool(self.account and self.account.conflict(text, self.message))
                or bool(self.chat_signals.reaction and self.turn_workspace.anchor
                        and borrowed_user_experience(text, self.turn_workspace.anchor))
                or bool(self.dialogue_task is not None and self.dialogue_task.kind == 'answer_checkin'
                        and self.dialogue_task.borrowed_state(text))),
            'instruction_echo': (self.chat_signals.commentary(text)
                or bool(self.pragmatic and self.pragmatic.exposes_guidance(text))
                or (self.wants_draft and self.answer_contract is None and draft_commentary(text))
                or bool(self.dialogue_task and self.dialogue_task.output_issue(text))),
            'format_mismatch': bool(text) and (not contract_valid or not layout_valid
                or not valid_sentence_count(text, self.sentence_limit)
                or (self.emoji_limit is not None and emoji_count(text) != self.emoji_limit)
                or (self.word_limit is not None and (word_count(text) > self.word_limit
                    or stopped in ('length', 'max_tokens')))),
            'resume_constraint_conflict': self.turn_workspace.contradicts_resume(text),
            'identity_conflict': identity_conflict(text),
            'unsupported_personal_claim': unsupported_personal_claim(text, self.message),
        }
        if text and not checks['resume_constraint_conflict']:
            checks['resume_constraint_missing'] = self.turn_workspace.omits_corrected_role(text)
        if self.turn_workspace.purpose == 'elaboration' and not self.continuity.allow_repeat:
            from allma_model.utils.contribution_review import novelty
            checks['insufficient_progress'] = novelty(text,self.turn_workspace.previous)['status']=='no_demonstrated_progress'
        issues = [key for key, failed in checks.items() if failed]
        issues.extend(self.reasoning_guard.issues(text, stopped, explicit_format=self.fixed_output))
        return text, projection, issues, fact_check
