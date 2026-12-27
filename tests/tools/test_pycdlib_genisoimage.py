import os
import shutil
import subprocess
import sys

import pytest

pycdlib_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
pycdlib_exe = os.path.join(pycdlib_root, 'tools', 'pycdlib-genisoimage')


def find_executable(executable):
    paths = os.environ['PATH'].split(os.pathsep)

    if os.path.isfile(executable):
        return executable
    else:
        for p in paths:
            f = os.path.join(p, executable)
            if os.path.isfile(f):
                return f
    return None


# These tests compare pycdlib-genisoimage against the real genisoimage.  There
# is no genisoimage for Windows, so skip those tests there.  Everywhere else it
# is required, so that a missing or broken genisoimage makes the tests fail
# rather than silently not run.
needs_genisoimage = pytest.mark.skipif(sys.platform == 'win32' and shutil.which('genisoimage') is None,
                                       reason='genisoimage not installed')


class ProcessException(Exception):
    def __init__(self, msg):
        Exception.__init__(self, msg)


def run_process(cmdline):
    if not 'LD_LIBRARY_PATH' in os.environ:
        os.environ['LD_LIBRARY_PATH'] = ''

    process = subprocess.Popen(cmdline,
                               env={
                                   'LD_LIBRARY_PATH': os.environ['LD_LIBRARY_PATH'],
                                   'PATH': os.environ['PATH'],
                                   'PYTHONPATH': pycdlib_root,
                               },
                               stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE)

    out, err = process.communicate()

    ret = process.wait()
    if ret != 0:
        raise ProcessException('Process failed: %s\n%s' % (out, err))

    return out, err


