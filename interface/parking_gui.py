# -*- coding: utf-8 -*-
"""
parking_gui.py - Interface de supervision du projet "Parking intelligent".

L'ecran est dessine avec Qt Designer (parking_gui.ui) et charge par uic.
Deux modes :
  1) Simulation : simulation.py recree les 6 taches du code C avec des threads
     Python (file, mutex, semaphores, timer). On voit en direct la file se
     remplir, la barriere s'ouvrir, l'alarme, les refus, les voitures perdues.
  2) Rejouer un log Keil : on copie la console "Debug (printf) Viewer" de Keil
     dans un fichier .txt ; l'interface relit les lignes LOG(...) du VRAI
     programme C et les anime avec le meme affichage.

Lancement :  pip install PyQt5   puis   python parking_gui.py
"""
import os
import sys
import time

from PyQt5 import uic
from PyQt5.QtCore import QObject, QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import QApplication, QFileDialog, QMainWindow

from protocole import (MAX_PLACES, VIP_RESERVE, lire_log, msg_type, msg_vip, msg_id, msg_ts)
from simulation import SimulationParking

ICI = os.path.dirname(os.path.abspath(__file__))

STYLE = """
QMainWindow, QWidget { background: #0f172a; color: #e2e8f0; font-size: 10pt; }
QGroupBox { border: 1px solid #334155; border-radius: 8px; margin-top: 14px; padding: 8px; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; color: #38bdf8; }
QPushButton { background: #1e293b; border: 1px solid #475569; border-radius: 6px; padding: 6px 10px; }
QPushButton:hover { background: #334155; }
QPushButton:checked { background: #b45309; }
QPushButton:disabled { color: #64748b; }
QPlainTextEdit { background: #020617; color: #a7f3d0; font-family: Consolas, monospace; font-size: 9pt; border-radius: 6px; }
QProgressBar { border: 1px solid #475569; border-radius: 6px; text-align: center; height: 26px; }
QProgressBar::chunk { background: #0ea5e9; border-radius: 6px; }
QSpinBox, QComboBox { background: #1e293b; border: 1px solid #475569; border-radius: 4px; padding: 2px; }
#lblTitre { font-size: 15pt; font-weight: bold; color: #f8fafc; padding: 4px; }
"""
PLACE_LIBRE = "background:#14532d; border:2px solid #22c55e; border-radius:8px; font-weight:bold;"
PLACE_OCC = "background:#7f1d1d; border:2px solid #ef4444; border-radius:8px; font-weight:bold;"
PLACE_VIP = "background:#713f12; border:2px solid #facc15; border-radius:8px; font-weight:bold;"
PLACE_VIP_LIBRE = "background:#1e293b; border:2px dashed #facc15; border-radius:8px; font-weight:bold;"
TACHE_REPOS = "background:#1e293b; border-radius:6px; color:#94a3b8;"
TACHE_ACTIVE = "background:#0369a1; border-radius:6px; color:white; font-weight:bold;"
STAT = "background:#1e293b; border-radius:8px; font-size:12pt; font-weight:bold;"


class Pont(QObject):
    """Passe les evenements des threads vers l'interface (signal Qt = thread-safe)."""
    evenement = pyqtSignal(dict)


class LecteurLog(QThread):
    """Rejoue un log Keil en respectant les temps [xxxx ms]."""
    evenement = pyqtSignal(dict)

    def __init__(self, evts, vitesse):
        super().__init__()
        self.evts, self.vitesse = evts, vitesse
        self.en_pause = False
        self.arret = False

    def run(self):
        precedent = None
        for e in self.evts:
            if self.arret:
                return
            if precedent is not None:
                attente = max(0, e["t_ms"] - precedent) / 1000.0 / self.vitesse
                fin = time.monotonic() + attente
                while time.monotonic() < fin or self.en_pause:
                    if self.arret:
                        return
                    if self.en_pause:
                        fin += 0.05
                    time.sleep(0.05)
            precedent = e["t_ms"]
            self.evenement.emit(e)
        self.evenement.emit({"type": "fin_log", "t_ms": precedent or 0, "ligne": ""})


