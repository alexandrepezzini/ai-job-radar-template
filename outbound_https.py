"""Direct, DNS-pinned HTTPS for callers that fetch external content."""

import http.client
import ipaddress
import json
import math
import re
import socket
import ssl
import time
from collections.abc import Callable, Mapping
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import requests
from requests.structures import CaseInsensitiveDict
from requests.utils import check_header_validity, get_encoding_from_headers

MAX_REDIRECTS = 3
MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_REQUEST_BYTES = 1024 * 1024
MAX_TIMEOUT = 60.0
USER_AGENT = "ai-job-radar/3.0 (+https://github.com/alexandrepezzini/ai-job-radar-template)"
_REDIRECT_CODES = {301, 302, 303, 307, 308}
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NON_PUBLIC_TRANSITION = (
    ipaddress.IPv6Network("64:ff9b::/96"),
    ipaddress.IPv6Network("64:ff9b:1::/48"),
    ipaddress.IPv6Network("2001::/32"),
    ipaddress.IPv6Network("2002::/16"),
)
_MANAGED_HEADERS = frozenset({
    "accept-encoding", "connection", "content-length", "expect", "host", "keep-alive", "proxy-authorization",
    "proxy-connection", "te", "trailer", "transfer-encoding", "upgrade",
})

HostPolicy = Callable[[str], bool]
SocketAddress = tuple[str, int] | tuple[str, int, int, int]
Endpoint = tuple[socket.AddressFamily, SocketAddress]


class OutboundPolicyError(requests.RequestException):
    """The request or response violated the outbound policy; do not retry."""


def _dns_name(host: str) -> str:
    host = host.lower()
    labels = host.split(".")
    if (
        not host.isascii() or len(host) > 253 or len(labels) < 2
        or not all(_LABEL.fullmatch(label) for label in labels)
        or labels[-1][0] not in "abcdefghijklmnopqrstuvwxyz"
    ):
        raise OutboundPolicyError("Expected an ASCII DNS hostname")
    return host


def https_target(url: str, host_policy: HostPolicy | None = None) -> tuple[str, str, str]:
    """Return canonical URL, DNS hostname and origin-form target; performs no DNS."""
    if (
        not isinstance(url, str) or len(url) > 16_384 or "\\" in url
        or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
    ):
        raise OutboundPolicyError("Invalid outbound URL")
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise OutboundPolicyError("Invalid outbound URL") from exc
    if parts.scheme != "https" or not re.fullmatch(r"[A-Za-z0-9.-]+(?::443)?", parts.netloc):
        raise OutboundPolicyError("Expected HTTPS on port 443 without userinfo or IP literals")
    host = _dns_name(parts.netloc.removesuffix(":443"))
    if host_policy is not None and not host_policy(host):
        raise OutboundPolicyError("Outbound host not allowed for this request")
    if parts.path.startswith("//"):
        raise OutboundPolicyError("Ambiguous outbound request path")
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="/%:@!$&'()*+,;=?-._~")
    return urlunsplit(("https", host, path, query, "")), host, path + (f"?{query}" if query else "")


