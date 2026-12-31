import io
import os
import sys
import struct
import time

import pytest

prefix = '.'
for i in range(0, 3):
    if os.path.isdir(os.path.join(prefix, 'pycdlib')):
        sys.path.insert(0, prefix)
        break
    else:
        prefix = '../' + prefix

import pycdlib.dr
import pycdlib.inode

# XA
def test_xa_parse_initialized_twice():
    xa = pycdlib.dr.XARecord()
    xa.parse(b'\x00\x00\x00\x00\x00\x00\x58\x41\x00\x00\x00\x00\x00\x00', 1)
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        xa.parse(b'\x00\x00\x00\x00\x00\x00\x58\x41\x00\x00\x00\x00\x00\x00', 1)
    assert(str(excinfo.value) == 'This XARecord is already initialized')

def test_xa_parse_bad_reserved():
    # Regression test for issue #136 (FreeBSD 14.3-BETA1).  When the bytes
    # at the signature offset coincidentally equal 'XA' but the trailing
    # reserved bytes are not all zero, this is not a real XA record (the
    # Yellow Book spec mandates zero reserved bytes); it's Rock Ridge SUSP
    # payload that happens to look like one.  Treat as not-XA, do not raise.
    xa = pycdlib.dr.XARecord()
    assert(not xa.parse(b'\x00\x00\x00\x00\x00\x00\x58\x41\x00\x00\x00\x00\x00\x01', 1))
    assert(not xa._initialized)

def test_xa_parse_no_signature():
    # When neither candidate offset has the 'XA' signature, parse() returns
    # False without initializing the record.
    xa = pycdlib.dr.XARecord()
    assert(not xa.parse(b'\x00' * 14, 1))
    assert(not xa._initialized)

def test_xa_parse_padding():
    xa = pycdlib.dr.XARecord()
    # Test out the case when there is a bit of padding at the front of the
    # XA Record, as there are for Windows 98 SE ISOs.
    xa.parse(b'\x00\x00\x00\x00' + b'\x00\x00\x00\x00\x00\x00\x58\x41\x00\x00\x00\x00\x00\x00', 4)
    assert(xa._initialized)
    assert(xa._pad_size == 4)

def test_xa_new_initialized_twice():
    xa = pycdlib.dr.XARecord()
    xa.new()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        xa.new()
    assert(str(excinfo.value) == 'This XARecord is already initialized')

def test_xa_record_not_initialized():
    xa = pycdlib.dr.XARecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        xa.record()
    assert(str(excinfo.value) == 'This XARecord is not initialized')


