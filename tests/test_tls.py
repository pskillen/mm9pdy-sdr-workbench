import datetime as dt
import ipaddress
import json
import re
import socket
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from workbench import tls
from workbench.cli import main


def _args(tmp_path, *args):
    return ["--config", str(tmp_path / "config.json"), "--data", str(tmp_path), *args]


def _cert(path):
    return x509.load_pem_x509_certificate(path.read_bytes())


def _sans(cert):
    sans = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return set(sans.get_values_for_type(x509.IPAddress)), set(sans.get_values_for_type(x509.DNSName))


def test_ca_shape(tmp_path):
    files = tls.ensure(tmp_path, "192.168.1.20")
    ca = _cert(files.ca)
    assert isinstance(ca.public_key(), ec.EllipticCurvePublicKey)
    assert ca.public_key().curve.name == "secp256r1"
    assert ca.subject == ca.issuer
    assert "SDR Workbench local CA" in ca.subject.rfc4514_string()
    assert (ca.not_valid_after_utc - ca.not_valid_before_utc).days in range(3649, 3652)

    basic = ca.extensions.get_extension_for_class(x509.BasicConstraints)
    assert basic.critical and basic.value.ca and basic.value.path_length == 0
    usage = ca.extensions.get_extension_for_class(x509.KeyUsage)
    assert usage.critical and usage.value.key_cert_sign and usage.value.crl_sign
    assert not usage.value.digital_signature

    constraints = ca.extensions.get_extension_for_class(x509.NameConstraints)
    assert constraints.critical
    assert constraints.value.excluded_subtrees is None
    ips = {name.value for name in constraints.value.permitted_subtrees if isinstance(name, x509.IPAddress)}
    assert ips == {ipaddress.ip_network(net) for net in tls.PERMITTED_NETWORKS}
    dns = [name.value for name in constraints.value.permitted_subtrees if isinstance(name, x509.DNSName)]
    assert dns == ["localhost"]
    assert len(constraints.value.permitted_subtrees) == 7


def test_server_certificate(tmp_path):
    files = tls.ensure(tmp_path, "192.168.1.20")
    cert = _cert(files.cert)
    ips, names = _sans(cert)
    assert ips == {ipaddress.ip_address("192.168.1.20"), ipaddress.ip_address("127.0.0.1")}
    assert names == {"localhost"}
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days in range(397, 399)
    eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert list(eku) == [x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]
    assert not cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    cert.verify_directly_issued_by(_cert(files.ca))


def test_the_chain_works_for_a_tls_client(tmp_path):
    files = tls.ensure(tmp_path, "127.0.0.1")
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(files.cert, files.key)
    client = ssl.create_default_context(cafile=str(files.ca))
    assert client.verify_mode == ssl.CERT_REQUIRED


def test_files_and_modes(tmp_path):
    files = tls.ensure(tmp_path, "10.0.0.5")
    directory = tmp_path / "tls"
    assert directory.stat().st_mode & 0o777 == 0o700
    assert {path.name for path in directory.iterdir()} == {"ca.pem", "ca-key.pem", "server.pem", "server-key.pem"}
    assert (directory / "ca-key.pem").stat().st_mode & 0o777 == 0o600
    assert files.key.stat().st_mode & 0o777 == 0o600


def test_ensure_keeps_everything_when_nothing_changed(tmp_path):
    first = tls.ensure(tmp_path, "192.168.1.20")
    before = {path.name: path.read_bytes() for path in first.ca.parent.iterdir()}
    tls.ensure(tmp_path, "192.168.1.20")
    assert {path.name: path.read_bytes() for path in first.ca.parent.iterdir()} == before


def test_a_new_bind_address_reissues_the_server_certificate_and_keeps_the_ca(tmp_path):
    first = tls.ensure(tmp_path, "192.168.1.20")
    ca, server = first.ca.read_bytes(), first.cert.read_bytes()
    ca_key = (first.ca.parent / "ca-key.pem").read_bytes()
    second = tls.ensure(tmp_path, "192.168.1.77")
    assert second.ca.read_bytes() == ca
    assert (second.ca.parent / "ca-key.pem").read_bytes() == ca_key
    assert second.cert.read_bytes() != server
    ips, _ = _sans(_cert(second.cert))
    assert ipaddress.ip_address("192.168.1.77") in ips
    _cert(second.cert).verify_directly_issued_by(_cert(second.ca))


