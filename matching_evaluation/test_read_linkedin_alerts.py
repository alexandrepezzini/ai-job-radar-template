import unittest
from email.message import EmailMessage
from unittest.mock import patch

import read_linkedin_alerts as reader


def message(html: str) -> bytes:
    mail = EmailMessage()
    mail['Subject'] = 'Synthetic private subject'
    mail.set_content('https://www.linkedin.com/jobs/view/900')
    mail.add_alternative(html, subtype='html')
    mail.add_attachment('<a href="https://linkedin.com/jobs/view/901">Attachment</a>', subtype='html')
    return mail.as_bytes()


class LinkedInAlertReaderTests(unittest.TestCase):
    def test_extracts_only_direct_job_anchors_and_strips_tracking(self):
        data = message('''
            <img src="https://example.test/pixel">
            <a href="https://www.linkedin.com/jobs/view/cloud-support-123/?tracking=x">Cloud &amp; Support</a>
            <a href="https://linkedin.com/jobs/view/123#fragment">Duplicate</a>
            <a href="https://linkedin.com/jobs/view/456">View job</a>
            <a href="https://linkedin.com.evil.test/jobs/view/777">Lookalike</a>
            <a href="https://linkedin.com/redirect?url=https://linkedin.com/jobs/view/888">Redirect</a>
            <div hidden><a href="https://linkedin.com/jobs/view/999">Hidden</a></div>
        ''')
        self.assertEqual(reader.parse_eml(data), [
            {'id': '123', 'title': 'Cloud & Support', 'url': 'https://www.linkedin.com/jobs/view/123'},
            {'id': '456', 'title': None, 'url': 'https://www.linkedin.com/jobs/view/456'},
        ])

    def test_email_job_paths_are_normalized_without_following_links(self) -> None:
        data = message('''
            <a href="https://www.linkedin.com/comm/jobs/view/123?trk=fixture">Support Engineer</a>
            <a href="https://www.linkedin.com/jobs/view/123">Duplicate</a>
            <a href="https://linkedin.com/comm/jobs/view/456?foo=bar#details">Platform Engineer</a>
            <a href="https://linkedin.com.evil.test/comm/jobs/view/777">Lookalike</a>
            <a href="https://linkedin.com/comm/redirect?url=https://linkedin.com/comm/jobs/view/888">Redirect</a>
        ''')
        self.assertEqual(reader.parse_eml(data), [
            {'id': '123', 'title': 'Support Engineer', 'url': 'https://www.linkedin.com/jobs/view/123'},
            {'id': '456', 'title': 'Platform Engineer', 'url': 'https://www.linkedin.com/jobs/view/456'},
        ])

    def test_deduplicates_across_messages_and_fills_missing_title(self):
        link = 'https://www.linkedin.com/jobs/view/123'
        with patch.object(reader, '_read_eml', side_effect=[
            message(f'<a href="{link}">Ver vaga</a>'),
            message(f'<a href="{link}">Solutions Support Engineer</a>'),
        ]):
            records = reader.read_linkedin_alerts(['a.eml', 'b.eml'])
        self.assertEqual(records, [{'id': '123', 'title': 'Solutions Support Engineer', 'url': link}])

    def test_rejects_url_inputs_and_oversized_messages(self):
        with self.assertRaisesRegex(ValueError, 'local .eml'):
            reader.read_linkedin_alerts(['https://example.test/file.eml'])
        with patch.object(reader, 'MAX_EML_BYTES', 8), self.assertRaisesRegex(ValueError, 'limit'):
            reader.parse_eml(b'x' * 9)