def _resolve_public_endpoints(host: str) -> list[Endpoint]:
    """Validate the entire address set before permitting any connection."""
    answers = socket.getaddrinfo(_dns_name(host), 443, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    endpoints: list[Endpoint] = []
    for family, _, _, _, address in answers:
        if family not in (socket.AF_INET, socket.AF_INET6):
            raise OutboundPolicyError("Unexpected DNS address family")
        literal = address[0]
        if (
            len(address) != (4 if family == socket.AF_INET6 else 2)
            or not isinstance(literal, str) or "%" in literal or any(address[2:])
        ):
            raise OutboundPolicyError("Unexpected scoped or malformed DNS address")
        ip = ipaddress.ip_address(literal)
        if ip.version != (6 if family == socket.AF_INET6 else 4) or address[1] != 443:
            raise OutboundPolicyError("Unexpected DNS socket endpoint")
        if isinstance(ip, ipaddress.IPv6Address):
            if ip.ipv4_mapped is not None:
                ip = ip.ipv4_mapped
            elif any(ip in prefix for prefix in _NON_PUBLIC_TRANSITION):
                raise OutboundPolicyError("IPv6 transition addresses are not allowed")
        if not ip.is_global or ip.is_multicast or ip.is_reserved or (
            isinstance(ip, ipaddress.IPv6Address) and ip.is_site_local
        ):
            raise OutboundPolicyError("Destination resolved to a non-public address")
        endpoint = (family, address)
        if endpoint not in endpoints:
            endpoints.append(endpoint)
    if not endpoints:
        raise OutboundPolicyError("No DNS endpoints available")
    return endpoints


def is_safe_public_host(hostname: str) -> bool:
    """Check a DNS name; use DirectHTTPSClient, not this predicate, for connections."""
    try:
        return bool(_resolve_public_endpoints(hostname))
    except (AttributeError, OSError, ValueError, OutboundPolicyError):
        return False


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Outbound request deadline exceeded")
    return remaining


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, endpoints: list[Endpoint], context: ssl.SSLContext, deadline: float) -> None:
        super().__init__(host, port=443, context=context, timeout=_remaining(deadline))
        self._endpoints = endpoints
        self._tls_context = context
        self._deadline = deadline

    def connect(self) -> None:
        last_error: OSError | None = None
        # All answers were validated first. Limit attempts while allowing IPv4/IPv6 fallback.
        for family, address in self._endpoints[:8]:
            raw = socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP)
            try:
                raw.settimeout(_remaining(self._deadline))
                raw.connect(address)
            except OSError as exc:
                raw.close()
                last_error = exc
                continue
            try:
                raw.settimeout(_remaining(self._deadline))
                # The domain, rather than the pinned socket address, controls SNI and verification.
                self.sock = self._tls_context.wrap_socket(raw, server_hostname=self.host)
                self.sock.settimeout(_remaining(self._deadline))
                return
            except BaseException:
                raw.close()
                self.close()
                raise
        raise OSError("Could not connect to a checked socket endpoint") from last_error


