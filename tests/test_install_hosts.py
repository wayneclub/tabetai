"""Muse asks the user about each new host, so INSTALL.md must name every one a search can reach."""
import re
import unittest
from pathlib import Path

from tabetai.providers import profiles, shared_pool, venue_index

ROOT = Path(__file__).resolve().parents[1]
PROVIDERS = ROOT / "src/tabetai/providers"


def documented():
    text = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
    section = text.split("## First search: Muse network permission prompts", 1)[1].split("\n## ", 1)[0]
    return {name.removeprefix("*.") for name in re.findall(r"`([^`\s]+\.[a-z]+)`", section)}


def missing(hosts):
    names = documented()
    return sorted(host for host in hosts
                  if not any(host == name or host.endswith("." + name) for name in names))


class InstallHostsTest(unittest.TestCase):
    def test_platform_hosts_are_listed(self):
        hosts = {host for profile in profiles.PROFILES for host in (*profile.images, *profile.connects)}
        self.assertEqual(missing(hosts), [])

    def test_client_endpoints_are_listed(self):
        hosts = {host for path in (PROVIDERS / "clients").glob("*.py")
                 for host in re.findall(r"https://([a-z0-9.-]+\.[a-z]+)", path.read_text(encoding="utf-8"))}
        self.assertIn("api.place.naver.com", hosts)
        self.assertEqual(missing(hosts), [])

    def test_index_hosts_are_listed(self):
        hosts = {url.split("/")[2] for url in (venue_index.BASE, shared_pool.ORIGIN)}
        self.assertEqual(missing(hosts), [])


if __name__ == "__main__":
    unittest.main()
