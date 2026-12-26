import logging
from kivymd.uix.screen import MDScreen
from kivymd.uix.boxlayout import MDBoxLayout
from kivymd.uix.floatlayout import MDFloatLayout
from kivymd.uix.textfield import MDTextField
from kivymd.uix.button import MDIconButton, MDFlatButton
from kivymd.uix.label import MDLabel
from kivymd.uix.card import MDCard
from kivymd.uix.dialog import MDDialog
from kivymd.uix.list import OneLineIconListItem, IconLeftWidget, MDList
from kivymd.uix.navigationdrawer import MDNavigationLayout, MDNavigationDrawer
from kivymd.uix.screenmanager import MDScreenManager
from kivymd.uix.scrollview import MDScrollView
from kivymd.uix.recycleview import MDRecycleView
from kivy.uix.recycleview.views import RecycleDataViewBehavior
from kivy.uix.label import Label
from kivy.properties import BooleanProperty, StringProperty, ObjectProperty, NumericProperty
from kivy.uix.recycleboxlayout import RecycleBoxLayout
from kivy.uix.behaviors import FocusBehavior
from kivy.uix.recycleview.layout import LayoutSelectionBehavior
from kivy.clock import Clock
from kivy.lang import Builder
from threading import Thread
from kivy.core.window import Window
from kivy.animation import Animation
from kivy.metrics import dp

# Import Theme
from allma_model.ui.chat_session import ChatSession
from allma_model.utils.generation_control import GenerationCancelled, check_cancelled
from allma_model.ui.theme import Theme
from allma_model.core.allma_core import ALLMACore

# Register Theme for KV
from kivy.factory import Factory
Factory.register('Theme', cls=Theme)


