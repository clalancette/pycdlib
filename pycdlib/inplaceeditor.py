# Copyright (c) 2015-2026 Chris Lalancette <clalancette@gmail.com>

# This library is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation;
# version 2.1 of the License.

# This library is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.

# You should have received a copy of the GNU Lesser General Public
# License along with this library; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA

"""
In-place editing of files on an existing ISO.

:class:`InPlaceEditor` changes an ISO file on disk directly, rather than
mastering a new ISO the way the :class:`pycdlib.pycdlib.PyCdlib` methods do.
The two styles of editing cannot safely be mixed on one object, so
in-place editing lives on its own class with its own small set of
operations.
"""

import time
from typing import TYPE_CHECKING

from pycdlib import dr
from pycdlib import inode
from pycdlib import pycdlibexception
from pycdlib import udf as udfmod
from pycdlib import utils
from pycdlib.pycdlib import PyCdlib

if TYPE_CHECKING:
    from typing import Any, BinaryIO, IO, List, Literal, Optional, Set, Tuple, Union  # noqa: F401


def _write_volume_descriptors(iso, isofp):
    # type: (PyCdlib, IO[bytes]) -> None
    """
    Write the Primary Volume Descriptor, and the Joliet and Enhanced Volume
    Descriptors if the ISO has them, back to disk.

    Args:
        iso: The PyCdlib object that the ISO is open on.
        isofp: The file object of the ISO, to write to.
    Returns:
        Nothing.
    """
    isofp.seek(iso.pvd.extent_location() * iso.logical_block_size)
    isofp.write(iso.pvd.record())

    if iso.joliet_vd is not None:
        isofp.seek(iso.joliet_vd.extent_location() * iso.logical_block_size)
        isofp.write(iso.joliet_vd.record())

    if iso.enhanced_vd is not None:
        isofp.seek(iso.enhanced_vd.extent_location() * iso.logical_block_size)
        isofp.write(iso.enhanced_vd.record())


def _rewrite_dir_record_extent(iso, isofp, parent):
    # type: (PyCdlib, IO[bytes], dr.DirectoryRecord) -> None
    """
    Rewrite all of `parent`'s child directory records to disk in the
    order pycdlib holds them in memory.  Used by modify_file_in_place
    to avoid relying on per-record offsets that may be wrong if the
    on-disk order doesn't match pycdlib's sorted order (issue #122).

    This function owns the bytes from the start of the parent's
    first extent through parent.data_length.  Any byte in that
    range that the new in-memory layout does not cover with a
    record is zero-padded so that the on-disk parser (which expects
    either a directory record or a zero byte followed by all-zero
    padding to the end of the data block) does not fall off the
    rails on stale bytes from a previous on-disk layout.

    Everything this function emits -- records, inter-extent padding,
    and the trailing pad -- is one contiguous run of bytes starting
    at the parent's first extent, so it is assembled in memory and
    committed with a single seek and a single write.  Writing each
    record individually costs a seek and a write per child, which
    makes an in-place edit of a large directory dominated by
    syscalls (a 4000-child directory took ~4000 of each per edit).

    Args:
        iso: The PyCdlib object that the ISO is open on.
        isofp: The file object of the ISO, to write to.
        parent: The parent DirectoryRecord whose children should be
            written out to disk.
    Returns:
        Nothing.
    """
    lbs = iso.logical_block_size
    first_extent = parent.extent_location()
    dir_extent = first_extent
    offset_in_extent = 0
    parts = []  # type: List[bytes]
    for ch in parent.children:
        recstr = ch.record()
        if offset_in_extent + len(recstr) > lbs:
            # The next record won't fit in the current extent.
            # Zero-pad the rest of this extent before advancing,
            # so any stale bytes from a prior on-disk layout are
            # cleared.
            parts.append(b'\x00' * (lbs - offset_in_extent))
            dir_extent += 1
            offset_in_extent = 0
        parts.append(recstr)
        offset_in_extent += len(recstr)

    # Zero-pad from the end of the last record through the end of
    # parent.data_length.  data_length tracks the in-memory extent
    # span (the writer maintains it through _add_child overflow and
    # remove_child underflow); the on-disk parser will read up to
    # this many bytes, so every byte in that range must be either a
    # valid record or part of the zero-padding tail.
    last_byte = dir_extent * lbs + offset_in_extent
    end_byte = first_extent * lbs + parent.data_length
    if last_byte < end_byte:
        parts.append(b'\x00' * (end_byte - last_byte))

    isofp.seek(first_extent * lbs)
    isofp.write(b''.join(parts))


