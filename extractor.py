"""Ekstraksi URL media (video/gambar) dari sebuah halaman web.

Strategi berurutan:
1. URL langsung ke file media (.mp4, .webm, .m3u8, .jpg, .png, .webp, .gif)
2. Meta tag Open Graph (og:video, og:image)
3. Tag <video>/<source>/<img> di HTML
4. Regex URL media di seluruh HTML (termasuk URL JSON-escaped)
"""
from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36"
)

VIDEO_EXTS = (".mp4", ".webm", ".mov", ".mkv")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif")
MEDIA_EXTS = VIDEO_EXTS + IMAGE_EXTS + (".m3u8",)

MEDIA_URL_RE = re.compile(
    r"https?://[^\s\"'<>\\]+?\.(?:mp4|webm|mov|m3u8|jpg|jpeg|png|webp|gif)"
    r"(?:\?[^\s\"'<>\\]*)?",
    re.IGNORECASE,
)


@dataclass
class MediaCandidate:
    url: str
    kind: str  # "video" | "image" | "hls"
    source: str  # dari mana ditemukan: direct/og/tag/regex


def kind_of(url: str) -> str | None:
    path = urlparse(url).path.lower()
    if path.endswith(".m3u8"):
        return "hls"
    if path.endswith(VIDEO_EXTS):
        return "video"
    if path.endswith(IMAGE_EXTS):
        return "image"
    return None


def assert_public_url(url: str) -> None:
    """Tolak URL ke alamat lokal/privat (anti SSRF)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL harus http/https yang valid.")
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror as exc:
        raise ValueError(f"Host tidak bisa di-resolve: {parsed.hostname}") from exc
    # Blokir rentang privat/lokal secara eksplisit. ip.is_private tidak
    # dipakai karena ikut menandai rentang benchmark 198.18.0.0/15 yang
    # dipakai sebagian DNS/proxy untuk alamat publik.
    blocked = [
        ipaddress.ip_network(cidr)
        for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                     "127.0.0.0/8", "169.254.0.0/16", "0.0.0.0/8",
                     "::1/128", "fc00::/7", "fe80::/10")
    ]
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or any(
            ip in net for net in blocked
        ):
            raise ValueError("URL menunjuk ke alamat lokal/privat, ditolak.")


class _MediaHTMLParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.candidates: list[MediaCandidate] = []

    def _add(self, raw_url: str | None, source: str) -> None:
        if not raw_url:
            return
        url = urljoin(self.base_url, raw_url.strip())
        kind = kind_of(url)
        if kind:
            self.candidates.append(MediaCandidate(url=url, kind=kind, source=source))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if tag == "meta":
            prop = (attr.get("property") or attr.get("name") or "").lower()
            if prop in ("og:video", "og:video:url", "og:video:secure_url",
                        "og:image", "og:image:url", "twitter:image",
                        "twitter:player:stream"):
                self._add(attr.get("content"), "og")
        elif tag in ("video", "source", "img"):
            self._add(attr.get("src"), "tag")
            # srcset: ambil kandidat resolusi terbesar (entri terakhir)
            srcset = attr.get("srcset")
            if srcset:
                last = srcset.split(",")[-1].strip().split(" ")[0]
                self._add(last, "tag")


def extract_media(page_url: str, session: requests.Session | None = None,
                  timeout: int = 30) -> list[MediaCandidate]:
    """Kembalikan daftar kandidat media, video/HLS diutamakan, tanpa duplikat."""
    assert_public_url(page_url)
    direct_kind = kind_of(page_url)
    if direct_kind:
        return [MediaCandidate(url=page_url, kind=direct_kind, source="direct")]

    sess = session or requests.Session()
    resp = sess.get(
        page_url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "id,en;q=0.8"},
        timeout=timeout,
    )
    resp.raise_for_status()
    assert_public_url(resp.url)

    content_type = resp.headers.get("Content-Type", "").lower()
    if content_type.startswith("video/"):
        return [MediaCandidate(url=resp.url, kind="video", source="direct")]
    if content_type.startswith("image/"):
        return [MediaCandidate(url=resp.url, kind="image", source="direct")]
    if "mpegurl" in content_type:
        return [MediaCandidate(url=resp.url, kind="hls", source="direct")]

    html = resp.text
    parser = _MediaHTMLParser(resp.url)
    parser.feed(html)
    candidates = list(parser.candidates)

    # Regex di seluruh HTML, termasuk URL JSON-escaped (https:\/\/...)
    unescaped = html.replace("\\/", "/")
    for match in MEDIA_URL_RE.findall(unescaped):
        kind = kind_of(match)
        if kind:
            candidates.append(MediaCandidate(url=match, kind=kind, source="regex"))

    # Dedupe, pertahankan urutan; video/HLS dulu, gambar belakangan.
    seen: set[str] = set()
    unique: list[MediaCandidate] = []
    for cand in candidates:
        if cand.url not in seen:
            seen.add(cand.url)
            unique.append(cand)
    unique.sort(key=lambda c: 0 if c.kind in ("video", "hls") else 1)
    return unique
