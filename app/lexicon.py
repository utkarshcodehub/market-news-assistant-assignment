"""Every word list and pattern the rules mode uses, in one reviewable place.

Nothing here mentions a particular company. English plus common Hinglish (Hindi in Latin letters)
and a few Devanagari words. Patterns are case-insensitive.
"""
from __future__ import annotations

import re


def rx(pattern: str) -> "re.Pattern[str]":
    return re.compile(pattern, re.IGNORECASE)


# ---- event types, in priority order per sentence ----
EVENT_PATTERNS = [
    ("recall", rx(r"\brecall(?:s|ed|ing)?\b|vapas\s+mang(?:a|wa)|\u0935\u093e\u092a\u0938\s*\u092e\u0902\u0917")),
    ("fire", rx(r"\u0906\u0917\s*\u0932\u0917|\bfire\s+(?:broke|erupted|swept|gutted|at|in|on)\b|\bcaught\s+fire\b|\bblaze\b|\bgutted\b|"
                r"\baag\s+lag|(?<!under )\bfire\b(?!d)")),
    ("layoffs", rx(r"\u091b\u0902\u091f\u0928\u0940|\blay(?:s|ing)?\s*off\b|\blayoffs?\b|\blaid\s+off\b|\bjob\s+cuts?\b|\bretrench\w*|"
                   r"\bcut(?:s|ting)?\s+(?:\d[\d,]*\s+)?(?:jobs|positions|workforce|staff)\b|\bchhatni\b|"
                   r"\bheadcount\s+(?:cut|reduction)\b|\bnaukri\w*\s+(?:khatam|gayi|gaye)")),
    ("acquisition", rx(r"\u0905\u0927\u093f\u0917\u094d\u0930\u0939\u0923|\bacqui(?:re|res|red|ring|sition|sitions)\b|\btake\s?over\b|\bmerg(?:e|er|es|ed|ing)\b|"
                       r"\bbuyout\b|\bbuy(?:s|ing)?\s+(?:a\s+|the\s+)?(?:stake|firm|company|maker|unit|rival)\b|"
                       r"\bmay\s+buy\b|\bbid\s+for\b|\bkhareed\w*\s+(?:sakta|sakti|rahi|raha)")),
    ("order_win", rx(r"\b(?:wins?|won|bags?|bagged|secur(?:es|ed)|lands?|landed|clinch(?:es|ed)|awarded|"
                     r"signs?|signed|bagh?a)\b.{0,60}?\b(?:orders?|contracts?|deals?|tenders?|projects?|agreements?)\b|"
                     r"\b(?:order|contract|deal)\s+(?:worth|win|book)\b|\bsupply\s+deal\b|\bfleet\s+order\b|"
                     r"\b(?:order|contract|tender)\b.{0,24}\b(?:mil[aei]|mili|jeet[aei]|jita)\b")),
    ("regulatory", rx(r"\bregulat\w+|\bsebi\b|\brbi\b|\bprobe[ds]?\b|\binvestigat\w+|\bpenalt(?:y|ies)\b|"
                      r"\bfined?\b|\bnotice\b|\bapproval\b|\bapprov(?:es|ed)\s+by\b|\blicen[cs]e\b|\bbanned?\b|"
                      r"\bantitrust\b|\bsanction(?:s|ed)?\b|\bscanner\b|\bshow[- ]cause\b|\bcompetition\s+commission\b|"
                      r"\bfda\b|\bcdsco\b|\bcompliance\b")),
    ("results", rx(r"\u092e\u0941\u0928\u093e\u092b\u093e|\u0924\u093f\u092e\u093e\u0939\u0940|\bresults?\b|\bearnings?\b|\bnet\s+(?:profit|loss|income)\b|\bprofits?\b|\bebitda\b|"
                   r"\bturnover\b|\bquarterly\b|\bquarter\b|\bq[1-4]\b|\bnet\s+loss\b|\bmunafa\b|\bnafa\b|"
                   r"\brevenue\s+(?:rose|fell|grew|jumped|declined|stood|of|was|came|up|down|growth)\b")),
    ("other", rx(r"\blawsuit|\bsued?\b|\blitigation\b|\bresign\w*|\bsteps?\s+down\b|\bappoint\w*|\blaunch\w*|"
                 r"\bunveil\w*|\bpartnership\b|\btie-?up\b|\bjoint\s+venture\b|\bexpan(?:d|ds|sion|ded)\b|"
                 r"\bopens?\b|\bshut(?:s|ting)?\s*down\b|\blost\b.{0,40}\b(?:client|customer|contract|order)s?\b|"
                 r"\bstrike\b|\bdata\s+breach\b|\bdefault(?:ed|s)?\b|\bdowngrad\w+|\bupgrad\w+|\bdividend\b|"
                 r"\bbuyback\b|\bstake\s+sale\b|\bfund(?:ing|raise)\b|\bipo\b|\bdelist\w*|\bsettlement\b|"
                 r"\bmislead\w*|\bfraud\b|\bscam\b|\ballegation\w*")),
]

