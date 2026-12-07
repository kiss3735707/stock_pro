"""Semantic equivalence and lineage checks for the new transport revision."""
import ast
import json
import unittest
import urllib.parse
from pathlib import Path

import paper

class TransportRevision(unittest.TestCase):
    def setUp(self):
        self.bundle, self.manifest, self.protocol, _ = paper.active()
        self.lineage = paper.read(self.bundle / 'transport_change.json')
        self.parent = paper.ROOT / self.lineage['parent_bundle']

    def old_specs(self):
        tree = ast.parse((self.parent / 'paper.py').read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'source_specs')
        ns = {'urllib': __import__('urllib')}
        exec(compile(ast.Module(body=[node], type_ignores=[]), '<retained_source_specs>', 'exec'), ns)
        return ns['source_specs']()

    def test_decoded_requests_equivalent_and_yahoo_unchanged(self):
        old, new = self.old_specs(), paper.source_specs()
        self.assertEqual(len(new), 8)
        self.assertEqual([r['id'] for r in old], [r['id'] for r in new])
        for a, b in zip(old, new):
            if a['provider'] == 'yahoo':
                self.assertEqual(a, b)
            else:
                x, y = urllib.parse.urlsplit(a['url']), urllib.parse.urlsplit(b['url'])
                self.assertEqual((x.scheme, x.netloc, x.path), (y.scheme, y.netloc, y.path))
                self.assertEqual(urllib.parse.parse_qsl(x.query), urllib.parse.parse_qsl(y.query))
                self.assertIn('%2C', b['url'])
                self.assertNotIn(',', b['url'])

    def test_model_and_training_bytes_match_parent(self):
        for name, expected in self.lineage['identical_parent_file_hashes'].items():
            self.assertEqual(paper.sha(self.bundle / name), expected)
            self.assertEqual(paper.sha(self.parent / name), expected)

    def test_version_age_and_rule_values_not_reset(self):
        old = paper.read(self.parent / 'protocol.json')
        current = {k: v for k, v in self.protocol.items() if k not in ['version', 'transport_revision']}
        old.pop('version')
        self.assertEqual(current, old)
        self.assertEqual(self.protocol['earliest_candidate_date'], '2026-12-03')

    def test_only_source_specs_function_changed(self):
        old = ast.parse((self.parent / 'paper.py').read_text())
        new = ast.parse((paper.ROOT / 'paper.py').read_text())
        old_nodes = [ast.dump(n, include_attributes=False) for n in old.body
                     if not (isinstance(n, ast.FunctionDef) and n.name == 'source_specs')]
        new_nodes = [ast.dump(n, include_attributes=False) for n in new.body
                     if not (isinstance(n, ast.FunctionDef) and n.name == 'source_specs')]
        self.assertEqual(old_nodes, new_nodes)

if __name__ == '__main__':
    unittest.main(verbosity=2)