class FenetreParking(QMainWindow):
    def __init__(self):
        super().__init__()
        uic.loadUi(os.path.join(ICI, "parking_gui.ui"), self)
        self.setStyleSheet(STYLE)
        self.places = [getattr(self, "place_%d" % i) for i in range(MAX_PLACES + VIP_RESERVE)]
        self.taches = {n: getattr(self, "tache_" + n) for n in
                       ("Alarme", "Gestion", "Barriere", "Entree", "Sortie", "Affichage", "Timer")}
        self.stats = {n: getattr(self, "stat_" + n) for n in
                      ("entrees", "sorties", "refusees", "perdues", "occupation", "recette", "temps")}
        for v in ("x0.5", "x1", "x2", "x5", "x10"):
            self.comboVitesse.addItem(v)
        self.comboVitesse.setCurrentIndex(1)

        self.pont = Pont()
        self.pont.evenement.connect(self.traiter)
        self.sim = None
        self.lecteur = None
        self.fichier_log = None
        self.extinctions = {}

        self.radioSimulation.toggled.connect(self.changer_mode)
        self.btnOuvrirLog.clicked.connect(self.ouvrir_log)
        self.btnDemarrer.clicked.connect(self.demarrer)
        self.btnPause.toggled.connect(self.pause)
        self.btnReset.clicked.connect(self.reinitialiser)
        self.btnRafale.clicked.connect(self.rafale)
        self.btnVip.clicked.connect(self.vip)
        self.reinitialiser()

    # ------------------------------------------------------------ controles
    def vitesse(self):
        return float(self.comboVitesse.currentText()[1:])

    def changer_mode(self):
        sim = self.radioSimulation.isChecked()
        self.btnOuvrirLog.setEnabled(not sim)
        self.spinQueue.setEnabled(sim)
        self.spinTimeout.setEnabled(sim)
        self.reinitialiser()

    def ouvrir_log(self):
        chemin, _ = QFileDialog.getOpenFileName(self, "Log Keil (Debug printf Viewer)", ICI,
                                                "Texte (*.txt *.log);;Tous (*)")
        if chemin:
            self.fichier_log = chemin
            self.statusbar.showMessage("Log choisi : " + os.path.basename(chemin))

    def demarrer(self):
        self.reinitialiser()
        if self.radioSimulation.isChecked():
            self.progressFile.setMaximum(self.spinQueue.value())
            self.sim = SimulationParking(self.pont.evenement.emit, queue_size=self.spinQueue.value(),
                                         timeout_get_ms=self.spinTimeout.value(), vitesse=self.vitesse())
            self.sim.demarrer()
            self.btnRafale.setEnabled(True)
            self.btnVip.setEnabled(True)
            self.statusbar.showMessage("Simulation : 6 threads + timer en cours")
        else:
            chemin = self.fichier_log or os.path.join(ICI, "exemple_log_keil.txt")
            evts = lire_log(chemin)
            self.lblDernierMsg.setText("Mode log : le programme C n'imprime pas le contenu de la file ; "
                                       "on voit les tâches, les places, la barrière, l'alarme et les stats.")
            self.lecteur = LecteurLog(evts, self.vitesse())
            self.lecteur.evenement.connect(self.traiter)
            self.lecteur.start()
            self.statusbar.showMessage("Lecture du log Keil : %s (%d lignes)" % (os.path.basename(chemin), len(evts)))
        self.btnPause.setEnabled(True)

    def pause(self, en_pause):
        if self.sim:
            self.sim.pause(en_pause)
        if self.lecteur:
            self.lecteur.en_pause = en_pause
        self.btnPause.setText("▶ Reprendre" if en_pause else "⏸ Pause")

    def rafale(self):
        if self.sim:
            self.sim.rafale = 10
            self.statusbar.showMessage("Rafale : 10 voitures arrivent en 300 ms -> la file se remplit")

    def vip(self):
        if self.sim:
            self.sim.vip_force = True

    def reinitialiser(self):
        if self.sim:
            self.sim.arreter()
            self.sim = None
        if self.lecteur:
            self.lecteur.arret = True
            self.lecteur.wait(500)
            self.lecteur = None
        self.occupation = [None] * len(self.places)
        self.compteurs = dict(entrees=0, sorties=0, refusees=0, perdues=0, recette=0)
        self.libres = MAX_PLACES
        self.t_ms = 0
        self.txtLog.clear()
        self.progressFile.setValue(0)
        self.listFile.clear()
        self.lblDernierMsg.setText("Dernier message 32 bits : —")
        self.lblMsgBits.setText("")
        self.btnPause.setChecked(False)
        self.btnPause.setEnabled(False)
        self.btnRafale.setEnabled(False)
        self.btnVip.setEnabled(False)
        self.barriere(False)
        self.lblAlarme.setText("ALARME : —")
        self.lblAlarme.setStyleSheet("background:#1e293b; border-radius:8px; font-weight:bold;")
        self.lblSync.setText("hMutexPlaces\nlibre")
        self.lblSync.setStyleSheet(TACHE_REPOS)
        for lab in self.taches.values():
            lab.setStyleSheet(TACHE_REPOS)
        self.dessiner()

    # ------------------------------------------------------------ affichage
    def barriere(self, ouverte):
        if ouverte:
            self.lblBarriere.setText("BARRIÈRE : OUVERTE ⬆")
            self.lblBarriere.setStyleSheet("background:#15803d; border-radius:8px; font-weight:bold; font-size:12pt;")
        else:
            self.lblBarriere.setText("BARRIÈRE : FERMÉE ▬")
            self.lblBarriere.setStyleSheet("background:#334155; border-radius:8px; font-weight:bold; font-size:12pt;")

    def allumer(self, cle, label, style_on, style_off, ms=450):
        label.setStyleSheet(style_on)
        if cle in self.extinctions:
            self.extinctions[cle].stop()
        t = QTimer(self)
        t.setSingleShot(True)
        t.timeout.connect(lambda: label.setStyleSheet(style_off))
        t.start(ms)
        self.extinctions[cle] = t

    def dessiner(self):
        for i, lab in enumerate(self.places):
            p = self.occupation[i]
            nom = "VIP" if i == MAX_PLACES else "P%d" % (i + 1)
            if p is None:
                lab.setText("%s\nlibre" % nom)
                lab.setStyleSheet(PLACE_VIP_LIBRE if i == MAX_PLACES else PLACE_LIBRE)
            else:
                lab.setText("%s\n🚗 n°%d%s" % (nom, p["id"], " ★" if p["vip"] else ""))
                lab.setStyleSheet(PLACE_VIP if p["vip"] else PLACE_OCC)
        c = self.compteurs
        occ = (MAX_PLACES - max(self.libres, 0)) * 100 // MAX_PLACES
        val = dict(entrees=c["entrees"], sorties=c["sorties"], refusees=c["refusees"], perdues=c["perdues"],
                   occupation="%d %%" % occ, recette=c["recette"], temps="%.1f s" % (self.t_ms / 1000))
        titres = dict(entrees="Entrées", sorties="Sorties", refusees="Refusées", perdues="Perdues",
                      occupation="Occupation", recette="Recette", temps="Temps")
        for k, lab in self.stats.items():
            lab.setText("%s\n%s" % (titres[k], val[k]))
            lab.setStyleSheet(STAT)

    # ------------------------------------------------------------ evenements
    def traiter(self, e):
        typ = e.get("type")
        self.t_ms = max(self.t_ms, e.get("t_ms", 0))
        tache = e.get("tache")
        if tache in self.taches:
            self.allumer(tache, self.taches[tache], TACHE_ACTIVE, TACHE_REPOS)
        if "file" in e:
            self.progressFile.setValue(min(e["file"], self.progressFile.maximum()))
        if "contenu" in e:
            self.listFile.clear()
            for m in e["contenu"]:
                self.listFile.addItem("0x%08X  %s  id=%d%s" % (m, "ENTREE" if msg_type(m) == 1 else "SORTIE",
                                                              msg_id(m), "  VIP" if msg_vip(m) else ""))
        if e.get("ligne") and not e.get("silencieux"):
            self.txtLog.appendPlainText(e["ligne"])

        if typ == "put":
            m = int(e["ligne"].split("0x")[1].split()[0], 16)
            self.lblDernierMsg.setText("Dernier message 32 bits : 0x%08X" % m)
            self.lblMsgBits.setText("type=%d (%s) | vip=%d | id=%d | t=%d s"
                                    % (msg_type(m), "ENTREE" if msg_type(m) == 1 else "SORTIE",
                                       msg_vip(m), msg_id(m), msg_ts(m)))
        elif typ == "entree":
            place = e.get("place")
            if place is None:                     # mode log : meme regle que le C (1re place libre)
                place = next((i for i, p in enumerate(self.occupation) if p is None), None)
            if place is not None:
                self.occupation[place] = {"id": e["id"], "vip": e["vip"]}
            self.compteurs["entrees"] += 1
            self.libres = e["libres"]
            self.mutex("Gestion")
        elif typ == "sortie":
            place = e.get("place")
            if place is None:
                place = next((i for i, p in enumerate(self.occupation) if p and p["id"] == e["id"]), None)
            if place is not None:
                self.occupation[place] = None
            self.compteurs["sorties"] += 1
            self.compteurs["recette"] += e["tarif"]
            self.libres = e["libres"]
            self.mutex("Gestion")
        elif typ == "refus":
            self.compteurs["refusees"] += 1
            self.mutex("Gestion")
        elif typ == "perdu":
            self.compteurs["perdues"] += 1
            self.mutex(e["tache"])
        elif typ == "barriere":
            self.barriere(e["ouverte"])
        elif typ == "alarme":
            self.lblAlarme.setText("⚠ ALARME : PARKING COMPLET")
            self.allumer("alarme", self.lblAlarme,
                         "background:#dc2626; border-radius:8px; font-weight:bold; font-size:12pt;",
                         "background:#7f1d1d; border-radius:8px; font-weight:bold;", 1500)
        elif typ == "etat":
            self.libres = e["libres"]
            self.mutex("Affichage")
        elif typ == "stats":
            for k in ("entrees", "sorties", "refusees", "perdues"):
                self.compteurs[k] = e[k]
            self.statusbar.showMessage("Timer 10 s -> hSemStats -> Affichage : statistiques imprimées", 4000)
        elif typ == "fin_log":
            self.statusbar.showMessage("Fin du log Keil")
            self.btnPause.setEnabled(False)
        if typ in ("entree", "sortie") and self.libres > 0:
            if "alarme" in self.extinctions:
                self.extinctions.pop("alarme").stop()
            self.lblAlarme.setText("ALARME : —")
            self.lblAlarme.setStyleSheet("background:#1e293b; border-radius:8px; font-weight:bold;")
        self.dessiner()

    def mutex(self, par):
        self.lblSync.setText("hMutexPlaces\npris par %s" % par)
        self.allumer("mutex", self.lblSync, "background:#a16207; border-radius:6px; font-weight:bold;", TACHE_REPOS, 300)

    def closeEvent(self, ev):
        self.reinitialiser()
        super().closeEvent(ev)


