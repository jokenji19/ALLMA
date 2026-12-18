"""Use Android's document picker to import a pinned model from user storage."""
import os
import threading


class ModelImport:
    REQUEST = 7852

    def __init__(self, manager):
        self.manager = manager
        self.pending = None
        self.closed = False
        self.bound = False

    def choose(self, key, progress, finish):
        from android import activity
        from android.runnable import run_on_ui_thread
        from jnius import autoclass

        @run_on_ui_thread
        def launch():
            if self.pending is not None or self.closed:
                finish(error='Una selezione è già aperta.')
                return
            self.pending = (key, progress, finish)
            try:
                if not self.bound:
                    activity.bind(on_activity_result=self._result)
                    self.bound = True
                Intent = autoclass('android.content.Intent')
                intent = Intent(Intent.ACTION_OPEN_DOCUMENT)
                intent.addCategory(Intent.CATEGORY_OPENABLE)
                intent.setType('*/*')
                autoclass('org.kivy.android.PythonActivity').mActivity.startActivityForResult(intent, self.REQUEST)
            except Exception:
                self.pending = None
                finish(error='Impossibile aprire i documenti Android.')

        launch()

    def _result(self, request_code, result_code, intent):
        if request_code != self.REQUEST or self.pending is None or self.closed:
            return
        key, progress, finish = self.pending
        self.pending = None
        if result_code != -1 or intent is None or intent.getData() is None:
            finish(message='Selezione annullata.')
            return
        threading.Thread(target=self._read, args=(intent.getData(), key, progress, finish),
                         daemon=True, name='ModelImport').start()

    def _read(self, uri, key, progress, finish):
        try:
            from jnius import autoclass
            resolver = autoclass('org.kivy.android.PythonActivity').mActivity.getContentResolver()
            descriptor = resolver.openFileDescriptor(uri, 'r')
            if descriptor is None:
                raise ValueError('File non disponibile.')
            try:
                with os.fdopen(os.dup(descriptor.getFd()), 'rb') as stream:
                    message = self.manager.import_model(key, stream, progress, cancelled=lambda: self.closed)
            finally:
                descriptor.close()
            finish(message=message)
        except (ValueError, RuntimeError) as error:
            finish(error=str(error))
        except Exception:
            finish(error='Impossibile importare il documento scelto.')

    def close(self):
        self.closed = True
        self.pending = None
        if self.bound:
            from android import activity
            activity.unbind(on_activity_result=self._result)
            self.bound = False