@pytest.mark.skipif(find_executable('isosize') is None or
                    find_executable('isovfy') is None,
                    reason='isosize not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_nofiles(tmpdir):
    # First set things up, and generate the ISO with genisoimage.
    indir = tmpdir.mkdir('nofiles')
    outfile = str(indir) + '.iso'

    def _do_test(binary):
        run_process([binary, '-v', '-iso-level', '1', '-no-pad', '-o',
                     str(outfile), str(indir)])
        run_process(['isovfy', str(outfile)])
        out, err = run_process(['isosize', str(outfile)])
        size = int(out.strip())
        assert(size == 49152)

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isosize') is None or
                    find_executable('isovfy') is None or
                    find_executable('iso-read') is None,
                    reason='isosize not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_onedir(tmpdir):
    # First set things up, and generate the ISO with genisoimage.
    indir = tmpdir.mkdir('onedir')
    outfile = str(indir) + '.iso'
    dir1 = indir.mkdir('dir1')
    with open(os.path.join(str(dir1), 'foo'), 'wb') as outfp:
        outfp.write(b'foo\n')

    def _do_test(binary):
        run_process([binary, '-v', '-iso-level', '1', '-no-pad', '-o',
                     str(outfile), str(indir)])
        run_process(['isovfy', str(outfile)])
        out, err = run_process(['isosize', str(outfile)])
        genisoimage_size = int(out.strip())
        assert(genisoimage_size == 53248)
        foocheck = os.path.join(str(tmpdir), 'foocheck')
        out, err = run_process(['iso-read', '-i', str(outfile), '-e', 'dir1/foo', '-o', foocheck])
        with open(foocheck, 'rb') as infp:
            assert(infp.read() == b'foo\n')

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isosize') is None or
                    find_executable('isovfy') is None or
                    find_executable('iso-read') is None,
                    reason='isosize not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_onefile(tmpdir):
    # First set things up, and generate the ISO with genisoimage.
    indir = tmpdir.mkdir('onedir')
    outfile = str(indir) + '.iso'
    with open(os.path.join(str(indir), 'foo'), 'wb') as outfp:
        outfp.write(b'foo\n')

    def _do_test(binary):
        run_process([binary, '-v', '-iso-level', '1', '-no-pad', '-o',
                     str(outfile), str(indir)])
        run_process(['isovfy', str(outfile)])
        out, err = run_process(['isosize', str(outfile)])
        genisoimage_size = int(out.strip())
        assert(genisoimage_size == 51200)
        foocheck = os.path.join(str(tmpdir), 'foocheck')
        out, err = run_process(['iso-read', '-i', str(outfile), '-e', 'foo', '-o', foocheck])
        with open(foocheck, 'rb') as infp:
            assert(infp.read() == b'foo\n')

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isosize') is None or
                    find_executable('isovfy') is None or
                    find_executable('iso-read') is None,
                    reason='isosize not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_file_cmdline(tmpdir):
    # First set things up, and generate the ISO with genisoimage.
    indir = tmpdir.mkdir('onedir')
    outfile = str(indir) + '.iso'
    foofile = os.path.join(str(indir), 'foo')
    with open(foofile, 'wb') as outfp:
        outfp.write(b'foo\n')

    def _do_test(binary):
        run_process([binary, '-v', '-iso-level', '1', '-no-pad', '-o',
                     str(outfile), foofile])
        run_process(['isovfy', str(outfile)])
        out, err = run_process(['isosize', str(outfile)])
        genisoimage_size = int(out.strip())
        assert(genisoimage_size == 51200)
        foocheck = os.path.join(str(tmpdir), 'foocheck')
        out, err = run_process(['iso-read', '-i', str(outfile), '-e', 'foo', '-o', foocheck])
        with open(foocheck, 'rb') as infp:
            assert(infp.read() == b'foo\n')

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isosize') is None or
                    find_executable('isovfy') is None or
                    find_executable('iso-read') is None,
                    reason='isosize not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_boot_file_cmdline(tmpdir):
    # First set things up, and generate the ISO with genisoimage.
    indir = tmpdir.mkdir('onedir')
    outfile = str(indir) + '.iso'
    bootfile = os.path.join(str(indir), 'boot')
    with open(bootfile, 'wb') as outfp:
        outfp.write(b'boot\n')

    def _do_test(binary):
        run_process([binary, '-v', '-iso-level', '1', '-no-pad', '-b', 'boot',
                     '-c', 'boot.cat', '-no-emul-boot', '-o', str(outfile),
                     bootfile])
        run_process(['isovfy', str(outfile)])
        out, err = run_process(['isosize', str(outfile)])
        genisoimage_size = int(out.strip())
        assert(genisoimage_size == 55296)
        bootcheck = os.path.join(str(tmpdir), 'bootcheck')
        out, err = run_process(['iso-read', '-i', str(outfile), '-e', 'boot', '-o', bootcheck])
        with open(bootcheck, 'rb') as infp:
            assert(infp.read() == b'boot\n')

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@needs_genisoimage
def test_pycdlib_genisoimage_bootfile_bad(tmpdir):
    # First set things up, and generate the ISO with genisoimage.
    indir = tmpdir.mkdir('onedir')
    outfile = str(indir) + '.iso'

    def _do_test(binary):
        try:
            run_process([binary, '-v', '-iso-level', '1', '-no-pad', '-b', 'boot',
                         '-c', 'boot.cat', '-no-emul-boot', '-o', str(outfile),
                         str(indir)])
        except ProcessException as e:
            err1 = "Uh oh, I cant find the boot image 'boot'" in str(e)
            assert(err1)

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isovfy') is None or
                    find_executable('isoinfo') is None or
                    find_executable('iso-read') is None,
                    reason='ISO verification tools not installed')
@pytest.mark.parametrize('option,bootpath,iso_path,input_name', [
    ('-b', 'boot.img', '/BOOT.IMG;1', 'input'),
    ('-b', 'images/boot.img', '/IMAGES/BOOT.IMG;1', 'input'),
    ('-b', 'images/efi/boot.img', '/IMAGES/EFI/BOOT.IMG;1', 'input'),
    ('-e', 'images/efi/boot.img', '/IMAGES/EFI/BOOT.IMG;1', 'input'),
    ('-b', 'images/efi/boot.img', '/IMAGES/EFI/BOOT.IMG;1', 'images'),
])
@needs_genisoimage
def test_pycdlib_genisoimage_boot_directory(tmpdir, option, bootpath, iso_path,
                                           input_name):
    indir = tmpdir.mkdir(input_name)
    bootfile = indir.join(bootpath)
    bootfile.dirpath().ensure(dir=True)
    payload = b'boot image' * 512
    bootfile.write_binary(payload)
    decoy = indir.join('unrelated', bootpath)
    decoy.dirpath().ensure(dir=True)
    decoy.write_binary(b'decoy image' * 512)
    outfile = str(tmpdir.join('output.iso'))

    def _do_test(binary):
        run_process([binary, '-iso-level', '1', option, bootpath,
                     '-no-emul-boot', '-o', outfile, str(indir)])
        run_process(['isovfy', outfile])
        bootcheck = str(tmpdir.join('bootcheck'))
        run_process(['iso-read', '-i', outfile, '-e', iso_path[1:],
                     '-o', bootcheck])
        with open(bootcheck, 'rb') as fp:
            assert fp.read() == payload
        out, err = run_process(['isoinfo', '-d', '-i', outfile])
        assert b'Bootid 88 (bootable)' in out
        assert b'Boot media 0 (No Emulation Boot)' in out
        boot_sector = int(next(line for line in out.splitlines()
                               if b'Bootoff ' in line).split()[-1])
        with open(outfile, 'rb') as fp:
            fp.seek(boot_sector * 2048)
            assert fp.read(len(payload)) == payload

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isovfy') is None or
                    find_executable('isoinfo') is None or
                    find_executable('iso-read') is None,
                    reason='ISO verification tools not installed')
