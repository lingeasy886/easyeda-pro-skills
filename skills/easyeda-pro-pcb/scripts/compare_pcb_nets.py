"""Compare JLCEDA Protel2, verify_pcb.js, and optional flying-probe pin sets."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def assign(table, key, value):
    require(key and value and table.setdefault(key, value) == value,
            f"Missing or conflicting assignment: {key!r} -> {value!r}")


def schematic(path):
    """Read the JLCEDA Protel2 export, keeping hyphens in reference names."""
    # Legacy Windows text-mode exports may have doubled every CRLF (CR CR LF).
    text = path.read_bytes().decode('utf-8-sig').replace('\r\r\n', '\r\n')
    rows = iter(text.splitlines())
    require(next(rows, '').strip() == 'PROTEL NETLIST 2.0', 'Expected JLCEDA Protel2')
    footprints, pins, seen_nets = {}, {}, set()
    for line in rows:
        if line.strip() == '[':
            block = []
            for row in rows:
                if row.strip() == ']':
                    break
                require(row.strip() not in ('[', '(', ')'), 'Malformed component block')
                block.append(row.strip())
            else:
                raise ValueError('Incomplete component block')
            require(block[:1] == ['DESIGNATOR'] and block[2:3] == ['FOOTPRINT'] and len(block) >= 4,
                    'Unsupported Protel2 component header')
            require(block[1] not in footprints, f'Duplicate component: {block[1]}')
            assign(footprints, block[1], block[3])
        elif line.strip() == '(':
            net = next(rows, '').strip()
            require(net and net not in seen_nets, f'Missing or duplicate net: {net!r}')
            seen_nets.add(net)
            count = 0
            for row in rows:
                if row.strip() == ')':
                    break
                if not row.strip():
                    continue
                terminal = row.split()[0]
                matches = [ref for ref in footprints if terminal.startswith(ref + '-')]
                require(len(matches) == 1, f'Unknown or ambiguous pin: {terminal}')
                ref = matches[0]
                number = terminal[len(ref)+1:]
                require(number and (ref, number) not in pins, f'Invalid or duplicate terminal: {terminal}')
                assign(pins, (ref, number), net)
                count += 1
            else:
                raise ValueError('Incomplete net block')
            require(count, f'Empty net: {net}')
        elif line.strip():
            raise ValueError(f'Unexpected Protel2 row: {line[:60]}')
    require(footprints and pins, 'No connected design found')
    return footprints, pins


def compare(expected, actual, subject):
    differences = sorted((key, expected.get(key), actual.get(key))
                         for key in expected.keys() | actual.keys() if expected.get(key) != actual.get(key))
    require(not differences, f'{subject}: {len(differences)} differences (key, expected, read): {differences[:12]}')


def groups(pins):
    nets = defaultdict(set)
    for pin, net in pins.items():
        nets[net].add(pin)
    return {frozenset(members): name for name, members in nets.items()}


def probe_connections(document, expected, audit, routing=None):
    table = document['pins']
    connected, isolated, seen = {}, {}, set()
    if routing is not None:
        require(document.get('lengthUnit') == 'mil', 'Expected mil probe coordinates')
        for key in ('projectUuid', 'pcbUuid'):
            require(audit.get(key) and audit[key] == routing['meta'][key], 'Routing identity mismatch')
        pads = [p for p in routing['pads'] if p['desig'] != 'STANDALONE']
        require(len(pads) == audit['padCount'], 'Routing pad count mismatch')
    for row in table['rows']:
        require(len(row) == len(table['fields']), 'Incomplete probe row')
        fields = dict(zip(table['fields'], row))
        name, net = fields['PIN_NAME'], fields['NET_NAME']
        if routing is not None:
            x, y = fields['PIN_X'] * 0.0254, fields['PIN_Y'] * 0.0254
            matches = [i for i, p in enumerate(pads) if math.hypot(p['x']-x, p['y']-y) <= 0.003
                       and name == f"{p['desig']}_{p['pad'] or '999'}"]
            require(len(matches) == 1, f'Unresolved probe position: {name}')
            index = matches[0]
            pad = pads[index]
            seen.add(index)
            if pad['net'] == '':
                require(name not in expected and (pad['pad'] or (pad.get('plated') is False and pad['holeMm'] > 0)),
                        f'Unproven isolated pad: {name}')
                assign(isolated, str(index), net)
                continue
            require(net and expected.get(name) == pad['net'], f'Routing net mismatch: {name}')
        if net:
            assign(connected, name, net)
    if routing is not None:
        require(len(seen) == len(pads), 'Probe omitted component pads')
        aliases = set(isolated.values())
        require(len(aliases) == len(isolated) and aliases.isdisjoint(connected.values()),
                'Isolated pad shares a probe network')
        print(f'Confirmed {len(isolated)} isolated pad positions')
    return connected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('netlist', type=Path)
    parser.add_argument('audit', type=Path)
    parser.add_argument('--probe', type=Path, help='FlyingProbeTesting.json from this PCB')
    parser.add_argument('--routing', type=Path, help='Match every component probe position to a routing snapshot (no standalone probe pads)')
    parser.add_argument('--extra-pad', action='append', default=[], metavar='PIN_NAME=NET',
                        help='Expected standalone pad in the probe file; repeat as needed')
    args = parser.parse_args()
    fp, pins = schematic(args.netlist)
    data = json.loads(args.audit.read_text(encoding='utf-8-sig'))
    if 'ok' in data:
        require(data['ok'] is True, 'CLI invoke failed')
        data = data['value']
    actual_fp, actual = {}, {}
    for c in data['components']:
        ref = c['ref']
        require(ref not in actual_fp, f'Duplicate component: {ref}')
        assign(actual_fp, ref, c['footprint'])
        for pad in c['pads']:
            if pad['net']:
                assign(actual, (ref, str(pad['number'])), pad['net'])
    compare(fp, actual_fp, 'Footprints')
    compare(pins, actual, 'Connected terminals')
    require(not args.extra_pad or args.probe, '--extra-pad requires --probe')
    require(not args.routing or (args.probe and not args.extra_pad), '--routing requires --probe without --extra-pad')
    if args.probe:
        document = json.loads(args.probe.read_text(encoding='utf-8-sig'))
        routing = None
        if args.routing:
            routing = json.loads(args.routing.read_text(encoding='utf-8-sig'))
            if 'ok' in routing:
                require(routing['ok'] is True, 'Routing invoke failed')
                routing = routing['value']
        expected = {f'{ref}_{num}': net for (ref, num), net in pins.items()}
        require(len(expected) == len(pins), 'Ambiguous probe names')
        for assignment in args.extra_pad:
            name, _, net = assignment.partition('=')
            require(name not in expected, f'Duplicate extra pad: {name}')
            assign(expected, name, net)
        probe = probe_connections(document, expected, data, routing)
        lhs, rhs = groups(expected), groups(probe)
        require(lhs.keys() == rhs.keys(), 'Probe connectivity differs: check missing/extra terminals or split/merged nets')
        print('Probe aliases:', {rhs[k]: name for k, name in lhs.items() if rhs[k] != name})
    print(f'Matched {len(fp)} footprints, {len(pins)} connected terminals, {len(groups(pins))} nets.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as exc:
        raise SystemExit(f'Comparison failed: {exc}') from exc
