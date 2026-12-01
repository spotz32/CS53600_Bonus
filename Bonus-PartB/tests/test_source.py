from gesture_app.source import MjpegSource


class FakeResponse:
    def iter_content(self, chunk_size):
        del chunk_size
        yield b"headers\r\n\xff\xd8abc"
        yield b"def\xff\xd9\r\n--frame\r\n\xff\xd8two\xff\xd9"


def test_mjpeg_parser_keeps_only_latest_complete_jpeg():
    source = MjpegSource("http://example.invalid/stream", lambda _: None)
    source._consume(FakeResponse())
    generation, frame = source.latest_after(-1)
    assert generation == 2
    assert frame is not None
    assert frame.jpeg == b"\xff\xd8two\xff\xd9"

