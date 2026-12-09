"""V2.6.16 regression tests.

Covers the two behavioural changes of this release plus the window-visibility
fix that keeps AXI above other always-on-top windows:
  1. verification board is exactly three lines (與 / full Agent name / 連動成功！)
     and English words are never split between letters;
  2. file-delete animation only accepts target_type=file + success=true +
     user_authorized=true, and no OS trash monitoring remains;
  3. the pet re-asserts its topmost z-order when another window covers it.

Run: python -m unittest _test_v2616 -v
"""
import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

import sign_text as st
import task_notify as tn

BASE = Path(__file__).resolve().parent


def measure_for(size):
    """Stand-in text metrics: 0.6 em per character, 1.25 em line height."""
    return (lambda text: len(text) * size * 0.6), size * 1.25


def plain_measure(size):
    return lambda text: len(text) * size * 0.6


class BoardLayoutTests(unittest.TestCase):
    """English board typography: whole tokens, three-line verification card."""

    def board_box(self):
        m = json.loads((BASE / 'assets/props/claw_sign/manifest.json').read_text(encoding='utf-8'))
        _, (_, _, w, h), _ = st.rectangles(m, len(m['frames']) - 1)
        return w - 6, h - 6

    def test_verification_board_is_three_lines(self):
        for key, name in tn.AGENT_NAMES.items():
            text = tn.board_text({'verify_agent': key}, {})
            self.assertEqual(text, '與\n' + name + '\n連動成功！')
            self.assertEqual(text.count('\n'), 2)

    def test_agent_names_fit_without_splitting_words(self):
        w, h = self.board_box()
        for name in ('WorkBuddy', 'WorkBuddy Code CLI', 'Claude Code', 'Gemini CLI', 'Codex', 'Cursor'):
            text = '與\n' + name + '\n連動成功！'
            size, lines, lh = st.fit(text, w, h, measure_for)
            self.assertGreaterEqual(size, 14)
            self.assertLessEqual(len(lines) * lh, h)
            for word in name.split():
                self.assertTrue(any(word in line for line in lines),
                                f'{word} was split: {lines}')

    def test_oversized_word_scales_instead_of_breaking(self):
        w, h = self.board_box()
        long_name = 'SuperLongAgentIdentifierX'
        text = '與\n' + long_name + '\n連動成功！'
        size, lines, lh = st.fit(text, w, h, measure_for)
        self.assertTrue(any(long_name in line for line in lines), repr(lines))
        fm = lambda s: len(s) * 10
        self.assertEqual(len(st.wrap(long_name, 10, fm)), 1)      # one whole token, no break
        self.assertLess(st.horizontal_scale(long_name, 50, fm), 1.0)

    def test_cjk_wraps_per_character(self):
        fm = lambda s: len(s) * 10
        text = '連動成功連動成功連動成功'
        lines = st.wrap(text, 50, fm)
        self.assertGreater(len(lines), 1)
        self.assertEqual(''.join(lines), text)

    def test_latin_joiners_stay_inside_one_token(self):
        self.assertEqual(st._tokens("Claude's GPT-4 C++"), ["Claude's", ' ', 'GPT-4', ' ', 'C++'])

    def test_mixed_line_keeps_complete_units(self):
        fm = lambda s: len(s) * 10
        lines = st.wrap('Claude Code 已完成 GPT-4 檢查', 120, fm)
        joined = ''.join(lines)
        for unit in ('Claude Code', 'GPT-4'):
            self.assertIn(unit, joined)
        self.assertEqual(joined.replace(' ', ''), 'ClaudeCode已完成GPT-4檢查'.replace(' ', ''))

    def test_overflow_ellipsis_follows_a_complete_unit(self):
        size, lines, lh = st.fit('WorkBuddy Claude Code Gemini CLI ' * 8, 120, 40, measure_for)
        self.assertEqual(size, 14)
        self.assertTrue(lines[-1].endswith('…'))
        self.assertIn('WorkBuddy', ''.join(lines))