@pytest.mark.parametrize('catalogpath,iso_path,input_name,stale_catalog,extra_input', [
    ('boot.cat', '/BOOT.CAT;1', 'input', False, False),
    ('boot.cat', '/BOOT.CAT;1', 'input', True, False),
    ('images/boot.cat', '/IMAGES/BOOT.CAT;1', 'input', True, False),
    ('alpha/beta/boot.cat', '/ALPHA/BETA/BOOT.CAT;1', 'input', True, False),
    ('images/boot.cat', '/IMAGES/BOOT.CAT;1', 'images', True, False),
    ('images/boot.cat', '/IMAGES/BOOT.CAT;1', 'input', True, True),
])
@needs_genisoimage
def test_pycdlib_genisoimage_catalog_directory(tmpdir, catalogpath, iso_path,
                                              input_name, stale_catalog, extra_input):
    indir = tmpdir.mkdir(input_name)
    indir.join(catalogpath).dirpath().ensure(dir=True)
    if stale_catalog:
        # A preexisting catalog must be excluded during traversal.
        indir.join(catalogpath).write_binary(b'stale catalog')
    if catalogpath == 'alpha/beta/boot.cat':
        # This sibling must not consume the nested beta path component.
        indir.mkdir('beta').join('boot.cat').write_binary(b'sibling catalog')
    indir.join('boot.img').write_binary(b'boot image' * 512)
    outfile = str(tmpdir.join('output.iso'))
    inputs = [str(indir)]
    if extra_input:
        # A later flattened input root is not the nested catalog's parent.
        extra = tmpdir.mkdir('extra')
        extra.join('boot.cat').write_binary(b'unrelated root catalog')
        inputs.append(str(extra))

    def _do_test(binary):
        run_process([binary, '-iso-level', '1', '-b', 'boot.img',
                     '-c', catalogpath, '-no-emul-boot', '-o', outfile,
                     *inputs])
        run_process(['isovfy', outfile])
        catalogcheck = str(tmpdir.join('catalogcheck'))
        run_process(['iso-read', '-i', outfile, '-e', iso_path[1:],
                     '-o', catalogcheck])
        out, err = run_process(['isoinfo', '-d', '-i', outfile])
        assert b'Key 55 AA' in out
        assert b'Bootid 88 (bootable)' in out
        catalog_sector = int(next(line for line in out.splitlines()
                                  if b'boot catalog is in sector ' in line).split()[-1])
        with open(outfile, 'rb') as fp, open(catalogcheck, 'rb') as catalogfp:
            fp.seek(catalog_sector * 2048)
            assert catalogfp.read() == fp.read(2048)
        if catalogpath == 'alpha/beta/boot.cat':
            siblingcheck = str(tmpdir.join('siblingcheck'))
            run_process(['iso-read', '-i', outfile, '-e', 'BETA/BOOT.CAT;1',
                         '-o', siblingcheck])
            with open(siblingcheck, 'rb') as fp:
                assert fp.read() == b'sibling catalog'
        if extra_input:
            rootcheck = str(tmpdir.join('rootcheck'))
            run_process(['iso-read', '-i', outfile, '-e', 'BOOT.CAT;1',
                         '-o', rootcheck])
            with open(rootcheck, 'rb') as fp:
                assert fp.read() == b'unrelated root catalog'

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isovfy') is None or
                    find_executable('isoinfo') is None,
                    reason='ISO verification tools not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_mangled_file_collision(tmpdir):
    # Each pair of names mangles to the same ISO9660 name at interchange level
    # 1, so one of each pair must be renamed to a free name.  The short names
    # exercise prefixes that are shorter than the 5 characters kept.
    indir = tmpdir.mkdir('input')
    for name in ('f', 'F', 'ab.c', 'AB.c', 'longname1.txt', 'longname2.txt'):
        indir.join(name).write(name)
    outfile = str(tmpdir.join('output.iso'))

    def _do_test(binary):
        run_process([binary, '-iso-level', '1', '-o', outfile, str(indir)])
        run_process(['isovfy', outfile])
        out, err = run_process(['isoinfo', '-f', '-i', outfile])
        assert sorted(out.splitlines()) == [b'/AB.C;1', b'/AB000.C;1',
                                            b'/F.;1', b'/F000.;1',
                                            b'/LONGN000.TXT;1',
                                            b'/LONGNAME.TXT;1']

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