def _rewrite_subdir_dotdots(iso, isofp, parent):
    # type: (PyCdlib, IO[bytes], dr.DirectoryRecord) -> None
    """
    Patch each subdirectory of `parent` so its on-disk dotdot
    record matches the in-memory dotdot.  Each subdirectory's
    dotdot record carries `parent.data_length` (the "size of the
    parent's directory data extent" field per ISO9660); when
    `_remove_child`'s underflow handler or `_add_child`'s overflow
    handler changes parent.data_length, it updates each
    subdirectory's in-memory dotdot to match -- but those dotdot
    records live in their respective subdirectories' own extents
    on disk, which `modify_file_in_place` does not otherwise
    rewrite.  Without this writeback the on-disk dotdots claim a
    stale parent data_length.  Real parsers don't use the field
    for navigation (they follow dotdot.extent_location and bound
    reads via the grandparent's record of the parent), but the
    on-disk state is spec-inconsistent.

    Idempotent: subdirectories whose in-memory dotdot already
    matches the on-disk bytes get the same bytes written back.

    Args:
        iso: The PyCdlib object that the ISO is open on.
        isofp: The file object of the ISO, to write to.
        parent: The DirectoryRecord whose subdirectories' dotdot
            records should be brought up to date on disk.
    Returns:
        Nothing.
    """
    lbs = iso.logical_block_size
    for subdir in parent._subdir_children:  # pylint: disable=protected-access
        if len(subdir.children) < 2:
            continue
        dot = subdir.children[0]
        dotdot = subdir.children[1]
        # dotdot lives at offset dot.dr_len within subdir's first
        # extent (it is always the second record, right after dot).
        offset = subdir.extent_location() * lbs + dot.dr_len
        isofp.seek(offset)
        isofp.write(dotdot.record())


def _find_record(iso, iso_path=None, rr_path=None, joliet_path=None,
                 udf_path=None):
    # type: (PyCdlib, Optional[str], Optional[str], Optional[str], Optional[str]) -> Union[dr.DirectoryRecord, udfmod.UDFFileEntry]
    """
    Look up the record for a file identified through exactly one of the
    four path namespaces.  Operates on an open :class:`pycdlib.pycdlib.PyCdlib`
    object's internal state; not a public API.
    """
    num_paths = sum(1 for path in (iso_path, rr_path, joliet_path, udf_path)
                    if path is not None)
    if num_paths != 1:
        raise pycdlibexception.PyCdlibInvalidInput("Exactly one of 'iso_path', 'rr_path', 'joliet_path', or 'udf_path' must be passed")

    if udf_path is not None:
        if iso.udf_root is None:
            raise pycdlibexception.PyCdlibInvalidInput('Cannot fetch a udf_path from a non-UDF ISO')
        (ident_unused, udf_child) = iso._find_udf_record(utils.normpath(udf_path))  # pylint: disable=protected-access
        if udf_child is None:
            # The File Identifier points at a File Entry that is all
            # zeros, so there is no record to work with.
            raise pycdlibexception.PyCdlibInvalidInput('Cannot edit an empty UDF File Entry in place')
        return udf_child
    if joliet_path is not None:
        if iso.joliet_vd is None:
            raise pycdlibexception.PyCdlibInvalidInput('Cannot fetch a joliet_path from a non-Joliet ISO')
        return iso._find_joliet_record(iso._normalize_joliet_path(joliet_path))  # pylint: disable=protected-access
    if rr_path is not None:
        if not iso.rock_ridge:
            raise pycdlibexception.PyCdlibInvalidInput('Cannot fetch a rr_path from a non-Rock Ridge ISO')
        return iso._find_rr_record(utils.normpath(rr_path))  # pylint: disable=protected-access

    # num_paths == 1 and the other three are None, so iso_path is set;
    # mypy can't see that through the counting check above.
    return iso._find_iso_record(utils.normpath(iso_path))  # type: ignore[arg-type]  # pylint: disable=protected-access