# DR
def test_dr_parse_initialized_twice():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.parse(pvd, b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00' + b'\x00'*7 + b'\x00\x00\x00\x00\x00\x00\x00\x00\x00', None)
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.parse(pvd, b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00' + b'\x00'*7 + b'\x00\x00\x00\x00\x00\x00\x00\x00\x00', None)
    assert(str(excinfo.value) == 'Directory Record already initialized')

def test_dr_bad_record_length():
    dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dr.parse(None, b'\x00' * 256, None)
    assert(str(excinfo.value) == 'Directory record longer than 255 bytes!')

def test_dr_parse_too_short():
    dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dr.parse(None, b'\x00' * 20, None)
    assert(str(excinfo.value) == 'Invalid directory record')

def test_dr_bad_extent_location():
    dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dr.parse(None, b'\x00\x00\x01\x00\x00\x00\x00\x00\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00' + b'\x00'*7 + b'\x00\x00\x00\x00\x00\x00\x00\x00\x00', None)
    assert(str(excinfo.value) == 'Little-endian (1) and big-endian (2) extent location disagree')

def test_dr_bad_seqnum():
    dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dr.parse(None, b'\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00' + b'\x00'*7 + b'\x00\x00\x00\x01\x00\x00\x02\x00\x00', None)
    assert(str(excinfo.value) == 'Little-endian and big-endian seqnum disagree')

# A 33-byte directory record header for a non-root entry, plus a 1-byte
# file_ident -- the same shape used by the dotdot tests above.  Length is
# patched per-test to match the system-use payload that follows.
_DR_HEADER_TEMPLATE = (
    b'\x30'                                # dr_len (patched per-test)
    b'\x00'                                # xattr_len
    b'\x17\x00\x00\x00\x00\x00\x00\x17'    # extent_le / extent_be (swab)
    b'\x00\x08\x00\x00\x00\x00\x08\x00'    # data_le / data_be (swab)
    b'\x78\x09\x0d\x0d\x07\x15\xf0'        # date
    b'\x02'                                # file_flags (DIR)
    b'\x00\x00'                            # file_unit_size, interleave_gap_size
    b'\x01\x00\x00\x01'                    # seqnum_le / seqnum_be (swab)
    b'\x01'                                # len_fi=1
    b'\x01'                                # file_ident (dotdot)
)

# 14 bytes that XARecord.parse will see at slice offset 0: bytes 6-7 are
# 'XA' (signature match), bytes 9-13 are non-zero (would have raised the
# old "Unused fields should be 0" error).  Bytes 0-1 (\xaa\xbb) are not
# any known SUSP signature, so Rock Ridge detection is also skipped.
_FAKE_XA_SYSUSE = b'\xaa\xbb\xcc\xdd\xee\xff' + b'XA' + b'\x00' + b'\x01\x02\x03\x04\x05'

def _root_dr(pvd):
    rec = pycdlib.dr.DirectoryRecord()
    rec.parse(pvd, b'\x22\x00\x17\x00\x00\x00\x00\x00\x00\x17\x00\x08\x00\x00\x00\x00\x08\x00\x78\x09\x0d\x0d\x07\x15\xf0\x02\x00\x00\x01\x00\x00\x01\x01\x00', None)
    return rec

def test_dr_xa_skipped_when_no_marker():
    # Regression test for issue #136 (FreeBSD 14.3-BETA1).  When the volume
    # does not carry the 'CD-XA001' marker in the PVD application_use area,
    # the parser must skip XA detection entirely.  Without the gate, a
    # non-XA system-use payload that happens to contain 'XA' at the XA
    # signature offset (byte 6 of the candidate slice) is misread as a
    # malformed XA record and aborts the parse.
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root = _root_dr(pvd)

    record = _DR_HEADER_TEMPLATE + _FAKE_XA_SYSUSE

    rec = pycdlib.dr.DirectoryRecord()
    rec.parse(pvd, record, root, False)
    assert(rec.xa_record is None)
    assert(rec.rock_ridge is None)

def test_dr_unknown_system_use_is_kept():
    # A System Use area that is neither an XA record nor Rock Ridge is
    # counted in the length of the record, so it has to come back out
    # when the record is written.
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root = _root_dr(pvd)

    record = _DR_HEADER_TEMPLATE + _FAKE_XA_SYSUSE

    rec = pycdlib.dr.DirectoryRecord()
    rec.parse(pvd, record, root, False)
    assert(rec.unknown_system_use == _FAKE_XA_SYSUSE)
    assert(rec.record() == record)

def test_dr_xa_marker_set_with_false_positive():
    # Defensive layer beneath the architectural gate: even when the volume
    # declares XA, a candidate slice whose signature bytes match 'XA' but
    # whose trailing reserved bytes are not all zero must be treated as
    # not-XA (per the Yellow Book spec, real XA records always have the
    # reserved bytes zero), not as a malformed XA that aborts the parse.
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root = _root_dr(pvd)

    record = _DR_HEADER_TEMPLATE + _FAKE_XA_SYSUSE

    rec = pycdlib.dr.DirectoryRecord()
    rec.parse(pvd, record, root, True)
    assert(rec.xa_record is None)
    assert(rec.rock_ridge is None)

def test_dr_bad_rr_parent():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.parse(pvd, b'\x22\x00\x17\x00\x00\x00\x00\x00\x00\x17\x00\x08\x00\x00\x00\x00\x08\x00\x78\x09\x0d\x0d\x07\x15\xf0\x02\x00\x00\x01\x00\x00\x01\x01\x00', None)

    dotdot_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dotdot_dr.parse(pvd, b'\x66\x00\x17\x00\x00\x00\x00\x00\x00\x17\x00\x08\x00\x00\x00\x00\x08\x00\x78\x09\x0d\x0d\x07\x15\xf0\x02\x00\x00\x01\x00\x00\x01\x01\x01\x52\x52\x05\x01\x81\x50\x58\x24\x01\x6d\x41\x00\x00\x00\x00\x41\x6d\x02\x00\x00\x00\x00\x00\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x54\x46\x1a\x01\x0e\x78\x09\x0d\x0d\x07\x15\xf0\x78\x09\x0d\x0d\x07\x26\xf0\x78\x09\x0d\x0d\x07\x15\xf0\x00', root_dr)
    assert(str(excinfo.value) == 'Parent has no dot child')

def test_dr_rr_dot_no_rr():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.parse(pvd, b'\x22\x00\x17\x00\x00\x00\x00\x00\x00\x17\x00\x08\x00\x00\x00\x00\x08\x00\x78\x09\x0d\x0d\x07\x15\xf0\x02\x00\x00\x01\x00\x00\x01\x01\x00', None)

    dot_dr = pycdlib.dr.DirectoryRecord()
    dot_dr.parse(pvd, b'\x22\x00\x17\x00\x00\x00\x00\x00\x00\x17\x00\x08\x00\x00\x00\x00\x08\x00x\x09\x0d\x0d\x07\x15\xf0\x02\x00\x00\x01\x00\x00\x01\x01\x00', root_dr)
    root_dr.track_child(dot_dr, 2048)

    dotdot_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dotdot_dr.parse(pvd, b'\x66\x00\x17\x00\x00\x00\x00\x00\x00\x17\x00\x08\x00\x00\x00\x00\x08\x00\x78\x09\x0d\x0d\x07\x15\xf0\x02\x00\x00\x01\x00\x00\x01\x01\x01\x52\x52\x05\x01\x81\x50\x58\x24\x01\x6d\x41\x00\x00\x00\x00\x41\x6d\x02\x00\x00\x00\x00\x00\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x54\x46\x1a\x01\x0e\x78\x09\x0d\x0d\x07\x15\xf0\x78\x09\x0d\x0d\x07\x26\xf0\x78\x09\x0d\x0d\x07\x15\xf0\x00', root_dr)
    assert(str(excinfo.value) == 'Dot child does not have Rock Ridge; ISO is corrupt')

def test_dr_rr_dir_no_rr():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.parse(pvd, b'\x22\x00\x17\x00\x00\x00\x00\x00\x00\x17\x00\x08\x00\x00\x00\x00\x08\x00\x78\x09\x0d\x0d\x07\x15\xf0\x02\x00\x00\x01\x00\x00\x01\x01\x00', None)

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.parse(pvd, b'\x26\x00\x18\x00\x00\x00\x00\x00\x00\x18\x00\x08\x00\x00\x00\x00\x08\x00x\x09\x0d\x0d\x18\x06\xf0\x02\x00\x00\x01\x00\x00\x01\x04DIR1\x00', root_dr)

    foo_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        foo_dr.parse(pvd, b'\x74\x00\x1a\x00\x00\x00\x00\x00\x00\x1a\x04\x00\x00\x00\x00\x00\x00\x04\x78\x09\x0d\x0d\x18\x06\xf0\x00\x00\x00\x01\x00\x00\x01\x06FOO.;1\x00RR\x05\x01\x89NM\x08\x01\x00fooPX$\x01$\x81\x00\x00\x00\x00\x81$\x01\x00\x00\x00\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00TF\x1a\x01\x0ex\t\r\r\x18\x06\xf0x\x09\x0d\x0d\x18\x0a\xf0x\x09\x0d\x0d\x18\x06\xf0\x00', dir1_dr)
    assert(str(excinfo.value) == 'Parent does not have Rock Ridge; ISO is corrupt')

def test_dr_rr_new_on_root():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.new_root(pvd, 1, 2048, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        root_dr._rr_new('1.09', b'', b'', False, False, False, 0, time.time())
    assert(str(excinfo.value) == 'Invalid call to create new Rock Ridge on root directory')

def test_dr_new_dir_no_parent_rr():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.new_root(pvd, 1, 2048, time.time())

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '', b'', 2048, False, False, False,
                    0, time.time())

    dir2_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dir2_dr.new_dir(pvd, b'DIR2', dir1_dr, 1, '1.09', b'', 2048, False,
                        False, False, 0, time.time())
    assert(str(excinfo.value) == 'Parent of the entry did not have Rock Ridge, ISO is corrupt')

def test_dr_new_dir_root_no_children():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.new_root(pvd, 1, 2048, time.time())

    dir1_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'', 2048, False,
                        False, False, 0, time.time())
    assert(str(excinfo.value) == 'Expected at least 2 children of the root directory record, saw 0')

def test_dr_new_symlink_already_initialized():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_root(pvd, 1, 2048, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.new_symlink(pvd, b'', None, b'', 1, '', b'', False, time.time())
    assert(str(excinfo.value) == 'Directory Record already initialized')

def test_dr_new_file_already_initialized():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_root(pvd, 1, 2048, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.new_file(pvd, 0, b'', None, 1, '', b'', False, 0, time.time())
    assert(str(excinfo.value) == 'Directory Record already initialized')

def test_dr_new_root_already_initialized():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_root(pvd, 1, 2048, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.new_root(pvd, 1, 2048, time.time())
    assert(str(excinfo.value) == 'Directory Record already initialized')

def test_dr_new_dot_already_initialized():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_root(pvd, 1, 2048, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.new_dot(pvd, None, 1, '', 2048, False, 0, time.time())
    assert(str(excinfo.value) == 'Directory Record already initialized')

def test_dr_new_dotdot_already_initialized():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_root(pvd, 1, 2048, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.new_dotdot(pvd, None, 1, '', 2048, False, False, 0, time.time())
    assert(str(excinfo.value) == 'Directory Record already initialized')

def test_dr_new_dir_already_initialized():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_root(pvd, 1, 2048, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.new_dir(pvd, b'', None, 1, '', b'', 2048, False, False, False, 0,
                   time.time())
    assert(str(excinfo.value) == 'Directory Record already initialized')

def test_dr_change_existence_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.change_existence(False)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_add_child_not_dir():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_file(pvd, 0, b'', None, 1, '', b'', False, 0, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidInput) as excinfo:
        dr.add_child(pvd, 2048)
    assert(str(excinfo.value) == 'Trying to add a child to a record that is not a directory')

def test_dr_add_child_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.add_child(None, 2048)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_track_child_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.track_child(None, 2048)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_add_continuation_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.add_continuation(None, 2048)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_track_continuation_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.track_continuation(None, 2048)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_remove_child_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.remove_child(None, 0, 2048)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_remove_child_negative_index():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_file(pvd, 0, b'', None, 1, '', b'', False, 0, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.remove_child(pvd, -1, 2048)
    assert(str(excinfo.value) == 'Invalid child index to remove')

def test_dr_is_dir_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.is_dir()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_is_file_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.is_file()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_is_symlink_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.is_symlink()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_is_dot_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.is_dot()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_is_dotdot_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.is_dotdot()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_directory_record_length_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.directory_record_length()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_directory_record_length():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()
    dr.new_file(pvd, 0, b'', None, 1, '', b'', False, 0, time.time())
    assert(dr.directory_record_length() == 34)

def test_dr_directory_extent_location_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.extent_location()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_directory_file_identifier_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.file_identifier()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_record_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.record()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_is_associated_file_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.is_associated_file()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_set_ptr_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.set_ptr(None)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_set_data_location_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.set_data_location(0, 0)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_get_data_length_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.get_data_length()
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_set_data_length_not_initialized():
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dr.set_data_length(0)
    assert(str(excinfo.value) == 'Directory Record not initialized')

def test_dr_xattr_with_record_bit():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dr.parse(pvd, b'\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00' + b'\x00'*7 + b'\x08\x00\x00\x00\x00\x00\x00\x00\x00', None)
    assert(str(excinfo.value) == 'Record Bit not allowed with Extended Attributes')

def test_dr_xattr_with_protection_bit():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dr.parse(pvd, b'\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00' + b'\x00'*7 + b'\x10\x00\x00\x00\x00\x00\x00\x00\x00', None)
    assert(str(excinfo.value) == 'Protection Bit not allowed with Extended Attributes')

def test_dr_file_too_big():
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    dr = pycdlib.dr.DirectoryRecord()

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidInput) as excinfo:
        dr.new_file(pvd, 2**32, b'', None, 1, '', b'', False, 0, 0)
    assert(str(excinfo.value) == 'Maximum supported file length is 2^32-1')

def test_dr_add_child_multi_extent_chain():
    # Regression test for issue #134.  Files larger than ~8.6 GiB are split
    # into 3+ multi-extent chunks (max 0xfffff800 bytes per chunk).  All
    # chunks share the same file_ident, so bisect_left returns the leftmost
    # duplicate when each new chunk is added.  The previous logic always
    # linked data_continuation onto self.children[index] (the leftmost
    # duplicate), which (a) overwrote the prior continuation pointer once
    # there were 3+ chunks and (b) inserted new chunks between the head and
    # earlier chunks, scrambling the on-disk order.  The fix walks forward
    # to the last existing duplicate before linking.
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.new_root(pvd, 1, 2048, time.time())

    chunks = []
    for i in range(6):
        chunk = pycdlib.dr.DirectoryRecord()
        chunk.new_file(pvd, 1024, b'BIG.TAR;1', root_dr, 1, '', b'', False, 0,
                       time.time())
        chunks.append(chunk)

    # The first chunk uses add_child (raises on duplicate); subsequent chunks
    # use add_continuation, mirroring the parser's behavior for very large
    # files.
    root_dr.add_child(chunks[0], 2048)
    for chunk in chunks[1:]:
        root_dr.add_continuation(chunk, 2048)

    # Children must remain in insertion order.
    big_children = [c for c in root_dr.children if c.file_ident == b'BIG.TAR;1']
    assert(big_children == chunks)

    # data_continuation must form a single chain in insertion order.
    walked = []
    cur = chunks[0]
    while cur is not None:
        walked.append(cur)
        cur = cur.data_continuation
    assert(walked == chunks)

    # The multi-extent bit is set on every chunk except the last.
    for chunk in chunks[:-1]:
        assert(chunk.file_flags & (1 << pycdlib.dr.DirectoryRecord.FILE_FLAG_MULTI_EXTENT_BIT))
    assert(not (chunks[-1].file_flags & (1 << pycdlib.dr.DirectoryRecord.FILE_FLAG_MULTI_EXTENT_BIT)))

# Backwards-compatibility shim properties.  A freshly-constructed (un-parsed,
# un-new'd) DirectoryRecord has no Inode attached, so the deprecated
# data_fp/original_data_location/fp_offset accessors must degrade to None
# rather than raising for the read-only downstream clients that still use them.
def test_dr_compat_data_fp_no_inode():
    rec = pycdlib.dr.DirectoryRecord()
    assert(rec.data_fp is None)

def test_dr_compat_original_data_location_no_inode():
    rec = pycdlib.dr.DirectoryRecord()
    assert(rec.original_data_location is None)

def test_dr_compat_fp_offset_no_inode():
    rec = pycdlib.dr.DirectoryRecord()
    assert(rec.fp_offset is None)

def test_dr_compat_data_location_constants():
    rec = pycdlib.dr.DirectoryRecord()
    assert(rec.DATA_ON_ORIGINAL_ISO == pycdlib.inode.Inode.DATA_ON_ORIGINAL_ISO)
    assert(rec.DATA_IN_EXTERNAL_FP == pycdlib.inode.Inode.DATA_IN_EXTERNAL_FP)

def _rr_root_with_dot_dotdot(rock_ridge='1.09'):
    # Build a Rock Ridge root directory record with its dot and dotdot
    # children, which is the minimum shape most of the _rr_new paths expect.
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.new_root(pvd, 1, 2048, time.time())

    dot = pycdlib.dr.DirectoryRecord()
    dot.new_dot(pvd, root_dr, 1, rock_ridge, 2048, False, 0o040555, time.time())
    root_dr.children.append(dot)

    dotdot = pycdlib.dr.DirectoryRecord()
    dotdot.new_dotdot(pvd, root_dr, 1, rock_ridge, 2048, False, False, 0o040555,
                      time.time())
    root_dr.children.append(dotdot)

    return pvd, root_dr

def test_dr_rr_new_root_dot_child_no_rr():
    pvd, root_dr = _rr_root_with_dot_dotdot()
    root_dr.children[0].rock_ridge = None

    dir1_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'', 2048, False,
                        False, False, 0, time.time())
    assert(str(excinfo.value) == 'Dot child of directory has no Rock Ridge; ISO is corrupt')

def test_dr_rr_new_root_dotdot_child_no_rr():
    pvd, root_dr = _rr_root_with_dot_dotdot()
    root_dr.children[1].rock_ridge = None

    dir1_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'', 2048, False,
                        False, False, 0, time.time())
    assert(str(excinfo.value) == 'Dot-dot child of directory has no Rock Ridge; ISO is corrupt')

def test_dr_rr_new_dotdot_no_grandparent():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'', 2048, False, False,
                    False, 0, time.time())
    dir1_dr.parent = None

    dotdot = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        dotdot.new_dotdot(pvd, dir1_dr, 1, '1.09', 2048, False, False, 0o040555,
                          time.time())
    assert(str(excinfo.value) == 'Grandparent of the entry did not exist; this cannot be')

def test_dr_rr_new_dotdot_grandparent_no_dot():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'', 2048, False, False,
                    False, 0, time.time())

    dotdot = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dotdot.new_dotdot(pvd, dir1_dr, 1, '1.09', 2048, False, False, 0o040555,
                          time.time())
    assert(str(excinfo.value) == 'Grandparent of the entry did not have a dot entry; ISO is corrupt')

def test_dr_rr_new_dotdot_grandparent_dot_no_rr():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'', 2048, False, False,
                    False, 0, time.time())

    dir1_dot = pycdlib.dr.DirectoryRecord()
    dir1_dot.new_dot(pvd, dir1_dr, 1, '1.09', 2048, False, 0o040555, time.time())
    dir1_dr.children.append(dir1_dot)

    root_dr.children[0].rock_ridge = None

    dotdot = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dotdot.new_dotdot(pvd, dir1_dr, 1, '1.09', 2048, False, False, 0o040555,
                          time.time())
    assert(str(excinfo.value) == 'Grandparent dotdot entry did not have Rock Ridge; ISO is corrupt')

def test_dr_rr_new_parent_no_dot_entry():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'', 2048, False, False,
                    False, 0, time.time())

    dir2_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dir2_dr.new_dir(pvd, b'DIR2', dir1_dr, 1, '1.09', b'', 2048, False,
                        False, False, 0, time.time())
    assert(str(excinfo.value) == 'Parent of the entry did not have a dot entry; ISO is corrupt')

def test_dr_rr_new_parent_dot_entry_no_rr():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'', 2048, False, False,
                    False, 0, time.time())

    dir1_dot = pycdlib.dr.DirectoryRecord()
    dir1_dot.new_dot(pvd, dir1_dr, 1, '1.09', 2048, False, 0o040555, time.time())
    dir1_dot.rock_ridge = None
    dir1_dr.children.append(dir1_dot)

    dir2_dr = pycdlib.dr.DirectoryRecord()
    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dir2_dr.new_dir(pvd, b'DIR2', dir1_dr, 1, '1.09', b'', 2048, False,
                        False, False, 0, time.time())
    assert(str(excinfo.value) == 'Dot child of the parent did not have a dot entry; ISO is corrupt')

