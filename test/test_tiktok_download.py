import asyncio
import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from parsehub import ParseHub
from parsehub.parsers.parser.tiktok import TikTokParser, TikTokVideoParseResult
from parsehub.types import DownloadResult, ImageParseResult, VideoParseResult, VideoRef

os.environ.setdefault("BOT_TOKEN", "123456:tiktok-test-token")
os.environ.setdefault("API_ID", "123456")
os.environ.setdefault("API_HASH", "tiktok-test-hash")

from extensions.tiktok_download import (  # noqa: E402
    ResilientTikTokParser,
    SessionTikTokVideoParseResult,
    SessionTikTokWebCrawler,
    _parse_item_with_play_addr_struct,
    enable_tiktok_download_resilience,
)
from services.parser import ParseService  # noqa: E402


def _make_html(item_struct: dict[str, Any]) -> str:
    payload = {
        "__DEFAULT_SCOPE__": {
            "webapp.video-detail": {
                "statusCode": 0,
                "itemInfo": {"itemStruct": item_struct},
            }
        }
    }
    return f'<html><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">{json.dumps(payload)}</script></html>'


def test_enable_tiktok_download_resilience_is_instance_scoped() -> None:
    custom_hub = ParseHub()
    stock_hub = ParseHub()

    enable_tiktok_download_resilience(custom_hub)

    assert ResilientTikTokParser in custom_hub.parsers
    assert TikTokParser not in custom_hub.parsers
    assert TikTokParser in stock_hub.parsers
    assert ResilientTikTokParser not in stock_hub.parsers

    service = ParseService()
    assert ResilientTikTokParser in service.parser.parsers


def test_play_addr_struct_prefers_aweme_and_keeps_mirrors_when_bitrate_info_empty() -> None:
    item = {
        "id": "7717227864935894292",
        "desc": "#4k120fps #aesthetic",
        "video": {
            "width": 1080,
            "height": 1920,
            "duration": 15,
            "playAddr": "https://v16-webapp-prime.us.tiktok.com/video/tos/a/?tk=tt_chain_token",
            "downloadAddr": "https://v16-webapp-prime.us.tiktok.com/video/tos/a/?tk=tt_chain_token",
            "PlayAddrStruct": {
                "Width": 1080,
                "Height": 1920,
                "UrlList": [
                    "https://v16-webapp-prime.us.tiktok.com/video/tos/a/?tk=tt_chain_token",
                    "https://v19-webapp-prime.us.tiktok.com/video/tos/a/?tk=tt_chain_token",
                    "https://www.tiktok.com/aweme/v1/play/?faid=1988&file_id=abc",
                ],
            },
        },
    }

    parsed = _parse_item_with_play_addr_struct(item)

    assert parsed.video is not None
    assert parsed.video.url == "https://www.tiktok.com/aweme/v1/play/?faid=1988&file_id=abc"
    assert parsed.video.backup_urls == [
        "https://v16-webapp-prime.us.tiktok.com/video/tos/a/?tk=tt_chain_token",
        "https://v19-webapp-prime.us.tiktok.com/video/tos/a/?tk=tt_chain_token",
    ]


def test_play_addr_struct_works_even_without_play_addr_or_bitrate_info() -> None:
    item = {
        "id": "7717227864935894292",
        "desc": "only struct",
        "video": {
            "duration": 12,
            "PlayAddrStruct": {
                "Width": 720,
                "Height": 1280,
                "UrlList": [
                    "https://v16-webapp-prime.tiktok.com/video/only/?tk=tt_chain_token",
                    "https://www.tiktok.com/aweme/v1/play/?file_id=only",
                ],
            },
        },
    }

    parsed = _parse_item_with_play_addr_struct(item)

    assert parsed.video is not None
    assert parsed.video.url == "https://www.tiktok.com/aweme/v1/play/?file_id=only"
    assert parsed.video.backup_urls == ["https://v16-webapp-prime.tiktok.com/video/only/?tk=tt_chain_token"]
    assert parsed.video.width == 720
    assert parsed.video.height == 1280


def test_bitrate_info_keeps_highest_quality_and_same_bitrate_backups() -> None:
    item = {
        "id": "7709329639201721620",
        "desc": "multi bitrate",
        "video": {
            "duration": 10,
            "bitrateInfo": [
                {
                    "Bitrate": 500000,
                    "PlayAddr": {
                        "Width": 540,
                        "Height": 960,
                        "UrlList": [
                            "https://v16-webapp-prime.tiktok.com/low",
                            "https://www.tiktok.com/aweme/v1/play/?q=low",
                        ],
                    },
                },
                {
                    "Bitrate": 2000000,
                    "PlayAddr": {
                        "Width": 1080,
                        "Height": 1920,
                        "UrlList": [
                            "https://v16-webapp-prime.tiktok.com/high",
                            "https://v19-webapp-prime.tiktok.com/high",
                            "https://www.tiktok.com/aweme/v1/play/?q=high",
                        ],
                    },
                },
            ],
        },
    }

    parsed = _parse_item_with_play_addr_struct(item)

    assert parsed.video is not None
    assert parsed.video.url == "https://www.tiktok.com/aweme/v1/play/?q=high"
    assert parsed.video.backup_urls == [
        "https://v16-webapp-prime.tiktok.com/high",
        "https://v19-webapp-prime.tiktok.com/high",
    ]