def _do_modify_file_in_place(iso, isofp, fp, length, iso_path=None,
                             rr_path=None, joliet_path=None, udf_path=None):
    # type: (PyCdlib, IO[bytes], BinaryIO, int, Optional[str], Optional[str], Optional[str], Optional[str]) -> None
    """
    Implementation of in-place modification of a file's bytes.  Operates
    on an open :class:`pycdlib.pycdlib.PyCdlib` object's internal state; not a
    public API.  Used by both :class:`InPlaceEditor` and the deprecated
    :meth:`pycdlib.pycdlib.PyCdlib.modify_file_in_place` wrapper.

    The constraints documented on the public-facing wrappers apply here:
    the path must identify an existing file, not a directory, and the new
    content cannot occupy more extents than the old content.  Exactly one
    of iso_path, rr_path, joliet_path, or udf_path identifies the file;
    whichever view it is found through, every record linked to the
    file's Inode (ISO9660, Joliet, and UDF) is updated.
    """
    if not iso._initialized:  # pylint: disable=protected-access
        raise pycdlibexception.PyCdlibInvalidInput('This object is not initialized; call either open() or new() to create an ISO')

    if hasattr(isofp, 'mode') and not isofp.mode.startswith(('r+', 'w', 'a', 'rb+')):
        raise pycdlibexception.PyCdlibInvalidInput('To modify a file in place, the original ISO must have been opened in a write mode (r+, w, or a)')

    child = _find_record(iso, iso_path, rr_path, joliet_path, udf_path)

    old_num_extents = utils.ceiling_div(child.get_data_length(),
                                        iso.logical_block_size)
    new_num_extents = utils.ceiling_div(length, iso.logical_block_size)

    # Growing the file's extent count is rejected: the next on-disk
    # extent belongs to whatever sits after this file in the volume
    # layout, and writing into it would corrupt that data.  Shrinking
    # is allowed -- the orphaned extents inside the file's original
    # allocation get zeroed below so we don't leak the old content.
    if new_num_extents > old_num_extents:
        raise pycdlibexception.PyCdlibInvalidInput('When modifying a file in-place, the number of extents for a file cannot grow!')

    if not child.is_file():
        raise pycdlibexception.PyCdlibInvalidInput('Cannot modify a directory with modify_file_in_place')

    if child.inode is None:
        raise pycdlibexception.PyCdlibInternalError('Child file found without inode')

    child.inode.update_fp(fp, length)

    # The file's on-disk extent allocation does not change: even on a
    # shrink, the orphaned extents stay part of the volume (just
    # unreferenced).  So we deliberately do not adjust PVD or Joliet
    # space_size here -- decreasing them would tell the parser the
    # volume is smaller than it is, truncating any file laid out past
    # the file we just shrunk.

    # If we made it here, we have successfully updated all of the in-memory
    # metadata.  Now we can go and modify the on-disk file.

    _write_volume_descriptors(iso, isofp)

    # The UDF anchors, descriptors, and partition length aren't
    # affected -- the file's on-disk extent allocation is unchanged.
    # Only the UDF File Entry's data_length needs updating, which we
    # handle below alongside the ISO9660/Joliet records.

    # Write out the actual file contents.  Seek via the Inode rather than
    # the record we looked up: for a UDF File Entry, extent_location() is
    # the entry's own extent, not the data's, and writing there would
    # clobber the File Entry.
    isofp.seek(child.inode.extent_location() * iso.logical_block_size)
    with inode.InodeOpenData(child.inode, iso.logical_block_size) as (data_fp, data_len):
        utils.copy_data(data_len, iso.logical_block_size, data_fp, isofp)
        utils.zero_pad(isofp, data_len, iso.logical_block_size)

    # If the new content uses fewer extents than the old, the file's
    # original allocation still holds the tail of the old content past
    # the new (now shorter) data length.  Zero those orphaned extents
    # so we don't leak the old data into the volume.
    if new_num_extents < old_num_extents:
        orphan_extents = old_num_extents - new_num_extents
        isofp.write(b'\x00' * (orphan_extents * iso.logical_block_size))

    # Finally update the directory record entries that reference this
    # file with the new length.  For UDF the file entry has its own
    # extent, so we can write it directly.  For ISO9660/Joliet the
    # record lives inside its parent's directory extent; we used to
    # compute that record's byte offset from extents_to_here /
    # offset_to_here (which reflect pycdlib's in-memory sorted order
    # of children), but the on-disk order doesn't always match the
    # sorted order -- writing to the computed offset then corrupts
    # whichever sibling actually sits at that on-disk position
    # (issue #122).  Rewrite the parent's full child list instead.
    #
    # Rewriting a directory writes all of its records, and several links to
    # the file can be in the same directory, so give every record its new
    # length before writing any of them.
    for record, is_pvd_unused in child.inode.linked_records:
        if isinstance(record, (dr.DirectoryRecord, udfmod.UDFFileEntry)):
            record.set_data_length(length)

    rewritten_parents = set()  # type: set
    for record, is_pvd_unused in child.inode.linked_records:
        if isinstance(record, dr.DirectoryRecord):
            if record.parent is None:
                raise pycdlibexception.PyCdlibInternalError('Modifying file with empty parent')
            # Walk up the parent chain, rewriting each ancestor's
            # extent.  The immediate parent's rewrite captures the
            # modified file's new data_length; each higher
            # ancestor's rewrite captures the data_length of its
            # child (which may have shrunk via _remove_child's
            # underflow handler when a sibling was removed).
            # Without the up-walk, an in-memory data_length change
            # never reaches the on-disk record that the parser
            # uses to bound the data extent, and the parser reads
            # stale bytes from a dropped extent.  We stop at the
            # root: the root's data_length lives in the PVD's
            # root_directory_record, which is already written out
            # earlier in this function.
            node = record.parent  # type: Optional[dr.DirectoryRecord]
            while node is not None and id(node) not in rewritten_parents:
                rewritten_parents.add(id(node))
                _rewrite_dir_record_extent(iso, isofp, node)
                # Each subdirectory of `node` has a dotdot record
                # (in its own extent) whose data_length carries
                # node.data_length.  _add_child / _remove_child
                # keep those dotdots in sync in memory, but the
                # bytes on disk haven't been touched unless we
                # rewrite them here.
                _rewrite_subdir_dotdots(iso, isofp, node)
                node = node.parent
        elif isinstance(record, udfmod.UDFFileEntry):
            abs_offset = record.extent_location() * iso.logical_block_size
            isofp.seek(abs_offset)
            isofp.write(record.record())
        else:
            # This should never happen
            raise pycdlibexception.PyCdlibInternalError('Invalid record type')