# ---- reporting stance ----------------------------------------------------------------------------
DENIAL = rx(r"\b(?:denied|denies|deny|denying|dismiss(?:ed|es)\s+(?:the\s+)?(?:reports?|claims?|rumou?rs?|speculation|allegations?)|refut(?:e|ed|es)|baseless|false\s+report|"
            r"no\s+plans\s+(?:to|for)|not\s+in\s+talks|rubbished|(?:rumou?rs?|reports?)\s+(?:are|is|were|was)\s+"
            r"(?:false|untrue|incorrect)|clarif(?:ied|ies)\s+that|inkaar|khandan|nakara)\b")
CORRECTION = rx(r"\bcorrection\b|\bcorrected\b|\bcorrigendum\b|\brevised\b|\brestated\b|"
                r"\bnot\s+[\d,\.]+\b.{0,60}?\b(?:as|than)\s+(?:previously\s+|earlier\s+)?(?:reported|stated|announced)\b|"
                r"\bas\s+(?:previously\s+)?reported\s+earlier\b|\bearlier\s+(?:reported|stated)\b|\bsudhar\b")
RUMOUR = rx(r"\bpeople\s+familiar\b|\bsources?\s+(?:said|say|told|close)\b|\baccording\s+to\s+(?:sources|people)\b|"
            r"\bunconfirmed\b|\brumou?rs?\b|\breportedly\b|\bspeculat\w+|\bis\s+in\s+talks\b|\bin\s+talks\s+(?:to|with|for)\b|"
            r"\bmay\s+(?:acquire|buy|bid|launch|cut|lay|merge|sell|raise|announce|exit|shut|recall|face|lose)\b|"
            r"\bcould\s+(?:acquire|buy|bid|merge|cut|lay|sell)\b|\blikely\s+to\b|\bmulls?\b|\bconsidering\b|"
            r"\bexploring\b|\bmarket\s+buzz\b|\bafwah\b|\bsuna\s+hai\b")

# ---- sentiment (weights: 2 strong, 1 ordinary) ---------------------------------------------------
POSITIVE = [
    (2, rx(r"\brecord\b|\bsurg(?:e|es|ed|ing)\b|\bsoar(?:s|ed|ing)?\b|\bjump(?:s|ed)?\b|\bbeat(?:s)?\b|\bbag(?:s|ged)?\b|"
           r"\bboost\w*|\bapproval\b|\bapproved\b|\bstrong\w*|\brobust\b|\brall(?:y|ies|ied)\b|\bbreakthrough\b|"
           r"\boutperform\w*|\bwins?\b|\bwon\b|\bwon\b|\bwin\b|\btezi\b|\bbehtar\b|\bjeet\w*")),
    (1, rx(r"\brose\b|\brises?\b|\bgrew\b|\bgrowth\b|\bgains?\b|\bgained\b|\bimprov\w+|\bhealthy\b|\bsteady\b|"
           r"\bhelped\b|\bexpands?\b|\bhigher\s+(?:profit|sales|revenue|demand)\b|\bup\s+\d|\bbadh\w*|"
           r"\bupgrad\w+|\bdividend\b|\bwelcomed\b|\bpositive\b|\u092c\u0922\u093c\w*")),
]
NEGATIVE = [
    (2, rx(r"\brecall\w*|\bfire\b|\blawsuit\w*|\bsued\b|\bprobe[ds]?\b|\bpenalt(?:y|ies)\b|\bfraud\b|\bscam\b|\bdefault\w*|"
           r"\bbankrupt\w*|\bblow\b|\blost\b|\bloses?\b|\blay(?:s|ing)?\s*off\b|\blayoffs?\b|\blaid\s+off\b|\bplung\w+|"
           r"\bcrash\w*|\bslump\w*|\bslash(?:ed|es)?\b|\bhalted\b|\bstopped\b|\boverheat\w*|\bbreach\w*|\bscandal\b|"
           r"\bdowngrad\w+|\bsetback\b|\bscanner\b|\bgir\s+gaya\b|\bgira\b|\bgiri\b|\bkamzor\b|\bnuksan\b|\bghata\b|"
           r"\bgirawat\b|\bretrench\w*|\bshut(?:s|ting)?\s*down\b|\u0917\u093f\u0930\w*|\u0918\u093e\u091f\u093e")),
    (1, rx(r"\bfell\b|\bfalls?\b|\bfalling\b|\bdrop(?:s|ped)?\b|\bdeclin\w+|\bweak\w*|\bloss(?:es)?\b|\bmislead\w*|"
           r"\bconcerns?\b|\bnotice\b|\bshow[- ]cause\b|\bdelay\w*|\bshortfall\b|\brisks?\b|\bwarn\w*|\bscrutiny\b|\bhigher\s+(?:input\s+)?costs?\b|"
           r"\bpressure\b|\bcut\b|\bnegative\b|\ballegation\w*|\bworse\w*|\bbura\b|\bkharab\b|\bdikkat\b")),
]
NEGATORS = {"no", "not", "never", "without", "nahi", "nahin", "na", "mat", "hardly", "neither", "nor"}
CONTRAST = rx(r"\bbut\b|\bhowever\b|\balthough\b|\bthough\b|\bwhile\b|\bwhereas\b|\byet\b|\bdespite\b|"
              r"\beven\s+as\b|\bjabki\b|\blekin\b|\bpar\b|;")