def test_session_crawler_captures_server_cookies_and_excludes_login_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    item = {
        "id": "7717227864935894292",
        "desc": "cookie test",
        "video": {
            "playAddr": "https://v16-webapp-prime.tiktok.com/video/1",
        },
    }
    html = _make_html(item)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=html,
            headers=[
                ("Set-Cookie", "tt_chain_token=fresh_token_123; Path=/; Domain=.tiktok.com"),
                ("Set-Cookie", "ttwid=fresh_ttwid_456; Path=/; Domain=.tiktok.com"),
            ],
        )

    transport = httpx.MockTransport(handler)
    original_async_client = httpx.AsyncClient

    def fake_async_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return original_async_client(*args, **kwargs)

    monkeypatch.setattr("parsehub.provider_api.tiktok.httpx.AsyncClient", fake_async_client)

    crawler = SessionTikTokWebCrawler(
        cookie={
            "sessionid": "super-secret-login-session",
            "sid_tt": "secret-sid",
            "tt_chain_token": "stale_token_old",
        }
    )
    parsed_item = asyncio.run(crawler.parse("https://www.tiktok.com/@demo/video/7717227864935894292"))

    assert parsed_item["id"] == "7717227864935894292"
    header = crawler.cookie_header
    assert header is not None
    assert "tt_chain_token=fresh_token_123" in header
    assert "ttwid=fresh_ttwid_456" in header
    assert "stale_token_old" not in header
    assert "sessionid" not in header
    assert "sid_tt" not in header


def test_resilient_parser_passes_cookie_header_to_video_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    item = {
        "id": "7717227864935894292",
        "desc": "download headers test",
        "video": {
            "playAddr": "https://v16-webapp-prime.tiktok.com/video/1/?tk=tt_chain_token",
            "PlayAddrStruct": {
                "Width": 1080,
                "Height": 1920,
                "UrlList": [
                    "https://v16-webapp-prime.tiktok.com/video/1/?tk=tt_chain_token",
                    "https://www.tiktok.com/aweme/v1/play/?file_id=1",
                ],
            },
        },
    }
    html = _make_html(item)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=html,
            headers=[("Set-Cookie", "tt_chain_token=dl_token_999; Path=/; Domain=.tiktok.com")],
        )

    transport = httpx.MockTransport(handler)
    original_async_client = httpx.AsyncClient

    def fake_async_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = transport
        return original_async_client(*args, **kwargs)

    monkeypatch.setattr("parsehub.provider_api.tiktok.httpx.AsyncClient", fake_async_client)

    parser = ResilientTikTokParser()
    result = asyncio.run(parser._do_parse("https://www.tiktok.com/@demo/video/7717227864935894292"))

    assert isinstance(result, SessionTikTokVideoParseResult)
    assert isinstance(result, TikTokVideoParseResult)
    assert isinstance(result.media, VideoRef)
    assert result.media.url == "https://www.tiktok.com/aweme/v1/play/?file_id=1"
    assert result.media.backup_urls == ["https://v16-webapp-prime.tiktok.com/video/1/?tk=tt_chain_token"]

    captured: dict[str, Any] = {}

    async def fake_super_download(self: VideoParseResult, **kwargs: Any) -> DownloadResult:
        captured.update(kwargs)
        return DownloadResult(media=[], output_dir=kwargs["output_dir"])

    monkeypatch.setattr(VideoParseResult, "_do_download", fake_super_download)
    asyncio.run(result._do_download(output_dir=tmp_path))

    headers = captured["headers"]
    assert headers["Referer"] == "https://www.tiktok.com/"
    assert "User-Agent" in headers
    assert "tt_chain_token=dl_token_999" in headers["Cookie"]
    assert "dl_token_999" not in repr(result)


def test_resilient_parser_keeps_image_post_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    item = {
        "id": "7695149538910293281",
        "desc": "photo carousel",
        "imagePost": {
            "images": [
                {
                    "imageURL": {"urlList": ["https://p16-sign.tiktokcdn.com/img1.jpeg"]},
                    "imageWidth": 1080,
                    "imageHeight": 1440,
                }
            ]
        },
    }
    monkeypatch.setattr(SessionTikTokWebCrawler, "parse", AsyncMock(return_value=item))

    parser = ResilientTikTokParser()
    result = asyncio.run(parser._do_parse("https://www.tiktok.com/@demo/photo/7695149538910293281"))

    assert isinstance(result, ImageParseResult)
    assert result.title == "photo carousel"