def test_dr_add_child_rr_child_missing_rock_ridge():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    # Put a child with no Rock Ridge into rr_children, which the binary search
    # in _add_child does not expect.
    bogus = pycdlib.dr.DirectoryRecord()
    bogus.new_dir(pvd, b'AAA', root_dr, 1, '1.09', b'', 2048, False, False,
                  False, 0, time.time())
    bogus.rock_ridge = None
    root_dr.rr_children.append(bogus)

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'DIR1', 2048, False,
                    False, False, 0, time.time())

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInternalError) as excinfo:
        root_dr.add_child(dir1_dr, 2048)
    assert(str(excinfo.value) == 'Expected all children to have Rock Ridge, but one did not')

def test_dr_remove_child_missing_dot_dotdot():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'DIR1', 2048, False,
                    False, False, 0, time.time())
    root_dr.children.append(dir1_dr)

    # Drop the dot and dotdot entries out from under the removal.
    del root_dr.children[0:2]

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        root_dr.remove_child(dir1_dr, 0, 2048)
    assert(str(excinfo.value) == 'Expected a dot and dotdot entry, but missing; ISO is corrupt')

def test_dr_remove_child_dot_dotdot_no_rr():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'DIR1', 2048, False,
                    False, False, 0, time.time())
    root_dr.children.append(dir1_dr)

    root_dr.children[0].rock_ridge = None

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        root_dr.remove_child(dir1_dr, 2, 2048)
    assert(str(excinfo.value) == 'Missing Rock Ridge entry on dot or dotdot; ISO is corrupt')

