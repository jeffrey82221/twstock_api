"""Places of incorporation as companies write them in Exhibit 21, and the country each belongs to."""
from __future__ import annotations

import re
from typing import Optional

US_STATES = {
    "Alabama": "AL|Ala", "Alaska": "AK", "Arizona": "AZ|Ariz", "Arkansas": "AR|Ark", "California": "CA|Calif|Cal", "Colorado": "CO|Colo", "Connecticut": "CT|Conn",
    "Delaware": "DE|Del|D E|Deleware|Delware|Delaware LLC", "Florida": "FL|Fla", "Georgia": "GA", "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL|Ill",
    "Indiana": "IN|Ind", "Iowa": "IA", "Kansas": "KS|Kan", "Kentucky": "KY|Ky", "Louisiana": "LA|La", "Maine": "ME", "Maryland": "MD|Md", "Massachusetts": "MA|Mass|Massachussetts",
    "Michigan": "MI|Mich", "Minnesota": "MN|Minn", "Mississippi": "MS|Miss", "Missouri": "MO|Mo", "Montana": "MT", "Nebraska": "NE|Neb", "Nevada": "NV|Nev",
    "New Hampshire": "NH|N H", "New Jersey": "NJ|N J", "New Mexico": "NM", "New York": "NY|N Y", "North Carolina": "NC|N C", "North Dakota": "ND", "Ohio": "OH",
    "Oklahoma": "OK|Okla", "Oregon": "OR|Ore", "Pennsylvania": "PA|Pa|Penn", "Rhode Island": "RI|R I", "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN|Tenn",
    "Texas": "TX|Tex", "Utah": "UT", "Vermont": "VT|Vt", "Virginia": "VA|Va", "Washington": "WA|Wash|Washington State", "West Virginia": "WV", "Wisconsin": "WI|Wis|Wisc",
    "Wyoming": "WY", "District of Columbia": "DC|D C|Washington D C|Washington DC", "Puerto Rico": "PR|P R"}