def _rewrite_udf_dir(iso, isofp, parent, old_length):
    # type: (PyCdlib, IO[bytes], udfmod.UDFFileEntry, int) -> None
    """
    Rewrite the File Identifier Descriptors of a UDF directory, and the
    directory's File Entry, to disk.  The descriptors are written one after
    the other from the start of the directory's extent, so the space that
    a removed descriptor took up is closed; what is left over of the
    ``old_length`` bytes that the directory used to take up is zeroed.
    Nothing outside of the directory's extent and its File Entry is touched.
    """
    lbs = iso.logical_block_size
    part_start = iso.udf_main_descs.partitions[0].part_start_location
    first_extent = part_start + parent.alloc_descs[0].log_block_num

    # A File Identifier Descriptor may span a block boundary, and its tag
    # records the block that it starts in.  The ones after a removed
    # descriptor have moved, so assign all of them again.
    parts = []  # type: List[bytes]
    length = 0
    for fi_desc in parent.fi_descs.values():
        extent = first_extent + length // lbs
        fi_desc.set_extent_location(extent, extent - part_start)
        rec = fi_desc.record()
        parts.append(rec)
        length += len(rec)

    old_end = utils.ceiling_div(old_length, lbs) * lbs
    parts.append(b'\x00' * (old_end - length))

    isofp.seek(first_extent * iso.logical_block_size)
    isofp.write(b''.join(parts))

    isofp.seek(parent.extent_location() * iso.logical_block_size)
    isofp.write(parent.record())