def _iso_listing(outfile, extension_opt=None):
    cmd = ['isoinfo', '-f', '-i', outfile]
    if extension_opt is not None:
        cmd.insert(1, extension_opt)
    out, err = run_process(cmd)
    return sorted(out.splitlines())


@pytest.mark.skipif(find_executable('isovfy') is None or
                    find_executable('isoinfo') is None,
                    reason='ISO verification tools not installed')
@pytest.mark.parametrize('opts', [[], ['-R'], ['-J'], ['-R', '-J']],
                         ids=['iso9660', 'rr', 'joliet', 'rr-joliet'])
@needs_genisoimage
def test_pycdlib_genisoimage_merge_directories(tmpdir, opts):
    # Directories with the same name in different inputs are merged,
    # recursively, into a single directory on the ISO.
    first = tmpdir.mkdir('first')
    first.mkdir('dir').join('one').write('one')
    first.join('dir').mkdir('sub').join('x').write('x')
    second = tmpdir.mkdir('second')
    second.mkdir('dir').join('two').write('two')
    second.join('dir').mkdir('sub').join('y').write('y')
    second.mkdir('other').join('z').write('z')
    outfile = str(tmpdir.join('output.iso'))

    listings = []

    def _do_test(binary):
        run_process([binary, '-iso-level', '1'] + opts +
                    ['-o', outfile, str(first), str(second)])
        run_process(['isovfy', outfile])
        listing = _iso_listing(outfile)
        if '-R' in opts:
            listing += _iso_listing(outfile, '-R')
        if '-J' in opts:
            listing += _iso_listing(outfile, '-J')
        listings.append(listing)

    _do_test('genisoimage')
    _do_test(pycdlib_exe)
    assert listings[0] == listings[1]
    assert b'/DIR/SUB/Y.;1' in listings[1]