class ChatView(MDScreen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        from threading import Event
        from allma_model.ui.cosmic_widgets import StartupPanel
        self._startup_cancelled = Event()
        self.intro = StartupPanel()
        self.add_widget(self.intro)
        self.intro.set_stage('Carico il modello…','Preparo il modello locale e recupero la memoria.',1)
        self.core = None
        self.bridge = None
        self.conversation_id = None
        self.is_initialized = False
        self.current_voice_params = None
        self.voice_stack_status = {}
        self.voice_mode_enabled = False
        self.tts = None
        self.stt = None

        if self.is_initialized:
            return
            
        print("ChatView: Initializing...")
        
        # Initialize Core
        try:
            from allma_model.ui.webview_bridge import WebViewBridge
            from allma_model.core.allma_core import ALLMACore
            
            # Determine Models Directory
            from kivy.utils import platform
            import os
            
            models_dir = None
            if platform == 'android':
                try:
                    from android.storage import app_storage_path
                    models_dir = os.path.join(app_storage_path(), 'models')
                except ImportError:
                    # Fallback if android module not found (should not happen on device)
                    models_dir = "/data/user/0/org.allma.allma_prime/files/models"
            else:
                models_dir = os.path.join(os.getcwd(), 'models')
            
            print(f"ChatView: Initializing Core with models_dir={models_dir}")
            
            # Initialize with Model Path
            db_path = "allma.db"
            if platform == "android":
                from pathlib import Path
                from jnius import autoclass
                from allma_model.utils.runtime_storage import prepare_runtime_storage, consume_procedure_model_off_probe
                storage_dir = prepare_runtime_storage(os.path.dirname(models_dir), os.getcwd())
                db_path = os.path.join(storage_dir, "allma.db")
                activity = autoclass('org.kivy.android.PythonActivity').mActivity
                private_dir = Path(str(activity.getNoBackupFilesDir().getAbsolutePath()))
                app_info = activity.getApplicationInfo()
                debug_flag = autoclass('android.content.pm.ApplicationInfo').FLAG_DEBUGGABLE
                self._procedure_directory = private_dir / 'experience_lab' / 'procedure'
                self._procedure_model_off_probe = consume_procedure_model_off_probe(
                    private_dir, debuggable=bool(app_info.flags & debug_flag))
                isolated = private_dir / 'procedure-isolated-once'
                if self._procedure_model_off_probe and isolated.is_file():
                    # Keep bulk chat probes out of the user's history and learned rules.
                    from tempfile import mkdtemp
                    isolated.unlink()
                    scratch = Path(mkdtemp(prefix='procedure-probe-', dir=str(activity.getCacheDir().getAbsolutePath())))
                    db_path = str(scratch / 'allma.db')
                    self._procedure_directory = scratch / 'experience_lab' / 'procedure'
            Thread(target=self._load_core,args=(db_path,models_dir,platform == 'android'),
                   daemon=True,name='ALLMA-ModelStartup').start()
        except Exception as error:
            self._accept_core(None,str(error))

    def _load_core(self, db_path, models_dir, mobile):
        core = None
        try:
            core = ALLMACore(db_path=db_path, models_dir=models_dir, mobile_mode=mobile)
            if getattr(self, '_procedure_directory', None) is not None:
                core.procedure_store_dir = self._procedure_directory
            core._procedure_model_off_probe = getattr(self, '_procedure_model_off_probe', False) is True
            if core._procedure_model_off_probe:
                # The one-shot probe also covers requests that fall through to
                # the ordinary router. Leave the persisted preference alone.
                core.decision_runtime.enabled = False
            def report_progress(dt):
                if not self._startup_cancelled.is_set():
                    self.intro.set_progress(60)
            if not self._startup_cancelled.is_set():
                Clock.schedule_once(report_progress)
            if mobile and not core._procedure_model_off_probe and not self._startup_cancelled.is_set():
                core._ensure_mobile_llm()
                if (getattr(core, '_llm_ready', False) is not True
                        and getattr(core, '_llm_disabled', False) is not True
                        and getattr(core, '_model_selection_required', False) is not True):
                    raise RuntimeError('Non riesco a caricare il modello. Riapri ALLMA per riprovare.')
            if self._startup_cancelled.is_set():
                core.close()
                return
            Clock.schedule_once(lambda dt: self._accept_core(core,None))
        except Exception as error:
            if core is not None:
                try:
                    core.close()
                except Exception:
                    pass
            message = str(error)
            Clock.schedule_once(lambda dt: self._accept_core(None,message))

    def cancel_startup(self):
        self._startup_cancelled.set()
        self.intro.stop()

    def _accept_core(self, core, error):
        if self._startup_cancelled.is_set():
            if core:
                Thread(target=core.close,daemon=True,name='ALLMA-StartupCleanup').start()
            return
        if error:
            self.intro.set_stage('Avvio non riuscito',error,1,busy=False)
            return
        self.core = core
        if getattr(core, '_procedure_model_off_probe', False) is True:
            status = 'Avvio di prova con il modello spento.'
        elif getattr(core, '_llm_disabled', False) is True:
            status = 'Core e memoria sono pronti.'
        elif getattr(core, '_model_selection_required', False) is True:
            status = 'Scegli il modello nelle Impostazioni.'
        else:
            status = 'Modello e memoria sono pronti.'
        self.intro.set_stage('Apro la chat…', status, 2)
        try:
            from kivy.app import App
            from allma_model.ui.webview_bridge import WebViewBridge
            core.set_foreground(not getattr(App.get_running_app(), '_paused', False))
            # Start a conversation session
            self.chat_session = ChatSession(lambda: self.core.start_conversation("user_default"))
            self.conversation_id = self.chat_session.conversation_id
            print(f"ChatView: Started conversation {self.conversation_id}")
            
            # PHASE 14: Start Dream System Loop (Background)
            # The loop is safe: it sleeps if disabled.
            if hasattr(self.core, 'start_dreaming_loop'):
                self.core.start_dreaming_loop()
                print("ChatView: Dream System Loop Started.")
            
            # Define callback for JS messages (Input from User)
            def on_js_message(message):
                print("Message from WebView received")
                
                import json
                if isinstance(message, dict) and message.get('type') == 'chat':
                    text = message.get('text')
                    if isinstance(text, str) and text.strip():
                        try:
                            photo = message.get('photo')
                            accepted = self.submit_message(text, photo_id=photo) if photo else self.submit_message(text)
                        except Exception:
                            accepted = False
                        if accepted is False:
                            self.bridge.call_js_function('chatRejected', json.dumps(text))
                    return
                try:
                    # Only the bridge may decode control envelopes. Raw strings
                    # remain text, including JSON typed by a user.
                    data = message if isinstance(message, dict) else {}
                    if isinstance(data, dict):
                        msg_type = data.get('type')
                        action = data.get('action')
                        if msg_type == 'action' and action in ('save_reference', 'list_saved_references'):
                            self._handle_saved_reference(action, data)
                            return
                        if msg_type == 'action' and action == 'response_feedback':
                            self._handle_response_feedback(data)
                            return
                        if msg_type == 'action' and action == 'native_recovery_probe':
                            from allma_model.llm.native_health import recovery_probe
                            try:
                                if self.chat_session.is_busy or self.core._user_active.is_set():
                                    raise RuntimeError('ALLMA occupata')
                                result = recovery_probe(data.get('mode'))
                            except Exception as error:
                                result = {'error': str(error), 'synthetic': True}
                            self.bridge.execute_js(f"window._nativeRecoveryProbe={json.dumps(result)}")
                            return
                        if msg_type == 'action' and action in ('native_status', 'prepare_native_update', 'resume_native_update'):
                            from allma_model.llm.native_backend import update_status
                            from allma_model.llm.native_health import backend_status
                            busy = (self.chat_session.is_busy or self.voice_mode_enabled
                                    or getattr(self.bridge, 'benchmark_running', False)
                                    or self.core._user_active.is_set())
                            status = update_status(resume=action == 'resume_native_update',
                                reserve=action == 'prepare_native_update' and not busy)
                            status.update(backends=backend_status(self.core), busy=bool(busy))
                            self.bridge.execute_js(f"window.nativeUpdateState({json.dumps(status)})")
                            return
                        if msg_type == 'action' and action == 'review_dream_hypothesis':
                            try:
                                self.core.review_dream_hypothesis('user_default', data.get('id'),
                                    data.get('decision'), correction=data.get('correction', ''),
                                    note=data.get('note', ''), expected_revision=data.get('revision', 0))
                                result = {'ok': True, 'reviewed_id': data.get('id'), **self.core.get_dream_review_state('user_default')}
                            except Exception as error:
                                safe_error = str(error) if isinstance(error, ValueError) else 'Non è stato possibile salvare. Riprova.'
                                result = {'ok': False, 'error': safe_error}
                                try:
                                    result.update(self.core.get_dream_review_state('user_default'))
                                except Exception:
                                    pass
                            self.bridge.execute_js(f"window.dreamReviewResult({json.dumps(result)})")
                            return
                        if msg_type == 'action' and action == 'set_theme':
                            from allma_model.ui.android_bars import AndroidBars
                            AndroidBars.set_dark(data.get('dark') is True)
                            return
                        
                        if msg_type == 'action' and action in ('new_chat', 'cancel_generation'):
                            if action == 'cancel_generation':
                                request_id = data.get('request_id')
                                if type(request_id) is not int or not self.chat_session.cancel(request_id):
                                    return
                                print(f"Chat cancel accepted: request_id={request_id} origin=composer")
                            if self.stt:
                                self.stt.stop_listening(cancel=True)
                            if self.tts:
                                self.tts.stop()
                            if action == 'new_chat':
                                try:
                                    photos = getattr(self.bridge, 'photo_controller', None)
                                    if photos is not None:
                                        photos.clear()
                                    conversation = self.chat_session.new_conversation()
                                    if conversation is not None:
                                        self.conversation_id = conversation
                                        if controller := vars(self.bridge).get('workflow_controller'):
                                            controller.unlink()
                                        self.bridge.call_js_function('newChatReady', json.dumps(conversation))
                                except Exception:
                                    self.bridge.call_js_function('newChatFailed')
                            return

                        # System Actions (Profile)
                        if msg_type == 'system':
                            if action == 'update_profile':
                                name = data.get('name')
                                age = data.get('age')
                                print("ChatView: Profile update requested")
                                if self.core:
                                    self.core.update_user_identity(name, int(age) if age else 0)
                            return
                        
                        if msg_type == 'action' and action in ('dream_status', 'toggle_dream_mode'):
                            error = None
                            try:
                                if action == 'toggle_dream_mode':
                                    self.core.set_dream_mode(data.get('enabled'))
                            except Exception:
                                error = 'Modifica non salvata. Riprova.'
                            state = self.core.dream_settings()
                            if error:
                                state['error'] = error
                            self.bridge.call_js_function('receiveDreamSettings', json.dumps(state))
                            return

                        # UI Actions (Mic / Voice Mode)
                        if msg_type == 'action':
                            if action == 'download_voice_pack':
                                packs = {'kokoro': self.voice_pack, 'supertonic_3': self.supertonic_pack}
                                pack_name = data.get('pack', 'kokoro')
                                if isinstance(pack_name, str) and pack_name in packs:
                                    packs[pack_name].download()
                                return
                            if action == 'preview_voice':
                                if not self.chat_session.is_busy and self.tts:
                                    self._resume_after_voice = False
                                    if self.stt: self.stt.stop_listening(cancel=True)
                                    options = self.voice_preferences.options
                                    language = options['language'] if options['language'] != 'auto' else 'it-IT'
                                    sample = {'en':'Hello, I am ALLMA. This is how my voice sounds.',
                                              'fr':'Bonjour, je suis ALLMA. Voici ma voix.',
                                              'es':'Hola, soy ALLMA. Esta es mi voz.'}.get(language.split('-')[0])
                                    self.tts.speak(sample or 'Ciao, sono ALLMA. Questa è la mia voce.',
                                                   {'language': language, 'rate': options.get('rate', 1)}, flush=True)
                                return
                            if action == 'set_voice_options':
                                self.set_voice_options(data)
                                return
                            if action == 'get_voice_options':
                                self._report_voice_stack_status()
                                return
                            if action == 'toggle_mic':
                                self.toggle_voice_listening()
                                return
                            if action == 'set_voice_mode':
                                self.set_voice_mode(data.get('enabled') is True)
                                return

                except Exception as e:
                    # Not JSON or simple string, standard chat message
                    pass
                
                # Check for special commands
                if message == "__REQUEST_TEMPERATURE_UPDATE__":
                    # Temperature monitoring request from JS
                    if self.bridge:
                        self.bridge.inject_temperature_to_js()
                    return

                if message == "__REQUEST_DIAGNOSTICS_UPDATE__":
                    # Full Diagnostics (CPU, RAM, Soul, Logs)
                    if self.bridge:
                        diag_data = self._get_diagnostics_data()
                        # Pass object directly to JS
                        import json
                        self.bridge.execute_js(f"window.updateDiagnostics({json.dumps(diag_data)})")
                    return

                if message == "__REQUEST_DREAM_HISTORY__":
                    if self.bridge and hasattr(self.core, 'dream_manager'):
                        try:
                            import json
                            history = self.core.dream_manager.get_history(user_id='user_default')
                            safe_data = json.dumps(history)
                            self.bridge.execute_js(f"window.restoreDreamHistory({safe_data})")
                            reviews = self.core.get_dream_review_state('user_default')
                            self.bridge.execute_js(f"window.restoreDreamReviews({json.dumps(reviews)})")
                        except Exception as e:
                            print(f"[ChatView] Error fetching dream history: {e}")
                            self.bridge.execute_js('window.dreamReviewResult({ok:false,error:"Archivio delle revisioni non disponibile. Nessuna ipotesi è stata modificata."})')
                    return

                if message == "__REQUEST_LEARNING_UPDATE__":
                    if self.bridge and self.core and not getattr(self, '_learning_reading', False):
                        self._learning_reading = True
                        user = self.core._current_user_id or 'user_default'
                        def read_learning():
                            try:
                                from allma_model.core.learning_insights import snapshot
                                payload = snapshot(self.core, user)
                                if (self.core._current_user_id or 'user_default') == user:
                                    self.bridge.call_js_function('learningUIResult', json.dumps(payload))
                            finally:
                                self._learning_reading = False
                        Thread(target=read_learning, daemon=True, name='ALLMA-LearningView').start()
                    return

                if message == "__REQUEST_MEMORY_UPDATE__":
                    if self.bridge:
                        try:
                            memory_data = {"facts": {}, "logs": []}
                            if self.core:
                                # Popula i "facts" dal profilo utente (se esiste)
                                if hasattr(self.core, 'user_profile') and self.core.user_profile:
                                    prefs = self.core.user_profile.get_preferences()
                                    memory_data["facts"] = {
                                        "Stile Comunicazione": prefs.get('communication_style', 'neutral'),
                                        "Sensibilità Emotiva (0-1)": f"{prefs.get('emotional_sensitivity', 0.5):.2f}",
                                        "Coinvolgimento Sociale (0-1)": f"{prefs.get('social_engagement', 0.5):.2f}",
                                    }
                                    topics = prefs.get('favorite_topics', [])
                                    if topics:
                                        memory_data["facts"]["Argomenti Preferiti"] = ", ".join(topics)

                                # Aggiungi la cronologia vettoriale se disponibile
                                if hasattr(self.core, 'conversational_memory') and self.core.conversational_memory:
                                    mem = self.core.conversational_memory
                                    if hasattr(mem, 'vector_engine') and mem.vector_engine:
                                        memory_data["facts"]["Vettori Memorizzati"] = str(mem.vector_engine.count())

                                    # Popola i Logs (ultimi 10 messaggi)
                                    history = []
                                    if hasattr(mem, 'messages') and mem.messages:
                                        from allma_model.core.autobiographical_identity import delivery_visible
                                        history = mem.recent_messages(10)

                                    from allma_model.utils.repetition_guard import memory_display
                                    for msg in history:
                                        ts = msg.timestamp.isoformat() if hasattr(msg, 'timestamp') and hasattr(msg.timestamp, 'isoformat') else ""
                                        role = getattr(msg, 'role', 'system')
                                        content = memory_display(getattr(msg, 'content', ''),role)
                                        memory_data["logs"].append({
                                            "role": role,
                                            "content": content,
                                            "timestamp": ts,
                                            "is_thought": '[[TH:' in content
                                        })

                            import json
                            safe_data = json.dumps(memory_data)
                            self.bridge.execute_js(f"window.updateMemory({safe_data})")
                        except Exception as e:
                            print(f"[ChatView] Error fetching memory: {e}")
                            import traceback
                            traceback.print_exc()
                    return

                # Unknown controls and handler failures are not conversational input.
                if isinstance(message, str):
                    self.submit_message(message)
                
            from allma_model.voice_system.preferences import VoicePreferences
            self.voice_preferences = VoicePreferences(getattr(getattr(self.core, 'meta_learner', None), 'state_manager', None))
            from pathlib import Path
            from allma_model.voice_system.voice_pack import SUPERTONIC_3, VoicePack
            voices_dir = Path(self.core.models_dir).parent / 'voices'
            def voice_pack_changed():
                Clock.schedule_once(lambda dt: self._report_voice_stack_status(), 0)
            self.voice_pack = VoicePack(voices_dir / 'kokoro-v1', on_change=voice_pack_changed)
            self.supertonic_pack = VoicePack(voices_dir / 'supertonic-3', on_change=voice_pack_changed,
                                             source=SUPERTONIC_3)
            # Initialize TTS Engine
            try:
                from allma_model.voice_system.tts_engine import TTSEngine
                self.tts = TTSEngine(on_state=self._on_tts_state)
                self.tts.voice_pack = self.voice_pack
                self.tts.supertonic_pack = self.supertonic_pack
                self.tts.voice_choice = self.voice_preferences.options['voice']
                print("ChatView: TTS Engine Linked.")
            except Exception as e:
                print(f"ChatView: TTS Init Failed: {e}")
                self.tts = None

            # Initialize Bridge
            self.bridge = WebViewBridge(on_js_message, core=self.core,
                startup_error=lambda message: self.intro.set_stage('Avvio non riuscito', message, 1, busy=False))
            self.bridge.chat_session = self.chat_session
            self.bridge.enable_photo_sharing()
            self.is_initialized = True
            self.voice_mode_enabled = False # Track Voice Mode State
            
            # Register UI Output Callback with Core (For Proactive Messages)
            if hasattr(self.core, 'register_output_callback'):
                self.core.register_output_callback(self._handle_core_output)
                if self.core._current_user_id is None:
                    self.core._current_user_id = 'user_default'
                
            # Initialize STT Engine
            try:
                from allma_model.voice_system.stt_engine import STTEngine
                # Callback: When text is recognized
                def on_stt_text(text):
                    print("ChatView: STT final result received.")
                    
                    if self.voice_mode_enabled:
                         # 1. Update Visual Feedback (Final)
                        if self.bridge:
                            self.bridge.update_voice_text(text)
                        
                        # 2. SEND TO LLM (Critical Fix!)
                        # User wants it treated "As if written"
                        if text and text.strip():
                            command = str(text).strip().rstrip('.!?').casefold()
                            if command in ('scatta una foto', 'apri la fotocamera', 'usa il fotogramma') and not self.chat_session.is_busy:
                                self.bridge.handle_photo('photo_screen' if command == 'usa il fotogramma' else 'photo_camera')
                                self._voice_state('idle', 'L’immagine comparirà nella chat.')
                            else:
                                photos = getattr(self.bridge, 'photo_controller', None)
                                token = getattr(photos, 'token', None)
                                if not self.submit_message(str(text), echo_user=True,
                                        **({'photo_id': token} if isinstance(token, str) else {})):
                                    self._voice_state('idle', 'Attendi la risposta oppure interrompila.')

                    else:
                        # Standard Chat Input
                        if self.bridge:
                            self.bridge.set_input_text(text)
                
                def on_stt_partial(text):
                    # Visual Feedback during speech
                    if self.voice_mode_enabled and self.bridge:
                        self.bridge.update_voice_text(text)

                options = self.voice_preferences.options
                self.stt = STTEngine(on_stt_text, on_stt_partial, on_state=self._on_stt_state, on_level=self._on_voice_level,
                                     language=options['language'], on_language=self._on_voice_language,
                                     allow_service_fallback=options['allow_service_fallback'])
                print("ChatView: STT Engine Linked.")
            except Exception as e:
                print(f"ChatView: STT Init Failed: {e}")
                self.stt = None

            self._report_voice_stack_status()

            # Start Learning Status Loop (Every 5 seconds)
            self._learning_status_event = Clock.schedule_interval(self.update_learning_status, 5.0)
            self._proactive_future = None
            self._proactive_event = Clock.schedule_interval(self._check_proactive_tick, 60.0)
            self.is_initialized = True
            self.intro.set_progress(90)
            self.intro.stop()
            
        except Exception as e:
            self.intro.set_stage('Interfaccia non disponibile',str(e),2,busy=False)
            print(f"Error initializing ChatView: {e}")
            import traceback
            traceback.print_exc()

    
    def submit_message(self, user_text, echo_user=False, photo_id=None):
        """Reserve the turn before starting a worker, so reset/cancel cannot overtake it."""
        if not self.core or not isinstance(user_text, str) or not user_text.strip():
            return False
        turn = self.chat_session.begin()
        if turn is None:
            self.bridge.call_js_function('chatNotice', '"Attendi la risposta o premi Interrompi."')
            return False
        turn.voice_delivery = bool(self.voice_mode_enabled)
        try:
            options = {'echo_user': echo_user, 'turn': turn}
            if photo_id is not None:
                photos = getattr(self.bridge, 'photo_controller', None)
                if callable(getattr(type(photos), 'take_attachment', None)):
                    attachment = photos.take_attachment(photo_id)
                else:
                    photo = photos.take(photo_id) if photos else None
                    attachment = (photo, None) if photo is not None else None
                if attachment is None:
                    self.chat_session.finish(turn)
                    return False
                options['photo'], options['photo_source'] = attachment
            if getattr(self, 'stt', None):
                self.stt.stop_listening(cancel=True)
            Thread(target=self.process_message, args=(user_text,),
                   kwargs=options, daemon=True).start()
        except Exception:
            self.chat_session.finish(turn)
            raise
        return True

    def process_message(self, user_text, echo_user=False, turn=None, photo=None, photo_source=None):
        if turn is None:
            turn = self.chat_session.begin()
        if turn is None:
            self.bridge.call_js_function('chatNotice', '"Attendi la risposta o premi Interrompi."')
            return

        terminal = None
        try:
            # Call the ACTUAL Core API
            print("Processing user message")
            
            # Start Stream UI
            if echo_user:
                self.bridge.send_message_to_js(user_text, "user")
            self.bridge.start_stream(turn.request_id)
            
            # Stop any previous speech & Clear Queue
            if self.tts:
                self.tts.stop()
            
            voice_params = None
            
            def on_stream_data(data):
                check_cancelled(turn.cancelled)
                msg_type = data.get('type')
                content = data.get('content')

                if msg_type == 'reference':
                    self.bridge.reference_activity(content,turn.request_id)
                    return
                if msg_type not in ('thought','answer'):
                    return
                
                if not content: return
                
                is_thought = (msg_type == 'thought')
                self.bridge.stream_chunk(content, is_thought, turn.request_id)
                
            # Call Core with Callback
            check_cancelled(turn.cancelled)
            controller = vars(self.bridge).get('workflow_controller')
            local_answer = controller.dialogue(turn, user_text) if controller and photo is None else None
            material = getattr(turn, 'local_material', None)
            if local_answer:
                from allma_model.response_system.contextual_response import ProcessedResponse
                check_cancelled(turn.cancelled)
                processed_response = ProcessedResponse(content=local_answer, topics=['percorsi'],
                    metadata={'source': 'workflow_local', 'generation': {'status': 'completed', 'llm_used': False}})
                on_stream_data({'type': 'answer', 'content': local_answer})
            else:
                processed_response = self.core.process_message(
                    user_id="user_default",
                    conversation_id=turn.conversation_id,
                    message=user_text,
                    context={'delivery_mode': 'voice'} if getattr(turn, 'voice_delivery', self.voice_mode_enabled) else None,
                    cancel_event=turn.cancelled,
                    stream_callback=on_stream_data,
                    **({'photo': photo} if photo is not None else {}),
                    **({'local_material': material} if material else {}),
                    **({'photo_source': photo_source} if photo_source else {})
                )
            
            # End Stream
            check_cancelled(turn.cancelled)
            from allma_model.core.learning_insights import response_origin
            from allma_model.core.response_feedback import response_id
            origin = response_origin(processed_response.metadata, processed_response.is_valid)
            if local_answer:
                origin = {'kind': 'workflow_local', 'label': 'Percorsi'}
            elif processed_response.is_valid and processed_response.content.strip() and origin.get('kind') != 'research_choices':
                origin['feedback_id'] = response_id(processed_response.metadata)
            terminal = self.bridge.end_stream(processed_response.content, turn.request_id,
                origin=origin,
                generation=(getattr(processed_response, 'metadata', None) or {}).get('generation', {}),
                **({'plan_review':processed_response.metadata['goal_plan_review']}
                   if (getattr(processed_response,'metadata',None) or {}).get('goal_plan_review') else {}))
            if photo_source and processed_response.is_valid and processed_response.content.strip():
                self.bridge.remember_visual_observation(processed_response.content, photo_source)

            if self.bridge and self.voice_mode_enabled:
                try:
                    metadata = processed_response.metadata if hasattr(processed_response, 'metadata') else {}
                    emotion = processed_response.emotion
                    if hasattr(emotion, "value"):
                        emotion = emotion.value
                    payload = {
                        "emotion": str(emotion),
                        "intensity": metadata.get("emotion_intensity"),
                        "valence": metadata.get("emotion_valence"),
                        "arousal": metadata.get("emotion_arousal"),
                        "dominance": metadata.get("emotion_dominance"),
                        "topic": processed_response.topic if hasattr(processed_response, 'topic') else None,
                        "intent": metadata.get("intent"),
                        "memory_gate_status": metadata.get("memory_gate_status"),
                        "memory_score": metadata.get("memory_score"),
                        "confidence": getattr(processed_response, 'confidence', None),
                        "knowledge_integrated": getattr(processed_response, 'knowledge_integrated', False),
                    }
                    self.bridge.update_voice_internal_state(payload)
                except Exception:
                    pass
            
            # Flush remaining TTS
            if hasattr(processed_response, 'voice_params'):
                self.current_voice_params = processed_response.voice_params
                voice_params = processed_response.voice_params
            
            if (self.tts and processed_response.is_valid and processed_response.content.strip()
                    and self.voice_mode_enabled and getattr(turn, 'voice_delivery', False)):
                voice_params = dict(voice_params or {})
                from allma_model.voice_system.languages import language_tag
                options = self.voice_preferences.options
                recognition = (getattr(self.stt, 'detected_language', None) or 'it-IT'
                               if options['language'] == 'auto' else options['language'])
                reply_language = getattr(self.core, '_language_lock', {}).get(turn.conversation_id)
                voice_params['language'] = (recognition if not reply_language
                    or recognition.split('-')[0] == reply_language else language_tag(reply_language))
                voice_params['rate'] = options.get('rate', 1)
                self._resume_after_voice = options.get('continuous', False)
                if not self.tts.speak(processed_response.content.strip(), voice_params=voice_params, flush=True):
                    self._resume_after_voice = False
            elif self.voice_mode_enabled:
                # An unresolved turn has no utterance. Return the microphone UI
                # to idle instead of waiting for a TTS callback that cannot occur.
                self._voice_state('idle')
            

        except GenerationCancelled:
            if hasattr(self, '_voice_state'):
                self._voice_state('idle', 'Risposta interrotta. Tocca il microfono per parlare.')
            from allma_model.core.learning_insights import response_origin
            generation={'status':'cancelled'}
            terminal = self.bridge.end_stream('', turn.request_id, generation=generation,
                origin=response_origin({'generation':generation},False))
        except Exception:
            import logging
            logging.exception('Errore durante la risposta')
            self._voice_state('error', 'Non sono riuscita a completare la risposta.')
            from allma_model.core.learning_insights import response_origin
            generation={'status':'inference_error'}
            if terminal is None:
                terminal = self.bridge.end_stream('', turn.request_id, generation=generation,
                    origin=response_origin({'generation':generation},False))
        finally:
            try:
                import json
                try:
                    conversation = self.chat_session.finish(turn)
                finally:
                    self.bridge.finish_turn(turn.request_id, terminal)
                if conversation is not None:
                    self.conversation_id = conversation
                    if controller := vars(self.bridge).get('workflow_controller'):
                        controller.unlink()
                    self.bridge.call_js_function('newChatReady', json.dumps(conversation))
            except Exception:
                import logging
                logging.exception('Impossibile creare la nuova conversazione')
                self.bridge.call_js_function('newChatFailed')

    def _voice_state(self, state, message=''):
        if self.bridge and self.voice_mode_enabled:
            import json
            self.bridge.call_js_function('updateVoiceState', json.dumps({'state': state, 'message': message}))

    def _on_stt_state(self, state, message):
        # A cancelled microphone must not overwrite an active response/playback.
        if state == 'idle' and (self.chat_session.is_busy or (self.tts and self.tts.is_speaking)):
            return
        self._voice_state(state, message)
        self._report_voice_stack_status()

    def _on_tts_state(self, state, message):
        if state == 'ready':
            self._report_voice_stack_status()
            return
        self._voice_state('synthesizing' if state == 'starting' else state, message)
        self._report_voice_stack_status()
        if state in ('idle', 'error') and getattr(self, '_resume_after_voice', False):
            self._resume_after_voice = False
            if state == 'idle' and self.voice_mode_enabled and self.stt:
                def listen(_dt):
                    self._microphone_handoff = None
                    if self.voice_mode_enabled and not self.chat_session.is_busy and self.stt:
                        self.stt.start_listening()
                self._microphone_handoff = Clock.schedule_once(listen, .16)

    def _on_voice_level(self, level):
        if self.bridge and self.voice_mode_enabled:
            self.bridge.call_js_function('updateVoiceLevel', str(float(level)))

    def _on_voice_language(self, tag):
        if self.voice_mode_enabled and self.chat_session:
            self.core._language_lock[self.chat_session.conversation_id] = tag.split('-')[0]
        self._report_voice_stack_status()

    def set_voice_options(self, data):
        if self.chat_session.is_busy:
            self._voice_state('thinking', 'Attendi la fine della risposta per cambiare lingua o voce.')
            self._report_voice_stack_status()
            return
        try:
            options = self.voice_preferences.update(data)
            self._resume_after_voice = False
            self._cancel_microphone_handoff()
            if self.stt:
                self.stt.stop_listening(cancel=True)
                self.stt.configure(options['language'], options['allow_service_fallback'])
            if self.tts:
                self.tts.stop()
                self.tts.voice_choice = options['voice']
            self._voice_state('idle', 'Preferenze salvate. Tocca il microfono per parlare.')
        except Exception:
            self._voice_state('error', 'Impossibile salvare le preferenze vocali.')
        self._report_voice_stack_status()

    def set_voice_mode(self, enabled):
        self.voice_mode_enabled = enabled
        self._resume_after_voice = False
        self._report_voice_stack_status()
        if not enabled:
            self._cancel_microphone_handoff()
            if self.stt: self.stt.stop_listening(cancel=True)
            if self.tts: self.tts.stop()
            return
        if self.chat_session.is_busy:
            self._voice_state('thinking', 'Sto preparando la risposta…')
        elif self.stt:
            options = self.voice_preferences.options
            if options['language'] != 'auto': self._on_voice_language(options['language'])
            self._listen_after_playback()
            if self.tts and options['voice'] != 'android' and hasattr(self, 'voice_pack'):
                self.tts.prepare_voice('it-IT' if options['language'] == 'auto' else options['language'])
        else:
            self._voice_state('error', 'Il riconoscimento vocale non è disponibile.')

    def toggle_voice_listening(self):
        self._resume_after_voice = False
        if self._cancel_microphone_handoff():
            self._voice_state('idle', 'Tocca il microfono per parlare.')
            return
        if self.chat_session.is_busy:
            self.chat_session.cancel()
            if self.tts: self.tts.stop()
            self._voice_state('idle', 'Risposta interrotta. Tocca il microfono per parlare.')
            return
        if not self.stt:
            self._voice_state('error', 'Il riconoscimento vocale non è disponibile.')
        elif self.stt.is_listening:
            self.stt.stop_listening()
        else:
            options = self.voice_preferences.options
            if options['language'] != 'auto': self._on_voice_language(options['language'])
            self._listen_after_playback()

    def _cancel_microphone_handoff(self):
        handoff = getattr(self, '_microphone_handoff', None)
        if handoff is not None:
            handoff.cancel()
            self._microphone_handoff = None
            return True
        return False

    def _listen_after_playback(self):
        outgoing = self.tts and self.tts.playback_pending is True
        if self.tts:
            self.tts.stop()
        if not outgoing:
            self.stt.start_listening()
            return
        self._voice_state('idle', 'Passo dalla voce al microfono…')

        def listen(_dt):
            self._microphone_handoff = None
            if self.voice_mode_enabled and not self.chat_session.is_busy and self.stt:
                self.stt.start_listening()

        self._microphone_handoff = Clock.schedule_once(listen, .14)

    def suspend_voice(self, close=False):
        self.voice_mode_enabled = False
        self._resume_after_voice = False
        handoff = getattr(self, '_microphone_handoff', None)
        if handoff is not None:
            handoff.cancel()
            self._microphone_handoff = None
        if close and hasattr(self, 'voice_pack'): self.voice_pack.close()
        if close and hasattr(self, 'supertonic_pack'): self.supertonic_pack.close()
        if self.stt:
            self.stt.close() if close else self.stt.stop_listening(cancel=True)
        if self.tts:
            self.tts.close() if close else self.tts.stop()
        if self.bridge:
            self.bridge.call_js_function('hideVoiceMode')

    def _report_voice_stack_status(self):
        stt_ok = (False if self.stt.last_error else True if self.stt.is_ready else None) if self.stt else False
        tts_ok = (False if self.tts.last_error else True if self.tts.is_ready else None) if self.tts else False
        llm_ready = bool(getattr(self.core, '_llm_ready', False))
        llm_error = getattr(self.core, '_mobile_llm_error', None)
        models_dir = getattr(self.core, 'models_dir', None)
        llm_ok = True if llm_ready else (False if llm_error else None)
        self.voice_stack_status = {
            'stt': stt_ok,
            'tts': tts_ok,
            'voice_pack': self.voice_pack.status() if hasattr(self, 'voice_pack') else {},
            'supertonic_pack': self.supertonic_pack.status() if hasattr(self, 'supertonic_pack') else {},
            'voice_busy': bool(self.chat_session.is_busy) if getattr(self, 'chat_session', None) else False,
            'options': dict(self.voice_preferences.options) if hasattr(self, 'voice_preferences') else {},
            'language_support': getattr(self.stt, 'support', {}),
            'detected_language': getattr(self.stt, 'detected_language', None),
            'stt_error_code': getattr(self.stt, 'last_error_code', None),
            'stt_error': getattr(self.stt, 'last_error', None),
            'tts_error': getattr(self.tts, 'last_error', None),
            'stt_on_device': getattr(self.stt, 'on_device', False),
            'voice_name': getattr(self.tts, 'voice_name', None),
            'llm': llm_ok,
            'models_dir': models_dir,
            'llm_error': llm_error
        }

        if self.bridge:
            llm_label = "OK" if llm_ok is True else ("KO" if llm_ok is False else "LOADING")
            status_line = f"Diagnostica Voce → STT: {'OK' if stt_ok else 'KO'} | TTS: {'OK' if tts_ok else 'KO'} | LLM: {llm_label}"
            if llm_ok is False and llm_error:
                status_line += f" | LLM Err: {llm_error}"
            try:
                import json
                status_payload = json.dumps(self.voice_stack_status)
                self.bridge.call_js_function("updateVoiceStackStatus", status_payload)
            except Exception:
                pass
    def update_learning_status(self, dt):
        """Report observed activity; message count is not intelligence."""
        if not self.core or not self.bridge:
            return
        # An overheated startup may have deferred the only early preload.
        # Retry while the app is idle, through the same thermal and lifecycle gates.
        if not self.chat_session.is_busy and not self.voice_mode_enabled:
            self.core.preload_decider(retry_interval=10.)
        try:
            memory = self.core.conversational_memory
            if not memory.lock.acquire(blocking=False):
                return
            try:
                count = memory.message_count('user_default','user')
            finally:
                memory.lock.release()
            self.bridge.update_synergy(None, f'{count} messaggi tuoi registrati')
        except Exception as error:
            logging.debug('Learning activity unavailable: %s', error)

    def _handle_saved_reference(self, action, data):
        import json
        from allma_model.core.learning_insights import saved_reference_page

        request = data.get('request')
        if type(request) is not int or not 0 < request < 2**31:
            return
        core, bridge = self.core, self.bridge
        conversation = self.chat_session.conversation_id

        def work():
            result = {'action': action, 'request': request, 'ok': False}
            try:
                if action == 'save_reference':
                    identifier, saved = data.get('id'), data.get('saved')
                    core.set_reference_saved('user_default', conversation, identifier, saved)
                    result.update(id=identifier, saved=saved)
                else:
                    archive = core.saved_references
                    offset = data.get('offset', 0)
                    if type(offset) is not int or not 0 <= offset < archive.LIMIT or offset % archive.PAGE_SIZE:
                        raise ValueError
                    page = saved_reference_page(archive, 'user_default', offset)
                    for item in page['items']:
                        if item['origin']['kind'] == 'web_search':
                            core.public_references.register_web_links(item['origin']['sources'])
                    result.update(page)
                result['ok'] = True
            except ValueError as error:
                result['error'] = (str(error) if action == 'save_reference' else
                                   'Non riesco a leggere le fonti salvate. Riprova.')
            except Exception as error:
                logging.warning('Saved references action failed: %s', type(error).__name__)
            if bridge is self.bridge:
                bridge.call_js_function('receiveSavedReferences', json.dumps(result))

        Thread(target=work, daemon=True, name='ALLMA-SavedReferences').start()

    def _handle_response_feedback(self, data):
        import json

        request = data.get('request')
        if type(request) is not int or not 0 < request < 2**31:
            return
        core, bridge = self.core, self.bridge
        conversation = self.chat_session.conversation_id
        identifier = data.get('id')

        def work():
            result = {'action': 'response_feedback', 'request': request, 'id': identifier, 'ok': False}
            try:
                result['feedback'] = core.give_response_feedback(
                    'user_default', conversation, identifier, data.get('vote'), data.get('note'))
                result['ok'] = True
            except ValueError as error:
                result['error'] = str(error)
            except Exception as error:
                logging.warning('Response feedback unavailable: %s', type(error).__name__)
            if bridge is self.bridge:
                bridge.call_js_function('receiveSavedReferences', json.dumps(result))

        Thread(target=work, daemon=True, name='ALLMA-ResponseFeedback').start()

    def _get_diagnostics_data(self):
        """Collects system stats and soul state for the Diagnostics Panel."""
        stats = {
            "resources": {"cpu": None, "ram": None, "temp": None},
            "soul": {"energy": 0, "chaos": 0, "entropy": 0, "state_label": "Offline"},
            "logs": []
        }

        try:
            from allma_model.utils.resource_diagnostics import ResourceDiagnostics
            if not hasattr(self, '_resource_diagnostics'):
                self._resource_diagnostics = ResourceDiagnostics()
            stats['resources'] = self._resource_diagnostics.read(
                getattr(self.core, 'system_monitor', None))
            from allma_model.llm.native_health import backend_status
            stats['backends'] = backend_status(self.core)
            orchestrator = getattr(self.core, 'module_orchestrator', None)
            if orchestrator:
                stats['modules'] = orchestrator.get_stats()
                for name, module in stats['modules']['modules'].items():
                    stats['logs'].append({'time': '', 'msg': f"[MODULO] {name}: {module['last_status']}"})

            # 2. V5 Identity State (Metabolic)
            if self.core and hasattr(self.core, 'identity_engine_v5') and self.core.identity_engine_v5:
                eng = self.core.identity_engine_v5
                # Access internal state directly for diagnostics (lightweight)
                stats["soul"] = {
                    "energy": getattr(eng, '_maturity', 0.0), # Reusing energy bar for Maturity
                    "chaos": getattr(eng, '_base_stability', 0.5), # Reusing chaos bar for Stability 
                    "entropy": getattr(eng, "_last_entropy", 1.0),
                    "state_label": f"Maturity: {getattr(eng, '_maturity', 0):.2f}"
                }
                
                # Entropy is tracked in the tracker
                if hasattr(eng, 'entropy_tracker'):
                    # We can't easily get 'current' entropy without text, 
                    # but we can get the average variance or similar if exposed.
                    # For now, let's use stability inverted as a proxy for visual feedback if entropy not available
                    stats["soul"]["entropy"] = 1.0 - getattr(eng, '_base_stability', 0.5)

            # Legacy/Fallback Soul (if V5 not active)
            elif self.core and hasattr(self.core, 'soul'):
                s = self.core.soul.state
                stats["soul"] = {
                    "energy": getattr(s, 'energy', 0.5),
                    "chaos": getattr(s, 'chaos', 0.1),
                    "entropy": 1.0 - getattr(s, 'stability', 0.5),
                    "state_label": "Legacy Soul"
                }
            
            # 3. Neuroplasticity Stats
            if self.core and hasattr(self.core, 'neuroplasticity_v5') and self.core.neuroplasticity_v5:
                # Add a specific field for frontend if it supports it, or append to logs
                active_rules = len(self.core.neuroplasticity_v5.rules)
                stats["neuro"] = {"active_rules": active_rules}

            
            # 3. Recent Logs (Mock or recent memory)
            # If we had a log buffer. For now, show last interactions from memory
            if self.core and hasattr(self.core, 'conversational_memory'):
                mem = self.core.conversational_memory
                # Robust history retrieval (Fallback to .messages)
                msgs = []
                if hasattr(mem, 'messages'):
                    from allma_model.core.autobiographical_identity import delivery_visible
                    msgs = mem.recent_messages(5)
                
                for m in msgs:
                    import datetime
                    m_role = getattr(m, 'role', 'SYSTEM')
                    m_content = getattr(m, 'content', '')
                    m_ts = getattr(m, 'timestamp', None)
                    
                    ts = m_ts.strftime("%H:%M:%S") if m_ts else "--:--"
                    # Truncate content
                    short_content = (m_content[:40] + '..') if len(m_content) > 40 else m_content
                    stats["logs"].append({"time": ts, "msg": f"[{m_role.upper()}] {short_content}"})

        except Exception as e:
            print(f"Diag Error: {e}")
        
        return stats

    def _check_proactive_tick(self, dt):
        if not self.core or self.voice_mode_enabled or not self.core._foreground or not self.core.dream_enabled:
            return
        if self._proactive_future is None or self._proactive_future.done():
            self._proactive_future = self.core.cpu_pool.submit(self.core.check_proactive_trigger)

    def _handle_core_output(self, data):
        """
        Handle output pushed from Core (e.g. Proactive Messages).
        Executed in Core's thread, so we must be careful with UI bridge.
        """
        try:
            msg_type = data.get('type')
            content = data.get('content')
            if data.get('user_id') and data['user_id'] != 'user_default':
                return False
            
            if not self.bridge:
                print("ChatView: Cannot handle core output - Bridge not ready.")
                return False

            print(f"ChatView: Core output type={msg_type}")
            
            if msg_type == 'thought':
                # Retired unscoped callback. Active thoughts carry a request ID
                # through on_stream_data; never inject source code or mix turns.
                return False
                
            elif msg_type == 'proactive':
                # Retry acknowledgement without showing or notifying twice in
                # this UI session. The archive owns the stable delivery ID.
                request_id = data.get('request_id')
                seen = getattr(self, '_proactive_seen', None)
                if seen is None:
                    from collections import deque
                    seen = self._proactive_seen = deque(maxlen=128)
                if request_id and request_id in seen:
                    return True
                if (data.get('conversation_id') != self.conversation_id
                        or getattr(self.bridge, 'webview', None) is None):
                    return False
                self.bridge.send_message_to_js(content, 'bot')
                if request_id:
                    seen.append(request_id)
                self.bridge.notify_event('message')
            elif msg_type == 'text':
                # Show bot message
                self.bridge.send_message_to_js(content, 'bot')
                
            elif msg_type == 'status':
                # Handle Status Updates (e.g. Dreaming)
                for key, value in content.items():
                    import json
                    self.bridge.call_js_function('updateStatus', json.dumps(str(key)) + ', ' + json.dumps(bool(value)))

            elif msg_type == 'dream_log':
                if isinstance(content, dict) and content.get('phase') == 'done':
                    self.bridge.notify_event('dream')
                # Stream dream reasoning to the Dream Journal panel
                import json
                self.bridge.execute_js(f"window.handleDreamLog && window.handleDreamLog({json.dumps(content)})")
            return True

        except Exception as e:
            print(f"ChatView: Error handling core output: {e}")
            return False
