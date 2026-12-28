"""Read-only checks for this project's sysupgrade tar, embedded FIT and fwtool data.

Checksums detect corruption, not publisher identity. No image code is executed.
"""
import hashlib
import json
import shutil
import struct
import tarfile
import zlib

from verify_images import KERNEL_LIMIT, ROOT_LIMIT, limit_errors

NATIVE = 'cmcc,xr30-emmc'
LEGACY = 'cmcc,rax3000m-emmc'


def check(ok, message):
    if not ok:
        raise ValueError(message)


def fwinfo(file):
    """Read the optional outer signature envelope and mandatory metadata block."""
    end = file.seek(0, 2)
    check(end <= ROOT_LIMIT + KERNEL_LIMIT + 1024 ** 2, 'archive too large')
    trailers = []
    for _ in range(2):
        check(end >= 16, 'missing fwtool trailer')
        file.seek(end - 16)
        magic, crc, kind, size = struct.unpack('>4sIB3xI', file.read(16))
        check(magic == b'FWx0' and 16 < size <= min(end, 65536), 'invalid fwtool trailer')
        trailers.append((end - 16, crc))
        end -= size
        if kind == 1:
            break
        check(kind == 0, 'unknown fwtool block')
    check(kind == 1 and size > 24, 'missing fwtool metadata')
    file.seek(end)
    check(file.read(8) == bytes(8), 'unknown fwtool metadata header')
    meta = json.loads(file.read(size - 24))
    check(isinstance(meta, dict) and isinstance(meta.get('version'), dict), 'missing version metadata')
    file.seek(0)
    crc = 0
    for stop, expected in reversed(trailers):
        while file.tell() < stop:
            chunk = file.read(min(stop - file.tell(), 1024 ** 2))
            check(chunk, 'truncated firmware')
            crc = zlib.crc32(chunk, crc)
        check(crc ^ 0xffffffff == expected, 'fwtool CRC mismatch')
    return meta, end


def fdt(data):
    """Decode the standard flattened tree structure block into {path: properties}."""
    check(len(data) >= 40, 'short FDT')
    magic, size, pos, strings, _, version, _, _, nstr, nstruct = struct.unpack_from('>10I', data)
    stop = pos + nstruct
    check(magic == 0xd00dfeed and version == 17 and 40 <= pos < stop <= size <= len(data)
          and stop <= strings < strings + nstr <= size, 'invalid FDT header')
    nodes, stack = {}, []
    while pos + 4 <= stop:
        token = struct.unpack_from('>I', data, pos)[0]
        pos += 4
        if token == 1:  # BEGIN_NODE
            end = data.index(b'\0', pos, stop)
            name = data[pos:end].decode('ascii')
            check('/' not in name and bool(name) == bool(stack) and len(stack) < 64, 'bad FDT node')
            path = stack[-1] + '/' + name if stack else ''
            check(path not in nodes, 'duplicate FDT node')
            nodes[path] = {}
            stack.append(path)
            pos = (end + 4) & ~3
        elif token == 2:  # END_NODE
            check(stack, 'FDT stack underflow')
            stack.pop()
        elif token == 3:  # PROP
            check(stack and pos + 8 <= stop, 'truncated FDT property')
            length, offset = struct.unpack_from('>II', data, pos)
            pos += 8
            check(offset < nstr and pos + length <= stop, 'invalid FDT property')
            start = strings + offset
            name = data[start:data.index(b'\0', start, strings + nstr)].decode('ascii')
            props = nodes[stack[-1]]
            check(name and name not in props, 'duplicate FDT property')
            props[name] = data[pos:pos + length]
            pos = (pos + length + 3) & ~3
        elif token == 9:  # END
            check(not stack and '' in nodes, 'unclosed FDT node')
            return nodes
        else:
            check(token == 4, 'invalid FDT token')
    raise ValueError('missing FDT end')


def string(value):
    check(value.endswith(b'\0') and b'\0' not in value[:-1], 'invalid FDT string')
    return value[:-1].decode('ascii')


def cells(value):
    check(len(value) % 4 == 0, 'bad cell size')
    return struct.unpack(f'>{len(value) // 4}I', value)


def fit_dtb(kernel):
    tree = fdt(kernel)
    default = string(tree['/configurations']['default'])
    conf = tree['/configurations/' + default]
    for role, kind in [('kernel', 'kernel'), ('fdt', 'flat_dt')]:
        path = '/images/' + string(conf[role])
        node = tree[path]
        check(string(node['type']) == kind and node['data'], f'wrong FIT {role}')
        if role == 'kernel':
            check(node['arch'] == b'arm64\0' and node['os'] == b'linux\0', 'wrong kernel architecture')
        algos = set()
        for key, child in tree.items():
            if not key.startswith(path + '/hash'):
                continue
            algo = string(child['algo'])
            check(algo in ('sha256', 'sha1', 'crc32'), 'unexpected FIT digest')
            digest = (struct.pack('>I', zlib.crc32(node['data'])) if algo == 'crc32'
                      else hashlib.new(algo, node['data']).digest())
            check(child['value'] == digest, f'{role} {algo} mismatch')
            algos.add(algo)
        # Both pinned image recipes emit CRC32 + SHA1. The independent SHA256
        # for the complete sysupgrade archive is recorded by the build gate.
        check({'crc32', 'sha1'} <= algos or 'sha256' in algos, f'missing FIT checksums for {role}')
    return fdt(node['data'])


