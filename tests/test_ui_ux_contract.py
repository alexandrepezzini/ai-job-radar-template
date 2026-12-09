"""Offline structural checks for the wizard's server-rendered HTML."""

import re
import unittest
from html.parser import HTMLParser
from types import SimpleNamespace
from unittest.mock import Mock, patch

import web_setup

FIXTURE_NONCE = "fixture-csp-nonce"
FIXTURE_HTML = """
<label for="job">Job title</label>
<input id="job" aria-describedby="hint extra" data-onclick="metadata only">
<p id="hint">Provide a title.</p><p id="extra">Optional context.</p>
<script nonce="fixture-csp-nonce">const text = '<input id="job" onclick="ignored()">';</script>
"""


LABELABLE_TAGS = frozenset({"button", "input", "meter", "output", "progress", "select", "textarea"})
ARIA_SINGLE_ID = frozenset({"aria-activedescendant"})
ARIA_ID_LIST = frozenset({
    "aria-controls", "aria-describedby", "aria-details", "aria-errormessage",
    "aria-flowto", "aria-labelledby", "aria-owns",
})
HTML_WHITESPACE = re.compile(r"[\t\n\f\r ]+")


class _StartTags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.elements: list[tuple[str, list[tuple[str, str | None]], int]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.elements.append((tag, attrs, self.getpos()[0]))


class WizardUIContractTests(unittest.TestCase):
    def assert_dom_contract(self, markup: str, expected_nonce: str) -> None:
        parser = _StartTags()
        parser.feed(markup)
        parser.close()
        elements_by_id: dict[str, tuple[str, dict[str, str | None]]] = {}
        references: list[tuple[str, str, str]] = []
        script_count = 0
        for tag, pairs, line in parser.elements:
            attrs = dict(pairs)
            context = f"<{tag}> on line {line}"
            self.assertEqual(len(attrs), len(pairs), f"duplicate attribute on {context}")
            if "id" in attrs:
                element_id = attrs["id"] or ""
                self.assertTrue(element_id and not HTML_WHITESPACE.search(element_id), f"invalid id on {context}")
                self.assertNotIn(element_id, elements_by_id, f"duplicate id {element_id!r} on {context}")
                elements_by_id[element_id] = (tag, attrs)
            if tag == "script":
                script_count += 1
                self.assertEqual(attrs.get("nonce"), expected_nonce, f"script must carry the render nonce on {context}")
            for name, value in attrs.items():
                self.assertFalse(name.startswith("on"), f"inline event handler {name} on {context}")
                if tag == "label" and name == "for":
                    # HTML label[for] is one exact ID, not a whitespace-separated list.
                    references.append(("label", value or "", context))
                elif name in ARIA_SINGLE_ID or name in ARIA_ID_LIST:
                    ids = [part for part in HTML_WHITESPACE.split(value or "") if part]
                    self.assertTrue(ids, f"{name} has no target on {context}")
                    if name in ARIA_SINGLE_ID:
                        self.assertEqual(len(ids), 1, f"{name} must have one target on {context}")
                    references.extend((name, target, context) for target in ids)
        self.assertGreater(script_count, 0, "expected a wizard script")
        for name, target, context in references:
            self.assertIn(target, elements_by_id, f"{name} targets missing id {target!r} from {context}")
            if name == "label":
                tag, attrs = elements_by_id[target]
                hidden_input = tag == "input" and (attrs.get("type") or "").lower() == "hidden"
                self.assertTrue(
                    tag in LABELABLE_TAGS and not hidden_input,
                    f"label targets non-labelable element {target!r} from {context}",
                )

    def test_contract_accepts_valid_markup(self) -> None:
        self.assert_dom_contract(FIXTURE_HTML, FIXTURE_NONCE)

    def test_contract_rejects_individual_dom_mutations(self) -> None:
        mutations = (
            ('id="extra"', 'id="hint"', "duplicate id"),
            ('for="job"', 'for="missing"', "label targets missing id"),
            ('for="job"', 'for="hint"', "label targets non-labelable"),
            ('aria-describedby="hint extra"', 'aria-describedby="hint missing"', "aria-describedby targets missing"),
            ('data-onclick="metadata only"', 'onClick="fixture()"', "inline event handler onclick"),
            (' nonce="fixture-csp-nonce"', "", "script must carry the render nonce"),
            ('nonce="fixture-csp-nonce"', 'nonce="different-nonce"', "script must carry the render nonce"),
        )
        for original, replacement, diagnostic in mutations:
            with self.subTest(diagnostic=diagnostic, replacement=replacement):
                self.assertIn(original, FIXTURE_HTML)
                with self.assertRaisesRegex(AssertionError, diagnostic):
                    self.assert_dom_contract(FIXTURE_HTML.replace(original, replacement, 1), FIXTURE_NONCE)

    def test_rendered_wizard_meets_contract_in_each_locale(self) -> None:
        locales = {"en-US": "en", "pt-BR": "pt-BR", "es-MX": "es-MX"}
        region = 'Fixture <Region> & "Remote"'
        for locale, language in locales.items():
            for has_resume in (False, True):
                with self.subTest(locale=locale, has_resume=has_resume):
                    profile: dict[str, object] = {
                        "language": locale,
                        "notification_channel": "email",
                        "target_titles": ["Fixture Support Engineer"],
                        "target_region": region,
                    } if has_resume else {}
                    # Replace only the renderer's os binding, not the shared os.path module.
                    fixture_exists = Mock(return_value=has_resume)
                    render_os = SimpleNamespace(path=SimpleNamespace(exists=fixture_exists))
                    with (
                        patch.object(web_setup, "_read_saved_profile", return_value=profile),
                        patch.object(web_setup, "os", render_os),
                    ):
                        markup = web_setup.render_html("fixture-setup-token", FIXTURE_NONCE, locale)
                    fixture_exists.assert_called_once_with("sanitized_resume.md")
                    self.assertIn(f'<html lang="{language}">', markup)
                    self.assert_dom_contract(markup, FIXTURE_NONCE)
                    parser = _StartTags()
                    parser.feed(markup)
                    attributes_by_id = {dict(attrs).get("id"): dict(attrs) for _, attrs, _ in parser.elements}
                    for element_id in (
                        "role-search-partial", "btn-role-select-all", "btn-role-add", "gemini-key-carried",
                    ):
                        self.assertIn("hidden", attributes_by_id[element_id], element_id)