def _do_rm_file(iso, isofp, iso_path=None, rr_path=None, joliet_path=None,
                udf_path=None):
    # type: (PyCdlib, IO[bytes], Optional[str], Optional[str], Optional[str], Optional[str]) -> None
    """
    Implementation of in-place file removal.  Operates on an open
    :class:`pycdlib.pycdlib.PyCdlib` object's internal state; not a public API.
    Used by :meth:`InPlaceEditor.rm_file`.

    Removes the file's record from every tree the file is linked into
    (ISO9660, Joliet, and UDF) and rewrites the affected parent
    directories on disk.  The file's data extent, and its UDF File Entry,
    stay as orphaned bytes inside the volume -- PVD ``space_size`` and the
    UDF partition length are not adjusted because the on-disk extent
    allocation doesn't change.

    Refuses on:
     - Directories.
     - Files referenced by El Torito (the boot catalog itself or any
       boot image entry).
     - Files in a UDF directory that is not stored in a single extent.
    """
    if not iso._initialized:  # pylint: disable=protected-access
        raise pycdlibexception.PyCdlibInvalidInput('This object is not initialized; call either open() or new() to create an ISO')

    if hasattr(isofp, 'mode') and not isofp.mode.startswith(('r+', 'w', 'a', 'rb+')):
        raise pycdlibexception.PyCdlibInvalidInput('To modify a file in place, the original ISO must have been opened in a write mode (r+, w, or a)')

    child = _find_record(iso, iso_path, rr_path, joliet_path, udf_path)

    # A Rock Ridge symlink is a file as far as its Directory Record goes, but
    # a UDF symlink has a file type of its own.
    if not child.is_file() and not (isinstance(child, udfmod.UDFFileEntry) and child.is_symlink()):
        raise pycdlibexception.PyCdlibInvalidInput('Cannot remove a directory with rm_file')

    if iso.eltorito_boot_catalog is not None:
        if any(id(child) == id(rec) for rec in iso.eltorito_boot_catalog.dirrecords):
            raise pycdlibexception.PyCdlibInvalidInput("Cannot remove a file that is the El Torito boot catalog; use PyCdlib.rm_eltorito + write_fp() to produce a new ISO instead")
        if child.inode is not None:
            # The PyCdlib check's error message recommends rm_eltorito or
            # rm_hard_link, neither of which exists on InPlaceEditor, so
            # re-raise with advice that applies to in-place editing.
            try:
                iso._check_inode_against_eltorito(child.inode)  # pylint: disable=protected-access
            except pycdlibexception.PyCdlibInvalidInput:
                raise pycdlibexception.PyCdlibInvalidInput("Cannot remove a file that is an El Torito boot image; use PyCdlib.rm_eltorito + write_fp() to produce a new ISO instead") from None

    # Collect each linked record and its parent before removal -- the
    # removal takes the record out of inode.linked_records as it goes, so
    # we snapshot the list up front and track which parents are affected.
    # A file without an Inode (a zero-length file that was parsed) is not
    # linked to its records in the other trees, so only the record that
    # was looked up is removed.  Everything that can be refused is refused
    # here, before anything is changed.
    if child.inode is None:
        records = [child]  # type: List[Any]
    else:
        records = [record for record, is_pvd_unused in child.inode.linked_records]

    dr_parents = []  # type: List[Optional[dr.DirectoryRecord]]
    udf_parents = []  # type: List[Tuple[udfmod.UDFFileEntry, int]]
    seen_parents = set()  # type: Set[int]
    for record in records:
        if isinstance(record, dr.DirectoryRecord):
            if id(record.parent) not in seen_parents:
                seen_parents.add(id(record.parent))
                dr_parents.append(record.parent)
        elif isinstance(record, udfmod.UDFFileEntry):
            if record.parent is None:
                raise pycdlibexception.PyCdlibInternalError('Cannot remove a UDF record with no parent')
            if id(record.parent) not in seen_parents:
                # _rewrite_udf_dir writes the whole directory out as one
                # extent outside of its File Entry.
                if len(record.parent.alloc_descs) != 1 or isinstance(record.parent.alloc_descs[0], udfmod.UDFInlineAD):
                    raise pycdlibexception.PyCdlibInvalidInput('InPlaceEditor.rm_file only supports UDF directories that are stored in a single extent; use PyCdlib.rm_file + write_fp() to produce a new ISO instead')
                seen_parents.add(id(record.parent))
                # Remember how much of the extent the directory takes up
                # now, so that all of it can be rewritten afterwards.
                udf_parents.append((record.parent,
                                    record.parent.alloc_descs[0].extent_length))
        else:
            raise pycdlibexception.PyCdlibInternalError('Unsupported linked record type for in-place rm_file')

    # Remove from the in-memory tree.  _rm_dr_link and _rm_udf_link do the
    # per-record bookkeeping (remove from the parent, remove from
    # inode.linked_records, drop the inode when no more references remain,
    # walk data_continuation chains for multi-extent files).  The sizes
    # that they return are ignored, since nothing on disk moves.
    for record in records:
        # Removing a file takes its Associated File with it.  If the two
        # share their data, the Associated File is on this list as well,
        # and it may be gone by the time it comes up.
        if record.inode is not None and all(link is not record for link, is_pvd_unused in record.inode.linked_records):
            continue

        if isinstance(record, udfmod.UDFFileEntry):
            iso._rm_udf_link(record)  # pylint: disable=protected-access
        else:
            iso._rm_dr_link(record)  # pylint: disable=protected-access

    # Commit the change to disk.  Rewrite each affected parent's
    # directory extent (the existing _rewrite_dir_record_extent
    # zero-pads trailing bytes so the removed record's tail doesn't
    # leak through), then walk up each parent's ancestor chain to
    # propagate any data_length shrinkage from _remove_child's
    # underflow handler.
    rewritten = set()  # type: set
    for parent in dr_parents:
        node = parent  # type: Optional[dr.DirectoryRecord]
        while node is not None and id(node) not in rewritten:
            rewritten.add(id(node))
            _rewrite_dir_record_extent(iso, isofp, node)
            _rewrite_subdir_dotdots(iso, isofp, node)
            node = node.parent

    # Write the updated PVDs and Joliet VD back to disk.  The on-disk
    # space_size is unchanged (the data extent is orphaned, not
    # freed) but other fields embedded in the VDs -- the root
    # directory record's data_length, for instance -- may have shifted
    # if the up-walk reached root.
    if iso.enhanced_vd is not None:
        iso.enhanced_vd.copy_sizes(iso.pvd)
    _write_volume_descriptors(iso, isofp)

    # Now the UDF side.  A UDF directory only says how long it is in its
    # own File Entry, so unlike ISO9660 there is nothing to walk up to.
    for udf_parent, old_length in udf_parents:
        _rewrite_udf_dir(iso, isofp, udf_parent, old_length)

    # Removing a File Identifier Descriptor took the file out of the count
    # of files in the Logical Volume Integrity Descriptor.
    if udf_parents and iso.udf_logical_volume_integrity is not None:
        isofp.seek(iso.udf_logical_volume_integrity.extent_location() * iso.logical_block_size)
        isofp.write(iso.udf_logical_volume_integrity.record())