def test_dr_remove_child_parent_no_rr():
    pvd, root_dr = _rr_root_with_dot_dotdot()

    dir1_dr = pycdlib.dr.DirectoryRecord()
    dir1_dr.new_dir(pvd, b'DIR1', root_dr, 1, '1.09', b'DIR1', 2048, False,
                    False, False, 0, time.time())

    dir1_dot = pycdlib.dr.DirectoryRecord()
    dir1_dot.new_dot(pvd, dir1_dr, 1, '1.09', 2048, False, 0o040555, time.time())
    dir1_dr.children.append(dir1_dot)

    dir1_dotdot = pycdlib.dr.DirectoryRecord()
    dir1_dotdot.new_dotdot(pvd, dir1_dr, 1, '1.09', 2048, False, False,
                           0o040555, time.time())
    dir1_dr.children.append(dir1_dotdot)

    dir2_dr = pycdlib.dr.DirectoryRecord()
    dir2_dr.new_dir(pvd, b'DIR2', dir1_dr, 1, '1.09', b'DIR2', 2048, False,
                    False, False, 0, time.time())
    dir1_dr.children.append(dir2_dr)

    # dir1 has a parent, but no Rock Ridge of its own.
    dir1_dr.rock_ridge = None

    with pytest.raises(pycdlib.pycdlibexception.PyCdlibInvalidISO) as excinfo:
        dir1_dr.remove_child(dir2_dr, 2, 2048)
    assert(str(excinfo.value) == 'Child has Rock Ridge, but parent does not; ISO is corrupt')