@pytest.mark.skipif(find_executable('isovfy') is None or
                    find_executable('isoinfo') is None,
                    reason='ISO verification tools not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_merge_duplicate_file_iso9660(tmpdir):
    # With plain ISO9660, a file with the same name in a later input is kept
    # under a mangled name.
    first = tmpdir.mkdir('first')
    second = tmpdir.mkdir('second')
    for name in ('f', 'longname.txt'):
        first.join(name).write('first')
        second.join(name).write('second')
    outfile = str(tmpdir.join('output.iso'))
    expected = (('/F.;1', b'first'), ('/F000.;1', b'second'),
                ('/LONGNAME.TXT;1', b'first'), ('/LONGN000.TXT;1', b'second'))

    def _do_test(binary):
        run_process([binary, '-iso-level', '1', '-o', outfile, str(first),
                     str(second)])
        run_process(['isovfy', outfile])
        assert _iso_listing(outfile) == sorted(path.encode('utf-8')
                                               for path, contents in expected)
        for iso_path, contents in expected:
            out, err = run_process(['isoinfo', '-x', iso_path, '-i', outfile])
            assert out == contents

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.parametrize('opt,file_first,message', [
    ('-R', None, b"have the same Rock Ridge name 'f'"),
    ('-J', None, b'have the same Joliet name'),
    ('-R', False, b"have the same Rock Ridge name 'f'"),
    ('-R', True, b"have the same Rock Ridge name 'f'"),
    ('-udf', None, b'have the same Joliet name'),
    ('-udf', False, b'have the same Joliet name'),
], ids=['rr-file-file', 'joliet-file-file', 'rr-dir-file', 'rr-file-dir',
        'udf-file-file', 'udf-dir-file'])
@needs_genisoimage
def test_pycdlib_genisoimage_merge_name_clash(tmpdir, opt, file_first, message):
    # With an extension that records the original name, a name clash that is
    # not a directory merge is fatal.  file_first None means two files.
    first = tmpdir.mkdir('first')
    second = tmpdir.mkdir('second')
    if file_first is None or file_first:
        first.join('f').write('file')
    else:
        first.mkdir('f')
    if file_first is None or not file_first:
        second.join('f').write('file')
    else:
        second.mkdir('f')
    outfile = str(tmpdir.join('output.iso'))

    def _do_test(binary):
        with pytest.raises(ProcessException) as excinfo:
            run_process([binary, '-iso-level', '1', opt, '-o', outfile,
                         str(first), str(second)])
        assert message in str(excinfo.value).encode('utf-8')

    # When the file comes first, genisoimage silently writes a broken ISO
    # rather than failing, so only pycdlib-genisoimage is checked.
    if not file_first:
        _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isovfy') is None or
                    find_executable('isoinfo') is None or
                    find_executable('iso-read') is None,
                    reason='ISO verification tools not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_catalog_stale_in_merged_inputs(tmpdir):
    # Both inputs provide the catalog's directory, and the preexisting catalog
    # must be excluded from each of them, not only from the first.
    first = tmpdir.mkdir('first')
    first.join('boot.img').write_binary(b'boot image' * 512)
    first.mkdir('images').join('boot.cat').write_binary(b'stale catalog')
    second = tmpdir.mkdir('second')
    second.mkdir('images').join('boot.cat').write_binary(b'stale catalog')
    outfile = str(tmpdir.join('output.iso'))

    def _do_test(binary):
        run_process([binary, '-iso-level', '1', '-b', 'boot.img',
                     '-c', 'images/boot.cat', '-no-emul-boot', '-o', outfile,
                     str(first), str(second)])
        run_process(['isovfy', outfile])
        catalogcheck = str(tmpdir.join('catalogcheck'))
        run_process(['iso-read', '-i', outfile, '-e', 'IMAGES/BOOT.CAT;1',
                     '-o', catalogcheck])
        out, err = run_process(['isoinfo', '-d', '-i', outfile])
        catalog_sector = int(next(line for line in out.splitlines()
                                  if b'boot catalog is in sector ' in line).split()[-1])
        with open(outfile, 'rb') as fp, open(catalogcheck, 'rb') as catalogfp:
            fp.seek(catalog_sector * 2048)
            assert catalogfp.read() == fp.read(2048)

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.parametrize('opts,is_dir,split_inputs', [
    (['-J'], False, False),
    (['-J'], True, False),
    (['-R', '-J'], False, False),
    (['-J'], False, True),
], ids=['files', 'dirs', 'rr-files', 'files-across-inputs'])
@needs_genisoimage
def test_pycdlib_genisoimage_joliet_truncation_clash(tmpdir, opts, is_dir,
                                                     split_inputs):
    # Names that differ only after the 64th character have the same Joliet
    # name once truncated, which is fatal even though the source (and Rock
    # Ridge) names differ.
    first = tmpdir.mkdir('first')
    second = first
    if split_inputs:
        second = tmpdir.mkdir('second')
    prefix = 'a' * 64
    for indir, name in ((first, prefix + 'one'), (second, prefix + 'two')):
        if is_dir:
            indir.mkdir(name)
        else:
            indir.join(name).write(name)
    inputs = [str(first)]
    if split_inputs:
        inputs.append(str(second))
    outfile = str(tmpdir.join('output.iso'))

    def _do_test(binary):
        with pytest.raises(ProcessException) as excinfo:
            run_process([binary, '-iso-level', '4'] + opts +
                        ['-o', outfile] + inputs)
        assert b'have the same Joliet name' in str(excinfo.value).encode('utf-8')

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isoinfo') is None,
                    reason='ISO verification tools not installed')
@needs_genisoimage
def test_pycdlib_genisoimage_joliet_truncation_distinct(tmpdir):
    # Long names that already differ within the first 64 characters keep
    # distinct (truncated) Joliet names.
    indir = tmpdir.mkdir('input')
    for name in ('a' * 63 + 'x' + 'tail', 'a' * 63 + 'y' + 'tail'):
        indir.join(name).write(name)
    outfile = str(tmpdir.join('output.iso'))

    listings = []

    def _do_test(binary):
        run_process([binary, '-iso-level', '4', '-J', '-o', outfile,
                     str(indir)])
        listings.append(_iso_listing(outfile, '-J'))

    _do_test('genisoimage')
    _do_test(pycdlib_exe)
    assert listings[0] == listings[1]
    assert listings[1] == [b'/' + b'a' * 63 + b'x', b'/' + b'a' * 63 + b'y']


