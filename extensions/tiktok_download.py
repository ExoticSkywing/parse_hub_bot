"""Instance-local TikTok download resilience: PlayAddrStruct fallback + session download cookies."""

from pathlib import Path
from typing import Any

import httpx
from parsehub import ParseHub, ProgressCallback
from parsehub.parsers.parser.tiktok import (
    TikTokApiResult,
    TikTokMediaType,
    TikTokParser,
    TikTokVideoParseResult,
    as_int,
    media_urls,
    pick_cover,
)
from parsehub.provider_api.tiktok import TikTokWebCrawler
from parsehub.types import (
    ContentUnavailableError,
    DownloadResult,
    ImageParseResult,
    ParseError,
    VideoParseResult,
    VideoRef,
)
from parsehub.utils.helpers import UA


def _order_video_urls(urls: list[str]) -> list[str]:
    """Prefer cookie-free aweme URLs while keeping remaining mirrors as fallbacks."""
    unique = [u for u in dict.fromkeys(urls) if u]
    aweme_urls = [u for u in unique if "aweme" in u]
    other_urls = [u for u in unique if "aweme" not in u]
    return [*aweme_urls, *other_urls]


def _collect_video_urls(video_data: dict[str, Any], primary_url: str | None) -> list[str]:
    """Collect candidate download URLs for the selected video stream without mixing qualities."""
    bit_rates = video_data.get("bit_rate") or video_data.get("bitrateInfo") or []
    if bit_rates and primary_url:
        for bit_rate in bit_rates:
            play_addr = bit_rate.get("play_addr") or bit_rate.get("PlayAddr") or {}
            urls = media_urls(play_addr)
            if primary_url in urls:
                return _order_video_urls([primary_url, *urls])
        return [primary_url]

    fallback_urls: list[str] = []
    for key in ("PlayAddrStruct", "play_addr_struct", "play_addr", "playAddr", "download_addr", "downloadAddr"):
        fallback_urls.extend(media_urls(video_data.get(key)))
    if primary_url:
        fallback_urls.append(primary_url)
    return _order_video_urls(fallback_urls)


def _enrich_video_ref(video_data: dict[str, Any], video: VideoRef) -> VideoRef:
    """Attach PlayAddrStruct / mirror URLs onto VideoRef, preferring aweme URLs first."""
    ordered = _order_video_urls([*_collect_video_urls(video_data, video.url), *video.backup_urls])
    if not ordered:
        return video

    play_struct = video_data.get("PlayAddrStruct") or video_data.get("play_addr_struct")
    struct_dict = play_struct if isinstance(play_struct, dict) else {}
    width = video.width or as_int(struct_dict.get("Width") or struct_dict.get("width") or video_data.get("width"))
    height = video.height or as_int(struct_dict.get("Height") or struct_dict.get("height") or video_data.get("height"))

    return VideoRef(
        url=ordered[0],
        ext=video.ext,
        thumb_url=video.thumb_url or pick_cover(video_data),
        width=width,
        height=height,
        duration=video.duration,
        backup_urls=ordered[1:],
    )


def _parse_item_with_play_addr_struct(response: dict[str, Any]) -> TikTokApiResult:
    """Parse TikTok item JSON, adding PlayAddrStruct fallback when bitrateInfo is absent."""
    try:
        result = TikTokApiResult.parse(response)
    except ContentUnavailableError:
        video_data = response.get("video")
        if not isinstance(video_data, dict):
            raise
        ordered = _collect_video_urls(video_data, None)
        if not ordered:
            raise
        play_struct = video_data.get("PlayAddrStruct") or video_data.get("play_addr_struct")
        struct_dict = play_struct if isinstance(play_struct, dict) else {}
        return TikTokApiResult(
            type=TikTokMediaType.VIDEO,
            desc=str(response.get("desc") or ""),
            video=VideoRef(
                url=ordered[0],
                thumb_url=pick_cover(video_data),
                width=as_int(struct_dict.get("Width") or struct_dict.get("width") or video_data.get("width")),
                height=as_int(struct_dict.get("Height") or struct_dict.get("height") or video_data.get("height")),
                duration=as_int(video_data.get("duration")),
                backup_urls=ordered[1:],
            ),
        )

    if result.type == TikTokMediaType.VIDEO and result.video is not None:
        video_data = response.get("video")
        if isinstance(video_data, dict):
            result.video = _enrich_video_ref(video_data, result.video)
    return result


