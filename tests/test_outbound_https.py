import io
import json
import socket
import ssl
import unittest
from unittest.mock import patch

import job_monitor as monitor
import outbound_https as outbound
from core_setup import is_safe_public_host


def endpoint(address):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sockaddr = (address, 443, 0, 0) if family == socket.AF_INET6 else (address, 443)
    return family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr


def wire(status="200 OK", headers=b"", body=b""):
    return io.BytesIO(f"HTTP/1.1 {status}\r\n".encode() + b"Connection: close\r\n" + headers + b"\r\n" + body)


class TestDirectHTTPS(unittest.TestCase):
    def setUp(self):
        self.dns = self.enterContext(patch.object(outbound.socket, "getaddrinfo", return_value=[endpoint("8.8.8.8")]))
        self.socket = self.enterContext(patch.object(outbound.socket, "socket"))
        self.tls = self.enterContext(patch.object(ssl.SSLContext, "wrap_socket"))
        self.stream = self.tls.return_value
        self.client = outbound.DirectHTTPSClient()

    def test_pins_only_validated_socket_and_preserves_tls_name(self):
        self.enterContext(patch.dict("os.environ", {"HTTPS_PROXY": "http://proxy.example.test:8080"}))
        self.stream.makefile.return_value = wire(headers=b"Content-Type: application/json\r\n", body=b'{"jobs": []}')
        response = self.client.get("https://CARS.example.test:443/jobs?a=b#anchor")
        self.dns.assert_called_once_with("cars.example.test", 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        self.socket.return_value.connect.assert_called_once_with(("8.8.8.8", 443))
        self.tls.assert_called_once_with(self.socket.return_value, server_hostname="cars.example.test")
        self.assertTrue(self.client._context.check_hostname)
        self.assertEqual(self.client._context.verify_mode, ssl.CERT_REQUIRED)
        sent = self.stream.sendall.call_args.args[0]
        self.assertTrue(sent.startswith(b"GET /jobs?a=b HTTP/1.1\r\n"))
        self.assertIn(b"Host: cars.example.test\r\n", sent)
        self.assertEqual(response.url, "https://cars.example.test/jobs?a=b")
        self.assertEqual(response.content, b'{"jobs": []}')
        self.assertEqual(response.json(), {"jobs": []})

    def test_invalid_or_disallowed_url_never_resolves(self):
        for url in ("http://example.test/", "https://example.test:444/", "https://user@example.test/",
                    "https://example.test./", "https://example.test//path", "https://127.0.0.1/",
                    "https://[::1]/", "https://example.test/\n"):
            with self.subTest(url=url), self.assertRaises(outbound.OutboundPolicyError):
                self.client.get(url)
        self.assertIsNone(monitor.safe_get("https://boards-api.greenhouse.io.example.test/", ats="greenhouse"))
        self.dns.assert_not_called()
        self.socket.assert_not_called()

    def test_any_non_public_dns_answer_blocks_connection(self):
        for address in ("100.64.0.1", "100.100.100.200", "::1", "::ffff:127.0.0.1", "fd00::1",
                        "fe80::1%en0", "169.254.170.2", "0.0.0.0", "224.0.0.1", "ff02::1", "64:ff9b::1"):  # noqa: S104
            with self.subTest(address=address):
                self.dns.return_value = [endpoint("8.8.8.8"), endpoint(address)]
                self.assertFalse(is_safe_public_host("jobs.example.test"))
                with self.assertRaises(outbound.OutboundPolicyError):
                    self.client.get("https://jobs.example.test/")
        self.socket.assert_not_called()

    def test_socket_fallback_stays_in_one_checked_result_set(self):
        self.dns.return_value = [endpoint("2606:4700:4700::1111"), endpoint("8.8.8.8")]
        self.socket.return_value.connect.side_effect = [OSError, None]
        self.stream.makefile.return_value = wire(headers=b"Content-Length: 0\r\n")
        self.client.get("https://jobs.example.test/")
        self.dns.assert_called_once()
        self.assertEqual([x.args[0] for x in self.socket.return_value.connect.call_args_list],
                         [("2606:4700:4700::1111", 443, 0, 0), ("8.8.8.8", 443)])

    def test_cross_origin_redirect_discards_all_caller_headers(self):
        self.stream.makefile.side_effect = [
            wire("302 Found", b"Location: https://other.example.test/next\r\n"),
            wire(headers=b"Content-Length: 0\r\n"),
        ]
        response = self.client.get("https://jobs.example.test/", headers={
            "Authorization": "Bearer example", "Cookie": "example=1", "X-Api-Key": "example",
            "X-Custom-Credential": "example", "Referer": "https://jobs.example.test/",
        })
        self.assertEqual([x.args[0] for x in self.dns.call_args_list], ["jobs.example.test", "other.example.test"])
        first, second = [call.args[0] for call in self.stream.sendall.call_args_list]
        for header in (b"Authorization", b"Cookie", b"X-Api-Key", b"X-Custom-Credential", b"Referer"):
            self.assertIn(header + b":", first)
            self.assertNotIn(header + b":", second)
        self.assertEqual([item.status_code for item in response.history], [302])

    def test_redirect_policy_applies_before_next_dns(self):
        for location, options in (
            (b"https://other.example.test/", {"same_origin": True}),
            (b"https://other.example.test/", {"host_policy": {"jobs.example.test"}.__contains__}),
            (b"http://jobs.example.test/", {}),
        ):
            with self.subTest(location=location, options=options):
                self.dns.reset_mock()
                self.stream.makefile.return_value = wire("302 Found", b"Location: " + location + b"\r\n")
                with self.assertRaises(outbound.OutboundPolicyError):
                    self.client.get("https://jobs.example.test/", **options)
                self.dns.assert_called_once()

    def test_redirects_are_bounded(self):
        self.stream.makefile.side_effect = lambda _: wire("302 Found", b"Location: /next\r\n")
        with self.assertRaises(outbound.OutboundPolicyError):
            self.client.get("https://jobs.example.test/")
        self.assertEqual(self.dns.call_count, 4)

    def test_workday_sends_json_post_and_does_not_follow_redirect(self):
        ep = monitor.cfg.WORKDAY_ENDPOINTS[0]
        self.stream.makefile.return_value = wire("307 Temporary Redirect", b"Location: /elsewhere\r\n")
        self.assertEqual(monitor.fetch_workday(ep, "support analyst"), [])
        self.dns.assert_called_once()
        request, body = [call.args[0] for call in self.stream.sendall.call_args_list]
        self.assertTrue(request.startswith(b"POST /wday/cxs/"))
        self.assertIn(b"Content-Type: application/json\r\n", request)
        self.assertEqual(json.loads(body), {
            "appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "support analyst",
        })

    def test_workday_parses_successful_json(self):
        data = b'{"jobPostings":[{"title":"Engineer","externalPath":"/job/42"}]}'
        self.stream.makefile.return_value = wire(headers=b"Content-Type: application/json\r\n", body=data)
        ep = monitor.cfg.WORKDAY_ENDPOINTS[0]
        job, = monitor.fetch_workday(ep)
        self.assertEqual(job["title"], "Engineer")
        self.assertEqual(job["url"], ep["base"] + "/job/42")

    def test_expired_deadline_during_dns_does_not_open_socket(self):
        with patch.object(outbound.time, "monotonic", side_effect=[0, 0, 16]):
            with self.assertRaises(outbound.requests.ConnectionError):
                self.client.get("https://jobs.example.test/", timeout=15)
        self.dns.assert_called_once()
        self.socket.assert_not_called()

    def test_body_limit_applies_to_declared_and_undeclared_sizes(self):
        with patch.object(outbound, "MAX_BODY_BYTES", 4):
            for headers, body in ((b"Content-Length: 5\r\n", b""), (b"", b"12345"),
                                  (b"Transfer-Encoding: chunked\r\n", b"5\r\n12345\r\n0\r\n\r\n")):
                with self.subTest(headers=headers):
                    self.stream.makefile.return_value = wire(headers=headers, body=body)
                    with self.assertRaises(outbound.OutboundPolicyError):
                        self.client.get("https://jobs.example.test/")

    def test_source_policies_match_configured_hosts_only(self):
        for provider, host in monitor.ATS_API_HOSTS.items():
            with self.subTest(provider=provider):
                self.assertTrue(monitor.is_ats_host(provider, host))
                self.assertFalse(monitor.is_ats_host(provider, host + ".example.test"))
        for entry in monitor.cfg.WORKDAY_ENDPOINTS:
            _, host, _ = outbound.https_target(entry["url"])
            self.assertTrue(monitor.is_ats_host("workday", host))
        self.assertFalse(monitor.is_ats_host("workday", "other.wd1.myworkdayjobs.com"))
        self.assertTrue(monitor.is_ats_host("gupy", "portal.gupy.io"))
        self.assertTrue(monitor.is_ats_host("gupy", "tenant.gupy.io"))
        self.assertFalse(monitor.is_ats_host("gupy", "nested.tenant.gupy.io"))
        self.assertFalse(monitor.is_ats_host("gupy", "tenant.gupy.io.example.test"))
