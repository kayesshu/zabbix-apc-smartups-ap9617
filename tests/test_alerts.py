"""Replay sample histories against the exported rules. No Zabbix connection required."""

import ast
import operator
import re
import unittest

from check_template import macros, template, triggers


# Handle only the operations in the test cases. Never execute template text.
COMPARISONS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}


def boolean(node):
    if isinstance(node, ast.BoolOp):
        combine = all if isinstance(node.op, ast.And) else any
        return combine([boolean(value) for value in node.values])
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        return COMPARISONS[type(node.ops[0])](
            ast.literal_eval(node.left), ast.literal_eval(node.comparators[0]))
    raise ValueError(f'Unsupported comparison {node!r}')


def matches(expression, histories):
    """Samples are (age in seconds, value) pairs, most recent first."""
    def sample(match):
        function, key, period, offset, expected = match.groups()
        samples = histories[key]
        if function == 'last':
            return str(samples[0][1])
        if period.startswith('#'):
            values = [v for _, v in samples[:int(period[1:])]]
        else:
            start = int(offset or 0) * 60
            end = start + int(period[:-1]) * {'s': 1, 'm': 60, 'h': 3600}[period[-1]]
            values = [v for age, v in samples if start <= age < end]
        if function == 'nodata':
            return str(int(not values))
        if function == 'count':
            return str(len(values) if expected is None else values.count(int(expected)))
        return str({'min': min, 'max': max}[function](values))

    for name, value in macros.items():
        expression = expression.replace(name, value)
    call = (r'(last|count|nodata|min|max)\(/' + re.escape(template['template']) +
            r'/apc\.([a-z.]+)(?:,(#\d+|\d+[smh])(?::now-(\d+)m)?)?(?:,"eq",(\d+))?\)')
    expr = re.sub(call, sample, expression)
    expr = re.sub(r'(?<![<>])=', '==', expr).replace('<>', '!=')
    return boolean(ast.parse(expr, mode='eval').body)


def active(label, histories, opened=False):
    trigger, = [t for t in triggers if t['name'].startswith('APC XL - ' + label)]
    if matches(trigger['expression'], histories):
        return True
    if opened and trigger.get('recovery_mode') == 'RECOVERY_EXPRESSION':
        return not matches(trigger['recovery_expression'], histories)
    return False


class AlertTests(unittest.TestCase):
    def test_low_runtime(self):
        def low(mode, seconds, mode_age=0, runtime_age=0, opened=True):
            return active('Runtime at', {
                'output.status': [(mode_age, mode)],
                'battery.runtime': [(runtime_age, seconds)]
            }, opened)

        self.assertTrue(low(3, 600, opened=False))
        self.assertFalse(low(3, 480, runtime_age=330, opened=False))
        self.assertTrue(low(3, 480, runtime_age=330))
        self.assertTrue(low(3, 720, runtime_age=330))
        self.assertTrue(low(2, 720, mode_age=330))
        for mode in (1, 7, 99):
            self.assertTrue(low(mode, 720))
        for mode in (2, 4, 12):
            self.assertFalse(low(mode, 480, runtime_age=330))
        self.assertFalse(low(3, 601))

    def test_unknown_states(self):
        for key, label, maximum in [('output.status', 'Output mode is', 28),
                                    ('battery.status', 'Battery status is', 5)]:
            for code in (0, 1, maximum + 1):
                self.assertTrue(active(label, {key: [(0, code)]}))
            for code in range(2, maximum + 1):
                self.assertFalse(active(label, {key: [(0, code)]}))
        self.assertTrue(active('UPS reports output off', {'output.status': [(0, 1)]}, True))
        self.assertTrue(active('UPS in bypass', {'output.status': [(0, 1)]}, True))
        self.assertTrue(active('Battery low', {'battery.status': [(0, 1)]}, True))
        self.assertFalse(active('Battery low', {'battery.status': [(0, 2)]}, True))
        for mode in (1, 3):
            self.assertTrue(active('UPS running', {'output.status': [(0, mode), (30, 1)]}, True))
        self.assertFalse(active('UPS running', {'output.status': [(0, 2), (30, 3)]}, True))

    def test_intermittent_voltage(self):
        for side in ('input', 'output'):
            key = side + '.voltage'
            label = side.title() + ' voltage outside'
            h = {'output.status': [(0, 2)]}
            for value in (206, 254, 207, 253, 0, 230):
                h[key] = [(age, value) for age in range(10, 900, 120)]
                self.assertEqual(active(label, h), value in (206, 254))
            h[key] = [(0, 206), (120, 206), (650, 206)]
            self.assertFalse(active(label, h))  # Empty middle window.
            self.assertTrue(active(label, h, True))
            h[key] = [(0, 230), (120, 206), (650, 206)]
            self.assertFalse(active(label, h, True))
            h[key] = [(0, 0), (245, 0)]
            self.assertTrue(active(side.title() + ' voltage reads zero', h))
            expected_zero = 3 if side == 'input' else 7
            h['output.status'] = [(0, expected_zero)]
            self.assertFalse(active(side.title() + ' voltage reads zero', h))
            # Status can change back to online before the voltage poll arrives.
            h['output.status'] = [(0, 2), (30, expected_zero)]
            self.assertFalse(active(side.title() + ' voltage reads zero', h))
            h['output.status'] = [(0, 2), (120, expected_zero)]
            self.assertTrue(active(side.title() + ' voltage reads zero', h))

    def test_sparse_voltage(self):
        label = 'Sparse voltage'
        h = {'card.uptime': [(0, 5000), (980, 4020)],
             'input.voltage': [(age, 230) for age in range(0, 900, 180)],
             'output.voltage': [(age, 230) for age in range(0, 900, 60)]}
        self.assertTrue(active(label, h))
        h['input.voltage'] = [(age, 230) for age in range(0, 900, 120)]
        self.assertFalse(active(label, h))
        h['output.voltage'] = [(age, 230) for age in (10, 70, 130, 190, 250, 610, 670, 730)]
        self.assertTrue(active(label, h))  # Plenty of samples but no middle window.
        h['output.voltage'] = []
        self.assertFalse(active(label, h))
        self.assertTrue(active('Missing or invalid voltage', h))

    def test_missing_sensor(self):
        for key, name in [('battery.temperature', 'Internal temperature unavailable'),
                          ('output.load', 'Output load unavailable'),
                          ('card.communication', 'Card-to-UPS communication status unavailable')]:
            h = {key: [(330, 1)], 'card.uptime': [(10, 600)]}
            self.assertTrue(active(name, h))
            h[key] = [(30, 1)]
            self.assertFalse(active(name, h, True))
            h[key] = []
            h['card.uptime'] = []
            self.assertFalse(active(name, h))
            self.assertTrue(active('No SNMP uptime', h))


if __name__ == '__main__':
    unittest.main()