class DeleteTriggerTests(unittest.TestCase):
    """Only a user-authorized, successfully finished file deletion may animate."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='AXI 刪除 中文 ')
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_three_arguments_are_required(self):
        with self.assertRaises(ValueError):
            tn.publish_deletion(str(self.root), target_type='file', success=True)
        with self.assertRaises(ValueError):
            tn.publish_deletion(str(self.root), target_type='file', success=True, user_authorized='yes')
        with self.assertRaises(ValueError):
            tn.publish_deletion(str(self.root), target_type='text', success=True, user_authorized=True)
        with self.assertRaises(ValueError):
            tn.publish_deletion(str(self.root), target_type='file', success=False, user_authorized=True)
        self.assertFalse(tn.consume_deletions(str(self.root)))

    def test_authorized_deletion_is_consumed_once(self):
        tn.publish_deletion(str(self.root), target_type='file', success=True, user_authorized=True)
        self.assertTrue(tn.consume_deletions(str(self.root)))
        self.assertFalse(tn.consume_deletions(str(self.root)))

    def test_stale_or_foreign_event_is_ignored(self):
        ident = tn.publish_deletion(str(self.root), target_type='file', success=True, user_authorized=True)
        path = self.root / (ident + '.delete')
        payload = json.loads(path.read_text(encoding='utf-8'))
        payload['created'] -= 120
        path.write_text(json.dumps(payload), encoding='utf-8')
        self.assertFalse(tn.consume_deletions(str(self.root)))
        forged = self.root / 'forged.delete'
        forged.write_text(json.dumps({'id': 'x', 'event': 'file_deleted', 'target_type': 'file',
                                      'success': True, 'user_authorized': False, 'created': tn.time.time()}),
                          encoding='utf-8')
        self.assertFalse(tn.consume_deletions(str(self.root)))

    def test_no_os_trash_monitor_left(self):
        src = (BASE / 'main.py').read_text(encoding='utf-8')
        self.assertNotIn('TrashMonitor', src)
        self.assertNotIn('file_delete_monitor', src)
        self.assertIn('task_notify.consume_deletions()', src)
        self.assertFalse((BASE / 'file_delete_monitor.py').exists())


class McpToolTests(unittest.TestCase):
    """The MCP surface mirrors the three-argument contract."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='AXI MCP 中文 ')
        self.root = Path(self._tmp.name)
        for name in ('agent_mcp.py', 'task_notify.py'):
            shutil.copy(BASE / name, self.root / name)

    def tearDown(self):
        self._tmp.cleanup()

    def rpc(self, *requests, agent='workbuddy'):
        payload = '\n'.join(json.dumps(r) for r in requests) + '\n'
        proc = subprocess.run([sys.executable, str(self.root / 'agent_mcp.py'), '--agent', agent],
                              input=payload, capture_output=True, text=True, encoding='utf-8')
        return [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]

    def test_schema_lists_three_required_fields(self):
        out = self.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})
        tools = {t['name']: t for t in out[0]['result']['tools']}
        schema = tools['axi_deleted']['inputSchema']
        self.assertEqual(schema['required'], ['target_type', 'success', 'user_authorized'])
        self.assertEqual(set(schema['properties']), {'target_type', 'success', 'user_authorized'})
        self.assertEqual(schema['properties']['target_type']['enum'], ['file'])

    def test_server_version_is_2616(self):
        out = self.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                        'params': {'protocolVersion': '2024-11-05'}})
        self.assertEqual(out[0]['result']['serverInfo']['version'], '2.6.17')

    def test_missing_authorization_is_rejected(self):
        out = self.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                        'params': {'name': 'axi_deleted',
                                   'arguments': {'target_type': 'file', 'success': True}}})
        self.assertTrue(out[0]['result']['isError'])
        self.assertFalse(tn.consume_deletions(str(self.root / 'task_notifications')))

    def test_authorized_deletion_is_queued(self):
        out = self.rpc({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                        'params': {'name': 'axi_deleted',
                                   'arguments': {'target_type': 'file', 'success': True,
                                                 'user_authorized': True}}})
        self.assertFalse(out[0]['result']['isError'])
        self.assertTrue(tn.consume_deletions(str(self.root / 'task_notifications')))


class WindowVisibilityTests(unittest.TestCase):
    """The pet must not silently disappear behind another topmost window."""

    def test_topmost_watchdog_is_wired(self):
        src = (BASE / 'main.py').read_text(encoding='utf-8')
        self.assertIn('def _assert_topmost', src)
        self.assertIn('self._assert_topmost(now)', src)
        self.assertIn('GetWindow(hwnd, 3)', src)          # GW_HWNDPREV: what sits above us
        self.assertIn('0x1 | 0x2 | 0x10', src)            # NOSIZE|NOMOVE|NOACTIVATE
        self.assertIn('other.value != pid.value', src)    # ignore our own bubbles/board

    def test_version_strings_are_2616(self):
        self.assertIn('V2.6.17', (BASE / 'main.py').read_text(encoding='utf-8'))
        self.assertIn('2.6.17', (BASE / 'main.py').read_text(encoding='utf-8'))
        self.assertIn('V2.6.17', (BASE / 'launch.py').read_text(encoding='utf-8'))
        self.assertIn('V2.6.17', (BASE / 'agent_guide.py').read_text(encoding='utf-8'))

    def test_launchers_for_this_version_exist(self):
        for name in ('START_AXI_2617_WINDOWS.bat', 'START_AXI_2617_LIGHT_WINDOWS.bat',
                     'START_AXI_2617_MAC.command', 'START_AXI_2617_LIGHT_MAC.command'):
            self.assertTrue((BASE / name).is_file(), name)


if __name__ == '__main__':
    unittest.main(verbosity=2)
