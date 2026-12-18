from pathlib import Path
import ast
import json
import sys
from types import SimpleNamespace,ModuleType
from unittest.mock import Mock
import pytest
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[2]


def method(name):
    path=ROOT/'allma_model/ui/webview_bridge.py'
    tree=ast.parse(path.read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='WebViewBridge')
    node=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name==name)
    env={};exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),str(path),'exec'),env)
    return env[name]


@pytest.mark.parametrize('sdk',[24,32,33,36])
def test_native_back_connects_gesture_and_legacy_key_to_one_router(monkeypatch,sdk):
    jnius=ModuleType('jnius');jnius.PythonJavaClass=object
    jnius.java_method=lambda signature:lambda fn:fn
    jnius.autoclass=lambda name:SimpleNamespace(SDK_INT=sdk)
    monkeypatch.setitem(sys.modules,'jnius',jnius)
    bridge=SimpleNamespace(webview=Mock(),execute_js=Mock())
    activity=Mock()
    method('_install_back_handler')(bridge,activity)
    assert bridge._back_key.onKey(None,24,SimpleNamespace(getAction=lambda:1)) is False
    assert bridge._back_key.onKey(None,4,SimpleNamespace(getAction=lambda:0)) is True
    bridge.execute_js.assert_not_called()
    bridge._back_key.onKey(None,4,SimpleNamespace(getAction=lambda:1))
    assert bridge.execute_js.call_count==1
    if sdk>=33:
        activity.getOnBackInvokedDispatcher.return_value.registerOnBackInvokedCallback.assert_called_once_with(0,bridge._back_callback)
        bridge._back_callback.onBackInvoked()
        assert bridge.execute_js.call_count==2
    else:activity.getOnBackInvokedDispatcher.assert_not_called()


class Document(HTMLParser):
    def __init__(self):super().__init__();self.ids=[];self.screens=[];self.options=[];self.popups=[];self.select=None
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if 'id' in attrs:self.ids.append(attrs['id'])
        if 'data-screen' in attrs:self.screens.append(attrs['data-screen'])
        if tag=='select':self.select=attrs.get('id')
        if tag=='option' and self.select=='benchmark-profile':self.options.append(attrs.get('value'))
        if set(attrs.get('class','').split())&{'sidebar-panel','modal-backdrop'}:self.popups.append(attrs)


def test_sidebar_destinations_are_internal_pages_and_all_benchmark_choices_remain():
    doc=Document();doc.feed((ROOT/'assets/web/index.html').read_text())
    assert len(doc.ids)==len(set(doc.ids))
    assert set(doc.screens)=={'settings','memory','dream','voice','profile','diagnostics','learning','personality'}
    assert not doc.popups
    assert {'model-installed','model-catalog','composer-model-name','backup-auto','notification-toggle',
            'dream-mode-toggle','benchmark-start','decider-toggle','voice-mic-btn'}<=set(doc.ids)
    assert len(doc.options)==len(set(doc.options))
    tree=ast.parse((ROOT/'allma_model/ui/webview_bridge.py').read_text())
    allowed=next(node.comparators[0] for node in ast.walk(tree) if isinstance(node,ast.Compare)
                 and isinstance(node.left,ast.Name) and node.left.id=='profile'
                 and isinstance(node.ops[0],ast.NotIn) and isinstance(node.comparators[0],ast.Tuple))
    # The paired battery diagnostic is armed by the external measurement runner.
    assert set(ast.literal_eval(allowed))-set(doc.options)=={'energy_comparison'}
    assert set(doc.options)<=set(ast.literal_eval(allowed))


def test_offline_android_bundle_loads_navigation_after_legacy_callbacks():
    source=(ROOT/'allma_model/ui/webview_bridge.py').read_text()
    assert source.index("'navigation.js'")>source.index("'script_v24.js'")
    assert source.index("'navigation.js'")>source.index("'personality_ui.js'")
    from allma_model.ui.web_assets import inline_stylesheets
    root=ROOT/'assets/web'
    html=inline_stylesheets((root/'index.html').read_text(),root)
    assert 'internal pages, one surface' in html
    assert 'href="screens.css"' not in html


def test_personality_bridge_scopes_reads_and_disposes_stale_profile(monkeypatch):
    from allma_model.core import learning_insights

    core = SimpleNamespace(_current_user_id='active')
    bridge = SimpleNamespace(core=core, call_js_function=Mock())
    handler = method('handle_personality_snapshot')
    handler.__globals__['json'] = json
    project = Mock(return_value={'status': 'ok', 'preferences': ['tono informale']})
    monkeypatch.setattr(learning_insights, 'personality_snapshot', project)
    handler(bridge, True)
    handler(bridge, '5')
    project.assert_not_called()
    handler(bridge, 5)
    project.assert_called_once_with(core, 'active')
    callback, payload = bridge.call_js_function.call_args.args
    assert callback == 'receivePersonalitySnapshot'
    assert json.loads(payload) == {'status': 'ok', 'preferences': ['tono informale'], 'request': 5}

    def switch_owner(system, user):
        system._current_user_id = 'other'
        return {'status': 'ok', 'preferences': ['tono informale']}

    project.side_effect = switch_owner
    handler(bridge, 6)
    assert json.loads(bridge.call_js_function.call_args.args[1]) == {'status': 'unavailable', 'request': 6}