def _do_add_fp(iso, isofp, data_source, length, manage_fp, iso_path,
               rr_name=None, joliet_path=None, file_mode=None):
    # type: (PyCdlib, IO[bytes], Union[BinaryIO, str], int, bool, str, Optional[str], Optional[str], Optional[int]) -> None
    """
    Implementation of in-place file addition.  Operates on an open
    :class:`pycdlib.pycdlib.PyCdlib` object's internal state; not a public API.
    Used by :meth:`InPlaceEditor.add_fp` and :meth:`InPlaceEditor.add_file`.

    The new file's data extent is allocated at the current end of the
    ISO (``pvd.space_size``), so the on-disk file grows by exactly the
    space the new content needs.  The new file's directory record is
    inserted into the parent's existing extent on disk; the parent
    extent must have enough slack to hold one more record.

    Refuses on:
     - UDF or El Torito ISOs.
     - A target path whose parent's directory extent would need to
       grow to fit the new record (would require relocating the parent,
       cascading layout changes).
     - Rock Ridge metadata that would require allocating a new
       Continuation Entry (CE) block -- this happens when the SUSP
       fields don't fit inside the directory record (e.g., very long
       ``rr_name``).  Short-name Rock Ridge is supported.
    """
    if not iso._initialized:  # pylint: disable=protected-access
        raise pycdlibexception.PyCdlibInvalidInput('This object is not initialized; call either open() or new() to create an ISO')

    if hasattr(isofp, 'mode') and not isofp.mode.startswith(('r+', 'w', 'a', 'rb+')):
        raise pycdlibexception.PyCdlibInvalidInput('To modify a file in place, the original ISO must have been opened in a write mode (r+, w, or a)')

    if iso.udf_root is not None:
        raise pycdlibexception.PyCdlibInvalidInput('InPlaceEditor.add_fp does not support UDF ISOs yet; use PyCdlib.add_fp + write_fp() to produce a new ISO instead')
    if iso.eltorito_boot_catalog is not None:
        raise pycdlibexception.PyCdlibInvalidInput('InPlaceEditor.add_fp does not support El Torito ISOs yet; use PyCdlib.add_fp + write_fp() to produce a new ISO instead')

    # Rock Ridge: rr_name must be present iff the ISO is Rock Ridge,
    # matching PyCdlib.add_fp's contract.
    if iso.rock_ridge and rr_name is None:
        raise pycdlibexception.PyCdlibInvalidInput('Must specify an rr_name when adding a file to a Rock Ridge ISO')
    if not iso.rock_ridge and rr_name is not None:
        raise pycdlibexception.PyCdlibInvalidInput('Cannot specify an rr_name on a non-Rock-Ridge ISO')

    # Resolve the ISO9660 path's parent and leaf name.
    iso_path_bytes = utils.normpath(iso_path)
    (iso_name, iso_parent) = iso._iso_name_and_parent_from_path(iso_path_bytes)  # pylint: disable=protected-access

    # Resolve the Joliet path's parent and leaf name (if provided).
    joliet_parent = None  # type: Optional[dr.DirectoryRecord]
    joliet_name = None  # type: Optional[bytes]
    if joliet_path is not None:
        if iso.joliet_vd is None:
            raise pycdlibexception.PyCdlibInvalidInput('Cannot use joliet_path on a non-Joliet ISO')
        joliet_path_bytes = iso._normalize_joliet_path(joliet_path)  # pylint: disable=protected-access
        (joliet_name, joliet_parent) = iso._joliet_name_and_parent_from_path(joliet_path_bytes)  # pylint: disable=protected-access

    # Reserve the new file's data extent at the current end of the ISO.
    new_data_extent = iso.pvd.space_size

    # Default Rock Ridge file mode matches PyCdlib's add_fp default
    # for managed-fp callers (regular file, r--r--r--).
    if file_mode is None:
        fmode = 0o0100444 if iso.rock_ridge else 0
    else:
        fmode = file_mode

    # Create the shared Inode that backs every linked record.
    ino = inode.Inode()
    ino.new(length, data_source, manage_fp, 0)
    ino.set_extent_location(new_data_extent)

    # Create the ISO9660 directory record.  For a Rock Ridge ISO we
    # pass the version and rr_name through so the SUSP entries land in
    # the record; for a plain ISO9660 ISO we pass empty placeholders.
    rr_version = iso.rock_ridge if iso.rock_ridge else ''
    rr_name_bytes = rr_name.encode('utf-8') if rr_name is not None else b''

    new_iso_rec = dr.DirectoryRecord()
    new_iso_rec.new_file(iso.pvd, length, iso_name, iso_parent,
                         iso.pvd.sequence_number(),
                         rr_version, rr_name_bytes, iso.xa, fmode,
                         time.time(), None)
    new_iso_rec.set_data_location(new_data_extent, 0)
    new_iso_rec.inode = ino

    # If Rock Ridge couldn't fit all its SUSP fields inline, the
    # record now has a CE (Continuation Entry) referencing a separate
    # block.  In-place add can't grow the on-disk RR CE allocation, so
    # we refuse the add up front.  Catch this *before* mutating the
    # parent so there's nothing to roll back.
    if new_iso_rec.rock_ridge is not None and new_iso_rec.rock_ridge.dr_entries.ce_record is not None:
        raise pycdlibexception.PyCdlibInvalidInput("Adding this file requires a Rock Ridge Continuation Entry (CE) block, which in-place add cannot allocate; use PyCdlib.add_fp + write_fp() to produce a new ISO instead")

    iso_overflowed = iso_parent.add_child(new_iso_rec, iso.logical_block_size)
    if iso_overflowed:
        iso_parent.remove_child(new_iso_rec, new_iso_rec.index_in_parent, iso.logical_block_size)
        raise pycdlibexception.PyCdlibInvalidInput("Adding this file would overflow the parent directory's extent; use PyCdlib.add_fp + write_fp() to produce a new ISO instead")
    ino.linked_records.append((new_iso_rec, True))

    # Joliet record, if requested.  Same overflow check.
    if joliet_parent is not None and iso.joliet_vd is not None and joliet_name is not None:
        new_joliet_rec = dr.DirectoryRecord()
        new_joliet_rec.new_file(iso.joliet_vd, length, joliet_name, joliet_parent,
                                iso.joliet_vd.sequence_number(),
                                '', b'', False, 0, time.time(), None)
        new_joliet_rec.set_data_location(new_data_extent, 0)
        new_joliet_rec.inode = ino

        joliet_overflowed = joliet_parent.add_child(new_joliet_rec, iso.logical_block_size)
        if joliet_overflowed:
            joliet_parent.remove_child(new_joliet_rec, new_joliet_rec.index_in_parent, iso.logical_block_size)
            # Roll the ISO9660 side back too so the failure is atomic.
            iso_parent.remove_child(new_iso_rec, new_iso_rec.index_in_parent, iso.logical_block_size)
            ino.linked_records.remove((new_iso_rec, True))
            raise pycdlibexception.PyCdlibInvalidInput("Adding this file would overflow the Joliet parent directory's extent; use PyCdlib.add_fp + write_fp() to produce a new ISO instead")
        ino.linked_records.append((new_joliet_rec, False))

    # The in-memory tree update succeeded; register the inode.
    iso.inodes.append(ino)

    # Grow PVD / Joliet / Enhanced VD space_size to cover the new
    # file's data extent.  These take bytes and round up internally.
    iso.pvd.add_to_space_size(length)
    if iso.joliet_vd is not None:
        iso.joliet_vd.add_to_space_size(length)
    if iso.enhanced_vd is not None:
        iso.enhanced_vd.copy_sizes(iso.pvd)

    # Commit to disk: write the file data at the reserved extent.
    isofp.seek(new_data_extent * iso.logical_block_size)
    if isinstance(data_source, str):
        with open(data_source, 'rb') as fp:
            utils.copy_data(length, iso.logical_block_size, fp, isofp)
    else:
        utils.copy_data(length, iso.logical_block_size, data_source, isofp)
    utils.zero_pad(isofp, length, iso.logical_block_size)

    # Rewrite each affected parent's directory extent on disk so the
    # new record becomes visible to a future parser.
    _rewrite_dir_record_extent(iso, isofp, iso_parent)
    _rewrite_subdir_dotdots(iso, isofp, iso_parent)
    if joliet_parent is not None:
        _rewrite_dir_record_extent(iso, isofp, joliet_parent)
        _rewrite_subdir_dotdots(iso, isofp, joliet_parent)

    # Write the updated PVD / Joliet VD / Enhanced VD back so the
    # bumped space_size lands on disk.
    _write_volume_descriptors(iso, isofp)


