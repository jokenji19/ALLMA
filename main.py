import os
import sys
import threading
import time
import zipfile
import logging
import traceback

# Kivy configuration belongs in writable private storage, not the APK code tree.
if 'ANDROID_PRIVATE' in os.environ:
    _private_files = os.environ['ANDROID_PRIVATE']
    if os.path.basename(_private_files) == 'app':
        _private_files = os.path.dirname(_private_files)
    os.environ['KIVY_HOME'] = os.path.join(_private_files, '.kivy')
    os.makedirs(os.environ['KIVY_HOME'], exist_ok=True)

from kivy.app import App
from kivy.uix.screenmanager import ScreenManager, Screen, FadeTransition
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.progressbar import ProgressBar
from kivy.uix.image import Image
from kivy.clock import Clock
from kivy.core.window import Window

# Native binaries must come from the APK recipe, never a mutable remote download.
def configure_native_library():
    if 'ANDROID_PRIVATE' not in os.environ:
        return None
    for entry in sys.path:
        for relative in ('llama_cpp/libllama.so', 'llama_cpp/lib/libllama.so'):
            candidate = os.path.join(entry, relative)
            if os.path.isfile(candidate):
                os.environ['LLAMA_CPP_LIB'] = candidate
                return candidate
    logging.error('Bundled libllama.so missing: rebuild the APK with llamacpp_android.')
    return None

configure_native_library()

# --- PLATFORM IMPORTS ---
from kivy.utils import platform

def prepare_startup_ui():
    """Load the small early UI directly from signed APK assets, before the brain."""
    if platform != 'android':
        return
    from jnius import autoclass
    activity = autoclass('org.kivy.android.PythonActivity').mActivity
    destination = os.path.join(str(activity.getFilesDir().getAbsolutePath()), 'allma_startup_ui')
    resources = ('startup_ui.py', 'assets/web/images/startup-connection.png',
                 'assets/web/fonts/Inter-Regular.ttf', 'assets/web/fonts/Inter-LICENSE.txt')
    with zipfile.ZipFile(str(activity.getApplicationInfo().sourceDir)) as package:
        for name in resources:
            data = package.read('assets/startup/' + name)
            target = os.path.join(destination, name)
            if os.path.isfile(target):
                with open(target, 'rb') as existing:
                    if existing.read() == data:
                        continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            temporary = target + '.tmp'
            with open(temporary, 'wb') as output:
                output.write(data)
            os.replace(temporary, target)
    if destination not in sys.path:
        sys.path.insert(0, destination)