def test_wardrobe_bridge_persists_only_the_active_profile_and_rejects_extra_fields(tmp_path):
    from allma_model.utils.avatar_presence import AvatarPresence
    from allma_model.utils.cognitive_state import CognitiveStateStore

    db = tmp_path/'allma.db'
    store = CognitiveStateStore(db)
    store.put('personality', {'traits': {'curiosity': .5}})
    bridge = SimpleNamespace(core=SimpleNamespace(_current_user_id='active', db_path=db), call_js_function=Mock())
    handler = method('handle_personality_wardrobe')
    handler.__globals__['json'] = json
    choice = {'outfit': 'ivory', 'accent': 'blue', 'motion': False}
    handler(bridge, 1, dict(choice, owner='other'))
    assert json.loads(bridge.call_js_function.call_args.args[1])['status'] == 'unavailable'
    assert store.get('avatar_wardrobe') == {}
    handler(bridge, 2, choice)
    callback, payload = bridge.call_js_function.call_args.args
    assert callback == 'receivePersonalityWardrobe'
    assert json.loads(payload) == {'request': 2, 'status': 'ok', 'wardrobe': choice}
    assert AvatarPresence(db).wardrobe('active') == choice
    assert AvatarPresence(db).wardrobe('other') == AvatarPresence.ORIGINAL_WARDROBE
    assert store.get('personality') == {'traits': {'curiosity': .5}}


def test_identity_3d_bridge_delivers_only_local_resources_on_request():
    from base64 import b64decode
    import struct

    handler = method('handle_identity_3d_assets')
    handler.__globals__.update(json=json, __file__=str(ROOT/'allma_model/ui/webview_bridge.py'))
    bridge = SimpleNamespace(call_js_function=Mock())
    handler(bridge, True)
    handler(bridge, 2**31)
    bridge.call_js_function.assert_not_called()
    handler(bridge, 9)
    calls = bridge.call_js_function.call_args_list
    assert [call.args[0] for call in calls] == ['receiveIdentity3DAsset'] * 3
    packets = [json.loads(call.args[1]) for call in calls]
    assert [packet['name'] for packet in packets] == ['mesh', 'texture', 'voice']
    assert all(packet['request'] == 9 for packet in packets)
    mesh, texture, audio = [b64decode(packet['data']) for packet in packets]
    data = json.loads(mesh)
    assert texture[:4] == b'RIFF' and texture[8:12] == b'WEBP'
    assert data['version'] == 3 and len(data['sockets']) == len(data['irises']) == 4
    for (left, right, _, _), (iris_x, iris_y, upper, lower) in zip(data['sockets'], data['irises']):
        assert left < iris_x < right and upper < iris_y < lower
    assert data['vertexCount'] <= 6500 and data['indexCount'] <= 36000
    vertices = b64decode(data['positions'])
    heights = [vertex[2] for vertex in struct.iter_unpack('<9h', vertices)]
    assert max(heights) - min(heights) > 4000
    assert audio.startswith(b'ID3') and len(data['speech']) > 100


def test_identity_portrait_triangles_keep_their_orientation_during_turns():
    """The cheek and neck must stay continuous between the two authored views."""
    from base64 import b64decode
    from math import cos, radians, sin
    import numpy as np

    mesh = json.loads((ROOT / 'assets/web/identity_3d/mesh.json').read_text())
    vertices = np.frombuffer(b64decode(mesh['positions']), dtype='<i2').reshape(-1, 9) / 32767
    triangles = np.frombuffer(b64decode(mesh['indices']), dtype='<u2').reshape(-1, 3)
    x, y, depth, side_x, side_y, blink, focus, mouth, hair = vertices.T
    head = np.clip((y + .75) / .38, 0, 1)
    head = head * head * (3 - 2 * head)
    nose = (abs(x - .046) < .075) & (y < .24) & (y > -.072)
    assert nose.any() and not vertices[nose,5:].any()
    assert np.max(hair) > .7 and not hair[y > .091].any()
    for angle in (-14, -9, 0, 12, 15, 18, 25, 31):
        yaw = radians(angle)
        blend = max(0, angle) / 35
        horizontal = cos(yaw) * x + sin(yaw) * depth + blend * (side_x - (.819152*x + .573576*depth))
        rotated_depth = cos(yaw) * depth - sin(yaw) * x
        poses = ((0, 0, 0, 0, 0), (-.176, -.045, blink + .6 * focus, .032, -.020),
                 (.176, .07, blink + mouth, -.032, .020))
        for pitch, roll, expression, hair_x, hair_y in poses:
            vertical = (y + expression + blend * (side_y - y) + .53) * cos(pitch) - rotated_depth * sin(pitch) - .53
            rotated_x = (horizontal - .065) * cos(roll) - (vertical + .53) * sin(roll) + .065
            rotated_y = (horizontal - .065) * sin(roll) + (vertical + .53) * cos(roll) - .53
            points = np.column_stack((x + head * (rotated_x - x) + hair_x * hair,
                                      y + expression + head * (rotated_y - y - expression) + hair_y * hair))[triangles]
            a, b = points[:, 1] - points[:, 0], points[:, 2] - points[:, 0]
            signed_areas = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
            assert np.all(signed_areas > 0), (angle, pitch)
