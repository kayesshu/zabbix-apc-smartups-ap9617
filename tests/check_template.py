"""Offline checks for the Zabbix export. Optionally supply the PowerNet-MIB file."""

from pathlib import Path
import math
import re
import sys
import uuid

import yaml


ROOT = Path(__file__).resolve().parents[1]
EXPORT = ROOT / 'template_apc_smartups_3000xl_ap9617.yaml'
raw = EXPORT.read_text(encoding='utf-8')
export = yaml.safe_load(raw)['zabbix_export']
template, = export['templates']
items = {i['key']: i for i in template['items']}
triggers = export.get('triggers', []) + [
    t for item in items.values() for t in item.get('triggers', [])
]
graphs = {g['name']: g for g in export['graphs']}
maps = {v['name'] for v in template['valuemaps']}
macros = {m['macro']: m['value'] for m in template['macros']}


def check_references():
    assert export['version'] == '7.4'
    assert len(items) == len(template['items']) == 35
    assert len(triggers) == 25
    assert len(graphs) == 6
    ids = re.findall(r'\buuid: ([a-f0-9]+)', raw)
    assert len(ids) == len(set(ids)) and all(uuid.UUID(i).version == 4 for i in ids)
    assert not template.get('discovery_rules')
    assert set(re.findall(r'\{\$[^}]+\}', raw)) == set(macros)
    assert len({i['snmp_oid'] for i in items.values()}) == len(items)
    for key, item in items.items():
        assert item['type'] == 'SNMP_AGENT'
        assert re.fullmatch(r'get\[1\.3\.6\.1\.(?:2\.1\.1|4\.1\.318\.1\.1\.1)\.[0-9.]+\.0\]', item['snmp_oid']), key
        if 'valuemap' in item:
            assert item['valuemap']['name'] in maps
    for trigger in triggers:
        expressions = [trigger['expression']]
        if trigger.get('recovery_mode') == 'RECOVERY_EXPRESSION':
            expressions.append(trigger['recovery_expression'])
        for expr in expressions:
            refs = re.findall(r'/([^/]+)/([a-z.]+)', expr)
            assert refs and all(h == template['template'] and k in items for h, k in refs)
    for graph in graphs.values():
        for series in graph['graph_items']:
            assert series['item']['host'] == template['template']
            assert series['item']['key'] in items
    dashboard, = template['dashboards']
    for page in dashboard['pages']:
        used = set()
        for widget in page['widgets']:
            x, y = int(widget.get('x', 0)), int(widget.get('y', 0))
            w, h = int(widget['width']), int(widget['height'])
            assert 0 <= x < x + w <= 72 and y >= 0 and h > 0
            cells = {(x + a, y + b) for a in range(w) for b in range(h)}
            assert not used.intersection(cells)
            used.update(cells)
            for field in widget['fields']:
                if field['type'] in ('ITEM', 'GRAPH'):
                    target = field['value']
                    assert target['host'] == template['template']
                    if field['type'] == 'ITEM':
                        assert target['key'] in items
                    else:
                        assert target['name'] in graphs


def processed(key, value):
    for step in items[key]['preprocessing']:
        args = [float(p) for p in step['parameters']]
        if step['type'] == 'IN_RANGE':
            assert step['error_handler'] == 'DISCARD_VALUE'
            if not args[0] <= value <= args[1]:
                return None
        elif step['type'] == 'MULTIPLIER':
            value *= args[0]
        else:
            raise ValueError(f'Unexpected numeric step for {key}')
    return value


def check_readings():
    for side, branch in [('input', 3), ('output', 4)]:
        key = f'apc.{side}.voltage'
        assert items[key]['snmp_oid'] == f'get[1.3.6.1.4.1.318.1.1.1.{branch}.2.1.0]'
        assert items[key].get('delay', '1m') == '1m'
        assert processed(key, -1) is None and processed(key, 4294967295) is None
        for v in (0, 206, 207, 230, 253, 254):
            assert processed(key, v) == v
        assert macros['{$APC.' + side.upper() + '.MIN}'] == '207'
        assert macros['{$APC.' + side.upper() + '.MAX}'] == '253'
    assert processed('apc.battery.temperature', 255) is None
    assert processed('apc.battery.voltage', -1) is None
    assert processed('apc.battery.runtime', 4294967295) is None
    assert math.isclose(processed('apc.battery.runtime', 180000), 1800)
    assert math.isclose(processed('apc.battery.elapsed', 9050), 90.5)
    assert processed('apc.output.load', 111) == 111


def check_mib(path):
    # Resolve the numeric parent chain for the scalar subset used here.
    text = path.read_text(encoding='latin1')
    names = dict(re.findall(
        r'^(\w+)\s+OBJECT IDENTIFIER\s*::=\s*\{\s*(\w+\s+\d+)\s*\}', text, re.M))
    names.update(re.findall(
        r'^(\w+)\s+OBJECT-TYPE\s+.*?::=\s*\{\s*(\w+\s+\d+)\s*\}', text, re.M | re.S))

    def resolve(name):
        if name == 'enterprises':
            return '1.3.6.1.4.1'
        parent, index = names[name].split()
        return resolve(parent) + '.' + index

    checked = 0
    for item in items.values():
        if '.318.' in item['snmp_oid']:
            symbol = item['description'].split('.')[0]
            assert item['snmp_oid'] == f'get[{resolve(symbol)}.0]', symbol
            checked += 1
    assert checked == 33
    print(f'Checked {checked} APC scalar OIDs against {path.name}')


if __name__ == '__main__':
    if not __debug__:
        sys.exit('Run without -O so assertions are enabled.')
    check_references()
    check_readings()
    if len(sys.argv) > 1:
        check_mib(Path(sys.argv[1]))
    print('Template references, dashboard layout and sample conversions passed.')