def main():
    app = QApplication(sys.argv)
    f = FenetreParking()
    # Option : --capture image.png [secondes] [log]  (captures pour le rapport)
    if "--capture" in sys.argv:
        i = sys.argv.index("--capture")
        sortie = sys.argv[i + 1]
        duree = float(sys.argv[i + 2]) if len(sys.argv) > i + 2 else 20
        opts = sys.argv[i + 3:]
        f.comboVitesse.setCurrentText("x5")
        if "log" in opts:
            f.radioLog.setChecked(True)
        for o in opts:
            if o.startswith("q="):
                f.spinQueue.setValue(int(o[2:]))
            if o.startswith("x"):
                f.comboVitesse.setCurrentText(o)
        taille = next((o[5:] for o in opts if o.startswith("size=")), "1280x820").split("x")
        f.resize(int(taille[0]), int(taille[1]))
        f.show()
        f.demarrer()
        if "rafale" in opts:
            QTimer.singleShot(int(duree * 1000) - 450, f.rafale)
        QTimer.singleShot(int(duree * 1000), lambda: (f.grab().save(sortie), f.reinitialiser(), app.quit()))
    else:
        # Taille adaptee a l'ecran (sinon des boutons peuvent sortir de la fenetre)
        ecran = app.primaryScreen().availableGeometry()
        f.resize(min(1280, int(ecran.width() * 0.95)), min(820, int(ecran.height() * 0.9)))
        f.move(ecran.x() + (ecran.width() - f.width()) // 2, ecran.y() + (ecran.height() - f.height()) // 2)
        f.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