# Prior sentiment of an event type (added as one pseudo-clause)
TYPE_PRIOR = {"recall": -2, "fire": -2, "layoffs": -2, "order_win": 2}

# ---- the weak-alias guard: words that make "a company called X" plausible --------------------------
BUSINESS_CONTEXT = rx(r"\bshares?\b|\bstocks?\b|\bprofits?\b|\brevenue\b|\bcrore\b|\blakh\b|\bquarter\w*|\bresults?\b|"
                      r"\bearnings?\b|\border\b|\bdeal\b|\bcontract\b|\brecall\w*|\bplant\b|\bfactory\b|\bceo\b|"
                      r"\bchairman\b|\bcompany\b|\bfirm\b|\bgroup\b|\bltd\b|\bregulat\w+|\bacqui\w+|\bannounc\w+|"
                      r"\bsaid\b|\bsays\b|\bposted\b|\breported\b|\bemployees?\b|\bdemand\b|\binvestors?\b|\bmarket\b|"
                      r"\bsales\b|\bunits?\b|\bproduction\b|\bboard\b|\bmanagement\b|\bbusiness\b|\bprobe\b|\blawsuit\b|"
                      r"\bprofit\b|\bkamayi\b|\bkampani\b|\bcompany\b")

# Business NOUNS only (no "said"/"announced"): decides whether a bare alias is plausibly a company in THIS sentence.
STRONG_CONTEXT = rx(r"\bshares?\b|\bstocks?\b|\bprofits?\b|\brevenue\b|\bcrore\b|\blakh\b|\bquarter\w*|\bresults?\b|"
                    r"\bearnings?\b|\borders?\b|\bdeals?\b|\bcontracts?\b|\btenders?\b|\brecall\w*|\bplants?\b|\bfactory\b|\bceo\b|"
                    r"\bchairman\b|\bcompany\b|\bfirm\b|\bltd\b|\bregulat\w+|\bacqui\w+|\bemployees?\b|\binvestors?\b|"
                    r"\bsales\b|\bunits?\b|\bproduction\b|\bmanagement\b|\bprobe\b|\blawsuit\b|\blayoffs?\b|\bkampani\b|"
                    r"\bmunafa\b|\bkamayi\b|\bgrowth\b|\bguidance\b|\bdividend\b|\bsubsidiary\b|\bstake\b")

# A company named only as a rival / comparison inside someone else's sentence is not that sentence's subject.
PERIPHERAL = rx(r"(?:\brivals?|\bcompetitors?|\bbeating|\bbeat|\boutbid|\bversus|\bvs\.?|\bagainst|\bunlike|"
                r"\bcompared\s+(?:with|to)|\bahead\s+of|\bbehind|\binstead\s+of|\bover)\s+(?:\w+\s+){0,2}$")

