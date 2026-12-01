"""Offline entry point for the Proteus 8.17 drawing skill."""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fish_proteus.automation import Circuit, Library, ProteusConfig
from fish_proteus.routing import snap
from fish_proteus.blueprint import draw_blueprint, load_blueprint, normalize_blueprint
from fish_proteus._vendor.proteus_auto.proteus_project import UnsupportedFormat
from fish_proteus.build_profile import check_build, CompatibilityError


def verify_saved(path, spec, config):
    """Check persisted pin membership, terminal names, and device placement."""
    circuit = Circuit.open(path, config=config)
    components = {part['ref']: part for part in circuit.components()}
    if set(components) != {part['ref'] for part in spec['devices']}:
        raise ValueError('Saved component references differ from the plan')
    for part in spec['devices']:
        saved = components[part['ref']]
        if any(saved[key] != part[key] for key in ('device', 'value')):
            raise ValueError(f"Saved device or value differs for {part['ref']}")
        if part['position_mm'] is not None:
            expected = dict(zip(('x', 'y'), (snap(round(v*100000)) for v in part['position_mm'])))
            if saved['position'] != expected:
                raise ValueError(f"Saved position differs for {part['ref']}")
    groups = {tuple(pin): set(map(tuple, net)) for net in circuit.nets() for pin in net}
    terminals = circuit.terminals()
    def spine_key(spine):
        return round(spine['x_mm']*100000),tuple(sorted(spine['pins']))
    if sorted(map(spine_key,circuit.bus_spines)) != sorted(map(spine_key,spec['bus_spines'])):
        raise ValueError('Saved bus tap membership differs')
    tapped={pin for spine in spec['bus_spines'] for pin in spine['pins']}
    for net in spec['nets']:
        pins = {tuple(pin.split('.', 1)) for pin in net['pins']}
        if any(groups.get(pin) != pins for pin in pins):
            raise ValueError(f"Saved membership differs for {net['name']}")
        terminal = net['terminal']
        if terminal and not any(t.get('pin') and tuple(t['pin']) in pins
                                and (t['kind'] == terminal['kind'] or '.'.join(t['pin']) in tapped) and t['name'] == terminal['name']
                                for t in terminals):
            raise ValueError(f"Saved terminal differs for {net['name']}")
    from fish_proteus._vendor.proteus_auto.sheet_art import encode
    if list(map(encode, circuit.sheet_graphics)) != list(map(encode, spec['graphics'])):
        raise ValueError('Saved annotation geometry differs')
    from fish_proteus.grid_routes import audit
    grid = audit(path,circuit,round(spec['grid_mm']*100000),spec['grid_routes']) if spec['grid_mm'] else {}
    return {**grid, 'bus_spines':len(circuit.bus_spines), 'bus_taps':len(tapped), 'graphics': len(circuit.sheet_graphics), 'components': len(components), 'net_assertions': len(spec['nets']), 'terminals': len(terminals)}


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, help='Proteus 8.17 SP2 PDS.EXE')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('probe')
    search = commands.add_parser('search')
    search.add_argument('query')
    device = commands.add_parser('device')
    device.add_argument('name')
    device.add_argument('--library')
    inspect = commands.add_parser('inspect')
    inspect.add_argument('project', type=Path)
    verify = commands.add_parser('verify')
    verify.add_argument('plan', type=Path)
    verify.add_argument('project', type=Path)
    draw = commands.add_parser('draw')
    draw.add_argument('plan', type=Path)
    draw.add_argument('project', type=Path)
    args = parser.parse_args()
    selected = args.exe or os.environ.get('FISH_PROTEUS_EXE')
    config = ProteusConfig.discover(executable=selected)
    profile = check_build(config.executable)
    if args.command == 'probe':
        config.require('library_root', 'template_project')
        return {'status': 'ready', 'profile': profile, 'executable': str(config.executable),
                'library': str(config.library_root), 'simulation_verified': False}
    if args.command == 'search':
        return Library(config=config).search(args.query)
    if args.command == 'device':
        return Library(config=config).get(args.name, args.library)
    if args.command == 'inspect':
        return Circuit.open(args.project, config=config).inspect()
    if args.command == 'verify':
        spec = normalize_blueprint(load_blueprint(args.plan))
        return {'status':'file_verified', 'checks':verify_saved(args.project,spec,config)}
    destination = config.check_destination(args.project)
    if destination.suffix.lower() != '.pdsprj' or destination.exists():
        raise ValueError('Select a new .pdsprj output path')
    plan = load_blueprint(args.plan)
    spec = normalize_blueprint(plan)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Stage beside the destination so the final no-overwrite hard link is atomic.
    with TemporaryDirectory(prefix='.proteus-autodraw-', dir=destination.parent) as folder:
        staged = Path(folder) / 'schematic.pdsprj'
        report = draw_blueprint(plan, config=config, output=staged)
        if report['status'] != 'drawn':
            raise ValueError(f"Drawing checks failed: {report['verification']}")
        checks = verify_saved(staged, spec, config)
        os.link(staged, destination)
    return {'status': 'file_verified', 'project': str(destination), 'checks': checks,
            'warnings': report['warnings'], 'wire_lint': report['lint'], 'simulation_verified': False}


if __name__ == '__main__':
    try:
        print(json.dumps(main(), indent=2, ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, UnsupportedFormat, CompatibilityError) as exc:
        print(json.dumps({'status': 'blocked', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
