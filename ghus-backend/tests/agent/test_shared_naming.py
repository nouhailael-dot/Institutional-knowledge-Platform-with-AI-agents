"""Monitor's identity quote uses the platform's one naming rule (16 Dec 2026)."""
from agents.collection.update_reader import identity_unsupported, quote_names_itself


def test_an_acronym_or_short_name_names_it():
    assert quote_names_itself("Agribusiness & Water Council of Arizona", "https://www.azagwater.org/",
                              "The ABWC represents Arizona agriculture.", ("ABWC",))
    assert quote_names_itself("UA Maricopa Agricultural Center", "",
                              "The Maricopa Agricultural Center is a research farm.")
    assert not quote_names_itself("Agribusiness & Water Council of Arizona", "",
                                  "The ABWC represents Arizona agriculture.")   # not known by it


def test_the_identity_check_takes_the_records_other_names():
    quote = "CAP delivers Colorado River water to central Arizona."
    asked = {"status": "confirmed", "quote": quote}
    texts = {"https://www.cap-az.com/": f"About us. {quote}"}
    name = "Central Arizona Water Conservation District"
    assert identity_unsupported(asked, name=name, website="", texts=texts) is not None
    assert identity_unsupported(asked, name=name, website="", texts=texts,
                                other_names=("Central Arizona Project", "CAP")) is None
