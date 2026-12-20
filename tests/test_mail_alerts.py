from agent.providers.mail_alerts import parse_alert

REKRUTE = '''<a href="https://www.rekrute.com/189770-emploi.html?utm=x">Stage Developpeur Web Rabat</a>
<a href="https://www.rekrute.com/alerte.html?x=1">J'aime l'annonce</a>
<a href="https://www.rekrute.com/189770-emploi.html?utm=y">Lancer 4K</a>'''
EMPLOI = '<a href="https://www.emploi.ma/offre-emploi-maroc/stagiaire-data-casablanca-9721505?utm=1">Stagiaire Data - Casablanca</a><a href="https://www.emploi.ma/unsubscribe/alert/9">cliquez ici</a>'


def test_parse_rekrute_and_emploi():
    r = parse_alert("rekrute", REKRUTE)
    assert [(j.external_id, j.title) for j in r] == [("189770", "Stage Developpeur Web Rabat")]
    assert r[0].url == "https://www.rekrute.com/189770-emploi.html"
    e = parse_alert("emploi.ma", EMPLOI)
    assert [j.external_id for j in e] == ["9721505"]
