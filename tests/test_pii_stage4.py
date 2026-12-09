import unittest
import unicodedata

from core_setup import sanitize_pii


class TestStage4Pii(unittest.TestCase):
    def test_phone_formats(self):
        for number in (
            "(555) 123-4567", "+1 555 123 4567", "555.123.4567", "555-123-4567",
            "+55 (11) 99999-0100", "+52 55 1234 5678", "5511999990100",
        ):
            with self.subTest(number=number):
                self.assertEqual(sanitize_pii(f"Phone: {number} | Python"), "Phone: [PHONE_REMOVED] | Python")
        untouched = "Skills: Python 3.12\nSalary: USD 120000\nSkills: Road Map and street address validation"
        self.assertEqual(sanitize_pii(untouched), untouched)

    def test_profile_links_remove_the_entire_url(self):
        for url in (
            "www.linkedin.com/in/example-profile", "linkedin.com/in/example-profile/details?ref=abc#frag",
            "github.com/example-profile/project?tab=readme", "gitlab.com/example.profile",
            "https://www.linkedin.com/in/example-profile/", "https://gitlab.com/example.profile",
            "https://gitlab.com/example.profile?contact=synthetic@example.invalid&ref=local-only",
        ):
            with self.subTest(url=url):
                self.assertEqual(sanitize_pii(f"<{url}>"), "<[PROFILE_URL_REMOVED]>")
        untouched = "example.invalid/github.com/example-profile | notgithub.com/example-profile"
        self.assertEqual(sanitize_pii(untouched), untouched)

    def test_name_can_contain_a_word_used_in_job_titles(self):
        marker = "[CANDIDATE_NAME_REMOVED]"
        self.assertEqual(sanitize_pii("Élodie Staff\nELODIE STAFF"), f"{marker}\n{marker}")

    def test_late_name_keeps_sidebar_skills_in_each_language(self):
        for headers in (
            ("Contact", "Top Skills", "Languages", "Certifications", "Summary", "Experience", "Education"),
            ("Contato", "Principais competências", "Idiomas", "Certificações", "Resumo", "Experiência",
             "Formação acadêmica"),
            ("Contacto", "Aptitudes principales", "Idiomas", "Certificaciones", "Extracto", "Experiencia", "Educación"),
        ):
            with self.subTest(headers=headers):
                sidebar = "\n".join((*headers, "Technical Support", "Project Management", "Python", "SQL"))
                self.assertEqual(
                    sanitize_pii(sidebar + "\nÉlodie Nébula\nSite Reliability Engineer"),
                    sidebar + "\n[CANDIDATE_NAME_REMOVED]\nSite Reliability Engineer",
                )

    def test_name_uses_unicode_word_boundaries_and_original_text_spans(self):
        decomposed = unicodedata.normalize("NFD", "Nébula")
        raw = f"Élodie Nébula\nELODIE NEBULA / éLoDie / {decomposed}.\nNebulas elodiex Café"
        redacted = "[CANDIDATE_NAME_REMOVED]"
        self.assertEqual(sanitize_pii(raw), f"{redacted}\n{redacted} / {redacted} / {redacted}.\nNebulas elodiex Café")

    def test_hyphenated_names_and_short_particles(self):
        redacted = "[CANDIDATE_NAME_REMOVED]"
        self.assertEqual(
            sanitize_pii("Ána-María de Lúz\nANA-MARIA DE LUZ\nMaria; de; luz; Anastasia"),
            f"{redacted}\n{redacted}\n{redacted}; de; {redacted}; Anastasia",
        )

    def test_brazilian_identifiers(self):
        for raw, expected in (
            ("CPF 123.456.789-00", "CPF [CPF_REMOVED]"),
            ("CNPJ 12.345.678/0001-00", "CNPJ [CNPJ_REMOVED]"),
            ("12.345.678/0001-00", "[CNPJ_REMOVED]"),
            ("CNPJ: 12345678000100", "CNPJ: [CNPJ_REMOVED]"),
            ("RG: 12.345.678-X", "RG: [RG_REMOVED]"),
            ("RG 123456789", "RG [RG_REMOVED]"),
            ("CEP: 12345678", "CEP: [ZIP_REMOVED]"),
            ("Rua das Nuvens 42, 12345-678", "[ADDRESS_REMOVED], [ZIP_REMOVED]"),
            ("Rua das Nuvens 42\n12345678", "[ADDRESS_REMOVED]\n[ZIP_REMOVED]"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(sanitize_pii(raw), expected)
        raw = "Salário: R$ 12345678; Faixa: 12345-678\nSalary: USD 12345678"
        self.assertEqual(sanitize_pii(raw), raw)

    def test_labelled_birth_dates_only(self):
        for label, date in (
            ("DOB", "01/02/1990"), ("Nascimento", "1990-02-01"),
            ("Data de nascimento", "01 de fevereiro de 1990"),
            ("Fecha de nacimiento", "01 de febrero de 1990"),
            ("Date of birth", "February 1, 1990"),
        ):
            with self.subTest(label=label):
                self.assertEqual(sanitize_pii(f"{label}: {date}"), f"{label}: [DOB_REMOVED]")
        self.assertEqual(sanitize_pii("Experience: 01/02/1990"), "Experience: 01/02/1990")

    def test_mexican_identifiers(self):
        for raw, expected in (
            ("CURP: NUBE900101HMCRRN01", "CURP: [CURP_REMOVED]"),
            ("nube900101mmcrrn01", "[CURP_REMOVED]"),
            ("RFC: NUBE900101AB1", "RFC: [RFC_REMOVED]"),
            ("RFC NUB900101AB1", "RFC [RFC_REMOVED]"),
            ("NUBE900101AB1", "[RFC_REMOVED]"),
            ("C.P. 12345", "C.P. [ZIP_REMOVED]"),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(sanitize_pii(raw), expected)
        self.assertEqual(sanitize_pii("Skills: RFC 9110"), "Skills: RFC 9110")

    def test_multilingual_addresses_stop_at_field_separators(self):
        for address in (
            "Calle Nube 42", "Avenida Nube 42", "Av. Nube 42", "Col. Nube", "Colonia Nube", "Número 42", "Piso 2",
            "Travessa das Nuvens 42", "Street of Clouds 42",
        ):
            with self.subTest(address=address):
                self.assertEqual(sanitize_pii(f"{address} | Python"), "[ADDRESS_REMOVED] | Python")

    def test_sanitized_output_is_stable(self):
        raw = "Élodie Nébula\nEmail: synthetic@example.invalid | linkedin.com/in/example-profile"
        sanitized = sanitize_pii(raw)
        self.assertEqual(sanitize_pii(sanitized), sanitized)
        self.assertIn("[EMAIL_REMOVED]", sanitized)