COUNTRIES = {
    "Taiwan": "Taiwan R O C|Taiwan ROC|Taiwan Republic of China|Republic of China|Republic of China Taiwan|R O C|ROC|Taiwan Province of China|Taiwan Province|Taipei|Taipei Taiwan|Taiwan China|Chinese Taipei|Republic of Taiwan|Taiwan PRC|Taiwan P R C|Hsinchu Taiwan",
    "China": "Peoples' Republic of China|People's Republic of China|Peoples Republic of China|P R C|PRC|P R China|PR China|P R of China|PR of China|The People's Republic of China|China PRC|China P R C|Mainland China|Shanghai|Beijing|Shenzhen|Shanghai China|Beijing China|Suzhou China|Shenzhen China|Tianjin China|Wuxi China|Suzhou|Tianjin",
    "Hong Kong": "Hong Kong SAR|Hong Kong China|Hong Kong SAR China|HK|Hongkong|Hong Kong S A R", "Macau": "Macao|Macau SAR|Macao SAR",
    "United States": "USA|U S A|US|U S|United States of America|Federal|U S Federal",
    "United Kingdom": "UK|U K|England|England and Wales|England & Wales|Great Britain|Scotland|Wales|Northern Ireland|United Kingdom England|England UK|Britain|United Kingdom England and Wales",
    "Congo": "Congo Republic|Republic of Congo|Republic of the Congo", "South Korea": "Korea|Republic of Korea|Korea Republic of|Korea South|South Korea Republic of|Seoul Korea|S Korea|Rep of Korea", "Japan": "Tokyo|Tokyo Japan",
    "Singapore": "Republic of Singapore|Singapore Republic of", "Malaysia": "Labuan|Labuan Malaysia|Malaysia Labuan", "Netherlands": "The Netherlands|Holland|Netherlands The|Kingdom of the Netherlands|NL",
    "Germany": "Federal Republic of Germany|Deutschland|West Germany|Germany Federal Republic of", "Ireland": "Republic of Ireland|Ireland Republic of|Eire",
    "Barbados": "Barbados West Indies|Barbados W I", "Cayman Islands": "Cayman|Caymen Islands|Grand Cayman|Cayman Islands B W I|Cayman Island|The Cayman Islands|Cayman Is|Grand Cayman Islands|Cayman Islands BWI",
    "British Virgin Islands": "BVI|B V I|Virgin Islands British|British V I|B V Islands|The British Virgin Islands|Tortola|British Virgin Island", "US Virgin Islands": "U S Virgin Islands|USVI|U S V I|Virgin Islands US|Virgin Islands U S|Virgin Islands|St Thomas",
    "Canada": "Canadian|Canadian Federal|Canada Federal|Ontario|Quebec|British Columbia|Alberta|Nova Scotia|Manitoba|New Brunswick|Saskatchewan|Ontario Canada|Canada Ontario|Quebec Canada|Canada Quebec|Nova Scotia Canada|Canada Nova Scotia|British Columbia Canada|Canada British Columbia|Alberta Canada|Canada Alberta|New Brunswick Canada|Canada Federal|Federal Canada|Newfoundland",
    "Australia": "New South Wales|Victoria|Queensland|New South Wales Australia|Victoria Australia|Australia Victoria|Western Australia", "Russia": "Russian Federation|The Russian Federation", "Czech Republic": "Czechia|The Czech Republic|Czech Rep",
    "Slovakia": "Slovak Republic|The Slovak Republic", "Turkey": "Turkiye|Türkiye", "Vietnam": "Viet Nam|Socialist Republic of Vietnam", "United Arab Emirates": "UAE|U A E|Dubai|Dubai UAE|Dubai United Arab Emirates|Abu Dhabi|United Arab Emirates Dubai",
    "Philippines": "The Philippines|Republic of the Philippines|Phillipines|Philippine", "Mexico": "Mexico City|Mexico D F", "Brazil": "Brasil|Sao Paulo", "Switzerland": "Swiss|Swiss Confederation", "Israel": "State of Israel",
    "Bahamas": "The Bahamas|Bahamas The", "Ivory Coast": "Cote d'Ivoire|Côte d'Ivoire", "North Macedonia": "Macedonia|Republic of Macedonia|FYR Macedonia", "Myanmar": "Burma", "Curacao": "Curaçao|Netherlands Antilles|The Netherlands Antilles|Netherland Antilles|N V Netherlands Antilles",
    "Isle of Man": "", "Jersey": "Jersey Channel Islands|Channel Islands|Jersey C I|Channel Islands Jersey", "Guernsey": "Guernsey Channel Islands", "South Africa": "Republic of South Africa|RSA|Republic of S Africa", "Saudi Arabia": "Kingdom of Saudi Arabia|KSA",
    "Luxembourg": "Luxemburg|Grand Duchy of Luxembourg", "Poland": "Republic of Poland", "Spain": "Kingdom of Spain|Espana", "Italy": "Republic of Italy|Italia", "France": "Republic of France", "Thailand": "Kingdom of Thailand", "Sweden": "Kingdom of Sweden",
    "Denmark": "Kingdom of Denmark", "Argentina": "Republic of Argentina|Argentina Republic", "Ukraine": "The Ukraine", "Belarus": "Republic of Belarus", "Serbia": "Republic of Serbia|Serbia and Montenegro", "Bosnia and Herzegovina": "Bosnia|Bosnia Herzegovina|Bosnia & Herzegovina",
    "Trinidad and Tobago": "Trinidad|Trinidad & Tobago", "Panama": "Republic of Panama", "Mauritius": "Republic of Mauritius", "India": "Republic of India|Bangalore India|Mumbai India", "Indonesia": "Republic of Indonesia", "Bermuda": "Hamilton Bermuda|Bermuda Islands"}
