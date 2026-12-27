"""Only the user's nine brokers are collected, read and shown."""

from app.brokers import allowed_broker, mentions_allowed
from app.research.sources import BROKERS
from app.sources import BROKERAGE_FEEDS, PREFERRED_BROKERS


def test_only_listed_brokers_are_allowed():
    for name in ("Morgan Stanley", "Motilal Oswal", "J.P. Morgan", "Goldman Sachs", "HDFC Securities",
                 "Axis Direct", "ICICI Direct", "Jefferies India", "Kotak Institutional Equities"):
        assert allowed_broker(name), name
    for name in ("Nuvama", "CLSA", "Nomura", "UBS", "Prabhudas Lilladher", "Arihant Capital",
                 "ICICI Prudential AMC", "MarketsMojo", ""):
        assert not allowed_broker(name), name
    assert mentions_allowed("Jefferies raises target on Infosys")
    assert not mentions_allowed("Nomura raises target on Infosys")


def test_every_search_and_site_belongs_to_the_list():
    assert all(allowed_broker(b["name"]) for b in PREFERRED_BROKERS)
    assert all(allowed_broker(b["name"]) for b in BROKERS)
    assert {f.key for f in BROKERAGE_FEEDS} == {f"pref_{b['key']}" for b in PREFERRED_BROKERS}
