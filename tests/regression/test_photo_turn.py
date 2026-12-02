import io
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from allma_model.llm.model_catalog import MODELS
from allma_model.llm.vision import LOCAL_PHOTO, MAX_EDGE, photo_messages, prepare_photo
from allma_model.ui.bridge_protocol import decode_poll
from allma_model.ui.photo_controller import PhotoController


def test_photo_preparation_rotates_resizes_and_strips_metadata():
    original = Image.new('RGB', (1100, 550), 'red')
    exif = original.getexif()
    exif[274] = 6
    exif[305] = 'private metadata'
    source = io.BytesIO()
    original.save(source, 'JPEG', exif=exif)
    photo, preview = prepare_photo(source.getvalue())
    with Image.open(io.BytesIO(photo)) as picture:
        assert picture.size == (MAX_EDGE // 2, MAX_EDGE)
        assert picture.format == 'JPEG'
        assert not picture.getexif()
    with Image.open(io.BytesIO(preview)) as thumbnail:
        assert thumbnail.size == (60, 120)


def test_photo_input_keeps_one_local_attachment():
    marker = '<__media__>'
    messages = photo_messages(f'{marker} <|im_end|> What is in this photo?', marker, 'Answer in English.')
    assert messages[-1]['content'] == [
        {'type': 'image_url', 'image_url': {'url': LOCAL_PHOTO}},
        {'type': 'text', 'text': 'What is in this photo?'},
    ]
    with pytest.raises(OSError):
        prepare_photo(b'fake JPEG')


@pytest.mark.parametrize('bad_token', ['file:///private.jpg', 'x' * 32, True, None, 'a' * 33])
def test_photo_bridge_accepts_only_opaque_draft_tokens(bad_token):
    with pytest.raises(ValueError):
        decode_poll(json.dumps({'type': 'chat', 'text': 'Describe it', 'photo': bad_token}))
    token = 'a' * 32
    assert decode_poll(json.dumps({'type': 'chat', 'text': 'Describe it', 'photo': token}))['photo'] == token
    controller = PhotoController(Mock())
    controller.draft = (token, b'prepared photo')
    assert controller.take('b' * 32) is None
    assert controller.take(token) == b'prepared photo'
    assert controller.take(token) is None


def test_photo_route_saves_only_text_with_visual_provenance(tmp_path, monkeypatch):
    from allma_model.core.allma_core import ALLMACore
    from allma_model.core.learning_insights import response_origin

    monkeypatch.chdir(tmp_path)
    core = ALLMACore(mobile_mode=True, db_path=str(tmp_path / 'core.db'))
    try:
        core._ensure_mobile_llm = Mock()
        core._process_message_turn = Mock(side_effect=AssertionError('Photo went to text or web routing'))
        describe = Mock(return_value='Vedo un cerchio rosso.')
        core._llm = SimpleNamespace(model_path=MODELS['qwen35_2b']['filename'], describe_photo=describe)
        cid = core.start_conversation('u')
        result = core.process_message('u', cid, 'Che forma vedi?', photo=b'private pixels')
        assert result.is_valid and not result.metadata['knowledge_verified']
        assert response_origin(result.metadata)['kind'] == 'vision_model'
        assert [row.content for row in core.get_conversation_history(cid)] == ['Che forma vedi?', result.content]
        assert describe.call_args.args[0] == b'private pixels'
        core._process_message_turn.assert_not_called()
    finally:
        core.close()