for _name in ("Afghanistan|Albania|Algeria|Andorra|Angola|Anguilla|Antigua and Barbuda|Armenia|Aruba|Austria|Azerbaijan|Bahrain|Bangladesh|Barbados|Belgium|Belize|Benin|Bhutan|Bolivia|Botswana|Brunei|Bulgaria"
              "|Burkina Faso|Cambodia|Cameroon|Chad|Chile|Colombia|Congo|Cook Islands|Costa Rica|Croatia|Cuba|Cyprus|Dominica|Dominican Republic|Ecuador|Egypt|El Salvador|Estonia|Ethiopia|Fiji|Finland|French Polynesia"
              "|Gabon|Ghana|Gibraltar|Greece|Grenada|Guadeloupe|Guam|Guatemala|Guinea|Guyana|Haiti|Honduras|Hungary|Iceland|Iran|Iraq|Jamaica|Jordan|Kazakhstan|Kenya|Kuwait|Kyrgyzstan|Laos|Latvia|Lebanon|Lesotho"
              "|Liberia|Libya|Liechtenstein|Lithuania|Madagascar|Malawi|Mali|Malta|Marshall Islands|Martinique|Moldova|Monaco|Mongolia|Montenegro|Morocco|Mozambique|Namibia|Nepal|New Caledonia|New Zealand|Nicaragua|Niger"
              "|Nigeria|Norway|Oman|Pakistan|Papua New Guinea|Paraguay|Peru|Portugal|Qatar|Romania|Rwanda|Samoa|San Marino|Senegal|Seychelles|Sierra Leone|Slovenia|Sri Lanka|St Lucia|St Kitts and Nevis|Sudan|Suriname"
              "|Swaziland|Syria|Tajikistan|Tanzania|Togo|Tunisia|Turkmenistan|Turks and Caicos Islands|Uganda|Uruguay|Uzbekistan|Vanuatu|Venezuela|Yemen|Zambia|Zimbabwe|Sint Maarten|Cape Verde|Reunion|Western Samoa").split("|"):
    COUNTRIES.setdefault(_name, "")

_PREFIX = re.compile(r"^(?:the )?(?:state|commonwealth|province|kingdom|republic|laws|law) of (?:the )?", re.I)
_SUFFIX = re.compile(r"\s+(?:usa|u s a|u s|us|corporation|corp|company|limited partnership|l p|lp|llc|l l c|inc|limited liability company|general partnership|partnership|statutory trust|business trust)$", re.I)


_COMPANY = re.compile(r"\b(?:inc|corp|corporation|company|co|llc|ltd|limited|l\.?p|gmbh|s\.?a|b\.?v|n\.?v|a\.?g|pte|pty|plc|sdn|bhd|s\.?a\.?r\.?l|s\.?r\.?l|k\.?k|kft|ltda)\b", re.I)


def _key(text: str) -> str:
    return re.sub(r"[^\w'&]+", " ", text.replace("’", "'")).replace("_", " ").strip().lower()


_LOOKUP: dict[str, tuple[str, str]] = {}
for _table, _is_state in ((US_STATES, True), (COUNTRIES, False)):       # a country wins over a state's abbreviation
    for _name, _others in _table.items():
        for _written in [_name, *filter(None, _others.split("|"))]:
            _LOOKUP[_key(_written)] = (_name, "United States" if _is_state else _name)
_LOOKUP["georgia"] = ("Georgia", "")                                    # the state or the country: not decided here
_TWO_LETTERS = {k for k in _LOOKUP if len(k) == 2}


ADJECTIVES = {k: v for pair in ("american=United States|argentine=Argentina|argentinian=Argentina|australian=Australia|austrian=Austria|belgian=Belgium|brazilian=Brazil|british=United Kingdom|english=United Kingdom"
              "|canadian=Canada|chilean=Chile|chinese=China|colombian=Colombia|croatian=Croatia|czech=Czech Republic|danish=Denmark|dutch=Netherlands|egyptian=Egypt|estonian=Estonia|finnish=Finland|french=France|german=Germany"
              "|greek=Greece|hungarian=Hungary|indian=India|indonesian=Indonesia|irish=Ireland|israeli=Israel|italian=Italy|japanese=Japan|korean=South Korea|latvian=Latvia|lithuanian=Lithuania|malaysian=Malaysia|mexican=Mexico"
              "|new zealand=New Zealand|norwegian=Norway|peruvian=Peru|philippine=Philippines|polish=Poland|portuguese=Portugal|romanian=Romania|russian=Russia|singaporean=Singapore|slovak=Slovakia|slovakian=Slovakia|spanish=Spain"
              "|swedish=Sweden|swiss=Switzerland|taiwanese=Taiwan|thai=Thailand|turkish=Turkey|ukrainian=Ukraine|venezuelan=Venezuela|vietnamese=Vietnam|bermudian=Bermuda").split("|") for k, v in [pair.split("=")]}


