"""Which databases a workflow may connect to."""

from __future__ import annotations

import pytest

from api.utils.db_hosts import DatabaseHostPolicy, HostRefused


def policy(*entries, **names_to_addresses):
    """A policy whose name resolution is a fixed table, so no test depends on DNS."""
    table = {name.replace("_", "."): addrs for name, addrs in names_to_addresses.items()}

    def resolver(host: str):
        if host in table:
            return table[host]
        raise HostRefused("Database host could not be resolved")

    return DatabaseHostPolicy(tuple(entries), resolver=resolver)


def refused(p, host):
    with pytest.raises(HostRefused):
        p.check(host)


def test_nothing_is_allowed_until_the_operator_lists_it():
    p = policy()
    for host in ("db.example.org", "10.1.2.3", "203.0.113.9"):
        refused(p, host)


def test_a_listed_name_is_allowed_whatever_it_resolves_to_if_acceptable():
    p = policy("omop-db.example.org", **{"omop-db_example_org": ["10.20.30.40"]})
    p.check("omop-db.example.org")
    p.check("OMOP-DB.Example.Org")


def test_an_unlisted_name_is_refused():
    p = policy("omop-db.example.org", **{"other_example_org": ["10.20.30.40"]})
    refused(p, "other.example.org")


def test_an_address_inside_a_listed_network_is_allowed_and_one_outside_is_not():
    p = policy("10.20.0.0/16")
    p.check("10.20.30.40")
    refused(p, "10.21.0.1")
    refused(p, "203.0.113.9")


def test_a_listed_address_is_allowed():
    p = policy("10.20.30.40")
    p.check("10.20.30.40")
    refused(p, "10.20.30.41")


def test_a_name_in_a_listed_network_is_allowed_only_if_every_address_is():
    p = policy("10.20.0.0/16", inside_example_org=["10.20.1.1", "10.20.1.2"], mixed_example_org=["10.20.1.1", "10.99.0.1"])
    p.check("inside.example.org")
    refused(p, "mixed.example.org")


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "127.1.2.3", "169.254.169.254", "169.254.0.1", "0.0.0.0", "224.0.0.1", "240.0.0.1", "::1", "fe80::1", "::", "ff02::1"],
)
def test_some_addresses_are_never_acceptable_even_if_listed(address):
    p = policy("127.0.0.0/8", "169.254.0.0/16", "0.0.0.0/8", "224.0.0.0/4", "240.0.0.0/4", "::1/128", "fe80::/10", "ff00::/8", address)
    refused(p, address)


@pytest.mark.parametrize("address", ["::ffff:127.0.0.1", "::ffff:169.254.169.254", "::ffff:0.0.0.0"])
def test_an_ipv4_address_written_as_ipv6_is_judged_as_the_ipv4_address(address):
    refused(policy("::ffff:0:0/96"), address)


def test_an_ipv4_address_written_as_ipv6_is_matched_against_ipv4_networks():
    """Judged as the IPv4 address it is, in both directions: allowed when listed, refused when not."""
    p = policy("10.20.0.0/16")
    p.check("::ffff:10.20.30.40")
    refused(p, "::ffff:10.99.0.1")


def test_a_listed_name_that_resolves_to_a_forbidden_address_is_refused():
    p = policy("db.example.org", db_example_org=["127.0.0.1"])
    refused(p, "db.example.org")
    p = policy("db.example.org", db_example_org=["10.0.0.5", "169.254.169.254"])
    refused(p, "db.example.org")


@pytest.mark.parametrize("name", ["localhost", "LOCALHOST", "db.localhost"])
def test_localhost_is_never_acceptable(name):
    refused(policy(name, **{name.lower().replace(".", "_"): ["10.0.0.5"]}), name)


def test_a_private_address_needs_the_list_like_any_other():
    refused(policy("203.0.113.0/24"), "192.168.1.5")
    policy("192.168.0.0/16").check("192.168.1.5")


def test_ipv6_in_a_listed_network_is_allowed():
    policy("fd00::/8").check("fd00::5")
    refused(policy("fd00::/8"), "fc00::5")


@pytest.mark.parametrize(
    "host",
    ["", "   ", None, "db host", "db/x", "user@db", "db:5432", "http://db", "db..example", "-db", "db-", "db;drop", "db\nx", "db\x00", "x" * 254, "dé.example.org"],
)
def test_a_value_that_is_not_a_host_is_refused(host):
    refused(policy("db", "db.example.org", "10.0.0.0/8"), host)


def test_a_name_that_does_not_resolve_is_refused():
    refused(policy("gone.example.org"), "gone.example.org")


@pytest.mark.parametrize("form", ["127.1", "2130706433", "0x7f.1", "0177.0.0.1"])
def test_odd_spellings_of_loopback_are_resolved_before_they_are_judged(form):
    """These are names to this check, and the system resolver reads them as 127.0.0.1."""
    p = DatabaseHostPolicy(("127.0.0.0/8", form))
    with pytest.raises(HostRefused):
        p.check(form)
