from __future__ import annotations

import pytest

import i18n
from i18n import LANG_NAMES, STRINGS, get_lang, set_lang, t


@pytest.fixture(autouse=True)
def _reset_language():
    set_lang("ja")
    yield
    set_lang("ja")


def test_both_languages_have_exactly_the_same_keys():
    assert set(STRINGS["en"]) == set(STRINGS["ja"])


def test_language_names():
    assert LANG_NAMES == {"ja": "日本語", "en": "English"}


def test_every_key_formats_without_raising():
    for lang in STRINGS:
        set_lang(lang)
        for key in STRINGS[lang]:
            assert isinstance(t(key), str)


def test_missing_key_falls_back_to_the_key():
    assert t("no_such_key") == "no_such_key"


def test_english_fallback_for_a_key_missing_in_japanese(monkeypatch):
    monkeypatch.setitem(STRINGS["en"], "only_english", "Hello")
    set_lang("ja")
    assert t("only_english") == "Hello"


def test_placeholders_are_filled():
    set_lang("en")
    assert t("logged_in_as", user="taro") == "Logged in as: taro"


def test_unknown_placeholder_is_left_visible():
    set_lang("en")
    assert "{unknown}" in t("logged_in_as", unknown="x") or "{" in t("logged_in_as")


def test_glossary_applies_to_japanese_only(monkeypatch):
    monkeypatch.setenv("COMPANY_NAME", "Acme")
    set_lang("ja")
    assert "Acmeテンプレート" in t("template_upload")
    assert "医療機関契約書" in t("tpa_upload")
    assert "プレイブック" in t("head_playbook")
    set_lang("en")
    assert "医療機関契約書" not in t("tpa_upload")


def test_language_switch_changes_output():
    set_lang("en")
    english = t("head_compare")
    set_lang("ja")
    assert t("head_compare") != english


def test_get_lang_defaults_to_japanese():
    assert get_lang() == "ja"


def test_set_lang_rejects_unknown():
    with pytest.raises(ValueError):
        set_lang("fr")


def test_glossary_is_built_from_company_name(monkeypatch):
    monkeypatch.setenv("COMPANY_NAME", "Example Co")
    assert i18n.glossary()["TEMPLATE"] == "Example Coテンプレート"
