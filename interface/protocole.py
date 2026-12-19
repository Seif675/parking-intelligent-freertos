# -*- coding: utf-8 -*-
"""
protocole.py - Couche "protocole" entre le code C (FreeRTOS) et l'interface Python.

1) Meme format de message 32 bits que parking.c (MSG_PACK / MSG_TYPE ...) :
     bits 31-28 : type (1 = ENTREE, 2 = SORTIE)
     bit  27    : vip
     bits 26-16 : id voiture (0..2047)
     bits 15-0  : timestamp en secondes
2) Analyseur des lignes LOG(...) ecrites par le C dans la console ITM
   (Debug (printf) Viewer de Keil) : chaque ligne devient un "evenement"
   (dictionnaire Python) que l'interface sait afficher.

Ainsi, l'interface peut afficher soit la simulation Python, soit une vraie
execution du programme C (log copie depuis Keil), avec le meme code d'affichage.
"""
import re

# ----------------------------------------------------------------------------
# Parametres : identiques aux #define de parking.c
# ----------------------------------------------------------------------------
MAX_PLACES = 10
VIP_RESERVE = 1
QUEUE_SIZE = 8
TIMEOUT_PUT_MS = 200
TIMEOUT_GET_MS = 2000
TARIF_PAR_SEC = 2
STATS_PERIODE_MS = 10000

EVT_ENTREE = 1
EVT_SORTIE = 2

# Priorites CMSIS-RTOS v1 (pour l'affichage uniquement)
TACHES = [
    ("Alarme", "Realtime"),
    ("Gestion", "AboveNormal"),
    ("Barriere", "Normal"),
    ("Entree", "Normal"),
    ("Sortie", "Normal"),
    ("Affichage", "BelowNormal"),
]


# ----------------------------------------------------------------------------
# Format du message 32 bits (traduction exacte des macros C)
# ----------------------------------------------------------------------------
def msg_pack(typ, vip, ident, ts):
    """Equivalent de MSG_PACK(type, vip, id, ts)."""
    return (((typ & 0xF) << 28) | ((vip & 0x1) << 27)
            | ((ident & 0x7FF) << 16) | (ts & 0xFFFF)) & 0xFFFFFFFF


def msg_type(m):
    return (m >> 28) & 0xF


def msg_vip(m):
    return (m >> 27) & 0x1


def msg_id(m):
    return (m >> 16) & 0x7FF


def msg_ts(m):
    return m & 0xFFFF


def msg_str(m):
    """Texte lisible d'un message, ex. 0x18050003 = ENTREE vip=1 id=5 t=3s."""
    t = {EVT_ENTREE: "ENTREE", EVT_SORTIE: "SORTIE"}.get(msg_type(m), "?")
    return "0x%08X = %s vip=%d id=%d t=%ds" % (m, t, msg_vip(m), msg_id(m), msg_ts(m))


# ----------------------------------------------------------------------------
# Analyse des lignes de la console ITM
# ----------------------------------------------------------------------------
_RE_TEMPS = re.compile(r"^\s*\[\s*(\d+)\s*ms\]\s*(.*)$")
_REGLES = [
    ("entree", re.compile(r"Gestion\s*:\s*ENTREE voiture (\d+)( \(VIP\))? -> places libres = (-?\d+)")),
    ("sortie", re.compile(r"Gestion\s*:\s*SORTIE voiture (\d+)( \(VIP\))?, duree (\d+)s, tarif (\d+) -> places libres = (-?\d+)")),
    ("refus", re.compile(r"Gestion\s*:\s*voiture (\d+) REFUSEE")),
    ("sortie_vide", re.compile(r"Gestion\s*:\s*sortie ignoree")),
    ("inactif", re.compile(r"Gestion\s*:\s*parking inactif")),
    ("barriere", re.compile(r"Barriere\s*:\s*(OUVERTE|FERMEE)")),
    ("alarme", re.compile(r"ALARME")),
    ("etat", re.compile(r"Etat\s*:\s*(-?\d+)/(\d+) places libres")),
    ("stats", re.compile(r"STATS : entrees=(\d+) sorties=(\d+) refusees=(\d+) perdues=(\d+) occupation=(\d+)%")),
    ("perdu", re.compile(r"(Entree|Sortie)\s*:\s*(?:voiture|demande) (\d+) PERDUE")),
]


def analyser_ligne(ligne):
    """Transforme une ligne du log Keil en evenement (dict) ou None."""
    m = _RE_TEMPS.match(ligne.rstrip("\r\n"))
    if not m:
        return None
    t_ms, texte = int(m.group(1)), m.group(2)
    for nom, rx in _REGLES:
        r = rx.search(texte)
        if not r:
            continue
        e = {"t_ms": t_ms, "ligne": ligne.strip(), "type": nom}
        if nom == "entree":
            e.update(id=int(r.group(1)), vip=bool(r.group(2)), libres=int(r.group(3)), tache="Gestion")
        elif nom == "sortie":
            e.update(id=int(r.group(1)), vip=bool(r.group(2)), duree=int(r.group(3)),
                     tarif=int(r.group(4)), libres=int(r.group(5)), tache="Gestion")
        elif nom == "refus":
            e.update(id=int(r.group(1)), tache="Gestion")
        elif nom in ("sortie_vide", "inactif"):
            e.update(tache="Gestion")
        elif nom == "barriere":
            e.update(ouverte=(r.group(1) == "OUVERTE"), tache="Barriere")
        elif nom == "alarme":
            e.update(tache="Alarme")
        elif nom == "etat":
            e.update(libres=int(r.group(1)), tache="Affichage")
        elif nom == "stats":
            e.update(entrees=int(r.group(1)), sorties=int(r.group(2)), refusees=int(r.group(3)),
                     perdues=int(r.group(4)), occupation=int(r.group(5)), tache="Affichage")
        elif nom == "perdu":
            e.update(id=int(r.group(2)), tache=r.group(1))
        return e
    return {"t_ms": t_ms, "ligne": ligne.strip(), "type": "autre"}


def lire_log(chemin):
    """Lit un fichier log (texte copie depuis le Debug printf Viewer)."""
    evts = []
    with open(chemin, encoding="utf-8", errors="replace") as f:
        for ligne in f:
            e = analyser_ligne(ligne)
            if e:
                evts.append(e)
    return evts


if __name__ == "__main__":
    # Petit test : le format 32 bits Python == format C
    m = msg_pack(EVT_ENTREE, 1, 5, 3)
    assert (msg_type(m), msg_vip(m), msg_id(m), msg_ts(m)) == (1, 1, 5, 3)
    assert msg_id(msg_pack(EVT_ENTREE, 0, 2053, 0)) == 5   # id sur 11 bits
    print(msg_str(m))
    print(analyser_ligne("[  1203 ms] Gestion : ENTREE voiture 1 (VIP) -> places libres = 9"))
