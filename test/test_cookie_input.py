import base64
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


def _b64(text: str, *, urlsafe: bool = False, strip_padding: bool = False) -> str:
    raw = text.encode("utf-8")
    encoded = (base64.urlsafe_b64encode(raw) if urlsafe else base64.b64encode(raw)).decode("ascii")
    return encoded.rstrip("=") if strip_padding else encoded


def test_parse_colon_account_bundle_with_base64_json_cookies() -> None:
    cookie_json = json.dumps(
        [
            {"name": "guest_id", "value": "v1%3A10001", "domain": ".twitter.com", "path": "/"},
            {"name": "g_state", "value": '{"i_l":0,"i_ll":1797939356070}', "domain": ".twitter.com", "path": "/"},
            {"name": "twid", "value": "u%3D123456789", "domain": ".twitter.com", "path": "/"},
            {"name": "auth_token", "value": "synthetic_auth_40hex", "domain": ".twitter.com", "path": "/"},
            {"name": "ct0", "value": "synthetic_ct0_token", "domain": ".twitter.com", "path": "/"},
        ]
    )
    bundle = f"M.C511_BL2.0.U.MsaArtifacts.-synthetic*Token!ABC:11111111-2222-3333-4444-555555555555:synthetic_auth_40hex:{_b64(cookie_json)}"

    result = parse_cookies(_T, bundle)

    assert len(result) == 1
    assert "MsaArtifacts" not in result[0]
    assert "11111111-2222" not in result[0]
    parsed = SecretCookie(result[0]).get_value()
    assert parsed == {
        "guest_id": "v1%3A10001",
        "g_state": '{"i_l":0,"i_ll":1797939356070}',
        "twid": "u%3D123456789",
        "auth_token": "synthetic_auth_40hex",
        "ct0": "synthetic_ct0_token",
    }


def test_parse_standalone_and_batch_base64_bundles() -> None:
    acc1_b64 = _b64(json.dumps([{"name": "auth_token", "value": "a1"}, {"name": "ct0", "value": "c1"}]))
    acc2_b64 = _b64(
        json.dumps({"auth_token": "a2", "ct0": "c2"}),
        urlsafe=True,
        strip_padding=True,
    )
    acc3_netscape_b64 = _b64("# Netscape HTTP Cookie File\n.x.com\tTRUE\t/\tTRUE\t1819343536\tauth_token\ta3\n.x.com\tTRUE\t/\tTRUE\t1819343536\tct0\tc3\n")
    acc4_raw_json = json.dumps([{"name": "auth_token", "value": "a4"}, {"name": "ct0", "value": "c4"}])

    raw = "\n".join(
        [
            f"user1:pass1:2fa1:{acc1_b64}",
            f"user2----pass2----{acc2_b64}",
            acc3_netscape_b64,
            f"user4----pass4----{acc4_raw_json}",
        ]
    )

    result = parse_cookies(_T, raw)

    assert result == [
        "auth_token=a1; ct0=c1",
        "auth_token=a2; ct0=c2",
        "auth_token=a3; ct0=c3",
        "auth_token=a4; ct0=c4",
    ]


def test_parse_header_with_colons_is_not_corrupted() -> None:
    raw = 'g_state={"i_l":0,"i_ll":123}; auth_token=tok1; ct0=ct01'

    assert parse_cookies(_T, raw) == [raw]


def test_parse_empty_base64_json_bundle_raises_error() -> None:
    empty_b64 = _b64("[]")
    with pytest.raises(InputError, match="JSON Cookie"):
        parse_cookies(_T, f"user:pass:{empty_b64}")


def test_parse_colon_bundle_with_partial_cookie_and_base64_header_cookie() -> None:
    full_header = (
        'guest_id_marketing=v1%3A100; __cuid=dup-old; dnt=1; twid=u%3D999; '
        'auth_token=synthetic_auth_99; ct0=synthetic_ct0_99; __cuid=dup-new; '
        'g_state={"i_l":1,"i_ll":1797601212281}; lang=en'
    )
    bundle = f"demo_user:Demo@123:JBSWY3DPEHPK3PXP:auth_token=synthetic_auth_99; lang=en;:{_b64(full_header)}"

    result = parse_cookies(_T, bundle)

    assert len(result) == 1
    assert "demo_user" not in result[0]
    assert "Demo@123" not in result[0]
    assert "JBSWY3DPEHPK3PXP" not in result[0]
    parsed = SecretCookie(result[0]).get_value()
    assert parsed == {
        "guest_id_marketing": "v1%3A100",
        "__cuid": "dup-new",
        "dnt": "1",
        "twid": "u%3D999",
        "auth_token": "synthetic_auth_99",
        "ct0": "synthetic_ct0_99",
        "g_state": '{"i_l":1,"i_ll":1797601212281}',
        "lang": "en",
    }


def test_parse_bundle_with_raw_header_cookie_segment() -> None:
    bundle = "demo_user:Demo@123:JBSWY3DPEHPK3PXP:auth_token=tok_raw; ct0=ct0_raw; lang=en;"

    assert parse_cookies(_T, bundle) == ["auth_token=tok_raw; ct0=ct0_raw; lang=en"]