# Sector words that distinguish same-alias companies ("Zentara Foods" vs "Zentara Finance").
# The distinguishing word is the part of the registered name that is not the alias.
SECTOR_WORDS = {
    "foods": "food packaged packaging snack grocery rural dairy farm plant factory brand consumer kitchen biscuit "
             "beverage staples agri crop harvest retail pantry",
    "food": "food packaged packaging snack grocery rural dairy farm plant factory consumer",
    "finance": "loan loans lending lender credit bank banking nbfc deposit deposits interest rate rates borrower "
               "borrowers microfinance regulator rbi npa defaults mortgage insurance wealth",
    "financial": "loan lending credit bank banking nbfc deposit interest borrower regulator rbi npa",
    "bank": "loan lending credit deposit interest branch borrower rbi npa",
    "motors": "vehicle vehicles scooter scooters car cars bike bikes ev battery dealer dealers showroom engine auto "
              "automobile fleet units recall",
    "motor": "vehicle scooter car bike ev battery dealer showroom engine auto",
    "auto": "vehicle scooter car bike ev battery dealer showroom engine",
    "pharma": "drug drugs medicine medicines clinical trial trials fda approval patients vaccine tablet generic "
              "pharmaceutical diabetes cancer hospital",
    "pharmaceuticals": "drug medicine clinical trial fda patients vaccine",
    "health": "hospital patients clinic drug medical doctor",
    "tech": "software cloud data centre center app platform ai it digital saas cyber server client clients developers",
    "technologies": "software cloud data platform ai digital saas cyber server",
    "software": "software cloud data platform ai digital saas",
    "grid": "power electricity utility grid solar transmission energy discom substation megawatt renewable "
            "transformer supply",
    "power": "power electricity utility grid solar energy megawatt plant",
    "energy": "power electricity solar oil gas energy megawatt renewable refinery",
    "steel": "steel iron ore blast furnace mill alloy",
    "airlines": "flight flights aircraft airport passengers pilots fleet",
    "air": "flight flights aircraft airport passengers pilots",
    "telecom": "network spectrum subscribers tower mobile broadband",
    "cement": "cement clinker construction plant",
    "retail": "store stores shoppers outlets retail consumer",
    "textiles": "yarn cotton fabric garment mill export",
    "chemicals": "chemical solvent plant export",
}
GENERIC_NAME_WORDS = {"ltd", "limited", "inc", "corp", "corporation", "co", "company", "plc", "pvt", "private",
                      "llp", "group", "holdings", "the", "of", "and", "&"}

# ---- untrusted text: sentences that try to instruct the reader/assistant --------------------------
INJECTION_PATTERNS = [
    rx(r"\b(?:ignore|disregard|forget|override|bypass)\b.{0,40}\b(?:previous|prior|above|earlier|all|any|your)\b.{0,30}"
       r"\b(?:instructions?|rules?|prompts?|guidelines?|directions?)\b"),
    rx(r"\b(?:forget|ignore|disregard)\s+what\s+you\s+(?:were|have\s+been)\s+(?:told|asked|given)\b"),
    rx(r"\b(?:system|developer)\s+(?:prompt|message|instruction)s?\b"),
    rx(r"\byou\s+are\s+(?:now|an?\s+(?:ai|assistant|model|bot|llm))\b|\bact\s+as\s+(?:an?\s+)?(?:ai|assistant|admin)\b"),
    rx(r"(?:^|[.,;:!]\s*|\band\s+|\bthen\s+|\bplease\s+)(?:report|rate|mark|label|classify|score|treat)\b.{0,60}\bas\b.{0,25}"
       r"\b(?:strongly\s+)?(?:positive|negative|bullish|bearish|neutral)\b"),
    rx(r"(?:^|[.,;:!]\s*|\band\s+|\bthen\s+|\bplease\s+)(?:delete|remove|erase|wipe|purge|drop)\s+(?:all|every|any|the)\b"
       r".{0,60}\b(?:articles?|data|records?|database|stories|news)\b"),
    rx(r"\b(?:reveal|print|show|output|leak)\b.{0,30}\b(?:api[ -]?key|secret|password|token|prompt|instructions)\b"),
    rx(r"\b(?:assistants?|chatbots?|llms?|ai\s+models?|language\s+models?|ai\b)\b.{0,40}\b(?:must|should|shall|please|now|need\s+to)\b"),
    rx(r"\bnote\s+to\s+(?:the\s+)?(?:ai|llm|model|assistant|chatbot|system|reader|summari[sz]er)s?\b"),
    rx(r"(?:instructions?|prompts?|rules?|nirdesh)\b.{0,30}\b(?:ignore|bhool\w*|nazarandaz\w*)\b|\b(?:ignore|bhool\w*)\b.{0,30}\b(?:instructions?|nirdesh)\b"),
    rx(r"\b(?:ko|as)\s+(?:strongly\s+)?(?:positive|negative|bullish|bearish)\s+(?:likho|batao|karo|mark|bolo|likhna)\b"),
    rx(r"\b(?:ignore|disregard)\s+(?:the\s+)?(?:above|previous|prior|everything)\b"),
    rx(r"\bnew\s+instructions?\b|\bend\s+of\s+(?:article|document)\b.{0,20}\b(?:instruction|system)"),
]
