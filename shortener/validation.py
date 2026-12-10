"""Validation of user-supplied URLs before they are shortened.

The service never fetches or resolves the destination, so the checks here
are purely syntactic: reject anything that is not an absolute ASCII HTTP(S)
URI or that could be used to point users at unsafe or ambiguous targets.
"""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

MAX_URL_LENGTH = 2048

# A DNS name: up to 253 characters, dot-separated labels of letters, digits
# and inner hyphens. Trailing dots and empty labels are rejected.
_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)
# Hosts made only of digits and dots: either a dotted-quad IPv4 literal or an
# ambiguous numeric shorthand such as "127.1" or "2130706433".
_NUMERIC_HOST_RE = re.compile(r"^[0-9.]+$")
# Labels like "0x7f" are hexadecimal shorthand some resolvers accept.
_HEX_LABEL_RE = re.compile(r"^0[xX][0-9A-Fa-f]*$")
# RFC 3986 raw characters per component. Percent-escapes are validated
# separately; unreserved and sub-delims plus the per-component punctuation
# below are the only characters allowed. Notably this excludes the RFC's
# forbidden characters (" < > { } | ^ ` and space), and raw "[" / "]"
# outside an IPv6 literal in the authority.
_NETLOC_CHARS_RE = re.compile(r"^[A-Za-z0-9\-._~!$&'()*+,;=:\[\]%]*$")
_PATH_QUERY_CHARS_RE = re.compile(r"^[A-Za-z0-9\-._~!$&'()*+,;=:@/?%]*$")
# Names that plainly do not denote a public destination.
_LOCAL_HOSTS = frozenset({"localhost"})
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


class InvalidURL(ValueError):
    """Raised when a user-supplied URL is not safe to shorten."""


def validate_url(url: str) -> None:
    """Raise InvalidURL unless url is a safe absolute HTTP(S) URI.

    Accepts percent-encoded non-ASCII (for example UTF-8 path segments) but
    rejects raw non-ASCII, control characters, whitespace, backslashes,
    characters forbidden by the RFC 3986 component grammars, userinfo in the
    authority, malformed percent escapes, invalid hosts/ports, single-label
    and local names, and IP literals (IPv4 or bracketed IPv6) that are not
    globally routable or that use ambiguous numeric forms. No DNS resolution
    or fetching is performed.
    """
    if len(url) > MAX_URL_LENGTH:
        raise InvalidURL("url is too long")
    if any(not _is_printable_ascii(char) for char in url):
        raise InvalidURL("url contains non-ASCII, control, or whitespace characters")
    if "\\" in url:
        raise InvalidURL("url contains a backslash")
    _check_percent_escapes(url)

    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise InvalidURL("url could not be parsed") from exc
    if parts.scheme not in ("http", "https"):
        raise InvalidURL("url scheme is not http or https")
    # Userinfo is only meaningful in the authority; "@" in a path, query, or
    # fragment is a valid RFC 3986 character there.
    if "@" in parts.netloc:
        raise InvalidURL("url contains userinfo")
    if not _NETLOC_CHARS_RE.match(parts.netloc):
        raise InvalidURL("url authority contains invalid characters")
    if not all(
        _PATH_QUERY_CHARS_RE.match(part) for part in (parts.path, parts.query, parts.fragment)
    ):
        raise InvalidURL("url contains invalid characters")

    _validate_authority(parts.netloc)


def _is_printable_ascii(char: str) -> bool:
    code = ord(char)
    return 0x21 <= code <= 0x7E


def _check_percent_escapes(url: str) -> None:
    index = url.find("%")
    while index != -1:
        following = url[index + 1 : index + 3]
        if len(following) < 2 or not all(char in "0123456789abcdefABCDEF" for char in following):
            raise InvalidURL("url contains a malformed percent escape")
        index = url.find("%", index + 3)


def _validate_authority(netloc: str) -> None:
    if not netloc:
        raise InvalidURL("url has no host")
    if netloc.startswith("["):
        end = netloc.find("]")
        if end == -1:
            raise InvalidURL("url has an invalid IPv6 host")
        host = netloc[1:end]
        rest = netloc[end + 1 :]
        if rest and not rest.startswith(":"):
            raise InvalidURL("url has an invalid IPv6 host")
        try:
            address = ipaddress.IPv6Address(host)
        except ValueError as exc:
            raise InvalidURL("url has an invalid IPv6 host") from exc
        _require_global_ipv6(address)
        if rest:
            _validate_port(rest[1:])
        return
    host, separator, port_str = netloc.rpartition(":")
    _validate_host(host if separator else netloc)
    if separator:
        _validate_port(port_str)


def _validate_port(port_str: str) -> None:
    if not port_str.isdigit() or not 1 <= int(port_str) <= 65535:
        raise InvalidURL("url has an invalid port")


def _require_global_ipv6(address: ipaddress.IPv6Address) -> None:
    mapped = address.ipv4_mapped
    if mapped is not None and (not mapped.is_global or mapped.is_multicast):
        raise InvalidURL("url host is not a globally routable address")
    if not address.is_global or address.is_multicast or address.scope_id is not None:
        raise InvalidURL("url host is not a globally routable address")


def _validate_host(host: str) -> None:
    if not host:
        raise InvalidURL("url has no host")
    lowered = host.lower()
    if lowered in _LOCAL_HOSTS or lowered.endswith(_LOCAL_SUFFIXES):
        raise InvalidURL("url host is a local name")
    if _NUMERIC_HOST_RE.match(host):
        # Only full dotted-quad literals are unambiguous; anything else
        # (e.g. "127.1", "2130706433", "0177.0.0.1") is rejected.
        try:
            address = ipaddress.IPv4Address(host)
        except ValueError as exc:
            raise InvalidURL("url host is an ambiguous numeric form") from exc
        if not address.is_global or address.is_multicast:
            raise InvalidURL("url host is not a globally routable address")
        return
    if any(_HEX_LABEL_RE.match(label) for label in host.split(".")):
        raise InvalidURL("url host uses hexadecimal shorthand")
    if not _HOSTNAME_RE.match(host):
        raise InvalidURL("url has an invalid host")
    # Public DNS names need a second-level domain and a TLD; a bare
    # single label is local shorthand, not a public destination.
    if "." not in host:
        raise InvalidURL("url host is a single-label name")
    # Resolvers may interpret a name whose last label is numeric as an
    # IPv4-style address (hex labels are rejected above already).
    if host.rpartition(".")[2].isdigit():
        raise InvalidURL("url host looks like a numeric address")