class SetupScreen(Screen):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.intro = None
        self._pulse_event = None
        try:
            prepare_startup_ui()
            from startup_ui import StartupPanel
            self.intro = StartupPanel()
        except Exception as error:
            logging.exception('Early startup resources unavailable')
            self.label = Label(text='Non riesco a preparare ALLMA.\nRiapri l’app per riprovare.',
                               halign='center', color=(.3,.28,.25,1))
            self.label.bind(size=self.label.setter('text_size'))
            self.add_widget(self.label)
            return
        self.add_widget(self.intro)
        self.label = self.intro.status_label
        self.progress = self.intro.progress_bar


    def stop_animation(self):
        if getattr(self, '_pulse_event', None):
            self._pulse_event.cancel()
            self._pulse_event = None
        if getattr(self, 'intro', None):
            self.intro.stop()

    def on_leave(self):
        self.stop_animation()

    def on_enter(self):
        if self.intro is None:
            return
        self.intro.busy = True
        self.intro.resume()
        Clock.schedule_once(lambda dt: threading.Thread(target=self.extract_and_run, daemon=True).start(), 0)

    def extract_and_run(self):
        try:
            self.update_status("Leggo i componenti di ALLMA…", 10)
            if platform == 'android':
                from jnius import autoclass
                from runtime_loader import activate
                context = autoclass('org.kivy.android.PythonActivity').mActivity
                self.update_status("Verifico i componenti…", 40)
                extract_path = activate(context)
            else:
                extract_path = os.path.dirname(os.path.abspath(__file__))

            self.update_status("Collego i sistemi…", 80)
            
            if extract_path not in sys.path:
                sys.path.insert(0, extract_path)
            
            # Verify module exists
            if not os.path.exists(os.path.join(extract_path, 'allma_model')):
                 raise ImportError(f"allma_model not found in {extract_path}")

            # Import the actual app module
            try:
                from allma_model.ui.app_entry import AllmaInternalApp
                self.update_status("Apro il nostro spazio…", 100)
                
                # Switch to the internal app
                Clock.schedule_once(lambda dt: self.switch_to_internal_app(AllmaInternalApp))
            except ImportError as e:
                self.show_error(f"Internal App Not Found: {e}")
            
        except Exception as e:
            err = traceback.format_exc()
            logging.error(err)
            print(err)
            err_msg = str(e)
            Clock.schedule_once(lambda dt: self.show_error(err_msg))

    def update_status(self, text, val):
        Clock.schedule_once(lambda dt: self._update_ui(text, val))

    def _update_ui(self, text, val):
        self.intro.set_progress(val * .2, text)

    def show_error(self, err):
        self.stop_animation()
        self.label.text = 'Avvio non riuscito'
        self.intro.details_label.text = str(err)

    def switch_to_internal_app(self, InternalAppClass):
        # Instantiate the internal app to get its build result
        try:
            current_app = App.get_running_app()
            app_instance = InternalAppClass()
            new_root = app_instance.build()
            
            # Get the current running app (The Installer)
            current_app.internal_app = app_instance
            
            # Clear current screen and set new root
            self.stop_animation()
            Window.remove_widget(current_app.root)
            Window.add_widget(new_root)
            current_app.root = new_root
            app_instance.root = new_root
            app_instance.on_start()
        except Exception as e:
           self.show_error(f"App Launch Failed: {e}")

class AllmaApp(App):
    def on_pause(self):
        internal = getattr(self, 'internal_app', None)
        if internal:
            return internal.on_pause()
        screen = getattr(getattr(self, 'root', None), 'current_screen', None)
        if getattr(screen, 'intro', None):
            screen.intro.stop()
        return True

    def on_resume(self):
        internal = getattr(self, 'internal_app', None)
        if internal:
            internal.on_resume()
        else:
            screen = getattr(getattr(self, 'root', None), 'current_screen', None)
            if getattr(screen, 'intro', None):
                screen.intro.resume()

    def on_stop(self):
        internal = getattr(self, 'internal_app', None)
        if internal:
            internal.on_stop()

    def build(self):
        sm = ScreenManager(transition=FadeTransition())
        # Ensure SetupScreen is defined or imported. Assuming it is available in context or kv.
        # Actually SetupScreen wasn't visible in the snippets, assuming it's above or dynamically created.
        # Wait, I saw 'sm.add_widget(SetupScreen(name='setup'))' in the original file. 
        # I MUST PRESERVE SetupScreen usage if it exists.
        # Since I can't see SetupScreen def, I will assume it's there.
        # I will just insert on_start AFTER build.
        sm.add_widget(SetupScreen(name='setup'))
        return sm

    def on_start(self):
        print("ALLMA BOOTSTRAP: on_start", flush=True)
        if platform == 'android':
            try:
                from android.permissions import request_permissions, Permission
                print("ALLMA BOOTSTRAP: Requesting Permissions...", flush=True)
                # Aggiunti POST_NOTIFICATIONS e FOREGROUND_SERVICE per Android 13+
                request_permissions([
                    Permission.RECORD_AUDIO,
                    Permission.CAMERA,
                    Permission.WRITE_EXTERNAL_STORAGE,
                    Permission.READ_EXTERNAL_STORAGE,
                    # Fallback permissivo per versioni moderne (verrà ignorato senza crash su SDK vecchi)
                    'android.permission.FOREGROUND_SERVICE'
                ])
                
                # Background inference needs coordinated ownership/IPC before enabling
                # a second Python process against the same model and memory files.
            except Exception as e:
                print(f"ALLMA BOOTSTRAP: Permission or Service Request Failed: {e}", flush=True)

if __name__ == '__main__':
    try:
        AllmaApp().run()
    except Exception as e:
        with open('crash.log', 'w') as f:
            f.write(traceback.format_exc())
        print(traceback.format_exc())
