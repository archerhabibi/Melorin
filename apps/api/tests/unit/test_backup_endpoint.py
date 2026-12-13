"""R-10: the S3 backup endpoint an admin types in is a target the SERVER connects to, so it gets the outbound policy."""

import pytest

from melorin.domain import backup_endpoint as be


@pytest.mark.parametrize(
    "url",
    ["", "   ", "https://s3.example.com", "https://s3.eu-central-1.amazonaws.com/", "https://storage.example.org:9000", "https://8.8.8.8"],
)
def test_public_https_endpoints_and_the_empty_aws_default_are_accepted(url):
    assert be.check(url) == url.strip()


@pytest.mark.parametrize(
    "url",
    [
        "http://s3.example.com",  # no plain http
        "ftp://s3.example.com",
        "https://user:pass@s3.example.com",  # no credentials in the address
        "https://s3.example.com?x=1",
        "https://s3.example.com#frag",
        "https://localhost:9000",
        "https://minio",  # a single-label name is an internal service name
        "https://minio.internal",
        "https://box.local",
        "https://127.0.0.1",
        "https://127.1",  # legacy numeric spellings
        "https://2130706433",
        "https://0x7f.1",
        "https://10.0.0.5:9000",
        "https://169.254.169.254",  # cloud metadata
        "https://100.100.100.200",  # CGNAT / Alibaba metadata
        "https://[::1]",
        "https://[::ffff:127.0.0.1]",
        "https://s3.example.com:notaport",
        "https://",
    ],
)
def test_internal_plain_or_credentialed_endpoints_are_refused(url):
    with pytest.raises(be.BackupEndpointError):
        be.check(url)


def test_a_name_that_resolves_to_a_private_address_is_refused():
    be.check("https://s3.example.com", resolved_ips=["8.8.8.8"])
    for ip in ("10.0.0.5", "127.0.0.1", "169.254.169.254", "::1"):
        with pytest.raises(be.BackupEndpointError):
            be.check("https://s3.example.com", resolved_ips=["8.8.8.8", ip])  # ONE bad address is enough


def test_the_operator_switch_allows_a_private_or_plain_http_endpoint_but_still_not_a_broken_one():
    for url in ("http://minio:9000", "https://10.0.0.5:9000", "http://192.168.1.20:9000"):
        assert be.check(url, allow_private=True) == url
    for url in ("ftp://minio", "https://user:pass@minio", "http://"):
        with pytest.raises(be.BackupEndpointError):
            be.check(url, allow_private=True)
