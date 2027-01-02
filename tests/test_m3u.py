"""M3U playlist helpers: dump/parse with URL safety and injection guards."""

import pytest


def test_round_trip_keeps_names_and_urls():
    from radio_ps.utils.m3u import dump_m3u, parse_m3u

    stations = [
        {"name": "Jazz FM", "url": "https://jazz.example/stream"},
        {"name": "Radio City - Hindi", "url": "http://city.example/live?sid=1"},
    ]
    text = dump_m3u(stations)
    assert text.startswith("#EXTM3U")
    parsed = parse_m3u(text)
    assert [(s["name"], s["url"]) for s in parsed] == [
        ("Jazz FM", "https://jazz.example/stream"),
        ("Radio City - Hindi", "http://city.example/live?sid=1"),
    ]


def test_parse_drops_unsafe_schemes():
    from radio_ps.utils.m3u import parse_m3u

    text = (
        "#EXTM3U\n"
        "#EXTINF:-1,Evil\n"
        "javascript:alert(1)\n"
        "#EXTINF:-1,Good\n"
        "https://good.example/stream\n"
        "file:///etc/passwd\n"
    )
    parsed = parse_m3u(text)
    assert [s["url"] for s in parsed] == ["https://good.example/stream"]


def test_newline_in_name_cannot_create_second_entry():
    from radio_ps.utils.m3u import dump_m3u, parse_m3u

    text = dump_m3u(
        [
            {
                "name": "Bad\n#EXTINF:-1,Injected\nhttp://evil.example/x",
                "url": "http://a.example/s",
            }
        ]
    )
    parsed = parse_m3u(text)
    assert len(parsed) == 1
    assert "\n" not in parsed[0]["name"]
    assert parsed[0]["url"] == "http://a.example/s"


def test_parse_plain_url_list_without_extinf():
    from radio_ps.utils.m3u import parse_m3u

    parsed = parse_m3u("#EXTM3U\nhttps://one.example/a\nhttp://two.example/b\n")
    assert [s["url"] for s in parsed] == [
        "https://one.example/a",
        "http://two.example/b",
    ]
    assert parsed[0]["name"] == "one.example"


def test_parse_strips_controls_and_ignores_garbage():
    from radio_ps.utils.m3u import parse_m3u

    assert parse_m3u("") == []
    assert parse_m3u("not a playlist at all\n") == []
    text = "#EXTINF:-1,Bad\x1b[2JName\nhttps://ok.example/s\n"
    name = parse_m3u(text)[0]["name"]
    assert "\x1b" not in name and name.startswith("Bad") and name.endswith("Name")


def test_dump_keeps_query_string_and_handles_empty():
    from radio_ps.utils.m3u import dump_m3u, parse_m3u

    assert parse_m3u(dump_m3u([])) == []
    text = dump_m3u([{"name": "A", "url": "https://x.example/live?sid=2&a=b"}])
    assert "https://x.example/live?sid=2&a=b" in text


@pytest.mark.parametrize("scheme", ["rtsp", "rtmp", "mms"])
def test_parse_keeps_allowed_non_http_schemes(scheme):
    from radio_ps.utils.m3u import parse_m3u

    url = f"{scheme}://x.example/s"
    assert parse_m3u(f"#EXTM3U\n{url}\n")[0]["url"] == url