_WRAPPED = re.compile(r"^\s*[(\[{]\s*(.*?)\s*[)\]}]\s*$")
_SAID = re.compile(r"^(?:(?:a|an)\s+)?(?:organi[sz]ed|incorporated|registered|formed|domiciled)\s+(?:in|under the laws of|[-–—:])\s+(?:the\s+)?", re.I)
_TWO = re.compile(r"^(.{2,40}?)\s*(?:[(\[]\s*(.{2,40}?)\s*[)\]]|\s[-–—]+\s*(.{2,40})|[-–—/:;]\s*(.{2,40}))$")


def find(text: str, adjectives: bool = False) -> Optional[tuple[str, str]]:
    """(place, country) if `text` is nothing but a place, a city in front of it allowed ("Durban, South Africa"). The
    country is "" for "Georgia", which may be either. `adjectives`: "German" counts too."""
    found = _one(text, adjectives)
    if found:
        return found
    inner = _WRAPPED.match(text)
    plain = _SAID.sub("", inner[1] if inner else text.strip())
    if plain != text and (found := _one(plain, adjectives)):
        return found
    two = _TWO.match(plain)                                   # "USA (Delaware)", "UK - Scotland", "Delaware, USA"
    if two:
        other = next(filter(None, two.groups()[1:]))
        first, second = _one(two[1]), _one(other)
        if first and not second and two[2] and first[0] == first[1] and not _COMPANY.search(other):
            return first                                       # "Japan (Kanagawa)"
        if first and second:
            if {first[0], second[0]} == {"Georgia", "United States"}:
                return "Georgia", "United States"
            if first[1] == second[1]:
                return second if first[0] == first[1] else first
    return None


def _one(text: str, adjectives: bool = False) -> Optional[tuple[str, str]]:
    text = re.sub(r"[\s,(\-–]+cont(?:inued|['’]d|\.)?\s*\)?\.?\s*$", "", text, flags=re.I)      # "France cont."
    text = re.sub(r"\s*,?\s*\(?special administrative region\)?(?: of china)?\s*$", "", text, flags=re.I)
    cleaned = re.sub(r"[(\[]\s*\d+\s*[)\]]|[*†‡§]+|\d+(?:\.\d+)?\s*%", " ", text)
    key = _key(cleaned)
    if not key or len(key) > 60:
        return None
    if len(key) == 2 and key in _TWO_LETTERS and not cleaned.strip(" .,()").isupper():
        return None
    for candidate in (key, _PREFIX.sub("", key), _SUFFIX.sub("", key), _SUFFIX.sub("", _PREFIX.sub("", key))):
        if candidate in _LOOKUP:
            return _LOOKUP[candidate]
    if adjectives and key in ADJECTIVES:
        return ADJECTIVES[key], ADJECTIVES[key]
    if "," in cleaned and not _COMPANY.search(cleaned) and len(tail := cleaned.rsplit(",", 1)[1].strip()) > 2 and re.fullmatch(r"[^\W\d][\w .'’()/-]{1,40}", cleaned.rsplit(",", 1)[0].strip()):
        return _one(tail)
    return None


_FORMS = {"gmbh": {"Germany", "Austria", "Switzerland"}, "b.v.": {"Netherlands", "Belgium", "Curacao"}, "k.k.": {"Japan"}, "sdn": {"Malaysia"},
          "s.p.a.": {"Italy"}, "pty": {"Australia", "South Africa"}, "oy": {"Finland"}, "kft": {"Hungary"}, "pte": {"Singapore"}}
_AMBIGUOUS = {"Georgia", "Jersey", "United States", "Guinea", "Jordan", "Chad", "Mali", "Niger"}
_IN_NAME = re.compile(r"\b(" + "|".join(re.escape(c) for c in COUNTRIES if c not in _AMBIGUOUS) + r")\b", re.I)


def hinted(name: str) -> set[str]:
    """Countries the name of a company points to: "Alpha GmbH", "Alpha Japan Ltd.". Only used to tell which of two
    readings of a list fits; never as the place of a company."""
    for form, countries in _FORMS.items():
        if re.search(rf"(?<!\w){re.escape(form)}(?!\w)", name, re.I):
            return countries
    found = {c.title() for c in _IN_NAME.findall(name)}
    return found if len(found) == 1 else set()