@pytest.mark.skipif(find_executable('isoinfo') is None,
                    reason='ISO verification tools not installed')
@pytest.mark.parametrize('opts,kept', [
    ([], False),
    (['-R'], True),
    (['-r'], True),
    (['-J'], False),
    (['-udf'], False),
    (['-R', '-udf'], True),
], ids=['iso9660', 'rock', 'rational-rock', 'joliet', 'udf', 'rock-udf'])
@needs_genisoimage
def test_pycdlib_genisoimage_symlink(tmpdir, opts, kept):
    # Like genisoimage, symlinks are only kept when Rock Ridge is in use.
    indir = tmpdir.mkdir('input')
    indir.join('target').write('target')
    indir.join('link').mksymlinkto('target')
    outfile = str(tmpdir.join('output.iso'))

    def _do_test(binary):
        out, err = run_process([binary, '-iso-level', '1'] + opts +
                               ['-o', outfile, str(indir)])
        assert (b'Symlink ' in out + err) != kept
        assert (b'/LINK.;1' in _iso_listing(outfile)) == kept
        if kept:
            out, err = run_process(['isoinfo', '-R', '-l', '-i', outfile])
            assert b'link -> target' in out

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@needs_genisoimage
def test_pycdlib_genisoimage_ignored_symlink_name(tmpdir):
    # An ignored symlink takes no name, so a file with the same name in a
    # later input does not clash with it.
    first = tmpdir.mkdir('first')
    first.join('target').write('target')
    first.join('f').mksymlinkto('target')
    second = tmpdir.mkdir('second')
    second.join('f').write('file')
    outfile = str(tmpdir.join('output.iso'))

    def _do_test(binary):
        run_process([binary, '-iso-level', '1', '-J', '-o', outfile,
                     str(first), str(second)])

    _do_test('genisoimage')
    _do_test(pycdlib_exe)


@pytest.mark.skipif(find_executable('isoinfo') is None,
                    reason='ISO verification tools not installed')
@pytest.mark.parametrize('opts,names', [
    (['-J', '-joliet-long'], ['a' * 64 + 'one', 'a' * 64 + 'two']),
    (['-J', '-joliet-long'], ['b' * 110]),
    (['-J'], ['é' * 70, 'a' * 63 + '\U0001f600' + 'tail']),
    (['-J', '-joliet-long'], ['é' * 110]),
], ids=['long-distinct', 'long-truncated', 'non-ascii', 'long-non-ascii'])
@needs_genisoimage
def test_pycdlib_genisoimage_joliet_names(tmpdir, opts, names):
    # Joliet names are truncated to 64 UCS-2 characters, or 103 with
    # -joliet-long, the same way genisoimage does.
    indir = tmpdir.mkdir('input')
    for name in names:
        indir.join(name).write('x')
    outfile = str(tmpdir.join('output.iso'))

    listings = []

    def _do_test(binary):
        run_process([binary, '-iso-level', '3', '-input-charset', 'utf-8'] +
                    opts + ['-o', outfile, str(indir)])
        listings.append(_iso_listing(outfile, '-J'))

    _do_test('genisoimage')
    _do_test(pycdlib_exe)
    assert listings[0] == listings[1]
    assert len(listings[1]) == len(names)


@needs_genisoimage
def test_pycdlib_genisoimage_joliet_long_truncation_clash(tmpdir):
    # With -joliet-long, names that differ only after the 103rd character
    # still clash.
    indir = tmpdir.mkdir('input')
    for name in ('c' * 103 + 'one', 'c' * 103 + 'two'):
        indir.join(name).write(name)
    outfile = str(tmpdir.join('output.iso'))

    def _do_test(binary):
        with pytest.raises(ProcessException) as excinfo:
            run_process([binary, '-iso-level', '4', '-J', '-joliet-long',
                         '-o', outfile, str(indir)])
        assert b'have the same Joliet name' in str(excinfo.value).encode('utf-8')

    _do_test('genisoimage')
    _do_test(pycdlib_exe)
