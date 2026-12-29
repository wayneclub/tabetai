"""Every public command must register its own parser and a callable handler."""
import argparse
import unittest

from tabetai.cli import _Commands
from tabetai.commands.arguments import COMMANDS


class CommandRegistryTest(unittest.TestCase):
    def test_parser_and_handler_agree(self):
        sub = argparse.ArgumentParser().add_subparsers(dest="cmd", required=True)
        commands = _Commands()
        for name, (configure, handler) in COMMANDS.items():
            with self.subTest(command=name):
                configure(sub, name)
                self.assertIn(name, sub.choices)
                self.assertTrue(callable(getattr(commands, handler, None)))
        self.assertEqual(list(sub.choices), list(COMMANDS))