def test_near_expiry_reissues_the_server_certificate_and_keeps_the_ca(tmp_path):
    first = tls.ensure(tmp_path, "192.168.1.20")
    server = first.cert.read_bytes()
    ca = first.ca.read_bytes()
    soon = _cert(first.cert).not_valid_after_utc - dt.timedelta(days=29)
    again = tls.ensure(tmp_path, "192.168.1.20", now=soon)
    assert again.cert.read_bytes() != server
    assert again.ca.read_bytes() == ca
    later = tls.ensure(tmp_path, "192.168.1.20", now=soon)
    assert later.cert.read_bytes() == again.cert.read_bytes()


def test_a_certificate_with_time_left_is_kept(tmp_path):
    first = tls.ensure(tmp_path, "192.168.1.20")
    server = first.cert.read_bytes()
    plenty = _cert(first.cert).not_valid_after_utc - dt.timedelta(days=40)
    assert tls.ensure(tmp_path, "192.168.1.20", now=plenty).cert.read_bytes() == server


def test_rotate_makes_a_new_ca_and_a_matching_server_certificate(tmp_path):
    first = tls.ensure(tmp_path, "192.168.1.20")
    old = first.ca.read_bytes()
    rotated = tls.rotate_ca(tmp_path, "192.168.1.20")
    assert rotated.ca.read_bytes() != old
    assert tls.fingerprint(rotated.ca.read_bytes()) != tls.fingerprint(old)
    _cert(rotated.cert).verify_directly_issued_by(_cert(rotated.ca))
    # ensure() after a rotation keeps what rotate made
    assert tls.ensure(tmp_path, "192.168.1.20").cert.read_bytes() == rotated.cert.read_bytes()


def test_a_server_certificate_from_another_ca_is_replaced(tmp_path):
    first = tls.ensure(tmp_path, "192.168.1.20")
    other = tmp_path / "other"
    foreign = tls.ensure(other, "192.168.1.20")
    first.cert.write_bytes(foreign.cert.read_bytes())
    first.key.write_bytes(foreign.key.read_bytes())
    fixed = tls.ensure(tmp_path, "192.168.1.20")
    _cert(fixed.cert).verify_directly_issued_by(_cert(fixed.ca))


@pytest.mark.parametrize("name", ["ca-key.pem", "server-key.pem"])
def test_a_key_file_with_the_wrong_mode_is_refused(tmp_path, name):
    files = tls.ensure(tmp_path, "192.168.1.20")
    (files.ca.parent / name).chmod(0o644)
    with pytest.raises(tls.TlsError) as error:
        tls.ensure(tmp_path, "192.168.1.20")
    assert name in str(error.value)
    assert "chmod 600" in str(error.value)


def test_a_symlinked_key_file_is_refused(tmp_path):
    files = tls.ensure(tmp_path, "192.168.1.20")
    key = files.ca.parent / "ca-key.pem"
    real = tmp_path / "elsewhere.pem"
    real.write_bytes(key.read_bytes())
    real.chmod(0o600)
    key.unlink()
    key.symlink_to(real)
    with pytest.raises(tls.TlsError, match=r"ca-key\.pem must be a regular file"):
        tls.ensure(tmp_path, "192.168.1.20")


def test_a_certificate_folder_with_the_wrong_mode_is_refused(tmp_path):
    tls.ensure(tmp_path, "192.168.1.20")
    (tmp_path / "tls").chmod(0o755)
    with pytest.raises(tls.TlsError, match="chmod 700"):
        tls.ensure(tmp_path, "192.168.1.20")


@pytest.mark.parametrize("bind", ["169.254.1.5", "fe80::1", "8.8.8.8", "example.com"])
def test_an_address_the_ca_cannot_vouch_for_is_refused(tmp_path, bind):
    with pytest.raises(tls.TlsError, match="--no-tls|numeric"):
        tls.ensure(tmp_path, bind)
    assert not (tmp_path / "tls").exists()


@pytest.mark.parametrize("bind", ["::1", "fd12:3456::1", "10.1.2.3", "172.20.0.9"])
def test_the_permitted_addresses_get_certificates(tmp_path, bind):
    ips, _ = _sans(_cert(tls.ensure(tmp_path, bind).cert))
    assert ipaddress.ip_address(bind) in ips