class _CookieCapturingClient:
    """Async context wrapper that records server-issued session cookies on exit."""

    def __init__(self, client: httpx.AsyncClient, sink: dict[str, str]) -> None:
        self._client = client
        self._sink = sink

    async def __aenter__(self) -> httpx.AsyncClient:
        return await self._client.__aenter__()

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        try:
            for cookie in self._client.cookies.jar:
                if cookie.domain and cookie.name and cookie.value is not None:
                    self._sink[cookie.name] = cookie.value
        finally:
            await self._client.__aexit__(exc_type, exc_val, exc_tb)


class SessionTikTokWebCrawler(TikTokWebCrawler):
    """TikTokWebCrawler that preserves server-issued download cookies (e.g. tt_chain_token)."""

    def __init__(
        self,
        cookie: dict[str, Any] | None = None,
        proxy: str | None = None,
        user_agent: str | None = None,
        max_retries: int = 3,
        timeout: int = 15,
    ) -> None:
        super().__init__(
            cookie=cookie,
            proxy=proxy,
            user_agent=user_agent,
            max_retries=max_retries,
            timeout=timeout,
        )
        self.download_cookies: dict[str, str] = {}
        raw_token = (cookie or {}).get("tt_chain_token")
        self._initial_tt_chain_token: str | None = str(raw_token) if raw_token else None

    def _client(self) -> Any:
        return _CookieCapturingClient(super()._client(), self.download_cookies)

    @property
    def cookie_header(self) -> str | None:
        cookies = dict(self.download_cookies)
        if "tt_chain_token" not in cookies and self._initial_tt_chain_token:
            cookies["tt_chain_token"] = self._initial_tt_chain_token
        if not cookies:
            return None
        return "; ".join(f"{name}={value}" for name, value in cookies.items())


class SessionTikTokVideoParseResult(TikTokVideoParseResult):
    """TikTok video parse result that forwards captured session cookies to CDN downloads."""

    def __init__(
        self,
        title: str = "",
        video: str | VideoRef | None = None,
        content: str = "",
        *,
        cookie_header: str | None = None,
    ) -> None:
        super().__init__(title=title, video=video, content=content)
        self._cookie_header = cookie_header

    async def _do_download(
        self,
        *,
        output_dir: Path,
        callback: ProgressCallback | None = None,
        callback_args: tuple[Any, ...] = (),
        callback_kwargs: dict[str, Any] | None = None,
        proxy: str | None = None,
        headers: dict[str, Any] | None = None,
        connections: int = 4,
        concurrency: int = 4,
    ) -> DownloadResult:
        merged_headers: dict[str, Any] = dict(headers or {})
        merged_headers.setdefault("Referer", "https://www.tiktok.com/")
        merged_headers.setdefault("User-Agent", UA)
        if self._cookie_header:
            merged_headers.setdefault("Cookie", self._cookie_header)
        return await VideoParseResult._do_download(
            self,
            output_dir=output_dir,
            callback=callback,
            callback_args=callback_args,
            callback_kwargs=callback_kwargs,
            proxy=proxy,
            headers=merged_headers,
            connections=connections,
            concurrency=concurrency,
        )


class ResilientTikTokParser(TikTokParser, register=False):  # type: ignore[call-arg]
    """Instance-local TikTok parser with PlayAddrStruct fallback and session download cookies."""

    async def _do_parse(self, raw_url: str) -> VideoParseResult | ImageParseResult:
        crawler = SessionTikTokWebCrawler(proxy=self.proxy, cookie=self.cookie.get_value())
        try:
            response = await crawler.parse(raw_url)
            result = _parse_item_with_play_addr_struct(response)
        except ParseError:
            raise
        except Exception as e:
            raise ParseError(str(e)) from e

        match result.type:
            case TikTokMediaType.VIDEO:
                if result.video is None:
                    raise ContentUnavailableError("未获取到视频")
                return SessionTikTokVideoParseResult(
                    title=result.desc,
                    video=result.video,
                    cookie_header=crawler.cookie_header,
                )
            case TikTokMediaType.IMAGE:
                return self._build_image_result(result)
            case _:
                raise ParseError(f"不支持的 TikTok 媒体类型: {result.type}")


def enable_tiktok_download_resilience(parser: ParseHub) -> None:
    """Replace only this instance's stock TikTok parser, without global registration."""
    parser.parsers = [
        ResilientTikTokParser if registered is TikTokParser else registered
        for registered in parser.parsers
    ]