def check_board(tree, target, *, filogic):
    check(tree['']['compatible'].split(b'\0')[0] == target.encode(), 'DTB board mismatch')
    args = string(tree['/chosen']['bootargs']).split()
    check([s for s in args if s.startswith('root=')] == ['root=PARTLABEL=rootfs'] and 'rootwait' in args,
          'wrong boot root')
    controllers = [(p, n) for p, n in tree.items() if 'non-removable' in n and 'bus-width' in n
                   and n.get('status', b'okay\0') == b'okay\0']
    check(len(controllers) == 1, 'ambiguous eMMC controller')
    controller, mmc = controllers[0]
    clock, = cells(mmc['max-frequency'])
    check(clock == 26_000_000 and cells(mmc['bus-width']) == (8,), f'unexpected eMMC clock/bus: {clock} Hz')
    for label, pin in [('led-running', 34), ('led-boot', 35)]:
        path = string(tree['/aliases'][label])
        check(cells(tree[path]['gpios'])[1:] == (pin, 1), f'bad {label} GPIO')
    if filogic:
        for name, pin in [('reset', 1), ('mesh', 0)]:
            check(cells(tree['/gpio-keys/button-' + name]['gpios'])[1:] == (pin, 1), f'bad {name} GPIO')
        factory = controller + '/card@0/block/partitions/block-partition-factory'
        check(tree[factory]['partname'] == b'factory\0', 'missing factory partition')
        for cell, offset, length, consumer in [('eeprom@0', 0, 4096, 'wifi'), ('macaddr@24', 36, 6, 'mac@1'),
                                               ('macaddr@2a', 42, 6, 'mac@0')]:
            nvmem = tree[factory + '/nvmem-layout/' + cell]
            check(cells(nvmem['reg']) == (offset, length), f'wrong factory range: {cell}')
            users = [(p, n) for p, n in tree.items() if n.get('nvmem-cells') == nvmem['phandle']]
            check(len(users) == 1 and users[0][0].split('/')[-1].startswith(consumer), f'bad reference: {cell}')
            if consumer == 'wifi':
                radio = users[0][1]
                check(radio['nvmem-cell-names'] == b'eeprom\0' and radio['status'] == b'okay\0'
                      and not any('eeprom-data' in key or 'mtd-eeprom' in key for key in radio),
                      'unexpected EEPROM override')
    return clock


def inspect_image(image, target, *, require_2512=False, root_out=None):
    """Validate identities across all layers. Optionally copy only the root member to a new file."""
    check(target in (NATIVE, LEGACY), 'unknown target')
    board = target.replace(',', '_')
    folder = 'sysupgrade-' + board
    with image.open('rb') as file:
        meta, end = fwinfo(file)
        version = meta['version']
        check(meta.get('supported_devices') == [target] and version.get('board') == board
              and meta.get('compat_version') == '1.0', 'fwtool board or compatibility mismatch')
        filogic = version.get('target') == 'mediatek/filogic'
        if filogic or require_2512:
            check(filogic and target == NATIVE and version.get('version') == '25.12.7'
                  and version.get('dist') == 'OpenWrt', 'not the selected 25.12.7 port')
        else:
            check(version.get('target') == 'mediatek/mt7981', 'unknown firmware target')
        file.seek(0)
        with tarfile.open(fileobj=file, mode='r:') as tar:
            members = {}
            for member in tar:
                check(member.name not in members and not member.sparse, 'duplicate or sparse tar entry')
                if member.name == folder:
                    check(member.isdir(), 'wrong tar board directory')
                else:
                    check(member.isfile() and member.name in {folder + '/' + s for s in ('CONTROL', 'kernel', 'root')}
                          and member.offset_data + member.size <= end, 'unexpected tar member')
                members[member.name] = member
            check(len(members) == 4 and 1024 <= end - tar.offset <= 1024 ** 2, 'missing tar entries or padding')
            file.seek(tar.offset)
            check(not any(file.read(end - tar.offset)), 'unreviewed payload after tar')
            control, kernel, root = [members[folder + '/' + s] for s in ('CONTROL', 'kernel', 'root')]
            check(control.size < 256 and tar.extractfile(control).read() == f'BOARD={board}\n'.encode(),
                  'CONTROL mismatch')
            errors = limit_errors(kernel.size, root.size)
            check(not errors, '; '.join(errors))
            try:
                tree = fit_dtb(tar.extractfile(kernel).read())
                clock = check_board(tree, target, filogic=filogic)
            except (KeyError, struct.error) as exc:
                raise ValueError(f'missing or invalid FIT/DTB field: {exc}') from exc
            with tar.extractfile(root) as fs:
                hdr = fs.read(96)
                check(len(hdr) == 96 and hdr[:4] == b'hsqs' and 96 <= struct.unpack_from('<Q', hdr, 40)[0] <= root.size,
                      'invalid squashfs root')
                if root_out is not None:
                    with root_out.open('xb') as out:
                        out.write(hdr)
                        shutil.copyfileobj(fs, out)
    return dict(version=version, board=target, clock_hz=clock, kernel=kernel.size, root=root.size)