def test_fingerprint_format(tmp_path):
    files = tls.ensure(tmp_path, "192.168.1.20")
    value = tls.fingerprint(files.ca.read_bytes())
    assert re.fullmatch(r"(?:[0-9A-F]{2}:){31}[0-9A-F]{2}", value)


def test_der_is_the_same_certificate(tmp_path):
    pem = tls.ensure(tmp_path, "192.168.1.20").ca.read_bytes()
    der = tls.to_der(pem)
    assert x509.load_der_x509_certificate(der).public_bytes(serialization.Encoding.PEM) == pem


def test_cli_setup_and_ca(tmp_path, capsys):
    (tmp_path / "config.json").write_text(json.dumps({"bind": "192.168.1.20"}), encoding="utf-8")
    assert main(_args(tmp_path, "tls", "setup")) == 0
    assert "SHA-256" in capsys.readouterr().out
    assert main(_args(tmp_path, "tls", "ca", "--json")) == 0
    shown = json.loads(capsys.readouterr().out)
    assert set(shown) == {"path", "fingerprint", "not_after"}
    assert shown["path"] == str(tmp_path / "tls" / "ca.pem")
    assert shown["fingerprint"] == tls.fingerprint((tmp_path / "tls" / "ca.pem").read_bytes())
    dt.datetime.fromisoformat(shown["not_after"])


def test_a_long_host_name_still_makes_a_ca(tmp_path, monkeypatch):
    long_name = "a" * 80
    monkeypatch.setattr(socket, "gethostname", lambda: long_name)
    files = tls.ensure(tmp_path, "192.168.1.20")
    cn = _cert(files.ca).subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)[0].value
    assert len(cn) <= 64
    assert long_name[: tls._CA_CN_HOST_MAX] in cn


def test_a_mismatched_ca_key_is_refused(tmp_path):
    files = tls.ensure(tmp_path, "192.168.1.20")
    other = tls.ensure(tmp_path / "other", "192.168.1.20")
    (files.ca.parent / "ca.pem").write_bytes(other.ca.read_bytes())
    with pytest.raises(tls.TlsError, match="rotate-ca --yes"):
        tls.ensure(tmp_path, "192.168.1.20")


def test_a_missing_ca_key_with_ca_pem_makes_a_new_ca(tmp_path, capsys):
    files = tls.ensure(tmp_path, "192.168.1.20")
    ca = files.ca.read_bytes()
    (files.ca.parent / "ca-key.pem").unlink()
    again = tls.ensure(tmp_path, "192.168.1.20")
    assert again.ca.read_bytes() != ca
    assert "every phone must install it again" in capsys.readouterr().err


def test_ipv6_bind_reissues_and_keeps_the_ca(tmp_path):
    first = tls.ensure(tmp_path, "fd00::1")
    ca = first.ca.read_bytes()
    server = first.cert.read_bytes()
    second = tls.ensure(tmp_path, "::1")
    assert second.ca.read_bytes() == ca
    assert second.cert.read_bytes() != server
    ips, _ = _sans(_cert(second.cert))
    assert ipaddress.ip_address("::1") in ips


@pytest.mark.parametrize("contents", [b"", b"not a certificate"])
def test_unreadable_ca_pem_is_refused(tmp_path, contents):
    tls.ensure(tmp_path, "192.168.1.20")
    (tmp_path / "tls" / "ca.pem").write_bytes(contents)
    with pytest.raises(tls.TlsError, match="Could not read the workbench CA"):
        tls.ensure(tmp_path, "192.168.1.20")


def test_cli_rotate_needs_yes(tmp_path, capsys):
    tls.ensure(tmp_path, "127.0.0.1")
    before = (tmp_path / "tls" / "ca.pem").read_bytes()
    assert main(_args(tmp_path, "tls", "rotate-ca")) == 2
    assert "--yes" in capsys.readouterr().err
    assert (tmp_path / "tls" / "ca.pem").read_bytes() == before
    assert main(_args(tmp_path, "tls", "rotate-ca", "--yes")) == 0
    assert "every phone must install" in capsys.readouterr().out.lower()
    assert (tmp_path / "tls" / "ca.pem").read_bytes() != before
