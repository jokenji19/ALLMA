"""Release complete answer segments after the existing personal-claim checks."""

import re
from allma_model.utils.repetition_guard import repetition_start, requested_repetition
from allma_model.core.autobiographical_identity import identity_conflict, unsupported_personal_claim
from .output_contract import borrowed_user_experience, mask_inline_technical, sentence_count
from .dialogue_continuity import wellbeing_question
from .chat_signals import NON_ASCII_STOPS
from .source_claims import unbacked_source_claim
from .dialogue_output import chat_scaffold_offset, frame_echo, memory_record_offset, project_answer
from .conversation_opening import greeting_prefix

_STREAM_BOUNDARY = re.compile(
    rf"[.!?]+(?=\s)|[{NON_ASCII_STOPS}]+\ufe0f?(?=[^{NON_ASCII_STOPS}\ufe0e\ufe0f])"
)


class AnswerStream:
    def __init__(self, request, emit, continuity=None, sentence_limit=None):
        self.continuity = continuity
        self.request = request
        self.emit = emit
        self.observed = ""
        self.confirmed_head = ""
        self.pending = ""
        self.rejected = False
        self.emitted = False
        self.removed_intro = False
        self.sentence_limit = sentence_limit
        self.preview_sentences = 0
        self.allow_repetition = requested_repetition(request)

    def feed(self, text, final=False):
        if self.rejected:
            return
        checked_prefix = len(self.observed)
        self.observed += text
        if memory_record_offset(self.observed, self.request) is not None or unbacked_source_claim(
            self.observed
        ):
            self.rejected = True
            self.pending = ""
            return
        if self.continuity and self.continuity.answered_checkin and wellbeing_question(self.observed):
            self.rejected = True
            self.pending = ""
            return
        if (
            not self.allow_repetition
            and repetition_start(self.observed, checked_prefix=checked_prefix) is not None
        ):
            self.rejected = True
            self.pending = ""
            return
        if not self.emitted and frame_echo(self.observed, self.continuity, partial=True):
            # The caller delivers the validated projection once if no preview
            # has been emitted. Preserve pending in case the next word diverges.
            self.pending += text
            return
        view = getattr(self.continuity, "viewpoint", None)
        if view and getattr(view, "allocation", ()):
            # An exact, complete first claim may be previewed even if the
            # model goes on to explain it. Never preview a second claim here.
            boundary = _STREAM_BOUNDARY.search(self.observed) if not self.emitted else None
            if self.emitted or not boundary or not view.supports_opening(self.observed[: boundary.end()]):
                self.pending += text
                return
        if (
            not self.emitted
            and view
            and (getattr(view, "arrangements", ()) or view.orient(self.observed) != self.observed)
        ):
            self.pending += text
            return
        self.pending += text
        if not self.emitted:
            while intro := greeting_prefix(self.pending, self.request):
                self.removed_intro = True
                self.pending = self.pending[intro.end() :].lstrip()
        if self.continuity:
            if self.continuity.repeated_continuation_prefix(self.observed):
                self.rejected = True
                self.pending = ""
                return
            if final and self.continuity.duplicate(self.observed):
                self.rejected = True
                self.pending = ""
                return
            if not final and self.continuity.hold_prefix(self.observed):
                return
        # Avoid splitting code or abbreviations/decimals across a partial line.
        # A code block stays buffered until the final validated response.
        if "```" in self.pending or re.search(r"(?m)^\s*~~~", self.pending):
            return
        cutoff = chat_scaffold_offset(self.observed, self.request, self.continuity)
        if cutoff is not None:
            # The heading can straddle feed() calls. Only the complete prefix
            # belongs to the preview. The final projection uses the same boundary.
            start = len(self.observed) - len(self.pending)
            self.pending = self.pending[: max(0, cutoff - start)].rstrip()
        while self.pending:
            if self.emitted and getattr(view, "allocation", ()):
                break
            if not final and self.sentence_limit and self.preview_sentences >= self.sentence_limit - 1:
                # The last sentence is released only after the final count and
                # the other whole-answer checks have passed.
                break
            boundary = _STREAM_BOUNDARY.search(mask_inline_technical(self.pending))
            if boundary:
                end = boundary.end()
            elif final or cutoff is not None:
                end = len(self.pending)
            else:
                break
            chunk = self.pending[:end]
            if (
                not final
                and self.sentence_limit
                and (sentence_count(chunk) != 1 or not re.search(r"[^\W\d_]", chunk))
            ):
                break
            self.pending = self.pending[end:]
            checked = re.sub(r"\s+", " ", chunk).strip()
            if (
                identity_conflict(checked)
                or unsupported_personal_claim(checked, self.request)
                or borrowed_user_experience(checked, self.request)
            ):
                self.rejected = True
                self.pending = ""
                break
            projection = project_answer(chunk, self.request, opening=not self.emitted)
            if projection.removed:
                self.removed_intro = self.removed_intro or not self.emitted
                if not projection.text:
                    continue
                chunk = projection.text
            if self.removed_intro and not self.emitted:
                chunk = chunk.lstrip()
            if chunk:
                if getattr(view, "allocation", ()):
                    self.confirmed_head = chunk.rstrip()
                self.emit({"type": "answer", "content": chunk})
                self.emitted = self.emitted or bool(chunk.strip())
                if self.sentence_limit:
                    self.preview_sentences += 1