def test_xa_parse_both_candidate_offsets_have_room():
    # parse() checks two candidate offsets for the XA signature: immediately
    # after the Directory Record, and after the file-identifier padding that
    # some ISOs insert.  Unlike test_xa_parse_no_signature above -- where the
    # second candidate runs off the end of the buffer -- here both candidates
    # have a full record's worth of bytes, so the loop runs to completion
    # before reporting that there is no XA record.
    xa = pycdlib.dr.XARecord()

    # len_fi of 2 puts the second candidate at offset 2, leaving 14 bytes
    # there, which is exactly enough for a record.
    assert(not xa.parse(b'\x00'*16, 2))
    assert(not xa._initialized)

def test_xa_parse_false_positive_at_both_offsets():
    # Both candidate offsets look like an XA record (the signature bytes are
    # 'XA') but neither has all-zero reserved bytes, so both are rejected as
    # SUSP payload that coincidentally contains 'XA'.
    block = b'\x00'*6 + b'XA' + b'\x00'*5 + b'\x01'
    assert(len(block) == 14)

    xa = pycdlib.dr.XARecord()

    # len_fi of 14 puts the second candidate at offset 14, the start of the
    # second copy of the block.
    assert(not xa.parse(block + block, 14))
    assert(not xa._initialized)

def test_dr_compat_properties_with_inode():
    # The backwards-compatibility properties delegate to the Inode when there
    # is one (the no-Inode case returns None and is covered elsewhere).
    pvd = pycdlib.headervd.pvd_factory(b'', b'', 0, 0, 2048, b'', b'', b'', b'', b'', b'', b'', 0.0, b'', False)
    root_dr = pycdlib.dr.DirectoryRecord()
    root_dr.new_root(pvd, 1, 2048, time.time())

    rec = pycdlib.dr.DirectoryRecord()
    rec.new_file(pvd, 4, b'FOO.;1', root_dr, 1, '', b'', False, 0, time.time(), None)

    fp = io.BytesIO(b'foo\n')
    ino = pycdlib.inode.Inode()
    ino.new(4, fp, False, 7)
    rec.inode = ino

    assert(rec.data_fp is fp)
    assert(rec.original_data_location == rec.DATA_IN_EXTERNAL_FP)
    assert(rec.fp_offset == 7)

def test_dr_ne_with_non_directory_record():
    rec = pycdlib.dr.DirectoryRecord()

    assert(rec.__ne__('not a directory record') is NotImplemented)
    # Python falls back to identity comparison, so they are still unequal.
    assert(rec != 'not a directory record')
