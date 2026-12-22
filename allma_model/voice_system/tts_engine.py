"""Native TTS with real playback events, language checks and owned utterances."""
import logging
import subprocess
import uuid
from threading import RLock
from kivy.utils import platform
from kivy.clock import Clock
from .speech_text import spoken_text, speech_chunks
from .languages import KOKORO_SPEAKERS, SUPERTONIC_LANGUAGES, SUPERTONIC_SPEAKERS, language_tag


class TTSEngine:
    def __init__(self, on_state=None, language='it-IT'):
        self.logger = logging.getLogger(__name__)
        self.native_tts = None
        self.is_ready = False
        self.is_speaking = False
        self.last_error = None
        self.on_state = on_state
        self.language = language_tag(language)
        self.voice_name = None
        self._ids = set()
        self._pending = None
        self._closed = False
        self._process = None
        self._epoch = 0
        self._delivery_lock = RLock()
        self.voice_choice = 'android'
        self.voice_pack = None
        self.supertonic_pack = None
        self._natural = None
        self._preparing = False
        self._natural_events = None
        self._focus = None
        self._armed = False
        if platform == 'android':
            self._init_android_tts()
        elif platform == 'macosx':
            self.is_ready = True
        else:
            self.last_error = 'Sintesi vocale non disponibile su questa piattaforma.'

    def _state(self, state, message=''):
        self.logger.info('TTS state=%s', state)
        if self.on_state:
            epoch = self._epoch
            Clock.schedule_once(lambda dt: self.on_state(state, message) if epoch == self._epoch and not self._closed else None, 0)

    def _error(self, message):
        self.stop()
        self.last_error = message
        self.is_speaking = False
        self._ids.clear()
        self._state('error', message)

    def _ui(self, function):
        from android.runnable import run_on_ui_thread
        run_on_ui_thread(function)()

    def _init_android_tts(self):
        def initialize():
            if self._closed: return
            try:
                from jnius import autoclass, PythonJavaClass, java_method
                engine = self
                class InitListener(PythonJavaClass):
                    __javainterfaces__ = ['android/speech/tts/TextToSpeech$OnInitListener']
                    __javacontext__ = 'app'
                    @java_method('(I)V')
                    def onInit(self, status):
                        Clock.schedule_once(lambda dt: engine._on_initialized(status), 0)
                class Events(PythonJavaClass):
                    __javainterfaces__ = ['org/allma/voice/TtsProgressListener$Events']
                    __javacontext__ = 'app'
                    @java_method('(Ljava/lang/String;)V')
                    def onStart(self, identifier):
                        Clock.schedule_once(lambda dt: engine._progress('speaking', str(identifier)), 0)
                    @java_method('(Ljava/lang/String;)V')
                    def onDone(self, identifier):
                        Clock.schedule_once(lambda dt: engine._progress('done', str(identifier)), 0)
                    @java_method('(Ljava/lang/String;I)V')
                    def onError(self, identifier, code):
                        Clock.schedule_once(lambda dt: engine._progress('error', str(identifier), code), 0)
                self.listener = InitListener()
                self.events = Events()
                self.progress = autoclass('org.allma.voice.TtsProgressListener')(self.events)
                activity = autoclass('org.kivy.android.PythonActivity').mActivity
                self.native_tts = autoclass('android.speech.tts.TextToSpeech')(activity, self.listener)
            except Exception as error:
                self.logger.exception('TTS initialization failed')
                self._error(f'Impossibile inizializzare la voce: {error}')
        self._ui(initialize)

    def _on_initialized(self, status):
        if self._closed: return
        if status != 0:
            self._pending = None
            self._error('Il motore vocale Android non si è inizializzato.')
            return
        def configure():
            if self._closed: return
            try:
                self.native_tts.setOnUtteranceProgressListener(self.progress)
                if not self._set_language(self.language): return
                self.is_ready = True
                self._state('ready')
                pending, self._pending = self._pending, None
                if pending:
                    self.speak(*pending, flush=True)
            except Exception as error:
                self._error(f'Impossibile configurare la voce: {error}')
        self._ui(configure)

    def _set_language(self, tag):
        from jnius import autoclass
        tag = language_tag(tag, fallback=None)
        if tag is None:
            self._error('Lingua vocale non valida.')
            return False
        locale = autoclass('java.util.Locale').forLanguageTag(tag)
        result = self.native_tts.setLanguage(locale)
        if result < 0:
            self._error('Voce non disponibile per questa lingua. Installa i dati vocali nelle impostazioni Android.')
            return False
        self.language = tag
        self.last_error = None
        voices = self.native_tts.getVoices()
        candidates = []
        if voices is not None:
            for voice in voices.toArray():
                if str(voice.getLocale().getLanguage()) == str(locale.getLanguage()) and not voice.isNetworkConnectionRequired():
                    candidates.append(voice)
        if candidates:
            candidates.sort(key=lambda v: (-v.getQuality(), v.getLatency(), str(v.getName())))
            self.native_tts.setVoice(candidates[0])
        selected = self.native_tts.getVoice()
        self.voice_name = str(selected.getName()) if selected else None
        self.logger.info('TTS language=%s voice=%s', tag, self.voice_name)
        return True

    def _progress(self, state, identifier, code=None):
        if self._closed or identifier not in self._ids: return
        if state == 'error':
            self._error(f'La riproduzione vocale è fallita ({code}).')
        elif state == 'speaking':
            self.is_speaking = True
            self._state('speaking', 'Sto parlando…')
        else:
            self._ids.discard(identifier)
            if not self._ids:
                self.is_speaking = False
                self._armed = False
                if self._focus:
                    self._focus.release()
                self._state('idle', 'Tocca il microfono per parlare.')

    @property
    def playback_pending(self):
        return self._armed or self.is_speaking or self._pending is not None

    def _ensure_audio_focus(self):
        """Create the JNI callback on Android's UI thread using the app class loader."""
        if self._focus is not None:
            return
        from jnius import autoclass, PythonJavaClass, java_method
        engine = self

        class Events(PythonJavaClass):
            __javainterfaces__ = ['org/allma/voice/VoiceFocus$Events']
            __javacontext__ = 'app'

            @java_method('(I)V')
            def onLoss(self, generation):
                def interrupted(_dt):
                    if generation == engine._epoch and engine.playback_pending:
                        engine.stop()
                        engine._state('idle', 'Audio interrotto. Tocca il microfono per parlare.')
                Clock.schedule_once(interrupted, 0)

        self._focus_events = Events()
        app = autoclass('org.kivy.android.PythonActivity').mActivity
        self._focus = autoclass('org.allma.voice.VoiceFocus')(app, self._focus_events)

    def _audio_focus(self, epoch):
        with self._delivery_lock:
            return bool(not self._closed and epoch == self._epoch and self._focus is not None
                        and self._focus.acquire(epoch))

    def _natural_choice(self, target_language):
        language = language_tag(target_language).split('-')[0]
        choice = self.voice_choice
        if (choice == 'automatic' and language in SUPERTONIC_LANGUAGES
                and getattr(self.supertonic_pack, 'ready', False)):
            choice = 'supertonic_3'
        if choice in SUPERTONIC_SPEAKERS and language in SUPERTONIC_LANGUAGES:
            return choice, self.supertonic_pack, language
        if language == 'it':
            if choice == 'automatic' and getattr(self.voice_pack, 'ready', False):
                choice = 'if_sara'
            if choice in KOKORO_SPEAKERS:
                return choice, self.voice_pack, language
        return None

    def speak(self, text, voice_params=None, flush=True):
        text = spoken_text(text)
        if self._closed or not text: return False
        params = dict(voice_params or {})
        target_language = language_tag(params.get('language', self.language))
        if platform == 'android' and not params.get('_android_fallback'):
            selected = self._natural_choice(target_language)
            if selected:
                return self._speak_natural(text, params, flush, *selected)
        if not self.is_ready:
            if self.last_error:
                self._state('error', self.last_error)
                return False
            self._pending = (text, params)
            self._state('starting', 'Preparo la voce…')
            return True
        if flush: self.stop()
        self.last_error = None
        epoch = self._epoch
        if platform == 'android':
            self._armed = True
            def speak_native():
                if self._closed or epoch != self._epoch: return
                try:
                    from jnius import autoclass
                    language = params.get('language', self.language)
                    if language != self.language and not self._set_language(language): return
                    # Explicit local voices only; Android may otherwise choose a network voice.
                    selected = self.native_tts.getVoice()
                    if selected and selected.isNetworkConnectionRequired():
                        self._error('Nessuna voce offline disponibile per questa lingua. Installa i dati vocali Android.')
                        return
                    if selected:
                        self.voice_name = str(selected.getName())
                    self._ensure_audio_focus()
                    if not self._audio_focus(epoch):
                        if epoch == self._epoch:
                            self._error('Audio occupato da un’altra app. Puoi leggere la risposta in chat.')
                        return
                    pitch = max(.9, min(1.1, float(params.get('pitch', 1.0))))
                    rate = max(.85, min(1.15, float(params.get('rate', 1.0))))
                    self.native_tts.setPitch(pitch)
                    self.native_tts.setSpeechRate(rate)
                    limit = min(3500, self.native_tts.getMaxSpeechInputLength() - 1)
                    chunks = speech_chunks(text, limit)
                    identifiers = [uuid.uuid4().hex for _ in chunks]
                    self._ids.update(identifiers)
                    Bundle = autoclass('android.os.Bundle')
                    JavaString = autoclass('java.lang.String')
                    for i, (chunk, identifier) in enumerate(zip(chunks, identifiers)):
                        # PyJNIus cannot resolve Python str as the CharSequence overload.
                        from jnius import cast
                        speech = cast('java.lang.CharSequence', JavaString(chunk))
                        result = self.native_tts.speak(speech, 0 if flush and i == 0 else 1, Bundle(), identifier)
                        if result != 0:
                            self.native_tts.stop()
                            self._error('Il motore vocale ha rifiutato la risposta.')
                            break
                except Exception as error:
                    self.logger.exception('TTS playback failed')
                    self._error(f'Impossibile leggere la risposta: {error}')
            self._ui(speak_native)
        elif platform == 'macosx':
            self._process = subprocess.Popen(['say', '--', text])
            self.is_speaking = True
            self._state('speaking')
            process = self._process
            def poll(dt):
                if self._closed or process is not self._process: return False
                if process.poll() is not None:
                    self.is_speaking = False
                    self._state('idle')
                    return False
            Clock.schedule_interval(poll, .2)
        else:
            return False
        return True

    def _ensure_natural(self, epoch):
        if self._natural is None:
            from threading import Event
            loaded = Event()
            errors = []
            def load_backend():
                try:
                    with self._delivery_lock:
                        if self._closed or epoch != self._epoch or self._natural is not None: return
                        self._ensure_audio_focus()
                        from jnius import autoclass, PythonJavaClass, java_method
                        engine = self
                        class Events(PythonJavaClass):
                            __javainterfaces__ = ['org/allma/voice/KokoroVoice$Events']
                            __javacontext__ = 'app'
                            @java_method('(ILjava/lang/String;JLjava/lang/String;)V')
                            def onState(self, request, state, millis, message):
                                def deliver(dt):
                                    with engine._delivery_lock:
                                        if engine._closed or request != engine._epoch: return
                                        state_name = str(state)
                                        engine.logger.info('TTS natural_state=%s voice=%s elapsed_ms=%s', state_name, engine.voice_name, millis)
                                        engine.is_speaking = state_name == 'speaking'
                                        if state_name in ('idle', 'error'):
                                            engine._armed = False
                                            if engine._focus:
                                                engine._focus.release()
                                        if state_name == 'error': engine.last_error = str(message)
                                        else:
                                            engine.last_error = None
                                            engine.is_ready = True
                                        engine._state(state_name, str(message))
                                Clock.schedule_once(deliver, 0)
                        self._natural_events = Events()
                        backend = autoclass('org.allma.voice.KokoroVoice')()
                        if self._closed:
                            backend.close(); return
                        self._natural = backend
                except Exception as error:
                    errors.append(error)
                finally:
                    loaded.set()
            self._ui(load_backend)
            if not loaded.wait(8): raise RuntimeError('Supporto vocale Android non pronto.')
            if errors: raise RuntimeError('Supporto vocale Android non disponibile.') from errors[0]

    def prepare_voice(self, language):
        """Prepare the optional local model only while entering voice mode."""
        selected = self._natural_choice(language) if platform == 'android' else None
        if not selected or not getattr(selected[1], 'ready', False):
            return
        choice, pack, _ = selected
        from threading import Thread
        with self._delivery_lock:
            if self._closed or self._preparing:
                return
            self._preparing = True
            epoch = self._epoch

        def prepare():
            try:
                folder = pack.verify()
                self._ensure_natural(epoch)
                with self._delivery_lock:
                    if not self._closed and epoch == self._epoch and self._natural is not None:
                        if choice in SUPERTONIC_SPEAKERS:
                            self._natural.prepareSupertonic(folder)
                        else:
                            self._natural.prepare(folder)
            except Exception:
                self.logger.info('Natural voice preparation unavailable', exc_info=True)
            finally:
                with self._delivery_lock:
                    self._preparing = False
        Thread(target=prepare, daemon=True, name='ALLMA-VoicePrepare').start()

    def _speak_natural(self, text, params, flush, choice, pack, language):
        if flush: self.stop()
        epoch = self._epoch
        self.last_error = None
        self._armed = True
        self._state('starting', 'Preparo la voce naturale…')
        from threading import Thread
        def prepare():
            try:
                if not pack: raise ValueError('Scarica prima le voci naturali.')
                folder = pack.verify()
                if self._closed or epoch != self._epoch: return
                self._ensure_natural(epoch)
                # Cancellation and the final Java handoff must be one operation.
                # Otherwise a worker can enqueue audio after stop()/close() returns.
                with self._delivery_lock:
                    if self._closed or epoch != self._epoch: return
                    if not self._audio_focus(epoch):
                        raise RuntimeError('Audio focus unavailable')
                    self.voice_name = choice
                    rate = max(.85, min(1.15, float(params.get('rate', 1.0))))
                    if choice in SUPERTONIC_SPEAKERS:
                        self._natural.speakSupertonic(folder, text, language, SUPERTONIC_SPEAKERS[choice],
                                                     rate, epoch, self._natural_events)
                    else:
                        self._natural.speak(folder, text, KOKORO_SPEAKERS[choice], rate, epoch, self._natural_events)
            except Exception:
                if self._closed or epoch != self._epoch: return
                self.logger.exception('TTS natural initialization failed')
                def recover(_dt):
                    if epoch != self._epoch or self._closed:
                        return
                    if self.voice_choice == 'automatic':
                        self.speak(text, {**params, '_android_fallback': True}, flush=True)
                    else:
                        self._error('Voce naturale non disponibile. Scarica il pacchetto o seleziona Voce Android.')
                Clock.schedule_once(recover, 0)
        Thread(target=prepare, daemon=True, name='ALLMA-NaturalVoice').start()
        return True

    def stop(self):
        with self._delivery_lock:
            self._epoch += 1
            epoch = self._epoch
            self._pending = None
            self._ids.clear()
            self.is_speaking = False
            self._armed = False
            if self._focus:
                self._focus.release()
            if self._natural: self._natural.stop()
            if self.native_tts:
                owned = self.native_tts
                self._ui(lambda: owned.stop() if epoch == self._epoch else None)
            if self._process and self._process.poll() is None:
                self._process.terminate()
            self._process = None

    def close(self):
        with self._delivery_lock:
            if self._closed: return
            self._closed = True
            self.stop()
            self.is_ready = False
            if self._natural: self._natural.close()
            if self.native_tts:
                self._ui(lambda: self.native_tts.shutdown())