class InPlaceEditor:
    """
    Context manager for editing files in place on an existing ISO.

    Open the ISO, modify one or more files in place, and close.  The
    new content is written to the *original* ISO file -- there is no
    separate output file the way ``write_fp`` produces.
    """

    __slots__ = ('_iso', '_fp')

    def __init__(self, filename, mode='rb+'):
        # type: (str, str) -> None
        """
        Open `filename` for in-place editing.

        Args:
            filename: The local filesystem path to the ISO file to edit.
            mode: The mode to open the ISO file in.  Must permit writing;
                defaults to ``'rb+'``.
        Returns:
            Nothing.
        """
        # The editor writes to the file itself, so it holds on to it rather
        # than having the PyCdlib object open it.
        self._fp = open(filename, mode)  # pylint: disable=consider-using-with,unspecified-encoding
        self._iso = PyCdlib()
        try:
            # The mode is the caller's, so mypy cannot tell that this is a
            # binary file.  PyCdlib refuses one that is not.
            self._iso.open_fp(self._fp)  # type: ignore[arg-type]
        except Exception:
            self._fp.close()
            raise

    def __enter__(self):
        # type: () -> InPlaceEditor
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        # type: (object, object, object) -> Literal[False]
        try:
            self._iso.close()
        finally:
            self._fp.close()
        return False  # don't suppress exceptions

    def modify_file(self, fp, length, iso_path=None, rr_path=None,
                    joliet_path=None, udf_path=None):
        # type: (BinaryIO, int, Optional[str], Optional[str], Optional[str], Optional[str]) -> None
        """
        Replace the bytes of an existing file on the ISO with new content.

        Constraints:
         - The path must identify an existing file, not a directory, and
           exactly one of iso_path, rr_path, joliet_path, or udf_path must
           be given to identify it.  The file is looked up through that one view;
           every other view of the same file (ISO9660, Rock Ridge,
           Joliet, UDF) is updated as well, since they all share the
           underlying data.
         - The new content cannot occupy more extents than the old
           content.  Within that ceiling the new length is free: a
           file currently sized to N extents may be replaced with any
           content from 0 bytes up through N*logical_block_size bytes.
           Shrinking past an extent boundary zeroes the orphaned
           extents inside the file's original on-disk allocation.

        Args:
            fp: A file-like object containing the new contents.
            length: The length of the new contents.
            iso_path: The ISO9660 absolute path identifying the file.
            rr_path: The Rock Ridge absolute path identifying the file.
            joliet_path: The Joliet absolute path identifying the file.
            udf_path: The UDF absolute path identifying the file.
        Returns:
            Nothing.
        """
        _do_modify_file_in_place(self._iso, self._fp, fp, length,
                                 iso_path=iso_path, rr_path=rr_path,
                                 joliet_path=joliet_path, udf_path=udf_path)

    def rm_file(self, iso_path=None, rr_path=None, joliet_path=None,
                udf_path=None):
        # type: (Optional[str], Optional[str], Optional[str], Optional[str]) -> None
        """
        Remove a file from the ISO in place.

        The file's record is removed from every tree the file is
        linked into (ISO9660, Joliet, and UDF) and the affected parent
        directories are rewritten on disk.  The file's data extent, and
        its UDF File Entry, stay as orphaned bytes inside the volume --
        the volume's on-disk size doesn't shrink.

        The trees are tied together by the file's data extent, and a
        zero-byte file or a symlink has none.  One of those therefore only
        has its entry in the tree it was looked up through removed, so
        this method must be called once per tree to remove it completely.

        Constraints:
         - The path must identify an existing file, not a directory, and
           exactly one of iso_path, rr_path, joliet_path, or udf_path must
           be given to identify it.  The file is looked up through that
           one view; every other view of the same file is removed as well.
         - The file must not be the El Torito boot catalog or a boot image.
         - On a UDF ISO, the UDF directory that the file is in must be
           stored in a single extent, which is how PyCdlib and most
           other tools write them.

        Args:
            iso_path: The ISO9660 absolute path identifying the file.
            rr_path: The Rock Ridge absolute path identifying the file.
            joliet_path: The Joliet absolute path identifying the file.
            udf_path: The UDF absolute path identifying the file.
        Returns:
            Nothing.
        """
        _do_rm_file(self._iso, self._fp, iso_path=iso_path, rr_path=rr_path,
                    joliet_path=joliet_path, udf_path=udf_path)

    def add_fp(self, fp, length, iso_path, rr_name=None, joliet_path=None,
               file_mode=None):
        # type: (BinaryIO, int, str, Optional[str], Optional[str], Optional[int]) -> None
        """
        Add a new file to the ISO in place, reading the content from
        a file-like object.

        The new file's data extent is appended to the end of the ISO
        (the underlying file on disk grows by the rounded-up content
        length).  The directory record is inserted into the parent's
        existing extent on disk.

        Constraints:
         - The ISO must not be a UDF or El Torito ISO.
         - ``rr_name`` must be provided on a Rock Ridge ISO and omitted
           otherwise.  It can be at most about 130 characters; longer
           names cannot be added in place.
         - The target's parent directory must already exist on the ISO.
         - The parent's directory extent must have enough slack to
           hold one more record; if not, this raises and you must use
           :meth:`pycdlib.pycdlib.PyCdlib.add_fp` + ``write_fp`` instead.
         - The caller is responsible for keeping ``fp`` open for the
           lifetime of this editor (until the with-block exits).

        Args:
            fp: A file-like object containing the new file's content.
            length: The length of the new content.
            iso_path: The ISO9660 absolute path identifying where to
                insert the file.
            rr_name: Rock Ridge name; required on Rock Ridge ISOs and
                rejected on non-Rock-Ridge ISOs.
            joliet_path: The Joliet absolute path; if provided, a Joliet
                directory record is also inserted.
            file_mode: File-mode bits (Rock Ridge only).
        Returns:
            Nothing.
        """
        _do_add_fp(self._iso, self._fp, fp, length, False, iso_path,
                   rr_name=rr_name,
                   joliet_path=joliet_path,
                   file_mode=file_mode)

    def add_file(self, filename, iso_path, rr_name=None, joliet_path=None,
                 file_mode=None):
        # type: (str, str, Optional[str], Optional[str], Optional[int]) -> None
        """
        Add a new file to the ISO in place, reading the content from
        a file on the local filesystem.  PyCdlib is responsible for
        opening and closing ``filename``.

        The constraints listed for :meth:`add_fp` apply here as well.

        Args:
            filename: The local filename whose content becomes the new
                file's content on the ISO.
            iso_path: The ISO9660 absolute path identifying where to
                insert the file.
            rr_name: Rock Ridge name; required on Rock Ridge ISOs and
                rejected on non-Rock-Ridge ISOs.
            joliet_path: The Joliet absolute path; if provided, a Joliet
                directory record is also inserted.
            file_mode: File-mode bits (Rock Ridge only).
        Returns:
            Nothing.
        """
        import os  # pylint: disable=import-outside-toplevel
        _do_add_fp(self._iso, self._fp, filename, os.stat(filename).st_size,
                   True, iso_path,
                   rr_name=rr_name,
                   joliet_path=joliet_path,
                   file_mode=file_mode)