class DirectHTTPSClient:
    """Buffered GET/JSON POST with no proxy, cookie jar, implicit auth or pooling.

    The deadline spans hops. System DNS cannot be interrupted, and stdlib HTTP
    parsing uses the remaining budget as a socket inactivity timeout.
    """

    def __init__(self, host_policy: HostPolicy | None = None) -> None:
        self._host_policy = host_policy
        # Unlike create_default_context(), this does not enable ambient TLS key logging.
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self._context.load_verify_locations(cafile=requests.certs.where())

    def get(self, url: str, **kwargs) -> requests.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, *, json: object = None, **kwargs) -> requests.Response:
        return self.request("POST", url, json_body=json, **kwargs)

    def request(
        self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
        timeout: float = 15, host_policy: HostPolicy | None = None, allow_redirects: bool = True,
        same_origin: bool = False, json_body: object = None,
    ) -> requests.Response:
        """Apply both host policies on every hop. JSON POSTs never follow redirects."""
        if method not in {"GET", "POST"} or (method == "GET" and json_body is not None):
            raise OutboundPolicyError("Unsupported outbound request method or body")
        if not math.isfinite(timeout) or timeout <= 0:
            raise OutboundPolicyError("Invalid outbound timeout")
        deadline = time.monotonic() + min(timeout, MAX_TIMEOUT)
        body = json.dumps(json_body, allow_nan=False).encode() if method == "POST" else None
        if body is not None and len(body) > MAX_REQUEST_BYTES:
            raise OutboundPolicyError("Outbound request body too large")
        req_headers: CaseInsensitiveDict[str] = CaseInsensitiveDict()
        for name, value in (headers or {}).items():
            check_header_validity((name, value))
            if name.lower() in _MANAGED_HEADERS:
                raise OutboundPolicyError("Caller supplied a transport-managed header")
            req_headers[name] = value
        if body is not None:
            req_headers.setdefault("Content-Type", "application/json")

        history: list[requests.Response] = []
        previous_host = None
        for hop in range(MAX_REDIRECTS + 1):
            url, host, target = https_target(url, self._host_policy)
            if host_policy is not None and not host_policy(host):
                raise OutboundPolicyError("Outbound host not allowed for this request")
            if previous_host is not None and host != previous_host:
                if same_origin:
                    raise OutboundPolicyError("Cross-origin redirect not allowed")
                # Drop every caller header, including custom API keys, cookies and Referer.
                req_headers.clear()
            _remaining(deadline)
            try:
                response = self._send(method, url, host, target, req_headers, body, deadline)
            except OutboundPolicyError:
                raise
            except (OSError, http.client.HTTPException, ValueError) as exc:
                raise requests.ConnectionError("Outbound HTTPS request failed") from exc
            location = response.headers.get("Location")
            if method != "GET" or not allow_redirects or response.status_code not in _REDIRECT_CODES or not location:
                response.history = history
                return response
            if hop == MAX_REDIRECTS:
                raise OutboundPolicyError("Outbound redirect limit exceeded")
            # Reject control characters before urljoin can normalize them away.
            if "\\" in location or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in location):
                raise OutboundPolicyError("Invalid redirect Location")
            history.append(response)
            previous_host = host
            try:
                url = urljoin(url, location)
            except ValueError as exc:
                raise OutboundPolicyError("Invalid redirect Location") from exc
        raise AssertionError("Unreachable redirect loop exit")

    def _send(
        self, method: str, url: str, host: str, target: str, headers: Mapping[str, str],
        body: bytes | None, deadline: float,
    ) -> requests.Response:
        conn = _PinnedHTTPSConnection(host, _resolve_public_endpoints(host), self._context, deadline)
        wire_headers = CaseInsensitiveDict({"User-Agent": USER_AGENT, "Accept": "*/*"})
        wire_headers.update(headers)
        wire_headers.update({"Accept-Encoding": "identity", "Connection": "close"})
        try:
            conn.connect()
            # Explicitly connect above; no implicit reconnect is permitted for this hop.
            conn.auto_open = False
            sock = conn.sock
            if sock is None:
                raise OSError("Missing connected TLS socket")
            conn.request(method, target, body=body, headers=wire_headers)
            sock.settimeout(_remaining(deadline))
            with conn.getresponse() as incoming:
                response = requests.Response()
                response.status_code = incoming.status
                response.headers = CaseInsensitiveDict(incoming.getheaders())
                response.reason = incoming.reason
                response.url = url
                response.encoding = get_encoding_from_headers(response.headers)
                content = bytearray()
                # No caller needs redirect bodies. Never consume them before applying policy.
                if not (incoming.status in _REDIRECT_CODES and response.headers.get("Location")):
                    encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
                    if encoding != "identity" or (incoming.length is not None and incoming.length > MAX_BODY_BYTES):
                        raise OutboundPolicyError("Unsupported response encoding or size")
                    expected_length = incoming.length
                    while not incoming.isclosed():
                        # HTTPResponse's buffered reader keeps the socket fd open after Connection: close.
                        sock.settimeout(_remaining(deadline))
                        chunk = incoming.read1(min(65_536, MAX_BODY_BYTES + 1 - len(content)))
                        if not chunk:
                            break
                        content.extend(chunk)
                        if len(content) > MAX_BODY_BYTES:
                            raise OutboundPolicyError("Outbound response body too large")
                    if expected_length is not None and len(content) != expected_length:
                        raise http.client.IncompleteRead(bytes(content), expected_length - len(content))
                _remaining(deadline)
                response._content = bytes(content)
                response._content_consumed = True
                return response
        finally:
            conn.close()
