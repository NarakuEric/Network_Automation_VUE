import pytest

from app_network_automation.utils import (
    _ber_oid,
    _ber_oid_str,
    _ber_read,
    _snmp_packet,
    _snmp_parse_packet,
    _snmp_pdu,
    snmp_query,
)


def test_ber_roundtrip():
    oid = '1.3.6.1.2.1.1.1.0'
    encoded = _ber_oid(oid)
    tag, content, end = _ber_read(encoded, 0)
    assert tag == 0x06
    assert end == len(encoded)
    assert _ber_oid_str(content) == oid


def test_ber_read_rejects_out_of_bounds():
    with pytest.raises(ValueError):
        _ber_read(b'\x30', 0)
    with pytest.raises(ValueError):
        _ber_read(b'\x30\x84\x00\x00\x00', 0)
    with pytest.raises(ValueError):
        _ber_read(b'\x02\x10\x01', 0)


def test_snmp_response_request_id_must_match():
    req_id = 12345
    pdu = _snmp_pdu(0xA2, req_id, '1.3.6.1.2.1.1.1.0')
    packet = _snmp_packet('2c', 'public', pdu)
    status, rows = _snmp_parse_packet(packet, '1.3.6.1.2.1.1.1.0', expected_req_id=req_id)
    assert status == 0
    assert rows[0]['oid'] == '1.3.6.1.2.1.1.1.0'
    with pytest.raises(ValueError, match='request-id'):
        _snmp_parse_packet(packet, '1.3.6.1.2.1.1.1.0', expected_req_id=99999)


def test_snmp_input_validation():
    assert not snmp_query('--help', '1.3.6.1.2.1.1.1.0', version='3')['ok']
    assert not snmp_query('127.0.0.1', '1.3.6.bad', version='3')['ok']
