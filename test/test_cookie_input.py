import json
import os
from typing import Any, cast

import pytest
from easy_ai18n import PreLocaleSelector
from parsehub.utils.helpers import SecretCookie

os.environ.setdefault("BOT_TOKEN", "123456:cookie-input-test-token")
os.environ.setdefault("API_ID", "123456")
os.environ.setdefault("API_HASH", "cookie-input-test-hash")

from plugins.admin.inputs import InputError, parse_cookies  # noqa: E402


def _t(text: str) -> str:
    return text


_T = cast(PreLocaleSelector[Any], _t)


def test_parse_netscape_export_merges_into_single_cookie_and_roundtrips_secret_cookie() -> None:
    raw = (
        "\ufeff# Netscape HTTP Cookie File\n"
        "# https://curl.haxx.se/rfc/cookie_spec.html\n"
        "# This is a generated file! Do not edit.\n"
        "\n"
        "x.com\tFALSE\t/\tFALSE\t1831578070\t__cuid\told_val\n"
        ".x.com\tTRUE\t/\tTRUE\t1831578070\t__cuid\tnew_val\n"
        ".x.com\tTRUE\t/\tTRUE\t1822367451\tdnt\t1\n"
        'x.com\tFALSE\t/\tFALSE\t1803359454\tg_state\t{"i_l":0,"i_ll":1787807452}\n'
        "#HttpOnly_.x.com\tTRUE\t/\tTRUE\t1819343536\tauth_token\tauth_synthetic_123\n"
        ".x.com\tTRUE\t/\tTRUE\t1822367536\tct0\tct0_synthetic_456\n"
        '.x.com\tTRUE\t/\tTRUE\t1828554071\tpersonalization_id\t"v1_MdkV+z4=="\n'
    )

    result = parse_cookies(_T, raw)

    assert len(result) == 1
    cookie_str = result[0]
    assert "# Netscape" not in cookie_str
    parsed = SecretCookie(cookie_str).get_value()
    assert parsed == {
        "__cuid": "new_val",
        "dnt": "1",
        "g_state": '{"i_l":0,"i_ll":1787807452}',
        "auth_token": "auth_synthetic_123",
        "ct0": "ct0_synthetic_456",
        "personalization_id": '"v1_MdkV+z4=="',
    }


def test_parse_headerless_netscape_lines() -> None:
    raw = (
        ".x.com\tTRUE\t/\tTRUE\t1819343536\tauth_token\tabc\n"
        ".x.com\tTRUE\t/\tTRUE\t1822367536.5\tct0\tdef\n"
    )

    result = parse_cookies(_T, raw)

    assert result == ["auth_token=abc; ct0=def"]


def test_parse_whitespace_delimited_netscape_fallback() -> None:
    raw = (
        "# Netscape HTTP Cookie File\n"
        ".x.com TRUE / TRUE 1822367451 dnt 1\n"
        "#HttpOnly_.x.com TRUE / TRUE 1819343536 auth_token tok_123\n"
        'x.com FALSE / FALSE 1803359454 g_state {"i_l": 0, "i_ll": 1}\n'
    )

    result = parse_cookies(_T, raw)

    assert result == ['dnt=1; auth_token=tok_123; g_state={"i_l": 0, "i_ll": 1}']


def test_parse_netscape_header_without_records_raises_error() -> None:
    raw = "# Netscape HTTP Cookie File\n# This is a generated file!\n"

    with pytest.raises(InputError, match="Netscape Cookie"):
        parse_cookies(_T, raw)


def test_parse_json_list_export() -> None:
    payload = [
        {"domain": ".x.com", "name": "auth_token", "value": "tok_json"},
        {"domain": ".x.com", "name": "ct0", "value": "ct0_json"},
        {"domain": ".x.com", "name": "", "value": "ignored"},
    ]

    result = parse_cookies(_T, json.dumps(payload, indent=2))

    assert result == ["auth_token=tok_json; ct0=ct0_json"]


def test_parse_json_cookies_wrapper_and_flat_dict() -> None:
    wrapped = json.dumps({"cookies": [{"name": "a", "value": "1"}, {"name": "b", "value": "2"}]})
    flat = json.dumps({"auth_token": "tok_flat", "ct0": "ct0_flat"})

    assert parse_cookies(_T, wrapped) == ["a=1; b=2"]
    assert parse_cookies(_T, flat) == ["auth_token=tok_flat; ct0=ct0_flat"]


def test_parse_empty_json_cookie_list_raises_error() -> None:
    with pytest.raises(InputError, match="JSON Cookie"):
        parse_cookies(_T, "[]")


def test_parse_standard_header_lines_and_strip_cookie_prefix() -> None:
    raw = (
        "Cookie: auth_token=acc1; ct0=c1\n"
        "auth_token=acc2; ct0=c2\n"
        "cookie: auth_token=acc1; ct0=c1\n"
    )

    result = parse_cookies(_T, raw)

    assert result == [
        "auth_token=acc1; ct0=c1",
        "auth_token=acc2; ct0=c2",
    ]


def test_parse_empty_input_raises_error() -> None:
    with pytest.raises(InputError, match="没有收到 Cookie"):
        parse_cookies(_T, "   \n\t  ")
